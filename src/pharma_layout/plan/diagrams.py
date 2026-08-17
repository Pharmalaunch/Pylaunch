"""Deterministic SVG for the planning package's four kinds of drawing.

Four drawings, one property: every coordinate is arithmetic on a
:class:`~decimal.Decimal`, so the bytes are a function of the model and §21's
geometry constants and of nothing else -- no font measurement, no layout pass, no
clock.

* **§12, the process flow.** One diagram per drug: its operations ordered by
  Process Sequence Number, drawn top to bottom, each box coloured by the grade
  its room holds. A *manufacturing* flow, deliberately not the floor plan.
* **§13, the material, personnel and waste flows.** The plan skeleton
  reconstructed from the persisted placements, with one flow drawn over it at a
  time. Legs are orthogonal and corridor-routed, and where two conventions would
  coincide they are offset by the fixed half-metre §13 names.
* **§16, the pressure cascade.** One node per grade present, arrows down the
  gradient, the differential on each arrow.
* **§20.2, the schedule.** One bar per phase, positioned on its start week.

**No transforms, no groups.** The rasteriser that produces the PNG fallback walks
the element tree flat and ignores ``<g transform>``, so a drawing that leaned on
one would be correct as vector and wrong as raster -- and most readers see the
raster. Every shape here carries absolute coordinates.
"""

from __future__ import annotations

from collections.abc import Iterable, Sequence
from decimal import Decimal
from typing import Final

from pharma_layout.model.entities import SourceRecord
from pharma_layout.model.enums import FlowKind, SiteSlot, ZoneClass
from pharma_layout.model.geometry import Point, Rect
from pharma_layout.plan.costing import ScheduleModel
from pharma_layout.plan.model import PlanningModel, ProductPlan
from pharma_layout.render.canvas import fmt
from pharma_layout.render.svg import (
    CORRIDOR,
    INK,
    PLAN_MARGIN,
    PLAN_WIDTH,
    SITE,
    SOFT,
    Box,
    Projection,
    Svg,
)

__all__ = [
    "MATERIAL",
    "PERSONNEL",
    "WASTE",
    "cascade_svg",
    "flow_svg",
    "process_flow_svg",
    "schedule_svg",
]

MATERIAL: Final = "Material"
PERSONNEL: Final = "Personnel"
WASTE: Final = "Waste"

_FLOW_COLOUR: Final = {
    MATERIAL: "#2F5D7C",
    PERSONNEL: "#6FA36B",
    WASTE: "#A65A3F",
}
#: §13 -- the parallel offset where two conventions would otherwise coincide,
#: in the sheet units the placements are stored in. Half a metre at the
#: layout scale, resolved per run rather than written here as a pixel count.
_OFFSET_METRES: Final = Decimal("0.5")
#: How wide a flow diagram is drawn before it is scaled to the page. Wide
#: enough that a forty-room plan keeps its room numbers legible in the raster.
#: A leg with one point is a leg that goes nowhere; nothing is drawn for it.
_LEG_MINIMUM: Final = 2


# ------------------------------------------------------------------- §12


def process_flow_svg(plan: PlanningModel, product: ProductPlan) -> bytes:
    """One drug's operations, in sequence, from receipt to dispatch."""
    tables = plan.tables
    node_w = tables.diagram_number("node_width")
    node_h = tables.diagram_number("node_height")
    gap = tables.diagram_number("node_gap")
    margin = tables.diagram_number("margin")
    radius = tables.diagram_number("node_radius")
    font = tables.diagram_number("font_size")
    small = tables.diagram_number("small_font_size")
    annotation_w = tables.diagram_number("annotation_width")
    annotation_gap = tables.diagram_number("annotation_gap")

    operations = product.operations
    width = margin * 2 + node_w + annotation_gap + annotation_w
    height = margin * 2 + Decimal(max(len(operations), 1)) * (node_h + gap)
    svg = Svg(width, height)

    placed = _rooms_by_sid(plan)
    previous_class: ZoneClass | None = None
    y = margin

    for record in operations:
        room_id, zone_class = placed.get(record.sid, ("not placed", ZoneClass.UNCLASSIFIED_CNC))
        box = Box(margin, y, node_w, node_h)
        svg.rect(box, fill=tables.grade_colour(zone_class), radius=radius)
        svg.text(box.x + Decimal(10), y + font + Decimal(6), record.operation,
                 size=font, bold=True)
        svg.text(
            box.x + Decimal(10),
            y + node_h - Decimal(10),
            f"{record.stage}  ·  {zone_class.label}  ·  {room_id}",
            size=small,
            fill=SOFT,
        )
        _annotations(svg, record, x=margin + node_w + annotation_gap, y=y, size=small)

        if y > margin:
            _connector(svg, box, gap, crossing=previous_class not in (None, zone_class))
        previous_class = zone_class
        y += node_h + gap

    return svg.bytes()


