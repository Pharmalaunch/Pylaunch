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


def _states(value: str) -> bool:
    return value.strip().casefold().startswith(_YES)


def budget_of(requirement: Requirement) -> str:
    """§8's class for one requirement.

    Class A is "facility/GMP-defining", and the two things that define a
    facility are what the product touches and what room it touches it in: a
    contact machine in a classified room drives both the containment
    architecture and the room's own grade. Sterilisation in place is the third,
    because a unit with an installed sterile circuit is one whose utilities and
    envelope the building has to carry.

    Class C is "simple support/non-product-contact": no contact, no grade, and
    nothing to clean. Everything between is Class B, which §8 describes as
    standard process and packaging equipment -- the default rather than the
    leftover.
    """
    contact = _states(requirement.contact_product)
    graded = bool(requirement.grade.strip())
    sterilised = _states(requirement.sip)
    if (contact and graded) or sterilised:
        return "A"
    if not contact and not graded and not requirement.cleaning.strip():
        return "C"
    return "B"
