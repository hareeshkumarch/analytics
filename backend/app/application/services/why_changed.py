"""Why a figure changed between two periods: a Kitagawa decomposition of the change across the values of a column.

A ratio R = sum(n) / sum(d) is a share-weighted average of segment rates, so its change splits exactly into a mix
effect (segments gaining or losing share of the denominator) and a rate effect (segment rates moving). A total T = sum(n)
splits per segment into a volume effect (more or fewer rows) and a rate effect (value per row). Both use the symmetric
form, averaging the two periods, so the effects add up to the change with nothing left over.
"""

from dataclasses import dataclass
from decimal import Decimal
from typing import Literal

ZERO = Decimal(0)
HALF = Decimal("0.5")
SMALL_SEGMENTS = "(small segments)"
BLANK_SEGMENT = "(blank)"
ALL_SEGMENTS = "(all)"
# A column explains the change when a segment moved at least this share of the change beyond what its size gives it,
# or when shifting shares between segments (mix) carry at least this share.
EXPLAINS_SHARE = Decimal("0.25")
# A segment is listed as a driver when it moved at least this share of the change beyond its size.
DRIVER_SHARE = Decimal("0.1")
MAX_DRIVERS = 10

Kind = Literal["ratio", "total"]


@dataclass(frozen=True, slots=True)
class Segment:
    label: str
    previous_numerator: Decimal
    current_numerator: Decimal
    previous_weight: Decimal
    current_weight: Decimal


@dataclass(frozen=True, slots=True)
class SegmentEffect:
    label: str
    previous: Decimal | None
    current: Decimal | None
    previous_weight: Decimal
    current_weight: Decimal
    shift_effect: Decimal
    rate_effect: Decimal
    beyond_size: Decimal

    @property
    def effect(self) -> Decimal:
        return self.shift_effect + self.rate_effect


@dataclass(frozen=True, slots=True)
class DimensionVerdict:
    dimension: str
    previous: Decimal
    current: Decimal
    shift_effect: Decimal
    rate_effect: Decimal
    shift_share: Decimal
    concentration: Decimal
    explains: bool
    finding: str
    segments: tuple[SegmentEffect, ...]

    @property
    def change(self) -> Decimal:
        return self.current - self.previous


def _ratio(numerator: Decimal, denominator: Decimal) -> Decimal | None:
    return numerator / denominator if denominator else None


def pooled(segments: list[Segment], min_share: Decimal) -> list[Segment]:
    previous_total = sum((s.previous_weight for s in segments), ZERO)
    current_total = sum((s.current_weight for s in segments), ZERO)

    def small(s: Segment) -> bool:
        previous = s.previous_weight / previous_total if previous_total else ZERO
        current = s.current_weight / current_total if current_total else ZERO
        return max(previous, current) < min_share

    kept = [s for s in segments if not small(s)]
    tiny = [s for s in segments if small(s)]
    if len(tiny) < 2:
        return segments
    return [
        *kept,
        Segment(
            SMALL_SEGMENTS,
            sum((s.previous_numerator for s in tiny), ZERO),
            sum((s.current_numerator for s in tiny), ZERO),
            sum((s.previous_weight for s in tiny), ZERO),
            sum((s.current_weight for s in tiny), ZERO),
        ),
    ]


def _ratio_effects(segments: list[Segment]) -> tuple[Decimal, Decimal, list[SegmentEffect]]:
    weight0 = sum((s.previous_weight for s in segments), ZERO)
    weight1 = sum((s.current_weight for s in segments), ZERO)
    total0 = sum((s.previous_numerator for s in segments), ZERO) / weight0
    total1 = sum((s.current_numerator for s in segments), ZERO) / weight1
    change = total1 - total0
    effects = []
    for s in segments:
        share0, share1 = s.previous_weight / weight0, s.current_weight / weight1
        rate0, rate1 = _ratio(s.previous_numerator, s.previous_weight), _ratio(s.current_numerator, s.current_weight)
        if rate0 is not None and rate1 is not None:
            mix = (share1 - share0) * (rate0 + rate1) * HALF
            rate = (rate1 - rate0) * (share0 + share1) * HALF
        else:
            mix, rate = share1 * (rate1 or ZERO) - share0 * (rate0 or ZERO), ZERO
        even = change * (share0 + share1) * HALF
        effects.append(SegmentEffect(s.label, rate0, rate1, share0, share1, mix, rate, mix + rate - even))
    return total0, total1, effects


