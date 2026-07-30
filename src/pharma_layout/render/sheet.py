"""Sheet composition.

**The renderer draws the placements it is given. It never computes its own.**
That is the single rule this module exists to keep. A renderer that re-derived
positions would be a second layout engine, and the two would drift -- which is
how a drawing and a register come to state different things about the same
facility. Card rectangles, corridor bands and door symbols all come out of the
model; sheet extents are the building envelope plus a margin.

P4 SCOPE REMAINS. What is real here: the canvas, the geometry ledger, text
measurement, layer ordering, the packed geometry, and the sheet furniture the
Illustrated Presentation gate looks for. What is still minimal: the card carries
a room tag, name and dimensions rather than the full four-line layout with its
equipment detail block and watermark, and there is no site strip, vehicle route,
shutter or flow overlay yet.
"""

from __future__ import annotations

from dataclasses import dataclass
from decimal import Decimal
from pathlib import Path

from pharma_layout.config.resolved import ResolvedConfig
from pharma_layout.model.dim import DimFormatter
from pharma_layout.model.entities import Building, Corridor, Door, Room
from pharma_layout.model.enums import Edge
from pharma_layout.model.fdm import FacilityDataModel
from pharma_layout.model.geometry import Point, Rect
from pharma_layout.model.units import Scale, Units
from pharma_layout.render.canvas import Canvas, RenderedSheet
from pharma_layout.render.metrics import HELVETICA, FontMetrics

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

    # The banner sits above the envelope, so everything below it shifts down by
    # the banner's own height rather than the drawing being redrawn to fit.
    shift = _BANNER_H + _PAD
    width = building.envelope.right + _PAD
    height = building.envelope.bottom + shift + _PAD

    canvas = Canvas(
        sheet_id="S01",
        width=width,
        height=height,
        max_bytes=config.integer("limits.max_svg_bytes"),
        pretty=config.flag("output.svg_pretty"),
    )

    _banner(canvas, model, config=config, style=style, metrics=metrics, width=width)
    _north_arrow(canvas, style=style, width=width)
    _scale_bar(canvas, style=style, metrics=metrics, height=height, scale=scale)

    for corridor in building.corridors:
        _corridor(canvas, corridor, shift, style=style, metrics=metrics, config=config)

    for placement in building.placements:
        _card(
            canvas,
            model.room(placement.room_id),
            _shifted(placement.rect, shift),
            style=style,
            metrics=metrics,
            formatter=formatter,
        )
        if placement.door is not None:
            _door(canvas, placement.door, shift, style=style)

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
