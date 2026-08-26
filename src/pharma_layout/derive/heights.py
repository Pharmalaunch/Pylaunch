"""How tall each room is, and what sits above it.

§16e(f) requires every room card to carry "the room's vertical data as a compact
annotation giving Room Clear Height and, where a technical zone sits above the
room, its depth, with a distinct registered marker on any room whose clear
height differs from the prevailing height of its row".

Nothing in either input workbook states a height. That is not what makes a
vertical model impossible, and treating it as if it were is a mistake this
module exists to correct: the *plan* dimensions are not in the input either --
the Equipment Matrix has forty-three columns and not one of them is a dimension
-- and length and width come from a category-keyed table in the pack. §18 states
every vertical figure outright, which is a firmer basis than the footprints have:

    Minimum room clear height by classification | 2.70 m for classified and
    controlled rooms and for corridors; 2.40 m for non-occupied technical
    enclosures
    Technical zone depth above classified rooms | 1.20 m plenum and
    distribution depth where a terminal-filtered supply is resolved; 0.60 m
    otherwise
    Structural zone depth | 0.40 m; slab-to-slab height is clear height plus
    technical zone plus structural zone

**Terminal filtration is read from the classification.** §18 conditions the
plenum depth on "a terminal-filtered supply is resolved", and no input column
states a supply type. A classified room is terminally filtered by what the
classification means, so a room resolving to a grade takes the filtered depth
and one resolving to unclassified or CNC takes the other. That is a reading, and
it is recorded as one in `A-241` rather than presented as the specification's own
words.

**The third branch is not implemented, and not defaulted either.** §18's clear
height also says "capacity-derived storage rooms take the greater of this value
and their own tier stack". No room in this build resolves to a capacity basis --
`SizingMethod` carries `EQUIPMENT` and `ROLE` and says in its own docstring why
`CAPACITY` is absent -- so there is nothing for that branch to act on. Writing it
anyway would add an untested path that looks like coverage.
"""

from __future__ import annotations

from collections.abc import Sequence
from dataclasses import replace

from pharma_layout.config.resolved import ResolvedConfig
from pharma_layout.model.entities import Room
from pharma_layout.model.enums import RoomKind, ZoneClass
from pharma_layout.model.units import Metres

__all__ = ["Heights", "resolve_heights"]

#: Room kinds §18 calls "non-occupied technical enclosures". Only the utility
#: plant rooms: a change room and a QC room are both occupied, and a dispatch
#: bay fronts a vehicle. Keyed on kind rather than on name, because a name is
#: input text and a kind is a resolved fact.
_TECHNICAL_KINDS = frozenset({RoomKind.UTILITY_SUPPORT})

#: Classes that carry a terminally filtered supply. Everything the five-value
#: scale resolves to except unclassified/CNC and the unresolved sentinel -- a
#: room whose classification did not resolve gets the smaller plenum rather than
#: the larger, so an unresolved input never silently buys extra building height.
_FILTERED = frozenset({ZoneClass.GRADE_A, ZoneClass.GRADE_B, ZoneClass.GRADE_C, ZoneClass.GRADE_D})


class Heights:
    """The four §18 figures, read once per run."""

    __slots__ = ("classified", "filtered", "structural", "technical", "unfiltered")

    def __init__(self, config: ResolvedConfig) -> None:
        self.classified = Metres(config.decimal("heights.clear_classified_m"))
        self.technical = Metres(config.decimal("heights.clear_technical_m"))
        self.filtered = Metres(config.decimal("heights.technical_zone_filtered_m"))
        self.unfiltered = Metres(config.decimal("heights.technical_zone_unfiltered_m"))
        self.structural = Metres(config.decimal("heights.structural_zone_m"))

    def clear_height(self, room: Room) -> Metres:
        return self.technical if room.kind in _TECHNICAL_KINDS else self.classified

    def technical_zone(self, room: Room) -> Metres:
        cls = room.background_class or room.zone_class
        return self.filtered if cls in _FILTERED else self.unfiltered


def resolve_heights(rooms: Sequence[Room], config: ResolvedConfig) -> tuple[Room, ...]:
    """Every room, with its clear height and the technical zone above it."""
    heights = Heights(config)
    return tuple(
        replace(
            room,
            clear_height=heights.clear_height(room),
            technical_zone=heights.technical_zone(room),
        )
        for room in rooms
    )


def prevailing(rooms: Sequence[Room]) -> Metres | None:
    """The clear height most rooms in a group share, or None if none does.

    §16e(f) marks "any room whose clear height differs from the prevailing
    height of its row", so the marker needs a prevailing figure to differ from.
    A tie has no prevailing value and produces no marker: marking every room in a
    row split evenly between two heights would be marking the row, not the
    exception in it.
    """
    if not rooms:
        return None
    counts: dict[str, tuple[Metres, int]] = {}
    for room in rooms:
        key = str(room.clear_height.value)
        value, seen = counts.get(key, (room.clear_height, 0))
        counts[key] = (value, seen + 1)
    ranked = sorted(counts.values(), key=lambda pair: -pair[1])
    if len(ranked) > 1 and ranked[0][1] == ranked[1][1]:
        return None
    return ranked[0][0]
