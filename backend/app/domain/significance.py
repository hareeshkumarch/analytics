import math
from collections.abc import Callable
from dataclasses import dataclass
from statistics import NormalDist

CONFIDENCE = 0.95
POWER = 0.8
MIN_GROUP_SIZE = 10
MIN_EXPECTED_OUTCOMES = 5
MIN_CORRELATION_POINTS = 10
FEWEST_INDEPENDENT = 4
WEAK_LINK = 0.1
MODERATE_LINK = 0.3
STRONG_LINK = 0.6
RANK_GAP = 0.3
REAL = "real difference"
NOT_SHOWN = "no clear difference"
TOO_THIN = "too little data"
NO_SPREAD = "values never vary"
_NORMAL = NormalDist()
_CLOSE_ENOUGH = 1e-14
_BISECTIONS = 200


@dataclass(frozen=True, slots=True)
class Sample:
    size: int
    mean: float
    variance: float


@dataclass(frozen=True, slots=True)
class Comparison:
    difference: float
    lower: float | None
    upper: float | None
    p_value: float | None
    verdict: str
    sample_needed: int | None


@dataclass(frozen=True, slots=True)
class Link:
    lower: float | None
    upper: float | None
    p_value: float | None
    verdict: str


def _beta_fraction(a: float, b: float, x: float) -> float:
    tiny = 1e-300
    c, d = 1.0, 1.0 - (a + b) * x / (a + 1.0)
    d = 1.0 / (d if abs(d) > tiny else tiny)
    total = d
    for m in range(1, 1000):
        for numerator in (
            m * (b - m) * x / ((a + 2 * m - 1) * (a + 2 * m)),
            -(a + m) * (a + b + m) * x / ((a + 2 * m) * (a + 2 * m + 1)),
        ):
            d = 1.0 + numerator * d
            d = 1.0 / (d if abs(d) > tiny else tiny)
            c = 1.0 + numerator / c
            c = c if abs(c) > tiny else tiny
            total *= d * c
        if abs(d * c - 1.0) < _CLOSE_ENOUGH:
            break
    return total


def _beta_share(a: float, b: float, x: float) -> float:
    if x <= 0.0 or x >= 1.0:
        return 0.0 if x <= 0.0 else 1.0
    front = math.exp(math.lgamma(a + b) - math.lgamma(a) - math.lgamma(b) + a * math.log(x) + b * math.log1p(-x))
    if x < (a + 1.0) / (a + b + 2.0):
        return front * _beta_fraction(a, b, x) / a
    return 1.0 - front * _beta_fraction(b, a, 1.0 - x) / b


def t_two_sided(t: float, freedom: float) -> float:
    return _beta_share(freedom / 2.0, 0.5, freedom / (freedom + t * t))


def f_upper(ratio: float, between: float, within: float) -> float:
    return _beta_share(within / 2.0, between / 2.0, within / (within + between * ratio))


def _solve(rises: Callable[[float], float], target: float, low: float, high: float) -> float:
    for _ in range(_BISECTIONS):
        middle = (low + high) / 2.0
        if rises(middle) < target:
            low = middle
        else:
            high = middle
    return (low + high) / 2.0


def t_critical(two_sided: float, freedom: float) -> float:
    high = 2.0
    while t_two_sided(high, freedom) > two_sided:
        high *= 2.0
    return _solve(lambda t: -t_two_sided(t, freedom), -two_sided, 0.0, high)


def _verdict(lower: float, upper: float) -> str:
    return REAL if lower > 0 or upper < 0 else NOT_SHOWN


def _needed(spread: float, difference: float, tests: int) -> int | None:
    if not difference:
        return None
    reach = _NORMAL.inv_cdf(1 - (1 - CONFIDENCE) / tests / 2) + _NORMAL.inv_cdf(POWER)
    return math.ceil(reach * reach * spread / (difference * difference))


