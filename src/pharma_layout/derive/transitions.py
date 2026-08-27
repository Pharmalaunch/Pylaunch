"""How a transition's doors are controlled, and what the rule rests on.

    Its two doors are distinct, deterministically offset so no straight-through
    path exists, and interlocked or alarmed according to the grade level they
    serve under §1a.                                                    -- §8d-8

    ... persist ... both door locations, door non-alignment and interlock or
    alarm status ... before assigning room identifiers.                -- §8d-13

Nothing recorded it. Every change room and material airlock this build drew was
silent about whether its doors interlock or merely alarm, which §8d requires
persisted *before* identifiers are assigned -- so the omission was upstream of
the register, not a missing line on a card.

**The threshold is named, not chosen.** §8d-8 defers to §1a, and §1a states no
numeric mapping; what it and §8d-12 both name is "the two most stringent grade
levels". :class:`ZoneClass` already orders the scale, so the rule reads off the
ordering rather than a configured constant -- a facility that adds a grade gets
the right answer without an edit, and a reviewer arguing with the threshold is
arguing with the clause rather than with a number somebody picked.

The supplied reference facility resolves the same way: `Personnel Change C to B`
is INTERLOCKED and `Personnel Change D to C` is ALARMED. That is corroboration.
The clause is the source, and where the two disagree the clause wins.
"""

from __future__ import annotations

from typing import Final

from pharma_layout.model.entities import Room
from pharma_layout.model.enums import ZoneClass

__all__ = ["ALARMED", "INTERLOCKED", "STRINGENT", "control_of"]

INTERLOCKED: Final = "INTERLOCKED"
ALARMED: Final = "ALARMED"

#: §8d-12's phrase, resolved against the ordering rather than restated as a
#: list of names: the two most stringent grades the scale carries.
STRINGENT: Final[frozenset[ZoneClass]] = frozenset(
    sorted(
        (z for z in ZoneClass if z not in (ZoneClass.UNRESOLVED, ZoneClass.UNCLASSIFIED_CNC)),
        key=lambda z: list(ZoneClass).index(z),
    )[-2:]
)


def control_of(room: Room) -> str:
    """Whether this transition's doors interlock or alarm.

    Decided by the *clean* side, which is the side the control protects: a
    transition into Grade B interlocks whatever it is entered from, and one
    into Grade C alarms however clean its lower side happens to be.

    A room carrying no boundary is not a transition and cannot be answered
    here; the caller has already selected transitions by kind, and passing
    anything else is a caller's error rather than a value to default.
    """
    if room.boundary is None:
        raise ValueError(f"{room.room_id or room.name} states no boundary to control")
    return INTERLOCKED if room.boundary[1] in STRINGENT else ALARMED
