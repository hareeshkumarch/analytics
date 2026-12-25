import math
from collections.abc import Sequence

MILLISECONDS_PER_SECOND = 1_000
NANOSECONDS_PER_MILLISECOND = 1_000_000
MILLISECOND_PRECISION = 3
P50, P95, P99 = 50, 95, 99
PERCENT_SCALE = 100


def percentiles(values: Sequence[float], *ranks: int) -> dict[str, float]:
    ordered = sorted(values)
    if not ordered or any(not math.isfinite(value) or value < 0 for value in ordered):
        raise ValueError("Expected finite, nonnegative latency samples")
    if any(not 0 < rank <= PERCENT_SCALE for rank in ranks):
        raise ValueError("Invalid percentile rank")
    return {
        f"p{rank}": ordered[math.ceil(rank * len(ordered) / PERCENT_SCALE) - 1] for rank in ranks
    }


def p95(values: Sequence[float]) -> float:
    return percentiles(values, P95)[f"p{P95}"]
