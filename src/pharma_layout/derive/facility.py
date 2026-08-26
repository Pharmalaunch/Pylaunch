"""Assembling the canonical model: the order the generators run in.

The sequence matters more than any individual step, because each one changes
what the next one sees:

1. **Candidate rooms** from the matrix, in zone-then-sequence order.
2. **Roles** detected from operation text -- reception and the finished-goods
   terminus -- while the sequence is still purely matrix-derived, so a generated
   room can never be mistaken for one.
3. **Internal Dispatch** inserted immediately after the terminus, which is where
   §10 requires it and what §7d's row-end pinning later works from.
4. **Support rooms** appended: QC, then utilities, which the spec packs last.
5. **Change rooms** inserted last, walking the *whole* finished sequence. Running
   the walk after the appends rather than before is deliberate -- the transition
   out of the last production room into the QC cluster is a real cleanliness
   boundary, and a walk over matrix rooms alone would miss it.
6. **Numbering**, once nothing further will be inserted.

The order of ``model.rooms`` is the packing order. Layout consumes it as given
and renumbers from the packed coordinates; nothing between here and there may
re-sort it, because change rooms sit at boundary positions that no sort key can
reproduce.
"""

from __future__ import annotations

from collections.abc import Mapping, Sequence
from dataclasses import replace

from pharma_layout.config.resolved import ResolvedConfig
from pharma_layout.derive.doors import attach_doors
from pharma_layout.derive.heights import resolve_heights
from pharma_layout.derive.numbering import Numbering
from pharma_layout.derive.placement import place_equipment, unplaceable
from pharma_layout.derive.provenance import assumption_notes, open_item_notes
from pharma_layout.derive.roles import RoleDetector
from pharma_layout.derive.rooms import RoomDeriver, equipment_for
from pharma_layout.derive.support import ChangeRoomEngine, DispatchEngine, SupportRoomEngine
from pharma_layout.errors import DeriveError, InvariantError, LimitExceeded
from pharma_layout.model.entities import RoleTags, Room, SourceRecord
from pharma_layout.model.fdm import FacilityDataModel, ScaleCounts
from pharma_layout.model.units import Metres
from pharma_layout.normalize.resolver import VocabularyReport

__all__ = ["build_facility"]


def build_facility(
    records: Sequence[SourceRecord],
    config: ResolvedConfig,
    *,
    input_digest: str,
    option_selected: str | None = None,
) -> FacilityDataModel:
    """Derive the whole facility from normalised records."""
    if not records:
        raise DeriveError(
            "E-DRV-001",
            "No equipment rows survived ingest, so no room can be derived.",
            remediation="Check the input with `pharmalayout inspect`; an empty facility is "
            "worse than a refusal.",
            context={"records": 0},
        )

    report = VocabularyReport()
    deriver = RoomDeriver.from_config(config)
    attrs = deriver.attrs

    matrix_rooms = deriver.candidates(records, report=report)
    roles = RoleDetector.from_config(config).detect(matrix_rooms)

    sequence = list(matrix_rooms)
    dispatch = DispatchEngine.from_config(config, attrs, deriver.dims)
    dispatch_handle = _place_dispatch(sequence, dispatch, roles.terminus, report=report)

    sequence.extend(
        SupportRoomEngine.from_config(config, attrs, deriver.dims).generate(records, report=report)
    )

    changes = ChangeRoomEngine.from_config(config, attrs, deriver.dims)
    ordered, serves = changes.insert(sequence, report=report)

    _check_room_limit(ordered, config)
    numbering = Numbering.from_config(config)
    rooms = numbering.apply(ordered)
    by_handle = _index_by_handle(rooms)
    rooms = _attach_serves(rooms, serves, by_handle)
    rooms = resolve_heights(rooms, config)
    equipment = equipment_for(rooms, deriver.dims)
    rooms = attach_doors(rooms, equipment, config)
    placements = place_equipment(rooms, equipment)

    model = FacilityDataModel(
        spec_version=config.text("meta.spec_version"),
        instruction_revision=config.text("meta.instruction_revision"),
        lookup_version=config.text("meta.lookup_version"),
        lookup_digest=config.digest(),
        input_digest=input_digest,
        option_selected=option_selected,
        sharing_policy_id=deriver.policy.policy_id,
        numbering_scheme=numbering.resolved_scheme(buildings=1, rooms=len(rooms)),
        drugs=tuple(sorted({r.drug for r in records})),
        records=tuple(sorted(records, key=lambda r: r.sid)),
        rooms=rooms,
        equipment=equipment,
        units=placements,
        buildings=(),
        site=(),
        routes=(),
        flows=(),
        sheets=(),
        roles=RoleTags(
            material_reception=by_handle[roles.material_reception.key.render()],
            terminus=by_handle[roles.terminus.key.render()],
            internal_dispatch=by_handle[dispatch_handle] if dispatch_handle else None,
        ),
        zone_codes=tuple(
            sorted((str(k), str(v)) for k, v in config.mapping("zones.codes").items())
        ),
        assumptions=assumption_notes(rooms),
        open_items=open_item_notes(
            rooms,
            report,
            deriver.policy.criteria,
            equipment=equipment,
            corridor_width=Metres(config.decimal("layout.corridor_width_m")),
            over_full=unplaceable(rooms, equipment, placements),
        ),
        counts=_counts(records, rooms, equipment),
    )
    model.invariants()
    return model


