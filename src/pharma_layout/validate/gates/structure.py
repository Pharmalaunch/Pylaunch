"""Gates over the model: overlap, traceability, dimension consistency.

Each returns evidence rather than a verdict. The framework decides PASS or FAIL
from whether every measurement holds, which is why a gate cannot assert its own
success.
"""

from __future__ import annotations

from collections import Counter
from collections.abc import Callable, Sequence
from decimal import Decimal
from itertools import pairwise
from typing import Final

from pharma_layout.config.resolved import ResolvedConfig
from pharma_layout.derive.doors import governing_side
from pharma_layout.layout.grid import corridor_count, door_edge
from pharma_layout.layout.spatial import RectIndex, overlapping
from pharma_layout.model.dim import DimFormatter
from pharma_layout.model.enums import Edge, FlowKind, RoomKind, Severity, SiteSlot
from pharma_layout.model.fdm import FacilityDataModel
from pharma_layout.model.geometry import Rect
from pharma_layout.model.sortkeys import room_id_sort_value
from pharma_layout.model.units import Scale, Units
from pharma_layout.programme import build_programme
from pharma_layout.render.canvas import RenderedSheet
from pharma_layout.validate.gate import Evidence, GateContext, gate

#: Which edge of a rectangle each shutter elevation names. A shutter is on the
#: outer wall when the edge its card presents matches the envelope's own.
_WALL_OF: Final[dict[Edge, Callable[[Rect], Units]]] = {
    Edge.LEFT: lambda r: r.x,
    Edge.RIGHT: lambda r: r.right,
    Edge.TOP: lambda r: r.y,
    Edge.BOTTOM: lambda r: r.bottom,
}
#: How far off the wall a shutter may sit. Half a unit absorbs the rounding in
#: a justified row's gap arithmetic without absorbing a defect; the overrun
#: this check was written for was 230.
_SHUTTER_TOLERANCE: Final = Decimal("0.5")
#: How far a site panel's edge may sit from the room-grid edge. Half a unit is
#: below what a plotter resolves; the panels are laid out to meet the grid exactly.
_PANEL_TOLERANCE: Final = Decimal("0.5")

__all__: list[str] = []

#: Rooms generated at facility level have no matrix linkage by design, so the
#: traceability rule exempts them -- but only if they are also tagged, which is
#: what stops "untraceable and unlabelled" from passing.
_SUPPORT_KINDS = frozenset(
    {
        RoomKind.QC_SUPPORT,
        RoomKind.UTILITY_SUPPORT,
        RoomKind.CHANGE,
        RoomKind.AIRLOCK,
        RoomKind.DISPATCH,
    }
)

#: A centimetre, and the most one rounded span can be adrift from its true
#: length. The area programme's tolerance is built from these rather than
#: chosen, so it scales with the facility instead of fitting one of them.
_CENT: Final = Decimal("0.01")
_HALF_CENT: Final = Decimal("0.005")


def _model(ctx: GateContext) -> FacilityDataModel:
    assert isinstance(ctx.model, FacilityDataModel)
    return ctx.model


def _config(ctx: GateContext) -> ResolvedConfig:
    assert isinstance(ctx.config, ResolvedConfig)
    return ctx.config


@gate(
    id="G01_ROOM_LAYOUT",
    title="Room Layout (zero overlap)",
    spec_ref="§19, §20.1, §25b",
    severity=Severity.BLOCKING,
    narrative="Spatial test over {rooms_tested} room rectangles returned "
    "{overlapping_pairs} intersections.",
)
def room_layout(ctx: GateContext) -> Sequence[Evidence]:
    """No two room cards may share interior area.

    Runs through the spatial index, which is what gives the spec's complexity
    bound. The brute-force pairwise scan is kept as the oracle the index is
    tested against rather than as the thing that ships -- an index and a
    reference implementation that agree on a thousand random rectangle sets is
    a stronger claim than either alone.
    """
    model = _model(ctx)
    placements = model.placements()
    if not placements:
        return ()

    scan = overlapping(placements)
    clashes = [f"{a}/{b}" for a, b in scan.pairs]
    return (
        Evidence("rooms_tested", str(len(placements)), str(len(placements))),
        Evidence("overlapping_pairs", str(len(clashes)), "0", tuple(sorted(clashes))),
    )


