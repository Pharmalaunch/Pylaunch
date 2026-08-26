"""The legend: a bordered box at the foot of the sheet.

§18c puts it below the Bottom Utility Row, spanning the room-grid width, and it
is not decoration. Four things on the drawing are unreadable without it.

**The five Zone Class colours.** The card's fill encodes the classification, so
the key that maps colour to grade is what makes the fill informative rather than
merely pretty.

**The card's own anatomy.** A room card carries five field families in five
bands. Naming them once here means a reader does not have to infer from context
which pill is the room number and which is the classification.

**The pressure-regime icons.** §13a renders pressure as an icon and requires the
icon-to-category mapping be cross-referenced to its full text label here, so the
on-card glyph stays unambiguous on its own.

**The circulation overlay.** Two flow colours, one route convention and a door
symbol, none of which carries its meaning on its face.

**And two statements the spec requires the drawing to make.** That the door
symbol is a generic schematic adjacency convention and not a validated door
schedule (§7c), and that File 1's registers remain authoritative for every value
shown (§13a). A drawing that omits those invites being read as more than it is.

**Sections, not one undifferentiated grid.** The entries divide into four kinds
that answer four different questions, and a reader arrives at the legend with
one of them. Running them together as sixteen keyed swatches makes every lookup
a scan of the whole box.
"""

from __future__ import annotations

from collections.abc import Iterable, Mapping
from dataclasses import dataclass
from decimal import Decimal
from typing import ClassVar, Final

from pharma_layout.config.resolved import ResolvedConfig
from pharma_layout.metrics import FontMetrics
from pharma_layout.model.enums import PressureRegime, ZoneClass
from pharma_layout.model.geometry import Point, Rect
from pharma_layout.model.units import Units
from pharma_layout.render.canvas import Canvas
from pharma_layout.render.recipes import RecipeBook, emit
from pharma_layout.render.zones import ZoneSpine

__all__ = ["DELIVERY_MARK", "Drawn", "LegendPainter", "LegendStyle"]

#: What the corridor-delivery mark says, defined here because the legend is the
#: one place a convention is named. The sheet imports it to draw it, so the mark
#: on the drawing and the mark in the key are the same string and cannot drift.
#: The measurement, not the remedy -- the run knows the governing unit is wider
#: than the corridor, and does not know whether the answer is an exterior
#: opening, a knock-out panel or delivery in parts.
DELIVERY_MARK: Final = "UNIT EXCEEDS CORRIDOR"

#: A section costs its heading plus the gap before the next one, in rows.
_SECTION_ROWS: Final = 2
#: Clear space between a sample and the label it belongs to, and the same figure
#: taken off the label's own limit so the two cannot disagree about the gap.
_LABEL_GUTTER: Final = Decimal(10)
#: Inset from the box edge to the first column, and from the last to the edge.
_LEGEND_PAD: Final = Units(Decimal(22))
#: Letter spacing on a section heading, set here rather than at the draw call so
#: the width the columns are measured against is the width that gets drawn.
_HEADING_TRACKING: Final = Decimal("1.3")
#: How much larger a site or equipment pictogram is drawn than a plain swatch.
_DETAILED: Final = Decimal("1.5")
#: Width of a sample that is a band rather than a mark -- a flow line, a
#: corridor, a route -- as a multiple of the swatch.
_WIDE: Final = Decimal("2.4")

#: Sample kinds whose width is the width of their own text. The value says
#: whether the text sits in a pill, which adds padding either side.
#:
#: This is the single table both the column reserve and the drawn width read.
#: They were two lists, and the three conventions whose sample is a run of type
#: rather than a swatch -- the clear width, the sizing method and the delivery
#: mark -- reached the painter without reaching the reserve. The column stayed
#: swatch-wide and "ROLE-DERIVED SIZE" was drawn straight through its own
#: description, which is the failure `_sample_width`'s docstring warns about.
_MEASURED_KINDS: Final[Mapping[str, bool]] = {
    "tag": True,
    "badge": True,
    "zone": False,
    "name": False,
    "door_width": False,
    "sizing": False,
    "blocked": False,
}
#: Sample kinds drawn at a fixed multiple of the swatch.
_SWATCH_MULTIPLE: Final[Mapping[str, Decimal]] = {
    "footer": Decimal(1),
    "icon": Decimal(1),
    "unstated": Decimal(1),
    "site": _DETAILED,
    "watermark": _DETAILED,
    "shutter": Decimal("1.4"),
    "spine": Decimal("1.8"),
}

#: Reader-facing names for the five regimes, so the abbreviation on a card can be
#: resolved without consulting the spec.
_REGIME_NAMES = {
    PressureRegime.STRONG_POSITIVE: "Strong positive",
    PressureRegime.POSITIVE: "Positive",
    PressureRegime.NEUTRAL: "Neutral / slight positive",
    PressureRegime.NEGATIVE: "Negative",
    PressureRegime.AMBIENT_NA: "Ambient / not applicable",
}


