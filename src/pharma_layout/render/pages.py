"""The two pages a split File 2 carries besides the floor plan.

§18a turns File 2 into a *set* above the split threshold: a campus block
diagram, a detailed floor plan per building, and a legend/index cross-
referencing every Room_ID to the sheet it is on. The floor plan was the only
one drawn, and :data:`G26_SHEET_SET_DELIVERY` has been failing every run past
the threshold rather than letting a package short two drawings be announced as
complete. These are the two.

**Bodies only.** The banner, north arrow and scale bar are furniture every
sheet carries, and the orchestrator paints them on each page from one place --
so a page cannot be added that forgets one, and this module cannot import the
composer that would let it. Each function here paints between a top edge it is
given and the depth it said it needed.

**Measured before painted, like everything else.** Each page states its depth
from the same numbers it will draw with, because all three pages live in one
file stacked vertically and the canvas has to know the total before the first
glyph lands.

**One file, not three.** §18a is explicit that each is a page inside the single
File 2 output rather than a separate file. So they stack, with a rule and a
sheet number between them, and File 2 stays one artifact a reviewer opens once.
"""

from __future__ import annotations

from dataclasses import dataclass
from decimal import Decimal
from typing import Final

from pharma_layout.layout.cells import baseline, line_box
from pharma_layout.layout.sheets import KIND_FLOOR_PLAN, KIND_SINGLE
from pharma_layout.metrics import FontMetrics
from pharma_layout.model.entities import Room, SheetPlan
from pharma_layout.model.fdm import FacilityDataModel
from pharma_layout.model.geometry import Point, Rect
from pharma_layout.model.units import Units
from pharma_layout.render.canvas import Canvas
from pharma_layout.render.zones import ZoneSpine, composited

__all__ = ["PageStyle", "campus_depth", "index_depth", "paint_campus", "paint_index"]

#: Margin from the page edge to anything drawn in it.
_PAD: Final = Decimal(28)
#: Type sizes for a page heading, its explanatory line, and table text.
_TITLE: Final = Decimal(15)
_LEDE: Final = Decimal(10)
_TEXT: Final = Decimal(10)
_HEAD: Final = Decimal(9)
#: Depth of one zone band on the campus diagram, and of one index row.
_BAND: Final = Decimal(34)
_ROW: Final = Decimal(17)
#: Space either side of a cell's text, and between the table's columns.
_CELL_PAD: Final = Decimal(9)
#: Fractions of the table width each index column takes. The room name is what
#: a reader scans for, so it takes the space the three short keys do not need.
_COLUMNS: Final[tuple[tuple[str, str, Decimal], ...]] = (
    ("room", "ROOM", Decimal("0.12")),
    ("name", "ROOM NAME", Decimal("0.52")),
    ("zone", "PROCESS ZONE", Decimal("0.24")),
    ("sheet", "SHEET", Decimal("0.12")),
)
#: How many index rows sit side by side. The index is a long thin table and a
#: sheet is wide, so two columns of it halve a page nobody wants to scroll.
_INDEX_COLUMNS: Final = 2
#: Gap between those two columns.
_COLUMN_GAP: Final = Decimal(40)


@dataclass(frozen=True, slots=True)
class PageStyle:
    """Colours and faces the two pages draw with, from the sheet's own palette."""

    ink: str
    ink_soft: str
    ink_muted: str
    paper: str
    card_paper: str
    band: str
    boundary: str
    sans: str
    serif: str


# --------------------------------------------------------------------- campus


def campus_depth(model: FacilityDataModel) -> Units:
    """How deep the campus page is: a band per zone, plus a block per parcel."""
    zones = len(_zone_rows(model))
    parcels = len(model.site)
    return Units(
        _PAD * 2
        + line_box(_TITLE).value
        + line_box(_LEDE).value * 2
        + Decimal(30)
        + _BAND * Decimal(zones)
        + Decimal(34)
        + _ROW * Decimal(parcels)
        + Decimal(40)
    )


