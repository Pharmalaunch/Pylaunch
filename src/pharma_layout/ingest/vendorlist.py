"""The Vendor List side of the facility read (Step 5 §5).

A Vendor List row names no drug -- §4.3 puts none on one, because a row there
is a machine and the same machine serving three products carries none of their
names. What identifies it is the line identity Step 2 stamps and Step 3 copies,
and :mod:`pharma_layout.model.vendorjoin` owns the matching of one to the other:
by that identity where the file states it, by row position cross-checked against
the four fields §4.3 copies where it does not, and a refusal naming the row at
fault wherever neither can be done with certainty.

What lives here is everything between the file and that join: reading the sheet
into the shape the join reads by name, turning the run's ``--vendor-choice``
into one of §5's two ranks, and turning a matched row back into the canonical
fields a record is written in.

**Nothing here handles a refusal.** ``VendorIndex.for_record`` answers ``None``
for one thing only -- the Vendor List holds no row for this line -- and a caller
can act on that precisely because it cannot also mean "something was wrong and
was passed over". Every refusal leaves this module as it arrived, with one
sentence added: the path of the file it is about, which the join is never told.
"""

from __future__ import annotations

from collections.abc import Mapping, Sequence
from dataclasses import dataclass
from pathlib import Path
from typing import Final

import pandas as pd

from pharma_layout.config.resolved import ResolvedConfig
from pharma_layout.errors import IngestError
from pharma_layout.ingest.headers import columns_by_position
from pharma_layout.ingest.workbook import RawRow
from pharma_layout.model.vendorjoin import (
    JoinAmbiguous,
    for_requirement,
    refuse_unpaired,
    vendor_row,
)
from pharma_layout.text import norm

__all__ = ["Priced", "price"]

#: Vendor-list headers that differ from the matrix's own spelling. Step 3 names
#: its operation column "Manufacturing Process Name", which is mapped here
#: rather than taught to the shared alias table -- every other source is read
#: through that table and should not carry a spelling only one file family uses.
_ALIASES: Final[dict[str, str]] = {
    "manufacturing process name": "operation",
    "manufacturing operation": "operation",
}

#: §5 ranks two records per line. Which one a run reads is a parameter beside
#: the option, and an unstated one is the best of them.
_DEFAULT_CHOICE: Final = 1

#: Row 1 is the header, so the first row of data is the second row of the sheet.
#: The number `model.vendorjoin` reports a vendor row by, counted its way, so
#: two refusals about one row name it the same.
_FIRST_DATA_ROW: Final = 2


@dataclass(frozen=True, slots=True)
class Priced:
    """A Vendor Options sheet indexed by §18's key, ready to enrich a record.

    §18: "Vendor selection is joined by Equipment Requirement ID + Option +
    Configuration Variant + Choice. Do not use Drug Name as the vendor-matching
    key." All four are columns on the sheet, so the `Line ID` digest the
    superseded revision needed -- a Vendor List whose rows named no drug had
    nothing else to match on -- gives way to a tuple lookup.

    A product record reaches that key through the bridge §8 built and Step 2's
    Tab 1 cites: its own Source Record ID names the requirement it belongs to.
    `requirements` is that map, built once by `read_plant` rather than
    recomputed per row.
    """

    rows: tuple[Mapping[str, str], ...]
    #: Source Record ID (folded) -> that record's (rid, option, variant).
    requirements: Mapping[str, tuple[str, str, str]]
    #: the file's own header text -> the canonical field that header enriches
    fields: Mapping[str, str]
    choice: int

    def match(self, row: RawRow) -> tuple[dict[str, str], int] | None:
        """The vendor row pricing this record's requirement, as fields it can take.

        Position 0, unlike a Tab 1 match: §15 gives one row per requirement per
        Choice, so a row there stands for one machine and has no members to
        align a token against.
        """
        sid = _folded(row.get("source_record_id"))
        key = self.requirements.get(sid)
        if key is None:
            return None
        found = for_requirement(self.rows, *key, choice=self.choice)
        return None if found is None else (_enrichment(found, self.fields), 0)


def _folded(text: str | None) -> str:
    return "" if text is None else text.strip().casefold()


def price(
    path: Path,
    requirements: Mapping[str, tuple[str, str, str]],
    *,
    config: ResolvedConfig,
    choice: str | None,
) -> Priced:
    """The Vendor List at ``path`` indexed against this matrix, or a refusal.

    Nothing is *handled* here. Every way this join can fail raises with a code
    naming the row or line at fault, and turning one of those back into "no
    vendor row for this line" is the one thing the index's ``None`` may not
    mean -- it would report a Vendor List that cannot be matched as a matrix of
    machines nobody priced, and a facility built from that looks finished.

    The one thing done to a refusal on its way out is to write the file's path
    into it. The join is handed rows and knows no filename, and a user running
    several vendor files against one matrix is told which row of which file is
    at fault only if somebody who knows the path says so. The exception is
    re-raised as it stands: same type, same code, same traceback.
    """
    rank = _rank(choice)
    try:
        rows, fields = _read(path, config)
        _refuse_foreign(rows, requirements)
        refuse_unpaired(rows)
    except JoinAmbiguous as refusal:
        refusal.context.setdefault("vendor list", str(path))
        raise
    return Priced(rows=rows, requirements=requirements, fields=fields, choice=rank)


