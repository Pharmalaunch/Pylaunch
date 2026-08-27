"""SVG emission and the geometry ledger.

Two ledgers, and the second is the most important decision in the renderer.

**The element ledger** holds ``(layer, ordinal, xml)`` and is sorted at write
time.  Drawing order therefore stops being a property of the order functions
happen to be called in.  The prototype's approach -- a comment reading "drawn
last: never obscured by the flow overlay" -- is a claim no test can check; a
named layer constant is a fact one can assert.

**The geometry ledger** records every emitted glyph: its role, its rectangle, the
layer it sits on, its fill and opacity, its text, and how many primitives it
drew.  This is what makes eight visual gates computable rather than rhetorical.
The validator never re-derives what the renderer *should* have drawn -- it reads
what was actually emitted.  Without it, "the watermark is beneath the text" is
an assertion about source code; with it, it is a measurement.

**Memory.**  The prototype accumulated the whole document in a list and joined
it.  At a few thousand rooms with uncapped equipment blocks that is hundreds of
megabytes, and ``join`` briefly doubles it.  Here the XML streams to a file
handle as it is produced; only the ledger stays resident, and it holds
rectangles and short strings rather than markup.

**Escaping.**  Every text value and attribute goes through :func:`escape`.  A
skin is configuration, and configuration can come from a shared house-style
file, so a colour of ``red"/><script>`` must not be able to break out of an
attribute.  The schema also constrains those values by pattern; this is the
second line.
"""

from __future__ import annotations

from collections.abc import Iterator, Mapping, Sequence
from contextlib import contextmanager
from dataclasses import dataclass, field
from decimal import Decimal
from typing import Final, TextIO

from pharma_layout.errors import LimitExceeded, RenderError
from pharma_layout.model.geometry import Point, Rect
from pharma_layout.model.units import Units
from pharma_layout.render.ascii import fold

__all__ = ["LAYER", "Canvas", "LedgerEntry", "Role", "escape"]

#: Stacking order.  Named rather than implicit so a gate can assert that every
#: foreground element sits strictly above the watermark, which the spec requires
#: and which no amount of careful call ordering can prove.
LAYER: Final[Mapping[str, int]] = {
    "SHEET": 0,
    "BOUNDARY": 5,
    "SITE": 10,
    "CORRIDOR": 20,
    "CARD_SHADOW": 25,
    "CARD_FILL": 30,
    "WATERMARK": 34,
    # From here to CARD_TEXT the ranks follow §16d's sequence literally:
    # "local critical-zone overlays and boundaries; room doors, clean-side
    # doors, transfer openings, interlocks and shutters; true-scale equipment
    # physical footprints at approved coordinates; installed and service
    # envelope outlines where used; equipment pictogram marks, identifiers and
    # physical dimension annotations; room header and footer annotation bands".
    #
    # They did not, until `G39_LAYER_ORDER` was written and found five
    # inversions at once -- the critical zone over the doors, the doors over the
    # equipment, the annotation bands under the doors, and the vehicle routes
    # under the flows. Each rank had been chosen sensibly and locally, by
    # somebody reasoning about what should sit above what, and none had been
    # checked against the clause that already said.
    "CRITICAL": 38,
    "DOOR": 42,
    "SHUTTER": 44,
    "EQUIPMENT": 50,
    # Identifiers and dimension annotations are their own step in §16d, one
    # after the bodies. Sharing the bodies' rank made the order an accident of
    # the painter's call sequence rather than a property of the drawing.
    "EQUIPMENT_LABEL": 54,
    "CARD_CHROME": 58,
    "CARD_TEXT": 60,
    # The two traces sit on their own layers rather than sharing one. Not
    # decoration: §16n's panels filter by visibility alone, and a panel that
    # showed material flow and hid personnel flow would otherwise have to ask a
    # painter to draw selectively -- which is a painter that could redesign.
    "FLOW_MATERIAL": 70,
    "FLOW_PERSONNEL": 72,
    # §16d puts the vehicle routes after both flows: "material-flow streams
    # including branches and convergences; personnel flow including separate
    # ingress and egress routes; inbound and outbound vehicle routes".
    "ROUTE": 80,
    "LABEL": 100,
    "LEGEND": 110,
    "TITLE": 120,
}

