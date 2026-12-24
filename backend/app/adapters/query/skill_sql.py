from dataclasses import dataclass
from datetime import datetime
from itertools import combinations

from app.adapters.query.adjusted_sql import adjusted_effects
from app.adapters.query.lifetime_sql import lifetime_value
from app.adapters.query.skill_scope import SkillScope, keep_where, require_total, starting_days, stop_when, total, whole_history
from app.adapters.query.sql_text import (
    GRAIN_STEP,
    as_timestamp,
    checked_select,
    day_after,
    one_row_per_period,
    parse_bound,
    quote_ident,
    sql_text,
)
from app.domain.errors import QueryValidationError
from app.domain.query_parts import AggregateFunction
from app.domain.skill_ir import (
    CYCLES,
    AdjustedEffectsQueryIR,
    BoughtTogetherQueryIR,
    CompareGroupsQueryIR,
    ConcentrationQueryIR,
    CorrelationQueryIR,
    NewVsReturningQueryIR,
    RfmSegmentsQueryIR,
    SeasonPatternQueryIR,
    SkillQueryIR,
    TimeBetweenQueryIR,
    WhatIfQueryIR,
)

MAX_BASKET_PAIRS = 5_000_000
MANY_PAIRS_Z = 3.0
SCORES = 5
TOP_SCORE = 4
TOP_VALUE = 8
MIDDLE_SCORE = 3
SEGMENTS = (
    "best customers",
    "recent smaller buyers",
    "big buyers slowing down",
    "smaller buyers slowing down",
    "big buyers gone quiet",
    "smaller buyers gone quiet",
)
_LISTED = (BoughtTogetherQueryIR, TimeBetweenQueryIR, NewVsReturningQueryIR)


@dataclass(frozen=True, slots=True)
class SkillSql:
    sql: str
    template_name: str
    row_limit: int


def _compare_groups(ir: CompareGroupsQueryIR, scope: SkillScope) -> str:
    group = f"CAST({scope.field(ir.group_field)} AS VARCHAR)"
    entity = scope.field(ir.entity_field) if ir.entity_field else ""
    if ir.success:
        value = f"CASE WHEN {scope.where(ir.success).removeprefix(' WHERE ')} THEN 1.0 ELSE 0.0 END"
    else:
        assert ir.metric is not None
        if not entity and ir.metric.func != AggregateFunction.AVG:
            raise QueryValidationError("Without entity_field compare_groups compares averages: use func avg", failed_fields=("metric",))
        if ir.metric.func == AggregateFunction.COUNT_DISTINCT:
            raise QueryValidationError("compare_groups can't compare distinct counts", failed_fields=("metric",))
        column = scope.measure(ir.metric, "metric")
        if ir.metric.field_id != "*" and scope.kind(ir.metric.field_id) not in ("number", "boolean") and ir.metric.func != AggregateFunction.COUNT:
            raise QueryValidationError(
                f"compare_groups needs a numeric or true/false column, but {ir.metric.field_id!r} holds {scope.kind(ir.metric.field_id)} values. "
                "To compare how often a value occurs, use success.",
                failed_fields=("metric",),
            )
        value = f"CASE WHEN {column} IS NULL THEN NULL ELSE 1.0 END" if ir.metric.func == AggregateFunction.COUNT else f"CAST({column} AS DOUBLE)"
    if ir.per is not None:
        return _compare_ratios(ir, scope, group, entity, value)
    wanted = f"{group} IN ({', '.join('?' for _ in ir.groups)})"
    where_sql = scope.where(ir.filters)
    scope.params.extend(ir.groups)
    kept = keep_where(where_sql, wanted, *([f"{entity} IS NOT NULL"] if entity else []))
    ctes = [f"__rows AS (SELECT {group} AS grp, {f'{entity} AS entity, ' if entity else ''}{value} AS v FROM {scope.source}{kept})"]
    mixed = "0"
    if entity:
        func = "MAX" if ir.success or ir.metric is None else ir.metric.func.value.upper()
        ctes += [
            f"__units AS (SELECT entity, MIN(grp) AS grp, COUNT(DISTINCT grp) AS kinds, {func}(v) AS v FROM __rows GROUP BY entity)",
            "__mixed AS (SELECT COUNT(*) FILTER (WHERE kinds > 1) AS mixed, COUNT(*) AS everyone FROM __units)",
        ]
        mixed = "(SELECT mixed FROM __mixed)"
        guard = stop_when(
            "(SELECT mixed * 10 > everyone FROM __mixed)",
            f"more than a tenth of the {ir.entity_field} values appear in more than one of these groups, so the groups are not separate and this "
            "test does not hold. Pick groups that each value belongs to only once, or compare plain averages with aggregate.",
        )
        ctes.append(f"__values AS (SELECT grp, v FROM __units WHERE kinds = 1 AND {guard})")
    else:
        ctes.append("__values AS (SELECT grp, v FROM __rows)")
    return (
        f"WITH {', '.join(ctes)} SELECT grp, COUNT(v) AS size, AVG(v) AS mean, COALESCE(VAR_SAMP(v), 0) AS variance, "
        f"COALESCE(BOOL_AND(v IN (0, 1)), FALSE) AS is_rate, {mixed} AS mixed FROM __values GROUP BY grp ORDER BY grp"
    )


