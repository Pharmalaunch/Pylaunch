"""The material and personnel flow overlay.

Two traces, both mandatory wherever their rooms exist. Under SPEC-v2 §10/§11
(``layout.flow_model=reading_order``, the default) they follow the *same* path:
the physical reading order from Material Reception to Finished Goods Dispatch,
every room between them included and each change room passed through inline, so
personnel traces the continuous route the batch travels rather than an isolated
circuit. ``spec_v1`` restores the older split -- material by process sequence,
personnel in through the change rooms grade-ascending to the aseptic core then
back out grade-descending -- which §11 names as the defect the default removes.

**Discrete legs, never one polyline.** Each leg carries its own arrowhead at the
receiving room and its own explicit exit point at the sending one, so a reviewer
can tell which room a line leaves and which it enters without following the
whole route. A single continuous path with one arrowhead at the end would look
tidier and answer neither question.

**The offset is measured from the corridor's centreline.** This is the spec
pre-empting a real bug, and it is worth being explicit about why. Rooms door
alternately upward and downward -- half this sheet each way. An offset applied
as a fixed sign from *the door's own edge* would push the line into the corridor
for one orientation and into the room for the other, and it would look correct
on every second row. Measuring from the corridor's own centreline is
orientation-independent by construction: material sits one gap above it,
personnel one gap below, whichever edge the door happened to touch.

**Built after renumbering.** A leg names two rooms, and naming them by an id
that layout is about to replace would leave the overlay pointing at rooms that
no longer exist. So the traces are the last thing the stage builds.

**Between rows, transit through the side margin.** A leg whose rooms sit in
different Room Rows runs along its corridor to past the outer edge of the last
room in the row, turns vertically through the margin, and comes back in along
the next corridor. That is the only permitted route between corridors, and it is
what keeps a leg off the cards it would otherwise cut across diagonally.
"""

from __future__ import annotations

from collections.abc import Mapping, Sequence
from dataclasses import dataclass
from itertools import pairwise

from pharma_layout.config.resolved import ResolvedConfig
from pharma_layout.layout.spatial import RectIndex
from pharma_layout.model.entities import (
    Corridor,
    FlowLeg,
    Placement,
    ProvenanceNote,
    RoleTags,
    Room,
)
from pharma_layout.model.enums import Confidence, FlowKind, RoomKind, ZoneClass
from pharma_layout.model.geometry import Point, Polyline, Rect
from pharma_layout.model.sortkeys import room_id_sort_value
from pharma_layout.model.units import Units

__all__ = ["FlowBuilder", "FlowResult"]

#: Material above the centreline, personnel below. Fixed so the two traces keep
#: the same relative position along every corridor they share.
_SIDE: Mapping[FlowKind, int] = {FlowKind.MATERIAL: -1, FlowKind.PERSONNEL: 1}


@dataclass(frozen=True, slots=True)
class FlowResult:
    legs: tuple[FlowLeg, ...]
    notes: tuple[ProvenanceNote, ...]


