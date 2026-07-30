"""The legend: a bordered box at the foot of the sheet.

§18c puts it below the Bottom Utility Row, spanning the room-grid width, and it
is not decoration. Three things on the drawing are unreadable without it.

**The five Zone Class colours.** The card's fill encodes the classification, so
the key that maps colour to grade is what makes the fill informative rather than
merely pretty.

**The pressure-regime icons.** §13a renders pressure as an icon and requires the
icon-to-category mapping be cross-referenced to its full text label here, so the
on-card glyph stays unambiguous on its own.

**Two statements the spec requires the drawing to make.** That the door symbol is
a generic schematic adjacency convention and not a validated door schedule
(§7c), and that File 1's registers remain authoritative for every value shown
(§13a). A drawing that omits those invites being read as more than it is.
"""

from __future__ import annotations

from dataclasses import dataclass
from decimal import Decimal

from pharma_layout.config.resolved import ResolvedConfig
from pharma_layout.metrics import FontMetrics
from pharma_layout.model.enums import PressureRegime, ZoneClass
from pharma_layout.model.geometry import Point, Rect
from pharma_layout.model.units import Units
from pharma_layout.render.canvas import Canvas
from pharma_layout.render.recipes import RecipeBook

__all__ = ["LegendPainter"]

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
class LegendPainter:
    """Draws the legend box."""

    title: str
    height: Units
    gap: Units
    columns: int
    swatch: Units
    text_size: Decimal
    title_size: Decimal
    notes: tuple[str, ...]
    fills: tuple[tuple[str, str], ...]
    strokes: tuple[tuple[str, str], ...]
    pressure_recipe: tuple[tuple[str, str], ...]
    pressure_abbr: tuple[tuple[str, str], ...]
    icons: RecipeBook
    metrics: FontMetrics

    @classmethod
    def from_config(cls, config: ResolvedConfig, metrics: FontMetrics) -> LegendPainter:
        def pairs(path: str) -> tuple[tuple[str, str], ...]:
            return tuple(sorted((str(k), str(v)) for k, v in config.mapping(path).items()))

        return cls(
            title=config.text("legend.title"),
            height=Units(config.decimal("legend.height_units")),
            gap=Units(config.decimal("legend.gap_units")),
            columns=config.integer("legend.column_count"),
            swatch=Units(config.decimal("legend.swatch_units")),
            text_size=config.decimal("legend.text_size"),
            title_size=config.decimal("legend.title_size"),
            notes=tuple(str(n) for n in config.seq("legend.notes")),
            fills=pairs("card.zone_class_fill"),
            strokes=pairs("card.zone_class_stroke"),
            pressure_recipe=pairs("card.pressure_icons"),
            pressure_abbr=pairs("vocab.pressure_abbr"),
            icons=RecipeBook.from_config(config, "icons.recipes", "icons.fallback_recipe"),
            metrics=metrics,
        )

    def paint(
        self, canvas: Canvas, box: Rect, *, ink: str, ink_soft: str, paper: str, sans: str
    ) -> None:
        """Draw the box, the two colour keys and the required statements."""
        canvas.rect(
            "LEGEND_BOX",
            box,
            layer="LEGEND",
            fill=paper,
            stroke=ink_soft,
            stroke_width=Decimal("1.4"),
            radius=Decimal(6),
        )
        pad = Units(Decimal(16))
        canvas.text(
            "LEGEND_TITLE",
            Point(box.x + pad, box.y + pad + Units(self.title_size)),
            self.title,
            layer="LEGEND",
            size=self.title_size,
            fill=ink,
            family=sans,
            weight="bold",
            letter_spacing=Decimal(2),
            advance=self.metrics.advance(self.title, self.title_size, bold=True)
            + Decimal(2) * len(self.title),
        )

        top = box.y + pad * 2 + Units(self.title_size)
        column_w = (box.width - pad * 2) / self.columns
        row_h = self.swatch + Units(Decimal(8))

        entries = self.entries()
        for index, (kind, key, label) in enumerate(entries):
            column, row = index % self.columns, index // self.columns
            at = Point(box.x + pad + column_w * column, top + row_h * row)
            self._entry(canvas, kind, key, label, at, ink=ink, sans=sans)

        rows = (len(entries) + self.columns - 1) // self.columns
        note_y = top + row_h * rows + Units(Decimal(6))
        for note in self.notes:
            note_y = note_y + Units(self.text_size + Decimal(3))
            canvas.text(
                "LEGEND_NOTE",
                Point(box.x + pad, note_y),
                note,
                layer="LEGEND",
                size=self.text_size,
                fill=ink_soft,
                family=sans,
                advance=self.metrics.advance(note, self.text_size),
            )

    # ----------------------------------------------------------------- private

    def entries(self) -> tuple[tuple[str, str, str], ...]:
        """Every keyed entry, colour swatches then pressure icons."""
        return self._zone_entries() + self._pressure_entries()

    def _zone_entries(self) -> tuple[tuple[str, str, str], ...]:
        """Cleanest first, so the key reads in the same order as the scale."""
        ordered = sorted(ZoneClass, key=lambda z: -int(z))
        return tuple(("swatch", z.name, z.label) for z in ordered if z is not ZoneClass.UNRESOLVED)

    def _pressure_entries(self) -> tuple[tuple[str, str, str], ...]:
        abbr = dict(self.pressure_abbr)
        return tuple(
            ("icon", regime.value, f"{abbr.get(regime.value, regime.value)} - {name}")
            for regime, name in _REGIME_NAMES.items()
        )

    def _entry(
        self,
        canvas: Canvas,
        kind: str,
        key: str,
        label: str,
        at: Point,
        *,
        ink: str,
        sans: str,
    ) -> None:
        box = Rect(at.x, at.y, self.swatch, self.swatch)
        if kind == "swatch":
            canvas.rect(
                "LEGEND_SWATCH",
                box,
                layer="LEGEND",
                fill=dict(self.fills)[key],
                stroke=dict(self.strokes)[key],
                stroke_width=Decimal("1.2"),
                radius=Decimal(3),
            )
        else:
            for part in self.icons.build(dict(self.pressure_recipe).get(key, "station"), box):
                attrs = dict(part.attrs)
                canvas.shape(
                    "LEGEND_ICON",
                    part.kind,
                    tuple(attrs.items()),
                    part.bounds,
                    layer="LEGEND",
                    fill=ink if part.fill_slot != "none" else "none",
                    stroke=None,
                )
        canvas.text(
            "LEGEND_LABEL",
            Point(at.x + self.swatch + Units(Decimal(7)), at.y + self.swatch - Units(Decimal(3))),
            label,
            layer="LEGEND",
            size=self.text_size,
            fill=ink,
            family=sans,
            advance=self.metrics.advance(label, self.text_size),
        )
