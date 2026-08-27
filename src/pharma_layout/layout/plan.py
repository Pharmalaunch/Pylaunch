"""The layout stage: from a derived model to a placed one.

    size cells  ->  wrap into rows  ->  refine  ->  place  ->  renumber  ->  sheets

**Renumbering is the step that is easy to skip and wrong to skip.** Derive
assigns ids in candidate order so its registers have something to cite, but §9
requires the final numbering to come from the *packed* reading order -- top to
bottom, then left to right, ties by room name. Those are different orders the
moment a card wraps to a new row. Renumbering here means every id that reaches
File 1, File 2 and every register is the one the sheet actually reads in, and it
happens through a single rename pass so a stale id cannot survive in one
structure while another is updated.

The pass has to reach everything that holds a room id: rooms, placements, the
equipment register, the role tags, and each change room's served-room list. Any
one of them left behind is a dangling reference the model invariants catch --
which is why they run immediately afterwards rather than at the end of the run.
"""

from __future__ import annotations

from collections.abc import Mapping, Sequence
from dataclasses import dataclass, replace
from decimal import Decimal

from pharma_layout.config.resolved import ResolvedConfig
from pharma_layout.derive.numbering import Numbering
from pharma_layout.derive.sitecontext import resolve_site_context
from pharma_layout.derive.utilities import resolve_utilities
from pharma_layout.errors import LayoutError
from pharma_layout.layout.cells import CellSizer
from pharma_layout.layout.flows import FlowBuilder
from pharma_layout.layout.grid import Grid, GridBuilder
from pharma_layout.layout.refine import RefinementReport, Refiner, material_sequence
from pharma_layout.layout.routes import RouteBuilder
from pharma_layout.layout.rows import PlannedRow, RowPlanner, reception_jumps_a_change_room
from pharma_layout.layout.sheets import SheetPlanner
from pharma_layout.layout.site import SiteBuilder, boundary_polyline
from pharma_layout.layout.spatial import overlapping
from pharma_layout.model.dim import DimFormatter
from pharma_layout.model.entities import (
    Building,
    Door,
    FlowLeg,
    Placement,
    ProvenanceNote,
    RoleTags,
    Room,
    Shutter,
    VehicleRoute,
)
from pharma_layout.model.enums import Confidence, RoomKind
from pharma_layout.model.fdm import FacilityDataModel
from pharma_layout.model.geometry import Rect
from pharma_layout.model.sortkeys import room_id_sort_value
from pharma_layout.model.units import Scale, Units

__all__ = ["LayoutResult", "build_layout", "item_dimensions"]


def item_dimensions(model: FacilityDataModel, config: ResolvedConfig) -> Mapping[str, str]:
    """Each Equipment Register item's dimension string, keyed by source record.

    One function so layout and the renderer cannot produce two different
    answers. Both need it: layout to reserve the equipment block's height, the
    card to print the line.

    **Keyed by every row a machine answers, not by its lead row.** §8e's
    plant-level reconciliation installs one machine where several rows describe
    the same requirement, so `model.equipment` stopped carrying an entry per
    record. Keying on `item.sid` alone left the collapsed rows with no
    dimensions -- and `cells.item_lines`, which groups rows by label *and
    rendered dimensions*, then read one row as `2.0 x 1.5 m` and its twin as
    blank and drew the two identical entries it exists to prevent.
    """
    formatter = DimFormatter.from_config(config)
    return {
        sid: formatter.render(item.dims)
        for item in model.equipment
        for sid in (item.sids or (item.sid,))
    }


_BUILDING_ID = "B1"


@dataclass(frozen=True, slots=True)
class LayoutResult:
    model: FacilityDataModel
    rows: tuple[PlannedRow, ...]
    refinement: RefinementReport


