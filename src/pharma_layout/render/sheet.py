"""Sheet composition.

M0 SCOPE. What is real here: the canvas, the geometry ledger, text measurement,
layer ordering, and the mandated sheet furniture the Illustrated Presentation
gate looks for -- banner, north arrow, scale bar. What is minimal: card layout
is a plain grid rather than the dimension-scaled packing, and there are no
corridors, doors, routes or flow overlay.

That split is deliberate. The pieces the gates read from are built properly now,
so P3 and P4 replace *composition* against a validation layer that already
works, rather than bringing both up at once.
"""

from __future__ import annotations

from dataclasses import dataclass
from decimal import Decimal
from pathlib import Path

from pharma_layout.config.resolved import ResolvedConfig
from pharma_layout.model.dim import DimFormatter
from pharma_layout.model.entities import Room
from pharma_layout.model.fdm import FacilityDataModel
from pharma_layout.model.geometry import Point, Rect
from pharma_layout.model.units import Metres, Scale, Units
from pharma_layout.render.canvas import Canvas, RenderedSheet
from pharma_layout.render.metrics import HELVETICA, FontMetrics

__all__ = ["SheetStyle", "render_sheets"]

_PAD = Units(Decimal(24))
_GAP = Units(Decimal(16))
_BANNER_H = Units(Decimal(76))


@dataclass(frozen=True, slots=True)
class SheetStyle:
    """The handful of visual constants M0 needs.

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
    """Draw one sheet per building; M0 always produces exactly one."""
    style = style or SheetStyle()
    out_dir.mkdir(parents=True, exist_ok=True)

    cards = tuple(
        _card_size(room.dims.length, room.dims.width, scale, config) for room in model.rooms
    )
    per_row = max(1, config.integer("layout.max_rooms_per_row"))
    widest = max((w for w, _ in cards), default=Units(Decimal(200)))
    tallest = max((h for _, h in cards), default=Units(Decimal(120)))
    rows = (len(model.rooms) + per_row - 1) // per_row

    width = _PAD * 2 + widest * per_row + _GAP * max(0, per_row - 1)
    height = _PAD * 2 + _BANNER_H + _GAP + (tallest + _GAP) * max(1, rows)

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

    top = _PAD + _BANNER_H + _GAP
    for i, (room, (cw, ch)) in enumerate(zip(model.rooms, cards, strict=True)):
        col, row = i % per_row, i // per_row
        origin = Point(
            _PAD + (widest + _GAP) * col,
            top + (tallest + _GAP) * row,
        )
        _card(
            canvas,
            room,
            Rect(origin.x, origin.y, cw, ch),
            style=style,
            metrics=metrics,
            formatter=formatter,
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


def _card_size(
    length: Metres, width: Metres, scale: Scale, config: ResolvedConfig
) -> tuple[Units, Units]:
    """Scale a room's real footprint to sheet units, respecting the floor.

    The minimum is a legibility safeguard, not the usual determinant of size --
    it is calibrated below the smallest card the area formula produces, so it
    fires only for an exceptional room.
    """
    floor = config.seq("card.min_size_units")
    w = max(length.to_units(scale), Units(Decimal(str(floor[0]))))
    h = max(width.to_units(scale), Units(Decimal(str(floor[1]))))
    return w, h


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
