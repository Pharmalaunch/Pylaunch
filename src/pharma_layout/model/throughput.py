"""Whether a machine's rated hour may be divided into the plant's daily demand.

Step 3 §8.5 in one function. A rate is only comparable to a demand when the two
count the same thing, and the vendor cache records the unit as a typed field
with a small controlled vocabulary -- eight distinct values across the tracked
188 records -- so this is a lookup over that value rather than a reading of the
prose beside it.

That distinction is the whole point. Three separate attempts to recover the unit
from the capacity display went wrong, each producing a number that looked like an
answer: an instrument's readability became a throughput, a litres-per-hour skid
qualified on the word "vials" from the other end of its sentence, and a
palletizer's cases were divided into a demand counted in vials. None of those was
a parsing bug that better parsing would have fixed. The unit was already known
one stage upstream and was being thrown away.

**An unrecognised unit is reported, never assumed comparable.** A new unit
appearing in the cache is a question, and answering it by dividing is how the
first three of these got in.

It lives in ``model`` rather than beside either consumer because both the
planning package and the SOP set ask it, and a copy in each is two answers to
one question -- which is the shape of the defect this module exists to close.
"""

from __future__ import annotations

from typing import Final

from pharma_layout.config.resolved import ResolvedConfig

__all__ = ["AGGREGATE", "BULK", "PRODUCTION", "UNKNOWN", "classify_unit", "is_comparable"]

#: Counts the same thing the daily demand counts, so it may be divided into it.
PRODUCTION: Final = "production"
#: A real rate on a volume or mass basis the demand does not share.
BULK: Final = "bulk"
#: Counts packs, with no stated units per pack to convert by.
AGGREGATE: Final = "aggregate"
#: In none of the declared lists. Reported rather than guessed at.
UNKNOWN: Final = "unknown"


def classify_unit(unit: str | None, config: ResolvedConfig) -> str:
    """Which of the four classes a stated throughput unit falls into."""
    if unit is None or not unit.strip():
        return UNKNOWN
    wanted = unit.strip().casefold()
    for name in (PRODUCTION, BULK, AGGREGATE):
        declared = {str(u).casefold() for u in config.seq(f"throughput.{name}")}
        if wanted in declared:
            return name
    return UNKNOWN


def is_comparable(unit: str | None, config: ResolvedConfig) -> bool:
    """Whether a rate in this unit may be divided into the daily demand."""
    return classify_unit(unit, config) == PRODUCTION