#: Every glyph class a gate needs to reason about.  The spec enumerates the
#: mandated foreground elements; these are exactly those plus the decoration
#: they must not be obscured by.
Role = str

FOREGROUND_ROLES: Final[frozenset[str]] = frozenset(
    {
        "ROOM_TAG",
        "ZONE_LABEL",
        "ZONE_BADGE",
        "ROOM_NAME",
        "ROOM_DIM",
        "PRESSURE_ICON",
        "PRESSURE_LABEL",
        # Spelled to match what the card actually emits. It read ``EQUIP_LINE``
        # until the equipment detail block was built, so the role named here
        # existed on no glyph and the legibility gate silently covered seven
        # fields instead of eight.
        "EQUIPMENT_LINE",
    }
)

#: How much wider a route's casing is than the route itself.
#:
#: A ratio rather than a fixed width, so a heavier route gets a heavier casing
#: and the two stay in proportion at any scale. The reference drawing runs
#: between 1.7 and 2.9 times depending on the route class; two sits inside that
#: and needs no per-class table.
_HALO_RATIO: Final = Decimal(2)


def casing_width(stroke_width: Decimal) -> Decimal:
    """How wide the casing under a route of this weight is.

    A function rather than a constant read at two sites: the caller clearing the
    casing of what it may not paint over has to grow each obstacle by half this,
    and a caller working from a different number would clear the wrong strip.
    """
    return stroke_width * _HALO_RATIO


_ESCAPES: Final = str.maketrans(
    {"&": "&amp;", "<": "&lt;", ">": "&gt;", '"': "&quot;", "'": "&apos;"}
)


def escape(value: object) -> str:
    """XML-escape a value for use in text or an attribute."""
    return str(value).translate(_ESCAPES)


def fmt(value: Units | Decimal | int, places: int = 1) -> str:
    """Format a coordinate.

    The only number-to-string path in the renderer.  Everything arrives as
    ``Decimal``, so this is exact and platform-independent -- which is what makes
    byte-identical output achievable rather than aspirational.  A trailing
    ``.0`` is dropped because it costs bytes on every one of tens of thousands
    of coordinates and carries no information.
    """
    raw = value.value if isinstance(value, Units) else value
    quantised = Decimal(raw).quantize(Decimal(1).scaleb(-places))
    text = format(quantised, "f")
    if "." in text:
        text = text.rstrip("0").rstrip(".")
    return text or "0"


@dataclass(frozen=True, slots=True)
class LedgerEntry:
    """One emitted glyph, as the validator sees it."""

    role: Role
    rect: Rect
    layer: int
    ordinal: int
    fill: str | None = None
    opacity: Decimal | None = None
    text: str | None = None
    primitive_count: int = 1
    owner_id: str = ""
    sheet_id: str = ""

    @property
    def is_foreground(self) -> bool:
        return self.role in FOREGROUND_ROLES


