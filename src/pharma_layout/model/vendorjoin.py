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

**``None`` means one thing here, with no exceptions.**
:meth:`VendorIndex.for_record` answers ``None`` where the Vendor List holds no
row for the line asked about, and for nothing else. A duplicated line, a line
priced at one rank and not the other, a Choice that will not read, a column
that is absent rather than blank, two columns of one name that disagree, a
header that will not resolve, a pairing position cannot corroborate, a file
priced against another matrix -- each of those raises while the index is being
built. A rank that does not exist raises at the lookup. That is this module's
whole contract, and Tasks 6 and 7 rest on it: a caller can act on ``None``
precisely because it cannot also mean "something was wrong and was passed
over".
"""

from __future__ import annotations

from collections.abc import Mapping, Sequence
from dataclasses import dataclass
from types import MappingProxyType
from typing import Final

from pharma_layout.errors import PharmaLayoutError
from pharma_layout.model.lineid import LINE_ID_HEADER, fallback_key, line_id

__all__ = [
    "BY_LINE_ID",
    "BY_POSITION",
    "BY_REQUIREMENT",
    "CHOICE_COLUMN",
    "VENDOR_KEY_COLUMNS",
    "JoinAmbiguous",
    "VendorIndex",
    "build_vendor_index",
    "refuse_unpaired",
    "vendor_row",
]

#: §18's route: Equipment Requirement ID + Option + Configuration Variant +
#: Choice, all four stated on both sides. The two below are the superseded
#: revision's, kept while `tiers.source` still reads a drug-level list.
BY_REQUIREMENT: Final = "requirement"
BY_LINE_ID: Final = "line id"
BY_POSITION: Final = "position"

#: §5's two, plus §2A's third for Option 3.
#:
#: Options 1 and 2 emit up to two Choices under §13. Option 3 became a
#: REPUTABLE OEM / LIMITED PUBLIC DATA tier on 24 Aug and §2A permits up to
#: three distinct candidates there. Rejecting Choice 3 outright would refuse
#: the whole Vendor List whenever Option 3 used its permitted third slot,
#: which is exactly what E-JOIN-005 did on the first fill of the revised
#: script.
_CHOICES: Final = (1, 2, 3)
#: The old two-slot ceiling, still what a downstream reader keyed on
#: Option 1/2 lines against. Options 1 and 2 are guaranteed to have at most
#: two Choices; a stricter reader can key on this while the join itself
#: accepts three.
_CHOICES_PER_LINE: Final = 2

#: Row 1 is the header, so the first row of data is the second row of the sheet.
#: Every row number this module reports is one a reader can open the file to.
_FIRST_DATA_ROW: Final = 2

#: The vendor column stating which of §5's two ranked records a row is.
#:
#: Exported, with :data:`VENDOR_KEY_COLUMNS`, because the contract that admits a
#: Vendor List has to require every column this module reads off one. Kept
#: private, those two lists were restated as literals in ``stages.contracts``
#: and held in step by a test -- while the combined-tab half of the same
#: contract derives its list from ``matrix.combine``'s own constants and cannot
#: drift at all. One half of a contract that cannot drift and one that can is
#: not a contract with a test; it is a contract with a gap the test happens to
#: be watching.
CHOICE_COLUMN: Final = "Choice"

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
#: Exported for the reason given beside :data:`CHOICE_COLUMN`.
VENDOR_KEY_COLUMNS: Final = (
    "Sequence Number",
    "Option",
    "Manufacturing Process Name",
    "Equipment Category",
)


class JoinAmbiguous(PharmaLayoutError):
    """E-JOIN-*: a Vendor List cannot be matched to the matrix beside it.

    Raised while the index is built, and once at lookup: asking for a rank §5
    does not write is the one question this index answers with a refusal rather
    than with ``None``, since ``None`` is already spoken for.
    """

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

        ``None`` where the Vendor List holds no row for this line, which is
        ordinary: a machine the file was not priced for, or one added to the
        matrix since. That is the only thing it means, without exception --
        every other way this join can go wrong raised before the index existed,
        and a rank §5 does not write raises here rather than joining the queue
        of things ``None`` might have meant.
        """
        if choice not in _CHOICES:
            raise JoinAmbiguous(
                "E-JOIN-011",
                f"There is no choice {choice!r} to look up: §5 ranks 1 and 2 "
                f"per line, and §2A allows a third for Option 3.",
                remediation=f"Ask for choice in {_CHOICES}. Answering `None` here would "
                "say the Vendor List holds no row for this line, which is a different "
                "fact and one this index cannot support.",
                context={"choice": choice, "choices": ", ".join(str(c) for c in _CHOICES)},
            )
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
    lines = _distinct_lines(combined_rows, combined_at=combined_at)
    stated = [_stated_id(row, number) for number, row in enumerate(vendor_rows, _FIRST_DATA_ROW)]
    if stated and all(stated):
        return VendorIndex(
            by_line=_read_only(_by_stated_id(vendor_rows, lines, combined_at=combined_at)),
            route=BY_LINE_ID,
        )
    return VendorIndex(
        by_line=_read_only(_by_position(vendor_rows, lines, combined_at=combined_at)),
        route=BY_POSITION,
    )


