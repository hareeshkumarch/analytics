from datetime import datetime

from app.adapters.query.skill_scope import SkillScope, keep_where, require_total, starting_days, total, whole_history
from app.adapters.query.sql_text import GRAIN_STEP, checked_select, one_row_per_period, quote_ident
from app.domain.skill_ir import LifetimeValueQueryIR

FEWEST_FOLLOWED = 20


def lifetime_value(ir: LifetimeValueQueryIR, scope: SkillScope) -> str:
    require_total(ir.metric, "lifetime_value")
    whole_history(ir.filters, ir.date_field, "lifetime_value")
    start, end = starting_days(ir)
    entity = scope.field(ir.entity_field)
    group = f"COALESCE(CAST({scope.field(ir.group_by[0])} AS VARCHAR), '(blank)')" if ir.group_by else "''"
    date_sql, ctes = scope.date(ir.date_field)
    check_dates = bool(ctes)
    value = scope.measure(ir.metric, "metric")
    rows = keep_where(scope.where(ir.filters), f"{date_sql} IS NOT NULL", f"{entity} IS NOT NULL")
    begun = []
    for bound, test in ((start, ">="), (end, "<=")):
        if bound is not None:
            scope.params.append(bound.date() if isinstance(bound, datetime) else bound)
            begun.append(f"first_day {test} CAST(? AS DATE)")
    chosen = f" WHERE {' AND '.join(begun)}" if begun else ""
    step = GRAIN_STEP[ir.grain]
    ctes += [
        f"__base AS (SELECT {entity} AS entity, CAST({date_sql} AS DATE) AS day, {group} AS grp, {value} AS v FROM {scope.source}{rows})",
        f"__until AS (SELECT CASE WHEN {one_row_per_period(f'CAST({date_sql} AS DATE)', ir.grain)} THEN CAST(MAX(CAST({date_sql} AS DATE)) + INTERVAL {step} AS DATE) "
        f"ELSE CAST(MAX(CAST({date_sql} AS DATE)) + INTERVAL 1 DAY AS DATE) END AS day FROM {scope.source} WHERE {date_sql} IS NOT NULL)",
        "__firsts AS (SELECT entity, MIN(day) AS first_day, ARG_MIN(grp, ROW(day, grp)) AS grp FROM __base GROUP BY entity)",
        f"__people AS (SELECT f.entity, f.first_day, f.grp, DATE_SUB('{ir.grain}', f.first_day, u.day) AS followed FROM __firsts f CROSS JOIN __until u{chosen})",
        f"__spent AS (SELECT p.entity, DATE_SUB('{ir.grain}', p.first_day, b.day) AS age, {total(ir.metric, 'b.v')} AS v FROM __base b JOIN __people p ON p.entity = b.entity GROUP BY 1, 2)",
        f"__ages AS (SELECT entity, grp, followed, UNNEST(RANGE(0, LEAST(followed, {int(ir.periods)}))) AS age FROM __people)",
        "__cells AS (SELECT a.entity, a.grp, a.followed, a.age, CAST(COALESCE(s.v, 0) AS DOUBLE) AS v FROM __ages a LEFT JOIN __spent s ON s.entity = a.entity AND s.age = a.age)",
        "__means AS (SELECT grp, age, COUNT(*) AS size, AVG(v) AS mean FROM __cells GROUP BY grp, age)",
        "__pulls AS (SELECT c.grp, c.age, c.age + 1 = c.followed AS last, SUM((c.v - m.mean) / m.size) OVER (PARTITION BY c.entity ORDER BY c.age) AS pull "
        "FROM __cells c JOIN __means m ON m.grp = c.grp AND m.age = c.age)",
        "__spread AS (SELECT grp, age, SUM(pull * pull) AS here, COALESCE(SUM(pull * pull) FILTER (WHERE last), 0) AS leaving FROM __pulls GROUP BY grp, age)",
        "__summed AS (SELECT m.grp, m.age, m.size, m.mean, SUM(m.mean) OVER w AS so_far, s.here + SUM(s.leaving) OVER w - s.leaving AS spread "
        "FROM __means m JOIN __spread s ON s.grp = m.grp AND s.age = m.age WINDOW w AS (PARTITION BY m.grp ORDER BY m.age ROWS UNBOUNDED PRECEDING))",
        "__groups AS (SELECT grp, COUNT(*) AS everyone, MIN(first_day) AS first_day FROM __people GROUP BY grp)",
    ]
    named = [f"s.grp AS {quote_ident(ir.group_by[0])}"] if ir.group_by else []
    return checked_select(
        ctes,
        [
            *named,
            "s.age + 1 AS periods_followed",
            "s.size AS followed",
            "g.everyone",
            f"s.mean AS {quote_ident(f'{ir.metric.alias}_in_period')}",
            "s.so_far AS value_so_far",
            "SQRT(s.spread) AS error",
            "(SELECT MIN(day) FROM __base) AS data_start",
            "(SELECT MIN(first_day) FROM __people) AS first_day",
        ],
        "__groups g LEFT JOIN __summed s ON s.grp = g.grp",
        f"s.size >= {FEWEST_FOLLOWED}",
        " ORDER BY g.everyone DESC, g.grp, s.age",
        check_dates,
    )
