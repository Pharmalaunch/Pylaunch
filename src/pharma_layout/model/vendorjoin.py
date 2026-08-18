"""Matching a Vendor List row to the matrix line it prices.

Step 3's output names no drug, so the drug-and-ingredient key both readers used
is gone. What replaces it is the line identity Step 2 stamps and Step 3 copies:
a record computes the id from its own five key fields and looks the vendor row
up by it. Every member of a shared machine computes the same id, which is the
property that makes a shared machine's second drug reach its own price -- a
sequence-number join reaches only the first, because §6.3 gives a combined row
its first member's sequence.

**The fallback is not a courtesy.** Files written before the identity existed,
and any produced by another tool, carry no such column -- which today includes
the supplied ones. Those join by position, which §4.1 fixes as exactly two
vendor rows per combined row in order, cross-checked against the four fields
§4.3 copies. Where position and content disagree the file is refused: a
re-sorted Vendor List matched anyway prices one machine as another, silently,
and a facility built from it looks finished.

**``None`` means one thing here.** :meth:`VendorIndex.for_record` answers
``None`` where the Vendor List holds no row for the line asked about, and for
nothing else. A duplicated line, a Choice that will not read, a column that
will not resolve, a pairing position cannot corroborate, a file priced against
another matrix -- each of those raises while the index is being built, so none
of them can reach a caller wearing the same face as an absent machine. That is
this module's whole contract: a caller can act on ``None`` precisely because it
cannot also mean "something was wrong and was passed over".
"""

from __future__ import annotations

from collections.abc import Mapping, Sequence
from dataclasses import dataclass
from types import MappingProxyType
from typing import Final

from pharma_layout.errors import PharmaLayoutError
from pharma_layout.model.lineid import LINE_ID_HEADER, fallback_key, line_id

__all__ = ["BY_LINE_ID", "BY_POSITION", "JoinAmbiguous", "VendorIndex", "build_vendor_index"]

BY_LINE_ID: Final = "line id"
BY_POSITION: Final = "position"

#: §5 -- exactly two records per combined row, ranked best first.
_CHOICES: Final = (1, 2)
_CHOICES_PER_LINE: Final = len(_CHOICES)

#: Row 1 is the header, so the first row of data is the second row of the sheet.
#: Every row number this module reports is one a reader can open the file to.
_FIRST_DATA_ROW: Final = 2

#: The vendor column stating which of §5's two ranked records a row is.
_CHOICE_COLUMN: Final = "Choice"

#: What a header the combined tab does not carry resolves to. A position rather
#: than ``None``, so a caller who supplies a negative one is unresolved too.
_UNRESOLVED: Final = -1

#: The combined-tab columns the identity is derived from, in :func:`line_id` order.
_IDENTITY_COLUMNS: Final = (
    "Option (1/2/3)",
    "Manufacturing Stage",
    "Manufacturing Operation",
    "Equipment Category",
    "Equipment Name",
)

#: The combined-tab columns the cross-check reads, in :func:`fallback_key` order.
_MATRIX_KEY_COLUMNS: Final = (
    "Process Sequence Number",
    "Option (1/2/3)",
    "Manufacturing Operation",
    "Equipment Category",
)

#: §4.3's four copied fields as the Vendor List spells them, same order.
_VENDOR_KEY_COLUMNS: Final = (
    "Sequence Number",
    "Option",
    "Manufacturing Process Name",
    "Equipment Category",
)


class JoinAmbiguous(PharmaLayoutError):
    """E-JOIN-*: a Vendor List cannot be matched to the matrix beside it."""

    exit_code = 2