@gate(
    id="G11_TRACEABILITY",
    title="Traceability",
    spec_ref="§20.11, §22",
    severity=Severity.BLOCKING,
    narrative="{traced_rooms} rooms carry a source record; {untraceable_rooms} are "
    "untraceable and unlabelled.",
)
def traceability(ctx: GateContext) -> Sequence[Evidence]:
    """Every room is either linked to a source record or tagged as support.

    The spec's phrasing is the useful part: no room may be untraceable *and*
    unlabelled at the same time. A utility room with no matrix rows is fine; an
    unexplained room with none is not.
    """
    model = _model(ctx)
    if not model.rooms:
        return ()

    orphans = [r.room_id for r in model.rooms if not r.records and r.kind not in _SUPPORT_KINDS]
    traced = sum(1 for r in model.rooms if r.records)
    return (
        Evidence("traced_rooms", str(traced), str(traced)),
        Evidence("untraceable_rooms", str(len(orphans)), "0", tuple(sorted(orphans))),
    )


@gate(
    id="G17_DIMENSION_CONSISTENCY",
    title="Room / Equipment Dimension Consistency",
    spec_ref="§20.17, §13a, §13c",
    severity=Severity.BLOCKING,
    narrative="{dimensions_compared} dimension strings on the drawing match the register "
    "character for character; {mismatches} differ.",
)
def dimension_consistency(ctx: GateContext) -> Sequence[Evidence]:
    """A dimension on a card must equal its register entry exactly.

    Structurally this passes today, because the card and the register call the
    same formatter on the same value. That is the point: the gate is the
    regression detector for the day somebody adds a round() in the renderer, or
    a second formatting path appears.
    """
    model = _model(ctx)
    formatter = ctx.formatter
    if not ctx.sheets or not model.rooms or formatter is None:
        return ()

    # Re-render each register value independently and compare it to the text
    # the card actually emitted. Reading the ledger rather than the renderer's
    # intent is what makes this a check and not a restatement.
    assert isinstance(formatter, DimFormatter)
    expected = {r.room_id: formatter.render(r.dims) for r in model.rooms}

    # Every printed dimension is compared; the *count* is of distinct rooms.
    # §16n's reviewability panels show the same rooms on several sheets, so a
    # room's dimension legitimately appears more than once -- and a count of
    # entries would exceed the register and fail a drawing that is correct. What
    # the gate is actually asserting is that no printed dimension disagrees with
    # the register, which is unchanged.
    compared: set[str] = set()
    mismatched: list[str] = []
    for sheet in (s for s in ctx.sheets if isinstance(s, RenderedSheet)):
        for entry in sheet.ledger:
            if entry.role != "ROOM_DIM":
                continue
            want = expected.get(entry.owner_id)
            if want is None:
                mismatched.append(f"{entry.owner_id or '(unowned)'}: no register entry")
                continue
            compared.add(entry.owner_id)
            if entry.text != want:
                mismatched.append(f"{entry.owner_id}: card {entry.text!r} != register {want!r}")

    tagged = {
        entry.owner_id
        for sheet in ctx.sheets
        if isinstance(sheet, RenderedSheet)
        for entry in sheet.ledger
        if entry.role == "ROOM_DIM"
    }
    missing = sorted(set(expected) - tagged)
    return (
        Evidence("dimensions_compared", str(len(compared)), str(len(expected))),
        Evidence("mismatches", str(len(mismatched)), "0", tuple(sorted(mismatched))),
        Evidence("rooms_without_a_dimension_tag", str(len(missing)), "0", tuple(missing)),
    )