def paint_campus(
    canvas: Canvas,
    model: FacilityDataModel,
    *,
    style: PageStyle,
    metrics: FontMetrics,
    spine: ZoneSpine,
    tint: Decimal,
    top: Units,
    width: Units,
) -> None:
    """The site at a glance: what the building holds, and what surrounds it.

    Not a second floor plan at a smaller scale. The floor plan already answers
    where each room is; what it cannot answer on a sheet nine metres long is
    what the facility *is* -- how many rooms each process zone holds, in what
    order, and what sits outside the building. So the building is one block
    with a band per zone in process order, coloured from the same ramp the
    zone-run headers use, and the site parcels are listed beneath it.
    """
    left = Units(_PAD)
    inner = width - Units(_PAD) * Decimal(2)
    cursor = top + Units(_PAD)

    cursor = _heading(
        canvas,
        "CAMPUS BLOCK DIAGRAM",
        "One block per process zone, in the order the process runs, with the "
        "rooms each holds. Room-level geometry is on the floor plan sheet.",
        at=Point(left, cursor),
        width=inner,
        style=style,
        metrics=metrics,
    )
    cursor = cursor + Units(Decimal(30))

    building = model.buildings[0]
    for zone, rooms in _zone_rows(model):
        colour = spine.colour(spine.order.index(zone) + 1 if zone in spine.order else 1)
        band = Rect(left, cursor, inner, Units(_BAND - Decimal(6)))
        canvas.rect(
            "CAMPUS_ZONE",
            band,
            layer="CARD_FILL",
            fill=composited(style.paper, colour, tint),
            stroke=style.ink_soft,
            stroke_width=Decimal("0.8"),
            radius=Decimal(4),
            owner_id=zone,
        )
        canvas.rect(
            "CAMPUS_ZONE_SPINE",
            Rect(band.x, band.y, Units(Decimal(5)), band.height),
            layer="CARD_CHROME",
            fill=colour,
            stroke="none",
            radius=Decimal(2),
            owner_id=zone,
        )
        _label(
            canvas,
            "CAMPUS_ZONE_NAME",
            zone,
            Point(band.x + Units(Decimal(18)), baseline(band.y, _TEXT, band.height)),
            size=_TEXT,
            fill=style.ink,
            style=style,
            metrics=metrics,
            bold=True,
            owner_id=zone,
        )
        count = f"{len(rooms)} ROOM{'' if len(rooms) == 1 else 'S'}"
        _label(
            canvas,
            "CAMPUS_ZONE_COUNT",
            count,
            Point(band.right - Units(_CELL_PAD * 2), baseline(band.y, _TEXT, band.height)),
            size=_TEXT,
            fill=style.ink_soft,
            style=style,
            metrics=metrics,
            anchor="end",
            owner_id=zone,
        )
        cursor = cursor + Units(_BAND)

    cursor = cursor + Units(Decimal(20))
    _label(
        canvas,
        "CAMPUS_HEADING",
        f"SITE AND EXTERNAL WORKS  ·  BUILDING {building.building_id}",
        Point(left, cursor + Units(_HEAD)),
        size=_HEAD,
        fill=style.ink_muted,
        style=style,
        metrics=metrics,
        bold=True,
    )
    cursor = cursor + Units(Decimal(14))
    for element in model.site:
        cursor = cursor + Units(_ROW)
        _label(
            canvas,
            "CAMPUS_SITE",
            f"·  {element.name}",
            Point(left, cursor),
            size=_TEXT,
            fill=style.ink_soft,
            style=style,
            metrics=metrics,
        )


def _zone_rows(model: FacilityDataModel) -> tuple[tuple[str, tuple[Room, ...]], ...]:
    """Every process zone the facility has, in process order, with its rooms.

    Taken from the placed zone runs rather than from the room list, so the
    order is the one the sheet reads in and a zone drawn nowhere cannot appear
    here as though it were.
    """
    if not model.buildings:
        return ()
    order: list[str] = []
    for run in model.buildings[0].zone_runs:
        if run.zone not in order:
            order.append(run.zone)
    return tuple((zone, tuple(r for r in model.rooms if r.zone == zone)) for zone in order)


# ---------------------------------------------------------------------- index