def compare_averages(sample: Sample, baseline: Sample, tests: int = 1) -> Comparison:
    difference = sample.mean - baseline.mean
    needed = _needed(sample.variance + baseline.variance, difference, tests)
    if min(sample.size, baseline.size) < MIN_GROUP_SIZE:
        return Comparison(difference, None, None, None, TOO_THIN, needed)
    parts = sample.variance / sample.size, baseline.variance / baseline.size
    squared = sum(parts)
    if not squared:
        return Comparison(difference, None, None, None, NO_SPREAD, None)
    freedom = squared * squared / (parts[0] ** 2 / (sample.size - 1) + parts[1] ** 2 / (baseline.size - 1))
    error = math.sqrt(squared)
    reach = t_critical((1 - CONFIDENCE) / tests, freedom) * error
    lower, upper = difference - reach, difference + reach
    p_value = min(1.0, tests * t_two_sided(difference / error, freedom))
    return Comparison(difference, lower, upper, p_value, _verdict(lower, upper), needed)


def _wilson(successes: float, size: int, z: float) -> tuple[float, float]:
    rate, squared = successes / size, z * z
    centre = (rate + squared / (2 * size)) / (1 + squared / size)
    reach = z * math.sqrt(rate * (1 - rate) / size + squared / (4 * size * size)) / (1 + squared / size)
    return centre - reach, centre + reach


def compare_rates(sample: Sample, baseline: Sample, tests: int = 1) -> Comparison:
    p1, p0, n1, n0 = sample.mean, baseline.mean, sample.size, baseline.size
    difference = p1 - p0
    needed = _needed(p1 * (1 - p1) + p0 * (1 - p0), difference, tests)
    pooled = (p1 * n1 + p0 * n0) / (n1 + n0) if n1 + n0 else 0.0
    if min(n1, n0) * min(pooled, 1 - pooled) < MIN_EXPECTED_OUTCOMES:
        return Comparison(difference, None, None, None, TOO_THIN, needed)
    z = _NORMAL.inv_cdf(1 - (1 - CONFIDENCE) / tests / 2)
    (low1, high1), (low0, high0) = _wilson(p1 * n1, n1, z), _wilson(p0 * n0, n0, z)
    lower = difference - math.sqrt((p1 - low1) ** 2 + (high0 - p0) ** 2)
    upper = difference + math.sqrt((high1 - p1) ** 2 + (p0 - low0) ** 2)
    error = math.sqrt(pooled * (1 - pooled) * (1 / n1 + 1 / n0))
    p_value = min(1.0, tests * 2 * _NORMAL.cdf(-abs(difference) / error))
    return Comparison(difference, lower, upper, p_value, _verdict(lower, upper), needed)


def _strength(correlation: float) -> str:
    size = abs(correlation)
    strength = "strong" if size >= STRONG_LINK else "moderate" if size >= MODERATE_LINK else "weak"
    return f"{strength}, {'same direction' if correlation > 0 else 'opposite directions'}"


def link(
    correlation: float | None, points: int, tests: int = 1, ranks: float | None = None, levels: float | None = None, independent: float | None = None
) -> Link:
    counted = points if independent is None else independent
    if points < MIN_CORRELATION_POINTS or counted <= FEWEST_INDEPENDENT:
        return Link(None, None, None, TOO_THIN)
    if correlation is None or not math.isfinite(correlation):
        return Link(None, None, None, NO_SPREAD)
    bounded = max(-1 + 1e-12, min(1 - 1e-12, correlation))
    reach = _NORMAL.inv_cdf(1 - (1 - CONFIDENCE) / tests / 2) / math.sqrt(counted - 3)
    lower, upper = math.tanh(math.atanh(bounded) - reach), math.tanh(math.atanh(bounded) + reach)
    t = bounded * math.sqrt((counted - 2) / (1 - bounded * bounded))
    p_value = min(1.0, tests * t_two_sided(t, counted - 2))
    real = lower > 0 or upper < 0
    if real and ranks is not None and abs(correlation - ranks) >= RANK_GAP:
        verdict = "driven by a few extreme values"
    elif real and abs(correlation) >= WEAK_LINK:
        verdict = _strength(correlation)
    elif levels is not None and abs(levels) >= MODERATE_LINK:
        verdict = "only a shared trend"
    else:
        verdict = "no clear link"
    return Link(lower, upper, p_value, verdict)
