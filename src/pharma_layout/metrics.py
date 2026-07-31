"""Text measurement.

Card layout depends on knowing how wide a run of text will be. Two things go
wrong without a real measurement: a topline silently overflows its card, and the
geometry ledger records boxes that do not match what a viewer draws, which makes
every collision and contrast gate meaningless.

The table below is Helvetica's advance widths in units per 1000 em -- the metrics
the sans-serif stacks used by both skins resolve to closely enough for layout
decisions. It is embedded rather than read from a font file because the
measurement must be identical on every machine: resolving an actual font would
make output depend on what is installed, which is a reproducibility hole.

**Known limits, stated rather than hidden.** Bold is approximated by a factor
rather than a second table; kerning pairs are ignored; and a codepoint outside
the table falls back to the average advance. For Latin mixed-case text at card
sizes this is accurate to a few per cent, which is enough to decide whether a
run fits. Where a decision is marginal the layout errs toward abbreviating,
because a shortened label is a cosmetic loss and an overflowing one is a defect.
"""

from __future__ import annotations

from collections.abc import Mapping
from dataclasses import dataclass, replace
from decimal import Decimal
from typing import Final

from pharma_layout.config.resolved import ResolvedConfig
from pharma_layout.errors import ConfigError
from pharma_layout.model.units import CONTEXT

__all__ = ["HELVETICA", "JETBRAINS_MONO", "FontMetrics", "metrics_for"]

_EM: Final = Decimal(1000)

# Advance widths, units per 1000 em.
_WIDTHS: Final[dict[str, int]] = {
    " ": 278,
    "!": 278,
    '"': 355,
    "#": 556,
    "$": 556,
    "%": 889,
    "&": 667,
    "'": 191,
    "(": 333,
    ")": 333,
    "*": 389,
    "+": 584,
    ",": 278,
    "-": 333,
    ".": 278,
    "/": 278,
    "0": 556,
    "1": 556,
    "2": 556,
    "3": 556,
    "4": 556,
    "5": 556,
    "6": 556,
    "7": 556,
    "8": 556,
    "9": 556,
    ":": 278,
    ";": 278,
    "<": 584,
    "=": 584,
    ">": 584,
    "?": 556,
    "@": 1015,
    "A": 667,
    "B": 667,
    "C": 722,
    "D": 722,
    "E": 667,
    "F": 611,
    "G": 778,
    "H": 722,
    "I": 278,
    "J": 500,
    "K": 667,
    "L": 556,
    "M": 833,
    "N": 722,
    "O": 778,
    "P": 667,
    "Q": 778,
    "R": 722,
    "S": 667,
    "T": 611,
    "U": 722,
    "V": 667,
    "W": 944,
    "X": 667,
    "Y": 667,
    "Z": 611,
    "[": 278,
    "\\": 278,
    "]": 278,
    "^": 469,
    "_": 556,
    "`": 333,
    "a": 556,
    "b": 556,
    "c": 500,
    "d": 556,
    "e": 556,
    "f": 278,
    "g": 556,
    "h": 556,
    "i": 222,
    "j": 222,
    "k": 500,
    "l": 222,
    "m": 833,
    "n": 556,
    "o": 556,
    "p": 556,
    "q": 556,
    "r": 333,
    "s": 500,
    "t": 278,
    "u": 556,
    "v": 500,
    "w": 722,
    "x": 500,
    "y": 500,
    "z": 500,
    "{": 334,
    "|": 260,
    "}": 334,
    "~": 584,
    # Characters the drawing actually uses beyond ASCII.
    "·": 278,  # middle dot, used as a separator
    "—": 1000,  # em dash
    "\u2013": 556,  # en dash
    "…": 1000,  # ellipsis, the detail-block shortening marker
    "\u00d7": 584,  # multiplication sign, used in dimension strings
    "°": 400,
    "↑": 584,
    "↓": 584,
    "↔": 584,
    "⇈": 584,  # pressure arrows
    "▪": 556,  # detail-block bullet
    "⬚": 900,  # dotted square, the room-footprint mark on the card footer
}