def index_depth(model: FacilityDataModel) -> Units:
    """How deep the index is: the table, in two columns, plus its heading."""
    rows = -(-len(model.rooms) // _INDEX_COLUMNS)
    return Units(
        _PAD * 2
        + line_box(_TITLE).value
        + line_box(_LEDE).value * 2
        + Decimal(30)
        + _ROW * Decimal(rows + 1)
        + Decimal(30)
    )


def paint_index(
    canvas: Canvas,
    model: FacilityDataModel,
    plans: tuple[SheetPlan, ...],
    *,
    style: PageStyle,
    metrics: FontMetrics,
    top: Units,
    width: Units,
) -> None:
    """Every Room_ID, and the sheet it is drawn on.

    The one thing a set of drawings owes a reader that a single sheet does not:
    given a room id from a register, which page do I turn to. It is sorted by
    id rather than grouped by zone because that is the order somebody arrives
    with -- the campus page above already answers the zone question.
    """
    left = Units(_PAD)
    inner = width - Units(_PAD) * Decimal(2)
    cursor = top + Units(_PAD)

    cursor = _heading(
        canvas,
        "ROOM INDEX",
        f"{len(model.rooms)} rooms across {len(plans)} sheets, by Room_ID. "
        "File 1's Room Register remains the authoritative source for every value.",
        at=Point(left, cursor),
        width=inner,
        style=style,
        metrics=metrics,
    )
    cursor = cursor + Units(Decimal(30))

    # Only a floor plan draws rooms. The index plan carries the same room ids
    # -- it lists every one of them -- so keying on every plan points each room
    # at the index itself, which is the page the reader is already looking at.
    where = {
        room_id: plan.sheet_id
        for plan in plans
        if plan.kind in {KIND_FLOOR_PLAN, KIND_SINGLE}
        for room_id in plan.room_ids
    }
    rows = tuple(
        (room.room_id, room.name, str(room.zone), where.get(room.room_id, "-"))
        for room in sorted(model.rooms, key=lambda r: r.room_id)
    )
    per_column = -(-len(rows) // _INDEX_COLUMNS)
    table_w = (inner - Units(_COLUMN_GAP) * Decimal(_INDEX_COLUMNS - 1)) / Decimal(_INDEX_COLUMNS)

    for column in range(_INDEX_COLUMNS):
        x = left + (table_w + Units(_COLUMN_GAP)) * Decimal(column)
        chunk = rows[column * per_column : (column + 1) * per_column]
        if not chunk:
            continue
        _index_column(
            canvas, chunk, at=Point(x, cursor), width=table_w, style=style, metrics=metrics
        )


def _index_column(
    canvas: Canvas,
    rows: tuple[tuple[str, str, str, str], ...],
    *,
    at: Point,
    width: Units,
    style: PageStyle,
    metrics: FontMetrics,
) -> None:
    """One column of the index: a header rule, then a banded row per room."""
    widths = tuple(width * fraction for _, _, fraction in _COLUMNS)
    header = Rect(at.x, at.y, width, Units(_ROW))
    canvas.rect(
        "INDEX_HEADER",
        header,
        layer="CARD_FILL",
        fill=style.band,
        stroke="none",
        radius=Decimal(3),
    )
    x = at.x
    for (_, title, _), column_width in zip(_COLUMNS, widths, strict=True):
        _label(
            canvas,
            "INDEX_HEADING",
            title,
            Point(x + Units(_CELL_PAD), baseline(header.y, _HEAD, header.height)),
            size=_HEAD,
            fill=style.ink_muted,
            style=style,
            metrics=metrics,
            bold=True,
        )
        x = x + column_width

    for index, values in enumerate(rows):
        y = at.y + Units(_ROW) * Decimal(index + 1)
        if index % 2:
            canvas.rect(
                "INDEX_BAND",
                Rect(at.x, y, width, Units(_ROW)),
                layer="CARD_FILL",
                fill=style.card_paper,
                stroke="none",
                owner_id=values[0],
            )
        x = at.x
        for (key, _, _), column_width, value in zip(_COLUMNS, widths, values, strict=True):
            limit = (column_width - Units(_CELL_PAD) * Decimal(2)).value
            text = metrics.truncate(value, _TEXT, limit, bold=key == "room")
            _label(
                canvas,
                "INDEX_CELL",
                text,
                Point(x + Units(_CELL_PAD), baseline(y, _TEXT, Units(_ROW))),
                size=_TEXT,
                fill=style.ink if key in {"room", "name"} else style.ink_soft,
                style=style,
                metrics=metrics,
                bold=key == "room",
                owner_id=values[0],
            )
            x = x + column_width


# --------------------------------------------------------------------- shared


def _heading(
    canvas: Canvas,
    title: str,
    lede: str,
    *,
    at: Point,
    width: Units,
    style: PageStyle,
    metrics: FontMetrics,
) -> Units:
    """A page title and its one explanatory paragraph. Returns the depth used."""
    cursor = at.y + Units(_TITLE)
    _label(
        canvas,
        "PAGE_TITLE",
        title,
        Point(at.x, cursor),
        size=_TITLE,
        fill=style.ink,
        style=style,
        metrics=metrics,
        bold=True,
        serif=True,
    )
    cursor = cursor + Units(Decimal(8))
    for line in metrics.wrap(lede, _LEDE, width.value)[:2]:
        cursor = cursor + line_box(_LEDE)
        _label(
            canvas,
            "PAGE_LEDE",
            line,
            Point(at.x, cursor),
            size=_LEDE,
            fill=style.ink_muted,
            style=style,
            metrics=metrics,
        )
    return cursor


def _label(
    canvas: Canvas,
    role: str,
    text: str,
    at: Point,
    *,
    size: Decimal,
    fill: str,
    style: PageStyle,
    metrics: FontMetrics,
    bold: bool = False,
    serif: bool = False,
    anchor: str = "start",
    owner_id: str = "",
) -> None:
    """One measured run. Every page draws through here, so none draws unmeasured."""
    canvas.text(
        role,
        at,
        text,
        layer="LABEL",
        size=size,
        fill=fill,
        family=style.serif if serif else style.sans,
        weight="bold" if bold else "normal",
        anchor=anchor,
        advance=metrics.advance(text, size, bold=bold),
        owner_id=owner_id,
    )
