"""Step 6 §15 -- the N x N Room Adjacency Matrix.

The matrix a design team uses to test flow and segregation logic before anyone
draws a wall. Every cell is computed from the layout the Room Register already
persists -- which row a room sits in, which corridor it doors onto, what grade it
holds -- and never from a judgement about what ought to be next to what.

**The rule that shapes the whole table.** §15: any grade-crossing adjacency must
be an airlock, never a bare adjacency. So two rooms touching across a grade
boundary are ``ALK`` when a change room bridges that boundary and ``SEG`` when
none does -- and ``SEG`` is not a warning added on top of the geometry, it is what
the geometry says when the airlock is missing.

**Segregation is only reported where a relationship exists.** A contained room is
segregated from its neighbours; against a room three rows away it has no
relationship at all, and marking every such pair ``SEG`` would fill the matrix
with the word and bury the four cells that matter.
"""

from __future__ import annotations

from dataclasses import dataclass
from itertools import pairwise
from typing import Final

from pharma_layout.model.entities import Room, RoomRow
from pharma_layout.model.enums import RoomKind, ZoneClass
from pharma_layout.model.fdm import FacilityDataModel
from pharma_layout.model.sortkeys import READING_ORDER
from pharma_layout.plan.model import PlanningModel

__all__ = ["ADJ", "ALK", "COR", "SEG", "SELF", "AdjacencyMatrix", "build_adjacency"]

SELF: Final = "SELF"
ADJ: Final = "ADJ"
COR: Final = "COR"
ALK: Final = "ALK"
SEG: Final = "SEG"


@dataclass(frozen=True, slots=True)
class AdjacencyMatrix:
    """The relationship of every room to every other, in reading order."""

    room_ids: tuple[str, ...]
    #: One row per room, each holding one code per room, in ``room_ids`` order.
    codes: tuple[tuple[str, ...], ...]

    def code(self, a: str, b: str) -> str:
        return self.codes[self.room_ids.index(a)][self.room_ids.index(b)]

    def count(self, code: str) -> int:
        """How many cells carry a code, the diagonal excluded."""
        return sum(
            1
            for i, row in enumerate(self.codes)
            for j, value in enumerate(row)
            if i != j and value == code
        )


def build_adjacency(plan: PlanningModel) -> AdjacencyMatrix:
    """§15 -- the matrix, from the persisted layout fields alone."""
    facility = plan.facility
    order = _reading_order(facility)
    neighbours = _row_neighbours(facility)
    corridors = _corridor_of(facility)
    bridged = _bridged_boundaries(facility)
    none = plan.tables.adjacency_none

    codes = tuple(
        tuple(
            _code(
                a,
                b,
                plan=plan,
                neighbours=neighbours,
                corridors=corridors,
                bridged=bridged,
                none=none,
            )
            for b in order
        )
        for a in order
    )
    return AdjacencyMatrix(room_ids=tuple(room.room_id for room in order), codes=codes)


def _reading_order(facility: FacilityDataModel) -> tuple[Room, ...]:
    """Rooms in physical reading order -- §15's row and column order.

    Taken from the placements rather than from the ids, because the ids were
    assigned from the packed coordinates and a room set that changed after
    numbering would leave the two out of step.
    """
    placed = sorted(facility.placements(), key=READING_ORDER)
    return tuple(facility.room(placement.room_id) for placement in placed)


def _row_neighbours(facility: FacilityDataModel) -> dict[str, frozenset[str]]:
    """Which rooms physically touch which, from the row structure.

    Two sources of contact, exactly as §15 names them: side-by-side within one
    Room Row, and the above/below pairing of the serpentine, where two rows
    share a corridor and a room sits opposite its counterpart at the same
    position along the band.
    """
    touching: dict[str, set[str]] = {}

    def link(a: str, b: str) -> None:
        touching.setdefault(a, set()).add(b)
        touching.setdefault(b, set()).add(a)

    for building in facility.buildings:
        for row in building.rows:
            for left, right in pairwise(row.room_ids):
                link(left, right)
        for above, below in _paired_rows(building.rows):
            for upper, lower in zip(above.room_ids, below.room_ids, strict=False):
                link(upper, lower)

    return {room_id: frozenset(peers) for room_id, peers in touching.items()}


def _paired_rows(rows: tuple[RoomRow, ...]) -> tuple[tuple[RoomRow, RoomRow], ...]:
    """Row pairs that face each other across one corridor."""
    by_corridor: dict[int, list[RoomRow]] = {}
    for row in rows:
        by_corridor.setdefault(row.corridor, []).append(row)
    pairs: list[tuple[RoomRow, RoomRow]] = []
    for corridor in sorted(by_corridor):
        members = sorted(by_corridor[corridor], key=lambda r: r.number)
        pairs.extend(pairwise(members))
    return tuple(pairs)


def _corridor_of(facility: FacilityDataModel) -> dict[str, int]:
    """Which circulation band each room doors onto."""
    return {
        room_id: row.corridor
        for building in facility.buildings
        for row in building.rows
        for room_id in row.room_ids
    }


def _bridged_boundaries(facility: FacilityDataModel) -> frozenset[tuple[int, int]]:
    """Grade boundaries a change room actually bridges, as ordered pairs."""
    return frozenset(
        (int(min(room.boundary)), int(max(room.boundary)))
        for room in facility.rooms
        if room.kind is RoomKind.CHANGE and room.boundary is not None
    )


def _code(
    a: Room,
    b: Room,
    *,
    plan: PlanningModel,
    neighbours: dict[str, frozenset[str]],
    corridors: dict[str, int],
    bridged: frozenset[tuple[int, int]],
    none: str,
) -> str:
    if a.room_id == b.room_id:
        return SELF

    adjacent = b.room_id in neighbours.get(a.room_id, frozenset())
    shared_corridor = (
        a.room_id in corridors
        and b.room_id in corridors
        and corridors[a.room_id] == corridors[b.room_id]
    )
    if not adjacent and not shared_corridor:
        return none

    if a.zone_class != b.zone_class:
        return ALK if _has_airlock(a, b, bridged) else SEG
    if plan.plan_for(a.room_id).containment or plan.plan_for(b.room_id).containment:
        return SEG
    return ADJ if adjacent else COR


def _has_airlock(a: Room, b: Room, bridged: frozenset[tuple[int, int]]) -> bool:
    """Whether an airlock stands between two rooms of differing grade.

    Either room being a change room is the airlock itself; otherwise a change
    room somewhere in the facility has to bridge this exact boundary. A change
    room that bridges C to B does not make a D-to-A adjacency acceptable.
    """
    if RoomKind.CHANGE in (a.kind, b.kind):
        return True
    pair = _boundary(a.zone_class, b.zone_class)
    return pair in bridged


def _boundary(first: ZoneClass, second: ZoneClass) -> tuple[int, int]:
    return (int(min(first, second)), int(max(first, second)))