# ---------------------------------------------------------------- assembly


def _place_dispatch(
    sequence: list[Room], dispatch: DispatchEngine, terminus: Room, *, report: VocabularyReport
) -> str | None:
    """Put Internal Dispatch immediately after the finished-goods terminus.

    Adjacency here is what §7d's row-end pinning later has to preserve; the two
    rules only work together if the pair is adjacent in the candidate sequence
    before packing sees it.
    """
    if not dispatch.enabled:
        return None
    already = dispatch.existing(sequence)
    if already is not None:
        return already.key.render()

    room = dispatch.generate(report=report)
    sequence.insert(sequence.index(terminus) + 1, room)
    return room.key.render()


def _check_room_limit(rooms: Sequence[Room], config: ResolvedConfig) -> None:
    ceiling = config.integer("limits.max_rooms")
    if len(rooms) > ceiling:
        raise LimitExceeded(
            "E-LIM-003",
            f"The derived facility has {len(rooms)} rooms.",
            limit_key="limits.max_rooms",
            limit=ceiling,
            observed=len(rooms),
        )


def _index_by_handle(rooms: Sequence[Room]) -> Mapping[str, str]:
    """Map each room's derivation key to its assigned id.

    The handle is what the generators pass around before numbering exists. A
    collision would silently point two rooms at one id, so it is an invariant
    violation rather than something to disambiguate.
    """
    index: dict[str, str] = {}
    for room in rooms:
        handle = room.key.render()
        if handle in index:
            raise InvariantError(
                "E-INV-049",
                f"Two rooms share the derivation key {handle!r} ({index[handle]} and "
                f"{room.room_id}).",
                context={"handle": handle},
            )
        index[handle] = room.room_id
    return index


def _attach_serves(
    rooms: Sequence[Room], serves: Mapping[str, tuple[str, ...]], by_handle: Mapping[str, str]
) -> tuple[Room, ...]:
    """Resolve each change room's served-room handles to real ids."""
    if not serves:
        return tuple(rooms)
    return tuple(
        replace(room, serves=tuple(by_handle[h] for h in serves[room.key.render()]))
        if room.key.render() in serves
        else room
        for room in rooms
    )


def _counts(
    records: Sequence[SourceRecord], rooms: Sequence[Room], equipment: Sequence[object]
) -> ScaleCounts:
    return ScaleCounts(
        drugs=len({r.drug for r in records}),
        source_rows=len(records),
        rooms=len(rooms),
        equipment_items=len(equipment),
        buildings=0,
        sheets=0,
        room_rows=0,
        corridors=0,
    )