def _compare_ratios(ir: CompareGroupsQueryIR, scope: SkillScope, group: str, entity: str, value: str) -> str:
    assert ir.metric is not None and ir.per is not None
    per = scope.measure(ir.per, "per")
    if ir.per.field_id != "*" and ir.per.func == AggregateFunction.SUM and scope.kind(ir.per.field_id) != "number":
        raise QueryValidationError(f"per adds up {ir.per.field_id!r}, which holds {scope.kind(ir.per.field_id)} values", failed_fields=("per",))
    below = f"CASE WHEN {per} IS NULL THEN NULL ELSE 1.0 END" if ir.per.func == AggregateFunction.COUNT else f"CAST({per} AS DOUBLE)"
    wanted = f"{group} IN ({', '.join('?' for _ in ir.groups)})"
    where_sql = scope.where(ir.filters)
    scope.params.extend(ir.groups)
    kept = keep_where(where_sql, wanted, f"{entity} IS NOT NULL")
    above_total, below_total = ir.metric.func.value.upper(), ir.per.func.value.upper()
    guard = stop_when(
        "(SELECT mixed * 10 > everyone FROM __mixed)",
        f"more than a tenth of the {ir.entity_field} values appear in more than one of these groups, so the groups are not separate and this "
        "test does not hold. Pick groups that each value belongs to only once.",
    )
    return (
        f"WITH __rows AS (SELECT {group} AS grp, {entity} AS entity, {value} AS v, {below} AS x FROM {scope.source}{kept}), "
        f"__units AS (SELECT entity, MIN(grp) AS grp, COUNT(DISTINCT grp) AS kinds, COALESCE({above_total}(v), 0) AS y, "
        f"COALESCE({below_total}(x), 0) AS x FROM __rows GROUP BY entity), "
        "__mixed AS (SELECT COUNT(*) FILTER (WHERE kinds > 1) AS mixed, COUNT(*) AS everyone FROM __units), "
        f"__kept AS (SELECT grp, y, x FROM __units WHERE kinds = 1 AND {guard}), "
        "__ratio AS (SELECT grp, SUM(y) / NULLIF(SUM(x), 0) AS r, AVG(x) AS mean_x FROM __kept GROUP BY grp) "
        "SELECT k.grp, COUNT(*) AS size, MAX(q.r) AS mean, "
        "COALESCE(VAR_SAMP(k.y - q.r * k.x), 0) / NULLIF(MAX(q.mean_x) * MAX(q.mean_x), 0) AS variance, "
        "FALSE AS is_rate, (SELECT mixed FROM __mixed) AS mixed FROM __kept k JOIN __ratio q ON q.grp = k.grp GROUP BY k.grp ORDER BY k.grp"
    )


def _correlation(ir: CorrelationQueryIR, scope: SkillScope) -> str:
    measures = [f"m{number}" for number in range(1, len(ir.metrics) + 1)]
    for metric in ir.metrics:
        if metric.func in (AggregateFunction.MIN, AggregateFunction.MAX) and scope.kind(metric.field_id) != "number":
            raise QueryValidationError(f"correlation needs numbers, but {metric.field_id!r} holds {scope.kind(metric.field_id)} values", failed_fields=("metrics",))
        if not ir.date_field and not ir.entity_field and metric.func != AggregateFunction.AVG:
            raise QueryValidationError("Without date_field or entity_field every metric uses func avg", failed_fields=("metrics",))
    columns = [scope.measure(metric, "metrics") for metric in ir.metrics]

    def totals(of: list[str]) -> str:
        return ", ".join(f"CAST({total(metric, column)} AS DOUBLE) AS {name}" for metric, column, name in zip(ir.metrics, of, measures, strict=True))

    if ir.date_field:
        date_sql, ctes = scope.date(ir.date_field)
        check_dates = bool(ctes)
        step = GRAIN_STEP[ir.grain]
        rows = keep_where(scope.where(ir.filters), f"{date_sql} IS NOT NULL")
        ctes += [
            f"__dated AS (SELECT CAST({date_sql} AS DATE) AS day, {', '.join(f'{c} AS c{n}' for n, c in enumerate(columns, 1))} FROM {scope.source}{rows})",
            f"__span AS (SELECT MIN(day) AS first_day, MAX(day) AS last_day, {one_row_per_period('day', ir.grain)} AS whole FROM __dated)",
            f"__points AS (SELECT DATE_DIFF('{ir.grain}', DATE '2000-01-03', DATE_TRUNC('{ir.grain}', day)) AS at, {totals([f'c{n}' for n in range(1, len(columns) + 1)])} "
            f"FROM __dated GROUP BY 1 HAVING CAST(DATE_TRUNC('{ir.grain}', MIN(day)) AS DATE) >= (SELECT first_day FROM __span) "
            f"AND ((SELECT whole FROM __span) OR CAST(DATE_TRUNC('{ir.grain}', MIN(day)) + INTERVAL {step} - INTERVAL 1 DAY AS DATE) <= (SELECT last_day FROM __span)))",
            f"__series AS (SELECT {', '.join(f'LIST({name} ORDER BY at) AS {name}' for name in ('at', *measures))} FROM __points)",
        ]
        return checked_select(ctes, [f"s.{name}" for name in ("at", *measures)], "__series s", "TRUE", "", check_dates)
    if ir.entity_field:
        entity = scope.field(ir.entity_field)
        rows = keep_where(scope.where(ir.filters), f"{entity} IS NOT NULL")
        ctes = [f"__points AS (SELECT {totals(columns)} FROM {scope.source}{rows} GROUP BY {entity})"]
    else:
        picked = ", ".join(f"CAST({column} AS DOUBLE) AS {name}" for column, name in zip(columns, measures, strict=True))
        ctes = [f"__points AS (SELECT {picked} FROM {scope.source}{scope.where(ir.filters)})"]
    found: list[str] = []
    for number, (left, right) in enumerate(combinations(range(len(measures)), 2)):
        x, y = measures[left], measures[right]
        ctes.append(
            f"__ranked{number} AS (SELECT {x} AS x, {y} AS y, "
            + ", ".join(f"RANK() OVER (ORDER BY {m}) + (COUNT(*) OVER (PARTITION BY {m}) - 1) / 2.0 AS r{axis}" for m, axis in ((x, "x"), (y, "y")))
            + f" FROM __points WHERE {x} IS NOT NULL AND {y} IS NOT NULL)"
        )
        found.append(f"SELECT {left} AS left_at, {right} AS right_at, COUNT(*) AS points, CORR(y, x) AS correlation, CORR(ry, rx) AS ranks FROM __ranked{number}")
    return f"WITH {', '.join(ctes)} {' UNION ALL '.join(found)} ORDER BY left_at, right_at"