def build_layout(model: FacilityDataModel, config: ResolvedConfig, scale: Scale) -> LayoutResult:
    """Place every room, renumber from the packed coordinates, plan the sheets."""
    sizer = CellSizer.from_config(config, scale)
    # The same strings the card prints, rendered by the same formatter, because
    # the equipment block wraps against them: measuring one thing here and
    # drawing another is how a card comes to overflow the space reserved for it.
    item_dims = item_dimensions(model, config)
    cells = tuple(sizer.size(room, item_dims) for room in model.rooms)

    planner = RowPlanner.from_config(config)
    displaced = reception_jumps_a_change_room(cells, model.roles)
    rows = planner.plan(cells, model.roles)

    refiner = Refiner.from_config(config)
    rows, refinement = refiner.refine(rows, material_sequence(model.rooms))

    # The site context strip sits above Corridor 1, so the grid starts below it.
    site = SiteBuilder.from_config(config)
    margin = Units(config.decimal("layout.sheet_margin_units"))
    grid = GridBuilder.from_config(config, scale).build(
        rows, top=margin + site.box_height + site.box_gap
    )
    _assert_no_overlap(grid)

    # §8m: the Bottom Utility Row is what this facility's own records require,
    # resolved here rather than read from a list, so a plant needing water for
    # injection and one needing none no longer draw the same boxes.
    utilities = resolve_utilities(model.rooms, config)
    strips = site.build(
        grid.envelope,
        above=margin,
        below=grid.envelope.bottom + site.box_gap,
        utilities=utilities.elements,
        context=resolve_site_context(model.roles, config),
    )
    routed = RouteBuilder.from_config(config).build(
        grid.placements, model.roles, strips, grid.envelope
    )
    grid = replace(grid, placements=routed.placements)

    numbering = Numbering.from_config(config)
    model, grid, mapping = _renumber(model, grid, numbering, buildings=1)
    routes = tuple(replace(r, endpoint_room_id=mapping[r.endpoint_room_id]) for r in routed.routes)
    notes = tuple(_renamed_note(n, mapping) for n in routed.notes)

    # Last, because a leg names two rooms and the ids only settle at renumbering.
    flows = FlowBuilder.from_config(config).build(
        model.rooms, grid.placements, grid.corridors, model.roles, grid.envelope
    )

    sheets = SheetPlanner.from_config(config).plan(model.rooms, buildings=1)
    building = Building(
        building_id=_BUILDING_ID,
        seq=1,
        envelope=grid.envelope,
        rows=grid.rows,
        corridors=grid.corridors,
        placements=grid.placements,
        zone_runs=grid.zone_runs,
    )

    placed = replace(
        model,
        buildings=(building,),
        site=strips.all,
        landscaping=strips.landscaping,
        routes=routes,
        flows=flows.legs,
        site_boundary=boundary_polyline(
            _sheet_rect(grid.envelope, strips.boxes(), routes, flows.legs, margin),
            Units(config.decimal("site.boundary_offset_units")),
        ),
        sheets=sheets,
        numbering_scheme=numbering.resolved_scheme(buildings=1, rooms=len(model.rooms)),
        counts=replace(
            model.counts,
            buildings=1,
            sheets=len(sheets),
            room_rows=len(grid.rows),
            corridors=len(grid.corridors),
        ),
        assumptions=(*model.assumptions, *_notes(refinement, grid)),
        open_items=(
            *model.open_items,
            *_displacement_note(displaced, model.roles),
            *_residual_note(building),
            *notes,
            *flows.notes,
        ),
    )
    placed.invariants()
    return LayoutResult(model=placed, rows=rows, refinement=refinement)


def _residual_note(building: Building) -> tuple[ProvenanceNote, ...]:
    """How much of the drawn envelope corresponds to nothing in the model.

    §16l: "Any visually substantial blank area bounded by room, corridor,
    building or block lines must map to exactly one approved physical record or
    to the union of smaller approved records. A region with no mapped record, no
    purpose, a purpose stated only as provisional, or a geometry larger than its
    approved record is a failure."

    Measured and reported rather than gated, and the distinction matters. A gate
    needs to be able to tell a facility that satisfies it from one that does
    not, and this build has no vocabulary in which any facility could: there is
    no wall record, no residual-area record and no §8e-2 residual space audit,
    so *every* void is unmapped by construction. A blocking gate that can only
    ever return one answer is a constant wearing a check's clothes, and this
    project has an explicit rule against the mirror image of it.

    So the figure is stated where a reviewer reads it, and §16l's gate waits for
    the records that would give it a subject -- the same reasoning that left
    §16a's nested-containment invariant unwritten while no sub-assembly exists.
    """
    envelope = building.envelope.width.value * building.envelope.height.value
    if envelope <= 0:
        return ()
    mapped = (
        sum(p.rect.width.value * p.rect.height.value for p in building.placements)
        + sum(c.band.width.value * c.band.height.value for c in building.corridors)
        + sum(z.band.width.value * z.band.height.value for z in building.zone_runs)
    )
    share = (envelope - mapped) * Decimal(100) / envelope
    if share <= 0:
        return ()
    return (
        ProvenanceNote(
            tag=Confidence.ASSUMED,
            spec_ref="step-5 §16l, step-5 §8e-2",
            text=f"{share.quantize(Decimal('0.1'))}% of the drawn building envelope maps to no "
            "record in the model: the space between cards in a row, the slack a row leaves at "
            "its end, and the depth a shallow room leaves under the deepest reserve in its row. "
            "Some of it is real circulation and wall thickness that a facility has and this "
            "model does not name; section 16l requires every such region to map to exactly one "
            "approved physical record, and the residual space audit of section 8e-2 is what "
            "produces those records. Until it exists this figure is reported rather than gated, "
            "because a check no facility could pass carries no information about any of them.",
            subjects=(building.building_id,),
        ),
    )


