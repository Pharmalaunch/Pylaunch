"""Sheet composition.

**The renderer draws the placements it is given. It never computes its own.**
That is the single rule this module exists to keep. A renderer that re-derived
positions would be a second layout engine, and the two would drift -- which is
how a drawing and a register come to state different things about the same
facility. Card rectangles, corridor bands and door symbols all come out of the
model; sheet extents are the building envelope plus a margin.

Composition only. The card itself lives in :mod:`~pharma_layout.render.card` and
the legend in :mod:`~pharma_layout.render.legend`, because each is a substantial
piece of typography with its own rules and neither should be read through the
other.
"""

from __future__ import annotations

from dataclasses import dataclass
from decimal import Decimal
from pathlib import Path

from pharma_layout.config.resolved import ResolvedConfig
from pharma_layout.layout.cells import CellSizer
from pharma_layout.metrics import HELVETICA, FontMetrics
from pharma_layout.model.dim import DimFormatter
from pharma_layout.model.entities import (
    Building,
    Corridor,
    Door,
    FlowLeg,
    Room,
    Shutter,
    SiteElement,
    VehicleRoute,
)
from pharma_layout.model.enums import Edge, FlowKind, SiteSlot
from pharma_layout.model.fdm import FacilityDataModel
from pharma_layout.model.geometry import Point, Polyline, Rect
from pharma_layout.model.units import Scale, Units
from pharma_layout.render.canvas import Canvas, RenderedSheet
from pharma_layout.render.card import CardPainter, CardStyle
from pharma_layout.render.legend import LegendPainter

__all__ = ["SheetStyle", "render_sheets"]

_PAD = Units(Decimal(24))
_BANNER_H = Units(Decimal(76))


@dataclass(frozen=True, slots=True)
class SheetStyle:
    """The handful of visual constants this scope needs.

    A placeholder for the skin system: P4 replaces this with the config-driven
    palette and typography, at which point nothing here survives except the
    shape of the call.
    """

    paper: str = "#f6f1e7"
    banner: str = "#20201c"
    banner_text: str = "#f4efe3"
    banner_sub: str = "#cfc9b8"
    ink: str = "#2b2b26"
    ink_soft: str = "#5a5a4e"
    card_fill: str = "#d9d3c6"
    card_stroke: str = "#4a4a3e"
    corridor_fill: str = "#e8e0cd"
    corridor_stroke: str = "#a89f88"
    site_fill: str = "#dfe4d2"
    utility_fill: str = "#dcd8cc"
    site_stroke: str = "#8f957c"
    boundary: str = "#8a8272"
    route: str = "#6b4423"
    material_flow: str = "#2f5f9e"
    personnel_flow: str = "#3f7d43"
    chip: str = "#33322c"
    chip_text: str = "#f4efe3"
    shutter_fill: str = "#c9c2b2"
    sans: str = "'Segoe UI',Arial,sans-serif"
    serif: str = "Georgia,'Times New Roman',serif"