_FALLBACK: Final = 556  # the modal advance; used for an unmapped codepoint
#: Advance of every JetBrains Mono glyph, in units of a 1000-unit em. Measured
#: off the shipped WOFF2 files at both weights; the face is monospaced, so this
#: single number is the whole table.
_MONO_ADVANCE: Final = 600


@dataclass(frozen=True, slots=True)
class FontMetrics:
    """Advance widths for one font stack."""

    name: str
    widths: tuple[tuple[str, int], ...]
    fallback: int
    bold_factor: Decimal
    #: The mark `truncate` appends when it cuts. Carried here rather than left
    #: as a call-site default because `format.ellipsis` is configurable and was
    #: being ignored: every caller took the hardcoded default, so setting the
    #: key in a skin changed nothing at all.
    ellipsis: str = "…"

    @classmethod
    def helvetica(cls) -> FontMetrics:
        return cls(
            name="helvetica",
            widths=tuple(sorted(_WIDTHS.items())),
            fallback=_FALLBACK,
            # Helvetica-Bold runs about 6% wider than the regular face across
            # mixed-case text. A factor rather than a second table: the error is
            # well under the margin any layout decision here turns on.
            bold_factor=Decimal("1.06"),
        )

    @property
    def is_monospace(self) -> bool:
        """Whether every glyph advances the same width.

        The table is empty for a monospaced face because there is nothing to
        vary, so ``fallback`` answers for every character. What this enables is
        setting the sheet in capitals: in a monospaced face case cannot change
        a string's width, and in a proportional one it changes it by about a
        third -- which would put every wrap, card and column out by that much.
        """
        return not self.widths

    def _table(self) -> dict[str, int]:
        return dict(self.widths)

    def advance(
        self, text: str, size: Decimal, *, bold: bool = False, letter_spacing: Decimal | None = None
    ) -> Decimal:
        """Width of ``text`` at ``size``, in the same units as ``size``.

        Letter spacing is added per gap rather than per character -- SVG applies
        it between glyphs, so an n-character run has n-1 gaps. Getting that
        wrong overstates a spaced label by a full character, which on a corridor
        band label is the difference between fitting and not.
        """
        table = self._table()
        total = sum(table.get(ch, self.fallback) for ch in text)
        width = CONTEXT.divide(CONTEXT.multiply(Decimal(total), size), _EM)
        if bold:
            width = CONTEXT.multiply(width, self.bold_factor)
        if letter_spacing is not None and len(text) > 1:
            width = CONTEXT.add(width, CONTEXT.multiply(letter_spacing, Decimal(len(text) - 1)))
        return width

    def truncate(
        self,
        text: str,
        size: Decimal,
        limit: Decimal,
        ellipsis: str | None = None,
        *,
        bold: bool = False,
    ) -> str:
        """Shorten to fit, appending the ellipsis only if something was cut.

        ``ellipsis`` defaults to the configured mark rather than to a literal,
        so `format.ellipsis` reaches the drawing.

        Measures as it goes rather than estimating a character count: a run of
        capitals is nearly twice the width of the same number of lowercase
        letters, so a character-count cut overflows on one and wastes space on
        the other.

        **The result always fits ``limit``, and is empty when nothing does.**
        A box narrower than the ellipsis used to get the ellipsis anyway, which
        is the overflow this method exists to prevent: at size 5 into a 1-unit
        limit it returned a 5-unit mark, wider than the text it replaced. There
        is no legible content for a box that narrow, so nothing is drawn and the
        containment gates read an honest empty rectangle instead of a passing
        one that overhangs.
        """
        ellipsis = self.ellipsis if ellipsis is None else ellipsis
        if self.advance(text, size, bold=bold) <= limit:
            return text
        mark = self.advance(ellipsis, size, bold=bold)
        if mark > limit:
            return ""
        budget = limit - mark
        if budget <= 0:
            return ellipsis
        table = self._table()
        used = Decimal(0)
        for i, ch in enumerate(text):
            step = CONTEXT.divide(
                CONTEXT.multiply(Decimal(table.get(ch, self.fallback)), size), _EM
            )
            if bold:
                step = CONTEXT.multiply(step, self.bold_factor)
            if used + step > budget:
                return text[:i].rstrip() + ellipsis
            used += step
        return text + ellipsis

    def wrap(
        self,
        text: str,
        size: Decimal,
        limit: Decimal,
        *,
        bold: bool = False,
        letter_spacing: Decimal | None = None,
    ) -> tuple[str, ...]:
        """Break text into lines that each fit ``limit``, losing nothing.

        The card's Room Name is reproduced verbatim and never abbreviated, so
        when it does not fit the width it has to wrap rather than shorten --
        the width encodes the room's real footprint and may not be widened to
        compensate, but the height may extend. Truncating instead is not a
        cosmetic loss: two change rooms differing only in their closing words
        render identical, which is a drawing that lies.

        A single word longer than the limit is emitted whole on its own line.
        Splitting it would reintroduce the ambiguity wrapping exists to avoid.

        ``letter_spacing`` has to be passed here and not applied afterwards. A
        tracked label -- the zone line is set at 1.2 units of tracking -- gains
        roughly a character of width every twenty, so wrapping the untracked
        string and drawing the tracked one overflows the card by exactly the
        amount the tracking added.
        """
        words = text.split()
        if not words:
            return ()
        lines: list[str] = []
        current = words[0]
        for word in words[1:]:
            candidate = f"{current} {word}"
            if self.advance(candidate, size, bold=bold, letter_spacing=letter_spacing) <= limit:
                current = candidate
            else:
                lines.append(current)
                current = word
        lines.append(current)
        return tuple(lines)

    def fits(self, text: str, size: Decimal, limit: Decimal, *, bold: bool = False) -> bool:
        return self.advance(text, size, bold=bold) <= limit

    @classmethod
    def jetbrains_mono(cls) -> FontMetrics:
        """JetBrains Mono, whose metrics need no table at all.

        Every glyph in it advances exactly 600 units of a 1000-unit em, at both
        weights -- measured off the shipped files rather than taken on trust.
        So this is not an approximation of the face the way the Helvetica table
        is an approximation of Helvetica: a wrap computed here is the wrap the
        drawing gets, to the unit, for every string.

        ``bold_factor`` is 1 for the same reason. Bold Helvetica runs about six
        per cent wider than regular and the table corrects for it; bold
        JetBrains Mono is the same width, and applying a correction would make
        every bold run measure six per cent too wide.
        """
        return cls(name="jetbrains-mono", widths=(), fallback=_MONO_ADVANCE, bold_factor=Decimal(1))