def _connector(svg: Svg, box: Box, gap: Decimal, *, crossing: bool) -> None:
    """The arrow into a box, dashed where it crosses a grade boundary."""
    x = box.centre_x
    top = box.y
    svg.path(
        f"M{fmt(x)},{fmt(top - gap)} L{fmt(x)},{fmt(top)}",
        stroke=INK,
        dash="4 3" if crossing else "",
    )
    svg.arrowhead((x, top), colour=INK, down=True)
    if crossing:
        svg.text(x + Decimal(8), top - gap / 2, "grade change", size=Decimal(9), fill=SOFT)


def _annotations(svg: Svg, record: SourceRecord, *, x: Decimal, y: Decimal, size: Decimal) -> None:
    """§12 -- the CPP, CQA, in-process-control and utility call-outs."""
    lines = [
        (label, value)
        for label, value in (
            ("CPP", record.detail.critical_process_parameters),
            ("CQA", record.detail.critical_quality_attributes),
            ("IPC", record.detail.in_process_controls),
            ("Utilities", ", ".join(record.utilities) or None),
        )
        if value
    ]
    offset = y + size + Decimal(4)
    for label, value in lines:
        svg.text(x, offset, f"{label}: {value}", size=size, fill=SOFT)
        offset += size + Decimal(3)


def _rooms_by_sid(plan: PlanningModel) -> dict[str, tuple[str, ZoneClass]]:
    """Which room each source record was collapsed into, and at what grade."""
    return {
        record.sid: (room.room_id, room.zone_class)
        for room in plan.rooms
        for record in room.room.records
    }


# ------------------------------------------------------------------- §16


def cascade_svg(plan: PlanningModel) -> bytes:
    """§16.4 -- grades as nodes, the pressure gradient as arrows between them."""
    tables = plan.tables
    node_w = tables.diagram_number("node_width")
    node_h = tables.diagram_number("node_height")
    gap = tables.diagram_number("node_gap")
    margin = tables.diagram_number("margin")
    radius = tables.diagram_number("node_radius")
    font = tables.diagram_number("font_size")
    small = tables.diagram_number("small_font_size")

    grades = plan.zone_classes
    width = margin * 2 + node_w + tables.diagram_number("annotation_width")
    height = margin * 2 + Decimal(max(len(grades), 1)) * (node_h + gap)
    svg = Svg(width, height)

    y = margin
    for index, zone_class in enumerate(grades):
        rooms = [r for r in plan.rooms if r.zone_class is zone_class]
        contained = any(r.containment for r in rooms)
        box = Box(margin, y, node_w, node_h)
        svg.rect(box, fill=tables.grade_colour(zone_class), radius=radius)
        svg.text(box.x + Decimal(10), y + font + Decimal(6), zone_class.label, size=font, bold=True)
        target = rooms[0].target_dp if rooms else Decimal(0)
        svg.text(
            box.x + Decimal(10),
            y + node_h - Decimal(10),
            f"{len(rooms)} room(s)  ·  {rooms[0].air.airflow if rooms else ''}",
            size=small,
            fill=SOFT,
        )
        svg.text(
            box.x + node_w + Decimal(14),
            y + node_h / 2,
            f"target {fmt(target)} Pa to ambient"
            + ("  ·  containment, negative cascade" if contained else ""),
            size=small,
            fill=SOFT,
        )
        if index:
            _cascade_arrow(svg, box, gap, plan, small)
        y += node_h + gap

    return svg.bytes()


