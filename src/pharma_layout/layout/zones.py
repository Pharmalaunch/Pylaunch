"""How deep a zone-run header is, and how its contents break to fit.

    ┌ run ───────────────────────────────────────────────┐
    │ C O R E   A S E P T I C            STAGE 4 OF 10   │
    │ ═══════════════════════════════════════════════════│  spine
    └────────────────────────────────────────────────────┘
    ┌────────────┐  ┌──────────┐  ┌───────────────┐
    │  R-14      │  │  R-15    │  │  R-16         │
    └────────────┘  └──────────┘  └───────────────┘

**The depth is measured, never assumed.** ``zone_runs.header_height_units`` is a
floor. The widest zone label this table produces is 177 units of type and the
narrowest run is a single 180-unit card, so a label that must wrap is the
ordinary case rather than the exception, and a header sized by a constant would
run its second line down across the cards beneath it. The legend box shipped
with exactly that defect -- a fixed height its contents outgrew, notes crossing
the scale bar -- and it is the same mistake in a different element.

**The zone name outranks the stage note.** The name is the field §13a asks for;
the stage note is a reading aid the Legend also carries in full. So the note is
given room only where reserving it costs the name nothing: if the label would
break onto an extra line to make space, the note goes and the label takes the
width. That is a stated rule, not a fallback -- the alternative, shortening the
zone name, is the abbreviation this whole change exists to remove.
"""

from __future__ import annotations

from collections.abc import Sequence
from dataclasses import dataclass
from decimal import Decimal
from typing import Final

from pharma_layout.config.resolved import ResolvedConfig
from pharma_layout.layout.cells import line_box
from pharma_layout.metrics import FontMetrics, metrics_for
from pharma_layout.model.units import Units

__all__ = ["RunHeader", "RunSizer"]

#: Padding either side of the header's contents, matching the card's own left
#: margin so a label and the room name below it share a left edge.
_PAD: Final = Decimal(11)
#: Clear space between the zone name and the stage note.
_GAP: Final = Decimal(16)
#: Clear space between the foot of the label block and the spine beneath it.
#: Half the pad above, so the spine still reads as belonging to the label
#: rather than as a rule of its own. Without it the band was padded on one
#: side only: 13.7 units above the name and 1.1 below it, with the descenders
#: of a two-line label landing on the colour bar.
_SPINE_GAP: Final = _PAD / Decimal(2)
#: Letter spacing on the stage note. Lighter than the zone name's: it is a
#: caption, and tracking it as hard would make it compete with the heading.
_ORDINAL_TRACKING: Final = Decimal("0.8")
#: Tracking and horizontal padding on the row tab. It is a small solid pill in
#: a band of light type, so it needs the letters opened up to stay readable.
_TAB_TRACKING: Final = Decimal("1.0")
_TAB_PAD: Final = Decimal(9)


@dataclass(frozen=True, slots=True)
class RunHeader:
    """One header's contents, already broken to the run it sits over."""

    label_lines: tuple[str, ...]
    ordinal_text: str
    row_tab: str
    depth: Units


