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

from dataclasses import dataclass
from decimal import Decimal
from typing import Final

from pharma_layout.model.units import CONTEXT

__all__ = ["HELVETICA", "FontMetrics"]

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


@dataclass(frozen=True, slots=True)
class FontMetrics:
    """Advance widths for one font stack."""

    name: str
    widths: tuple[tuple[str, int], ...]
    fallback: int
    bold_factor: Decimal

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
        self, text: str, size: Decimal, limit: Decimal, ellipsis: str = "…", *, bold: bool = False
    ) -> str:
        """Shorten to fit, appending the ellipsis only if something was cut.

        Measures as it goes rather than estimating a character count: a run of
        capitals is nearly twice the width of the same number of lowercase
        letters, so a character-count cut overflows on one and wastes space on
        the other.
        """
        if self.advance(text, size, bold=bold) <= limit:
            return text
        mark = self.advance(ellipsis, size, bold=bold)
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


HELVETICA: Final = FontMetrics.helvetica()
