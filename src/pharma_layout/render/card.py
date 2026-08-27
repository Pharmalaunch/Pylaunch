"""The room card: every field §13a defines, and one it does not.

    ┌──────────────────────────────────────────────────┐
    │ ( R-04 )                      ( Grade B )        │  identity row
    │ S A M P L I N G   /   D I S P E N S I N G        │  zone, in full
    │ Raw Material / API Sampling                      │  name, wrapped
    │ for Artesunate Powder for Injection              │  product, if dedicated
    │ ────────────────────────────────────────────     │  rule
    │ ▪ Sampling Booth for Raw M…      2.0 x 1.5 m     │  one line per item
    │ ▪ …                                              │
    │ ┌──────────────────────────────────────────────┐ │
    │ │ ⬚ 5.6 x 4.1 m                    ⇈ S.POS     │ │  footer band
    └─┴──────────────────────────────────────────────┴─┘

**Bands, not a stack of offsets.** Each field family gets a horizontal band of
its own and the bands are measured once, in :meth:`CellSizer.bands`, by the same
call that reserved the card's footprint. Nothing here computes a position from
where the previous field happened to end.

**Nothing is abbreviated to a code.** The zone name used to degrade to its
two-letter code on a narrow card, so two Sampling & Dispensing rooms read ``SD``
and the reader had to go to the Legend to decode a field that had the room to
say what it meant. Giving the zone its own band removes the contention that
caused it: the identity row holds only the room tag and the Zone Class badge,
and the zone line has the full card width. A zone name too long for one line
wraps to two.

**The footer band is pinned to the foot of the card, not flowed after the
equipment block.** The equipment block has no length cap, so a flowed dimensions
line lands at a different height on every card in a row. Pinned, a reader
comparing room sizes along a row reads one baseline.

**The product chip is additive to §13a, and it earns its place.** Where the
sharing policy splits one operation into a room per product, §12a keeps the same
derivation key for both, so both carry the same verbatim Room Name. The supplied
matrix produces ten such pairs. Nothing in the specified field set tells them
apart, so a reader has to open the register to answer a question the drawing
should answer. The chip appears only on a dedicated room.
"""

from __future__ import annotations

from collections.abc import Mapping, Sequence
from dataclasses import dataclass
from decimal import Decimal
from typing import Final

from pharma_layout.config.resolved import ResolvedConfig
from pharma_layout.errors import RenderError
from pharma_layout.layout.cells import CAP_RATIO, ITEM_MARK, CardBands, CellSizer
from pharma_layout.layout.cells import baseline as _baseline
from pharma_layout.layout.cells import line_box as _line_box
from pharma_layout.metrics import FontMetrics
from pharma_layout.model.dim import DimFormatter
from pharma_layout.model.entities import Room
from pharma_layout.model.enums import PressureRegime, RoomKind, SizingMethod, ZoneClass
from pharma_layout.model.geometry import EPSILON, Point, Rect
from pharma_layout.model.units import Units
from pharma_layout.render.canvas import LAYER, Canvas, LedgerEntry
from pharma_layout.render.recipes import Primitive, RecipeBook, emit, stacked

__all__ = ["CARD_LAYERS", "CHROME_INSET", "CardPainter", "CardStyle"]

#: Inset of the inner chrome line and the footer band from the card edge, and
#: therefore the line no type on the card may cross.
CHROME_INSET: Final = Decimal(4)

#: The local critical zone sits inside the card's own chrome, so the two rules
#: read as nested rather than as one thick border.
_CRITICAL_INSET: Final = Decimal(8)
_CRITICAL_LABEL_PAD: Final = Decimal(4)
#: Dashed, because a solid inner rule at this size reads as a second card.
_CRITICAL_DASH: Final = "4 3"

#: How far the sizing-method mark sits above the footer band's own baseline.
#: The kinds §8d calls transition elements. Only these have two
#: controlled external sides, so only these carry a door control.
_TRANSITION_KINDS = frozenset({RoomKind.CHANGE, RoomKind.AIRLOCK})

_SIZING_LIFT: Final = Decimal(4)
#: What flags a room whose clear height is not its row's. Drawn rather than a
#: font glyph, in the sense §16e(d) means it: an ASCII caret resolves in every
#: face, where an arrow or a triangle depends on one that may be absent.
_HEIGHT_MARK: Final = "^"

#: The layers a card paints its own contents on. The containment gate reads
#: this rather than a list of roles: a role list has to be extended by hand
#: every time the card gains a field, and the one time that was forgotten the
#: legibility gate silently covered seven fields instead of eight. A new field
#: lands on one of these layers whether or not anyone remembers the gate.
#:
#: ``CARD_SHADOW`` is absent deliberately -- it is offset outside the card by
#: design -- as is every layer a *neighbour* draws on while owning a room id:
#: the door in the card's wall, the truck route past it, its rows in the
#: Equipment Schedule at the foot of the sheet.
CARD_LAYERS: Final[frozenset[str]] = frozenset(
    {"CARD_FILL", "WATERMARK", "CARD_CHROME", "CARD_TEXT"}
)
#: The two readings of the card. ``spec`` is the schematic-diagram spec's
#: four-field card; ``rich`` is the SPEC-v1 card with equipment, pressure and the
#: watermark on it. The value is `card.detail_level`.
_SPEC: Final = "spec"
#: Fields the spec card reserves height for before the room name gets the rest:
#: the room id, the dimensions, and the Zone Class caption.
_SPEC_FIXED_LINES: Final = 3
#: Clear space each side of the spec card's centred text, inside the chrome line.
_SPEC_TEXT_INSET: Final = Decimal(6)

