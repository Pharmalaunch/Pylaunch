"""The simplified plot-fit schematic (§17e).

The other drawing answers "what is in each room". This one answers "does it fit
on the plot", and answers nothing else -- §17e asks for it explicitly as *not*
the coloured, equipment-illustrated card diagram of the floor plan. Plain boxes
in their real positions, three lines of text each, a door, a shutter where the
room has one, and the plot dimensioned on the outside.

**The same layout, drawn thinner.** Every rectangle here is the placement the
floor plan used, untouched. The two drawings cannot disagree about where a room
sits, because neither computes a position: the layout did, once, and both read
it. What differs is only what is painted on top.

**The dimension lines are the point.** §17c derives the plot component by
component and §17b states its area; this is where a reader sees that plot as a
shape. So the breadth and length are drawn as measured lines on the outer edges,
labelled in metres and feet, from the same :class:`~pharma_layout.programme.Programme`
the document's tables are printed from -- not re-measured here, where they could
drift from the tables on the page before.
"""

from __future__ import annotations

import io
from dataclasses import dataclass
from decimal import Decimal
from typing import Final

from pharma_layout.config.resolved import ResolvedConfig
from pharma_layout.metrics import FontMetrics, metrics_for
from pharma_layout.model.dim import DimFormatter
from pharma_layout.model.entities import Door, Room
from pharma_layout.model.fdm import FacilityDataModel
from pharma_layout.model.geometry import Point, Rect
from pharma_layout.model.units import Units
from pharma_layout.programme import Programme
from pharma_layout.render.canvas import Canvas

__all__ = ["render_plot_fit"]

#: Room-box text, in the three sizes §17e's three lines want: the number stands
#: out, the dimension is the value, the door dimension sits under it.
_ID_SIZE: Final = Decimal("11")
_DIM_SIZE: Final = Decimal("9")
_SMALL: Final = Decimal("7.5")
_LINE: Final = Decimal("11")

#: Room to plot edge, for the dimension lines to live in.
_GUTTER: Final = Units(Decimal("150"))
#: Tick length on a dimension line's ends.
_TICK: Final = Units(Decimal("9"))


@dataclass(frozen=True, slots=True)
class _Ink:
    line: str
    text: str
    soft: str
    fill: str
    paper: str
    face: str


@dataclass(frozen=True, slots=True)
class _Sketch:
    """What every mark on this drawing needs: where to put it and how it looks.

    Carried as one object rather than threaded through five parameters at each
    call. The offset is here too, so no drawing function can forget it and land
    a shape in the placement's own coordinates.
    """

    canvas: Canvas
    ink: _Ink
    shift: Point
    metrics: FontMetrics
    formatter: DimFormatter

    def at(self, rect: Rect) -> Rect:
        """A placement rectangle, moved into this drawing's frame."""
        return Rect(rect.x + self.shift.x, rect.y + self.shift.y, rect.width, rect.height)


def render_plot_fit(
    model: FacilityDataModel,
    config: ResolvedConfig,
    formatter: DimFormatter,
    programme: Programme,
    *,
    metrics: FontMetrics | None = None,
) -> bytes:
    """Draw the schematic and return the SVG bytes."""
    metrics = metrics or metrics_for(config)
    ink = _Ink(
        line=str(config.text("palette.ink")),
        text=str(config.text("palette.ink")),
        soft=str(config.text("palette.ink_muted")),
        fill=str(config.text("palette.card_paper")),
        paper=str(config.text("palette.paper")),
        face=str(config.text("palette.sans")),
    )
    extent = _extent(model)
    canvas = Canvas(
        sheet_id="PLOTFIT",
        width=extent.width + _GUTTER * Decimal(2),
        height=extent.height + _GUTTER * Decimal(2),
        max_bytes=config.integer("limits.max_svg_bytes"),
        pretty=config.flag("output.svg_pretty"),
        upper=False,
    )
    sketch = _Sketch(
        canvas=canvas,
        ink=ink,
        shift=Point(_GUTTER - extent.x, _GUTTER - extent.y),
        metrics=metrics,
        formatter=formatter,
    )
    _site(sketch, model)
    _corridors(sketch, model)
    _rooms(sketch, model)
    _plot_dimensions(sketch, extent, programme, config)

    out = io.StringIO()
    canvas.write(out, background=ink.paper)
    return out.getvalue().encode("utf-8")


# ------------------------------------------------------------------ drawing


