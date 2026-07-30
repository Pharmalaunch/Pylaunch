"""Drawing the zone-run headers, and the colour ramp that gives them meaning.

**The ramp is the point, not the decoration.** The sheet already spends colour
on one thing: the card fill and border encode Zone Class, which is cleanliness
grade. Where a room sits in the manufacturing sequence -- the single most
important fact about a process layout -- had no visual channel at all, so a
reader had to read room names in order to recover it. The spine takes that
channel. Its colour is interpolated across ``zones.spine_ramp`` by the zone's
position in ``zones.sequence``, so the run headers march through the ramp in
process order down the sheet, and a run out of sequence is visible as a colour
out of sequence.

**Interpolated rather than tabulated.** A colour per zone would be a second
table to keep in step with ``zones.sequence``, and the entry added last would
take whatever colour was free rather than the one its position earns -- which
is precisely the property that makes the ramp readable. Interpolation also
means the ramp holds for any number of zones without a fallback branch.
"""

from __future__ import annotations

from dataclasses import dataclass
from decimal import ROUND_HALF_UP, Decimal
from typing import Final

from pharma_layout.config.resolved import ResolvedConfig
from pharma_layout.errors import RenderError
from pharma_layout.layout.cells import line_box
from pharma_layout.layout.zones import RunHeader, RunSizer
from pharma_layout.metrics import FontMetrics
from pharma_layout.model.entities import ZoneRun
from pharma_layout.model.geometry import Point, Rect
from pharma_layout.model.units import Units
from pharma_layout.render.canvas import Canvas

__all__ = ["ZoneRunPainter", "ZoneRunStyle", "ZoneSpine", "ramp_colour"]

#: Cap-height fraction, matching the card's, so a header baseline and a card
#: baseline are computed by one rule.
_CAP_RATIO: Final = Decimal("0.72")
_CHANNELS: Final = 3


def ramp_colour(stops: tuple[str, ...], position: Decimal) -> str:
    """A colour from a multi-stop ramp at ``position`` in ``0..1``.

    Interpolated channel by channel in sRGB with exact decimal arithmetic, so
    the same zone yields the same six hex digits on every platform -- the sheet
    is required to be byte-identical, and a float here would put that at the
    mercy of the last bit of a division.
    """
    if len(stops) < _CHANNELS - 1:
        raise RenderError(
            "E-RND-008",
            f"`zones.spine_ramp` has {len(stops)} stop(s); a ramp needs at least two.",
            remediation="Give the ramp a start and an end colour. A single stop is a flat "
            "fill, which would state that every zone sits at the same point in the process.",
            context={"stops": len(stops)},
        )
    clamped = min(max(position, Decimal(0)), Decimal(1))
    scaled = clamped * Decimal(len(stops) - 1)
    lower = min(int(scaled), len(stops) - 2)
    fraction = scaled - Decimal(lower)
    left, right = _channels(stops[lower]), _channels(stops[lower + 1])
    mixed = (
        (a + (b - a) * fraction).quantize(Decimal(1), rounding=ROUND_HALF_UP)
        for a, b in zip(left, right, strict=True)
    )
    return "#" + "".join(f"{int(c):02X}" for c in mixed)


def _channels(colour: str) -> tuple[Decimal, Decimal, Decimal]:
    text = colour.lstrip("#")
    if len(text) != _CHANNELS * 2:
        raise RenderError(
            "E-RND-009",
            f"Ramp stop {colour!r} is not a six-digit hex colour.",
            remediation="Write stops as #RRGGBB. The schema constrains the pattern; reaching "
            "this means a skin or override supplied a shorthand form.",
            context={"colour": colour},
        )
    return (
        Decimal(int(text[0:2], 16)),
        Decimal(int(text[2:4], 16)),
        Decimal(int(text[4:6], 16)),
    )


@dataclass(frozen=True, slots=True)
class ZoneSpine:
    """A zone's place in the process, and the colour that states it.

    Shared by the header and the Legend so the two cannot key different
    colours -- a legend swatch that does not match the mark on the drawing is
    the failure §18c's cross-reference exists to prevent.
    """

    order: tuple[str, ...]
    stops: tuple[str, ...]

    @classmethod
    def from_config(cls, config: ResolvedConfig) -> ZoneSpine:
        return cls(
            order=tuple(str(z) for z in config.seq("zones.sequence")),
            stops=tuple(str(c) for c in config.seq("zones.spine_ramp")),
        )

    @property
    def total(self) -> int:
        return len(self.order)

    def colour(self, ordinal: int) -> str:
        """The spine colour for the zone at ``ordinal``, counted from one."""
        if self.total <= 1:
            return ramp_colour(self.stops, Decimal(0))
        return ramp_colour(self.stops, Decimal(ordinal - 1) / Decimal(self.total - 1))


@dataclass(frozen=True, slots=True)
class ZoneRunStyle:
    ink: str
    ink_muted: str
    paper: str
    sans: str