def _cascade_arrow(
    svg: Svg, box: Box, gap: Decimal, plan: PlanningModel, size: Decimal
) -> None:
    """One step of the cascade, drawn from the cleaner space to the dirtier one."""
    x = box.centre_x
    step = plan.tables.cascade_pa(containment=False)
    svg.path(f"M{fmt(x)},{fmt(box.y - gap)} L{fmt(x)},{fmt(box.y)}", stroke=INK)
    svg.arrowhead((x, box.y), colour=INK, down=True)
    svg.text(x + Decimal(8), box.y - gap / 2, f"{fmt(step)} Pa", size=size, fill=SOFT)


# ------------------------------------------------------------------- §20.2


def schedule_svg(plan: PlanningModel, schedule: ScheduleModel) -> bytes:
    """§20.2 -- one bar per phase, on the week it starts."""
    tables = plan.tables
    bar_h = tables.diagram_number("bar_height")
    bar_gap = tables.diagram_number("bar_gap")
    label_w = tables.diagram_number("bar_label_width")
    week_w = tables.diagram_number("week_width")
    margin = tables.diagram_number("margin")
    small = tables.diagram_number("small_font_size")

    span = Decimal(schedule.duration_weeks)
    width = margin * 2 + label_w + span * week_w + Decimal(80)
    height = margin * 2 + Decimal(len(schedule.phases)) * (bar_h + bar_gap) + bar_h
    svg = Svg(width, height)

    origin = margin + label_w
    baseline = margin + Decimal(len(schedule.phases)) * (bar_h + bar_gap)
    y = margin
    for phase in schedule.phases:
        start = origin + Decimal(phase.start_week - schedule.first_week) * week_w
        length = Decimal(phase.weeks) * week_w
        svg.text(margin, y + bar_h - Decimal(6), phase.name, size=small)
        svg.rect(
            Box(start, y, length, bar_h),
            fill=_FLOW_COLOUR[MATERIAL] if phase.finish_week == schedule.last_week else SITE,
            radius=Decimal(2),
        )
        svg.text(
            start + length + Decimal(6),
            y + bar_h - Decimal(6),
            f"wk {phase.start_week}-{phase.finish_week}",
            size=small,
            fill=SOFT,
        )
        y += bar_h + bar_gap

    svg.path(
        f"M{fmt(origin)},{fmt(baseline)} L{fmt(origin + span * week_w)},{fmt(baseline)}",
        stroke=SOFT,
        width=Decimal(1),
    )
    svg.text(
        origin,
        baseline + small + Decimal(6),
        f"week {schedule.first_week}",
        size=small,
        fill=SOFT,
    )
    svg.text(
        origin + span * week_w,
        baseline + small + Decimal(6),
        f"week {schedule.last_week}",
        size=small,
        anchor="end",
        fill=SOFT,
    )
    return svg.bytes()


# ------------------------------------------------------------------- §13


def flow_svg(plan: PlanningModel, kind: str) -> bytes:
    """One flow, drawn over the plan skeleton reconstructed from the placements."""
    extent = _extent(plan)
    factor = PLAN_WIDTH / extent.width.value if extent.width.value else Decimal(1)
    view = Projection(origin=extent, factor=factor)
    svg = Svg(PLAN_WIDTH + PLAN_MARGIN * 2, extent.height.value * factor + PLAN_MARGIN * 2)

    for element in sorted(plan.facility.site, key=lambda e: (e.slot.value, e.index)):
        box = view.box(element.rect)
        svg.rect(box, fill=SITE, stroke=SOFT, width=Decimal(1), dash="4 3")
        svg.text(box.centre_x, box.y + box.height / 2, element.name, size=Decimal(9),
                 anchor="middle", fill=SOFT)

    for building in plan.facility.buildings:
        for band in building.corridors:
            svg.rect(view.box(band.band), fill=CORRIDOR, stroke=SOFT, width=Decimal(1))

    for room in plan.rooms:
        box = view.box(plan.facility.placement_of(room.room_id).rect)
        svg.rect(box, fill=plan.tables.grade_colour(room.zone_class), width=Decimal(1))
        svg.text(box.centre_x, box.y + box.height / 2, room.room_id, size=Decimal(10),
                 anchor="middle", bold=True)

    # §13 -- half a metre of parallel offset, alternating leg by leg, so two
    # conventions that would run along the same corridor centre stay readable
    # as two. Resolved through the run's own scale rather than as pixels.
    offset = _OFFSET_METRES * plan.scale.units_per_metre * factor
    for index, leg in enumerate(_legs(plan, kind)):
        _draw_leg(
            svg,
            leg,
            view=view,
            colour=_FLOW_COLOUR[kind],
            shift=offset * Decimal(index % 2),
        )

    return svg.bytes()


