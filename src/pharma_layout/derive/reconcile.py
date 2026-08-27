"""How many machines there actually are, before anything is sized or drawn.

§8e fixes the order and names this step in it:

    resolve and lock each physical equipment unit first; normalize units;
    reconcile quantity at plant level; preserve every positive non-zero vendor
    dimension exactly; construct the physical body ... then solve room geometry.
                                                                         -- §8e

It did not exist, so both halves of the pipeline improvised one. `derive/
dimensions.py` deduplicated a room's records by category and footprint, which is
§8b -- "where a single plant equipment requirement legitimately serves several
source records, streams or products, it is installed once and its room is
designed once, at the plant-level installed quantity". `derive/placement.py`
modelled one body per record, which is §16a -- "for quantities greater than one,
model every physical unit unless the input explicitly establishes one integrated
assembly".

Both are the specification. Neither is all of it, and with nothing between them
they disagreed by six: `R-18` on the supplied matrix was sized for one machine
and had six drawn in it, a 7.5 m arrangement in a 3.4 m room. The disagreement
was invisible while a room held one operation and became structural the moment
rooms were grouped by function, because that is what puts the same machine's
rows from several streams into one room.

**The key is the category and the footprint together.** "Recorded twice" is a
claim that two rows describe one machine, and two rows stating different sizes
refute it: whatever they are, they are not the same object. Deduplicating on the
label alone would keep whichever row the spreadsheet listed first and silently
drop a machine of a different size.

**Quantity reconciles to the maximum, never the sum.** Two rows asking for one
filler each, one per stream, are answered by one filler -- that is what sharing
a room means, and §8b's sharing criteria have already tested the condition that
allows it, "the sharing drugs do not require concurrent production; campaign
scheduling is feasible". Summing would install a second machine no input asked
for and that the sharing decision has already ruled unnecessary. Where two rows
of the same machine genuinely need to run at once, that is a sharing decision
this generator records rather than a quantity it invents.
"""

from __future__ import annotations

from collections.abc import Sequence
from dataclasses import dataclass, field
from decimal import Decimal

__all__ = ["Requirement", "Unit", "reconcile"]


@dataclass(frozen=True, slots=True)
class Requirement:
    """One source row's equipment requirement, normalised."""

    sid: str
    category: str
    length: Decimal
    width: Decimal
    qty: int = 1
    drug: str = ""


@dataclass(frozen=True, slots=True)
class Unit:
    """One physical machine, and every row it answers.

    ``sid`` is the lead row -- the lowest source id, so the identity is stable
    for unchanged input -- and ``sids`` is all of them. Both, because the
    register has to link a requirement to the thing that satisfies it, and a
    machine answering four rows while naming one would break that link in
    exactly the direction nobody checks.
    """

    sid: str
    category: str
    length: Decimal
    width: Decimal
    qty: int
    sids: tuple[str, ...] = field(default_factory=tuple)
    #: Every product this machine serves. One machine answering rows from two
    #: products serves both, and a register naming only the lead row's product
    #: says the other one has no equipment -- which is what `machine.drugs`,
    #: built from the set of item drugs, would then report.
    drugs: tuple[str, ...] = field(default_factory=tuple)


def reconcile(requirements: Sequence[Requirement]) -> tuple[Unit, ...]:
    """The physical machines a set of requirements resolves to.

    Sorted by the lead source id, so input order cannot reach the output and
    two runs over unchanged input place the same machines in the same order.
    """
    grouped: dict[tuple[str, Decimal, Decimal], list[Requirement]] = {}
    for requirement in requirements:
        key = (requirement.category, requirement.length, requirement.width)
        grouped.setdefault(key, []).append(requirement)

    units = [
        Unit(
            sid=min(r.sid for r in rows),
            category=category,
            length=length,
            width=width,
            qty=max(max(1, r.qty) for r in rows),
            sids=tuple(sorted(r.sid for r in rows)),
            drugs=tuple(sorted({r.drug for r in rows if r.drug})),
        )
        for (category, length, width), rows in grouped.items()
    ]
    return tuple(sorted(units, key=lambda u: u.sid))