# ------------------------------------------------------------------ renumber


def _renumber(
    model: FacilityDataModel, grid: Grid, numbering: Numbering, *, buildings: int
) -> tuple[FacilityDataModel, Grid, Mapping[str, str]]:
    """Assign ids from the packed reading order and rewrite every reference."""
    by_id = {room.room_id: room for room in model.rooms}
    # SPEC-v2 §8f: number in fill order -- top to bottom by Room Row, and within
    # a row the direction it was actually filled -- so a consecutive pair of ids
    # is a pair of physical neighbours. `grid.rows` carries each row's ids in
    # fill order already; flattening top to bottom is that reading order. For a
    # straight (non-serpentine) fill this is identical to a (y, x) sort, because
    # fill order and left-to-right agree; for a serpentine row it is the mirror,
    # which is exactly the point.
    rooms_in_reading_order = tuple(
        by_id[rid] for row in grid.rows for rid in row.room_ids
    )
    numbered = numbering.apply(rooms_in_reading_order, buildings=buildings)
    mapping: Mapping[str, str] = {
        old.room_id: new.room_id for old, new in zip(rooms_in_reading_order, numbered, strict=True)
    }

    rooms = tuple(
        sorted(
            (replace(room, serves=tuple(mapping[s] for s in room.serves)) for room in numbered),
            key=lambda r: room_id_sort_value(r.room_id),
        )
    )
    placements = tuple(
        replace(
            p,
            room_id=mapping[p.room_id],
            door=_renamed_door(p, mapping),
            shutter=_renamed_shutter(p, mapping),
        )
        for p in grid.placements
    )
    equipment = tuple(replace(e, room_id=mapping[e.room_id]) for e in model.equipment)
    roles = RoleTags(
        material_reception=_mapped(model.roles.material_reception, mapping),
        terminus=_mapped(model.roles.terminus, mapping),
        internal_dispatch=_mapped(model.roles.internal_dispatch, mapping),
    )
    row_records = tuple(
        replace(r, room_ids=tuple(mapping[rid] for rid in r.room_ids)) for r in grid.rows
    )
    # A zone run names the rooms it covers, so it is one more structure the
    # rename has to reach. Left behind, it would cite ids that no longer exist
    # and the coverage gate would report every card as unlabelled.
    zone_runs = tuple(
        replace(r, room_ids=tuple(mapping[rid] for rid in r.room_ids)) for r in grid.zone_runs
    )

    return (
        replace(model, rooms=rooms, equipment=equipment, roles=roles),
        replace(grid, placements=placements, rows=row_records, zone_runs=zone_runs),
        mapping,
    )


def _renamed_door(placement: Placement, mapping: Mapping[str, str]) -> Door | None:
    door = placement.door
    return None if door is None else replace(door, room_id=mapping[door.room_id])


def _renamed_shutter(placement: Placement, mapping: Mapping[str, str]) -> Shutter | None:
    shutter = placement.shutter
    return None if shutter is None else replace(shutter, room_id=mapping[shutter.room_id])


