from app.adapters.query.skill_scope import SkillScope, keep_where, stop_when
from app.domain.errors import QueryValidationError
from app.domain.query_parts import AggregateFunction
from app.domain.skill_ir import AdjustedEffectsQueryIR

OWN_LEVELS = 12
BANDS = 5
FEWEST_ROWS = 10
MAX_CELLS = 20_000
OTHER_LEVELS = "(other)"
BLANK_LEVEL = "(blank)"


def _banded(at: int) -> tuple[list[str], str, str]:
    cuts = ", ".join(str(step / BANDS) for step in range(1, BANDS))
    steps = " ".join(f"WHEN x.f{at} <= c.cuts[{step}] THEN {step}" for step in range(1, BANDS))
    band = f"CASE WHEN x.f{at} IS NULL THEN NULL WHEN c.kinds <= {OWN_LEVELS} THEN 0 {steps} ELSE {BANDS} END"
    ctes = [
        f"__cuts{at} AS (SELECT COUNT(DISTINCT f{at}) AS kinds, QUANTILE_DISC(f{at}, [{cuts}]) AS cuts FROM __units)",
        f"__bands{at} AS (SELECT x.row_id, x.f{at} AS f, {band} AS band FROM __units x CROSS JOIN __cuts{at} c)",
        f"__levels{at} AS (SELECT row_id, CASE WHEN f IS NULL THEN '{BLANK_LEVEL}' WHEN band = 0 THEN CAST(f AS VARCHAR) "
        f"ELSE MIN(f) OVER (PARTITION BY band) || ' to ' || MAX(f) OVER (PARTITION BY band) END AS level, "
        f"CAST(CASE WHEN band = 0 THEN f ELSE MIN(f) OVER (PARTITION BY band) END AS DOUBLE) AS place FROM __bands{at})",
    ]
    return ctes, f"l{at}.level", f"l{at}.place"


def _named(at: int) -> tuple[list[str], str, str]:
    ctes = [
        f"__sizes{at} AS (SELECT f{at} AS level, COUNT(*) AS size, ROW_NUMBER() OVER (ORDER BY COUNT(*) DESC, f{at}) AS place FROM __units GROUP BY f{at})",
        f"__levels{at} AS (SELECT u.row_id, CASE WHEN s.size IS NULL THEN '{BLANK_LEVEL}' WHEN s.place < {OWN_LEVELS} AND s.size >= {FEWEST_ROWS} THEN s.level "
        f"ELSE '{OTHER_LEVELS}' END AS level FROM __units u LEFT JOIN __sizes{at} s ON s.level = u.f{at})",
    ]
    return ctes, f"l{at}.level", "CAST(NULL AS DOUBLE)"


def adjusted_effects(ir: AdjustedEffectsQueryIR, scope: SkillScope) -> str:
    columns = [scope.field(factor) for factor in ir.factors]
    kinds = [scope.kind(factor) for factor in ir.factors]
    dated = [factor for factor, kind in zip(ir.factors, kinds, strict=True) if kind == "date"]
    if dated:
        raise QueryValidationError(f"{dated[0]!r} holds dates, which are not a factor here. Use columns that describe the row, such as a channel or a price.", failed_fields=("factors",))
    factors = [f"{column} AS f{at}" if kind == "number" else f"CAST({column} AS VARCHAR) AS f{at}" for at, (column, kind) in enumerate(zip(columns, kinds, strict=True))]
    if ir.metric is None:
        value = f"CASE WHEN {scope.where(ir.success).removeprefix(' WHERE ')} THEN 1.0 ELSE 0.0 END"
        func = "MAX"
    else:
        column = scope.measure(ir.metric, "metric")
        counts = ir.metric.func == AggregateFunction.COUNT
        if not counts and ir.metric.field_id != "*" and scope.kind(ir.metric.field_id) not in ("number", "boolean"):
            raise QueryValidationError(
                f"adjusted_effects needs a numeric or true/false column, but {ir.metric.field_id!r} holds {scope.kind(ir.metric.field_id)} values. "
                "To look at how often a value occurs, use success.",
                failed_fields=("metric",),
            )
        value = f"CASE WHEN {column} IS NULL THEN NULL ELSE 1.0 END" if counts else f"CAST({column} AS DOUBLE)"
        func = ir.metric.func.value.upper()
    picked = ", ".join([f"{value} AS v", *factors])
    where_sql = scope.where(ir.filters)
    names = [f"f{at}" for at in range(len(factors))]
    if ir.entity_field:
        entity = scope.field(ir.entity_field)
        several = " OR ".join(f"COUNT(DISTINCT {name}) > 1" for name in names)
        ctes = [
            f"__rows AS (SELECT {entity} AS entity, {picked} FROM {scope.source}{keep_where(where_sql, f'{entity} IS NOT NULL')})",
            f"__entities AS (SELECT entity, {func}(v) AS v, {', '.join(f'MIN({name}) AS {name}' for name in names)}, {several} AS mixed FROM __rows GROUP BY entity)",
            "__mixed AS (SELECT COUNT(*) FILTER (WHERE mixed) AS mixed, COUNT(*) AS everyone FROM __entities)",
        ]
        one_each = stop_when(
            "(SELECT mixed * 10 > everyone FROM __mixed)",
            f"more than a tenth of the {ir.entity_field} values have several values of a factor, so a factor does not describe one {ir.entity_field}. "
            "Use factors that stay the same for each of them, or leave entity_field out and measure rows.",
        )
        ctes.append(f"__units AS (SELECT ROW_NUMBER() OVER () AS row_id, v, {', '.join(names)} FROM __entities WHERE NOT mixed AND v IS NOT NULL AND {one_each})")
        mixed = "(SELECT mixed FROM __mixed)"
    else:
        ctes = [
            f"__rows AS (SELECT {picked} FROM {scope.source}{where_sql})",
            f"__units AS (SELECT ROW_NUMBER() OVER () AS row_id, v, {', '.join(names)} FROM __rows WHERE v IS NOT NULL)",
        ]
        mixed = "0"
    levels, places = [], []
    for at, kind in enumerate(kinds):
        added, level, place = _banded(at) if kind == "number" else _named(at)
        ctes += added
        levels.append(f"{level} AS l{at}")
        places.append(f"MIN({place}) AS p{at}")
    joined = " ".join(f"JOIN __levels{at} l{at} ON l{at}.row_id = u.row_id" for at in range(len(kinds)))
    ctes.append(
        f"__cells AS (SELECT {', '.join(levels)}, {', '.join(places)}, COUNT(*) AS size, AVG(u.v) AS mean, VAR_POP(u.v) * COUNT(*) AS within "
        f"FROM __units u {joined} GROUP BY {', '.join(str(at + 1) for at in range(len(kinds)))})"
    )
    small = stop_when(
        f"(SELECT COUNT(*) > {MAX_CELLS} FROM __cells)", f"these factors make more than {MAX_CELLS:,} different combinations. Use fewer factors, or ones with fewer values."
    )
    order = "ORDER BY " + ", ".join(f"l{at}" for at in range(len(kinds)))
    lists = [f"LIST(l{at} {order})" for at in range(len(kinds))] + [f"LIST(p{at} {order})" for at in range(len(kinds))]
    lists += [f"LIST({name} {order})" for name in ("size", "mean", "within")]
    return f"WITH {', '.join(ctes)} SELECT {mixed} AS mixed, {', '.join(lists)} FROM __cells WHERE {small}"
