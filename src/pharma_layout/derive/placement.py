"""Where each machine stands in its room.

§16a's second invariant is the position identity -- "the drawn origin of every
equipment group equals its approved plan coordinates carried through the same
transform, so that a correctly sized body cannot be drawn in the wrong place".
`Equipment` carried a footprint and no coordinates, so the invariant had no
subject and the drawing fell back to a watermark: a pictogram sized as a
fraction of its card, which §16a names three separate prohibitions for.

**These coordinates are derived, and the model says so.** Neither input workbook
states an equipment layout. §8e produces one as a by-product of its contraction
search -- "2A tests deterministic orientations and packing using true equipment
bodies and clearances and selects the smallest feasible room length and width"
-- and that engine is not built here: rooms are currently sized by an area
formula in `derive/dimensions.py`, which §8e reverses. So every placement is
tagged ASSUMED and reaches the Assumptions Appendix. The identity still earns
its keep against them, because it catches the renderer disagreeing with the
model; it must not be read as agreement with an engineer.

**Nothing here is allowed to make a machine smaller.** An `EquipmentPlacement`
carries an origin and an orientation and no size at all, so the footprint the
drawing uses is `Equipment.dims` and can be nothing else. Where the units do not
fit -- two rooms on the tracked equipment matrix, `R-31`'s two palletizers being
100% of its floor area before any clearance -- they are placed anyway and
overflow their room. §16a: the defect "is an engineering sizing failure owned by
Module 2A" and "is never resolved by scaling, cropping, moving or omitting the
equipment illustration". A gate reports it; the packer does not hide it.

**The rule is a shelf pack, and it is a drawing convention rather than an
engineering layout.** Units are laid along the room's length axis in descending
footprint order, wrapping to a new shelf when the row is full. Nothing about it
claims to be the arrangement an engineer would choose -- §8e's clearance-aware
contraction search is what would -- but it is deterministic, it never overlaps,
and it packs 28 of the 30 equipment-holding rooms on the tracked matrix inside
their own walls. The two it does not are the two no arrangement could.

A unit is drawn turned only where turning is what makes its room fit: 4 of 49 on
that matrix. An earlier ranking preferred the tighter packing and turned 34 of
them, which is a drawing stating an orientation for two machines in three that
no input gave, in exchange for tidiness.
"""

from __future__ import annotations

from collections.abc import Sequence
from decimal import Decimal

from pharma_layout.model.entities import Equipment, EquipmentPlacement, Room
from pharma_layout.model.enums import Confidence
from pharma_layout.model.units import Metres

__all__ = ["place_equipment", "unplaceable"]


def _units(items: Sequence[Equipment]) -> list[tuple[Equipment, int]]:
    """One entry per physical unit, in a stable order.

    §16a: "For quantities greater than one, model every physical unit unless the
    input explicitly establishes one integrated assembly." A register row is a
    requirement; a machine is a machine, and a room that needs three of
    something needs floor for three of them.

    Sorted by footprint descending so the large bodies take their shelves first,
    which is what makes a shelf pack behave, then by ``sid`` so two units of
    identical size still have one order rather than whichever the input happened
    to list first.
    """
    expanded = [(item, n + 1) for item in items for n in range(max(1, item.qty))]
    return sorted(
        expanded,
        key=lambda pair: (
            -(pair[0].dims.length.value * pair[0].dims.width.value),
            -pair[0].dims.length.value,
            pair[0].sid,
            pair[1],
        ),
    )


def _oriented(
    item: Equipment, remaining: Decimal, *, turn_first: bool
) -> tuple[Decimal, Decimal, bool]:
    """The unit's extent along the room's two axes, and whether it was turned.

    ``turn_first`` is which orientation the room is trying; see `_shelves` for
    why a room tries both. Within one attempt the preferred orientation is used
    unless it will not fit the space left on the shelf and the other one will --
    a machine has a front, and turning one that did not need turning states an
    orientation the input never gave.
    """
    length, width = item.dims.length.value, item.dims.width.value
    first = (width, length, True) if turn_first else (length, width, False)
    second = (length, width, False) if turn_first else (width, length, True)
    if first[0] <= remaining or second[0] > remaining:
        return first
    return second


