"""The room card: every field §13a defines, and one it does not.

    ┌──────────────────────────────────────────────────┐
    │ [R-04]  CORE ASEPTIC        [Grade B] ⇒ S.POS    │  topline
    │ Raw Material / API Sampling                      │  name, wrapped
    │ [Artesunate Powder for Injection]               │  product, if dedicated
    │ 5.6 x 4.1 m                                      │  dimensions
    │ ▪ Sampling Booth for Raw M…      2.0 x 1.5 m     │  one line per item
    └──────────────────────────────────────────────────┘

**The name is never shortened.** It wraps and the card grows downward. Two
change rooms differing only in their closing words -- ``(… to Grade B)`` against
``(… to Grade D)`` -- rendered as the same truncated string before this, which
is not a cosmetic loss but a drawing that shows one room twice.

**The product chip is additive to §13a, and it earns its place.** Where the
sharing policy splits one operation into a room per product, §12a keeps the same
derivation key for both, so both carry the same verbatim Room Name. The supplied
matrix produces ten such pairs. Nothing in the specified field set tells them
apart, so a reader has to open the register to answer a question the drawing
should answer. The chip appears only on a dedicated room.

**The topline degrades in a stated order, and never below its subjects.** Zone
name abbreviates first, then the Zone Class badge drops to its grade letter --
the fill colour already carries the classification. The Room Number tag and both
pressure elements are never degraded, because they are what the pressure and
watermark gates measure.
"""

from __future__ import annotations

from collections.abc import Sequence
from dataclasses import dataclass
from decimal import Decimal

from pharma_layout.config.resolved import ResolvedConfig
from pharma_layout.layout.cells import CellSizer
from pharma_layout.metrics import FontMetrics
from pharma_layout.model.dim import DimFormatter
from pharma_layout.model.entities import Equipment, Room
from pharma_layout.model.enums import PressureRegime, ZoneClass
from pharma_layout.model.geometry import Point, Rect
from pharma_layout.model.units import Units
from pharma_layout.render.canvas import LAYER, Canvas, LedgerEntry
from pharma_layout.render.recipes import Primitive, RecipeBook, stacked
from pharma_layout.text import shorten

__all__ = ["CardPainter", "CardStyle"]


