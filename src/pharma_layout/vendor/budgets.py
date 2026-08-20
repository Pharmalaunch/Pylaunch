"""Step 3 §8 -- how much research a requirement earns.

§8 names three classes and spends differently on each: Class A gets
gap-resolution searches so a facility-defining machine is not accepted on one
result, and Class C gets "a minimal research path" so the run does not, in §8's
words, "research merely to increase citation count".

The classification is decided from Tab 1's own GMP columns rather than from the
equipment's name, for the reason §4 gives about decomposition: a name is what
somebody called it, and the GMP architecture is what it has to satisfy.
"""

from __future__ import annotations

from typing import TYPE_CHECKING, Final

if TYPE_CHECKING:  # pragma: no cover - typing only
    from pharma_layout.matrix.plantsource import Requirement

__all__ = ["CLASSES", "SHORTLIST", "budget_of"]

#: §8's three, most research first.
CLASSES: Final[tuple[str, ...]] = ("A", "B", "C")

#: §7: "shortlist no more than four technically plausible manufacturer/model
#: families unless all fail hard gates".
SHORTLIST: Final = 4

#: What a cell says when it states a requirement rather than declining one.
_YES: Final = "y"

#: Substrings that mark a `Cleanroom Grade` cell as naming no classification at
#: all. Every requirement in the tracked register carries a non-empty grade --
#: Step 1 always fills the column -- so `bool(grade.strip())` is true for every
#: row, contact and non-contact alike, and cannot stand in for "is this room
#: classified". These three are how an unclassified or controlled-not-classified
#: room is spelled in that column; anything else names a real grade (A, B, C/D).
_UNCLASSIFIED_MARKERS: Final[tuple[str, ...]] = ("unclassified", "not-classified", "cnc")


def _states(value: str) -> bool:
    return value.strip().casefold().startswith(_YES)


def _classified(grade: str) -> bool:
    """Whether a `Cleanroom Grade` cell names an actual classification.

    Folded and matched against the markers a register uses to say "no
    classification" rather than checked for mere presence: the column is
    populated on every row Step 1 writes, so presence alone would call every
    requirement's room classified and make Class C unreachable regardless of
    what the room actually is.
    """
    folded = " ".join(grade.split()).casefold()
    return bool(folded) and not any(marker in folded for marker in _UNCLASSIFIED_MARKERS)


def budget_of(requirement: Requirement) -> str:
    """§8's class for one requirement.

    Class A is "facility/GMP-defining", and the two things that define a
    facility are what the product touches and what room it touches it in: a
    contact machine in a classified room drives both the containment
    architecture and the room's own grade. Sterilisation in place is the third,
    because a unit with an installed sterile circuit is one whose utilities and
    envelope the building has to carry.

    Class C is "simple support/non-product-contact": no contact and no
    classification. Everything between is Class B, which §8 describes as
    standard process and packaging equipment -- the default rather than the
    leftover.
    """
    contact = _states(requirement.contact_product)
    classified = _classified(requirement.grade)
    sterilised = _states(requirement.sip)
    if (contact and classified) or sterilised:
        return "A"
    if not contact and not classified:
        return "C"
    return "B"