def _distinct_lines(
    combined_rows: Sequence[Sequence[object]], *, combined_at: Mapping[str, int]
) -> tuple[Sequence[object], ...]:
    """One row per distinct line identity, in first-seen order.

    A *line* is a machine, and both routes below are about lines: the preferred
    one checks stated ids against the set of them, and the fallback pairs two
    vendor rows to each one in file order. What this is handed used to be a tab
    that already held exactly one row per line, so this was the identity
    function -- and it still is for that tab, which is why it can be added
    without changing any existing answer.

    It stopped being the identity function when Tab 1 became the plant
    equipment register (§7) and the drug-level tab left the workbook. What the
    join can be handed now is Tab 2, §8's faithful record, which holds one row
    per *product record*: the same machine serving three drugs appears three
    times. Collapsing it here recovers the line list rather than requiring the
    caller to, and recovers it by the same rule that built the old tab -- five
    key columns under `canonical` -- so the lines and their order come out
    identical to what the vendor stage priced.

    First-seen order rather than sorted: the fallback route is *position*
    matching, and a re-sorted line list would pair every vendor row against the
    wrong machine while still counting correctly.
    """
    if not combined_rows:
        return tuple(combined_rows)
    positions = _column_positions(combined_at, combined_rows, _IDENTITY_COLUMNS)
    seen: dict[str, Sequence[object]] = {}
    for source in combined_rows:
        seen.setdefault(_identity(source, positions), source)
    return tuple(seen.values())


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
        identity = _stated_id(row, number)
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
    _refuse_half_priced_lines(table, filed)
    return table