#: The mark before the room's dimensions. The equipment bullet is
#: :data:`~pharma_layout.layout.cells.ITEM_MARK`, which lives with the sizer
#: because the wrap has to account for its width.
#: The room-footprint mark, as geometry. It was the character U+2B1A, a dotted
#: square, and §16g does not allow that: "symbols, arrowheads, pressure icons,
#: pictogram marks, door swings, shutters, vehicles, utility marks and site
#: marks are drawn geometry, never font glyphs". A glyph outside the ASCII
#: repertoire is precisely the one a face may not carry, and a mark that renders
#: as a blank box is worse than no mark -- it looks like a defect in the data.
#: Two figures: the square's side, and the clear space before the dimensions.
_ROOM_MARK_SIDE: Final = Decimal(7)
_ROOM_MARK_GAP: Final = Decimal(4)
_ROOM_MARK_DASH: Final = "1.6 1.4"

#: The mark before the corridor door's dimension on the rich card. Short for
#: "door", kept off the ROOM_DIM run so it never reaches the register comparison.
_DOOR_MARK: Final = "Dr "
#: How much of its own slot one watermark icon fills. The remainder is the air
#: between stacked icons, which is what keeps two of them reading as two
#: machines rather than one tall one.
_WATERMARK_FILL: Final = Decimal("0.86")


@dataclass(frozen=True, slots=True)
class CardStyle:
    """Colours the card needs that are not per-zone-class."""

    ink: str
    ink_soft: str
    ink_muted: str
    tag_fill: str
    tag_stroke: str
    tag_text: str
    badge_fill: str
    badge_text: str
    footer_fill: str
    shadow: str
    paper: str
    sans: str
    serif: str