@dataclass(frozen=True, slots=True)
class ZoneRunPainter:
    """Draws one zone-run header over the cards it names."""

    sizer: RunSizer
    spine: ZoneSpine
    tint: Decimal
    metrics: FontMetrics

    @classmethod
    def from_config(cls, config: ResolvedConfig, metrics: FontMetrics) -> ZoneRunPainter:
        return cls(
            sizer=RunSizer.from_config(config, metrics),
            spine=ZoneSpine.from_config(config),
            tint=config.decimal("zone_runs.tint_opacity"),
            metrics=metrics,
        )

    def paint(self, canvas: Canvas, run: ZoneRun, box: Rect, *, style: ZoneRunStyle) -> None:
        """Tint, label, stage note and spine, in that order.

        The header is measured against the band it was *given*, not against the
        one the sizer would compute in isolation: layout took the deepest header
        in the row and gave every run in that row the same depth, so the label
        wraps against the run's own width while sitting on the row's shared
        baseline.
        """
        colour = self.spine.colour(run.ordinal)
        header = self.sizer.header(
            run.zone, run.ordinal, box.width, row=run.row if run.leads_row else 0
        )
        spine_h = self.sizer.spine
        spine_top = box.bottom - self.sizer.spine_inset - spine_h

        canvas.rect(
            "ZONE_RUN_BAND",
            Rect(box.x, box.y, box.width, spine_top - box.y),
            layer="CORRIDOR",
            fill=colour,
            stroke="none",
            radius=Decimal(3),
            opacity=self.tint,
            owner_id=run.zone,
        )
        canvas.rect(
            "ZONE_RUN_SPINE",
            Rect(box.x, spine_top, box.width, spine_h),
            layer="LABEL",
            fill=colour,
            stroke="none",
            radius=spine_h.value / Decimal(2),
            owner_id=run.zone,
        )

        band = line_box(self.sizer.label_size)
        top = spine_top - band * len(header.label_lines)
        left = box.x + self.sizer.pad + self._row_tab(canvas, header, box, top, colour, style=style)
        for index, line in enumerate(header.label_lines):
            canvas.text(
                "ZONE_RUN_LABEL",
                Point(left, _baseline(top + band * index, self.sizer.label_size)),
                line,
                layer="LABEL",
                size=self.sizer.label_size,
                fill=style.ink,
                family=style.sans,
                weight="bold",
                letter_spacing=self.sizer.label_tracking,
                advance=self.metrics.advance(
                    line,
                    self.sizer.label_size,
                    bold=True,
                    letter_spacing=self.sizer.label_tracking,
                ),
                owner_id=run.zone,
            )
        if header.ordinal_text:
            canvas.text(
                "ZONE_RUN_ORDINAL",
                Point(box.right - self.sizer.pad, _baseline(top, self.sizer.label_size)),
                header.ordinal_text,
                layer="LABEL",
                size=self.sizer.ordinal_size,
                fill=style.ink_muted,
                family=style.sans,
                weight="bold",
                anchor="end",
                letter_spacing=self.sizer.ordinal_tracking,
                advance=self.metrics.advance(
                    header.ordinal_text,
                    self.sizer.ordinal_size,
                    bold=True,
                    letter_spacing=self.sizer.ordinal_tracking,
                ),
                owner_id=run.zone,
            )

    def _row_tab(
        self,
        canvas: Canvas,
        header: RunHeader,
        box: Rect,
        top: Units,
        colour: str,
        *,
        style: ZoneRunStyle,
    ) -> Units:
        """The row's number, on the leading run of that row. Returns the width taken.

        It sits here rather than in a spine down the sheet's left margin
        because that margin is not free: the inbound truck route has to cross
        it to reach Material Reception's shutter, so a full-height spine would
        run straight through the route on the two rows where they meet.
        Skipping those rows would be a silent omission, and widening the margin
        does not help -- the route crosses whatever gutter there is. The left
        edge of the row's first header is the same place a reader's eye enters
        the row, and it is clear on every row by construction.
        """
        if not header.row_tab:
            return Units(Decimal(0))
        size = self.sizer.ordinal_size
        text = self.metrics.advance(
            header.row_tab, size, bold=True, letter_spacing=self.sizer.tab_tracking
        )
        pill = Rect(
            box.x + self.sizer.pad,
            top,
            Units(text) + self.sizer.tab_pad * Decimal(2),
            line_box(self.sizer.label_size),
        )
        canvas.rect(
            "ZONE_RUN_ROW_TAB",
            pill,
            layer="LABEL",
            fill=colour,
            stroke="none",
            radius=Decimal(3),
            owner_id=header.row_tab,
        )
        canvas.text(
            "ZONE_RUN_ROW_TAB_TEXT",
            Point(
                pill.x + self.sizer.tab_pad + Units(self.sizer.tab_tracking) / Decimal(2),
                _baseline(top, size),
            ),
            header.row_tab,
            layer="LABEL",
            size=size,
            fill=style.paper,
            family=style.sans,
            weight="bold",
            letter_spacing=self.sizer.tab_tracking,
            advance=text,
            owner_id=header.row_tab,
        )
        return self.sizer.tab_width(header.row_tab)


def _baseline(top: Units, size: Decimal) -> Units:
    """Baseline optically centring ``size`` type in its own line box."""
    box = line_box(size)
    return top + (box + Units(size * _CAP_RATIO)) / Decimal(2)
