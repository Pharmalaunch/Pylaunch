"""Cell text: whitespace, and the three states a cell can be in.

A shared primitive rather than part of any stage. Both ingest (matching header
slugs) and normalize (classifying cell values) need it, so it sits at the root
alongside errors and digest; the stage-import guard flagged the layering
violation when it briefly lived under normalize/.

The three-state distinction is the single most consequential decision in
ingest, and it is the fix for a defect that silently discarded a third of a
real column.

A `Differential Pressure Requirement` cell reading ``N/A`` is not missing data.
It is a person stating that no differential applies -- a sourced answer that
should resolve to the Ambient regime and satisfy the completeness gate. The
prototype lost that in two steps: pandas' default NA handling turned the string
``"N/A"`` into ``float('nan')``, and then ``str(nan or "")`` returned the literal
``"nan"`` (NaN being truthy), which matched no pattern. Forty-five of one
workbook's hundred and twenty rows became untraceable that way, and the
pressure gate failed on rows that were correctly filled in.

So:

``ABSENT``
    Nothing was written. May legitimately reach a completeness gate.

``NOT_APPLICABLE``
    Someone wrote ``N/A``, ``-``, ``Nil``. A positive statement, sourced and
    attributable, distinct from silence.

``PRESENT``
    A value.

The sentinel vocabulary is configuration rather than a literal here, because
what counts as "deliberately blank" varies between houses.
"""

from __future__ import annotations

import math
import re
import unicodedata
from dataclasses import dataclass
from decimal import Decimal, InvalidOperation
from enum import StrEnum, unique
from typing import Final

__all__ = [
    "Cell",
    "CellState",
    "classify",
    "norm",
    "parse_quantity",
    "shorten",
    "slug",
    "split_tokens",
]

_WHITESPACE: Final = re.compile(r"\s+")

#: A quantity as a spreadsheet writes it: thousands separators, a trailing
#: ".0" from a float round trip, a unit the column heading already gave.
_NUMBER: Final = re.compile(r"-?\d[\d,]*(?:\.\d+)?(?:[eE][+-]?\d+)?")


def parse_quantity(text: str | None) -> Decimal | None:
    """The leading number in a cell, or ``None`` when there is not one.

    Tolerant on purpose. ``Annual Production`` reaches here as ``33000000``,
    ``33,000,000``, ``3.3e7`` or ``33000000.0`` depending on which of three
    sources wrote it, and every one of those is the same number. What it will
    not do is guess: a cell with no digits returns ``None`` and the caller
    records a gap, rather than a zero that would sum silently into a total.

    Lives here beside the other readings of a spreadsheet cell rather than with
    the planning model that first needed it: the tier model reads quantities
    too, and a shared helper reached through a document-writing package would
    make that package a dependency of things that write no documents.
    """
    if text is None:
        return None
    match = _NUMBER.search(text)
    if match is None:
        return None
    try:
        return Decimal(match.group().replace(",", ""))
    except InvalidOperation:  # pragma: no cover - the pattern admits only numerals
        return None

# Unicode separators and non-breaking spaces arrive from spreadsheets more often
# than one would like; normalising them here stops a header failing to match its
# alias for a reason nobody can see in a diff.
_TRANSLATE: Final = {
    0x00A0: " ",  # no-break space
    0x2007: " ",  # figure space
    0x202F: " ",  # narrow no-break space
    0x200B: None,  # zero-width space
    0xFEFF: None,  # byte-order mark
}


@unique
class CellState(StrEnum):
    ABSENT = "ABSENT"
    NOT_APPLICABLE = "NOT_APPLICABLE"
    PRESENT = "PRESENT"


@dataclass(frozen=True, slots=True)
class Cell:
    """A source cell with its state made explicit.

    ``text`` is ``None`` only when ``ABSENT``. For ``NOT_APPLICABLE`` the
    original wording is kept: it is what the room's provenance will cite, and
    "the sheet said N/A" is a better audit trail than "nothing was found".
    """

    state: CellState
    text: str | None
    raw: str | None

    @property
    def is_present(self) -> bool:
        return self.state is CellState.PRESENT

    @property
    def is_absent(self) -> bool:
        return self.state is CellState.ABSENT

    @property
    def value_or_none(self) -> str | None:
        """The text where one was written, else ``None``.

        Deliberately collapses NOT_APPLICABLE to its wording rather than to
        ``None``: a caller that only wants "was anything written" should ask
        :attr:`is_absent`, so the two states cannot be conflated by accident.
        """
        return self.text