@gate(
    id="G13_SCALE_PERFORMANCE",
    title="Scale / performance",
    spec_ref="§20.13, §25b, §12",
    severity=Severity.ADVISORY,
    narrative="{drugs} product(s), {source_rows} source rows -> {rooms} rooms "
    "({rooms_dedicated_per_product} dedicated per product under {sharing_policy}), "
    "{buildings} building(s), {sheets} sheet(s).",
)
def scale_performance(ctx: GateContext) -> Sequence[Evidence]:
    """Report what the run processed, and what the sharing engine did with it.

    §25b requires D, R and the sheet count be reported per run "so scalability
    is a verified fact per run rather than an assumed property of the script".
    D was the one of the three missing.

    Dedication is reported beside it because the two are the same measurement.
    §25b requires the count entering §7a be the deduplicated one and not
    ``D x (rooms per drug)``, and the distance between those is exactly the
    number of rooms the sharing engine split. Naming the criterion that split
    each one is what makes the difference readable: a room dedicated by §12c's
    segregation rule is the spec working, and a room dedicated by a house
    policy is a facility posture that somebody chose. Both are legitimate; they
    should not look alike in a report. They did, and a sixth criterion of our
    own dedicated twenty of twenty rooms on the workbook this was calibrated
    against, without that ever appearing in a run summary.
    """
    model = _model(ctx)
    counts = model.counts
    config = _config(ctx)
    max_rooms = config.integer("limits.max_rooms")
    max_sheets = config.integer("limits.max_sheets")

    origin = {str(rule["id"]): str(rule["origin"]) for rule in config.seq("sharing.criteria")}
    dedicated = [room for room in model.rooms if room.key.dedication_token]
    by_criterion: dict[str, int] = {}
    for room in dedicated:
        decided = (room.sharing.deciding_criterion if room.sharing else None) or "(unrecorded)"
        by_criterion[decided] = by_criterion.get(decided, 0) + 1
    breakdown = tuple(
        f"{name} ({origin.get(name, 'unknown')}): {n}" for name, n in sorted(by_criterion.items())
    )
    unrecorded = by_criterion.get("(unrecorded)", 0)

    return (
        Evidence("drugs", str(len(model.drugs)), str(len(model.drugs))),
        Evidence("source_rows", str(counts.source_rows), str(counts.source_rows)),
        Evidence("rooms", str(counts.rooms), str(counts.rooms)),
        Evidence(
            "sharing_policy", config.text("sharing.policy_id"), config.text("sharing.policy_id")
        ),
        Evidence(
            "rooms_dedicated_per_product", str(len(dedicated)), str(len(dedicated)), breakdown
        ),
        # A dedicated room that cannot say which criterion dedicated it is a
        # defect rather than a measurement, so this one has an expectation.
        Evidence("dedications_without_a_reason", str(unrecorded), "0"),
        Evidence("buildings", str(counts.buildings), str(counts.buildings)),
        Evidence("sheets", str(counts.sheets), str(counts.sheets)),
        Evidence("rooms_within_limit", str(counts.rooms <= max_rooms), "True"),
        Evidence("sheets_within_limit", str(counts.sheets <= max_sheets), "True"),
    )


@gate(
    id="G02_ROUTE_BOUNDARY_OVERLAP",
    title="Route / Boundary Overlap",
    spec_ref="§7b, §7g, §8b, §20",
    severity=Severity.BLOCKING,
    narrative="{segments_tested} line segments were tested against {obstacles} room cards, "
    "site boxes and shutters; {intersections} pass through one.",
)
def route_boundary_overlap(ctx: GateContext) -> Sequence[Evidence]:
    """No route, flow leg or boundary line may cross a card or a site box.

    The spec is unusually specific that this is checked mechanically rather than
    by looking at the drawing: a geometric intersection test between every line
    segment and every room or box rectangle, returning zero before either file
    is finalised. So the gate tests exactly that, over the same Liang-Barsky
    kernel the layout stage used to build the lines -- which means a route that
    the builder truncated to stay clear is confirmed clear here by an
    independent pass rather than trusted.

    Applies identically to all three line kinds, without exception, which is the
    spec's own wording.
    """
    model = _model(ctx)
    lines = [(f"{route.kind.value.lower()} route", route.polyline) for route in model.routes]
    lines.extend(
        (f"{leg.kind.value.lower()} flow #{leg.ordinal}", leg.polyline) for leg in model.flows
    )
    if model.site_boundary is not None:
        lines.append(("site boundary", model.site_boundary))
    if not lines:
        return ()

    # Room cards, site boxes and shutter glyphs. A route terminates *at* its own
    # shutter's outer face rather than inside it, so including shutters costs
    # the legitimate routes nothing and catches a trace drawn across one.
    obstacles = RectIndex.of(
        tuple(p.rect for p in model.placements())
        + tuple(e.rect for e in model.site)
        + tuple(p.shutter.glyph for p in model.placements() if p.shutter is not None)
    )
    offenders = sorted({label for label, line in lines if obstacles.crossed_by(line)})
    segments = sum(len(line.segments()) for _, line in lines)
    return (
        Evidence("segments_tested", str(segments), str(segments)),
        Evidence("obstacles", str(len(obstacles.rects)), str(len(obstacles.rects))),
        Evidence("intersections", str(len(offenders)), "0", tuple(offenders)),
    )