def _refuse_foreign(
    rows: Sequence[Mapping[str, str]], requirements: Mapping[str, tuple[str, str, str]]
) -> None:
    """Refuse a file priced against a different matrix, rather than matching nothing.

    A Vendor Options sheet whose rows name requirements this matrix does not
    have indexes perfectly and then misses every lookup, which a caller reads as
    a matrix whose machines are simply unpriced. That is the one thing an
    unmatched row may not mean, and it is the silence this module exists to end
    -- the superseded revision refused it as `E-JOIN-008` when a stated
    `Line ID` named no line here, and §18 changes the key, not the guarantee.
    """
    known = set(requirements.values())
    if not known or not rows:
        return
    folded = {tuple(part.strip().casefold() for part in key) for key in known}
    for number, row in enumerate(rows, start=_FIRST_DATA_ROW):
        stated = tuple(
            str(row.get(column, "")).strip().casefold()
            for column in ("Equipment Requirement ID", "Option", "Configuration Variant")
        )
        if not any(stated):
            continue
        if stated not in folded:
            raise JoinAmbiguous(
                "E-JOIN-014",
                f"Vendor row {number} prices requirement {stated[0]!r} at option "
                f"{stated[1]!r}, which is not a requirement of the matrix beside it.",
                remediation="§18 joins on Equipment Requirement ID + Option + "
                "Configuration Variant + Choice. A row naming none of this matrix's "
                "requirements means the file was priced against another one; re-run "
                "the vendor stage against this matrix.",
                context={"row": number, "requirement": stated[0]},
            )


def _read(
    path: Path, config: ResolvedConfig
) -> tuple[tuple[dict[str, str], ...], Mapping[str, str]]:
    """Every row of the Vendor List, at every ranked choice, and what each column means.

    Unfiltered on purpose: §5 writes both ranked records for every line it
    prices, and an index built from half of them would find every line
    half-priced. The run's choice is applied at the lookup instead.

    Every row carries every column the header row names, blank cells included.
    :func:`build_vendor_index` distinguishes a column that is absent from one
    that is empty -- they are different faults with different fixes -- so a row
    that had simply omitted its blanks would report the file as missing the
    column. The headers are kept as the file spelled them, unstripped, because
    a file carrying both ``Option`` and ``Option `` carries one column spelled
    twice and the join is what decides whether they agree.

    ``norm`` is what turns pandas' NaN into the blank it stands for. A blank
    ``Line ID`` read as the string ``"nan"`` would look like a stated identity,
    and one blank cell would send a whole file down the line-id route to be
    refused as foreign instead of falling back to position.
    """
    frame = pd.read_excel(path, sheet_name=0, header=None, dtype=str)
    if frame.empty:
        return (), {}
    header = list(frame.iloc[0])
    headers = {position: str(cell) for position, cell in enumerate(header) if norm(cell)}
    columns = columns_by_position(header, config, aliases=_ALIASES)

    rows: list[dict[str, str]] = []
    for _, raw in frame.iloc[1:].iterrows():
        cells = [
            (name, norm(raw.iloc[position]))
            for position, name in headers.items()
            if position < len(raw)
        ]
        if any(text for _, text in cells):
            rows.append(vendor_row(cells, number=len(rows) + _FIRST_DATA_ROW))
    fields = {
        headers[position]: field for position, field in columns.items() if position in headers
    }
    return tuple(rows), fields


def _enrichment(row: Mapping[str, str], fields: Mapping[str, str]) -> dict[str, str]:
    """One vendor row as the canonical fields it states.

    First spelling wins where a file spells one column twice under two
    spellings -- ``Option`` beside ``Option `` -- which is the file's own
    column order rather than a dictionary's. Where those two disagree over a
    column the join reads, it has already refused the file; where the two
    spellings are byte-identical,
    :func:`~pharma_layout.model.vendorjoin.vendor_row` has.
    """
    values: dict[str, str] = {}
    for header, text in row.items():
        field = fields.get(header)
        if field is not None and text:
            values.setdefault(field, text)
    return values


def _rank(stated: str | None) -> int:
    """Which of §5's two ranked records this run reads, as a rank.

    The parameter arrives as free text from the command line and the index is
    asked in numbers. "1.0" is the same rank as "1" -- a workbook round-trip
    writes it that way -- and anything that is not a whole number names no rank
    at all. That is a mistyped flag rather than a file to read half of, so it is
    refused here; a rank that is whole but outside §5's two is refused by the
    index, which is where that fact lives.
    """
    text = norm(stated)
    if not text:
        return _DEFAULT_CHOICE
    rank = _as_rank(text)
    if rank is None:
        raise IngestError(
            "E-ING-021",
            f"--vendor-choice {text!r} names no ranked record.",
            remediation="§5 ranks exactly two records per line, numbered 1 and 2. Pass "
            "one of those: a choice that will not read cannot select a price, and "
            "reading none would report every machine as one the Vendor List never held.",
            context={"vendor choice": text},
        )
    return rank


def _as_rank(text: str) -> int | None:
    """``1``, ``1.0``, ``" 2 "`` -- and nothing else. ``None`` where it will not read."""
    try:
        value = float(text)
    except ValueError:
        return None
    return int(value) if value.is_integer() else None