def render_sheets(
    model: FacilityDataModel,
    config: ResolvedConfig,
    formatter: DimFormatter,
    scale: Scale,
    out_dir: Path,
    *,
    metrics: FontMetrics = HELVETICA,
    style: SheetStyle | None = None,
) -> tuple[RenderedSheet, ...]:
    """Draw one sheet per building from the packed model."""
    style = style or SheetStyle()
    out_dir.mkdir(parents=True, exist_ok=True)
    building = model.buildings[0]

    # The banner sits above the plot, so everything below it shifts down by the
    # banner's own height rather than the drawing being redrawn to fit.
    shift = _BANNER_H + _PAD
    extent = _drawn_extent(model, building, config)
    width = extent.right + _PAD
    height = extent.bottom + shift + _PAD

    canvas = Canvas(
        sheet_id="S01",
        width=width,
        height=height,
        max_bytes=config.integer("limits.max_svg_bytes"),
        pretty=config.flag("output.svg_pretty"),
    )

    sizer = CellSizer.from_config(config, scale, metrics)
    card = CardPainter.from_config(
        config,
        sizer,
        metrics,
        formatter,
        CardStyle(
            ink=style.ink,
            ink_soft=style.ink_soft,
            chip=style.chip,
            chip_text=style.chip_text,
            paper=style.paper,
            sans=style.sans,
        ),
    )
    legend = LegendPainter.from_config(config, metrics) if config.flag("legend.enabled") else None

    _banner(canvas, model, config=config, style=style, metrics=metrics, width=width)
    _north_arrow(canvas, style=style, width=width)
    _scale_bar(canvas, style=style, metrics=metrics, height=height, scale=scale)

    if model.site_boundary is not None:
        _boundary(canvas, model.site_boundary, shift, style=style)

    for element in model.site:
        _site_box(canvas, element, shift, style=style, metrics=metrics)

    for route in model.routes:
        _route(canvas, route, shift, style=style, metrics=metrics)

    for corridor in building.corridors:
        _corridor(canvas, corridor, shift, style=style, metrics=metrics, config=config)

    for leg in model.flows:
        _flow_leg(canvas, leg, shift, style=style)

    for placement in building.placements:
        card.paint(
            canvas,
            model.room(placement.room_id),
            _shifted(placement.rect, shift),
            model.equipment_for(placement.room_id),
        )
        if placement.door is not None:
            _door(canvas, placement.door, shift, style=style)
        if placement.shutter is not None:
            _shutter(canvas, placement.shutter, shift, style=style)

    if legend is not None:
        _bottom = max((e.rect.bottom for e in model.site), default=building.envelope.bottom)
        legend.paint(
            canvas,
            Rect(
                building.envelope.x,
                _bottom + shift + legend.gap,
                building.envelope.width,
                legend.height,
            ),
            ink=style.ink,
            ink_soft=style.ink_soft,
            paper="#FFFDF8",
            sans=style.sans,
        )

    path = out_dir / str(config.text("output.file2_name"))
    with path.open("w", encoding="utf-8", newline="\n") as handle:
        written = canvas.write(handle, background=style.paper)

    return (
        RenderedSheet(
            sheet_id=canvas.sheet_id,
            index=1,
            width=width,
            height=height,
            path=str(path),
            byte_count=written,
            ledger=canvas.ledger,
        ),
    )


def _drawn_extent(model: FacilityDataModel, building: Building, config: ResolvedConfig) -> Rect:
    """Everything actually drawn, so nothing falls off the sheet.

    Computed rather than assumed: the boundary line runs outside the building,
    the truck routes run outside that, and the legend sits below the last site
    box. A sheet sized from the room grid alone clips all three.
    """
    extent = building.envelope
    for box in (e.rect for e in model.site):
        extent = extent.union(box)
    for line in (*(r.polyline for r in model.routes), *(f.polyline for f in model.flows)):
        extent = extent.union(line.bounds())
    if model.site_boundary is not None:
        extent = extent.union(model.site_boundary.bounds())
    if config.flag("legend.enabled"):
        extent = extent.union(_legend_box(model, building, config))
    return extent


def _legend_box(model: FacilityDataModel, building: Building, config: ResolvedConfig) -> Rect:
    """The legend spans the room-grid width, below the Bottom Utility Row."""
    below = max((e.rect.bottom for e in model.site), default=building.envelope.bottom)
    return Rect(
        building.envelope.x,
        below + Units(config.decimal("legend.gap_units")),
        building.envelope.width,
        Units(config.decimal("legend.height_units")),
    )


def _shifted(rect: Rect, dy: Units) -> Rect:
    return Rect(rect.x, rect.y + dy, rect.width, rect.height)