@gate(
    id="G09_EXTERIOR_SHUTTER",
    title="Exterior Access & Shutter",
    spec_ref="§7h, §8e, §20",
    severity=Severity.BLOCKING,
    narrative="{roles_detected} exterior roles were detected and {shutters_drawn} carry a "
    "shutter; {undrawn} are recorded without one and {interior} sit off the outer wall.",
)
def exterior_shutter(ctx: GateContext) -> Sequence[Evidence]:
    """A shutter role must carry a shutter, and it must be on the outer wall.

    The spec makes the first failure mode explicit: a role detected and written
    into the register but left off File 2 fails exactly as if it had never been
    detected. So the gate counts roles against drawn glyphs rather than against
    register rows -- an undetected role is not a failure, an undrawn one is.

    The second was found by measuring a sheet that passed. A roller shutter is
    an *exterior* opening; drawn anywhere but the building's perimeter it
    states a truck dock in the middle of the facility. Internal Dispatch is
    pinned to the last column of its row for exactly this reason, and that was
    taken as sufficient -- but the row it ends was not justified, so its last
    column stopped 230 units short of the envelope. The shutter went onto an
    interior wall and the outbound truck route turned back inside the building
    to reach it, with every gate passing.

    Pinning is an argument; the elevation is a measurement. Checked against the
    envelope the shutter's own declared elevation names, so a left-hand dock is
    held to the left wall rather than to whichever edge happens to be nearer.
    """
    model = _model(ctx)
    detected = [
        room_id
        for room_id in (model.roles.material_reception, model.roles.internal_dispatch)
        if room_id is not None
    ]
    if not detected:
        return ()

    drawn = {p.room_id for p in model.placements() if p.shutter is not None}
    undrawn = sorted(set(detected) - drawn)

    interior: list[str] = []
    for building in model.buildings:
        envelope = building.envelope
        for placement in building.placements:
            shutter = placement.shutter
            if shutter is None:
                continue
            wall = _WALL_OF[shutter.elevation](envelope)
            reached = _WALL_OF[shutter.elevation](placement.rect)
            off = abs(reached.value - wall.value)
            if off > _SHUTTER_TOLERANCE:
                interior.append(
                    f"{placement.room_id}: {shutter.elevation.value.lower()} shutter is "
                    f"{off.quantize(Decimal('0.1'))} units inside the envelope"
                )

    return (
        Evidence("roles_detected", str(len(detected)), str(len(detected))),
        Evidence("shutters_drawn", str(len(drawn & set(detected))), str(len(detected))),
        Evidence("undrawn", str(len(undrawn)), "0", tuple(undrawn)),
        Evidence("interior", str(len(interior)), "0", tuple(sorted(interior))),
    )


@gate(
    id="G07_CORRIDOR_SEQUENCING",
    title="Corridor Sequencing",
    spec_ref="§7d, §8c, §8d, §20",
    severity=Severity.BLOCKING,
    narrative="{room_rows} Room Rows produced {corridors} corridor bands, numbered "
    "{numbering}; the insertion rule requires {expected}.",
)
def corridor_sequencing(ctx: GateContext) -> Sequence[Evidence]:
    """Corridor count and numbering follow from the row count, not from a constant.

    Recomputed here from the actual rows rather than read back off the model, so
    a hardcoded corridor count anywhere would show up as a disagreement.
    """
    model = _model(ctx)
    if not model.buildings:
        return ()

    building = model.buildings[0]
    expected = corridor_count(len(building.rows))
    numbers = [c.number for c in building.corridors]
    contiguous = numbers == list(range(1, len(numbers) + 1))
    return (
        Evidence("room_rows", str(len(building.rows)), str(len(building.rows))),
        Evidence("corridors", str(len(building.corridors)), str(expected)),
        Evidence("expected", str(expected), str(expected)),
        Evidence(
            "numbering", "contiguous from 1" if contiguous else str(numbers), "contiguous from 1"
        ),
    )