def _concentration(ir: ConcentrationQueryIR, scope: SkillScope) -> str:
    require_total(ir.metric, "concentration")
    entity = scope.field(ir.entity_field)
    value = total(ir.metric, scope.measure(ir.metric, "metric"))
    where_sql = scope.where(ir.filters)
    alias = quote_ident(ir.metric.alias)
    tiers = " UNION ALL ".join(f"SELECT CAST({share} AS DOUBLE) AS top_share" for share in ir.top_shares)
    enough = stop_when(
        "(SELECT MAX(everything) <= 0 FROM __ranked)",
        "the total is zero or negative, so shares of it mean nothing. Leave out returns or measure something that is not negative.",
    )
    return (
        f"WITH __totals AS (SELECT {entity} AS entity, {value} AS v FROM {scope.source}{where_sql} GROUP BY 1), "
        "__named AS (SELECT entity, COALESCE(v, 0) AS v FROM __totals WHERE entity IS NOT NULL), "
        "__ranked AS (SELECT v, ROW_NUMBER() OVER (ORDER BY v DESC, entity) AS place, "
        "SUM(v) OVER (ORDER BY v DESC, entity ROWS UNBOUNDED PRECEDING) AS so_far, COUNT(*) OVER () AS everyone, SUM(v) OVER () AS everything FROM __named), "
        "__whole AS (SELECT MAX(everyone) AS everyone, MAX(everything) AS everything, "
        "MIN(place) FILTER (WHERE so_far >= 0.8 * everything) AS reach_80, COUNT(*) FILTER (WHERE v < 0) AS negative FROM __ranked), "
        f"__tiers AS ({tiers}), "
        "__cut AS (SELECT t.top_share, CAST(GREATEST(1, CEIL(t.top_share * w.everyone - 1e-9)) AS BIGINT) AS entities, w.* FROM __tiers t CROSS JOIN __whole w) "
        f"SELECT c.top_share, c.entities, r.so_far AS {alias}, CAST(r.so_far AS DOUBLE) / c.everything AS share_of_total, c.everyone AS all_entities, "
        "c.everything AS total, c.reach_80 AS entities_for_80_percent, c.negative AS negative_entities, "
        "COALESCE((SELECT SUM(v) FROM __totals WHERE entity IS NULL), 0) AS without_entity "
        f"FROM __cut c JOIN __ranked r ON r.place = c.entities WHERE {enough} ORDER BY c.top_share"
    )