def _banner(
    canvas: Canvas,
    model: FacilityDataModel,
    *,
    config: ResolvedConfig,
    style: SheetStyle,
    metrics: FontMetrics,
    width: Units,
) -> None:
    band = Rect(Units(Decimal(0)), Units(Decimal(0)), width, _BANNER_H)
    canvas.rect("BANNER", band, layer="SHEET", fill=style.banner)

    title = config.text("project.name")
    canvas.text(
        "BANNER_TITLE",
        Point(_PAD, Units(Decimal(32))),
        title,
        layer="TITLE",
        size=Decimal(16),
        fill=style.banner_text,
        family=style.serif,
        weight="bold",
        advance=metrics.advance(title, Decimal(16), bold=True),
    )
    subtitle = " · ".join(model.drugs) if model.drugs else "no products declared"
    canvas.text(
        "BANNER_SUB",
        Point(_PAD, Units(Decimal(52))),
        subtitle,
        layer="TITLE",
        size=Decimal(11),
        fill=style.banner_sub,
        family=style.sans,
        advance=metrics.advance(subtitle, Decimal(11)),
    )
    stamp = f"{config.text('project.status')}  ·  Rev {config.text('project.revision')}"
    canvas.text(
        "BANNER_STAMP",
        Point(width - _PAD, Units(Decimal(52))),
        stamp,
        layer="TITLE",
        size=Decimal(10),
        fill=style.banner_sub,
        family=style.sans,
        anchor="end",
        advance=metrics.advance(stamp, Decimal(10)),
    )


def _north_arrow(canvas: Canvas, *, style: SheetStyle, width: Units) -> None:
    """Mandatory on every sheet, including every split sheet."""
    cx, cy = width - _PAD - Units(Decimal(18)), _BANNER_H + Units(Decimal(34))
    x, y = cx.value, cy.value
    canvas.path(
        "NORTH",
        f"M{x},{y - 18} L{x + 8},{y + 10} L{x},{y + 3} L{x - 8},{y + 10} Z",
        Rect(
            cx - Units(Decimal(8)), cy - Units(Decimal(18)), Units(Decimal(16)), Units(Decimal(28))
        ),
        layer="LABEL",
        stroke=style.ink,
        stroke_width=Decimal(1),
        fill=style.ink,
    )


def _scale_bar(
    canvas: Canvas, *, style: SheetStyle, metrics: FontMetrics, height: Units, scale: Scale
) -> None:
    """Graphic scale bar, labelled not-to-scale, at the foot of the drawing area."""
    y = height - Units(Decimal(16))
    bar = Rect(_PAD, y - Units(Decimal(6)), Units(Decimal(100)), Units(Decimal(6)))
    canvas.rect(
        "SCALE_BAR", bar, layer="LABEL", fill="none", stroke=style.ink, stroke_width=Decimal(1)
    )
    label = f"NOT TO SCALE / SCHEMATIC  ·  {scale}"
    canvas.text(
        "SCALE_LABEL",
        Point(_PAD + Units(Decimal(110)), y),
        label,
        layer="LABEL",
        size=Decimal(9),
        fill=style.ink_soft,
        family=style.sans,
        advance=metrics.advance(label, Decimal(9)),
    )


def _corridor(
    canvas: Canvas,
    corridor: Corridor,
    shift: Units,
    *,
    style: SheetStyle,
    metrics: FontMetrics,
    config: ResolvedConfig,
) -> None:
    """A full-width dashed band, labelled so it cannot be read as a room."""
    band = _shifted(corridor.band, shift)
    canvas.rect(
        "CORRIDOR_BAND",
        band,
        layer="CORRIDOR",
        fill=style.corridor_fill,
        stroke=style.corridor_stroke,
        stroke_width=Decimal("1.2"),
        dash="10 6",
        radius=Decimal(5),
        owner_id=f"C{corridor.number}",
    )
    label = config.text("corridors.label_template").format(n=corridor.number)
    spacing = config.decimal("corridors.label_letter_spacing")
    canvas.text(
        "CORRIDOR_LABEL",
        Point(band.centre.x, band.centre.y + Units(Decimal(4))),
        label,
        layer="LABEL",
        size=Decimal(12),
        fill=style.ink_soft,
        family=style.sans,
        weight="bold",
        anchor="middle",
        letter_spacing=spacing,
        advance=metrics.advance(label, Decimal(12), bold=True) + spacing * len(label),
        owner_id=f"C{corridor.number}",
    )


