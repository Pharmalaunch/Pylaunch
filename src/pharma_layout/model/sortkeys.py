"""Every ordering in the system, in one file.

The determinism contract requires that every output list be sorted by an
explicit stated key, and that file-read order or hash-map iteration order never
reach an output. Collecting the keys here makes that auditable: there is one
place to look to see what the orderings *are*, and a reviewer can check them
against the spec without reading five modules.

Callers sort even when the input is already believed sorted. The cost is
negligible against a few thousand rooms, and it removes an invariant a future
reader would otherwise have to trust.
"""

from __future__ import annotations

from collections.abc import Callable
from typing import Any

from pharma_layout.model.entities import (
    Equipment,
    FlowLeg,
    IconAssignment,
    Placement,
    ProvenanceNote,
    Room,
    SourceRecord,
)

__all__ = [
    "CANDIDATE_ORDER",
    "EQUIPMENT_ORDER",
    "FLOW_ORDER",
    "ICON_ORDER",
    "PLACEMENT_ORDER",
    "PROVENANCE_ORDER",
    "READING_ORDER",
    "ROOM_ORDER",
    "SOURCE_ORDER",
    "room_id_sort_value",
]

# Rooms with no process sequence -- support and utility rooms -- sort after
# every sequenced room rather than before, which is what puts them at the end
# of the packing order where the spec wants the utilities cluster.
_NO_SEQUENCE = 10**9


def room_id_sort_value(room_id: str) -> tuple[object, ...]:
    """Sort a room id so numeric parts compare numerically.

    ``R-9`` must precede ``R-10``. Ids are zero-padded in the flat scheme so
    plain string order would work there, but the composite scheme is
    ``B1-WH-014`` and its segments are not uniformly padded across zones.
    Splitting on the separator and comparing digit runs as integers handles both
    without the caller needing to know which scheme is in force.
    """
    return tuple(
        (0, int(chunk), "") if chunk.isdigit() else (1, 0, chunk)
        for chunk in room_id.replace("-", " ").split()
    )


def ROOM_ORDER(room: Room) -> tuple[object, ...]:  # noqa: N802 - a named key, not a class
    """Room Register and every diagram: Room_ID ascending."""
    return room_id_sort_value(room.room_id)


def EQUIPMENT_ORDER(item: Equipment) -> tuple[object, ...]:  # noqa: N802
    """Equipment Register and Appendix E: Room_ID then Source_Record_ID."""
    return (*room_id_sort_value(item.room_id), item.sid)


def SOURCE_ORDER(record: SourceRecord) -> tuple[object, ...]:  # noqa: N802
    """Ingest order, by the id assigned at read time."""
    return (record.sid,)


def ICON_ORDER(icon: IconAssignment) -> tuple[object, ...]:  # noqa: N802
    """Watermark icons follow the detail block line for line.

    One icon per equipment item in Room_ID-then-SID order, so the reader can
    map an icon to the line above it without a legend lookup.
    """
    return (icon.sid,)


def FLOW_ORDER(leg: FlowLeg) -> tuple[object, ...]:  # noqa: N802
    """Material flow by ascending process sequence, personnel by grade order.

    Both are already resolved to an ordinal when the legs are built, so this key
    only has to keep the two traces apart and stable within each.
    """
    return (leg.kind.value, leg.ordinal)


def PLACEMENT_ORDER(placement: Placement) -> tuple[object, ...]:  # noqa: N802
    """Reading order over packed coordinates: top to bottom, then left to right."""
    return (placement.row, placement.col)


def READING_ORDER(placement: Placement) -> tuple[object, ...]:  # noqa: N802
    """Geometric reading order, used to assign room numbers.

    Deliberately keyed on coordinates rather than on row and column indices:
    the spec numbers rooms by traversing the *packed* positions, so the
    numbering cannot silently inherit a pre-pack candidate order.
    """
    return (placement.rect.y.value, placement.rect.x.value)


def PROVENANCE_ORDER(note: ProvenanceNote) -> tuple[object, ...]:  # noqa: N802
    """Appendix entries, grouped by tag then by what they apply to."""
    return (note.tag.value, note.spec_ref, note.text)


def CANDIDATE_ORDER(  # noqa: N802
    zone_position: Callable[[str], int],
) -> Callable[[Room], tuple[object, ...]]:
    """Pre-packing candidate order.

    Ascending zone position, then the lowest process sequence among the room's
    constituent rows, then name. The trailing dedication token keeps the two
    dedicated copies of one operation adjacent.

    Takes the zone-position lookup as an argument because the zone sequence is
    configuration, not a constant -- a sort key that hardcoded it would be one
    more place a project override failed to reach.
    """

    def key(room: Room) -> tuple[object, ...]:
        return (
            zone_position(room.zone),
            room.lead_process_seq if room.lead_process_seq is not None else _NO_SEQUENCE,
            room.name,
            room.key.dedication_token,
        )

    return key


def sorted_by(items: Any, key: Any) -> tuple[Any, ...]:
    """Sort into a tuple, so the result cannot be mutated afterwards."""
    return tuple(sorted(items, key=key))
