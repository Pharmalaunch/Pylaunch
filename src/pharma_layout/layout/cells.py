"""How big a room's card is on the sheet.

The spec makes card size proportional to the room's own dimensions rather than
uniform: width and height come from the §13c ``L x W`` value through the fixed
units-per-metre constant. Two things modify that.

**A floor, rarely reached.** ``card.min_size_units`` is calibrated just below
the smallest card the area formula produces on a real matrix, so it is a
legibility safeguard for an exceptional room and not the prevailing determinant
of size. If it starts firing on most rooms, the scale constant is wrong, and the
spec's remedy is to raise that constant once globally rather than tune the floor.

**Height, and only height, extends for content.** §13a caps the equipment detail
block at nothing: one line per item, no ``+N more``. A room with eleven items
needs eleven lines, and the card grows downward to hold them. Width never
changes, because width is what encodes the room's real footprint.

That second rule has to live *here*, in layout, rather than in the renderer.
Layout reserves each card's footprint, and a card that grows at draw time into
space nobody reserved lands on the row beneath it. The renderer draws the
rectangle it is given.

**The card's text is measured here, not in the renderer.** Layout reserves each
card's footprint and the renderer draws into it, so the two must agree on how
many lines the room name takes. They agree because it is the same function:
:meth:`CellSizer.name_lines` is what reserves the space and what the renderer
calls to draw it. A second wrap implementation in the renderer would be a second
answer, and the one that lost would overflow its card.

**Height mode.** §7a's literal reading scales both axes. The two axes do not
behave alike, though: widths pack end to end, so a wide card costs exactly its
own width, while a row is as tall as its *tallest* card, so one large room
inflates the space beside every card in its row. On the calibration matrix that
wastes about a sixth of the sheet. ``uniform`` height keeps the proportional
width -- which is what carries the size comparison a reader actually makes,
along a row -- and drops the variation that only costs space. ``scaled``
restores the literal reading. Under either, a card whose detail block needs more
room still grows: the uniform height is a floor, never a cap.
"""

from __future__ import annotations

from dataclasses import dataclass
from decimal import Decimal

from pharma_layout.config.resolved import ResolvedConfig
from pharma_layout.metrics import HELVETICA, FontMetrics
from pharma_layout.model.entities import Room
from pharma_layout.model.units import Scale, Units

__all__ = ["Cell", "CellSizer"]


@dataclass(frozen=True, slots=True)
class Cell:
    """One room and the footprint reserved for it."""

    room: Room
    width: Units
    height: Units

    @property
    def room_id(self) -> str:
        return self.room.room_id

    @property
    def zone(self) -> str:
        return self.room.zone


@dataclass(frozen=True, slots=True)
class CellSizer:
    """Turns room dimensions into reserved sheet footprints."""

    scale: Scale
    min_width: Units
    min_height: Units
    header: Units
    line_height: Units
    uniform_height: Units | None
    pad: Units
    name_size: Decimal
    metrics: FontMetrics

    @classmethod
    def from_config(
        cls, config: ResolvedConfig, scale: Scale, metrics: FontMetrics = HELVETICA
    ) -> CellSizer:
        floor = config.seq("card.min_size_units")
        uniform = config.text("card.height_mode") == "uniform"
        return cls(
            scale=scale,
            min_width=Units(Decimal(str(floor[0]))),
            min_height=Units(Decimal(str(floor[1]))),
            header=Units(config.decimal("card.header_height_units")),
            line_height=Units(config.decimal("card.detail_block_line_height")),
            uniform_height=(
                Units(config.decimal("card.uniform_height_units")) if uniform else None
            ),
            pad=Units(config.decimal("card.text.pad_units")),
            name_size=config.decimal("card.text.name_size"),
            metrics=metrics,
        )

    def size(self, room: Room) -> Cell:
        width = self.width_of(room)
        base = (
            self.uniform_height
            if self.uniform_height is not None
            else room.dims.width.to_units(self.scale)
        )
        height = max(base, self.min_height, self.content_height(room, width))
        return Cell(room=room, width=width, height=height)

    def width_of(self, room: Room) -> Units:
        return max(room.dims.length.to_units(self.scale), self.min_width)

    def inner_width(self, width: Units) -> Units:
        return width - self.pad * 2

    def name_lines(self, room: Room, width: Units) -> tuple[str, ...]:
        """The room name broken to fit the card, losing nothing.

        Never shortened. Two change rooms that differ only in their closing
        words -- ``(Unclassified / CNC to Grade B)`` against ``(... to Grade D)``
        -- render identically the moment a name is truncated, and a drawing that
        shows one room twice is worse than a taller card.
        """
        return self.metrics.wrap(room.name, self.name_size, self.inner_width(width).value)

    def content_height(self, room: Room, width: Units) -> Units:
        """Height the header, the wrapped name and one line per item need.

        Extends the formula the scale spike used to choose ``units_per_metre``:
        the header allowance covered a single-line name, so every extra line the
        wrap produces adds to it.
        """
        extra = max(0, len(self.name_lines(room, width)) - 1)
        return self.header + self.line_height * len(room.records) + Units(self.name_size) * extra
