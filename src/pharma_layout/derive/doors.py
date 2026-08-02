"""How wide the door into a room has to be, and how tall.

A room's corridor-facing door has to admit the largest piece of equipment that
works in it, so its opening is the widest equipment footprint plus a clearance,
floored to a personnel door. A room with no equipment -- a change room, a
support room -- takes the personnel door outright, and at the personnel height
rather than the taller material height.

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

__all__ = ["DoorSizer", "attach_doors"]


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
        the widest equipment footprint plus the clearance, never below the
        minimum, and at the material height.
        """
        widest = max(
            (max(item.dims.length, item.dims.width) for item in equipment),
            default=None,
        )
        if widest is None:
            return Dim(self.personnel_width, self.personnel_height)
        opening = max(self.min_width, widest + self.clearance)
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
    by_room: dict[str, list[Equipment]] = {}
    for item in equipment:
        by_room.setdefault(item.room_id, []).append(item)
    return tuple(replace(room, door=sizer.dim(by_room.get(room.room_id, ()))) for room in rooms)