@gate(
    id="G05_DOOR_COVERAGE",
    title="Room-to-Corridor Door Coverage",
    spec_ref="§7e, §20",
    severity=Severity.BLOCKING,
    narrative="{rooms} rooms each carry one corridor door; {without} have none and "
    "{wrong_edge} open onto the wall shared with the neighbouring row.",
)
def door_coverage(ctx: GateContext) -> Sequence[Evidence]:
    """Every room doors onto the corridor bordering its row, on the right edge.

    The edge check is the substance. Coverage alone would pass a sheet where
    every door is on the bottom edge -- the specific defect §7e exists to
    prevent, where every first-row door opens against the wall it shares with
    the row beneath instead of into the corridor above it.
    """
    model = _model(ctx)
    placements = model.placements()
    if not placements:
        return ()

    without = sorted(p.room_id for p in placements if p.door is None)
    wrong = sorted(
        p.room_id
        for p in placements
        if p.door is not None and p.door.edge is not door_edge(p.row - 1)
    )
    return (
        Evidence("rooms", str(len(placements)), str(len(placements))),
        Evidence("without", str(len(without)), "0", tuple(without)),
        Evidence("wrong_edge", str(len(wrong)), "0", tuple(wrong)),
    )


@gate(
    id="G24_ROW_OCCUPANCY",
    title="Row Occupancy",
    spec_ref="§7d, §20",
    severity=Severity.BLOCKING,
    narrative="{rows} Room Rows hold at most {widest} rooms against a cap of {cap}; "
    "{over_cap} exceed it.",
)
def row_occupancy(ctx: GateContext) -> Sequence[Evidence]:
    """No row exceeds the ten-room cap.

    The spec also forbids a *premature* wrap -- a row ended before either limit
    was reached. That half cannot be checked from geometry alone, because the
    forced termination after Internal Dispatch is a legitimate early end that
    looks identical to a defect; the row planner records which limit ended each
    row, and the reason is what the Appendix carries.
    """
    model = _model(ctx)
    if not model.buildings:
        return ()

    building = model.buildings[0]
    cap = _config(ctx).integer("layout.max_rooms_per_row")
    counts = [len(r.room_ids) for r in building.rows]
    widest = max(counts, default=0)
    over = [str(r.number) for r in building.rows if len(r.room_ids) > cap]
    return (
        Evidence("rows", str(len(counts)), str(len(counts))),
        # Informational: the observed value is its own expectation, so a wide
        # row reports a number rather than failing. `over_cap` is the check.
        Evidence("widest", str(widest), str(widest)),
        Evidence("cap", str(cap), str(cap)),
        Evidence("over_cap", str(len(over)), "0", tuple(over)),
    )


@gate(
    id="G21_FLOW_OVERLAY",
    title="Flow Overlay Routing",
    spec_ref="§7g, §20",
    severity=Severity.BLOCKING,
    narrative="{material_legs} material legs and {personnel_legs} personnel legs are drawn as "
    "discrete arrows; {missing_traces} required trace(s) are absent and {shared_endpoints} legs "
    "fail to distinguish their exit from their entry.",
)
def flow_overlay(ctx: GateContext) -> Sequence[Evidence]:
    """Both traces exist wherever their rooms do, as discrete legs.

    The spec's own framing is what this checks: a sheet showing doors, corridors
    and vehicle routes but no flow traces fails regardless of how well the rest
    of it renders. So the requirement is conditional on the rooms rather than on
    the drawing -- a facility with a Material Reception and an Internal Dispatch
    room owes a material trace, and one with a change room owes a personnel one.

    Also checks that each leg's exit and entry are actually different points.
    A leg whose two ends coincide is drawn, passes an intersection test, and
    tells a reviewer nothing about direction.
    """
    model = _model(ctx)
    if not model.rooms:
        return ()

    owed: list[str] = []
    if model.roles.material_reception and model.roles.internal_dispatch:
        owed.append(FlowKind.MATERIAL.value)
    if any(r.kind is RoomKind.CHANGE for r in model.rooms):
        owed.append(FlowKind.PERSONNEL.value)
    if not owed:
        return ()

    drawn = {leg.kind.value for leg in model.flows}
    missing = sorted(set(owed) - drawn)
    coincident = sorted(
        f"{leg.kind.value}#{leg.ordinal}"
        for leg in model.flows
        if leg.exit_point == leg.entry_point
    )
    counts = Counter(leg.kind for leg in model.flows)
    return (
        Evidence(
            "material_legs",
            str(counts[FlowKind.MATERIAL]),
            str(counts[FlowKind.MATERIAL]),
        ),
        Evidence(
            "personnel_legs",
            str(counts[FlowKind.PERSONNEL]),
            str(counts[FlowKind.PERSONNEL]),
        ),
        Evidence("missing_traces", str(len(missing)), "0", tuple(missing)),
        Evidence("shared_endpoints", str(len(coincident)), "0", tuple(coincident)),
    )