def place_equipment(
    rooms: Sequence[Room], equipment: Sequence[Equipment]
) -> tuple[EquipmentPlacement, ...]:
    """Every physical unit, placed in its room's own coordinates.

    Shelves run along the room's length axis. A unit that does not fit the
    current shelf starts a new one below it; a unit that does not fit the room
    at all is placed regardless and overflows, because that is a fact about the
    room rather than about the drawing.
    """
    held: dict[str, list[Equipment]] = {}
    for item in equipment:
        held.setdefault(item.room_id, []).append(item)

    out: list[EquipmentPlacement] = []
    for room in rooms:
        items = held.get(room.room_id)
        if not items:
            continue
        out.extend(_best(room, _units(items)))
    return tuple(out)


def _best(room: Room, units: Sequence[tuple[Equipment, int]]) -> tuple[EquipmentPlacement, ...]:
    """The better of the room's two shelf packings.

    A greedy per-unit choice cannot see one move ahead, and the case it loses is
    not exotic. `R-30` on the tracked matrix holds two 3.5 x 2.0 m case packers
    in a 5.1 x 3.8 m room: taken one at a time each fits unturned, they will not
    share a shelf, the second starts a new one and the pair is 4.0 m deep in a
    3.8 m room. Turned, both are 2.0 m along and 3.5 m across, they share one
    shelf, and the arrangement fits with room to spare.

    So the room is packed twice -- once preferring each orientation -- and the
    better result wins. Two candidates rather than a search: it is enough for
    the case that occurs, it is obviously deterministic, and a room-sizing
    engine under §8e will replace the whole thing with a clearance-aware
    contraction search rather than a cleverer version of this.

    "Better" is fitting, and then unturned -- in that order and with nothing
    else in it. Ranking by compactness instead turned 34 of the 49 units on the
    tracked matrix, which is a drawing asserting an orientation for two machines
    in three that no input ever stated, bought for tidier packing. Fit is a fact
    about the room; tidiness is a preference, and a preference is not worth a
    claim. A room whose units fit unturned shows them unturned.
    """
    candidates = [_shelves(room, units, turn_first=turn) for turn in (False, True)]
    return min(candidates, key=lambda c: (not _fits(room, c), candidates.index(c)))[0]


def _fits(room: Room, candidate: tuple[tuple[EquipmentPlacement, ...], Decimal, Decimal]) -> bool:
    return candidate[1] <= room.dims.length.value and candidate[2] <= room.dims.width.value


def _shelves(
    room: Room, units: Sequence[tuple[Equipment, int]], *, turn_first: bool
) -> tuple[tuple[EquipmentPlacement, ...], Decimal, Decimal]:
    """One shelf packing, with the extent it reached along each axis."""
    span = room.dims.length.value
    cursor = Decimal(0)
    shelf_top = Decimal(0)
    shelf_depth = Decimal(0)
    widest = Decimal(0)
    placed: list[EquipmentPlacement] = []
    for item, ordinal in units:
        along, across, rotated = _oriented(item, span - cursor, turn_first=turn_first)
        if cursor > 0 and cursor + along > span:
            cursor, shelf_top, shelf_depth = Decimal(0), shelf_top + shelf_depth, Decimal(0)
            along, across, rotated = _oriented(item, span, turn_first=turn_first)
        placed.append(
            EquipmentPlacement(
                sid=item.sid,
                room_id=room.room_id,
                ordinal=ordinal,
                origin_length=Metres(cursor),
                origin_width=Metres(shelf_top),
                rotated=rotated,
                confidence=Confidence.ASSUMED,
            )
        )
        cursor = cursor + along
        shelf_depth = max(shelf_depth, across)
        widest = max(widest, cursor)
    return tuple(placed), widest, shelf_top + shelf_depth


def unplaceable(
    rooms: Sequence[Room],
    equipment: Sequence[Equipment],
    placements: Sequence[EquipmentPlacement],
) -> tuple[str, ...]:
    """Rooms whose units, as placed, reach outside their own walls.

    Read back off the placements rather than recomputed from the packing rule,
    so a packer that started overflowing would be caught by the same check that
    reports the rooms that were always too small. The two questions -- did the
    rule work, and is the room big enough -- have one answer here on purpose.
    """
    dims = {room.room_id: room.dims for room in rooms}
    sizes = {item.sid: item.dims for item in equipment}
    out: set[str] = set()
    for p in placements:
        room = dims.get(p.room_id)
        size = sizes.get(p.sid)
        if room is None or size is None:
            continue
        along, across = size.length.value, size.width.value
        if p.rotated:
            along, across = across, along
        if (
            p.origin_length.value + along > room.length.value
            or p.origin_width.value + across > room.width.value
        ):
            out.add(p.room_id)
    return tuple(sorted(out))