@dataclass(frozen=True, slots=True)
class VendorIndex:
    """Vendor rows by line identity, and which route resolved them.

    ``route`` is reported rather than kept private: "it matched positionally"
    is a fact a reader should be told, not one they have to assume.

    Both levels of ``by_line`` are read-only views. ``frozen=True`` freezes the
    attribute and not what it points at, and an index a caller can edit after
    the refusals have run is an index whose refusals mean nothing.
    """

    by_line: Mapping[str, Mapping[int, dict[str, str]]]
    route: str

    def for_record(
        self,
        option: str | None,
        stage: str | None,
        operation: str | None,
        category: str | None,
        equipment_name: str | None,
        *,
        choice: int,
    ) -> dict[str, str] | None:
        """The vendor row pricing this record's machine at this choice.

        ``None`` where the Vendor List holds no such line, which is ordinary:
        an option the file was not built for, or a machine added to the matrix
        since. That is the only thing it means -- every other way this join can
        go wrong raised before the index existed. Never a guess.
        """
        line = self.by_line.get(line_id(option, stage, operation, category, equipment_name))
        return None if line is None else line.get(choice)


def build_vendor_index(
    vendor_rows: Sequence[Mapping[str, str]],
    combined_rows: Sequence[Sequence[object]],
    *,
    combined_at: Mapping[str, int],
) -> VendorIndex:
    """Index the Vendor List by line identity, by whichever route is available.

    The line-id route is taken only for a non-empty file every row of which
    states one. ``all`` over an empty sequence is ``True``, so an empty Vendor
    List would otherwise take the preferred route, build an empty index and
    answer ``None`` to every lookup -- the plainest case of two files that are
    not of each other, reported as a matrix of unpriced machines. Sent down the
    position route it meets §4.1's count check, which says so.

    Raises :class:`JoinAmbiguous` wherever the two files cannot be matched with
    certainty. It never returns an index it is unsure of, because a caller
    cannot tell a wrong price from a right one.
    """
    if vendor_rows and all(_stated_id(row) for row in vendor_rows):
        return VendorIndex(
            by_line=_read_only(_by_stated_id(vendor_rows, combined_rows, combined_at=combined_at)),
            route=BY_LINE_ID,
        )
    return VendorIndex(
        by_line=_read_only(_by_position(vendor_rows, combined_rows, combined_at=combined_at)),
        route=BY_POSITION,
    )


def _by_stated_id(
    vendor_rows: Sequence[Mapping[str, str]],
    combined_rows: Sequence[Sequence[object]],
    *,
    combined_at: Mapping[str, int],
) -> dict[str, dict[int, dict[str, str]]]:
    """Every row filed under the identity it states -- once the matrix agrees it exists.

    The ids are checked against the matrix rather than trusted. A Vendor List
    priced against a *different* matrix carries well-formed ids that name no
    line here: it indexes cleanly, then misses every lookup, and a caller reads
    that as a matrix whose machines are simply unpriced. Checking turns a pair
    of mismatched files from a silent nothing into a stated refusal.
    """
    positions = _column_positions(combined_at, combined_rows, _IDENTITY_COLUMNS)
    known = dict.fromkeys(_identity(source, positions) for source in combined_rows)

    table: dict[str, dict[int, dict[str, str]]] = {}
    filed: dict[tuple[str, int], int] = {}
    for number, row in enumerate(vendor_rows, start=_FIRST_DATA_ROW):
        identity = _stated_id(row)
        if identity not in known:
            raise JoinAmbiguous(
                "E-JOIN-008",
                f"Vendor row {number} prices line {identity}, which is not a line of the "
                f"matrix beside it.",
                remediation="A Line ID names a line of one particular matrix. One that "
                "names none of this matrix's lines means the Vendor List was priced "
                "against another file; re-run the vendor stage against this matrix.",
                context={"row": number, "line id": identity, "matrix lines": len(known)},
            )
        choice = _choice_of(row, number)
        _place(table, filed, row, identity=identity, choice=choice, number=number)
    return table