def _rfm_segments(ir: RfmSegmentsQueryIR, scope: SkillScope) -> str:
    require_total(ir.metric, "rfm_segments")
    entity = scope.field(ir.entity_field)
    date_sql, ctes = scope.date(ir.date_field)
    check_dates = bool(ctes)
    value = scope.measure(ir.metric, "metric")
    order = scope.field(ir.order_field) if ir.order_field else "NULL"
    kept = keep_where(scope.where(ir.filters), f"{date_sql} IS NOT NULL", f"{entity} IS NOT NULL")
    as_of = "(SELECT MAX(day) FROM __base)"
    if ir.as_of:
        bound = parse_bound(ir.as_of, "as_of")
        scope.params.append(bound.date() if isinstance(bound, datetime) else bound)
        as_of = "CAST(? AS DATE)"

    def score(ordering: str) -> str:
        return f"LEAST({SCORES}, 1 + CAST(FLOOR({SCORES} * PERCENT_RANK() OVER (ORDER BY {ordering})) AS INTEGER))"

    big = f"frequency + money >= {TOP_VALUE}"
    ctes += [
        f"__base AS (SELECT {entity} AS entity, CAST({date_sql} AS DATE) AS day, {order} AS order_key, {value} AS v FROM {scope.source}{kept})",
        f"__now AS (SELECT {as_of} AS day)",
        f"__buyers AS (SELECT b.entity, MAX(b.day) AS last_day, {'COUNT(DISTINCT b.order_key)' if ir.order_field else 'COUNT(*)'} AS orders, "
        f"{total(ir.metric, 'b.v')} AS v FROM __base b JOIN __now n ON b.day <= n.day GROUP BY b.entity)",
        f"__scored AS (SELECT entity, last_day, orders, COALESCE(v, 0) AS v, {score('last_day')} AS recency, {score('orders')} AS frequency, "
        f"{score('COALESCE(v, 0)')} AS money FROM __buyers)",
        f"__placed AS (SELECT *, CASE WHEN recency >= {TOP_SCORE} AND {big} THEN 1 WHEN recency >= {TOP_SCORE} THEN 2 "
        f"WHEN recency = {MIDDLE_SCORE} AND {big} THEN 3 WHEN recency = {MIDDLE_SCORE} THEN 4 WHEN {big} THEN 5 ELSE 6 END AS place FROM __scored)",
        "__segments AS (SELECT p.place, COUNT(*) AS entities, COUNT(*) / SUM(COUNT(*)) OVER () AS share_of_entities, "
        "AVG(date_diff('day', p.last_day, n.day)) AS average_days_since_last, AVG(p.orders) AS average_orders, AVG(p.v) AS average_per_entity, "
        "SUM(p.v) AS total, CAST(SUM(p.v) AS DOUBLE) / NULLIF(SUM(SUM(p.v)) OVER (), 0) AS share_of_total, ANY_VALUE(n.day) AS as_of "
        "FROM __placed p CROSS JOIN __now n GROUP BY p.place)",
    ]
    names = " ".join(f"WHEN {place} THEN {sql_text(name)}" for place, name in enumerate(SEGMENTS, 1))
    return checked_select(
        ctes,
        [
            f"CASE s.place {names} END AS segment",
            "s.entities",
            "s.share_of_entities",
            "s.average_days_since_last",
            "s.average_orders",
            "s.average_per_entity",
            f"s.total AS {quote_ident(ir.metric.alias)}",
            "s.share_of_total",
            "s.as_of",
        ],
        "__segments s",
        "s.entities > 0",
        " ORDER BY s.place",
        check_dates,
    )


def _bought_together(ir: BoughtTogetherQueryIR, scope: SkillScope, limit: int) -> str:
    basket, item = scope.field(ir.basket_field), scope.field(ir.item_field)
    kept = keep_where(scope.where(ir.filters), f"{basket} IS NOT NULL", f"{item} IS NOT NULL")
    guard = stop_when(
        f"(SELECT SUM(size * (size - 1) / 2) > {MAX_BASKET_PAIRS} FROM (SELECT COUNT(*) AS size FROM __lines GROUP BY basket))",
        f"the baskets hold more than {MAX_BASKET_PAIRS:,} pairs. Use a coarser item_field such as a category, or filter to fewer baskets.",
    )
    rate, squared = "(together / CAST(rarer AS DOUBLE))", MANY_PAIRS_Z * MANY_PAIRS_Z

    def edge(sign: str) -> str:
        return (
            f"(({rate} + {squared / 2} / rarer) {sign} {MANY_PAIRS_Z} * SQRT({rate} * (1 - {rate}) / rarer + {squared / 4} / (rarer * rarer))) "
            f"/ (1 + {squared} / rarer)"
        )

    expected = "(CAST(with_item AS DOUBLE) * with_other / baskets)"
    return (
        f"WITH __lines AS (SELECT DISTINCT {basket} AS basket, CAST({item} AS VARCHAR) AS item FROM {scope.source}{kept}), "
        f"__checked AS (SELECT basket, item FROM __lines WHERE {guard}), "
        "__sizes AS (SELECT item, COUNT(*) AS baskets FROM __lines GROUP BY item), "
        "__all AS (SELECT COUNT(DISTINCT basket) AS baskets FROM __lines), "
        "__both AS (SELECT a.item AS item, b.item AS other_item, COUNT(*) AS together FROM __checked a JOIN __checked b "
        f"ON a.basket = b.basket AND a.item < b.item GROUP BY 1, 2 HAVING COUNT(*) >= {int(ir.min_baskets)}), "
        "__counted AS (SELECT p.item, p.other_item, p.together, s.baskets AS with_item, o.baskets AS with_other, t.baskets, LEAST(s.baskets, o.baskets) AS rarer, GREATEST(s.baskets, o.baskets) / CAST(t.baskets AS DOUBLE) AS usual "
        "FROM __both p JOIN __sizes s ON s.item = p.item JOIN __sizes o ON o.item = p.other_item CROSS JOIN __all t), "
        f"__rated AS (SELECT *, {expected} AS expected, together / {expected} AS lift, "
        f"{edge('-')} / usual AS lift_low, {edge('+')} / usual AS lift_high FROM __counted) "
        "SELECT item, other_item, together AS baskets_together, expected AS expected_by_chance, lift, lift_low, "
        "together / CAST(with_item AS DOUBLE) AS share_of_item_baskets, together / CAST(with_other AS DOUBLE) AS share_of_other_baskets, "
        "with_item AS baskets_with_item, with_other AS baskets_with_other, baskets AS all_baskets, "
        "CASE WHEN lift_low > 1 + 1e-9 THEN 'together more than chance' WHEN lift_high < 1 - 1e-9 THEN 'together less than chance' ELSE 'no clear link' END AS verdict "
        f"FROM __rated ORDER BY lift_low DESC, together DESC, item, other_item LIMIT {limit}"
    )