@gate(
    id="G28_PERSONNEL_FLOW_CONTINUITY",
    title="Personnel Flow Continuity",
    spec_ref="§11, §18",
    severity=Severity.BLOCKING,
    narrative="The personnel trace runs {legs} connected leg(s) with no gap in the path and "
    "no change room skipped.",
)
def personnel_flow_continuity(ctx: GateContext) -> Sequence[Evidence]:
    """The personnel trace is one continuous path, not a set of isolated circuits.

    §11 names the SPEC-v1 defect the reading-order model removes: personnel drawn
    as out-and-back change-room loops rather than the continuous route the batch
    travels. This checks the property the repair rests on -- the drawn legs, taken
    in ordinal order, connect end to end, each leaving the room the last entered,
    so the trace has no gap -- and that every change room within the traced span
    is one of the rooms passed through inline rather than left off.

    Reads the legs the model carries, which is what the renderer draws. A trace
    with no personnel legs is NOT_APPLICABLE, not a pass: a facility with one
    cleanliness class has no gowning transition, and that gap is disclosed as an
    open item rather than asserted here.
    """
    model = _model(ctx)
    legs = sorted(
        (leg for leg in model.flows if leg.kind is FlowKind.PERSONNEL),
        key=lambda leg: leg.ordinal,
    )
    if not legs:
        return ()

    gaps = [
        f"{a.to_room_id} -> {b.from_room_id}"
        for a, b in pairwise(legs)
        if a.to_room_id != b.from_room_id
    ]

    order = {
        room_id: index
        for index, room_id in enumerate(
            sorted((r.room_id for r in model.rooms), key=room_id_sort_value)
        )
    }
    visited = {legs[0].from_room_id, *(leg.to_room_id for leg in legs)}
    ends = [order[legs[0].from_room_id], order[legs[-1].to_room_id]]
    lo, hi = min(ends), max(ends)
    skipped_changes = sorted(
        room.room_id
        for room in model.rooms
        if room.kind is RoomKind.CHANGE
        and lo <= order[room.room_id] <= hi
        and room.room_id not in visited
    )

    return (
        Evidence("legs", str(len(legs)), str(len(legs))),
        Evidence("gaps_in_the_trace", str(len(gaps)), "0", tuple(gaps)),
        Evidence("change_rooms_skipped", str(len(skipped_changes)), "0", tuple(skipped_changes)),
    )