def norm(value: object) -> str:
    """Collapse whitespace and normalise unicode, returning ``""`` for nothing.

    ``NFKC`` folds the compatibility forms spreadsheets produce -- a full-width
    parenthesis, a ligature -- so two headers that look identical compare
    identical.

    A float NaN is treated as nothing. The reader is configured so pandas never
    produces one, but this is the funnel every cell passes through, and
    ``str(nan)`` is the string ``"nan"`` -- which is precisely the defect this
    module exists to prevent, one layer further down. Closing it here means a
    future caller reading a frame some other way cannot reintroduce it.
    """
    if value is None:
        return ""
    if isinstance(value, float) and math.isnan(value):
        return ""
    text = value if isinstance(value, str) else str(value)
    text = unicodedata.normalize("NFKC", text).translate(_TRANSLATE)
    return _WHITESPACE.sub(" ", text).strip()


def classify(value: object, not_applicable: frozenset[str]) -> Cell:
    """Sort a raw cell into one of the three states.

    ``not_applicable`` is compared case-insensitively against the normalised
    text, so ``N/A``, ``n/a`` and ``N/A `` are one thing.
    """
    raw = None if value is None else str(value)
    text = norm(value)
    if not text:
        return Cell(CellState.ABSENT, None, raw)
    if text.casefold() in not_applicable:
        return Cell(CellState.NOT_APPLICABLE, text, raw)
    return Cell(CellState.PRESENT, text, raw)


def slug(text: object) -> str:
    """Reduce a header to a comparison key.

    Case-folded, accent-stripped, non-alphanumerics removed. That is what lets
    ``Contact Product? (Yes/No)``, ``Option (1/2/3)`` and
    ``Ingredient Names or Input Material`` resolve to canonical fields without a
    branch per schema family -- and what makes column *order* irrelevant, which
    matters because one supplied workbook moves the option column from position
    38 to position 4.
    """
    normalised = unicodedata.normalize("NFKD", norm(text).casefold())
    stripped = "".join(c for c in normalised if not unicodedata.combining(c))
    return re.sub(r"[^a-z0-9]+", "", stripped)


def split_tokens(text: str, delimiter: str = ",", *, paren_aware: bool = True) -> tuple[str, ...]:
    """Split a multi-value cell, respecting bracketed groups.

    Real utility cells read
    ``Purified Water/WFI (as applicable), Clean/Compressed Air,
    Nitrogen (inerting, as applicable), Electrical Power``.

    A naive split on the comma yields five fragments from four utilities, one of
    them the string ``" as applicable)"``. Tracking bracket depth costs a few
    lines and produces the right four.

    **``delimiter`` is a set of characters, not one character.** §18 fixes the
    set as semicolon, vertical bar and newline for every list role, with comma
    additionally where the role is declared one. A single-character value still
    behaves exactly as it did, so this widened without breaking anything --
    but it is why a real utilities cell reading
    ``Electrical 415 V/3-ph; WFI; clean steam; chilled water`` came back as one
    token: the configured set was the comma alone, and that cell has none.
    """
    seps = set(delimiter)
    if not paren_aware:
        return tuple(
            part for raw in _split_on_any(text, seps) if (part := norm(raw))
        )

    tokens: list[str] = []
    depth = 0
    current: list[str] = []
    openers, closers = "([{", ")]}"

    for char in text:
        if char in openers:
            depth += 1
        elif char in closers:
            # Guard against an unbalanced closer -- one supplied workbook has
            # an ingredient value reading "Artesunate AMIVAS)" -- so a stray
            # bracket cannot drive the depth negative and disable splitting for
            # the rest of the string.
            depth = max(0, depth - 1)
        if char in seps and depth == 0:
            tokens.append("".join(current))
            current = []
        else:
            current.append(char)
    tokens.append("".join(current))

    return tuple(part for token in tokens if (part := norm(token)))


def _split_on_any(text: str, seps: set[str]) -> list[str]:
    """Split on any character in the set, in one pass."""
    out: list[str] = []
    current: list[str] = []
    for char in text:
        if char in seps:
            out.append("".join(current))
            current = []
        else:
            current.append(char)
    out.append("".join(current))
    return out


def shorten(text: str, limit: int, ellipsis: str = "…") -> str:
    """Trim to a character limit, marking that something was cut.

    Character-based, for the places the spec states a character count. Width-
    based shortening lives in the renderer, where a font is known.
    """
    if len(text) <= limit:
        return text
    keep = max(0, limit - len(ellipsis))
    return text[:keep].rstrip() + ellipsis