def _spans(ir: TimeBetweenQueryIR, scope: SkillScope) -> tuple[list[str], bool]:
    start_sql, ctes = scope.date(ir.date_field)
    check_dates = bool(ctes)
    group = f"CAST({scope.field(ir.group_by[0])} AS VARCHAR)" if ir.group_by else "NULL"
    if ir.unit == "hour" and any(scope.arrow_type(f).startswith("date") for f in (ir.date_field, ir.end_date_field) if f):
        raise QueryValidationError("These columns hold dates without a time of day, so use unit day", failed_fields=("unit",))
    if ir.between == "dates":
        raw_end = scope.field(ir.end_date_field)
        end_sql = raw_end if scope.kind(ir.end_date_field) == "date" else f"TRY_CAST({raw_end} AS TIMESTAMPTZ)"
        kept = keep_where(scope.where(ir.filters), f"{start_sql} IS NOT NULL")
        ctes += [
            f"__seen AS (SELECT GREATEST(MAX({start_sql}), COALESCE(MAX({end_sql}), MAX({start_sql}))) AS until FROM {scope.source})",
            f"__spans AS (SELECT {group} AS grp, {start_sql} AS started, {end_sql} AS ended, {raw_end} IS NOT NULL AND {end_sql} IS NULL AS unreadable "
            f"FROM {scope.source}{kept})",
        ]
        return ctes, check_dates
    whole_history(ir.filters, ir.date_field, "time_between")
    entity = scope.field(ir.entity_field)
    if ir.between == "steps":
        step = f"CAST({scope.field(ir.step_field)} AS VARCHAR)"
        where_sql = scope.where(ir.filters)
        scope.params.extend(ir.steps)
        kept = keep_where(where_sql, f"{start_sql} IS NOT NULL", f"{entity} IS NOT NULL", f"{step} IN (?, ?)")
        scope.params.append(ir.steps[0])
        ctes += [
            f"__events AS (SELECT {entity} AS entity, {start_sql} AS at, {step} AS step, {group} AS grp FROM {scope.source}{kept})",
            f"__seen AS (SELECT MAX({start_sql}) AS until FROM {scope.source})",
            "__starts AS (SELECT entity, MIN(at) AS started, ARG_MIN(grp, at) AS grp FROM __events WHERE step = ? GROUP BY entity)",
            "__ends AS (SELECT s.entity, MIN(e.at) AS ended FROM __starts s JOIN __events e ON e.entity = s.entity AND e.at >= s.started AND e.step = ? GROUP BY s.entity)",
            "__spans AS (SELECT s.grp, s.started, e.ended, FALSE AS unreadable FROM __starts s LEFT JOIN __ends e ON e.entity = s.entity)",
        ]
        scope.params.append(ir.steps[1])
        return ctes, check_dates
    kept = keep_where(scope.where(ir.filters), f"{start_sql} IS NOT NULL", f"{entity} IS NOT NULL")
    if ir.order_field:
        order = scope.field(ir.order_field)
        events = f"SELECT {entity} AS entity, MIN({start_sql}) AS at, MIN({group}) AS grp, {order} AS tie FROM {scope.source}{kept} AND {order} IS NOT NULL GROUP BY {entity}, {order}"
    else:
        events = f"SELECT {entity} AS entity, {start_sql} AS at, {group} AS grp, 0 AS tie FROM {scope.source}{kept}"
    first_only = " WHERE place = 1" if ir.between == "first_two" else ""
    ctes += [
        f"__events AS ({events})",
        f"__seen AS (SELECT MAX({start_sql}) AS until FROM {scope.source})",
        "__pairs AS (SELECT grp, at AS started, LEAD(at) OVER (PARTITION BY entity ORDER BY at, tie) AS ended, "
        "ROW_NUMBER() OVER (PARTITION BY entity ORDER BY at, tie) AS place FROM __events)",
        f"__spans AS (SELECT grp, started, ended, FALSE AS unreadable FROM __pairs{first_only})",
    ]
    return ctes, check_dates