@dataclass(frozen=True, slots=True)
class LegendStyle:
    """The colours the legend has to reproduce from the drawing.

    Held here rather than imported from the sheet, which imports this module.
    """

    ink: str
    ink_soft: str
    ink_muted: str
    paper: str
    card_paper: str
    shutter_fill: str
    sans: str
    serif: str
    material_flow: str
    personnel_flow: str
    route: str
    corridor_fill: str
    corridor_stroke: str


@dataclass(frozen=True, slots=True)
class Drawn:
    """Which conventions this particular sheet actually uses.

    The legend keys the drawing in front of the reader, not the configuration
    that could have produced it. A row for a pictogram no card carries sends
    somebody hunting the sheet for a glyph that is not on it, which is the same
    failure as an unkeyed mark with the direction reversed.

    The Zone Class colours are deliberately not filtered. They are a scale
    rather than an inventory: a reader needs to see that Grade A sits above
    Grade B to read the one grade that *is* present, and a key missing its top
    step no longer shows a scale.
    """

    site: frozenset[str]
    watermark: frozenset[str]
    landscaping: bool = False
    #: Zones carrying a run header on this sheet. Filtered, unlike the Zone
    #: Class scale: these are an inventory, and a stage the facility does not
    #: perform has no spine on the drawing to key.
    zones: frozenset[str] = frozenset()

    @classmethod
    def everything(
        cls,
        site: Iterable[str],
        watermark: Iterable[str],
        *,
        landscaping: bool = False,
        zones: Iterable[str] = (),
    ) -> Drawn:
        return cls(
            site=frozenset(site),
            watermark=frozenset(watermark),
            landscaping=landscaping,
            zones=frozenset(zones),
        )


@dataclass(frozen=True, slots=True)
class Entry:
    """One keyed row: how to draw its sample, and what the sample means."""

    kind: str
    key: str
    label: str