def _rooms(s: _Sketch, model: FacilityDataModel) -> None:
    """A box per room: number, dimension, door dimension, door, shutter, corridor."""
    corridor_of = {
        room_id: row.corridor
        for building in model.buildings
        for row in building.rows
        for room_id in row.room_ids
    }
    for building in model.buildings:
        for placement in building.placements:
            room = model.room(placement.room_id)
            box = s.at(placement.rect)
            s.canvas.rect(
                "PLOTFIT_ROOM",
                box,
                layer="CARD_FILL",
                fill=s.ink.fill,
                stroke=s.ink.line,
                stroke_width=Decimal("1.1"),
                owner_id=room.room_id,
            )
            _label(s, box, room)
            if placement.door is not None:
                _door(s, placement.door, room.room_id)
            if placement.shutter is not None:
                _shutter(s, box, str(placement.shutter.elevation.value), room.room_id)
            number = corridor_of.get(room.room_id)
            if number is not None:
                _caption(
                    s,
                    Point(box.x + box.width / Decimal(2), box.bottom + Units(Decimal("9"))),
                    f"Corridor {number}",
                    s.ink.soft,
                    room.room_id,
                )


def _label(s: _Sketch, box: Rect, room: Room) -> None:
    """§17e's three lines, centred, the door dimension directly under the room's."""
    lines: list[tuple[str, Decimal, str, str]] = [
        (room.room_id, _ID_SIZE, "bold", s.ink.text),
        (s.formatter.render(room.dims), _DIM_SIZE, "normal", s.ink.text),
    ]
    if room.door is not None:
        lines.append((f"Dr {s.formatter.render(room.door)}", _SMALL, "normal", s.ink.soft))
    top = box.y + (box.height - Units(_LINE * Decimal(len(lines)))) / Decimal(2)
    centre = box.x + box.width / Decimal(2)
    for index, (text, size, weight, colour) in enumerate(lines):
        s.canvas.text(
            "PLOTFIT_TEXT",
            Point(centre, top + Units(_LINE * Decimal(index)) + Units(size)),
            text,
            layer="CARD_TEXT",
            size=size,
            fill=colour,
            family=s.ink.face,
            weight=weight,
            anchor="middle",
            advance=s.metrics.advance(text, size, bold=weight == "bold"),
            owner_id=room.room_id,
            # A dimension uppercased reads `2.5 X 1.5 M`, and M is mega, not metres.
            verbatim=True,
        )


def _door(s: _Sketch, door: Door, room_id: str) -> None:
    """The opening itself, marked on the wall it is cut into.

    Hinge and leaf end are the placement's own, so this is the same opening the
    floor plan draws its swing symbol over -- same position, same width, already
    clamped to the room by the layout. Recomputing it from the room's dimension
    would be a second answer to a question that has one.
    """
    hinge, end = s.shift, door.leaf_end
    x, y = hinge.x + min(door.hinge.x, end.x), hinge.y + door.hinge.y
    span = Units(abs(end.x.value - door.hinge.x.value))
    s.canvas.path(
        "PLOTFIT_DOOR",
        f"M {x.value} {y.value} L {(x + span).value} {y.value}",
        Rect(x, y, span, Units(Decimal(1))),
        layer="DOOR",
        stroke=s.ink.line,
        stroke_width=Decimal("3.2"),
        owner_id=room_id,
    )


def _shutter(s: _Sketch, box: Rect, elevation: str, room_id: str) -> None:
    """A bar on the exterior wall of a role-tagged room."""
    x = box.x if elevation.upper() == "LEFT" else box.right
    top = box.y + box.height * Decimal("0.25")
    height = box.height * Decimal("0.5")
    s.canvas.path(
        "PLOTFIT_SHUTTER",
        f"M {x.value} {top.value} L {x.value} {(top + height).value}",
        Rect(x, top, Units(Decimal(1)), height),
        layer="SHUTTER",
        stroke=s.ink.line,
        stroke_width=Decimal("4.5"),
        dash="7 4",
        owner_id=room_id,
    )


def _corridors(s: _Sketch, model: FacilityDataModel) -> None:
    for building in model.buildings:
        for band in building.corridors:
            box = s.at(band.band)
            s.canvas.rect(
                "PLOTFIT_CORRIDOR",
                box,
                layer="CORRIDOR",
                fill="none",
                stroke=s.ink.soft,
                stroke_width=Decimal("0.8"),
                dash="5 4",
                owner_id=f"C{band.number}",
            )
            _caption(
                s,
                Point(box.x + box.width / Decimal(2), box.y + box.height / Decimal(2)),
                f"Corridor {band.number}",
                s.ink.soft,
                f"C{band.number}",
            )