@gate(
    id="G30_PANEL_WIDTH_FIDELITY",
    title="Panel Width Fidelity",
    spec_ref="§8b, §20",
    severity=Severity.BLOCKING,
    narrative="The site panels span the room-grid width on all {panels} row(s); "
    "{off_grid} do not.",
)
def panel_width_fidelity(ctx: GateContext) -> Sequence[Evidence]:
    """The site strips span the room grid edge to edge, not a ragged part of it.

    §8b sets the Site Context Strip along the top and the Bottom Utility Row along
    the foot, each spanning the same width as the corridors and Room Rows between
    them, so the drawing reads as one bounded site rather than three widths
    stacked. Measured against the building envelope, which is the grid's own
    width: the left of the first box and the right of the last must meet its edges.
    A strip that falls short leaves the site looking narrower than the building it
    serves, which is the reading this refuses.
    """
    model = _model(ctx)
    if not model.buildings or not model.site:
        return ()
    envelope = model.buildings[0].envelope
    left, right = envelope.x.value, envelope.right.value

    panels = 0
    off_grid: list[str] = []
    for slot in (SiteSlot.CONTEXT_STRIP, SiteSlot.UTILITY_ROW):
        boxes = [element.rect for element in model.site if element.slot is slot]
        if not boxes:
            continue
        panels += 1
        span_left = min(box.x.value for box in boxes)
        span_right = max(box.right.value for box in boxes)
        if abs(span_left - left) > _PANEL_TOLERANCE or abs(span_right - right) > _PANEL_TOLERANCE:
            off_grid.append(
                f"{slot.value}: spans {span_left.quantize(Decimal('0.1'))}.."
                f"{span_right.quantize(Decimal('0.1'))}, grid is "
                f"{left.quantize(Decimal('0.1'))}..{right.quantize(Decimal('0.1'))}"
            )
    if not panels:
        return ()
    return (
        Evidence("panels", str(panels), str(panels)),
        Evidence("off_grid", str(len(off_grid)), "0", tuple(off_grid)),
    )


@gate(
    id="G31_DOOR_INGRESS",
    title="Door Ingress Feasibility",
    spec_ref="§13a, §13c",
    severity=Severity.BLOCKING,
    narrative="Each of {equipped_rooms} equipped room(s) has a corridor door wide enough for its "
    "equipment and narrow enough for the wall it hangs on; {too_narrow} are too narrow, "
    "{wider_than_the_wall} do not fit their wall, and {rooms_without_a_door} room(s) carry no "
    "door dimension at all.",
)
def door_ingress(ctx: GateContext) -> Sequence[Evidence]:
    """A room's corridor door has to admit its equipment *and* fit in its wall.

    Two bounds, because only checking the lower one is how a 6.6 m opening came
    to be recorded against a 5.5 m wall and pass. The v3 script's own Door-Fit
    sweep has the same hole -- it asks only that no door be too small -- so a
    conformant generator would ship the same contradiction.

    The lower bound uses :func:`~pharma_layout.derive.doors.governing_side`,
    imported rather than restated: a gate that re-derives the rule it polices
    ends up certifying its own copy of a mistake.

    The upper bound is the corridor-facing wall, which is the room's `length`
    -- the edge the layout packs along and hangs the door on. There is
    deliberately no clamp in the sizer for this. Shrinking the opening to fit
    the wall would produce a Room Register stating a door too small to admit the
    machine, trading a visible geometric conflict for a quiet falsehood, so the
    conflict is reported instead.

    Rooms with no equipment take a personnel door and carry no ingress
    requirement, so they are not counted.
    """
    model = _model(ctx)
    if not model.rooms:
        return ()

    missing_door = sorted(room.room_id for room in model.rooms if room.door is None)

    equipped = 0
    too_narrow: list[str] = []
    too_wide: list[str] = []
    for room in model.rooms:
        items = model.equipment_for(room.room_id)
        if not items or room.door is None:
            continue
        equipped += 1
        governing = max(governing_side(item.dims) for item in items)
        if room.door.length < governing:
            too_narrow.append(
                f"{room.room_id}: door opening {room.door.length} < equipment {governing}"
            )
        if room.door.length > room.dims.length:
            too_wide.append(
                f"{room.room_id}: door opening {room.door.length} > its wall {room.dims.length}"
            )

    return (
        Evidence("equipped_rooms", str(equipped), str(equipped)),
        Evidence("too_narrow", str(len(too_narrow)), "0", tuple(sorted(too_narrow))),
        Evidence("wider_than_the_wall", str(len(too_wide)), "0", tuple(sorted(too_wide))),
        Evidence("rooms_without_a_door", str(len(missing_door)), "0", tuple(missing_door)),
    )