@dataclass(frozen=True, slots=True)
class LegendPainter:
    """Draws the legend box."""

    title: str
    subtitle: str
    gap: Units
    columns: int
    swatch: Units
    row_height: Units
    text_size: Decimal
    heading_size: Decimal
    title_size: Decimal
    notes: tuple[str, ...]
    fills: tuple[tuple[str, str], ...]
    strokes: tuple[tuple[str, str], ...]
    pressure_recipe: tuple[tuple[str, str], ...]
    pressure_abbr: tuple[tuple[str, str], ...]
    unstated_label: str
    unstated_icon: str
    landscaping_name: str
    landscaping_icon: str
    watermark_key: tuple[tuple[str, str], ...]
    site_key: tuple[tuple[str, str], ...]
    route_key: tuple[tuple[str, str], ...]
    #: What the door row says -- whether the leaf's width carries the room's
    #: door dimension, or is a fixed schematic mark. Set from the door config so
    #: the key never claims a proportionality the drawing does not have.
    door_note: str
    #: What the pair of leaves above §18's single-leaf maximum means, stated with
    #: the maximum in it: a reader seeing two leaves should learn the rule, not
    #: just that this door is different.
    double_door_note: str
    icon_colours: tuple[tuple[str, str], ...]
    site_icons: RecipeBook
    icons: RecipeBook
    zone_order: tuple[str, ...]
    zone_labels: tuple[tuple[str, str], ...]
    spine: ZoneSpine
    spine_tint: Decimal
    metrics: FontMetrics

    @classmethod
    def from_config(cls, config: ResolvedConfig, metrics: FontMetrics) -> LegendPainter:
        def pairs(path: str) -> tuple[tuple[str, str], ...]:
            return tuple(sorted((str(k), str(v)) for k, v in config.mapping(path).items()))

        return cls(
            title=config.text("legend.title"),
            subtitle=config.text("legend.subtitle"),
            gap=Units(config.decimal("legend.gap_units")),
            columns=config.integer("legend.column_count"),
            swatch=Units(config.decimal("legend.swatch_units")),
            row_height=Units(config.decimal("legend.row_height_units")),
            text_size=config.decimal("legend.text_size"),
            heading_size=config.decimal("legend.heading_size"),
            title_size=config.decimal("legend.title_size"),
            notes=tuple(str(n) for n in config.seq("legend.notes")),
            fills=pairs("card.zone_class_fill"),
            strokes=pairs("card.zone_class_stroke"),
            pressure_recipe=pairs("card.pressure_icons"),
            pressure_abbr=pairs("vocab.pressure_abbr"),
            unstated_label=config.text("card.pressure_unstated_label"),
            unstated_icon=config.text("card.pressure_unstated_icon"),
            landscaping_name=config.text("site.landscaping_name"),
            landscaping_icon=config.text("site.landscaping_pictogram"),
            # The watermark key is generated from the rules that assign the
            # icons, so a rule and its Legend row cannot describe two different
            # things. A rule that never fires -- the fallback -- is skipped:
            # `station` already appears as the category that reaches it.
            watermark_key=tuple(
                dict.fromkeys(
                    (str(r["value"]), str(r["note"]))
                    for r in config.seq("icons.category_rules")
                    if r.get("note") and r.get("matched") is not False
                )
            ),
            site_key=tuple(
                sorted((str(v), str(k)) for k, v in config.mapping("site.pictograms").items())
            ),
            route_key=tuple(
                sorted((str(k), str(v)) for k, v in config.mapping("site.route_labels").items())
            ),
            door_note=(
                "Corridor door - width follows its door dimension"
                if config.flag("doors.proportional_leaf")
                else "Door symbol - schematic adjacency, not a door schedule"
            ),
            double_door_note=(
                "Double leaf, drawn above the "
                f"{config.decimal('doors.single_leaf_max_m')} m single-leaf maximum"
            ),
            icon_colours=pairs("icons.colours"),
            site_icons=RecipeBook.from_config(
                config, "icons.site_recipes", "icons.site_fallback_recipe"
            ),
            icons=RecipeBook.from_config(config, "icons.recipes", "icons.fallback_recipe"),
            zone_order=tuple(str(z) for z in config.seq("zones.sequence")),
            zone_labels=pairs("zones.short_labels"),
            spine=ZoneSpine.from_config(config),
            spine_tint=config.decimal("zone_runs.tint_opacity"),
            metrics=metrics,
        )

    # ------------------------------------------------------------------ public

    def sections(self, drawn: Drawn) -> tuple[tuple[str, tuple[Entry, ...]], ...]:
        """Every convention the sheet draws, grouped by the question it answers.

        A convention the drawing uses and the Legend omits is worse than one it
        never had: the reader sees a mark, looks it up, and finds nothing. Each
        of these is generated from the same table the drawing draws from, so a
        new site parcel or a new equipment category appears here without anybody
        remembering to add it.
        """
        return (
            ("PROCESS ZONE SEQUENCE", self._sequence_entries(drawn)),
            ("HVAC / CLEANROOM ZONE CLASS", self._zone_entries()),
            ("ROOM CARD ANATOMY", self._card_entries()),
            ("ROOM DIFFERENTIAL PRESSURE REGIME", self._pressure_entries()),
            ("LOCAL CRITICAL ZONE", self._critical_entries()),
            ("HOW A ROOM WAS SIZED", self._sizing_entries()),
            ("CIRCULATION, FLOW AND ACCESS", self._flow_entries()),
            ("SITE AND UTILITY PICTOGRAMS", self._site_entries(drawn)),
            ("EQUIPMENT WATERMARK ICONS", self._watermark_entries(drawn)),
        )

    def paint(self, canvas: Canvas, box: Rect, *, style: LegendStyle, drawn: Drawn) -> None:
        """Draw the box, the four keyed sections and the required statements."""
        canvas.rect(
            "LEGEND_BOX",
            box,
            layer="LEGEND",
            fill=style.card_paper,
            stroke=style.ink_muted,
            stroke_width=Decimal("1.2"),
            dash="6 5",
            radius=Decimal(8),
        )
        pad = Units(Decimal(22))
        baseline = box.y + pad + Units(self.title_size)
        canvas.text(
            "LEGEND_TITLE",
            Point(box.x + pad, baseline),
            self.title,
            layer="LEGEND",
            size=self.title_size,
            fill=style.ink,
            family=style.serif,
            weight="bold",
            letter_spacing=Decimal(3),
            advance=self.metrics.advance(
                self.title, self.title_size, bold=True, letter_spacing=Decimal(3)
            ),
        )
        canvas.text(
            "LEGEND_SUBTITLE",
            Point(
                box.x
                + pad
                + Units(
                    self.metrics.advance(
                        self.title, self.title_size, bold=True, letter_spacing=Decimal(3)
                    )
                )
                + Units(Decimal(18)),
                baseline,
            ),
            self.subtitle,
            layer="LEGEND",
            size=self.text_size,
            fill=style.ink_muted,
            family=style.sans,
            advance=self.metrics.advance(self.subtitle, self.text_size),
        )
        rule_y = (baseline + Units(Decimal(10))).value
        canvas.path(
            "LEGEND_RULE",
            f"M{(box.x + pad).value},{rule_y} L{(box.right - pad).value},{rule_y}",
            Rect(box.x + pad, Units(Decimal(rule_y)), box.width - pad * 2, Units(Decimal(0))),
            layer="LEGEND",
            stroke=style.ink_muted,
            stroke_width=Decimal("0.8"),
            fill="none",
        )

        top = baseline + Units(Decimal(26))
        placed, deepest, columns = self._packed(box.width, drawn)
        for ordinal, (column, row, heading, entries) in enumerate(placed):
            at = Point(
                box.x + pad + self._column_width(box.width, columns) * column,
                top + self.row_height * row,
            )
            self._section(
                canvas,
                heading,
                entries,
                at,
                width=box.width,
                columns=columns,
                ordinal=ordinal,
                style=style,
            )

        note_y = top + self.row_height * deepest + Units(Decimal(6))
        for note in self._note_lines(box.width):
            note_y = note_y + Units(self.text_size + Decimal(5))
            canvas.text(
                "LEGEND_NOTE",
                Point(box.x + pad, note_y),
                note,
                layer="LEGEND",
                size=self.text_size,
                fill=style.ink_soft,
                family=style.sans,
                advance=self.metrics.advance(note, self.text_size),
            )

    def depth(self, width: Units, drawn: Drawn) -> Units:
        """Height the box needs, computed rather than declared.

        A declared height is a number that has to be revisited every time a row
        or a note is added, and the failure when it is not is the box's own
        contents running out through its foot.
        """
        heading_block = Units(self.title_size) + Units(Decimal(48))
        rows = self.row_height * self._packed(width, drawn)[1]
        notes = Units((self.text_size + Decimal(5)) * len(self._note_lines(width)))
        return heading_block + rows + notes + Units(Decimal(22))

    # ---------------------------------------------------------------- measuring

    def _packed(
        self, width: Units, drawn: Drawn
    ) -> tuple[tuple[tuple[int, int, str, tuple[Entry, ...]], ...], int, int]:
        """Sections placed into columns, the rows the deepest takes, and how many.

        The sections are no longer the same length -- the watermark key has
        eight rows and the zone key five -- so a section cannot simply take the
        column with its own index. Each goes into the shallowest column so far,
        ties to the left, which is deterministic and keeps the box as shallow as
        the content allows.

        A row is a *line*, not an entry: a label too long for its column wraps,
        and a section that reserved one row per entry would have its last rows
        printed over the next section's heading. Placing and measuring were two
        loops with the same arithmetic written twice; they are one now, because
        a depth that disagrees with the placement is a box its own contents run
        out of the foot of.
        """
        columns = self._columns(width, drawn)
        used = [0] * columns
        placed: list[tuple[int, int, str, tuple[Entry, ...]]] = []
        for heading, entries in self.sections(drawn):
            column = min(range(columns), key=lambda c: (used[c], c))
            placed.append((column, used[column], heading, entries))
            used[column] += self._section_rows(entries, width, columns) + _SECTION_ROWS
        return tuple(placed), max(used), columns

    def _columns(self, width: Units, drawn: Drawn) -> int:
        """How many columns this box can actually hold, not how many were asked for.

        The configured count is a preference. A box too narrow for it does not
        get narrower columns -- it gets fewer, because a column narrower than
        its own heading puts the heading through the section beside it, and a
        heading has no whitespace to wrap at. Found by the containment gate on
        `layout.max_rooms_per_row=2`, a schema-valid configuration whose legend
        was 739 units wide against four columns that needed 230 each.

        The floor is measured from the content rather than declared, so a
        section renamed or a sample widened moves it without being told.
        """
        needed = self._needed_column(drawn)
        usable = (width - _LEGEND_PAD * 2).value
        return max(1, min(self.columns, int(usable / needed))) if needed > 0 else self.columns

    def least_width(self, drawn: Drawn) -> Units:
        """The narrowest box this legend fits in at all, at one column.

        Below it there is no column count that helps, and the honest answer is a
        wider box rather than type through the frame. `_legend_box` takes it as
        a floor, which is §16c's rule: the canvas grows, nothing is clipped.
        """
        return Units(self._needed_column(drawn)) + _LEGEND_PAD * 2

    def _needed_column(self, drawn: Drawn) -> Decimal:
        """The widest column any section needs: its heading, or its widest row.

        A row needs its sample, the gutter, and its longest single word -- the
        one thing wrapping cannot make narrower.
        """
        return max(
            (
                max(
                    self.metrics.advance(
                        heading, self.heading_size, bold=True, letter_spacing=_HEADING_TRACKING
                    ),
                    (self._sample_width(entries) + Units(_LABEL_GUTTER)).value
                    + max(
                        (
                            self.metrics.advance(word, self.text_size)
                            for entry in entries
                            for word in entry.label.split()
                        ),
                        default=Decimal(0),
                    ),
                )
                for heading, entries in self.sections(drawn)
            ),
            default=Decimal(0),
        )

    def _section_rows(self, entries: tuple[Entry, ...], width: Units, columns: int) -> int:
        limit = self._label_limit(entries, width, columns)
        return sum(len(self._label_lines(e, limit)) for e in entries)

    def _label_limit(self, entries: tuple[Entry, ...], width: Units, columns: int) -> Decimal:
        """What a label has left after its section's sample column and gutter."""
        return (
            self._column_width(width, columns)
            - self._sample_width(entries)
            - Units(_LABEL_GUTTER)
        ).value

    def _label_lines(self, entry: Entry, limit: Decimal) -> tuple[str, ...]:
        return tuple(self.metrics.wrap(entry.label, self.text_size, limit)) or (entry.label,)

    def _column_width(self, width: Units, columns: int) -> Units:
        return (width - _LEGEND_PAD * 2) / columns

    def _note_lines(self, width: Units) -> tuple[str, ...]:
        """Every note, wrapped to the box. Nothing runs out through the side."""
        limit = (width - Units(Decimal(22)) * 2).value
        return tuple(
            line for note in self.notes for line in self.metrics.wrap(note, self.text_size, limit)
        )

    def _sample_width(self, entries: tuple[Entry, ...]) -> Units:
        """One sample column per section, wide enough for its widest sample.

        Measured per section rather than fixed: a colour swatch is a swatch, but
        the card-anatomy samples are type, and a pill reading ``Grade B`` is
        wider than any swatch on the sheet. A fixed column puts the label on top
        of it.
        """
        widest = max(
            (
                self.metrics.advance(e.key, self.text_size, bold=True)
                + (Decimal(16) if _MEASURED_KINDS[e.kind] else Decimal(0))
                for e in entries
                if e.kind in _MEASURED_KINDS
            ),
            default=Decimal(0),
        )
        return max(self.swatch * Decimal("2.4"), Units(widest))

    def _drawn_width(self, entry: Entry, column: Rect) -> Units:
        """How wide this row's sample actually draws inside its column.

        A table rather than a chain of branches: every kind the legend can draw
        has to answer this question, and a kind added to the painter but not to
        a branch chain silently takes the fallback width instead of failing.
        """
        measured = _MEASURED_KINDS.get(entry.kind)
        if measured is not None:
            padding = Decimal(16) if measured else Decimal(0)
            return Units(self.metrics.advance(entry.key, self.text_size, bold=True) + padding)
        multiple = _SWATCH_MULTIPLE.get(entry.kind)
        if multiple is not None:
            return self.swatch * multiple
        return min(column.width, self.swatch * _WIDE)

    # ----------------------------------------------------------------- private

    def _sequence_entries(self, drawn: Drawn) -> tuple[Entry, ...]:
        """The zones this facility performs, in process order, with their spine colour.

        Ordered by ``zones.sequence`` and never alphabetically: the section is
        the key to the ramp, and a key whose rows do not run in the ramp's own
        order teaches the reader nothing about which colour comes next. The
        ordinal is stated because a run header states it too, and the two have
        to be the same number.
        """
        if not drawn.zones:
            return ()
        labels = dict(self.zone_labels)
        return tuple(
            Entry("spine", zone, f"{index + 1}. {labels.get(zone, zone)}")
            for index, zone in enumerate(self.zone_order)
            if zone in drawn.zones
        )

    def _zone_entries(self) -> tuple[Entry, ...]:
        """Cleanest first, so the key reads in the same order as the scale."""
        ordered = sorted(ZoneClass, key=lambda z: -int(z))
        return tuple(
            Entry("swatch", z.name, z.label) for z in ordered if z is not ZoneClass.UNRESOLVED
        )

    def _card_entries(self) -> tuple[Entry, ...]:
        return (
            Entry("tag", "R-nn", "Room Number, unique across the facility"),
            Entry("badge", "Grade B", "Zone Class, matching the colour key"),
            Entry("zone", "ZONE", "Process zone, in full and never abbreviated"),
            Entry("name", "Room Name", "Room Name, verbatim and never truncated"),
            Entry("footer", "", "Room L x W and pressure, foot of every card"),
        )

    def _pressure_entries(self) -> tuple[Entry, ...]:
        """The five regimes, and the sixth thing a card's pressure slot can say.

        A room whose input stated no differential pressure carries a marker of
        its own rather than an empty slot, and a marker the Legend does not
        decode is worse than no marker at all.
        """
        abbr = dict(self.pressure_abbr)
        return (
            *(
                Entry("icon", regime.value, f"{abbr.get(regime.value, regime.value)} - {name}")
                for regime, name in _REGIME_NAMES.items()
            ),
            Entry(
                "unstated",
                self.unstated_icon,
                f"{self.unstated_label} - no requirement in the input",
            ),
        )

    def _site_entries(self, drawn: Drawn) -> tuple[Entry, ...]:
        """One row per site parcel the sheet places, from the same table it draws.

        Two parcels sharing a glyph share a row: the key is a glyph key, and
        listing the same picture twice tells a reader nothing.
        """
        seen: dict[str, list[str]] = {}
        for recipe, name in self.site_key:
            if recipe in drawn.site:
                seen.setdefault(recipe, []).append(name)
        rows = [Entry("site", recipe, " · ".join(names)) for recipe, names in sorted(seen.items())]
        if drawn.landscaping:
            rows.append(Entry("site", self.landscaping_icon, self.landscaping_name))
        return tuple(rows)

    def _watermark_entries(self, drawn: Drawn) -> tuple[Entry, ...]:
        """What each background pictogram inside a room card stands for.

        Only the categories this facility actually has. A key listing a
        lyophilizer to a reader holding a sheet with no lyophilizer on it is
        noise at best and a hunt at worst.
        """
        return tuple(
            Entry("watermark", recipe, note)
            for recipe, note in self.watermark_key
            if recipe in drawn.watermark
        )

    def _critical_entries(self) -> tuple[Entry, ...]:
        """The distinction §8a exists to keep: what a room *is* against what it holds.

        Keyed unconditionally rather than only when a facility has one, for the
        same reason the grade scale is keyed in full: a reader who sees an inner
        boundary on one card needs to be told what it means, and a reader who
        sees none is told that the drawing distinguishes the two -- which is
        itself worth knowing on a sheet where Grade A appears nowhere.
        """
        return (
            Entry(
                "critical",
                "",
                "Local critical processing zone: the grade inside this boundary, "
                "not the grade of the room",
            ),
        )

    def _sizing_entries(self) -> tuple[Entry, ...]:
        """The two methods, and what a reader should do with the difference.

        Keyed unconditionally so that an unmarked card means something: it means
        the room was sized by what has to fit in it, which is the answer a reader
        wants and the one they would otherwise have to infer from silence.
        """
        return (
            Entry(
                "sizing",
                "",
                "No mark: sized from the equipment that has to fit in the room",
            ),
            Entry(
                "sizing",
                "ROLE-DERIVED SIZE",
                "Sized from a role table because the input names no equipment for it",
            ),
        )

    def _flow_entries(self) -> tuple[Entry, ...]:
        routes = dict(self.route_key)
        return (
            Entry("line_material", "", "Material flow, in process sequence"),
            Entry("line_personnel", "", "Personnel flow, through the change rooms"),
            Entry("line_route", "", routes.get("inbound", "Truck route (inbound)")),
            Entry("line_route", "", routes.get("outbound", "Truck route (outbound)")),
            Entry("shutter", "", "Exterior roller shutter, on the outside wall"),
            Entry("door", "", self.door_note),
            Entry("double_door", "", self.double_door_note),
            Entry("door_width", "1.6 m", "Approved clear width, printed beside every opening"),
            Entry(
                "blocked",
                DELIVERY_MARK,
                "The governing unit is wider than the corridor serving it, "
                "so the opening cannot be reached however wide it is sized",
            ),
            Entry("corridor", "", "Corridor, mixed material and personnel flow"),
        )

    def _section(
        self,
        canvas: Canvas,
        heading: str,
        entries: tuple[Entry, ...],
        at: Point,
        *,
        width: Units,
        columns: int,
        ordinal: int,
        style: LegendStyle,
    ) -> None:
        canvas.text(
            "LEGEND_HEADING",
            at,
            heading,
            layer="LEGEND",
            size=self.heading_size,
            fill=style.ink_muted,
            family=style.sans,
            weight="bold",
            letter_spacing=_HEADING_TRACKING,
            advance=self.metrics.advance(
                heading, self.heading_size, bold=True, letter_spacing=_HEADING_TRACKING
            ),
        )
        sample_w = self._sample_width(entries)
        limit = self._label_limit(entries, width, columns)
        row = 0
        for index, entry in enumerate(entries):
            lines = self._label_lines(entry, limit)
            self._entry(
                canvas,
                entry,
                Point(at.x, at.y + Units(Decimal(10)) + self.row_height * row),
                sample_w,
                lines=lines,
                owner_id=f"L{ordinal:02d}-{index:02d}",
                style=style,
            )
            row += len(lines)

    def _entry(
        self,
        canvas: Canvas,
        entry: Entry,
        at: Point,
        sample_w: Units,
        *,
        lines: tuple[str, ...],
        owner_id: str,
        style: LegendStyle,
    ) -> None:
        """One key: its sample, and its label on as many rows as it takes.

        Every run carries the entry's own id. A label that wraps is two runs
        that mean one thing, and without the id nothing downstream -- a gate, a
        test, a reader of the ledger -- can tell a continuation line from the
        next key in the section: both sit one row down at the same left edge.
        """
        box = Rect(at.x, at.y, sample_w, self.swatch)
        self._sample(canvas, entry, box, style=style)
        for index, line in enumerate(lines):
            canvas.text(
                "LEGEND_LABEL",
                Point(
                    box.right + Units(_LABEL_GUTTER),
                    at.y + self.swatch - Units(Decimal(4)) + self.row_height * index,
                ),
                line,
                layer="LEGEND",
                size=self.text_size,
                fill=style.ink,
                family=style.sans,
                advance=self.metrics.advance(line, self.text_size),
                owner_id=owner_id,
            )

    def _spine_sample(self, canvas: Canvas, entry: Entry, box: Rect) -> None:
        """The zone spine, drawn the way the run header draws it.

        The tinted band with its bar beneath, rather than a plain block of
        colour, so a reader matching the key to the sheet is matching the same
        shape and not just the same hue.
        """
        colour = self.spine.colour(self.zone_order.index(entry.key) + 1)
        bar = self.swatch / Decimal(3)
        canvas.rect(
            "LEGEND_SPINE_BAND",
            Rect(box.x, box.y, box.width, box.height - bar),
            layer="LEGEND",
            fill=colour,
            stroke="none",
            radius=Decimal(2),
            opacity=self.spine_tint,
        )
        canvas.rect(
            "LEGEND_SPINE",
            Rect(box.x, box.bottom - bar, box.width, bar),
            layer="LEGEND",
            fill=colour,
            stroke="none",
            radius=bar.value / Decimal(2),
        )

    def _shutter_sample(self, canvas: Canvas, box: Rect, *, style: LegendStyle) -> None:
        """A roller shutter: the panel and its slats, as §8e's glyph draws them."""
        slats = 4
        width = self.swatch * _SWATCH_MULTIPLE["shutter"]
        step = box.height / Decimal(slats)
        canvas.rect(
            "LEGEND_SHUTTER",
            Rect(box.x, box.y, width, box.height),
            layer="LEGEND",
            fill=style.shutter_fill,
            stroke=style.ink,
            stroke_width=Decimal("1.1"),
        )
        for index in range(1, slats):
            y = (box.y + step * index).value
            canvas.path(
                "LEGEND_SHUTTER_SLAT",
                f"M{box.x.value},{y} L{(box.x + width).value},{y}",
                Rect(box.x, Units(Decimal(y)), width, Units(Decimal(0))),
                layer="LEGEND",
                stroke=style.ink,
                stroke_width=Decimal("0.6"),
                fill="none",
            )

    #: Sample kinds drawn by :meth:`_engineering_sample`. Held apart from the
    #: main chain because that chain was already at its branch budget, and a
    #: convention added to the drawing must be able to reach the legend without
    #: a refactor standing in the way.
    _ENGINEERING_KINDS: ClassVar[frozenset[str]] = frozenset(
        {"blocked", "critical", "door", "door_width", "double_door", "shutter", "sizing"}
    )

    def _engineering_sample(
        self, canvas: Canvas, entry: Entry, box: Rect, *, style: LegendStyle
    ) -> None:
        """The samples for conventions that state an engineering fact.

        Openings and the local-zone boundary together: they are the family a
        reader consults when checking whether something fits or where a grade
        changes, and pulling them out of the main chain is what let the new
        conventions reach the legend without a refactor standing in the way.
        """
        if entry.kind == "shutter":
            self._shutter_sample(canvas, box, style=style)
        elif entry.kind == "door":
            radius = box.height.value
            canvas.path(
                "LEGEND_DOOR",
                f"M{box.x.value},{box.bottom.value} L{box.x.value + radius},{box.bottom.value} "
                f"M{box.x.value + radius},{box.bottom.value} "
                f"A{radius},{radius} 0 0 0 {box.x.value},{box.bottom.value - radius}",
                box,
                layer="LEGEND",
                stroke=style.ink,
                stroke_width=Decimal("1.4"),
                fill="none",
            )
        elif entry.kind == "critical":
            canvas.rect(
                "LEGEND_CRITICAL",
                box,
                layer="LEGEND",
                fill="none",
                stroke=style.ink,
                stroke_width=Decimal("1.4"),
                dash="4 3",
                radius=Decimal(2),
            )
        elif entry.kind in ("sizing", "blocked"):
            if entry.key:
                canvas.text(
                    "LEGEND_SAMPLE_TEXT",
                    Point(box.x, box.bottom),
                    entry.key,
                    layer="LEGEND",
                    size=self.text_size,
                    fill=style.ink_muted,
                    family=style.sans,
                    weight="bold",
                    advance=self.metrics.advance(entry.key, self.text_size, bold=True),
                )
        elif entry.kind == "door_width":
            canvas.text(
                "LEGEND_SAMPLE_TEXT",
                Point(box.x, box.bottom),
                entry.key,
                layer="LEGEND",
                size=self.text_size,
                fill=style.ink_muted,
                family=style.sans,
                advance=self.metrics.advance(entry.key, self.text_size),
                verbatim=True,
            )
        else:
            half = box.width.value / Decimal(2)
            canvas.path(
                "LEGEND_DOOR",
                f"M{box.x.value},{box.bottom.value} L{box.x.value},{box.bottom.value - half} "
                f"M{box.right.value},{box.bottom.value} "
                f"L{box.right.value},{box.bottom.value - half}",
                box,
                layer="LEGEND",
                stroke=style.ink,
                stroke_width=Decimal("1.8"),
                fill="none",
            )

    def _sample(self, canvas: Canvas, entry: Entry, column: Rect, *, style: LegendStyle) -> None:
        """Draw the sample for one row, in the same terms the drawing uses.

        The sample *column* is as wide as the section's widest sample so every
        label in the section starts on one left edge; the sample itself is only
        as wide as it needs to be, which is not the same thing.
        """
        box = Rect(column.x, column.y, self._drawn_width(entry, column), column.height)
        mid = (box.y + box.height / Decimal(2)).value
        if entry.kind in self._ENGINEERING_KINDS:
            self._engineering_sample(canvas, entry, box, style=style)
        elif entry.kind == "swatch":
            canvas.rect(
                "LEGEND_SWATCH",
                box,
                layer="LEGEND",
                fill=dict(self.fills)[entry.key],
                stroke=dict(self.strokes)[entry.key],
                stroke_width=Decimal("1.2"),
                radius=Decimal(4),
            )
        elif entry.kind == "spine":
            self._spine_sample(canvas, entry, box)
        elif entry.kind in {"tag", "badge"}:
            dark = entry.kind == "badge"
            canvas.rect(
                "LEGEND_PILL",
                box,
                layer="LEGEND",
                fill=style.ink if dark else style.card_paper,
                stroke=style.ink_soft,
                stroke_width=Decimal(1),
                radius=box.height.value / Decimal(2),
            )
            canvas.text(
                "LEGEND_PILL_TEXT",
                Point(box.centre.x, Units(Decimal(mid)) + Units(self.text_size * Decimal("0.36"))),
                entry.key,
                layer="LEGEND",
                size=self.text_size,
                fill=style.card_paper if dark else style.ink,
                family=style.sans,
                weight="bold",
                anchor="middle",
                advance=self.metrics.advance(entry.key, self.text_size, bold=True),
            )
        elif entry.kind in {"site", "watermark"}:
            # Bigger than a pressure arrow: these are little machines and little
            # buildings, and at swatch size the detail that tells a tank from a
            # clarifier is gone.
            side = self.swatch * _DETAILED
            square = Rect(box.x, box.y + (box.height - side) / Decimal(2), side, side)
            book = self.site_icons if entry.kind == "site" else self.icons
            colour = (
                dict(self.icon_colours).get(entry.key, style.ink_soft)
                if entry.kind == "watermark"
                else style.ink_soft
            )
            for part in book.build(entry.key, square):
                emit(
                    canvas,
                    part,
                    layer="LEGEND",
                    role="LEGEND_ICON",
                    primary=colour,
                    palette={
                        "paper": style.card_paper,
                        "ink": style.ink,
                        "canopy": style.ink_soft,
                        "trunk": style.ink_soft,
                        "accent": style.ink,
                    },
                )
        elif entry.kind in {"icon", "unstated"}:
            # Built from the card's own recipe book, so the sample cannot drift
            # from the glyph it explains.
            square = Rect(box.x, box.y, self.swatch, self.swatch)
            recipe = (
                entry.key
                if entry.kind == "unstated"
                else dict(self.pressure_recipe).get(entry.key, "station")
            )
            for part in self.icons.build(recipe, square):
                emit(
                    canvas,
                    part,
                    layer="LEGEND",
                    role="LEGEND_ICON",
                    primary=style.ink_soft,
                    palette={"paper": style.card_paper, "ink": style.ink},
                )
        elif entry.kind == "footer":
            # The room-footprint mark, drawn as the card draws it. It was the
            # character U+2B1A here too, and §16g allows a pictogram mark to be
            # geometry and nothing else -- a key whose sample is a glyph the
            # face may not carry is a key that can go blank.
            mark = Units(self.text_size)
            canvas.rect(
                "LEGEND_FOOTPRINT",
                Rect(box.x, Units(Decimal(mid)) - mark / Decimal(2), mark, mark),
                layer="LEGEND",
                fill="none",
                stroke=style.ink_muted,
                stroke_width=Decimal("0.9"),
                dash="1.6 1.4",
            )
        elif entry.kind in {"zone", "name"}:
            serif = entry.kind == "name"
            canvas.text(
                "LEGEND_TYPE_SAMPLE",
                Point(box.x, Units(Decimal(mid)) + Units(self.text_size * Decimal("0.36"))),
                entry.key,
                layer="LEGEND",
                size=self.text_size,
                fill=style.ink if serif else style.ink_muted,
                family=style.serif if serif else style.sans,
                weight="bold",
                letter_spacing=Decimal("1.2") if entry.kind == "zone" else None,
                advance=self.metrics.advance(entry.key, self.text_size, bold=True),
            )
        elif entry.kind.startswith("line_"):
            colour = {
                "line_material": style.material_flow,
                "line_personnel": style.personnel_flow,
                "line_route": style.route,
            }[entry.kind]
            dash = "9 7" if entry.kind == "line_route" else None
            canvas.path(
                "LEGEND_LINE",
                f"M{box.x.value},{mid} L{box.right.value},{mid}",
                Rect(box.x, Units(Decimal(mid)), box.width, Units(Decimal(0))),
                layer="LEGEND",
                stroke=colour,
                stroke_width=Decimal("2.6"),
                dash=dash,
                fill="none",
            )
        else:
            canvas.rect(
                "LEGEND_CORRIDOR",
                box,
                layer="LEGEND",
                fill=style.corridor_fill,
                stroke=style.corridor_stroke,
                stroke_width=Decimal("1.2"),
                dash="6 4",
                radius=Decimal(4),
            )