def _refuse_half_priced_lines(
    table: Mapping[str, Mapping[int, dict[str, str]]],
    filed: Mapping[tuple[str, int], int],
) -> None:
    """§5's pairing, on the route that cannot read it off row order.

    The position route takes the two ranked records from consecutive rows and
    refuses where they do not alternate. The line-id route takes them from
    anywhere in the file, so without this nothing notices a line priced at one
    rank and not the other -- and ``for_record(line, choice=2)`` would answer
    ``None`` for a line that does have a vendor row. That is the one thing
    ``None`` may not mean.

    This stands in for §4.1's row count on this route rather than repeating it,
    and says more than a count could. Every stated id must already name a
    combined line, and no line may be filled twice at one rank, so a file
    holding any number of rows other than two per line it prices must leave
    some line short of a rank or fill one twice: it is caught here or by
    ``E-JOIN-004``, each naming the line at fault where a count would name only
    a total. What it deliberately does *not* require is that the file price
    every line of the matrix -- a line no row mentions is the absence
    ``for_record`` answers ``None`` for, which is the contract rather than a
    hole in it.
    """
    # `_CHOICES[:_CHOICES_PER_LINE]` -- the two §5 requires on every line.
    # Since 24 Aug `_CHOICES` also carries 3 for §2A's Option 3, and requiring
    # every line to hold Choice 3 would refuse every Option 1/2 line as
    # half-written. Choice 3 is optional here for the same reason it is at
    # `E-JOIN-010` below.
    required = _CHOICES[:_CHOICES_PER_LINE]
    for identity, choices in table.items():
        missing = [choice for choice in required if choice not in choices]
        if missing:
            held = next(choice for choice in required if choice in choices)
            raise JoinAmbiguous(
                "E-JOIN-010",
                f"Line {identity} is priced at choice {held} (vendor row "
                f"{filed[identity, held]}) but not at choice {missing[0]}.",
                remediation="§5 writes both ranked records for every line it prices. A "
                "line holding one of them cannot answer for the other, and reporting "
                "that as no vendor row at all would hide a half-written file. Re-run the "
                "vendor stage against this matrix.",
                context={
                    "line id": identity,
                    "priced at": held,
                    "missing": missing[0],
                    "row": filed[identity, held],
                },
            )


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
            found = _vendor_key(row, number)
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
    """Which of §5's two ranked records this vendor row is (or §2A's third).

    Parsed tolerantly and validated strictly. Tolerantly because the integer
    §5 writes comes back from a workbook round-trip as ``1.0``, and a row
    dropped for that is a priced machine reported as one the file never
    mentioned. Strictly because a Choice outside 1/2/3 is a malformed Vendor
    List rather than a row to pass over: filed under whatever it says, it sits
    where no caller will ask for it, which reads the same way.
    """
    stated = _field(row, CHOICE_COLUMN, number)
    choice = _as_choice(stated)
    if choice is None:
        raise JoinAmbiguous(
            "E-JOIN-005",
            f"Vendor row {number} states choice {stated!r}, which is not one of "
            f"{', '.join(str(c) for c in _CHOICES)}.",
            remediation="§13 ranks two records per line for Options 1/2, and §2A "
            "allows up to three for Option 3. Correct the Choice cell: a row whose "
            "rank cannot be read cannot be priced against the line it belongs to, "
            "and passing over it would report that machine as one the Vendor List "
            "never held.",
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


def _stated_id(row: Mapping[str, str], number: int) -> str:
    """The line identity this vendor row claims, or empty where it claims none.

    The one column whose absence is not a refusal: a file written before the
    identity existed carries none, and that is what sends it down the position
    route. Two of them that disagree is still a refusal.
    """
    cells = _matching(row, LINE_ID_HEADER)
    return _agreed(cells, LINE_ID_HEADER, number) if cells else ""


def _vendor_key(row: Mapping[str, str], number: int) -> tuple[str, str, str, str]:
    """§4.3's four copied fields, as this row spells them."""
    sequence, option, operation, category = (
        _field(row, column, number) for column in VENDOR_KEY_COLUMNS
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


def _field(row: Mapping[str, str], name: str, number: int) -> str:
    """One vendor cell by header text, resolved the way §3.3 resolves headers.

    The combined side arrives already resolved, as ``combined_at``; this side
    arrives spelled however the file's header row spelled it, so the same
    tolerance has to be applied here rather than assumed of the caller.

    A column that is not there is refused rather than read as an empty cell,
    for the reason :func:`_column_positions` refuses one on the matrix side: a
    reader told the cell is blank goes looking for a blank cell. The supplied
    Vendor List carries no ``Sequence Number``, and "the vendor list says
    ``('', ...)``" describes that badly.
    """
    cells = _matching(row, name)
    if not cells:
        raise JoinAmbiguous(
            "E-JOIN-012",
            f"The Vendor List carries no {name!r} column: vendor row {number} has "
            f"{', '.join(repr(header) for header in row)}.",
            remediation="§4.3 fixes the columns a Vendor List carries, and the join "
            "reads this one by name. Add the column or correct its spelling -- reading "
            "an absent column as a blank cell would report the file as merely empty "
            "there, which is a different fault with a different fix.",
            context={"row": number, "column": name},
        )
    return _agreed(cells, name, number)


def vendor_row(cells: Sequence[tuple[str, str]], *, number: int) -> dict[str, str]:
    """One vendor row by header text, refusing a column the file spells twice over.

    Both readers call this. One reads its cells through pandas and one through
    openpyxl, but by the time a row is a list of (header, cell) pairs nothing in
    it knows which -- so this is not the place the two file readers differ, and
    a copy in each of them was a copy of a refusal's *wording*, which is the
    thing that drifts. One reader would then refuse a file the other accepted.

    It sits here because the refusal is this module's. Two headers spelled byte
    for byte alike are one key of the mapping :func:`build_vendor_index` is
    handed, so they collapse before it can see them -- by whichever the reader's
    own column order put first, which is exactly what the rest of this module
    spends its time refusing to do. Collapsing them here puts them through
    :func:`_agreed`, the same check and the same sentence the pair spelled
    *differently* gets -- ``Option`` beside ``Option `` -- rather than a second
    wording of it.

    **Every column, not only the ones something reads.** Two ``Reviewer
    Comment`` columns that disagree refuse a file whose join and whose
    enrichment would both have been fine. That is over-refusal, and it is meant:
    narrowing it means asking a reader's field map which columns matter, the two
    readers hold different maps, and the same file would then be refused by one
    and accepted by the other -- the drift this function was consolidated to
    end. What the refusal says is that one name carries two answers, which is
    true of a column nobody reads, and a file carrying one has been hand-edited
    or concatenated.
    """
    grouped: dict[str, list[str]] = {}
    for name, text in cells:
        grouped.setdefault(name, []).append(text)
    return {name: _agreed(values, name, number) for name, values in grouped.items()}


def _matching(row: Mapping[str, str], name: str) -> list[str]:
    """Every cell of this row whose header resolves to ``name``, trimmed.

    Usually one. The supplied Vendor List carries both ``Option`` and
    ``Option `` -- one column, spelled twice -- and tolerant matching is what
    makes them the same column rather than two.
    """
    wanted = _header_key(name)
    return [_text(value) for header, value in row.items() if _header_key(header) == wanted]


def _agreed(cells: list[str], name: str, number: int) -> str:
    """The value columns of one name state, or a refusal where they differ.

    Refusing every collision would refuse a file that works today: the supplied
    Vendor List's two ``Option`` columns agree on all of its rows, and taking
    either is right. Taking whichever comes first *when they differ* is the
    part that is not right -- it resolves an ambiguity silently, by a file
    order nobody chose, in the same breath the rest of this module spends
    refusing to do exactly that.
    """
    first = cells[0]
    odd = next((cell for cell in cells[1:] if cell != first), None)
    if odd is not None:
        raise JoinAmbiguous(
            "E-JOIN-013",
            f"Vendor row {number} carries {len(cells)} columns that all read as {name!r}, "
            f"and they do not agree: {first!r} and {odd!r}.",
            remediation="Two columns of one name are the same column as far as §3.3's "
            "header matching is concerned, so the name carries two values where it can "
            "state one, and any reader resolving it takes whichever the file put first. "
            "Remove or rename one, or make them agree.",
            context={"row": number, "column": name, "values": f"{first!r}, {odd!r}"},
        )
    return first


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


#: §18's join key. Four columns present on both sides, which is why this
#: replaces the `Line ID` digest rather than joining it: the digest was the
#: superseded revision's answer to a Vendor List whose rows named no drug, and
#: §18 now names the columns directly.
JOIN_KEY_COLUMNS: Final[tuple[str, ...]] = (
    "Equipment Requirement ID",
    "Option",
    "Configuration Variant",
    "Choice",
)


def for_requirement(
    rows: Sequence[Mapping[str, str]],
    rid: str,
    option: str,
    variant: str,
    *,
    choice: int,
) -> Mapping[str, str] | None:
    """§18 -- the Vendor Options row for one requirement at one Choice.

    `None` where the file holds no row for it, which is a legitimate answer: a
    requirement nobody priced is a requirement nobody priced. A *duplicate* is
    not legitimate and is refused rather than resolved by taking the first --
    two rows under one key is a file that would answer differently depending on
    its sort order, and a facility built from the wrong one looks finished.
    """
    wanted = tuple(_header_key(part) for part in (rid, option, variant, str(choice)))
    found = [
        row
        for row in rows
        if tuple(_header_key(str(row.get(column, ""))) for column in JOIN_KEY_COLUMNS) == wanted
    ]
    if len(found) > 1:
        raise JoinAmbiguous(
            "E-JOIN-012",
            f"{len(found)} Vendor Options rows state {wanted}; §18's key must name one.",
            remediation="§16's A16 requires every row to be uniquely linkable by "
            "Equipment Requirement ID + Option + Configuration Variant + Choice. "
            "Re-run Step 3 against this matrix rather than joining on whichever row "
            "the file happens to list first.",
            context={"key": " / ".join(wanted), "rows": len(found)},
        )
    return found[0] if found else None


def refuse_unpaired(rows: Sequence[Mapping[str, str]]) -> None:
    """§13's two ranked Choices, checked over a Vendor Options sheet.

    Two guarantees the `Line ID` index used to give and §18's tuple lookup does
    not, because a lookup that misses simply answers `None`:

    * A row stating a rank §13 does not rank. The options report prints one
      CAPEX column per rank the file names, so a stray third adds a column
      comparing nothing.
    * A requirement priced at one rank and not the other. `for_requirement`
      would answer `None` for the missing one, and `None` may not mean "this
      machine was not priced" when the file plainly prices it at the other rank.

    §13 makes two a ceiling rather than a floor -- "If only one complete
    compliant solution is verified, output one and flag ONLY_ONE_VERIFIED_CHOICE"
    -- so a single-Choice requirement is refused only when it carries no such
    flag. A file that says why it holds one is doing what §13 asks.
    """
    seen: dict[tuple[str, str, str], set[str]] = {}
    flagged: set[tuple[str, str, str]] = set()
    for number, row in enumerate(rows, start=_FIRST_DATA_ROW):
        key = tuple(
            _header_key(str(row.get(column, "")))
            for column in JOIN_KEY_COLUMNS[:_KEY_WITHOUT_CHOICE]
        )
        if not any(key):
            continue
        choice = _header_key(str(row.get(CHOICE_COLUMN, "")))
        if choice not in {str(rank) for rank in _CHOICES}:
            raise JoinAmbiguous(
                "E-JOIN-005",
                f"Vendor row {number} states choice {choice!r}; §13 ranks "
                f"{' and '.join(str(rank) for rank in _CHOICES)}.",
                remediation="A rank outside §13's two adds a column to the options "
                "report comparing nothing. Re-run the vendor stage.",
                context={"row": number, "choice": choice},
            )
        seen.setdefault(key, set()).add(choice)  # type: ignore[arg-type]
        if _ONLY_ONE in str(row.get(_FLAGS_COLUMN, "")).upper():
            flagged.add(key)  # type: ignore[arg-type]
    # `_CHOICES_PER_LINE`, not `len(_CHOICES)`. The set includes 3 since §2A,
    # but §13 still requires only two Choices on every line: Option 3's third
    # is optional -- a REPUTABLE OEM tier is allowed one, two or three
    # candidates. A line missing Choice 3 is not "priced at one Choice and not
    # the other" and never was.
    def _held(ranks: set[str]) -> int:
        return len({r for r in ranks if r in "12"})

    short = sorted(key for key, ranks in seen.items() if _held(ranks) < _CHOICES_PER_LINE)
    unexplained = [key for key in short if key not in flagged]
    if unexplained:
        raise JoinAmbiguous(
            "E-JOIN-010",
            f"{len(unexplained)} requirement(s) are priced at one Choice and not the "
            f"other, the first being {unexplained[0]}, and none states "
            f"{_ONLY_ONE}.",
            remediation="§13 permits one Choice only when the file says so: "
            f"'If only one complete compliant solution is verified, output one and "
            f"flag {_ONLY_ONE}.' A rank silently absent reads downstream as a machine "
            "nobody priced. Re-run the vendor stage.",
            context={"requirements": len(unexplained)},
        )


#: §18's key minus the Choice -- what a pair of ranked rows shares.
_KEY_WITHOUT_CHOICE: Final = 3

#: §13's flag for a requirement with one verified solution.
_ONLY_ONE: Final = "ONLY_ONE_VERIFIED_CHOICE"

#: §15's column that flag is written in.
_FLAGS_COLUMN: Final = "Status / Flags"