HELVETICA: Final = FontMetrics.helvetica()
JETBRAINS_MONO: Final = FontMetrics.jetbrains_mono()

#: The tables by the name configuration selects them with.
_TABLES: Final[Mapping[str, FontMetrics]] = {
    "helvetica": HELVETICA,
    "jetbrains-mono": JETBRAINS_MONO,
}


def metrics_for(config: ResolvedConfig) -> FontMetrics:
    """The metrics table matching the typeface the sheet is actually set in.

    Read from configuration rather than defaulted, and read by layout and by
    the renderer through this one function, because the two measuring against
    different tables is not a cosmetic difference -- it is every wrap, every
    card width and every column boundary computed for a face the drawing does
    not use. The containment gates would catch it, which is the point: they
    would catch it as hundreds of overruns rather than as one wrong constant.
    """
    name = config.text("palette.metrics")
    try:
        table = _TABLES[name]
    except KeyError:
        raise ConfigError(
            "E-CFG-014",
            f"`palette.metrics` names {name!r}, which has no advance-width table.",
            remediation=f"Use one of: {', '.join(sorted(_TABLES))}. The value has to match the "
            "family `palette.sans` and `palette.serif` actually name, or the sheet is laid out "
            "for one typeface and drawn in another.",
            context={"metrics": name},
        ) from None
    return replace(table, ellipsis=str(config.text("format.ellipsis")))