def _time_between(ir: TimeBetweenQueryIR, scope: SkillScope, limit: int) -> str:
    start, end = starting_days(ir)
    ctes, check_dates = _spans(ir, scope)
    bounds = []
    if start is not None:
        scope.params.append(as_timestamp(start))
        bounds.append("started >= ?")
    if end is not None:
        scope.params.append(as_timestamp(end if isinstance(end, datetime) else day_after(end, "starting_to")))
        bounds.append("started <= ?" if isinstance(end, datetime) else "started < ?")
    chosen = f" WHERE {' AND '.join(bounds)}" if bounds else ""
    seconds = 3600.0 if ir.unit == "hour" else 86400.0
    zoned = any(scope.kind(f) == "text" or "tz=" in scope.arrow_type(f) for f in (ir.date_field, ir.end_date_field) if f)
    moment = "TIMESTAMPTZ" if zoned else "TIMESTAMP"
    lengths = f"epoch(CAST(COALESCE(s.ended, n.until) AS {moment})) - epoch(CAST(s.started AS {moment}))"
    ctes += [
        f"__chosen AS (SELECT * FROM __spans{chosen})",
        "__marked AS (SELECT *, unreadable OR COALESCE(ended < started, FALSE) AS broken FROM __chosen)",
        f"__lengths AS (SELECT s.grp, ({lengths}) / {seconds} AS length, s.ended IS NOT NULL AS done FROM __marked s CROSS JOIN __seen n "
        "WHERE NOT s.broken)",
        "__ticks AS (SELECT grp, length, COUNT(*) FILTER (WHERE done) AS done, COUNT(*) AS leaving FROM __lengths GROUP BY grp, length)",
        "__risk AS (SELECT grp, length, done, SUM(leaving) OVER (PARTITION BY grp ORDER BY length DESC ROWS UNBOUNDED PRECEDING) AS at_risk FROM __ticks)",
        "__left AS (SELECT grp, length, EXP(SUM(CASE WHEN done >= at_risk THEN -1000.0 ELSE LN(1 - CAST(done AS DOUBLE) / at_risk) END) "
        "OVER (PARTITION BY grp ORDER BY length ROWS UNBOUNDED PRECEDING)) AS still_open FROM __risk)",
        "__cuts AS (SELECT grp, "
        + ", ".join(f"MIN(length) FILTER (WHERE still_open <= {1 - share} + 1e-9) AS p{int(share * 100)}" for share in (0.25, 0.5, 0.75, 0.9))
        + " FROM __left GROUP BY grp)",
        "__counts AS (SELECT grp, COUNT(*) FILTER (WHERE done) AS finished, COUNT(*) FILTER (WHERE NOT done) AS still_open, "
        "AVG(length) FILTER (WHERE done) AS average_finished, MEDIAN(length) FILTER (WHERE done) AS median_finished FROM __lengths GROUP BY grp)",
        "__broken AS (SELECT grp, COUNT(*) FILTER (WHERE broken) AS left_out FROM __marked GROUP BY grp)",
    ]
    grouped = [f"c.grp AS {quote_ident(ir.group_by[0])}"] if ir.group_by else []
    return checked_select(
        ctes,
        [
            *grouped,
            "u.p25",
            "u.p50 AS median",
            "u.p75",
            "u.p90",
            "c.finished",
            "c.still_open",
            "c.median_finished",
            "c.average_finished",
            "b.left_out",
            "CAST(n.until AS DATE) AS observed_until",
        ],
        "__counts c JOIN __cuts u ON u.grp IS NOT DISTINCT FROM c.grp JOIN __broken b ON b.grp IS NOT DISTINCT FROM c.grp CROSS JOIN __seen n",
        "TRUE",
        f" ORDER BY c.finished + c.still_open DESC, c.grp LIMIT {limit}",
        check_dates,
    )