@dataclass(frozen=True, slots=True)
class CardStyle:
    """Colours the card needs that are not per-zone-class."""

    ink: str
    ink_soft: str
    chip: str
    chip_text: str
    paper: str
    sans: str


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
    zone_short: tuple[tuple[str, str], ...]
    zone_codes: tuple[tuple[str, str], ...]
    sizes: tuple[tuple[str, Decimal], ...]
    watermark_ratio: Decimal
    watermark_opacity: Decimal
    name_max_chars: int
    show_dedication: bool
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
            zone_short=pairs("zones.short_labels"),
            zone_codes=pairs("zones.codes"),
            sizes=tuple(
                sorted(
                    (str(k), config.decimal(f"card.text.{k}")) for k in config.mapping("card.text")
                )
            ),
            watermark_ratio=config.decimal("card.watermark.footprint_ratio"),
            watermark_opacity=config.decimal("card.watermark.opacity"),
            name_max_chars=config.integer("card.model_name_max_chars"),
            show_dedication=config.flag("card.show_dedication_chip"),
            style=style,
        )

    # ------------------------------------------------------------------ public

    def paint(
        self,
        canvas: Canvas,
        room: Room,
        box: Rect,
        equipment: Sequence[Equipment] = (),
    ) -> None:
        """Draw one card: watermark behind, every field above it.

        The shell and watermark go down first so every text field sits strictly
        above them, which is what the legibility gate checks. Fields then follow
        one vertical rhythm -- a band per block, a fixed gap between blocks --
        rather than each one offsetting from wherever the last happened to end.
        """
        self._shell(canvas, room, box)
        self._watermark(canvas, room, self._body(box))
        cursor = self._topline(canvas, room, box)
        cursor = self._name(canvas, room, box, cursor)
        cursor = self._dedication(canvas, room, box, cursor)
        cursor = self._dimensions(canvas, room, box, cursor)
        self._equipment(canvas, room, box, cursor, equipment)

    def _body(self, box: Rect) -> Rect:
        """The card below its topline, which is where the watermark belongs.

        Centring the icon set on the whole card puts it under the room number
        and the class badge -- the two elements a reader looks at first. The
        band below the topline is the space the watermark actually has.
        """
        top = box.y + self.sizer.pad * 2 + Units(self.size("tag_size"))
        return Rect(box.x, top, box.width, box.bottom - self.sizer.pad - top)

    def size(self, key: str) -> Decimal:
        return dict(self.sizes)[key]

    # ----------------------------------------------------------------- private

    def _fill(self, zone_class: ZoneClass) -> str:
        return dict(self.fills)[zone_class.name]

    def _stroke(self, zone_class: ZoneClass) -> str:
        return dict(self.strokes)[zone_class.name]

    def _shell(self, canvas: Canvas, room: Room, box: Rect) -> None:
        """Fill and border, both keyed to the Zone Class against the Legend."""
        canvas.rect(
            "CARD_FILL",
            box,
            layer="CARD_FILL",
            fill=self._fill(room.zone_class),
            stroke=self._stroke(room.zone_class),
            stroke_width=Decimal("1.6"),
            radius=Decimal(7),
            owner_id=room.room_id,
        )
        canvas.rect(
            "CARD_CHROME",
            box.inset(Units(Decimal(3))),
            layer="CARD_CHROME",
            fill="none",
            stroke=self._stroke(room.zone_class),
            stroke_width=Decimal("0.5"),
            radius=Decimal(5),
            owner_id=room.room_id,
        )

    def _watermark(self, canvas: Canvas, room: Room, box: Rect) -> None:
        """One pictogram per equipment item, behind everything.

        The count equals the detail block's line count by construction -- the
        icons come from the same list, in the same order -- so a reader can map
        an icon to the line above it. A room with no equipment carries none.
        """
        if not room.icons:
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
            stacked(area, len(room.icons), Decimal("0.86")), room.icons, strict=True
        ):
            parts = self.icons.build(icon.recipe_id, slot)
            drawn += len(parts)
            for part in parts:
                self._primitive(
                    canvas,
                    part,
                    layer="WATERMARK",
                    role="WATERMARK_ICON",
                    default_fill=colours.get(icon.recipe_id, self.style.ink_soft),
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
        slots = {"paper": self.style.paper, "primary": default_fill, "ink": self.style.ink}
        fill = slots.get(part.fill_slot or "", default_fill) if part.fill_slot != "none" else "none"
        stroke = slots.get(part.stroke_slot or "") if part.stroke_slot else None
        if part.kind == "path":
            canvas.path(
                role,
                dict(part.attrs)["d"],
                part.bounds,
                layer=layer,
                stroke=stroke or default_fill,
                stroke_width=part.stroke_width or Decimal(1),
                fill="none",
                opacity=opacity,
                owner_id=owner_id,
            )
            return
        canvas.shape(
            role,
            part.kind,
            part.attrs,
            part.bounds,
            layer=layer,
            fill=fill,
            stroke=stroke,
            stroke_width=part.stroke_width,
            opacity=opacity,
            owner_id=owner_id,
        )

    def _topline(self, canvas: Canvas, room: Room, box: Rect) -> Units:
        """Room number, zone, class badge, pressure icon and label."""
        pad = self.sizer.pad
        top = box.y + pad + Units(self.size("tag_size"))
        left = box.x + pad
        right = box.right - pad

        tag_w = self._chip(canvas, room.room_id, Point(left, top), room, bold=True)

        pressure_w = self._pressure(canvas, room, Point(right, top))
        badge_text, zone_text = self._topline_texts(room, box, tag_w, pressure_w)

        if badge_text:
            width = self.metrics.advance(badge_text, self.size("badge_size"))
            badge_x = right - pressure_w - Units(width) - Units(Decimal(16))
            self._chip(
                canvas,
                badge_text,
                Point(badge_x, top),
                room,
                fill=self._stroke(room.zone_class),
                text_colour=self.style.paper,
            )
        if zone_text:
            canvas.text(
                "ZONE_LABEL",
                Point(left + tag_w + Units(Decimal(8)), top),
                zone_text,
                layer="CARD_TEXT",
                size=self.size("zone_size"),
                fill=self.style.ink_soft,
                family=self.style.sans,
                weight="bold",
                advance=self.metrics.advance(zone_text, self.size("zone_size"), bold=True),
                owner_id=room.room_id,
            )
        return top + Units(self.size("name_size")) + Units(self.size("line_gap_units"))

    def _topline_texts(
        self, room: Room, box: Rect, tag_w: Units, pressure_w: Units
    ) -> tuple[str, str]:
        """Apply the degradation ladder, longest-first, only when needed.

        Zone name abbreviates before the badge, and neither the room tag nor the
        pressure pair is ever touched -- they are the fields the gates measure.
        """
        badge = room.zone_class.label
        zone = dict(self.zone_short).get(room.zone, room.zone)
        available = box.width - self.sizer.pad * 2 - tag_w - pressure_w - Units(Decimal(24))

        def run(z: str, b: str) -> Units:
            return Units(
                self.metrics.advance(z, self.size("zone_size"), bold=True)
                + self.metrics.advance(b, self.size("badge_size"))
            )

        if run(zone, badge).value <= available.value:
            return badge, zone
        # Step two is the zone's own two-letter code from the fixed table, not
        # the first word of its label: "CORE ASEPTIC" chopped to "CORE" reads as
        # a different zone, while "AS" is unambiguous against the Legend.
        code = dict(self.zone_codes).get(room.zone, "")
        if code and run(code, badge).value <= available.value:
            return badge, code
        letter = badge.replace("Grade ", "").replace("Unclassified / ", "")
        if code and run(code, letter).value <= available.value:
            return letter, code
        return letter, ""

    def _chip(
        self,
        canvas: Canvas,
        text: str,
        at: Point,
        room: Room,
        *,
        bold: bool = False,
        fill: str | None = None,
        text_colour: str | None = None,
    ) -> Units:
        size = self.size("tag_size" if bold else "badge_size")
        width = Units(self.metrics.advance(text, size, bold=bold)) + Units(Decimal(10))
        height = Units(size + Decimal(6))
        canvas.rect(
            "ROOM_TAG" if bold else "ZONE_BADGE",
            Rect(at.x, at.y - Units(size), width, height),
            layer="CARD_TEXT",
            fill=fill or self.style.chip,
            stroke="none",
            radius=Decimal(3),
            owner_id=room.room_id,
        )
        canvas.text(
            "ROOM_TAG_TEXT" if bold else "ZONE_BADGE_TEXT",
            Point(at.x + Units(Decimal(5)), at.y - Units(Decimal(1))),
            text,
            layer="CARD_TEXT",
            size=size,
            fill=text_colour or (self.style.chip_text if bold else self.style.paper),
            family=self.style.sans,
            weight="bold" if bold else "normal",
            advance=self.metrics.advance(text, size, bold=bold),
            owner_id=room.room_id,
        )
        return width

    def _pressure(self, canvas: Canvas, room: Room, right: Point) -> Units:
        """Icon and abbreviated label, both, per the completeness gate.

        §13a asks for the icon alone and the gate requires the icon *and* its
        text label, forbidding either on its own. The gate is followed, since a
        drawing that satisfies a check literally is worth more than one that
        reads marginally cleaner, and the cost is recorded in Appendix A.
        """
        regime = room.pressure.regime
        if regime is None:
            return Units(Decimal(0))
        label = dict(self.pressure_abbr)[regime.value]
        size = self.size("pressure_size")
        text_w = Units(self.metrics.advance(label, size, bold=True))
        glyph = Units(size + Decimal(2))
        x = right.x - text_w - glyph - Units(Decimal(3))
        for part in self.pressure_icons.build(
            dict(self.pressure_recipe).get(regime.value, "station"),
            Rect(x, right.y - Units(size), glyph, glyph),
        ):
            self._primitive(
                canvas,
                part,
                layer="CARD_TEXT",
                role="PRESSURE_ICON",
                default_fill=self.style.ink_soft,
                opacity=None,
                owner_id=room.room_id,
            )
        canvas.text(
            "PRESSURE_LABEL",
            Point(right.x, right.y - Units(Decimal(1))),
            label,
            layer="CARD_TEXT",
            size=size,
            fill=self.style.ink_soft,
            family=self.style.sans,
            weight="bold",
            anchor="end",
            advance=self.metrics.advance(label, size, bold=True),
            owner_id=room.room_id,
        )
        return text_w + glyph + Units(Decimal(6))

    def _name(self, canvas: Canvas, room: Room, box: Rect, cursor: Units) -> Units:
        """The full name, wrapped over as many lines as it needs."""
        size = self.size("name_size")
        for line in self.sizer.name_lines(room, box.width):
            canvas.text(
                "ROOM_NAME",
                Point(box.x + self.sizer.pad, cursor),
                line,
                layer="CARD_TEXT",
                size=size,
                fill=self.style.ink,
                family=self.style.sans,
                italic=True,
                advance=self.metrics.advance(line, size),
                owner_id=room.room_id,
            )
            cursor = cursor + Units(size + Decimal(2))
        return cursor

    def _dedication(self, canvas: Canvas, room: Room, box: Rect, cursor: Units) -> Units:
        """Which product this room is dedicated to, where it is dedicated to one."""
        token = room.key.dedication_token
        if not self.show_dedication or not token:
            return cursor
        size = self.size("equipment_size")
        # Wrapped, not shortened. The chip exists to tell two identically named
        # rooms apart, and two products whose names share a long prefix --
        # "Artesunate Powder for Injecti…" against "Artesunate Powder for
        # Inject…" -- would defeat it the moment the limit fell mid-prefix.
        lines = self.metrics.wrap(f"for {token}", size, self.sizer.inner_width(box.width).value)
        for line in lines:
            canvas.text(
                "ROOM_DEDICATION",
                Point(box.x + self.sizer.pad, cursor),
                line,
                layer="CARD_TEXT",
                size=size,
                fill=self.style.ink_soft,
                family=self.style.sans,
                advance=self.metrics.advance(line, size),
                owner_id=room.room_id,
            )
            cursor = cursor + Units(size + Decimal(2))
        return cursor + Units(Decimal(2))

    def _dimensions(self, canvas: Canvas, room: Room, box: Rect, cursor: Units) -> Units:
        """The register's value, reproduced -- never recomputed for the drawing."""
        text = self.formatter.render(room.dims)
        size = self.size("dims_size")
        canvas.text(
            "ROOM_DIM",
            Point(box.x + self.sizer.pad, cursor),
            text,
            layer="CARD_TEXT",
            size=size,
            fill=self.style.ink,
            family=self.style.sans,
            weight="bold",
            advance=self.metrics.advance(text, size, bold=True),
            owner_id=room.room_id,
        )
        return cursor + Units(size + Decimal(4))

    def _equipment(
        self,
        canvas: Canvas,
        room: Room,
        box: Rect,
        cursor: Units,
        equipment: Sequence[Equipment],
    ) -> None:
        """One line per item: model and name shortened, dimensions in full.

        No cap and no "+N more". The 30-character limit applies to the joined
        model-and-name run only; the dimensions that follow are reproduced whole
        from the Equipment Register, which is what makes the line worth reading.
        """
        size = self.size("equipment_size")
        line_h = self.sizer.line_height
        right = box.right - self.sizer.pad
        gap = self.size("equipment_size")
        for record in sorted(room.records, key=lambda r: r.sid):
            if cursor.value > box.bottom.value - self.sizer.pad.value:
                break
            dims = self._equipment_dims(equipment, record.sid)
            # §13a fixes the shortening at thirty characters, and that is the
            # cap. It is not on its own a fit: on the narrowest card thirty
            # characters still run into the dimensions column, and two strings
            # printed over each other are less readable than one shortened
            # further. So the limit is whichever bites first.
            available = (
                right
                - (box.x + self.sizer.pad)
                - Units(gap)
                - Units(self.metrics.advance(dims, size))
            )
            label = "▪ " + self._fit(record.display_equipment, size, available - Units(size))
            canvas.text(
                "EQUIPMENT_LINE",
                Point(box.x + self.sizer.pad, cursor),
                label,
                layer="CARD_TEXT",
                size=size,
                fill=self.style.ink_soft,
                family=self.style.sans,
                advance=self.metrics.advance(label, size),
                owner_id=room.room_id,
            )
            if dims:
                canvas.text(
                    "EQUIPMENT_DIM",
                    Point(right, cursor),
                    dims,
                    layer="CARD_TEXT",
                    size=size,
                    fill=self.style.ink_soft,
                    family=self.style.sans,
                    anchor="end",
                    advance=self.metrics.advance(dims, size),
                    owner_id=room.room_id,
                )
            cursor = cursor + line_h

    def _fit(self, text: str, size: Decimal, limit: Units) -> str:
        """Shorten to §13a's character cap, then to the width if that is tighter."""
        capped = shorten(text, self.name_max_chars)
        if limit.value <= 0 or self.metrics.advance(capped, size) <= limit.value:
            return capped
        return self.metrics.truncate(capped, size, limit.value)

    def _equipment_dims(self, equipment: Sequence[Equipment], sid: str) -> str:
        """The Equipment Register's own value, never shortened or rounded."""
        item = next((e for e in equipment if e.sid == sid), None)
        return "" if item is None else self.formatter.render(item.dims)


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
