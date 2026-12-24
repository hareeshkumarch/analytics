from collections.abc import Mapping, Sequence
from statistics import correlation

LONGEST_ECHO = 14
Series = Mapping[int, float]


def changes(values: Series) -> dict[int, float]:
    return {at: value - values[at - 1] for at, value in values.items() if at - 1 in values}


def lined_up(first: Series, second: Series, delay: int = 0) -> tuple[list[float], list[float]]:
    shared = [at for at in first if at + delay in second]
    return [first[at] for at in shared], [second[at + delay] for at in shared]


def correlated(first: Sequence[float], second: Sequence[float]) -> float | None:
    if len(first) < 2 or min(first) == max(first) or min(second) == max(second):
        return None
    return correlation(first, second)


def ranks(values: Sequence[float]) -> list[float]:
    order = sorted(range(len(values)), key=values.__getitem__)
    found = [0.0] * len(values)
    start = 0
    while start < len(order):
        end = start
        while end + 1 < len(order) and values[order[end + 1]] == values[order[start]]:
            end += 1
        for place in order[start : end + 1]:
            found[place] = (start + end) / 2 + 1
        start = end + 1
    return found


def independent_points(first: Series, second: Series, points: int) -> float:
    shared = 0.0
    for echo in range(1, min(LONGEST_ECHO, points // 4) + 1):
        one, other = correlated(*lined_up(first, first, echo)), correlated(*lined_up(second, second, echo))
        if one is not None and other is not None:
            shared += (1 - echo / points) * one * other
    return points / max(1.0, 1 + 2 * shared)
