"""Folding every drawn string to ASCII, because a glyph may not be there.

§16g:

    Regardless of the bound face, every rendered string is first folded to the
    ASCII repertoire under §5e so that an accented letter, a typographic dash, a
    micro sign, a degree sign or a comparison glyph can never silently disappear

"Silently" is the operative word. A missing glyph does not announce itself: it
renders as a blank, a box, or nothing at all, and the sentence around it still
reads as though it says what it says. A room name that loses its accent is
readable; one that loses a character to a blank is a different name.

**Regardless of the bound face**, which §16g states twice over. This build
embeds its own face and could in principle prove a glyph available, and §5e
allows keeping the original "where the render path can prove the glyph is
available". §16g does not: it folds first and asks afterwards. The register
workbooks keep the unfolded original, which is where §5e says full character
support lives.

**Applied at the canvas, not at each caller.** One choke point, so a string
cannot reach the drawing by a path that forgot -- and the ledger records the
folded text, so a gate reading the ledger sees the characters a plotter will
actually receive rather than the ones the code meant to send.

**What this does not do.** §16g also says "symbols, arrowheads, pressure icons,
pictogram marks, door swings, shutters, vehicles, utility marks and site marks
are drawn geometry, never font glyphs". Folding a symbol would turn it into a
letter, which is worse than losing it. Those are drawn, and the one that was not
-- a dotted square standing for the room footprint -- is now a drawn rectangle.
"""

from __future__ import annotations

import unicodedata
from typing import Final

__all__ = ["fold", "is_ascii"]

#: Characters with no useful compatibility decomposition, mapped by hand.
#:
#: `unicodedata.normalize("NFKD", ...)` handles the large majority -- accented
#: letters decompose to a base letter plus a combining mark, the micro sign to a
#: Greek mu, ligatures to their letters -- but a middle dot, a section sign and
#: an en dash all decompose to themselves. Those are exactly the characters this
#: drawing actually uses, so the table is short and every entry is a character
#: measured on a real sheet rather than a guess at what might turn up.
_EXPLICIT: Final[dict[str, str]] = {
    "\u00b7": "-",  # MIDDLE DOT -- the separator in every banner and status line
    "\u00a7": "SEC ",  # SECTION SIGN -- "SEC 16e" reads; "S16e" does not
    "\u2026": "...",  # HORIZONTAL ELLIPSIS
    "\u2013": "-",  # EN DASH
    "\u2014": "-",  # EM DASH
    "\u2018": "'",  # LEFT SINGLE QUOTATION MARK
    "\u2019": "'",  # RIGHT SINGLE QUOTATION MARK
    "\u201c": '"',  # LEFT DOUBLE QUOTATION MARK
    "\u201d": '"',  # RIGHT DOUBLE QUOTATION MARK
    "\u00d7": "x",  # MULTIPLICATION SIGN -- in a dimension pair
    "\u00b0": " deg",  # DEGREE SIGN
    "\u2264": "<=",  # LESS-THAN OR EQUAL TO
    "\u2265": ">=",  # GREATER-THAN OR EQUAL TO
    "\u00b1": "+/-",  # PLUS-MINUS SIGN
    "\u2032": "'",  # PRIME
    "\u2033": '"',  # DOUBLE PRIME
    # Latin letters that do not decompose, because they are letters in their own
    # right rather than a base plus an accent. Every one of these was dropped
    # before it was listed -- `Wei\u00df` came out `Wei`, which is the silent
    # disappearance §16g is written against, and it is a name a reader would
    # then fail to find in the register.
    "\u00df": "ss",  # LATIN SMALL LETTER SHARP S
    "\u00e6": "ae",  # LATIN SMALL LETTER AE
    "\u00c6": "AE",
    "\u0153": "oe",  # LATIN SMALL LIGATURE OE
    "\u0152": "OE",
    "\u00f8": "o",  # LATIN SMALL LETTER O WITH STROKE
    "\u00d8": "O",
    "\u0111": "d",  # LATIN SMALL LETTER D WITH STROKE
    "\u0110": "D",
    "\u0142": "l",  # LATIN SMALL LETTER L WITH STROKE
    "\u0141": "L",
    "\u00fe": "th",  # LATIN SMALL LETTER THORN
    "\u00de": "TH",
    "\u00f0": "d",  # LATIN SMALL LETTER ETH
    "\u00d0": "D",
    "\u0131": "i",  # LATIN SMALL LETTER DOTLESS I
}


def fold(text: str) -> str:
    """The ASCII form of one drawn string.

    Decomposition first, then the explicit table, then anything still outside
    the repertoire is dropped. Dropping is the last resort and not the first:
    a character that can become a letter should, because the difference between
    "Muller" and "Mller" is a name a reader can still match to a record.
    """
    if text.isascii():
        return text
    out: list[str] = []
    for char in unicodedata.normalize("NFKD", text):
        if char.isascii():
            out.append(char)
        elif char in _EXPLICIT:
            out.append(_EXPLICIT[char])
        elif unicodedata.combining(char):
            continue
        else:
            folded = unicodedata.normalize("NFKD", _EXPLICIT.get(char, ""))
            out.append("".join(c for c in folded if c.isascii()))
    return "".join(out)


def is_ascii(text: str) -> bool:
    """Whether a string needs no folding. The gate's question, named."""
    return text.isascii()
