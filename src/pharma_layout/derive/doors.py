"""How wide the door into a room has to be, and how tall.

A room's corridor-facing door has to admit the largest piece of equipment that
works in it, so its opening is that machine's footprint plus a clearance,
floored to a personnel door. A room with no equipment -- a change room, a
support room -- takes the personnel door outright, and at the personnel height
rather than the taller material height.

**Which side of the footprint governs.** The narrower one. Equipment goes
through an opening presenting its smallest face, the way a sofa goes through a
doorway, so the door has to clear the machine's *short* plan dimension and not
its long one. Sizing on the longer side reads as the cautious choice and is
simply the wrong move modelled: it built a 6.6 m opening for a 6.0 x 1.8 m
depyrogenation tunnel that goes through 2.4 m end-on, and put that opening in a
room whose own wall was 6.0 m. Across the supplied matrices the change moves 28
of 30 equipped doors into the 2.4-4.6 m band real equipment doors occupy.

This does not make the opening the only constraint on getting a machine into a
room, and the sizer does not pretend otherwise: the corridor serving it is
``layout.corridor_width_m`` wide, and a machine whose short face exceeds that
cannot reach the door whatever the door says. That is a fact about the layout
rather than about the door, so it is not decided here.

One sizer, read from config, so the Room Register cell, the card line and the
drawing's door leaf are the same number. It is the :class:`DimFormatter`
guarantee -- one source, no second path to drift -- applied to doors.

The door is stored as a :class:`~pharma_layout.model.dim.Dim` of opening width
by height. Reusing ``Dim`` is deliberate: it renders through the same formatter
as a room or an equipment footprint, so ``4.7 x 2.4 m`` reads the same wherever
it appears and compares character for character against the register.
"""

from __future__ import annotations

from collections.abc import Sequence
from dataclasses import dataclass, replace

from pharma_layout.config.resolved import ResolvedConfig
from pharma_layout.model.dim import Dim
from pharma_layout.model.entities import Equipment, Room
from pharma_layout.model.units import Metres

__all__ = ["DoorSizer", "attach_doors", "governing_side"]


def governing_side(footprint: Dim) -> Metres:
    """The side of a footprint that has to clear the opening: the narrower one.

    A machine is turned to present its smallest face and pushed through. Named
    and exported rather than written twice, because the gate that checks the
    door is wide enough has to mean the same thing by "wide enough" as the sizer
    that set it -- two copies of this line is how a gate comes to certify the
    rule it was meant to police.
    """
    return min(footprint.length, footprint.width)


@dataclass(frozen=True, slots=True)
class DoorSizer:
    """The rule that turns a room's equipment into its door dimension."""

    clearance: Metres
    personnel_width: Metres
    personnel_height: Metres
    material_height: Metres
    min_width: Metres

    @classmethod
    def from_config(cls, config: ResolvedConfig) -> DoorSizer:
        return cls(
            clearance=Metres(config.decimal("doors.clearance_m")),
            personnel_width=Metres(config.decimal("doors.personnel_width_m")),
            personnel_height=Metres(config.decimal("doors.personnel_height_m")),
            material_height=Metres(config.decimal("doors.material_height_m")),
            min_width=Metres(config.decimal("doors.min_width_m")),
        )

    def dim(self, equipment: Sequence[Equipment]) -> Dim:
        """The door for a room, from the equipment that must pass through it.

        A room with no equipment is a personnel space -- a change room or a
        support room -- so it takes the personnel door. Otherwise the opening is
        the governing equipment footprint plus the clearance, never below the
        minimum, and at the material height.
        """
        governing = max(
            (governing_side(item.dims) for item in equipment),
            default=None,
        )
        if governing is None:
            return Dim(self.personnel_width, self.personnel_height)
        opening = max(self.min_width, governing + self.clearance)
        return Dim(opening, self.material_height)


def attach_doors(
    rooms: Sequence[Room], equipment: Sequence[Equipment], config: ResolvedConfig
) -> tuple[Room, ...]:
    """Give every room its corridor-facing door dimension, from its equipment.

    Runs after ``equipment_for``: the door depends on what the room holds, which
    the equipment pass is the first to know. Room ids are unchanged, so the
    equipment list stays valid against the returned rooms.
    """
    sizer = DoorSizer.from_config(config)
    corridor = Metres(config.decimal("layout.corridor_width_m"))
    by_room: dict[str, list[Equipment]] = {}
    for item in equipment:
        by_room.setdefault(item.room_id, []).append(item)
    return tuple(
        replace(
            room,
            door=sizer.dim(by_room.get(room.room_id, ())),
            delivery_blocked=_undeliverable(by_room.get(room.room_id, ()), corridor),
        )
        for room in rooms
    )


def _undeliverable(items: Sequence[Equipment], corridor: Metres) -> bool:
    """Whether anything here is too wide to travel the corridor to its own door.

    The same bare-geometry test `provenance` reports as an open item, and
    deliberately the same: two statements of one fact that could disagree are
    worse than one. Narrow face against corridor width, with no handling
    clearance and no turning radius, because neither is a value this project
    has -- so a room this flags definitely has the problem, and a room it does
    not flag has not been cleared of it.
    """
    return any(governing_side(item.dims) > corridor for item in items)