def _door(canvas: Canvas, door: Door, shift: Units, *, style: SheetStyle) -> None:
    """Wall-break plus swing arc, on the edge that borders the corridor.

    A generic adjacency convention rather than a validated door schedule, which
    the Legend and Appendix A both state.
    """
    hinge = Point(door.hinge.x, door.hinge.y + shift)
    leaf = Point(door.leaf_end.x, door.leaf_end.y + shift)
    radius = door.arc_radius
    sweep = 1 if door.edge is Edge.TOP else 0
    tip_y = hinge.y.value - radius if door.edge is Edge.TOP else hinge.y.value + radius

    canvas.path(
        "DOOR",
        f"M{hinge.x.value},{hinge.y.value} L{leaf.x.value},{leaf.y.value} "
        f"M{leaf.x.value},{leaf.y.value} "
        f"A{radius},{radius} 0 0 {sweep} {hinge.x.value},{tip_y}",
        Rect(
            hinge.x,
            Units(min(hinge.y.value, Decimal(tip_y))),
            leaf.x - hinge.x,
            Units(abs(Decimal(tip_y) - hinge.y.value)),
        ),
        layer="DOOR",
        stroke=style.ink,
        stroke_width=Decimal("1.4"),
        fill="none",
        owner_id=door.room_id,
    )


def _polyline_d(line: Polyline, shift: Units) -> str:
    """SVG path data for a polyline, shifted under the banner."""
    points = [f"{p.x.value},{p.y.value + shift.value}" for p in line.points]
    return "M" + " L".join(points)


def _boundary(canvas: Canvas, line: Polyline, shift: Units, *, style: SheetStyle) -> None:
    """The property line: outer margin only, never over a room."""
    canvas.path(
        "SITE_BOUNDARY",
        _polyline_d(line, shift),
        _shifted(line.bounds(), shift),
        layer="BOUNDARY",
        stroke=style.boundary,
        stroke_width=Decimal("1.2"),
        dash="14 8",
        fill="none",
    )


def _site_box(
    canvas: Canvas,
    element: SiteElement,
    shift: Units,
    *,
    style: SheetStyle,
    metrics: FontMetrics,
) -> None:
    """A rounded, dashed site parcel carrying its name."""
    box = _shifted(element.rect, shift)
    landscaped = element.slot is SiteSlot.CONTEXT_STRIP
    canvas.rect(
        "SITE_BOX",
        box,
        layer="SITE",
        fill=style.site_fill if landscaped else style.utility_fill,
        stroke=style.site_stroke,
        stroke_width=Decimal("1.2"),
        dash="8 5",
        radius=Decimal(8),
        owner_id=f"{element.slot.value}-{element.index}",
    )
    # Wrapped, not shortened, for the same reason a room name is: "Truck Entry /
    # Inbound Loading Court" cut to "Truck Entry / Inbound Loading C…" costs the
    # reader the word that says what the court is for.
    lines = metrics.wrap(element.name, Decimal(10), (box.width - _PAD * 2).value)
    first = box.centre.y - Units(Decimal(11) * (len(lines) - 1) / 2) + Units(Decimal(4))
    for index, line in enumerate(lines):
        canvas.text(
            "SITE_LABEL",
            Point(box.centre.x, first + Units(Decimal(11) * index)),
            line,
            layer="LABEL",
            size=Decimal(10),
            fill=style.ink,
            family=style.sans,
            anchor="middle",
            advance=metrics.advance(line, Decimal(10)),
            owner_id=f"{element.slot.value}-{element.index}",
        )


