"""How big a room's card is, and where everything inside it sits.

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

**One measurement, two readers.** :meth:`CellSizer.bands` computes the card's
whole internal geometry -- which lines the name wraps to, whether the Zone Class
badge fits beside the room tag, where the rule falls, where the equipment block
starts. Layout calls it to reserve a footprint; the renderer calls it to paint.
Two implementations would be two answers, and the one that lost would overflow
its card. Everything the header needs is summed from the type scale rather than
taken from a single header constant, so changing a type size moves the reserved
space with it instead of quietly eating into the equipment block.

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
from typing import Final

from pharma_layout.config.resolved import ResolvedConfig
from pharma_layout.metrics import HELVETICA, FontMetrics
from pharma_layout.model.entities import Room
from pharma_layout.model.units import Scale, Units

__all__ = ["CardBands", "Cell", "CellSizer"]

#: Vertical padding a pill adds to its type size, split evenly above and below.
_PILL_PAD_Y: Final = Decimal(9)
#: Horizontal padding a pill adds, split evenly either side of its text.
_PILL_PAD_X: Final = Decimal(14)
#: Leading added to a line of type to make its line box.
_LEADING: Final = Decimal(3)
#: Gap between the room tag and a Zone Class badge that had to drop below it.
_BADGE_DROP_GAP: Final = Decimal(4)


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
class CardBands:
    """Where each block sits inside a card, as offsets from its top edge.

    Offsets rather than absolute coordinates, because layout computes these
    before it knows where on the sheet the card will land. The renderer adds the
    card's own origin. ``height`` is what the whole stack needs; the card may end
    up taller under a uniform height mode, and the slack collects between the
    last equipment line and the bottom-pinned footer band.
    """

    tag_top: Units
    badge_top: Units
    badge_on_own_line: bool
    zone_lines: tuple[str, ...]
    zone_top: Units
    name_lines: tuple[str, ...]
    name_top: Units
    dedication_lines: tuple[str, ...]
    dedication_top: Units
    rule_y: Units
    items_top: Units
    height: Units


@dataclass(frozen=True, slots=True)
class CellSizer:
    """Turns room dimensions into reserved sheet footprints."""

    scale: Scale
    min_width: Units
    min_height: Units
    line_height: Units
    uniform_height: Units | None
    pad: Units
    gap: Units
    rule_gap: Units
    footer: Units
    tag_size: Decimal
    badge_size: Decimal
    zone_size: Decimal
    zone_tracking: Decimal
    name_size: Decimal
    dedication_size: Decimal
    badge_drops: bool
    zone_short: tuple[tuple[str, str], ...]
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
            line_height=Units(config.decimal("card.detail_block_line_height")),
            uniform_height=(
                Units(config.decimal("card.uniform_height_units")) if uniform else None
            ),
            pad=Units(config.decimal("card.text.pad_units")),
            gap=Units(config.decimal("card.text.line_gap_units")),
            rule_gap=Units(config.decimal("card.rule_gap_units")),
            footer=Units(config.decimal("card.footer_band_units")),
            tag_size=config.decimal("card.text.tag_size"),
            badge_size=config.decimal("card.text.badge_size"),
            zone_size=config.decimal("card.text.zone_size"),
            zone_tracking=config.decimal("card.zone_letter_spacing"),
            name_size=config.decimal("card.text.name_size"),
            dedication_size=config.decimal("card.text.equipment_size"),
            badge_drops=config.text("card.identity_row_overflow") == "badge_to_own_line",
            zone_short=tuple(
                sorted((str(k), str(v)) for k, v in config.mapping("zones.short_labels").items())
            ),
            metrics=metrics,
        )

    # ------------------------------------------------------------------ sizes

    def size(self, room: Room) -> Cell:
        width = self.width_of(room)
        base = (
            self.uniform_height
            if self.uniform_height is not None
            else room.dims.width.to_units(self.scale)
        )
        height = max(base, self.min_height, self.bands(room, width).height)
        return Cell(room=room, width=width, height=height)

    def width_of(self, room: Room) -> Units:
        return max(room.dims.length.to_units(self.scale), self.min_width)

    def inner_width(self, width: Units) -> Units:
        return width - self.pad * 2

    # --------------------------------------------------------------- typography

    def pill_height(self, size: Decimal) -> Units:
        return Units(size + _PILL_PAD_Y)

    def pill_width(self, text: str, size: Decimal) -> Units:
        return Units(self.metrics.advance(text, size, bold=True) + _PILL_PAD_X)

    def line_box(self, size: Decimal) -> Units:
        return Units(size + _LEADING)

    def name_lines(self, room: Room, width: Units) -> tuple[str, ...]:
        """The room name broken to fit the card, losing nothing.

        Never shortened. Two change rooms that differ only in their closing
        words -- ``(Unclassified / CNC to Grade B)`` against ``(... to Grade D)``
        -- render identically the moment a name is truncated, and a drawing that
        shows one room twice is worse than a taller card.
        """
        return self.metrics.wrap(
            room.name, self.name_size, self.inner_width(width).value, bold=True
        )

    def zone_label(self, room: Room) -> str:
        """The zone's reader-facing name, in full."""
        return dict(self.zone_short).get(room.zone, room.zone)

    def zone_lines(self, room: Room, width: Units) -> tuple[str, ...]:
        """The zone name, wrapped rather than abbreviated.

        It used to degrade to a two-letter code on a narrow card, which put
        ``SD`` where ``SAMPLING / DISPENSING`` belongs and sent the reader to
        the Legend to decode a field that had room to say what it meant. The
        zone now has a band of its own, so the only question left is how many
        lines it takes.
        """
        return self.metrics.wrap(
            self.zone_label(room),
            self.zone_size,
            self.inner_width(width).value,
            bold=True,
            letter_spacing=self.zone_tracking,
        )

    def dedication_lines(self, room: Room, width: Units) -> tuple[str, ...]:
        """Which product a dedicated room serves, wrapped and never cut.

        Two products whose names share a long prefix -- ``Artesunate Powder for
        Injecti…`` against ``Artesunate Powder for Inject…`` -- defeat the chip
        the moment a limit falls mid-prefix, and telling those two rooms apart
        is the entire reason the chip exists.
        """
        token = room.key.dedication_token
        if not token:
            return ()
        return self.metrics.wrap(
            f"for {token}", self.dedication_size, self.inner_width(width).value
        )

    # ------------------------------------------------------------------- bands

    def bands(self, room: Room, width: Units) -> CardBands:
        """Every block's offset from the card's top edge, and the height needed."""
        inner = self.inner_width(width)
        tag_h = self.pill_height(self.tag_size)
        badge_h = self.pill_height(self.badge_size)

        needed = self.pill_width(room.room_id, self.tag_size) + self.pill_width(
            room.zone_class.label, self.badge_size
        )
        drops = self.badge_drops and (needed + self.gap).value > inner.value

        cursor = self.pad
        tag_top = cursor
        cursor = cursor + tag_h
        if drops:
            cursor = cursor + Units(_BADGE_DROP_GAP)
            badge_top = cursor
            cursor = cursor + badge_h
        else:
            badge_top = tag_top + (tag_h - badge_h) / Decimal(2)

        cursor = cursor + self.gap
        zone_top = cursor
        zones = self.zone_lines(room, width)
        cursor = cursor + self.line_box(self.zone_size) * len(zones)

        name_top = cursor
        names = self.name_lines(room, width)
        cursor = cursor + self.line_box(self.name_size) * len(names)

        dedication_top = cursor
        dedications = self.dedication_lines(room, width)
        cursor = cursor + self.line_box(self.dedication_size) * len(dedications)

        cursor = cursor + self.rule_gap
        rule_y = cursor
        cursor = cursor + self.rule_gap

        items_top = cursor
        cursor = cursor + self.line_height * len(room.records)

        return CardBands(
            tag_top=tag_top,
            badge_top=badge_top,
            badge_on_own_line=drops,
            zone_lines=zones,
            zone_top=zone_top,
            name_lines=names,
            name_top=name_top,
            dedication_lines=dedications,
            dedication_top=dedication_top,
            rule_y=rule_y,
            items_top=items_top,
            height=cursor + self.footer + self.pad,
        )

    def content_height(self, room: Room, width: Units) -> Units:
        """Height every block on the card needs, footer band included."""
        return self.bands(room, width).height
