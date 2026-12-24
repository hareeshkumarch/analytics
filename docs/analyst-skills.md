# Analyst skills

A skill is a typed query kind: the model picks it by the question and fills typed fields, code checks the fields, compiles them to
one read-only query and works out the figures. `query_guide.py` holds one line per kind that says which question it answers; the
parameter lists the model sees are generated from the parser, so the two can't drift apart (`test_skill_results.py`).

`orchestration.md` describes trends, forecasts, anomalies, cohorts and funnels. These are the others:

| Skill | A question it answers | What it needs |
|---|---|---|
| `compare_groups` | Does the new checkout really convert better than the old one? | `group_field`, `groups` (the one to compare against first), `metric` or `success`, `entity_field` when a person has several rows, `per` for a ratio of two totals such as revenue per session |
| `adjusted_effects` | Does a discount still help once deals of the same size are compared? What matters most for order value? | 2 to 5 `factors`, `metric` (an average) or `success`, `entity_field` when a person has several rows |
| `correlation` | Do weeks with more ad spend bring more signups? | 2 to 5 `metrics`, and `date_field` with `grain`, or `entity_field`, or neither for one point per row |
| `correlation` with `max_delay` | Do more demos bring more contracts some weeks later? | exactly two `metrics`, the one that may act first in front, `date_field`, `grain` |
| `concentration` | What share of revenue comes from the top 10% of customers? | `entity_field`, `metric`, optional `top_shares` |
| `rfm_segments` | Which customers bought a lot and have gone quiet? | `entity_field`, `date_field`, `metric`, `order_field` when an order has several rows |
| `bought_together` | What do people buy together? | `basket_field`, `item_field`, optional `min_baskets` |
| `time_between` | How long does a ticket take to close? How long until the second order? | `between` (`dates`, `next`, `first_two`, `steps`) and its fields |
| `new_vs_returning` | How many buyers were new last month, and how many did we lose? | `entity_field`, `date_field`, `grain`, optional `metric` |
| `lifetime_value` | What does a customer bring in over the first year? | `entity_field`, `date_field`, `metric` (a sum or count), `periods`, optional `grain` and one `group_by` |
| `season_pattern` | Do we sell more on weekends? | `date_field`, `metric` (a sum or count), `cycle`: `day_of_week`, `month_of_year` or `quarter_of_year` |
| `what_if` | What if web orders grew 10% and prices fell 5%? | `metric`, `changes` (`driver` volume or rate, `percent`, optional `value`), optional `per` and `dimension_field` |
| `trend` with `compare_year` | How did each month do against the same month last year? | `starting_from` for the first period shown |

## How the figures are worked out, and what stops a wrong one

**compare_groups.** Averages use Welch's t interval, rates (values that are all 0 or 1, or `success`) Newcombe's interval with a pooled
z test. With `entity_field`, each entity gives one value, so a person with fifty visits counts once; without it the
result carries a caution that every row counts on its own. With `per`, the value is a ratio of two totals (all revenue over all sessions in the group), and its range comes from the delta method on each entity's own totals: with R the group's ratio, the variance of y − R·x over entities, divided by their number and the squared mean of x. A few heavy entities then can't make a difference look surer than it is, and the result says that this is the ratio of totals, not the average of each entity's ratio. Confidence is 95% over all
comparisons in the query (Bonferroni). Fewer than 10 values per group, or fewer than 5 expected yes or no outcomes, gives
`too little data` and no interval. `size_needed` is the size per group that would show a difference this large four times in five.
An entity in more than one group is left out and counted; when that is more than a tenth of them, the query is refused.

**correlation.** Over time, the changes from one finished period to the next are compared, never across a gap, because two growing
series correlate whatever they are; `correlation_of_levels` shows the plain value beside it. The interval is Fisher's, corrected for
the number of pairs. The verdict falls back to `driven by a few extreme values` when the rank correlation disagrees by 0.3 or more,
and to `only a shared trend` when only the levels move together. Fewer than 10 points gives `too little data`. A series that echoes itself
from one period to the next holds fewer independent points than it has rows, so the range uses Bartlett's effective number of them. On
pairs of unrelated growing series that brought false alarms from 11.5% down to about 5%, the rate a 95% test should have.