def _route(
    canvas: Canvas,
    route: VehicleRoute,
    shift: Units,
    *,
    style: SheetStyle,
    metrics: FontMetrics,
) -> None:
    """One truck route: bold brown dotted, arrowhead at the shutter.

    Inbound and outbound share the colour deliberately, so vehicle movement
    reads as one convention; only the endpoint and the label distinguish them.
    """
    bounds = _shifted(route.polyline.bounds(), shift)
    canvas.path(
        "TRUCK_ROUTE",
        _polyline_d(route.polyline, shift),
        bounds,
        layer="ROUTE",
        stroke=style.route,
        stroke_width=Decimal("3.2"),
        dash="9 7",
        fill="none",
        owner_id=route.endpoint_room_id,
    )
    end = route.polyline.end
    tip = Point(end.x, end.y + shift)
    previous = route.polyline.points[-2]
    direction = Decimal(-1) if previous.x.value > end.x.value else Decimal(1)
    head = Decimal(9)
    canvas.path(
        "ROUTE_ARROW",
        f"M{tip.x.value},{tip.y.value} "
        f"L{tip.x.value - direction * head},{tip.y.value - head / 2} "
        f"L{tip.x.value - direction * head},{tip.y.value + head / 2} Z",
        Rect(tip.x - Units(head), tip.y - Units(head), Units(head * 2), Units(head * 2)),
        layer="ROUTE",
        stroke=style.route,
        stroke_width=Decimal("0.8"),
        fill=style.route,
        owner_id=route.endpoint_room_id,
    )
    label_at = Point(route.polyline.points[1].x, route.polyline.points[1].y + shift)
    canvas.text(
        "ROUTE_LABEL",
        Point(label_at.x + Units(Decimal(8)), label_at.y - Units(Decimal(6))),
        route.label,
        layer="ROUTE",
        size=Decimal(9),
        fill=style.route,
        family=style.sans,
        weight="bold",
        advance=metrics.advance(route.label, Decimal(9), bold=True),
        owner_id=route.endpoint_room_id,
    )


def _shutter(canvas: Canvas, shutter: Shutter, shift: Units, *, style: SheetStyle) -> None:
    """A segmented roller shutter on the room's exterior wall.

    Built from several primitives rather than one bar: the spec's vector rule
    refuses a single unstyled rectangle as a glyph, and a segmented body is what
    makes it read as a roller door rather than a thick wall.
    """
    box = _shifted(shutter.glyph, shift)
    canvas.rect(
        "SHUTTER",
        box,
        layer="SHUTTER",
        fill=style.shutter_fill,
        stroke=style.ink,
        stroke_width=Decimal("1.2"),
        owner_id=shutter.room_id,
    )
    slats = 5
    step = box.height / slats
    for index in range(1, slats):
        y = (box.y + step * index).value
        canvas.path(
            "SHUTTER_SLAT",
            f"M{box.x.value},{y} L{box.right.value},{y}",
            Rect(box.x, Units(y), box.width, Units(Decimal(0))),
            layer="SHUTTER",
            stroke=style.ink,
            stroke_width=Decimal("0.6"),
            fill="none",
            owner_id=shutter.room_id,
        )
    for rail_y in (box.y, box.bottom):
        canvas.path(
            "SHUTTER_RAIL",
            f"M{box.x.value},{rail_y.value} L{box.right.value},{rail_y.value}",
            Rect(box.x, rail_y, box.width, Units(Decimal(0))),
            layer="SHUTTER",
            stroke=style.ink,
            stroke_width=Decimal("1.8"),
            fill="none",
            owner_id=shutter.room_id,
        )