@dataclass
class Canvas:
    """Accumulates SVG elements by layer and streams them to a handle.

    Not frozen: a canvas is a builder, used within one sheet and discarded.  The
    ledger it produces is what enters the model's world, and that is a tuple.
    """

    sheet_id: str
    width: Units
    height: Units
    max_bytes: int
    pretty: bool = False
    #: Set every run in capitals. Applied here, to the string itself, rather
    #: than with a `text-transform` rule: SVG viewers honour that property
    #: unevenly, and this file is a deliverable -- it gets embedded in File 1,
    #: printed and converted, and a case that appears in Chrome and nowhere
    #: else is worse than none. Safe only against a monospaced face, where case
    #: cannot change a string's width; the loader refuses the other pairing.
    upper: bool = False

    #: Layers this canvas is currently dropping, by their numeric rank.
    #:
    #: §16n's controlled reviewability panels "may filter visibility only" --
    #: never move, resize, regroup, reclassify or simplify. Filtering here rather
    #: than in each painter is what makes that true by construction: the painters
    #: run unchanged, over the same approved model, and the canvas declines to
    #: keep what the panel hides. A painter that could be *asked* to draw
    #: something differently is a painter that could redesign, which is the one
    #: thing a panel may not do.
    suppressed: frozenset[int] = frozenset()

    _elements: list[tuple[int, int, str]] = field(default_factory=list, repr=False)
    _ledger: list[LedgerEntry] = field(default_factory=list, repr=False)
    _defs: list[str] = field(default_factory=list, repr=False)
    _ordinal: int = 0
    _bytes: int = 0

    # ------------------------------------------------------------------ emit

    def _next(self) -> int:
        self._ordinal += 1
        return self._ordinal

    def add(self, layer: str, xml: str) -> int:
        """Queue one element on a named layer."""
        if layer not in LAYER:
            raise RenderError(
                "E-RND-001",
                f"Unknown layer {layer!r}.",
                remediation=f"Layers: {', '.join(sorted(LAYER))}",
                context={"layer": layer, "sheet": self.sheet_id},
            )
        self._bytes += len(xml)
        if self._bytes > self.max_bytes:
            raise LimitExceeded(
                "E-LIM-001",
                f"Sheet {self.sheet_id!r} exceeded the emitted-size ceiling.",
                limit_key="limits.max_svg_bytes",
                limit=self.max_bytes,
                observed=self._bytes,
                context={"sheet": self.sheet_id},
            )
        ordinal = self._next()
        # The ordinal is still issued: a suppressed element keeps its place in
        # the emission order, so a panel and the master plan cannot disagree
        # about which of two objects was drawn first.
        if LAYER[layer] not in self.suppressed:
            self._elements.append((LAYER[layer], ordinal, xml))
        return ordinal

    @property
    def ordinal(self) -> int:
        """The last ordinal issued.

        Read by a caller that records a *group* entry covering primitives it has
        already emitted -- a watermark is one logical element built from many
        shapes, and the coverage gate counts the groups.
        """
        return self._ordinal

    def record(self, entry: LedgerEntry) -> None:
        """Register a glyph for the gates to inspect.

        A suppressed glyph is not recorded, because it is not on the sheet. A
        gate reading the ledger of a panel is asking what a reader of that panel
        can see, and an entry for something invisible would be a lie in the one
        place the gates trust.
        """
        if entry.layer in self.suppressed:
            return
        self._ledger.append(entry)

    def define(self, xml: str) -> None:
        """Add a `<defs>` child, e.g. a marker. Emitted once, before anything else."""
        self._defs.append(xml)

    # -------------------------------------------------------------- drawing

    def rect(
        self,
        role: Role,
        r: Rect,
        *,
        layer: str,
        fill: str = "none",
        stroke: str | None = None,
        stroke_width: Decimal | None = None,
        radius: Decimal | None = None,
        opacity: Decimal | None = None,
        dash: str | None = None,
        owner_id: str = "",
    ) -> None:
        attrs = [
            f'x="{fmt(r.x)}"',
            f'y="{fmt(r.y)}"',
            f'width="{fmt(r.width)}"',
            f'height="{fmt(r.height)}"',
            f'fill="{escape(fill)}"',
        ]
        if radius is not None:
            attrs.append(f'rx="{fmt(radius)}"')
        if stroke:
            attrs.append(f'stroke="{escape(stroke)}"')
        if stroke_width is not None:
            attrs.append(f'stroke-width="{fmt(stroke_width, 2)}"')
        if dash:
            attrs.append(f'stroke-dasharray="{escape(dash)}"')
        if opacity is not None:
            attrs.append(f'opacity="{fmt(opacity, 2)}"')
        ordinal = self.add(layer, f"<rect {' '.join(attrs)}/>")
        self.record(
            LedgerEntry(
                role, r, LAYER[layer], ordinal, fill, opacity, None, 1, owner_id, self.sheet_id
            )
        )

    def shape(
        self,
        role: Role,
        kind: str,
        attrs: Sequence[tuple[str, str]],
        bounds: Rect,
        *,
        layer: str,
        fill: str = "none",
        stroke: str | None = None,
        stroke_width: Decimal | None = None,
        opacity: Decimal | None = None,
        owner_id: str = "",
    ) -> None:
        """Emit one already-resolved primitive from an icon recipe.

        The geometry arrives pre-computed because a recipe expresses every
        dimension as a fraction of its parent and the interpreter has already
        applied that. The ledger still records a bounding box, so a pictogram
        drawn over a mandated foreground field is as visible to the legibility
        gate as a misplaced card would be.
        """
        rendered = [f'{name}="{escape(value)}"' for name, value in attrs]
        rendered.append(f'fill="{escape(fill)}"')
        if stroke:
            rendered.append(f'stroke="{escape(stroke)}"')
        if stroke_width is not None:
            rendered.append(f'stroke-width="{fmt(stroke_width, 2)}"')
        if opacity is not None:
            rendered.append(f'opacity="{fmt(opacity, 2)}"')
        ordinal = self.add(layer, f"<{kind} {' '.join(rendered)}/>")
        self.record(
            LedgerEntry(
                role,
                bounds,
                LAYER[layer],
                ordinal,
                fill,
                opacity,
                None,
                1,
                owner_id,
                self.sheet_id,
            )
        )

    def text(
        self,
        role: Role,
        at: Point,
        content: str,
        *,
        layer: str,
        size: Decimal,
        fill: str,
        family: str,
        weight: str = "normal",
        anchor: str = "start",
        italic: bool = False,
        letter_spacing: Decimal | None = None,
        advance: Decimal | None = None,
        owner_id: str = "",
        verbatim: bool = False,
    ) -> None:
        """Emit a text run and record the box it occupies.

        ``verbatim`` exempts a run from the capitals treatment, for the values
        where case carries meaning rather than style. A dimension is the whole
        of that set today: ``2.5 x 1.5 m`` uppercased reads ``2.5 X 1.5 M``,
        and ``M`` is mega, not metres. It is also the value §20's dimension gate
        compares against the register character for character.

        ``advance`` is the measured width from the font-metrics table.  It is
        required for the ledger rectangle to be meaningful -- a contrast or
        collision gate reading a zero-width box would pass everything -- so a
        caller that has not measured its text is a defect rather than a
        tolerated shortcut.
        """
        if advance is None:
            raise RenderError(
                "E-RND-002",
                f"Text {content[:30]!r} was emitted without a measured width.",
                remediation="Measure the run against the font-metrics table before emitting; "
                "the ledger rectangle is what the legibility gates read.",
                context={"role": role, "sheet": self.sheet_id},
            )
        if self.upper and not verbatim:
            content = content.upper()
        # §16g: "Regardless of the bound face, every rendered string is first
        # folded to the ASCII repertoire under §5e so that an accented letter, a
        # typographic dash, a micro sign, a degree sign or a comparison glyph
        # can never silently disappear." Here rather than at each caller, so a
        # string cannot reach the drawing by a path that forgot -- and before
        # the ledger records it, so a gate sees the characters a plotter will
        # receive rather than the ones the code meant to send.
        content = fold(content)
        attrs = [
            f'x="{fmt(at.x)}"',
            f'y="{fmt(at.y)}"',
            f'font-size="{fmt(size, 2)}"',
            f'fill="{escape(fill)}"',
            f'font-family="{escape(family)}"',
        ]
        if weight != "normal":
            attrs.append(f'font-weight="{escape(weight)}"')
        if anchor != "start":
            attrs.append(f'text-anchor="{escape(anchor)}"')
        if italic:
            attrs.append('font-style="italic"')
        if letter_spacing is not None:
            attrs.append(f'letter-spacing="{fmt(letter_spacing, 2)}"')
        # SVG collapses runs of whitespace unless told not to. Three runs on
        # this sheet separate their fields with a double space either side of a
        # middot -- the title block's file note, its revision line and the scale
        # bar's caption -- and all three were drawn single-spaced. The measured
        # advance still counted the characters, so the ledger box ran up to 34
        # units wider than the ink and the containment gates were checking a
        # string the viewer never set. Declared only where it changes anything,
        # so the attribute does not land on eight hundred runs that share the
        # default's behaviour exactly.
        if "  " in content:
            attrs.append('xml:space="preserve"')
        ordinal = self.add(layer, f"<text {' '.join(attrs)}>{escape(content)}</text>")

        # Anchor determines which side of the point the run extends from, and
        # the ledger box has to match or every collision test is offset.
        left = {
            "start": at.x,
            "middle": at.x - Units(advance) / 2,
            "end": at.x - Units(advance),
        }[anchor]
        box = Rect(left, at.y - Units(size), Units(advance), Units(size) * Decimal("1.25"))
        self.record(
            LedgerEntry(
                role, box, LAYER[layer], ordinal, fill, None, content, 1, owner_id, self.sheet_id
            )
        )

    def path(
        self,
        role: Role,
        d: str,
        bounds: Rect,
        *,
        layer: str,
        stroke: str,
        stroke_width: Decimal,
        fill: str = "none",
        dash: str | None = None,
        marker_end: str | None = None,
        opacity: Decimal | None = None,
        owner_id: str = "",
        halo: str | None = None,
        halo_width: Decimal | None = None,
        halo_d: str | None = None,
    ) -> None:
        """Emit a stroked path, optionally over a casing of its own.

        ``halo`` draws a wider stroke of that colour immediately beneath, which
        is what keeps a route readable where it crosses a fill of similar value
        -- at a junction, which is exactly where a reader is trying to follow
        it.

        Emitted here rather than by the caller because the two must not be
        separable. A casing that outlived its route would be a pale line going
        somewhere no route goes, and a casing drawn *after* would erase the
        thing it exists to protect. It carries neither the dash nor the
        arrowhead: a dashed casing shows the background through its own gaps,
        and two arrowheads at one tip is a thicker arrow, not a clearer one.

        The casing is recorded under ``{role}_CASING`` rather than the route's
        own role, so a gate counting routes still counts routes. It used to be
        recorded nowhere, on the reasoning that it is decoration -- and the
        reasoning held for counting and failed for everything else. A casing is
        a stroke in the *page-ground colour*, emitted on the flow and route
        layers, which sit above equipment bodies and above every annotation on
        them. It does not decorate what it crosses; it erases it. Twenty-eight
        of them were drawn on the tracked facility and no gate could see one,
        because every gate reads the ledger.

        ``halo_d`` is the casing's own geometry where the caller has cleared it
        of something it may not paint over -- see `render/casing.py`. The casing
        is still emitted here, because a casing the caller could emit is a
        casing the caller could emit alone; only the geometry comes from
        outside. Cleared to nothing, no element is written: an empty path is
        still an element, and §16k counts elements.
        """
        cased = d if halo_d is None else halo_d
        if halo and cased:
            casing = [
                f'd="{escape(cased)}"',
                'fill="none"',
                f'stroke="{escape(halo)}"',
                f'stroke-width="{fmt(halo_width or casing_width(stroke_width), 2)}"',
                'stroke-linejoin="round"',
                'stroke-linecap="round"',
            ]
            ordinal = self.add(layer, f"<path {' '.join(casing)}/>")
            self.record(
                LedgerEntry(
                    f"{role}_CASING",
                    bounds,
                    LAYER[layer],
                    ordinal,
                    None,
                    None,
                    None,
                    1,
                    owner_id,
                    self.sheet_id,
                )
            )
        attrs = [
            f'd="{escape(d)}"',
            f'fill="{escape(fill)}"',
            f'stroke="{escape(stroke)}"',
            f'stroke-width="{fmt(stroke_width, 2)}"',
        ]
        if dash:
            attrs.append(f'stroke-dasharray="{escape(dash)}"')
        if marker_end:
            attrs.append(f'marker-end="url(#{escape(marker_end)})"')
        if opacity is not None:
            attrs.append(f'opacity="{fmt(opacity, 2)}"')
        attrs.append('stroke-linejoin="round"')
        ordinal = self.add(layer, f"<path {' '.join(attrs)}/>")
        self.record(
            LedgerEntry(
                role, bounds, LAYER[layer], ordinal, None, opacity, None, 1, owner_id, self.sheet_id
            )
        )

    @contextmanager
    def group(
        self,
        role: Role,
        bounds: Rect,
        *,
        layer: str,
        opacity: Decimal | None = None,
        owner_id: str = "",
    ) -> Iterator[list[str]]:
        """Collect primitives into one `<g>` and record how many it drew.

        The count matters: the spec treats a pictogram rendered as a single
        unstyled shape as identical to a missing one, so the watermark and
        illustrated-presentation gates check it.
        """
        parts: list[str] = []
        yield parts
        attr = f' opacity="{fmt(opacity, 2)}"' if opacity is not None else ""
        ordinal = self.add(layer, f"<g{attr}>{''.join(parts)}</g>")
        self.record(
            LedgerEntry(
                role,
                bounds,
                LAYER[layer],
                ordinal,
                None,
                opacity,
                None,
                len(parts),
                owner_id,
                self.sheet_id,
            )
        )

    # ------------------------------------------------------------- output

    def write(self, out: TextIO, *, background: str) -> int:
        """Stream the sheet, elements sorted by layer then emission order."""
        sep = "\n" if self.pretty else ""
        written = out.write(
            f'<svg xmlns="http://www.w3.org/2000/svg" width="{fmt(self.width)}" '
            f'height="{fmt(self.height)}" '
            f'viewBox="0 0 {fmt(self.width)} {fmt(self.height)}">{sep}'
        )
        if self._defs:
            written += out.write(f"<defs>{''.join(self._defs)}</defs>{sep}")
        written += out.write(
            f'<rect x="0" y="0" width="{fmt(self.width)}" height="{fmt(self.height)}" '
            f'fill="{escape(background)}"/>{sep}'
        )
        for _layer, _ordinal, xml in sorted(self._elements, key=lambda e: (e[0], e[1])):
            written += out.write(xml + sep)
        written += out.write("</svg>\n")
        return written

    @property
    def ledger(self) -> tuple[LedgerEntry, ...]:
        """Emitted glyphs in emission order, frozen for the validator."""
        return tuple(self._ledger)

    def entries_with_role(self, role: Role) -> tuple[LedgerEntry, ...]:
        return tuple(e for e in self._ledger if e.role == role)

    def foreground(self) -> tuple[LedgerEntry, ...]:
        return tuple(e for e in self._ledger if e.is_foreground)


@dataclass(frozen=True, slots=True)
class RenderedSheet:
    """One finished sheet: its bytes on disk plus what it drew."""

    sheet_id: str
    index: int
    width: Units
    height: Units
    path: str
    byte_count: int
    ledger: tuple[LedgerEntry, ...]

    def roles(self) -> Sequence[str]:
        return sorted({e.role for e in self.ledger})