@dataclass(frozen=True, slots=True)
class FlowBuilder:
    """Builds both traces from the packed model."""

    offset: Units
    transit_offset: Units
    exit_zones: tuple[str, ...]
    #: SPEC-v2 §10/§11 (``reading_order``): both traces follow the physical
    #: reading order, reception to dispatch. ``spec_v1``: material by process
    #: sequence, personnel as a change-room circuit.
    reading_order: bool

    @classmethod
    def from_config(cls, config: ResolvedConfig) -> FlowBuilder:
        return cls(
            offset=Units(config.decimal("layout.flow_offset_from_centreline")),
            transit_offset=Units(config.decimal("layout.flow_transit_offset_units")),
            exit_zones=tuple(str(z) for z in config.seq("layout.personnel_exit_zones")),
            reading_order=config.text("layout.flow_model") == "reading_order",
        )

    def build(
        self,
        rooms: Sequence[Room],
        placements: Sequence[Placement],
        corridors: Sequence[Corridor],
        roles: RoleTags,
        envelope: Rect,
    ) -> FlowResult:
        placed = {p.room_id: p for p in placements}
        bands = {c.number: c for c in corridors}
        # Shutters project into the margin the transit lanes run through. They
        # are obstacles as much as the cards are: a trace drawn across a roller
        # door reads as an opening that is not there. The lane offsets are set
        # to clear them, and this is the guard for the day one is retuned.
        obstacles = RectIndex.of(
            tuple(p.rect for p in placements)
            + tuple(p.shutter.glyph for p in placements if p.shutter is not None)
        )

        legs: list[FlowLeg] = []
        notes: list[ProvenanceNote] = []

        if self.reading_order:
            # SPEC-v2 §10/§11: one reading-order path, both traces follow it.
            shared = self._reading_order_chain(rooms, roles)
            chains = (
                (FlowKind.MATERIAL, shared, _MATERIAL_NEEDS),
                (FlowKind.PERSONNEL, shared, _PERSONNEL_NEEDS),
            )
        else:
            chains = (
                (FlowKind.MATERIAL, self._material_chain(rooms, roles), _MATERIAL_NEEDS),
                (FlowKind.PERSONNEL, self._personnel_chain(rooms, roles), _PERSONNEL_NEEDS),
            )
        for kind, chain, reason in chains:
            if len(chain) < _MIN_CHAIN:
                notes.append(_gap(kind, reason))
                continue
            built, skipped = self._legs(
                kind,
                chain,
                placed=placed,
                bands=bands,
                envelope=envelope,
                obstacles=obstacles,
            )
            legs.extend(built)
            if skipped:
                notes.append(
                    _gap(
                        kind,
                        f"{len(skipped)} leg(s) of the {kind.value.lower()} trace were omitted "
                        "because a room in the sequence has no corridor door to route between: "
                        + ", ".join(skipped),
                    )
                )

        return FlowResult(legs=tuple(legs), notes=tuple(notes))

    # ------------------------------------------------------------------ chains

    @staticmethod
    def _reading_order_chain(rooms: Sequence[Room], roles: RoleTags) -> tuple[str, ...]:
        """SPEC-v2 §10/§11: the packed reading order from reception to dispatch.

        The room ids are already in physical reading order (§8f numbered them
        that way), so the trace is the contiguous slice from Material Reception
        to Finished Goods Dispatch -- every room between them, change rooms among
        them passed through inline, and the support rooms numbered after dispatch
        left off because the batch does not travel through them. Under serpentine
        numbering every consecutive pair is a physical neighbour, so no leg can
        be a cross-sheet diagonal.
        """
        if roles.material_reception is None or roles.internal_dispatch is None:
            return ()
        ids = sorted((r.room_id for r in rooms), key=room_id_sort_value)
        if roles.material_reception not in ids or roles.internal_dispatch not in ids:
            return ()
        start = ids.index(roles.material_reception)
        end = ids.index(roles.internal_dispatch)
        return tuple(ids[start : end + 1]) if end >= start else ()

    @staticmethod
    def _material_chain(rooms: Sequence[Room], roles: RoleTags) -> tuple[str, ...]:
        """Ascending process sequence, from reception through to dispatch.

        A shared room contributes the lowest sequence among its source rows,
        which derive already resolved into ``lead_process_seq``. Rooms with no
        sequence at all -- change rooms, support rooms -- are not part of the
        manufacturing chain and are left out rather than given an invented
        position in it.
        """
        if roles.material_reception is None or roles.internal_dispatch is None:
            return ()
        sequenced = sorted(
            (r for r in rooms if r.lead_process_seq is not None),
            key=lambda r: (r.lead_process_seq or 0, r.room_id),
        )
        ids = [r.room_id for r in sequenced]
        if roles.material_reception not in ids:
            return ()
        start = ids.index(roles.material_reception)
        chain = [rid for rid in ids[start:] if rid != roles.internal_dispatch]
        return (*chain, roles.internal_dispatch)

    def _personnel_chain(self, rooms: Sequence[Room], roles: RoleTags) -> tuple[str, ...]:
        """In through the change rooms grade-ascending, out grade-descending.

        The apex is the cleanest room the facility has, which is what "to the
        Core Aseptic zone" resolves to on any input rather than only on one
        whose zone happens to carry that name.
        """
        changes = sorted(
            (r for r in rooms if r.kind is RoomKind.CHANGE),
            key=_boundary_rank,
        )
        if not changes or roles.material_reception is None:
            return ()

        classified = [r for r in rooms if r.zone_class.is_classified]
        if not classified:
            return ()
        apex = max(classified, key=lambda r: (int(r.zone_class), r.room_id))

        inward = [r.room_id for r in changes]
        chain = [roles.material_reception, *inward, apex.room_id, *reversed(inward)]
        exit_room = self._exit_room(rooms)
        if exit_room is not None:
            chain.append(exit_room)
        return _collapse(chain)

    def _exit_room(self, rooms: Sequence[Room]) -> str | None:
        """Where the operator ends up after gowning out.

        §7g says "toward Capping and Packaging" without naming a room, so the
        first configured exit zone the run actually contains supplies one. A run
        with none of them ends the trace at the last change room, which is a
        shorter trace rather than an invented destination.
        """
        for zone in self.exit_zones:
            candidates = sorted(
                (r for r in rooms if r.zone == zone and r.kind is RoomKind.MATRIX),
                key=lambda r: r.room_id,
            )
            if candidates:
                return candidates[0].room_id
        return None

    # -------------------------------------------------------------------- legs

    def _legs(
        self,
        kind: FlowKind,
        chain: Sequence[str],
        *,
        placed: Mapping[str, Placement],
        bands: Mapping[int, Corridor],
        envelope: Rect,
        obstacles: RectIndex,
    ) -> tuple[list[FlowLeg], list[str]]:
        legs: list[FlowLeg] = []
        skipped: list[str] = []
        ordinal = 0

        for sender, receiver in pairwise(chain):
            a, b = placed.get(sender), placed.get(receiver)
            if not _routable(a) or not _routable(b):
                skipped.append(f"{sender}->{receiver}")
                continue
            assert a is not None and b is not None
            polyline = self._route(kind, a, b, bands=bands, envelope=envelope)
            if obstacles.crossed_by(polyline):
                skipped.append(f"{sender}->{receiver}")
                continue
            ordinal += 1
            legs.append(
                FlowLeg(
                    kind=kind,
                    ordinal=ordinal,
                    from_room_id=sender,
                    to_room_id=receiver,
                    polyline=polyline,
                    exit_point=polyline.start,
                    entry_point=polyline.end,
                )
            )
        return legs, skipped

    def _route(
        self,
        kind: FlowKind,
        a: Placement,
        b: Placement,
        *,
        bands: Mapping[int, Corridor],
        envelope: Rect,
    ) -> Polyline:
        """One leg: out of a door, along the corridor, in at the next door."""
        from_corridor, to_corridor = _corridor_of(a), _corridor_of(b)
        exit_at, entry_at = _door_point(a), _door_point(b)
        lane_a = self._lane(kind, bands[from_corridor])

        if from_corridor == to_corridor:
            points: tuple[Point, ...] = (
                exit_at,
                Point(exit_at.x, lane_a),
                Point(entry_at.x, lane_a),
                entry_at,
            )
            return Polyline(_dedupe(points))

        lane_b = self._lane(kind, bands[to_corridor])
        transit = envelope.right + self.transit_offset + self.offset * _SIDE[kind]
        points = (
            exit_at,
            Point(exit_at.x, lane_a),
            Point(transit, lane_a),
            Point(transit, lane_b),
            Point(entry_at.x, lane_b),
            entry_at,
        )
        return Polyline(_dedupe(points))

    def _lane(self, kind: FlowKind, corridor: Corridor) -> Units:
        """The trace's own line within a corridor band.

        Always relative to the band's centreline, never to the door's edge.
        """
        return corridor.band.centre.y + self.offset * _SIDE[kind]