def _by_position(
    vendor_rows: Sequence[Mapping[str, str]],
    combined_rows: Sequence[Sequence[object]],
    *,
    combined_at: Mapping[str, int],
) -> dict[str, dict[int, dict[str, str]]]:
    """§4.1's relationship, checked rather than trusted."""
    expected = _CHOICES_PER_LINE * len(combined_rows)
    if len(vendor_rows) != expected:
        raise JoinAmbiguous(
            "E-JOIN-001",
            f"The Vendor List holds {len(vendor_rows)} row(s); the matrix beside it "
            f"has {len(combined_rows)} combined line(s), which is {expected}.",
            remediation="§4.1 writes exactly two vendor rows per combined line. A "
            "different count means these two files are not of each other. Re-run the "
            "vendor stage against this matrix.",
            context={"vendor_rows": len(vendor_rows), "combined_rows": len(combined_rows)},
        )

    positions = _column_positions(
        combined_at, combined_rows, (*_IDENTITY_COLUMNS, *_MATRIX_KEY_COLUMNS)
    )
    _refuse_indistinguishable_lines(combined_rows, positions)

    table: dict[str, dict[int, dict[str, str]]] = {}
    filed: dict[tuple[str, int], int] = {}
    for position, source in enumerate(combined_rows):
        stated = _matrix_key(source, positions)
        identity = _identity(source, positions)
        for offset in range(_CHOICES_PER_LINE):
            row = vendor_rows[_CHOICES_PER_LINE * position + offset]
            number = _CHOICES_PER_LINE * position + offset + _FIRST_DATA_ROW
            found = _vendor_key(row)
            if found != stated:
                raise JoinAmbiguous(
                    "E-JOIN-002",
                    f"Vendor row {number} does not describe the matrix line it sits "
                    f"against: the matrix says {stated}, the vendor list says {found}.",
                    remediation="Without a Line ID column these two files are matched "
                    "by row order, so a sorted or edited Vendor List cannot be matched "
                    "at all. Re-run the vendor stage against this matrix rather than "
                    "letting one machine be priced as another.",
                    context={"row": number},
                )
            choice = _choice_of(row, number)
            if choice != offset + 1:
                raise JoinAmbiguous(
                    "E-JOIN-003",
                    f"Vendor row {number} states choice {choice} where {offset + 1} was "
                    f"expected.",
                    remediation="§5 writes the two ranked choices in order, so they "
                    "alternate 1, 2 down the file. They do not here.",
                    context={"row": number},
                )
            _place(table, filed, row, identity=identity, choice=choice, number=number)
    return table


def _refuse_indistinguishable_lines(
    combined_rows: Sequence[Sequence[object]], positions: Mapping[str, int]
) -> None:
    """The position route declines where its cross-check cannot discriminate.

    Position pairs the Nth vendor pair with the Nth combined line, and the only
    thing corroborating that pairing is :func:`fallback_key` -- which the
    Vendor List's columns fix at (sequence, option, operation, category). Two
    combined lines agreeing on those four and differing only in stage or
    equipment name are one line to it, so a file that swapped their pairs
    passes every check and prices each machine as the other.

    The key cannot be widened: §4.3's columns carry no Manufacturing Stage and
    no matrix Equipment Name, so it already uses everything the file holds. So
    the route refuses instead. Position that cannot be corroborated is not
    evidence, and this module's answer to that is to say so.
    """
    lines_by_key: dict[tuple[str, str, str, str], list[int]] = {}
    for number, source in enumerate(combined_rows, start=_FIRST_DATA_ROW):
        lines_by_key.setdefault(_matrix_key(source, positions), []).append(number)

    for key, lines in lines_by_key.items():
        if len(lines) > 1:
            named = ", ".join(str(line) for line in lines)
            raise JoinAmbiguous(
                "E-JOIN-007",
                f"{len(lines)} combined lines share the key {key} that a Vendor List "
                f"without a Line ID column is matched on: lines {named}.",
                remediation="These lines differ only in a column §4.3 does not copy, so "
                "the four fields the Vendor List carries cannot tell them apart and row "
                "order alone cannot be corroborated. Re-run Step 3 against this matrix "
                "so the Vendor List carries the Line ID that can.",
                context={"key": key, "lines": named, "count": len(lines)},
            )