def _flow_leg(canvas: Canvas, leg: FlowLeg, shift: Units, *, style: SheetStyle) -> None:
    """One room-to-room leg, with its own exit mark and its own arrowhead.

    Discrete rather than continuous, so a reader can tell which room each line
    leaves and which it enters. The exit is an open circle and the entry a solid
    head -- two different marks, because "visually distinct from each other on
    every leg" is the requirement, not merely "both present".
    """
    colour = style.material_flow if leg.kind is FlowKind.MATERIAL else style.personnel_flow
    owner = f"{leg.kind.value}-{leg.ordinal}"
    canvas.path(
        "FLOW_LEG",
        _polyline_d(leg.polyline, shift),
        _shifted(leg.polyline.bounds(), shift),
        layer="FLOW",
        stroke=colour,
        stroke_width=Decimal("2.2"),
        fill="none",
        owner_id=owner,
    )

    start = Point(leg.exit_point.x, leg.exit_point.y + shift)
    radius = Decimal("3.4")
    canvas.path(
        "FLOW_EXIT",
        f"M{start.x.value - radius},{start.y.value} "
        f"a{radius},{radius} 0 1 0 {radius * 2},0 "
        f"a{radius},{radius} 0 1 0 {-radius * 2},0",
        Rect(
            start.x - Units(radius),
            start.y - Units(radius),
            Units(radius * 2),
            Units(radius * 2),
        ),
        layer="FLOW",
        stroke=colour,
        stroke_width=Decimal("1.4"),
        fill=style.paper,
        owner_id=owner,
    )

    tip = Point(leg.entry_point.x, leg.entry_point.y + shift)
    before = leg.polyline.points[-2]
    head = Decimal(8)
    # The final approach is always vertical into the door, so the head points
    # along it; a horizontal last leg would mean the door sits on a side wall,
    # which §7e never produces.
    facing = Decimal(1) if before.y.value < leg.entry_point.y.value else Decimal(-1)
    canvas.path(
        "FLOW_ARROW",
        f"M{tip.x.value},{tip.y.value} "
        f"L{tip.x.value - head / 2},{tip.y.value - facing * head} "
        f"L{tip.x.value + head / 2},{tip.y.value - facing * head} Z",
        Rect(tip.x - Units(head), tip.y - Units(head), Units(head * 2), Units(head * 2)),
        layer="FLOW",
        stroke=colour,
        stroke_width=Decimal("0.8"),
        fill=colour,
        owner_id=owner,
    )


def _card(
    canvas: Canvas,
    room: Room,
    box: Rect,
    *,
    style: SheetStyle,
    metrics: FontMetrics,
    formatter: DimFormatter,
) -> None:
    """One room card: fill, chrome, room tag, name, dimensions.

    Every text run is measured and truncated to the card's own width, so a long
    operation name cannot silently overflow into its neighbour.
    """
    room_id: str = room.room_id
    name: str = room.name
    dims = room.dims

    canvas.rect(
        "CARD_FILL",
        box,
        layer="CARD_FILL",
        fill=style.card_fill,
        stroke=style.card_stroke,
        stroke_width=Decimal("1.6"),
        radius=Decimal(7),
        owner_id=room_id,
    )
    canvas.rect(
        "CARD_CHROME",
        box.inset(Units(Decimal(3))),
        layer="CARD_CHROME",
        fill="none",
        stroke=style.card_stroke,
        stroke_width=Decimal("0.6"),
        radius=Decimal(5),
        owner_id=room_id,
    )

    pad = Units(Decimal(8))
    inner = box.width - pad * 2

    canvas.text(
        "ROOM_TAG",
        Point(box.x + pad, box.y + Units(Decimal(17))),
        room_id,
        layer="CARD_TEXT",
        size=Decimal(10),
        fill=style.ink,
        family=style.sans,
        weight="bold",
        advance=metrics.advance(room_id, Decimal(10), bold=True),
        owner_id=room_id,
    )

    shown = metrics.truncate(name, Decimal("8.4"), inner.value)
    canvas.text(
        "ROOM_NAME",
        Point(box.x + pad, box.y + Units(Decimal(34))),
        shown,
        layer="CARD_TEXT",
        size=Decimal("8.4"),
        fill=style.ink,
        family=style.sans,
        italic=True,
        advance=metrics.advance(shown, Decimal("8.4")),
        owner_id=room_id,
    )

    rendered = formatter.render(dims)
    canvas.text(
        "ROOM_DIM",
        Point(box.x + pad, box.bottom - Units(Decimal(10))),
        rendered,
        layer="CARD_TEXT",
        size=Decimal(8),
        fill=style.ink,
        family=style.sans,
        weight="bold",
        advance=metrics.advance(rendered, Decimal(8), bold=True),
        owner_id=room_id,
    )


def building_of(model: FacilityDataModel) -> Building:
    """The single building this scope draws. Multi-building arrives with §8a."""
    return model.buildings[0]