**correlation with max_delay.** The second metric is taken 0 to `max_delay` periods after the first, one line per delay, and the range is corrected
for having looked at all of them. `strongest` marks one delay, and only when its link holds up; when none does, the result says so. Unrelated
series set off a delay about 4% of the time.

**adjusted_effects.** A least-squares fit with every level of every factor, so each `adjusted_difference` is what is left of the plain one once the
other factors are held equal. Ranges use HC3 errors, which stay right when groups vary by different amounts, at 95% over all lines together. A numeric factor with
more than 12 values is cut into five bands of equal size; text levels with fewer than 10 rows go to `(other)`. Two factors that follow from each other are refused, and
so are dates. The notes say when an effect turns around against its plain difference and when its size changes with the other factors. It does not prove a
cause: what is not named as a factor is not held equal.

**concentration.** Every entity is ranked, not only the rows that fit in a result. The tiers are nested, so `calculate` refuses to add them up.
Rows without an entity are left out and reported; a total that is zero or negative is refused.

**rfm_segments.** Recency, frequency and spend are scored 1 to 5 by percentile rank, so equal values always get equal scores. Recency
4 or 5 is recent, 3 is slowing down, 1 or 2 is quiet; frequency and spend together of 8 or more make a big buyer. Scores are taken on
the newest date in the rows unless `as_of` is given, never on today's date.

**bought_together.** Pairs are ranked by the low end of a 99.7% range of their lift, so neither popular items nor a pair seen six
times comes first by luck. An item counts once per basket. More than 5 million pairs is refused with a coarser item as the way out.

**time_between.** The quantiles are Kaplan-Meier estimates: what is still open counts for as long as it has been waiting. A quantile that has
not been reached is blank. Rows that end before they start are left out and counted.

**new_vs_returning.** New means the first row in the whole table. The first period has no history and is marked `first_in_data`; a period that
is not over is marked `complete: false`.

**lifetime_value.** The value so far is the sum of what a customer brings in per period since its own first row, and each period averages only
the customers followed through all of it, so a customer from last week does not pull the first year down. It stops where fewer than 20 have been
followed, and never carries a line further. The range counts each customer once, over all of its periods.

**season_pattern.** Each day, month or quarter is added up, with 0 where there are no rows, and a first or last period that is not whole is left out. A line for the trend and one term per part of the cycle are fitted together, after one Cochrane–Orcutt step that allows for neighbouring periods moving together; the F test of the cycle terms gives the p value. effect is each part against the average, and the parts add up to 0. It needs two full cycles. On simulated series with no cycle, with or without a trend and an echo, about 1 in 20 is marked as a pattern, as it should be.

**what_if.** A total is volume times rate per value of `dimension_field`. A change to one value moves only that part, so the blended rate moves
with the mix. A change can name its own column with `field_id`, so web orders up and North prices down go in one run: the total is worked out
per combination of the columns used, so the two multiply in the rows they share, and each column gets its own breakdown that adds up to `(all)`. A value that is not in the data is refused. It is arithmetic on the data, not a prediction.

**compare_year.** The year-ago figure of a period that is not over counts only the same days a year earlier. Days and weeks compare with 52 weeks before.

`new_vs_returning`, `time_between`, `lifetime_value` and `compare_year` need rows from before the period shown, so a filter on their date column is
refused with `starting_from` as the way out. A dashboard card keeps that range rolling.

Each result carries `method`, one or two sentences on what the method assumes, and `cautions` about this data (too few values, a period
that is not over, rows left out). The model gets the cautions and how to read the columns; the person sees both under the answer, in the
evidence panel and on a dashboard card. The data policy applies as for any query: a grouping that names single records is withheld.