def _place(
    table: dict[str, dict[int, dict[str, str]]],
    filed: dict[tuple[str, int], int],
    row: Mapping[str, str],
    *,
    identity: str,
    choice: int,
    number: int,
) -> None:
    """File one vendor row under one line at one choice, or refuse.

    A second row claiming the same line at the same rank is the ambiguity this
    module is named for. Whichever of them is kept, the price reported is one
    chosen by file order and presented as the only one there was.
    """
    already = filed.get((identity, choice))
    if already is not None:
        raise JoinAmbiguous(
            "E-JOIN-004",
            f"Vendor rows {already} and {number} both price line {identity} at choice "
            f"{choice}.",
            remediation="§5 writes one row per line per choice. Two means the file was "
            "concatenated or hand-edited; remove the duplicate and re-run. Keeping "
            "either one would pick a price by file order and report it as the only one.",
            context={"line id": identity, "choice": choice, "rows": f"{already}, {number}"},
        )
    table.setdefault(identity, {})[choice] = dict(row)
    filed[(identity, choice)] = number


def _choice_of(row: Mapping[str, str], number: int) -> int:
    """Which of §5's two ranked records this vendor row is.

    Parsed tolerantly and validated strictly. Tolerantly because the integer
    §5 writes comes back from a workbook round-trip as ``1.0``, and a row
    dropped for that is a priced machine reported as one the file never
    mentioned. Strictly because a Choice that is neither 1 nor 2 is a malformed
    Vendor List rather than a row to pass over: filed under whatever it says,
    it sits where no caller will ask for it, which reads the same way.
    """
    stated = _field(row, _CHOICE_COLUMN)
    choice = _as_choice(stated)
    if choice is None:
        raise JoinAmbiguous(
            "E-JOIN-005",
            f"Vendor row {number} states choice {stated!r}, which is neither 1 nor 2.",
            remediation="§5 ranks exactly two records per line, numbered 1 and 2. "
            "Correct the Choice cell: a row whose rank cannot be read cannot be priced "
            "against the line it belongs to, and passing over it would report that "
            "machine as one the Vendor List never held.",
            context={"row": number, "choice": stated},
        )
    return choice


def _as_choice(text: str) -> int | None:
    """``1``, ``1.0``, ``" 2 "`` -- and nothing else. ``None`` where it will not read."""
    try:
        value = float(text)
    except ValueError:
        return None
    if not value.is_integer():
        return None
    whole = int(value)
    return whole if whole in _CHOICES else None


def _stated_id(row: Mapping[str, str]) -> str:
    """The line identity this vendor row claims, or empty where it claims none."""
    return _field(row, LINE_ID_HEADER)


def _vendor_key(row: Mapping[str, str]) -> tuple[str, str, str, str]:
    """§4.3's four copied fields, as this row spells them."""
    sequence, option, operation, category = (
        _field(row, column) for column in _VENDOR_KEY_COLUMNS
    )
    return fallback_key(sequence, option, operation, category)


def _matrix_key(
    source: Sequence[object], positions: Mapping[str, int]
) -> tuple[str, str, str, str]:
    """The same four fields, as the combined line states them."""
    sequence, option, operation, category = (
        _at(source, positions, column) for column in _MATRIX_KEY_COLUMNS
    )
    return fallback_key(sequence, option, operation, category)


def _identity(source: Sequence[object], positions: Mapping[str, int]) -> str:
    """The line identity a combined row computes from its own five key fields."""
    option, stage, operation, category, equipment_name = (
        _at(source, positions, column) for column in _IDENTITY_COLUMNS
    )
    return line_id(option, stage, operation, category, equipment_name)