@gate(
    id="G32_EQUIPMENT_CONTAINMENT",
    title="Equipment Containment",
    spec_ref="§13c",
    severity=Severity.BLOCKING,
    narrative="Each of {equipped_rooms} equipped room(s) is large enough to hold every machine "
    "assigned to it; {does_not_fit} machine(s) are larger than the room they are in.",
)
def equipment_containment(ctx: GateContext) -> Sequence[Evidence]:
    """A machine has to fit inside the room it is drawn in.

    Area does not answer this and for a long time was all that was checked. The
    three-component formula sizes a room by square metres and then shapes it at
    a fixed elongation, while a machine is whatever shape it is -- so a 6.0 x
    1.8 m depyrogenation tunnel occupies 10.8 m2, gets a 22.6 m2 room, clears
    the area floor twice over, and does not fit: the room was 5.5 m long. Both
    supplied matrices carried exactly that room, and every gate passed.

    Compared long side to long side. Neither rectangle has a fixed orientation
    -- the layout places the room and an installer places the machine -- so a
    6.0 x 1.8 m tunnel in a 4.1 x 6.0 m room is a fit, and reading the axes
    literally would have failed it.
    """
    model = _model(ctx)
    if not model.rooms:
        return ()

    equipped = 0
    oversize: list[str] = []
    for room in model.rooms:
        items = model.equipment_for(room.room_id)
        if not items:
            continue
        equipped += 1
        room_long = max(room.dims.length, room.dims.width)
        room_short = min(room.dims.length, room.dims.width)
        for item in items:
            item_long = max(item.dims.length, item.dims.width)
            item_short = min(item.dims.length, item.dims.width)
            if item_long > room_long or item_short > room_short:
                oversize.append(
                    f"{room.room_id}: {item.name} is {item_long} x {item_short} "
                    f"in a {room_long} x {room_short} room"
                )

    return (
        Evidence("equipped_rooms", str(equipped), str(equipped)),
        Evidence("does_not_fit", str(len(oversize)), "0", tuple(sorted(oversize))),
    )


@gate(
    id="G33_AREA_PROGRAMME",
    title="Area Programme Arithmetic",
    spec_ref="§17a, §17b, §17c",
    severity=Severity.BLOCKING,
    narrative="The area programme's {line_items} line items sum to the stated Building Gross "
    "Area, the site figures reconcile, and the plot derivation matches the parcel it "
    "describes; {discrepancies} do not.",
)
def area_programme(ctx: GateContext) -> Sequence[Evidence]:
    """The document's own arithmetic, re-run against it.

    §17a asks for the figure to be "auditable" and §17c says length x breadth
    "reconciles with the corresponding area". Those are checks, so they are
    checked rather than asserted in prose. Three of them:

    * the five named categories sum to the Building Gross Area they are printed
      under -- a bottom-up programme whose total is not the sum is a
      bounding-box remainder wearing five labels;
    * §17b's one defined relation, parcel = footprint + development, holds for
      the figures *as printed*, not merely before rounding;
    * the plot the derivation builds component by component is the plot whose
      area §17b states.

    The tolerance on the last is computed, not chosen: every span is rounded to
    a centimetre, so a matrix of *n* spans can be off by *n* half-centimetres on
    each side, and the area error that permits follows from the two edges. A
    fixed tolerance would be too tight for a large facility and too loose for a
    small one.
    """
    model = _model(ctx)
    config = _config(ctx)
    if not model.rooms:
        return ()
    scale = Scale(config.decimal("layout.units_per_metre"))
    plan = build_programme(model, config, scale)

    off: list[str] = []
    summed = sum((line.area.value for line in plan.lines), Decimal(0)).quantize(_CENT)
    if summed != plan.building_gross.value:
        off.append(f"line items sum to {summed} m2, printed gross is {plan.building_gross.value}")

    parts = plan.building_footprint.value + plan.site_development.value
    if parts != plan.total_parcel.value:
        off.append(
            f"footprint + development is {parts} m2, printed parcel is {plan.total_parcel.value}"
        )

    breadth, length = plan.plot_breadth.value, plan.plot_length.value
    slack = (
        len(plan.breadth) * _HALF_CENT * length + len(plan.length) * _HALF_CENT * breadth
    )
    drift = abs(breadth * length - plan.total_parcel.value)
    if drift > slack:
        off.append(
            f"{breadth} x {length} m is {(breadth * length).quantize(_CENT)} m2 against a "
            f"{plan.total_parcel.value} m2 parcel, adrift by {drift.quantize(_CENT)} "
            f"(rounding permits {slack.quantize(_CENT)})"
        )

    return (
        Evidence("line_items", str(len(plan.lines)), str(len(plan.lines))),
        Evidence("discrepancies", str(len(off)), "0", tuple(off)),
    )