def _renamed_note(note: ProvenanceNote, mapping: Mapping[str, str]) -> ProvenanceNote:
    """Rewrite the room ids a route gap cites.

    A note that names a pre-rename id points a reviewer at a room that no longer
    exists, which is worse than not naming one at all.
    """
    subjects = tuple(mapping.get(s, s) for s in note.subjects)
    text = note.text
    for old, new in mapping.items():
        text = text.replace(old, new)
    return replace(note, subjects=subjects, text=text)


def _sheet_rect(
    envelope: Rect,
    boxes: Sequence[Rect],
    routes: Sequence[VehicleRoute],
    flows: Sequence[FlowLeg],
    margin: Units,
) -> Rect:
    """The plot: everything drawn, plus a margin for the boundary line to run in."""
    extent = envelope
    for box in boxes:
        extent = extent.union(box)
    for line in (*(r.polyline for r in routes), *(f.polyline for f in flows)):
        extent = extent.union(line.bounds())
    origin = Units(Decimal(0))
    return Rect(origin, origin, extent.right + margin, extent.bottom + margin)


def _mapped(room_id: str | None, mapping: Mapping[str, str]) -> str | None:
    return None if room_id is None else mapping[room_id]


# --------------------------------------------------------------------- checks


def _assert_no_overlap(grid: Grid) -> None:
    """Zero overlap holds by construction; this proves the construction held.

    The gate re-runs the same scan against the finished model. Checking here as
    well means a packing defect is reported at the stage that caused it, with
    the two rooms named, rather than as a gate failure three stages later.
    """
    scan = overlapping(grid.placements)
    if not scan.clean:
        shown = ", ".join(f"{a}/{b}" for a, b in scan.pairs[:8])
        raise LayoutError(
            "E-LAY-005",
            f"{len(scan.pairs)} pair(s) of room cards overlap after packing: {shown}.",
            remediation="The running-sum placement reserves each card's own footprint plus the "
            "fixed gap, so an overlap means a card grew after its cell was sized. Report it.",
            context={"pairs": len(scan.pairs), "cards": scan.cards},
        )


def _notes(refinement: RefinementReport, grid: Grid) -> tuple[ProvenanceNote, ...]:
    """What the placement decided that the input did not state."""
    notes = [
        ProvenanceNote(
            tag=Confidence.ASSUMED,
            spec_ref="7a, 8g",
            text=f"Phase 2 refinement ran {refinement.passes_run} pass(es) and applied "
            f"{len(refinement.swaps_applied)} swap(s), restricted to exchanges within a single "
            "Room Row. The spec's literal reading permits any swap within a zone, which with "
            "dimension-scaled cards would re-wrap the sheet for every candidate.",
            subjects=tuple(f"{a}<->{b}" for a, b in refinement.swaps_applied),
        ),
        ProvenanceNote(
            tag=Confidence.ASSUMED,
            spec_ref="7c",
            text=f"{len(grid.corridors)} corridor band(s) were generated for "
            f"{len(grid.rows)} Room Row(s). Each room carries one schematic door onto the "
            "corridor bordering its row; this is a generic adjacency convention, not a "
            "validated door schedule.",
            subjects=tuple(f"Corridor {c.number}" for c in grid.corridors),
        ),
    ]
    return tuple(notes)


def _displacement_note(displaced: bool, roles: RoleTags) -> tuple[ProvenanceNote, ...]:
    """Disclose a pinning move that reordered the change-room walk."""
    if not displaced:
        return ()
    return (
        ProvenanceNote(
            tag=Confidence.ASSUMED,
            spec_ref="7d, 11, 12a",
            text="Material Reception was pinned to Row 1 Column 1 from a position after one or "
            "more change rooms. Those change rooms were placed by walking the candidate sequence "
            "before pinning, so at least one now gates a cleanliness transition that has moved. "
            "A reviewer should confirm the personnel transitions on the drawing.",
            subjects=(roles.material_reception,) if roles.material_reception else (),
        ),
    )


def unplaced(model: FacilityDataModel) -> Sequence[Room]:
    """Rooms with no placement, which the invariants also refuse.

    Kept as a named query because the Room Layout gate reports the count and the
    kinds, and a support room slipping out of the packing order is the failure
    mode most likely to produce one.
    """
    placed = {p.room_id for b in model.buildings for p in b.placements}
    return [r for r in model.rooms if r.room_id not in placed and r.kind is not RoomKind.MATRIX]