def _column_positions(
    combined_at: Mapping[str, int],
    combined_rows: Sequence[Sequence[object]],
    names: Sequence[str],
) -> dict[str, int]:
    """Where each column this join reads sits in a combined row.

    Resolved by header text tolerantly of trailing punctuation, per §3.3, and
    refused where it cannot be resolved at all. A header answered with an empty
    string is the dangerous shape: both sides of the cross-check then read
    blank, so it passes for every row of a file it never examined, and every
    combined line computes one identity. Blank is a legitimate *cell* value; a
    missing *column* is not, and the two must not share a representation.
    """
    known = {_header_key(header): at for header, at in combined_at.items()}
    positions = {name: known.get(_header_key(name), _UNRESOLVED) for name in names}

    missing = [name for name, at in positions.items() if at < 0]
    if missing:
        raise JoinAmbiguous(
            "E-JOIN-006",
            f"The matrix beside this Vendor List does not give the join the column(s) it "
            f"reads by name: {', '.join(missing)}.",
            remediation="§3.3 resolves every column by its header text. Add the column to "
            "the combined tab or correct its spelling -- a cross-check that cannot read "
            "its column compares nothing to nothing and passes, which is how a "
            "mismatched file gets through.",
            context={"missing": ", ".join(missing), "headers": ", ".join(combined_at)},
        )

    widest, at = max(positions.items(), key=lambda column: column[1])
    for number, source in enumerate(combined_rows, start=_FIRST_DATA_ROW):
        if at >= len(source):
            raise JoinAmbiguous(
                "E-JOIN-009",
                f"Combined line {number} holds {len(source)} cell(s), so it carries no "
                f"{widest!r} column at position {at}.",
                remediation="The join reads this line's columns by the positions the "
                "header row gives, and a line that stops short of them cannot be read. "
                "Re-generate the matrix rather than let the absent cells read as blank.",
                context={"line": number, "cells": len(source), "column": widest},
            )
    return positions


def _at(source: Sequence[object], positions: Mapping[str, int], name: str) -> str:
    """One cell of a combined row, trimmed.

    Total by construction: every name reaches here already resolved against a
    row wide enough to hold it, by :func:`_column_positions`.
    """
    return _text(source[positions[name]])


def _field(row: Mapping[str, str], name: str) -> str:
    """One vendor cell by header text, resolved the way §3.3 resolves headers.

    The combined side arrives already resolved, as ``combined_at``; this side
    arrives spelled however the file's header row spelled it, so the same
    tolerance has to be applied here rather than assumed of the caller. Absent
    reads as empty -- and every caller of this refuses on empty rather than
    passing the row over.
    """
    wanted = _header_key(name)
    for header, value in row.items():
        if _header_key(header) == wanted:
            return _text(value)
    return ""


def _header_key(text: str) -> str:
    """A header reduced to what identifies it, for matching.

    The same reduction ``matrix.combine`` applies, carried rather than imported:
    ``matrix`` sits after ``model`` in the enforced import order, and one of
    this module's readers sits before it too. A real supplied file carries
    ``Equipment Model Name,`` with a trailing comma, and the next one will have
    some different stray mark -- any of them mean the same column.
    """
    return text.strip().rstrip(",;:.").strip().casefold()


def _text(value: object) -> str:
    """A cell as trimmed text. ``None`` is empty, never the string "None"."""
    return "" if value is None else str(value).strip()


def _read_only(
    table: dict[str, dict[int, dict[str, str]]],
) -> Mapping[str, Mapping[int, dict[str, str]]]:
    """A view of the finished table that no caller can edit.

    The innermost row is left a plain dict: it is already this module's own
    copy, one per vendor row, and it is what :meth:`VendorIndex.for_record`
    hands back.
    """
    return MappingProxyType(
        {identity: MappingProxyType(choices) for identity, choices in table.items()}
    )