def _total_effects(segments: list[Segment]) -> tuple[Decimal, Decimal, list[SegmentEffect]]:
    total0 = sum((s.previous_numerator for s in segments), ZERO)
    total1 = sum((s.current_numerator for s in segments), ZERO)
    growth = (total1 - total0) / total0 if total0 else None
    effects = []
    for s in segments:
        rate0, rate1 = _ratio(s.previous_numerator, s.previous_weight), _ratio(s.current_numerator, s.current_weight)
        if rate0 is not None and rate1 is not None:
            volume = (s.current_weight - s.previous_weight) * (rate0 + rate1) * HALF
            rate = (rate1 - rate0) * (s.previous_weight + s.current_weight) * HALF
        else:
            volume, rate = s.current_numerator - s.previous_numerator, ZERO
        even = growth * s.previous_numerator if growth is not None else ZERO
        effects.append(
            SegmentEffect(s.label, s.previous_numerator, s.current_numerator, s.previous_weight, s.current_weight, volume, rate, volume + rate - even)
        )
    return total0, total1, effects


def decompose(kind: Kind, dimension: str, segments: list[Segment], min_share: Decimal) -> DimensionVerdict:
    grouped = pooled(segments, min_share)
    previous, current, effects = (_ratio_effects if kind == "ratio" else _total_effects)(grouped)
    change = current - previous
    shift = sum((e.shift_effect for e in effects), ZERO)
    rate = sum((e.rate_effect for e in effects), ZERO)
    if not change:
        ranked = tuple(sorted(effects, key=lambda e: (-abs(e.beyond_size), e.label)))
        return DimensionVerdict(dimension, previous, current, shift, rate, ZERO, ZERO, False, "no change to explain", ranked)
    ranked = tuple(sorted(effects, key=lambda e: (-_pushed(e, change), e.label)))
    concentration = max(ZERO, _pushed(ranked[0], change)) / abs(change) if ranked else ZERO
    shift_share = abs(shift) / abs(change)
    mixes = kind == "ratio" and shift_share >= EXPLAINS_SHARE
    concentrated = concentration >= EXPLAINS_SHARE
    if mixes and concentrated:
        finding = "explains: shares moved between values, and some values moved far more than their size"
    elif mixes:
        finding = "explains: shares moved between values"
    elif concentrated:
        finding = f"explains: concentrated in {ranked[0].label}" + (" and others" if len(ranked) > 1 and _pushed(ranked[1], change) >= DRIVER_SHARE * abs(change) else "")
    else:
        finding = "ruled out: the change is spread evenly across its values"
    return DimensionVerdict(dimension, previous, current, shift, rate, shift_share, concentration, mixes or concentrated, finding, ranked)


def _pushed(effect: SegmentEffect, change: Decimal) -> Decimal:
    return effect.beyond_size if change > 0 else -effect.beyond_size


def drivers(verdicts: list[DimensionVerdict]) -> list[tuple[str, SegmentEffect]]:
    found = [
        (v.dimension, e)
        for v in verdicts
        if v.explains
        for e in v.segments
        if _pushed(e, v.change) >= DRIVER_SHARE * abs(v.change)
    ]
    return sorted(found, key=lambda pair: (-abs(pair[1].beyond_size), pair[0], pair[1].label))[:MAX_DRIVERS]
