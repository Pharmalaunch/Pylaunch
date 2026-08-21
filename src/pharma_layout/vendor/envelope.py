"""Step 3 §11 -- the facility-engineering physical envelope.

Every model in the Stage C3 cache states a body and a clearance, so this is a
normalisation rather than a lookup. §11 constrains it in three ways that a
straightforward parser gets wrong:

* **Direction has to be determinable.** "Normalize these into Front, Rear, Left
  and Right fields *only when direction is determinable*". An unattributed
  number is not a clearance for any particular face, and spreading it over four
  is an invention.
* **Overhead is not a face.** "Where manufacturer wording defines... overhead
  withdrawal, preserve that requirement in Transport / Installation Requirement
  and/or structured clearance notes; do not flatten it into an inaccurate
  generic clearance." Vertical space is not floor area, and neither is a shared
  circulation aisle -- the cache's racking models state an "aisle" width for
  the reach truck that services them, and that aisle is site-level travel
  space, not this one bay's own service clearance.
* **The envelope is per unit and adds opposing zones.** "Installed Layout
  Envelope L/W equals physical body plus applicable opposing service/operation
  zones... Keep one envelope per physical unit. Never merge multiple machines
  into one fictitious block." So length gains front and rear, width gains left
  and right, and quantity is not an argument to this module.

**A parenthetical reason does not disqualify the number it is attached to.**
"front 1.2 m (rotor/seal withdrawal)" states a real front clearance whose
purpose happens to be component removal; excluding it because the reason
mentions "removal" would throw away a stated fact for no gain. What §11
actually forbids is a *vertical* or *circulation* quantity reading as a
horizontal face -- which is why only the vocabulary that names one of those
two things (:data:`_NEVER_A_FACE`) voids a clause before the face parser sees
it, while the wider install-only vocabulary (:data:`_INSTALLATION_WORDS`) only
decides what is echoed into :attr:`Envelope.installation`.
"""

from __future__ import annotations

import re
from dataclasses import dataclass
from decimal import Decimal
from typing import TYPE_CHECKING, Final

if TYPE_CHECKING:  # pragma: no cover - typing only
    from pharma_layout.vendor.model import VendorModel

__all__ = ["Clearances", "Envelope", "clearances_of", "envelope_of"]

#: A face word, then up to a short parenthetical reason, then a figure in
#: metres. The gap excludes comma and semicolon as well as digits: without
#: that, a face word inside one clause (`back` inside `back-to-back`, a real
#: cached compound) can reach across a clause boundary and steal the *next*
#: clause's number -- `"...back-to-back runs, sides 0.5 m"` would otherwise
#: read as `back -> 0.5`, silently discarding the actual rear figure that
#: preceded it and never separately reporting the sides figure it consumed.
_FACE = re.compile(
    r"\b(front|rear|back|sides?|left|right|ends?)\b[^0-9,;]{0,40}?([0-9]+(?:\.[0-9]+)?)\s*m\b"
)

#: The "1.0 m all sides" phrasing -- a figure that governs every face.
_ALL_SIDES = re.compile(r"([0-9]+(?:\.[0-9]+)?)\s*m\b[^.,;]{0,20}\ball (?:sides|round)\b")

#: Wording that names a *vertical* zone (overhead/above/top) or a *shared
#: circulation* zone (aisle) rather than this unit's own horizontal service
#: face. A clause carrying one of these is dropped before the face parser
#: runs, even where it also carries a face word: the cache's racking models
#: state "front (aisle) 3.2 m for reach/counterbalance truck", and that 3.2 m
#: is the site's travel aisle, not a per-unit front clearance -- folding it in
#: would be exactly the fabricated machine footprint §11 forbids for a
#: site-configured system.
_NEVER_A_FACE: Final[tuple[str, ...]] = ("overhead", "above", "top", "aisle")