@dataclass(frozen=True, slots=True)
class CardPainter:
    """Draws one room card, watermark included."""

    sizer: CellSizer
    metrics: FontMetrics
    formatter: DimFormatter
    icons: RecipeBook
    pressure_icons: RecipeBook
    fills: tuple[tuple[str, str], ...]
    strokes: tuple[tuple[str, str], ...]
    icon_colours: tuple[tuple[str, str], ...]
    pressure_recipe: tuple[tuple[str, str], ...]
    pressure_abbr: tuple[tuple[str, str], ...]
    sizes: tuple[tuple[str, Decimal], ...]
    watermark_ratio: Decimal
    watermark_opacity: Decimal
    watermark_aspect: Decimal
    radius: Decimal
    shadow_offset: Decimal
    shadow_opacity: Decimal
    zone_tracking: Decimal
    unstated_label: str
    unstated_icon: str
    show_dedication: bool
    detail_level: str
    style: CardStyle

    @classmethod
    def from_config(
        cls,
        config: ResolvedConfig,
        sizer: CellSizer,
        metrics: FontMetrics,
        formatter: DimFormatter,
        style: CardStyle,
    ) -> CardPainter:
        def pairs(path: str) -> tuple[tuple[str, str], ...]:
            return tuple(sorted((str(k), str(v)) for k, v in config.mapping(path).items()))

        return cls(
            sizer=sizer,
            metrics=metrics,
            formatter=formatter,
            icons=RecipeBook.from_config(config, "icons.recipes", "icons.fallback_recipe"),
            pressure_icons=RecipeBook.from_config(config, "icons.recipes", "icons.fallback_recipe"),
            fills=pairs("card.zone_class_fill"),
            strokes=pairs("card.zone_class_stroke"),
            icon_colours=pairs("icons.colours"),
            pressure_recipe=pairs("card.pressure_icons"),
            pressure_abbr=pairs("vocab.pressure_abbr"),
            sizes=tuple(
                sorted(
                    (str(k), config.decimal(f"card.text.{k}")) for k in config.mapping("card.text")
                )
            ),
            watermark_ratio=config.decimal("card.watermark.footprint_ratio"),
            watermark_opacity=config.decimal("card.watermark.opacity"),
            watermark_aspect=config.decimal("card.watermark.max_aspect"),
            radius=config.decimal("card.corner_radius_units"),
            shadow_offset=config.decimal("card.shadow_offset_units"),
            shadow_opacity=config.decimal("card.shadow_opacity"),
            zone_tracking=config.decimal("card.zone_letter_spacing"),
            unstated_label=config.text("card.pressure_unstated_label"),
            unstated_icon=config.text("card.pressure_unstated_icon"),
            show_dedication=config.flag("card.show_dedication_chip"),
            detail_level=config.text("card.detail_level"),
            style=style,
        )

    # ------------------------------------------------------------------ public

    def paint(
        self,
        canvas: Canvas,
        room: Room,
        box: Rect,
        item_dims: Mapping[str, str],
        band: Rect | None = None,
        *,
        exceptional_height: bool = False,
        relocated: bool = False,
    ) -> None:
        """Draw one card: shadow and shell, watermark, then every field above it.

        The bands come from the sizer, which is the same call that reserved this
        card's footprint in the row. Nothing below re-derives a position, and
        ``item_dims`` is the map layout measured against.

        Under the four-field spec card the equipment block, the pressure regime,
        the watermark and the product chip are withheld -- they live in the
        registers -- so the card takes the shorter path and the flow overlay is
        what the drawing is read for.

        The two readings no longer share a footprint, and that is deliberate.
        §16 governs Output File 3, which is the spec card, and §16a requires its
        rectangle to be the room's own dimensions through the one global
        transform -- so ``box`` is drawn exactly as given and the room is true to
        scale. The rich card is SPEC-v1's presentation, carries an equipment
        block §16 withholds to the registers, and is not a §16 view; it draws
        into ``band``, the space the row actually reserved, because a block of
        forty items cannot be laid out in a three-metre room and §13a forbids
        cutting it. The same scoping `G27_CARD_CONTENT_RESTRICTION` already uses.
        """
        if self.detail_level == _SPEC:
            self._paint_spec(canvas, room, box, exceptional_height, relocated)
            return

        box = band if band is not None else box
        bands = self.sizer.bands(room, box.width, item_dims)
        footer = self._footer_box(box)

        self._shell(canvas, room, box)
        self._watermark(
            canvas,
            room,
            self._body(box, bands, footer),
            tuple(item.sid for item in bands.items) if bands.items else None,
        )
        self._critical_zone(
            canvas, room, self._body(box, bands, footer).inset(Units(_CRITICAL_INSET))
        )
        self._sizing_method(canvas, room, self._footer_box(box))
        self._identity(canvas, room, box, bands)
        self._zone(canvas, room, box, bands)
        self._name(canvas, room, box, bands)
        self._dedication(canvas, room, box, bands)
        self._rule(canvas, room, box, bands)
        self._equipment(canvas, room, box, bands, footer=footer)
        self._door(canvas, room, box, bands)
        self._footer(canvas, room, footer)

    def _critical_zone(self, canvas: Canvas, room: Room, zone: Rect) -> None:
        """The local critical zone, bounded and labelled inside its background.

        §16e(c): a local Critical Processing Zone is "a distinct bounded overlay
        carrying its own label", and explicitly "never by recolouring the whole
        room to the critical grade". A room whose background is Grade B and
        which holds a Grade A zone under an isolator is a Grade B room; its
        envelope, corridor compatibility, pressure relationships and entry
        controls are all Grade B, and a card painted Grade A throughout asserts
        four things that are not true.

        Drawn as an inset dashed band in the critical grade's own colour rather
        than as a filled block: the room's fields have to stay readable through
        it, and a bounded outline says "a zone inside this room" where a fill
        would say "this room".
        """
        critical = self.critical_of(room)
        if critical is None or zone.height.value <= 0 or zone.width.value <= 0:
            return
        canvas.rect(
            "CRITICAL_ZONE",
            zone,
            layer="CRITICAL",
            fill="none",
            stroke=self._stroke(critical),
            stroke_width=Decimal("1.4"),
            dash=_CRITICAL_DASH,
            radius=Decimal(2),
            owner_id=room.room_id,
        )


    def _sizing_method(self, canvas: Canvas, room: Room, footer: Rect) -> None:
        """A mark where the room was *not* sized by what has to fit in it.

        §16e(e). Only where the method is not equipment-derived, because that is
        the ordinary case and marking every card would make the mark mean
        nothing. It sits at the right of the footer band, beside the dimensions
        it qualifies -- a reader who has just read a number is the reader who
        needs to know how it was arrived at.
        """
        if room.sizing_method is SizingMethod.EQUIPMENT:
            return
        text = f"{room.sizing_method.value}-DERIVED SIZE"
        size = self.size("zone_size")
        advance = self.metrics.advance(text, size, bold=True)
        canvas.text(
            "SIZING_METHOD",
            Point(footer.right - self.sizer.pad, footer.bottom - Units(_SIZING_LIFT)),
            text,
            layer="CARD_TEXT",
            size=size,
            fill=self.style.ink_muted,
            family=self.style.sans,
            weight="bold",
            anchor="end",
            advance=advance,
            owner_id=room.room_id,
        )

    @staticmethod
    def _vertical(room: Room) -> str:
        """§16e(f)'s compact annotation: clear height, and the plenum above it.

        "the room's vertical data as a compact annotation giving Room Clear
        Height and, where a technical zone sits above the room, its depth".

        The technical zone is named only where one is resolved, which is what
        "where a technical zone sits above the room" asks for -- a card reading
        `+0.00 m TECH` above a room with no plenum would be stating an absence
        as a measurement. An unresolved clear height prints nothing at all
        rather than zero: zero is not a height any room has, and a card is not
        the place to discover that a derive step did not run.
        """
        if room.clear_height.value <= 0:
            return ""
        text = f"H {room.clear_height}"
        if room.technical_zone.value > 0:
            text = f"{text}  +{room.technical_zone} TECH"
        return text

    def size(self, key: str) -> Decimal:
        return dict(self.sizes)[key]

    # -------------------------------------------------------------- spec card

    def name_lines(self, room: Room, box: Rect) -> tuple[str, ...]:
        """The room name, wrapped to the card and bounded to the lines it has.

        Shared with §16e's annotation lane, which has to relocate exactly the
        content the card would have drawn -- a callout that wrapped its name
        differently would be a second answer to the same question.
        """
        size = self.size("dims_size")
        avail = box.width - Units(_SPEC_TEXT_INSET) * 2
        room_for_name = max(1, int(box.height.value / _line_box(size).value) - _SPEC_FIXED_LINES)
        return tuple(self.metrics.wrap(room.name, size, avail.value)[:room_for_name])

    def spec_layout(
        self, box: Rect, rows: Sequence[tuple[str, bool, str, bool, bool]], names: int
    ) -> tuple[tuple[Rect, str, bool, str, bool], ...]:
        """Where every spec-card row lands, and the text it will carry there.

        One computation, two readers: `_paint_spec` draws from it, and §16e's
        annotation lane asks it whether a room's band would cover a machine.
        They were two -- the lane estimated a band from a row count while the
        card drew from measured type -- and the two disagreed on 158 rooms,
        which is the whole of §16i's remaining occlusion. A band the lane
        measures and the card does not draw is not the band.

        The rectangle is the glyph's own, not the row's: centred on the card,
        as wide as the text after shortening, and one line deep. A row band
        spanning the card would report a collision wherever a machine passed
        under the card's margin, which is most of them.
        """
        size = self.size("dims_size")
        line = _line_box(size)
        avail = box.width - Units(_SPEC_TEXT_INSET) * 2
        header = 1 + names
        # Both bands sit inside the chrome line, which is the bound G19 holds
        # every card's type to. Flush to the card edge escaped it by 3.8 units
        # on the first row of every card.
        inset = Units(CHROME_INSET)
        banded = line * Decimal(len(rows)) + inset * Decimal(2) < box.height
        foot = box.bottom - inset - line * Decimal(len(rows) - header)
        centred = box.y + (box.height - line * Decimal(len(rows))) / Decimal(2)

        out: list[tuple[Rect, str, bool, str, bool]] = []
        for index, (text, bold, role, verbatim, shorten) in enumerate(rows):
            if not banded:
                top = centred + line * Decimal(index)
            elif index < header:
                top = box.y + inset + line * Decimal(index)
            else:
                top = foot + line * Decimal(index - header)
            shown = self.metrics.truncate(text, size, avail.value, bold=bold) if shorten else text
            if not shown:
                continue
            width = Units(self.metrics.advance(shown, size, bold=bold))
            out.append(
                (
                    Rect(box.centre.x - width / Decimal(2), top, width, line),
                    shown,
                    bold,
                    role,
                    verbatim,
                )
            )
        return tuple(out)

    def spec_rows(
        self, room: Room, name_lines: Sequence[str], exceptional_height: bool = False
    ) -> list[tuple[str, bool, str, bool, bool]]:
        """Every line the four-field card owes, in the order it draws them.

        Separated from the drawing so §16e's annotation lane can ask a room
        what its band says without the card having to draw it first. A
        relocated band and the band it replaces have to carry the same
        content, and the only way to be sure of that is for there to be one
        place that decides what the content is.
        """
        # (text, bold, role, verbatim, may-shorten). The dimension is ROOM_DIM so
        # G17 finds it, verbatim so `m` is not upper-cased into mega-`M`; the Zone
        # Class carries its own role so G29 can confirm it is stated as text and
        # not by fill colour alone.
        rows: list[tuple[str, bool, str, bool, bool]] = [
            (room.room_id, True, "CARD_TEXT", False, True),
            *[(text, False, "CARD_TEXT", False, True) for text in name_lines],
            (self.formatter.render(room.dims), False, "ROOM_DIM", True, False),
            (self.background_of(room).label, True, "ZONE_CLASS_TEXT", False, True),
        ]
        # §16e(c): the local zone gets its own line *and* its own boundary. A
        # room reading "GRADE B / LOCAL GRADE A" as two plain lines would say
        # the right words while still leaving a reader to guess whether the
        # second describes the room or something inside it.
        critical = self.critical_of(room)
        if critical is not None:
            rows.append((f"LOCAL {critical.label}", True, "CRITICAL_ZONE_LABEL", False, True))
        # §16e(e): only where the room was *not* sized by what has to fit in it.
        # On the four-field card it is a line rather than a corner mark, because
        # the card has no corner to spare and a line is what the card is made of.
        if room.sizing_method is not SizingMethod.EQUIPMENT:
            rows.append(
                (f"{room.sizing_method.value}-DERIVED SIZE", False, "SIZING_METHOD", False, True)
            )
        # §16e(f): the room's vertical data. The dimensions line above states two
        # axes of a three-axis object, and a reader checking whether a 4.2 m
        # lyophiliser fits reads the wrong number without this one. Verbatim, so
        # the house capitals do not turn `2.70 m` into megametres.
        vertical = self._vertical(room)
        if vertical:
            # §16e(f) also asks for "a distinct registered marker on any room
            # whose clear height differs from the prevailing height of its row".
            # A caret rather than a word: the height it marks is on the same
            # line, so the mark has only to say "look at this one", and a second
            # line of prose on a card this size would cost the room name a wrap.
            rows.append(
                (f"{_HEIGHT_MARK} {vertical}" if exceptional_height else vertical,
                 False,
                 "HEIGHT_EXCEPTION" if exceptional_height else "ROOM_HEIGHT",
                 True,
                 False)
            )
        return rows

    def _paint_spec(
        self,
        canvas: Canvas,
        room: Room,
        box: Rect,
        exceptional_height: bool = False,
        relocated: bool = False,
    ) -> None:
        """The four-field card: Room number, name, dimensions and Zone Class.

        Every line is centred in the card and fitted to its width; the block is
        centred in the card's height. The room name is the only field that wraps,
        and it is bounded to the lines the card has room for after the fixed three
        -- the card is tall enough that a real name never reaches the bound, but a
        pathological one is cut to fit rather than run out through the border the
        containment gate measures. Dimensions are the formatter's, the same string
        the Room Register carries, so the drawing and File 1 cannot disagree.
        """
        self._shell(canvas, room, box)

        # Sized off the dimensions line, which alone may not be shortened: G17
        # compares it to the Room Register character for character, so a truncated
        # `8.5 x 6.3 m` would fail the gate. At this size it fits the narrowest
        # card the floor allows, and the other lines shorten to it if they must.
        size = self.size("dims_size")
        line = _line_box(size)
        name_lines = self.name_lines(room, box)

        rows = self.spec_rows(room, name_lines, exceptional_height)
        critical = self.critical_of(room)
        # §16e: where the band would cover a machine, its content goes to a
        # leader callout in the annotation lane -- all of it.
        #
        # The identity was kept here at first, on the reasoning that a leader
        # whose far end cannot be named is one a reader has to follow to find
        # out what it is for. That was an addition of mine and not the clause's,
        # and it was the whole of the remaining failure: 230 occlusions, every
        # one of them a room id sitting on a machine, because a room too full
        # for its band is too full for one line of it as well. §16d does not
        # grade the offence by how short the text is.
        #
        # So the card carries its fill, its border and its equipment, and the
        # callout carries its name. The room is identified by the leader, which
        # is what §16e intends by relocating a band rather than trimming one.
        if relocated:
            rows = []
        # §16e(a) and (b) put the identity in "a reserved header band" and the
        # dimensions and classification in "a reserved footer band drawn over
        # any underlying fill" -- bands at the two edges, not one block centred
        # in the card. That is the whole reason for this, and it is worth being
        # exact about what it does not do.
        #
        # It was changed on the theory that banding would stop the card's text
        # covering the equipment bodies. Measured, occlusions went *up*: 290 to
        # 482 on the supplied facility, because equipment packs from the room's
        # top-left and a header band lands squarely on the first shelf. No
        # arrangement of text inside the card avoids this, and §16a says why in
        # as many words -- an annotation band "does not reduce the drawing area
        # available to equipment", so the band cannot be given room the machines
        # would otherwise have. §16e's answer is the only one: relocate the band
        # content to a leader callout in the annotation lane. That lane is not
        # built, and until it is the occlusion is measured and reported rather
        # than claimed to be solved.
        #
        # The header takes the identity and the name; everything else is footer.
        # Where the two together need more than the card has they meet, and the
        # card falls back to one centred block, which is a full card rather than
        # a defect.
        placed = self.spec_layout(box, rows, len(name_lines))
        for rect, shown, bold, role, verbatim in placed:
            canvas.text(
                role,
                Point(box.centre.x, _baseline(rect.y, size, line)),
                shown,
                layer="CARD_TEXT",
                size=size,
                fill=self.style.ink,
                family=self.style.sans,
                weight="bold" if bold else "normal",
                anchor="middle",
                advance=rect.width.value,
                owner_id=room.room_id,
                verbatim=verbatim,
            )

        # The critical-zone boundary belongs to the room and not to its band, so
        # it stays on the card when the band is relocated -- §16e(c) calls it "a
        # distinct bounded overlay", and a boundary drawn in a lane would be a
        # boundary around nothing. Its label travels with the band.
        #
        # Which is what this said while `and rows` quietly dropped it: a
        # relocated card drew no boundary at all, and the comment above claimed
        # the opposite. The overlay is positioned from the card when the band
        # that used to anchor it has gone.
        if critical is not None:
            last = placed[-1][0].y if placed else box.bottom - Units(CHROME_INSET) - line
            self._critical_zone(
                canvas,
                room,
                Rect(
                    box.x + Units(_SPEC_TEXT_INSET),
                    last,
                    box.width - Units(_SPEC_TEXT_INSET) * 2,
                    line,
                ),
            )

    # ------------------------------------------------------------------ regions

    def _footer_box(self, box: Rect) -> Rect:
        """The tinted band at the foot of the card, pinned to its bottom edge."""
        inset = Units(CHROME_INSET)
        return Rect(
            box.x + inset,
            box.bottom - inset - self.sizer.footer,
            box.width - inset * 2,
            self.sizer.footer,
        )

    def _body(self, box: Rect, bands: CardBands, footer: Rect) -> Rect:
        """The band the watermark has: below the rule, above the footer band.

        Centring the icon set on the whole card puts it under the room tag and
        the Zone Class badge -- the two elements a reader looks at first -- and
        under the dimensions line, which is a gate subject. The equipment block
        is where an equipment pictogram belongs anyway, and where a uniform-height
        card's slack collects, so it is also the largest clear space available.
        """
        top = box.y + bands.rule_y
        return Rect(box.x, top, box.width, footer.y - top)

    # ----------------------------------------------------------------- private

    @staticmethod
    def background_of(room: Room) -> ZoneClass:
        """The grade the room *is*, which is not always the grade it contains.

        §8a keeps two classifications apart and says why: a room whose
        background is Grade B may hold a local Grade A zone under an isolator or
        a laminar-flow booth, and painting the whole card Grade A states
        something about the room that is not true -- that its envelope, its
        corridor compatibility, its pressure relationships and its entry
        controls are all Grade A. They are not.

        `background_class` is absent on a model built before the distinction
        existed, and there the two were the same thing.
        """
        return room.background_class if room.background_class is not None else room.zone_class

    @staticmethod
    def critical_of(room: Room) -> ZoneClass | None:
        """The local critical zone, when the room holds one distinct from its background."""
        if room.background_class is None or room.background_class == room.zone_class:
            return None
        return room.zone_class

    def _fill(self, zone_class: ZoneClass) -> str:
        return dict(self.fills)[zone_class.name]

    def _stroke(self, zone_class: ZoneClass) -> str:
        return dict(self.strokes)[zone_class.name]

    def _shell(self, canvas: Canvas, room: Room, box: Rect) -> None:
        """Drop shadow, fill and border, the last two keyed to the Zone Class.

        §7f asks for a drop shadow on every card with one fixed corner radius
        applied uniformly. The shadow goes on its own layer beneath the card
        fill, so it can never fall across a field the legibility gate measures.
        """
        if self.shadow_offset > 0:
            offset = Units(self.shadow_offset)
            canvas.rect(
                "CARD_SHADOW",
                Rect(box.x + offset, box.y + offset, box.width, box.height),
                layer="CARD_SHADOW",
                fill=self.style.shadow,
                stroke="none",
                radius=self.radius,
                opacity=self.shadow_opacity,
                owner_id=room.room_id,
            )
        canvas.rect(
            "CARD_FILL",
            box,
            layer="CARD_FILL",
            fill=self._fill(self.background_of(room)),
            stroke=self._stroke(self.background_of(room)),
            stroke_width=Decimal("1.6"),
            radius=self.radius,
            owner_id=room.room_id,
        )
        canvas.rect(
            "CARD_CHROME",
            box.inset(Units(CHROME_INSET)),
            layer="CARD_CHROME",
            fill="none",
            stroke=self._stroke(self.background_of(room)),
            stroke_width=Decimal("0.7"),
            radius=max(Decimal(0), self.radius - CHROME_INSET),
            opacity=Decimal("0.55"),
            owner_id=room.room_id,
        )

    def _watermark(
        self, canvas: Canvas, room: Room, box: Rect, shown: tuple[str, ...] | None = None
    ) -> None:
        """One pictogram per equipment item, behind everything.

        The count equals the detail block's line count, so a reader can map an
        icon to the line above it. A room with no equipment carries none.

        ``shown`` is the source ids the detail block actually printed. It exists
        because that block now prints one line per *machine* rather than one per
        register row, and a shared room holds one row per product: two products
        listing one machine used to draw two identical lines and two identical
        glyphs. Deriving the glyphs from the lines keeps the mapping true rather
        than merely claimed -- the claim had no test, and `icons_for` builds its
        list from records, which is the count that stopped matching.

        ``None`` means the card is in `schedule` mode, where there is no detail
        block on the card and one glyph per row is the right reading.
        """
        printed = None if shown is None else set(shown)
        icons = room.icons if printed is None else tuple(i for i in room.icons if i.sid in printed)
        if not icons or box.height.value <= 0:
            return
        area = Rect(
            box.x + box.width * (Decimal(1) - self.watermark_ratio) / 2,
            box.y + box.height * (Decimal(1) - self.watermark_ratio) / 2,
            box.width * self.watermark_ratio,
            box.height * self.watermark_ratio,
        )

        colours = dict(self.icon_colours)
        drawn = 0
        for slot, icon in zip(
            stacked(area, len(icons), _WATERMARK_FILL, self.watermark_aspect),
            icons,
            strict=True,
        ):
            parts = self.icons.build(icon.recipe_id, slot)
            drawn += len(parts)
            for part in parts:
                self._primitive(
                    canvas,
                    part,
                    layer="WATERMARK",
                    role="WATERMARK_ICON",
                    default_fill=colours.get(icon.recipe_id, self.style.ink_muted),
                    opacity=self.watermark_opacity,
                    owner_id=room.room_id,
                )
        # One entry for the group as a whole. The coverage gate counts groups and
        # checks each was built from more than one primitive, which it cannot do
        # from the individual shapes -- a hundred lone rectangles would look
        # like a hundred healthy watermarks.
        canvas.record(
            LedgerEntry(
                "WATERMARK",
                area,
                LAYER["WATERMARK"],
                canvas.ordinal,
                None,
                self.watermark_opacity,
                None,
                drawn,
                room.room_id,
                canvas.sheet_id,
            )
        )

    def _primitive(
        self,
        canvas: Canvas,
        part: Primitive,
        *,
        layer: str,
        role: str,
        default_fill: str,
        opacity: Decimal | None,
        owner_id: str,
    ) -> None:
        emit(
            canvas,
            part,
            layer=layer,
            role=role,
            primary=default_fill,
            palette={"paper": self.style.paper, "ink": self.style.ink},
            opacity=opacity,
            owner_id=owner_id,
        )

    # --------------------------------------------------------------- the bands

    def _identity(self, canvas: Canvas, room: Room, box: Rect, bands: CardBands) -> None:
        """Room Number left, Zone Class right, both as pills, both in full."""
        tag_size, badge_size = self.size("tag_size"), self.size("badge_size")
        # The badge states the grade the room *is*. What it *contains* is stated
        # by the critical-zone overlay, and conflating the two into one word is
        # the misstatement §8a exists to prevent.
        badge_text = self.background_of(room).label
        badge_w = self.sizer.pill_width(badge_text, badge_size)

        self._pill(
            canvas,
            room.room_id,
            Rect(
                box.x + self.sizer.pad,
                box.y + bands.tag_top,
                self.sizer.pill_width(room.room_id, tag_size),
                self.sizer.pill_height(tag_size),
            ),
            role="ROOM_TAG",
            size=tag_size,
            fill=self.style.tag_fill,
            stroke=self.style.tag_stroke,
            text_colour=self.style.tag_text,
            owner_id=room.room_id,
        )
        self._pill(
            canvas,
            badge_text,
            Rect(
                box.right - self.sizer.pad - badge_w,
                box.y + bands.badge_top,
                badge_w,
                self.sizer.pill_height(badge_size),
            ),
            role="ZONE_BADGE",
            size=badge_size,
            fill=self.style.badge_fill,
            stroke=self._stroke(self.background_of(room)),
            text_colour=self.style.badge_text,
            owner_id=room.room_id,
        )

    def _pill(
        self,
        canvas: Canvas,
        text: str,
        box: Rect,
        *,
        role: str,
        size: Decimal,
        fill: str,
        stroke: str,
        text_colour: str,
        owner_id: str,
    ) -> None:
        canvas.rect(
            role,
            box,
            layer="CARD_TEXT",
            fill=fill,
            stroke=stroke,
            stroke_width=Decimal(1),
            radius=box.height.value / Decimal(2),
            owner_id=owner_id,
        )
        canvas.text(
            f"{role}_TEXT",
            Point(box.centre.x, _baseline(box.y, size, box.height)),
            text,
            layer="CARD_TEXT",
            size=size,
            fill=text_colour,
            family=self.style.sans,
            weight="bold",
            anchor="middle",
            advance=self.metrics.advance(text, size, bold=True),
            owner_id=owner_id,
        )

    def _zone(self, canvas: Canvas, room: Room, box: Rect, bands: CardBands) -> None:
        """The zone name in spaced capitals, in full, wrapped if it must be."""
        size = self.size("zone_size")
        band = self.sizer.line_box(size)
        for index, line in enumerate(bands.zone_lines):
            canvas.text(
                "ZONE_LABEL",
                Point(
                    box.x + self.sizer.pad,
                    _baseline(box.y + bands.zone_top + band * index, size, band),
                ),
                line,
                layer="CARD_TEXT",
                size=size,
                fill=self.style.ink_muted,
                family=self.style.sans,
                weight="bold",
                letter_spacing=self.zone_tracking,
                advance=self.metrics.advance(
                    line, size, bold=True, letter_spacing=self.zone_tracking
                ),
                owner_id=room.room_id,
            )

    def _name(self, canvas: Canvas, room: Room, box: Rect, bands: CardBands) -> None:
        """The full name, set in the serif face, wrapped over as many lines as it needs."""
        size = self.size("name_size")
        band = self.sizer.line_box(size)
        for index, line in enumerate(bands.name_lines):
            canvas.text(
                "ROOM_NAME",
                Point(
                    box.x + self.sizer.pad,
                    _baseline(box.y + bands.name_top + band * index, size, band),
                ),
                line,
                layer="CARD_TEXT",
                size=size,
                fill=self.style.ink,
                family=self.style.serif,
                weight="bold",
                advance=self.metrics.advance(line, size, bold=True),
                owner_id=room.room_id,
            )

    def _dedication(self, canvas: Canvas, room: Room, box: Rect, bands: CardBands) -> None:
        """Which product this room is dedicated to, where it is dedicated to one."""
        if not self.show_dedication:
            return
        size = self.size("equipment_size")
        band = self.sizer.line_box(size)
        for index, line in enumerate(bands.dedication_lines):
            canvas.text(
                "ROOM_DEDICATION",
                Point(
                    box.x + self.sizer.pad,
                    _baseline(box.y + bands.dedication_top + band * index, size, band),
                ),
                line,
                layer="CARD_TEXT",
                size=size,
                fill=self.style.ink_soft,
                family=self.style.sans,
                advance=self.metrics.advance(line, size),
                owner_id=room.room_id,
            )

    def _rule(self, canvas: Canvas, room: Room, box: Rect, bands: CardBands) -> None:
        """Hairline between what the room *is* and what is *in* it."""
        y = (box.y + bands.rule_y).value
        left, right = (box.x + self.sizer.pad).value, (box.right - self.sizer.pad).value
        canvas.path(
            "CARD_RULE",
            f"M{left},{y} L{right},{y}",
            Rect(
                box.x + self.sizer.pad,
                box.y + bands.rule_y,
                box.width - self.sizer.pad * 2,
                Units(Decimal(0)),
            ),
            layer="CARD_CHROME",
            stroke=self.style.ink_soft,
            stroke_width=Decimal("0.8"),
            fill="none",
            opacity=Decimal("0.45"),
            owner_id=room.room_id,
        )

    def _equipment(
        self,
        canvas: Canvas,
        room: Room,
        box: Rect,
        bands: CardBands,
        *,
        footer: Rect,
    ) -> None:
        """One entry per Equipment Register item, and nothing is cut.

        No cap, no "+N more", and -- under the detail-block gate's reading of
        the conflict §13a opens -- no ellipsis either: the model-and-name run
        wraps over as many lines as it needs and a detail line beneath carries
        the register's own dimensions. The longest label this matrix produces is
        159 characters, and the old thirty-character cut left four rooms whose
        two equipment lines were identical.

        The lines come from the sizer, which is the call that reserved the space
        for them. Overrunning the footer band is therefore impossible rather
        than merely unlikely, and if it ever happens it is a defect in that
        agreement and says so.
        """
        size = self.size("equipment_size")
        band = self.sizer.line_height
        left = box.x + self.sizer.pad
        indent = left + self.sizer.item_indent
        cursor = box.y + bands.items_top

        for index, line in enumerate(bands.summary):
            self._item_line(
                canvas,
                ITEM_MARK + line if index == 0 else line,
                Point(left if index == 0 else indent, _baseline(cursor, size, band)),
                role="EQUIPMENT_SUMMARY",
                fill=self.style.ink_soft,
                size=size,
                owner_id=room.room_id,
            )
            cursor = cursor + band

        for item in bands.items:
            for index, line in enumerate(item.name):
                text = ITEM_MARK + line if index == 0 else line
                self._item_line(
                    canvas,
                    text,
                    Point(left if index == 0 else indent, _baseline(cursor, size, band)),
                    role="EQUIPMENT_LINE",
                    fill=self.style.ink,
                    size=size,
                    owner_id=room.room_id,
                )
                cursor = cursor + band
            for line in item.detail:
                self._item_line(
                    canvas,
                    line,
                    Point(indent, _baseline(cursor, size, band)),
                    role="EQUIPMENT_DIM",
                    fill=self.style.ink_soft,
                    size=size,
                    owner_id=room.room_id,
                    verbatim=True,
                )
                cursor = cursor + band

        if cursor.value > (footer.y + EPSILON).value:
            raise RenderError(
                "E-RND-007",
                f"Room {room.room_id}'s equipment block overran the space reserved for it.",
                remediation="Layout and the renderer must call CellSizer.item_lines with the "
                "same item dimensions; a difference here means one of them measured "
                "something the other did not draw.",
                context={
                    "room_id": room.room_id,
                    "block_bottom": str(cursor.value),
                    "footer_top": str(footer.y.value),
                },
            )

    def _item_line(
        self,
        canvas: Canvas,
        text: str,
        at: Point,
        *,
        role: str,
        fill: str,
        size: Decimal,
        owner_id: str,
        verbatim: bool = False,
    ) -> None:
        canvas.text(
            role,
            at,
            text,
            layer="CARD_TEXT",
            size=size,
            fill=fill,
            family=self.style.sans,
            advance=self.metrics.advance(text, size),
            owner_id=owner_id,
            verbatim=verbatim,
        )

    def _door(self, canvas: Canvas, room: Room, box: Rect, bands: CardBands) -> None:
        """The corridor door's dimension, below the equipment it must admit.

        Rich card only: the sizer reserved this line, keyed on the same
        ``card.detail_level == "rich"`` this painter runs under. The spec card
        reserves nothing and leaves the door to the Room Register, so a room
        whose sizer gave it no line draws nothing here. The ``Dr`` mark is its
        own run, not a prefix inside the value, so the dimension reads the same
        as the register cell it reproduces -- both are ``self.formatter`` on
        ``room.door``, one source, no second path to drift.
        """
        if room.door is None or not self.sizer.door_on_card:
            return
        size = self.size("equipment_size")
        left = box.x + self.sizer.pad
        baseline = _baseline(box.y + bands.door_top, size, self.sizer.line_height)
        canvas.text(
            "DOOR_DIM_MARK",
            Point(left, baseline),
            _DOOR_MARK.rstrip(),
            layer="CARD_TEXT",
            size=size,
            fill=self.style.ink_soft,
            family=self.style.sans,
            advance=self.metrics.advance(_DOOR_MARK.rstrip(), size),
            owner_id=room.room_id,
        )
        text = self.formatter.render(room.door)
        canvas.text(
            "DOOR_DIM",
            Point(left + Units(self.metrics.advance(_DOOR_MARK, size)), baseline),
            text,
            layer="CARD_TEXT",
            size=size,
            fill=self.style.ink,
            family=self.style.sans,
            advance=self.metrics.advance(text, size),
            owner_id=room.room_id,
            verbatim=True,
        )

    def _footer(self, canvas: Canvas, room: Room, box: Rect) -> None:
        """Room Dimensions left, pressure regime right, on one shared baseline."""
        canvas.rect(
            "CARD_FOOTER",
            box,
            layer="CARD_CHROME",
            fill=self.style.footer_fill,
            stroke="none",
            radius=Decimal(3),
            opacity=Decimal("0.72"),
            owner_id=room.room_id,
        )
        pad = Units(Decimal(7))
        size = self.size("dims_size")
        baseline = _baseline(box.y, size, box.height)

        # The footprint mark is its own run rather than a prefix on the value.
        # G17 compares ROOM_DIM against the Room Register character for
        # character; a decorative glyph inside that string would make the gate
        # either fail or -- worse -- have to learn to strip decoration.
        mark = _ROOM_MARK_SIDE + _ROOM_MARK_GAP
        canvas.rect(
            "ROOM_DIM_MARK",
            Rect(
                box.x + pad,
                baseline - Units(_ROOM_MARK_SIDE),
                Units(_ROOM_MARK_SIDE),
                Units(_ROOM_MARK_SIDE),
            ),
            layer="CARD_TEXT",
            fill="none",
            stroke=self.style.ink_soft,
            stroke_width=Decimal("0.9"),
            dash=_ROOM_MARK_DASH,
            owner_id=room.room_id,
        )
        text = self.formatter.render(room.dims)
        canvas.text(
            "ROOM_DIM",
            Point(box.x + pad + Units(mark), baseline),
            text,
            layer="CARD_TEXT",
            size=size,
            fill=self.style.ink,
            family=self.style.sans,
            weight="bold",
            advance=self.metrics.advance(text, size, bold=True),
            owner_id=room.room_id,
            # `2.5 x 1.5 m` in capitals reads `2.5 X 1.5 M`, and M is mega.
            # This is also the run G17 compares against the Room Register.
            verbatim=True,
        )
        self._pressure(canvas, room, Point(box.right - pad, baseline))

    def _pressure(self, canvas: Canvas, room: Room, right: Point) -> None:
        """Icon and abbreviated label, both, per the completeness gate.

        §13a asks for the icon alone and the gate requires the icon *and* its
        text label, forbidding either on its own. The gate is followed, since a
        drawing that satisfies a check literally is worth more than one that
        reads marginally cleaner, and the cost is recorded in Appendix A.

        **A room whose input never stated a pressure still carries the field.**
        Thirteen rooms on this matrix have no sourced differential pressure, and
        an empty slot reads as a field the drawing forgot rather than a fact the
        input never supplied. The label says which it is. It is deliberately not
        Ambient: ambient is a positive engineering statement, and defaulting
        silence to it is the substitution the model refuses upstream.
        """
        regime = room.pressure.regime
        recipe = (
            dict(self.pressure_recipe).get(regime.value, "station")
            if regime is not None
            else self.unstated_icon
        )
        label = (
            dict(self.pressure_abbr)[regime.value] if regime is not None else self.unstated_label
        )
        ink = self.style.ink if regime is not None else self.style.ink_muted
        size = self.size("pressure_size")
        text_w = Units(self.metrics.advance(label, size, bold=True))
        glyph = Units(size + Decimal(3))
        x = right.x - text_w - glyph - Units(Decimal(5))
        for part in self.pressure_icons.build(
            recipe,
            Rect(
                x,
                right.y - Units(size * CAP_RATIO) - (glyph - Units(size)) / Decimal(2),
                glyph,
                glyph,
            ),
        ):
            self._primitive(
                canvas,
                part,
                layer="CARD_TEXT",
                role="PRESSURE_ICON",
                default_fill=ink,
                opacity=None,
                owner_id=room.room_id,
            )
        canvas.text(
            "PRESSURE_LABEL",
            right,
            label,
            layer="CARD_TEXT",
            size=size,
            fill=ink,
            family=self.style.sans,
            weight="bold",
            anchor="end",
            advance=self.metrics.advance(label, size, bold=True),
            owner_id=room.room_id,
        )


def pressure_legend_entries(
    abbr: Sequence[tuple[str, str]],
) -> tuple[tuple[str, str], ...]:
    """Regime, abbreviation and full name, for the Legend cross-reference."""
    full = {
        PressureRegime.STRONG_POSITIVE.value: "Strong positive",
        PressureRegime.POSITIVE.value: "Positive",
        PressureRegime.NEUTRAL.value: "Neutral / slight positive",
        PressureRegime.NEGATIVE.value: "Negative",
        PressureRegime.AMBIENT_NA.value: "Ambient / not applicable",
    }
    return tuple((code, f"{label} - {full.get(code, code)}") for code, label in abbr)