def _legs(plan: PlanningModel, kind: str) -> tuple[tuple[Point, ...], ...]:
    """The polylines this flow is made of, in the order they are walked."""
    if kind == WASTE:
        return _waste_legs(plan)
    wanted = FlowKind.MATERIAL if kind == MATERIAL else FlowKind.PERSONNEL
    return tuple(
        leg.polyline.points
        for leg in sorted(plan.facility.flows, key=lambda f: (f.kind.value, f.ordinal))
        if leg.kind is wanted
    )


def _waste_legs(plan: PlanningModel) -> tuple[tuple[Point, ...], ...]:
    """§13c -- each classified room's egress to the waste element of the utility row.

    Derived rather than persisted: the model traces material and personnel, and
    waste is the third convention §13 asks for. Every room that carries
    equipment produces waste, and it leaves the way people do -- out of the room,
    down to the bottom of the building, and across to the treatment element --
    so the leg is drawn as those three orthogonal moves.
    """
    target = _waste_target(plan)
    if target is None:
        return ()
    legs: list[tuple[Point, ...]] = []
    for room in plan.rooms:
        if not room.equipment:
            continue
        rect = plan.facility.placement_of(room.room_id).rect
        start = rect.edge_midpoint("BOTTOM")
        legs.append((start, Point(start.x, target.y), target))
    return tuple(legs)


def _waste_target(plan: PlanningModel) -> Point | None:
    """The ETP or waste-treatment element of the bottom utility row.

    Matched on the element's own name rather than on a position, because the
    utility row's contents are derived per run; where no element names waste
    treatment, no waste leg is drawn and §23 records the gap.
    """
    candidates = [
        element
        for element in plan.facility.site
        if element.slot is SiteSlot.UTILITY_ROW
        and any(word in element.name.casefold() for word in ("waste", "etp", "effluent"))
    ]
    if not candidates:
        return None
    chosen = min(candidates, key=lambda e: e.index)
    return chosen.rect.centre


def _draw_leg(
    svg: Svg,
    points: Sequence[Point],
    *,
    view: Projection,
    colour: str,
    shift: Decimal,
) -> None:
    placed = [(x + shift, y + shift) for x, y in (view.at(point) for point in points)]
    if len(placed) < _LEG_MINIMUM:
        return
    svg.path(
        "M" + " L".join(f"{fmt(x)},{fmt(y)}" for x, y in placed),
        stroke=colour,
        width=Decimal("2.2"),
    )
    (_, tail_y), (tip_x, tip_y) = placed[-2], placed[-1]
    svg.arrowhead((tip_x, tip_y), colour=colour, down=tip_y >= tail_y)


def _extent(plan: PlanningModel) -> Rect:
    """The bounding box of everything the skeleton draws."""
    rects: list[Rect] = [element.rect for element in plan.facility.site]
    rects.extend(band.band for b in plan.facility.buildings for band in b.corridors)
    rects.extend(placement.rect for placement in plan.facility.placements())
    return _bounds(rects)


def _bounds(rects: Iterable[Rect]) -> Rect:
    items = list(rects)
    left = min(r.x for r in items)
    top = min(r.y for r in items)
    right = max(r.right for r in items)
    bottom = max(r.bottom for r in items)
    return Rect(left, top, right - left, bottom - top)