def _site(s: _Sketch, model: FacilityDataModel) -> None:
    """§17e: the same top banner and bottom utility boxes as the floor plan."""
    for element in model.site:
        box = s.at(element.rect)
        s.canvas.rect(
            "PLOTFIT_SITE",
            box,
            layer="SITE",
            fill="none",
            stroke=s.ink.soft,
            stroke_width=Decimal("0.9"),
            owner_id=element.name,
        )
        _caption(
            s,
            Point(box.x + box.width / Decimal(2), box.y + box.height / Decimal(2)),
            element.name,
            s.ink.soft,
            element.name,
        )


def _plot_dimensions(
    s: _Sketch, extent: Rect, programme: Programme, config: ResolvedConfig
) -> None:
    """A breadth line under the plot and a length line beside it, in m and ft.

    Both figures come from the programme, not from this drawing's geometry.
    §17e says the plot size must "match §17c", and the only way two numbers
    cannot disagree is for there to be one of them.
    """
    feet = config.decimal("programme.feet_per_metre")
    box = s.at(extent)
    below = box.bottom + _GUTTER / Decimal(2)
    beside = box.x - _GUTTER / Decimal(2)

    _measure(s, Point(box.x, below), Point(box.right, below), horizontal=True)
    _measure(s, Point(beside, box.y), Point(beside, box.bottom), horizontal=False)

    breadth, length = programme.plot_breadth.value, programme.plot_length.value
    _caption(
        s,
        Point(box.x + box.width / Decimal(2), below - Units(Decimal(8))),
        f"Plot breadth {breadth} m  ({(breadth * feet).quantize(Decimal('0.01'))} ft)",
        s.ink.text,
        "PLOT",
        size=Decimal("10"),
    )
    _caption(
        s,
        Point(box.x + box.width / Decimal(2), box.y - _GUTTER / Decimal(3)),
        f"Plot length {length} m  ({(length * feet).quantize(Decimal('0.01'))} ft)",
        s.ink.text,
        "PLOT",
        size=Decimal("10"),
    )


def _measure(s: _Sketch, start: Point, end: Point, *, horizontal: bool) -> None:
    """A dimension line with a tick at each end."""
    if horizontal:
        ticks = (
            f"M {start.x.value} {(start.y - _TICK).value} "
            f"L {start.x.value} {(start.y + _TICK).value} "
            f"M {end.x.value} {(end.y - _TICK).value} L {end.x.value} {(end.y + _TICK).value}"
        )
        bounds = Rect(start.x, start.y - _TICK, end.x - start.x, _TICK * Decimal(2))
    else:
        ticks = (
            f"M {(start.x - _TICK).value} {start.y.value} "
            f"L {(start.x + _TICK).value} {start.y.value} "
            f"M {(end.x - _TICK).value} {end.y.value} L {(end.x + _TICK).value} {end.y.value}"
        )
        bounds = Rect(start.x - _TICK, start.y, _TICK * Decimal(2), end.y - start.y)
    s.canvas.path(
        "PLOTFIT_DIMENSION",
        f"M {start.x.value} {start.y.value} L {end.x.value} {end.y.value} {ticks}",
        bounds,
        layer="LABEL",
        stroke=s.ink.line,
        stroke_width=Decimal("1.0"),
        owner_id="PLOT",
    )


# ------------------------------------------------------------------- helpers


def _caption(
    s: _Sketch, at: Point, text: str, colour: str, owner_id: str, *, size: Decimal = _SMALL
) -> None:
    s.canvas.text(
        "PLOTFIT_TEXT",
        at,
        text,
        layer="LABEL",
        size=size,
        fill=colour,
        family=s.ink.face,
        anchor="middle",
        advance=s.metrics.advance(text, size),
        owner_id=owner_id,
        verbatim=True,
    )


def _extent(model: FacilityDataModel) -> Rect:
    """The plot the schematic draws: the boundary where there is one."""
    boundary = model.site_boundary
    if boundary is not None and boundary.points:
        xs = [p.x.value for p in boundary.points]
        ys = [p.y.value for p in boundary.points]
        return Rect(
            Units(min(xs)), Units(min(ys)), Units(max(xs) - min(xs)), Units(max(ys) - min(ys))
        )
    return model.buildings[0].envelope