#: Vertical and access wording §11 says to preserve rather than flatten. Wider
#: than `_NEVER_A_FACE`: a clause naming "withdrawal" or "door" alongside a
#: real face figure -- "front 1.2 m (rotor/seal withdrawal)" -- still states a
#: genuine front clearance, so this vocabulary only decides what is echoed
#: into `Envelope.installation`, never what is dropped from the face parse.
_INSTALLATION_WORDS: Final[tuple[str, ...]] = (
    "overhead",
    "above",
    "top",
    "withdrawal",
    "removal",
    "door",
    "trolley",
    "aisle",
    "swing",
    "rotation",
    "maneuver",
    "manoeuvre",
    "crane",
    "hoist",
)

#: Which face each word fills. "sides" and "ends" fill two.
_LEFT_RIGHT: Final[frozenset[str]] = frozenset(("side", "sides", "end", "ends"))


@dataclass(frozen=True, slots=True)
class Clearances:
    """§15's four clearance cells, and whether §11 allowed them to be filled."""

    front: Decimal | None
    rear: Decimal | None
    left: Decimal | None
    right: Decimal | None
    determinable: bool


@dataclass(frozen=True, slots=True)
class Envelope:
    """§11's installed footprint, for **one** physical unit."""

    length_m: Decimal
    width_m: Decimal
    area_m2: Decimal
    clearances: Clearances
    installation: str


def _clauses(text: str) -> list[str]:
    """The cache's clause vocabulary, split the way it joins them.

    Split on commas, semicolons and "plus" -- how the cached strings join
    clauses, e.g. "1.0 m all sides, plus 1.2 m overhead for agitator
    withdrawal".
    """
    return re.split(r",|\bplus\b|;", text)


def _horizontal_clauses(text: str) -> str:
    """The clause list with any vertical/circulation clause removed.

    Dropping the clause rather than the sentence is what keeps a real front
    clearance ("front 1.2 m (rotor/seal withdrawal)") intact while a vertical
    or circulation figure ("1.2 m overhead...", "front (aisle) 3.2 m...")
    never reaches the face parser.
    """
    return ", ".join(
        clause
        for clause in _clauses(text)
        if not any(word in clause.casefold() for word in _NEVER_A_FACE)
    )


def _installation_note(text: str) -> str:
    """The clauses §11 says to preserve rather than flatten."""
    kept = [
        clause.strip()
        for clause in _clauses(text)
        if any(word in clause.casefold() for word in _INSTALLATION_WORDS)
    ]
    return "; ".join(kept)


def clearances_of(model: VendorModel) -> Clearances:
    """§11's four faces, or `determinable=False` where direction is not stated."""
    stated = model.service_clearance.strip()
    if not stated:
        return Clearances(None, None, None, None, determinable=False)
    folded = stated.casefold()
    horizontal = _horizontal_clauses(stated).casefold()

    faces: dict[str, Decimal] = {}
    everywhere = _ALL_SIDES.search(folded)
    if everywhere:
        value = Decimal(everywhere.group(1))
        faces = dict.fromkeys(("front", "rear", "left", "right"), value)
    for word, figure in _FACE.findall(horizontal):
        value = Decimal(figure)
        if word in _LEFT_RIGHT:
            faces["left"] = faces["right"] = value
        elif word == "back":
            faces["rear"] = value
        else:
            faces[word] = value
    if not faces:
        return Clearances(None, None, None, None, determinable=False)
    return Clearances(
        front=faces.get("front"),
        rear=faces.get("rear"),
        left=faces.get("left"),
        right=faces.get("right"),
        determinable=True,
    )


def envelope_of(model: VendorModel) -> Envelope | None:
    """§11's installed envelope for one unit, or ``None`` where it is not derivable.

    ``None`` rather than the bare body: a room sized from a machine with no
    service zone is a room the machine cannot be maintained in, and it is
    smaller than the truth -- which is the one direction §11 forbids erring in.
    """
    found = clearances_of(model)
    if model.length_m is None or model.width_m is None:
        return None
    if found.front is None or found.rear is None or found.left is None or found.right is None:
        return None
    length = model.length_m + found.front + found.rear
    width = model.width_m + found.left + found.right
    return Envelope(
        length_m=length,
        width_m=width,
        area_m2=length * width,
        clearances=found,
        installation=_installation_note(model.service_clearance),
    )