# --------------------------------------------------------------------- helpers

_MIN_CHAIN = 2
_MATERIAL_NEEDS = (
    "No material flow trace was drawn: it runs from the Material Reception room to the Internal "
    "Dispatch room, and at least one of those roles is not present in this model."
)
_PERSONNEL_NEEDS = (
    "No personnel flow trace was drawn: it crosses cleanliness boundaries through the change "
    "rooms, and this facility has none -- every room shares one classification, so there is no "
    "gowning transition to trace."
)


def _boundary_rank(room: Room) -> tuple[int, int, str]:
    """Change rooms in grade-ascending order, by the boundary they gate."""
    if room.boundary is None:
        return (int(ZoneClass.UNCLASSIFIED_CNC), int(ZoneClass.UNCLASSIFIED_CNC), room.room_id)
    lower, upper = room.boundary
    return (int(upper), int(lower), room.room_id)


def _routable(placement: Placement | None) -> bool:
    """Whether a leg can attach to this room.

    A room with no door, or a door with no corridor assigned, has nowhere for a
    trace to leave from. The leg is dropped and named rather than attached to
    the card's edge, which would draw a line starting in a wall.
    """
    return (
        placement is not None and placement.door is not None and placement.door.corridor is not None
    )


def _corridor_of(placement: Placement) -> int:
    assert placement.door is not None and placement.door.corridor is not None
    return placement.door.corridor


def _door_point(placement: Placement) -> Point:
    """The middle of the door opening, which is where a leg attaches."""
    door = placement.door
    assert door is not None
    return Point((door.hinge.x + door.leaf_end.x) / 2, door.hinge.y)


def _dedupe(points: Sequence[Point]) -> tuple[Point, ...]:
    """Drop repeated vertices so a leg never contains a zero-length segment."""
    out: list[Point] = []
    for point in points:
        if not out or out[-1] != point:
            out.append(point)
    return tuple(out)


def _collapse(chain: Sequence[str]) -> tuple[str, ...]:
    """Remove consecutive repeats, which would be a leg from a room to itself."""
    out: list[str] = []
    for room_id in chain:
        if not out or out[-1] != room_id:
            out.append(room_id)
    return tuple(out)


def _gap(kind: FlowKind, text: str) -> ProvenanceNote:
    return ProvenanceNote(
        tag=Confidence.ASSUMED,
        spec_ref="7g",
        text=text,
        subjects=(kind.value,),
    )