def _new_vs_returning(ir: NewVsReturningQueryIR, scope: SkillScope, limit: int, row_limit: int) -> str:
    require_total(ir.metric, "new_vs_returning")
    whole_history(ir.filters, ir.date_field, "new_vs_returning")
    start, end = starting_days(ir)
    entity = scope.field(ir.entity_field)
    date_sql, ctes = scope.date(ir.date_field)
    check_dates = bool(ctes)
    value = scope.measure(ir.metric, "metric")
    kept = keep_where(scope.where(ir.filters), f"{date_sql} IS NOT NULL", f"{entity} IS NOT NULL")
    step = f"INTERVAL {GRAIN_STEP[ir.grain]}"
    shown = []
    for bound, test in ((start, ">="), (end, "<=")):
        if bound is not None:
            scope.params.append(bound.date() if isinstance(bound, datetime) else bound)
            shown.append(f"period {test} CAST(DATE_TRUNC('{ir.grain}', CAST(? AS DATE)) AS DATE)")
    chosen = f" WHERE {' AND '.join(shown)}" if shown else ""
    ctes += [
        f"__base AS (SELECT {entity} AS entity, CAST({date_sql} AS DATE) AS day, {value} AS v FROM {scope.source}{kept})",
        f"__span AS (SELECT MAX(day) AS last_day, {one_row_per_period('day', ir.grain)} AS whole FROM __base)",
        f"__acts AS (SELECT entity, CAST(DATE_TRUNC('{ir.grain}', day) AS DATE) AS period, COALESCE({total(ir.metric, 'v')}, 0) AS v FROM __base GROUP BY 1, 2)",
        "__marked AS (SELECT period, v, LAG(period) OVER (PARTITION BY entity ORDER BY period) AS before, "
        "LEAD(period) OVER (PARTITION BY entity ORDER BY period) AS after FROM __acts)",
        f"__here AS (SELECT period, COUNT(*) AS active, COUNT(*) FILTER (WHERE before IS NULL) AS new_ones, "
        f"COUNT(*) FILTER (WHERE before = CAST(period - {step} AS DATE)) AS kept_ones, "
        f"COUNT(*) FILTER (WHERE before < CAST(period - {step} AS DATE)) AS back_ones, "
        "COALESCE(SUM(v) FILTER (WHERE before IS NULL), 0) AS new_v, COALESCE(SUM(v) FILTER (WHERE before IS NOT NULL), 0) AS old_v FROM __marked GROUP BY period)",
        f"__gone AS (SELECT CAST(period + {step} AS DATE) AS period, COUNT(*) AS lost FROM __marked "
        f"WHERE after IS DISTINCT FROM CAST(period + {step} AS DATE) GROUP BY 1)",
        f"__periods AS (SELECT CAST(UNNEST(generate_series(MIN(period), MAX(period), {step})) AS DATE) AS period FROM __acts)",
        "__joined_up AS (SELECT p.period, COALESCE(h.active, 0) AS active, COALESCE(h.new_ones, 0) AS new_ones, COALESCE(h.kept_ones, 0) AS kept_ones, "
        "COALESCE(h.back_ones, 0) AS back_ones, COALESCE(g.lost, 0) AS lost, COALESCE(h.new_v, 0) AS new_v, COALESCE(h.old_v, 0) AS old_v, "
        "LAG(COALESCE(h.active, 0)) OVER (ORDER BY p.period) AS active_before "
        "FROM __periods p LEFT JOIN __here h ON h.period = p.period LEFT JOIN __gone g ON g.period = p.period)",
        f"__chosen AS (SELECT *, ROW_NUMBER() OVER (ORDER BY period DESC) AS recency FROM __joined_up{chosen})",
    ]
    alias = ir.metric.alias
    return checked_select(
        ctes,
        [
            "c.period",
            "c.active",
            "c.new_ones AS \"new\"",
            "c.kept_ones AS \"returning\"",
            "c.back_ones AS came_back",
            "c.lost",
            "c.lost / NULLIF(CAST(c.active_before AS DOUBLE), 0) AS lost_share",
            f"c.new_v AS {quote_ident(f'{alias}_from_new')}",
            f"c.old_v AS {quote_ident(f'{alias}_from_earlier')}",
            f"n.whole OR CAST(c.period + {step} - INTERVAL 1 DAY AS DATE) <= n.last_day AS complete",
            "c.period = (SELECT MIN(period) FROM __periods) AS first_in_data",
        ],
        "__chosen c CROSS JOIN __span n",
        f"c.recency <= {limit}",
        f" ORDER BY c.recency > {row_limit}, c.period LIMIT {limit}",
        check_dates,
    )


def _season_pattern(ir: SeasonPatternQueryIR, scope: SkillScope) -> str:
    require_total(ir.metric, "season_pattern")
    grain = CYCLES[ir.cycle]
    step = f"INTERVAL {GRAIN_STEP[grain]}"
    date_sql, ctes = scope.date(ir.date_field)
    check_dates = bool(ctes)
    value = scope.measure(ir.metric, "metric")
    kept = keep_where(scope.where(ir.filters), f"{date_sql} IS NOT NULL")
    ctes += [
        f"__dated AS (SELECT CAST({date_sql} AS DATE) AS day, {value} AS v FROM {scope.source}{kept})",
        f"__span AS (SELECT MIN(day) AS first_day, MAX(day) AS last_day, {one_row_per_period('day', grain)} AS whole FROM __dated)",
        f"__sums AS (SELECT CAST(DATE_TRUNC('{grain}', day) AS DATE) AS period, COALESCE({total(ir.metric, 'v')}, 0) AS v FROM __dated GROUP BY 1)",
        f"__whole AS (SELECT s.period FROM __sums s CROSS JOIN __span n WHERE n.whole OR (s.period >= n.first_day "
        f"AND CAST(s.period + {step} - INTERVAL 1 DAY AS DATE) <= n.last_day))",
        f"__periods AS (SELECT CAST(UNNEST(generate_series(MIN(period), MAX(period), {step})) AS DATE) AS period FROM __whole)",
        "__series AS (SELECT LIST(p.period ORDER BY p.period) AS periods, LIST(CAST(COALESCE(s.v, 0) AS DOUBLE) ORDER BY p.period) AS v "
        "FROM __periods p LEFT JOIN __sums s ON s.period = p.period)",
    ]
    return checked_select(ctes, ["s.periods", "s.v", "n.first_day", "n.last_day"], "__series s CROSS JOIN __span n", "TRUE", "", check_dates)