@dataclass(frozen=True, slots=True)
class RunSizer:
    """Measures a zone-run header. Layout reserves from it, the renderer paints from it."""

    min_height: Units
    spine: Units
    spine_inset: Units
    label_size: Decimal
    label_tracking: Decimal
    ordinal_size: Decimal
    ordinal_template: str
    row_tab_template: str
    labels: tuple[tuple[str, str], ...]
    total_zones: int
    metrics: FontMetrics

    @classmethod
    def from_config(cls, config: ResolvedConfig, metrics: FontMetrics | None = None) -> RunSizer:
        metrics = metrics or metrics_for(config)
        return cls(
            min_height=Units(config.decimal("zone_runs.header_height_units")),
            spine=Units(config.decimal("zone_runs.spine_height_units")),
            spine_inset=Units(config.decimal("zone_runs.spine_inset_units")),
            label_size=config.decimal("zone_runs.label_size"),
            label_tracking=config.decimal("zone_runs.label_tracking"),
            ordinal_size=config.decimal("zone_runs.ordinal_size"),
            ordinal_template=config.text("zone_runs.ordinal_template"),
            row_tab_template=config.text("zone_runs.row_tab_template"),
            labels=tuple(
                sorted((str(k), str(v)) for k, v in config.mapping("zones.short_labels").items())
            ),
            total_zones=len(config.seq("zones.sequence")),
            metrics=metrics,
        )

    # ------------------------------------------------------------------ public

    @property
    def pad(self) -> Units:
        return Units(_PAD)

    @property
    def spine_gap(self) -> Units:
        return Units(_SPINE_GAP)

    @property
    def ordinal_tracking(self) -> Decimal:
        return _ORDINAL_TRACKING

    @property
    def tab_tracking(self) -> Decimal:
        return _TAB_TRACKING

    @property
    def tab_pad(self) -> Units:
        return Units(_TAB_PAD)

    def label_of(self, zone: str) -> str:
        """The zone's reader-facing name, in full and in the same words the card used."""
        return dict(self.labels).get(zone, zone)

    def header(self, zone: str, ordinal: int, width: Units, *, row: int = 0) -> RunHeader:
        """Everything the header carries, broken to ``width``, and the depth needed.

        ``row`` is non-zero on the leading run of a Room Row, which is the one
        that carries the row's number. That tab takes width from the zone name,
        so it is reserved here rather than drawn over the label -- the reason
        the sizer needs to be told which run leads its row at all.
        """
        inner = width - self.pad * 2
        label = self.label_of(zone)
        note = self.ordinal_template.format(n=ordinal, total=self.total_zones)
        note_w = Units(
            self.metrics.advance(
                note, self.ordinal_size, bold=True, letter_spacing=_ORDINAL_TRACKING
            )
        )
        tab = self.row_tab_template.format(n=row) if row else ""
        inner = inner - self.tab_width(tab)

        limit = inner - note_w - Units(_GAP)
        alone = self._wrap(label, inner)
        beside = self._wrap(label, limit)
        # The note is affordable only while it costs the zone name nothing --
        # and "costs nothing" has to be measured, not counted. `wrap` emits a
        # word wider than the limit on a line of its own rather than splitting
        # it, so a single-word label returns one line at *any* limit and a
        # line-count comparison reads that as a fit. `Capping` needs 54.9 units
        # and had 25.5 beside the note; both wraps returned one line, the note
        # was kept, and the two ran over each other by 29 units on the sheet.
        keeps_note = len(beside) == len(alone) and self._fits(beside, limit)
        lines = beside if keeps_note else alone

        content = line_box(self.label_size) * len(lines)
        needed = content + self.spine_gap + self.spine + self.spine_inset + Units(_PAD)
        return RunHeader(
            label_lines=lines,
            ordinal_text=note if keeps_note else "",
            row_tab=tab,
            depth=Units(max(needed.value, self.min_height.value)),
        )

    def tab_width(self, tab: str) -> Units:
        """Room the row tab occupies, including the gap after it. Zero when absent."""
        if not tab:
            return Units(Decimal(0))
        text = self.metrics.advance(tab, self.ordinal_size, bold=True, letter_spacing=_TAB_TRACKING)
        return Units(text + _TAB_PAD * 2 + _GAP)

    def row_depth(self, headers: Sequence[RunHeader]) -> Units:
        """One depth for the whole row, so every header in it shares a baseline.

        Runs of different depths would step the tops of the cards beneath them
        and break the single line a reader reads along a row -- the same reason
        the cards in a row share their height.
        """
        return Units(max((h.depth.value for h in headers), default=self.min_height.value))

    def _wrap(self, label: str, limit: Units) -> tuple[str, ...]:
        if limit.value <= 0:
            return ()
        return self.metrics.wrap(
            label,
            self.label_size,
            limit.value,
            bold=True,
            letter_spacing=self.label_tracking,
        )

    def _fits(self, lines: Sequence[str], limit: Units) -> bool:
        """Whether every line drawn really is inside ``limit``.

        The question `wrap` answers is "where do the breaks go", not "does it
        fit": it has to emit an over-wide word somewhere, and it chooses a line
        of its own. So the width is asked here, separately, of every line.
        """
        return bool(lines) and all(
            self.metrics.advance(
                line, self.label_size, bold=True, letter_spacing=self.label_tracking
            )
            <= limit.value
            for line in lines
        )