def _what_if(ir: WhatIfQueryIR, scope: SkillScope, limit: int) -> str:
    require_total(ir.metric, "what_if")
    if ir.per is None and ir.metric.func == AggregateFunction.COUNT and any(c.driver == "rate" for c in ir.changes):
        raise QueryValidationError("A plain count has no rate to change: change its volume, or set per to what it is divided by", failed_fields=("changes", "per"))
    used = ir.changed_columns
    parts = [f"CAST({scope.field(column)} AS VARCHAR) AS d{at}" for at, column in enumerate(used)] or ["NULL AS d0"]
    keys = ", ".join(f"d{at}" for at in range(len(parts)))
    amount = total(ir.metric, scope.measure(ir.metric, "metric"))
    volume = total(ir.per, scope.measure(ir.per, "per")) if ir.per else "COUNT(*)"
    where_sql = scope.where(ir.filters)

    def factor(driver: str) -> str:
        terms = []
        for change in ir.changes:
            if change.driver != driver:
                continue
            grown = repr(1 + change.percent / 100)
            if change.value:
                scope.params.append(change.value)
            terms.append(f"CASE WHEN d{used.index(ir.column_of(change))} = ? THEN {grown} ELSE 1.0 END" if change.value else grown)
        return " * ".join(terms) or "1.0"

    sums = "SUM(amount) AS amount, SUM(volume) AS volume, SUM(new_amount) AS new_amount, SUM(new_volume) AS new_volume"
    breakdowns = "".join(
        f" UNION ALL SELECT {at + 1}, {sql_text(column)}, COALESCE(d{at}, '(blank)'), {sums} FROM __moved GROUP BY d{at}" for at, column in enumerate(used)
    )
    ctes = [
        f"__parts AS (SELECT {', '.join(parts)}, COALESCE({amount}, 0) AS amount, COALESCE({volume}, 0) AS volume FROM {scope.source}{where_sql} GROUP BY {keys})",
        f"__factors AS (SELECT {keys}, amount, volume, {factor('volume')} AS more, {factor('rate')} AS better FROM __parts)",
        f"__moved AS (SELECT {keys}, amount, volume, CAST(amount AS DOUBLE) * CAST(more AS DOUBLE) * CAST(better AS DOUBLE) AS new_amount, "
        "CAST(volume AS DOUBLE) * CAST(more AS DOUBLE) AS new_volume FROM __factors)",
        f"__rows AS (SELECT 0 AS place, '(all)' AS breakdown, '(all)' AS part, {sums} FROM __moved{breakdowns})",
    ]
    guards = []
    for column, value in dict.fromkeys((ir.column_of(c), c.value) for c in ir.changes if c.value):
        scope.params.append(value)
        guards.append(
            stop_when(
                f"(SELECT COUNT(*) FROM __parts WHERE d{used.index(column)} = ?) = 0",
                f"no row has {value!r} in {column}, so nothing would change. Use a value as the dataset spells it.",
            )
        )
    shown = "breakdown AS \"column\", part" if len(used) > 1 else f"part AS {quote_ident(used[0] if used else 'part')}"
    return (
        f"WITH {', '.join(ctes)} SELECT {shown}, amount AS baseline, new_amount AS scenario, new_amount - amount AS change, "
        "(new_amount - amount) / NULLIF(ABS(CAST(amount AS DOUBLE)), 0) AS growth, volume AS baseline_volume, new_volume AS scenario_volume, "
        "CAST(amount AS DOUBLE) / NULLIF(volume, 0) AS baseline_rate, new_amount / NULLIF(new_volume, 0) AS scenario_rate "
        f"FROM __rows WHERE {' AND '.join(guards) or 'TRUE'} ORDER BY place, ABS(new_amount - amount) DESC, amount DESC, part LIMIT {limit}"
    )


def compile_skill(ir: SkillQueryIR, scope: SkillScope) -> SkillSql:
    row_limit = min(ir.limit, scope.max_rows) if isinstance(ir, _LISTED) else scope.max_rows
    limit = row_limit + 1
    if isinstance(ir, CompareGroupsQueryIR):
        sql = _compare_groups(ir, scope)
    elif isinstance(ir, CorrelationQueryIR):
        sql = _correlation(ir, scope)
    elif isinstance(ir, ConcentrationQueryIR):
        sql = _concentration(ir, scope)
    elif isinstance(ir, RfmSegmentsQueryIR):
        sql = _rfm_segments(ir, scope)
    elif isinstance(ir, BoughtTogetherQueryIR):
        sql = _bought_together(ir, scope, limit)
    elif isinstance(ir, TimeBetweenQueryIR):
        sql = _time_between(ir, scope, limit)
    elif isinstance(ir, NewVsReturningQueryIR):
        sql = _new_vs_returning(ir, scope, limit, row_limit)
    elif isinstance(ir, WhatIfQueryIR):
        sql = _what_if(ir, scope, limit)
    elif isinstance(ir, AdjustedEffectsQueryIR):
        sql = adjusted_effects(ir, scope)
    elif isinstance(ir, SeasonPatternQueryIR):
        sql = _season_pattern(ir, scope)
    else:
        sql = lifetime_value(ir, scope)
    return SkillSql(sql, f"{ir.operation}_v1", row_limit)
