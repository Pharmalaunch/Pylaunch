"""The Vendor List side of Step 4's read: the file, and one row of it.

A Vendor List row names no drug -- §4.3 puts none on one, because a row there is
a machine and the same machine serving three products carries none of their
names. What identifies it is the line identity Step 2 stamps and Step 3 copies,
and :mod:`pharma_layout.model.vendorjoin` owns the matching of one to the other.

What lives here is everything between the file and that join: reading the sheet
into the shape the join reads by name, turning a matched row back into the
canonical fields the tier model is written in, and turning one of §5's rank
labels into the rank the index is asked in.

**Nothing here matches anything.** The columns mapped below are the ones a
:class:`VendorRow` is built from; the join reads its own -- the ``Line ID``, and
§4.3's four cross-checked fields -- straight off the row by header text. A
column absent from the map is one the tier model has no field for, never one the
match needed, which is why the map holds no ``Line ID``.

Split from :mod:`pharma_layout.tiers.source` when reading the two inputs and
matching them to each other outgrew one file, the way `ingest` split for the
same reason.
"""

from __future__ import annotations

from collections.abc import Mapping
from dataclasses import dataclass
from decimal import Decimal
from pathlib import Path
from typing import Final

from openpyxl import load_workbook

from pharma_layout.errors import MatrixError
from pharma_layout.model.vendorjoin import JoinAmbiguous
from pharma_layout.text import parse_quantity

__all__ = ["VendorRow", "rank", "read_vendor_list", "record"]

#: Row 1 is the header, so the first row of data is the second row of the sheet.
#: The number `model.vendorjoin` reports a vendor row by, counted its way, so two
#: refusals about one row name it the same.
_FIRST_DATA_ROW: Final = 2

#: §5 ranks two records per line, and an unstated rank is none of them. Handed to
#: the index rather than refused here, so the one sentence about a rank §5 does
#: not write is the one `model.vendorjoin` already writes.
_NO_RANK: Final = 0

#: The Vendor List's own column spellings, which differ from the matrix's for
#: the fields a record is written from. Mapped here rather than taught to the
#: shared alias table, which every other source is read through.
_COLUMNS: Final[dict[str, str]] = {
    "sequence number": "sequence",
    "option": "option",
    "manufacturing process name": "operation",
    "manufacturing operation": "operation",
    "equipment model name": "model",
    "equipment manufacturer": "manufacturer",
    "equipment cost (inr)": "cost",
    "market rating": "rating",
    "choice": "choice",
    "equipment capacity": "capacity",
    "number of equipment required": "qty",
    "equipment category": "category",
    "equipment function": "function",
    "rate limited": "rate_limited",
    "rated throughput (per hour)": "rated_throughput",
    "throughput unit": "throughput_unit",
    "notes": "notes",
}


@dataclass(frozen=True, slots=True)
class VendorRow:
    """One Vendor List row: one ranked choice for one matrix line.

    Carries no drug: §4.3 puts none on this row, because a row here is a
    machine and the same machine can serve several products. What ties it back
    to the matrix line it was priced from is the line identity, which
    `model.vendorjoin` matches on and which is therefore not a field here -- a
    record reached through the join has one by construction.
    """

    sequence: int
    option: str
    operation: str
    choice: str
    model: str
    manufacturer: str
    category: str
    function: str
    capacity: str
    qty: int
    cost: Decimal | None
    rating: str
    #: Whether daily production volume decides how many of these the plant buys.
    #: Stage 5 decided it from the frozen lookup; blank means no model was
    #: cached and the question was never answered, which is not the same as no.
    rate_limited: str
    #: The rated hour and its unit, as the lookup recorded them -- a number and
    #: a controlled-vocabulary string, not the prose of ``capacity``. Nothing
    #: downstream parses the display text to recover these.
    rated_throughput: Decimal | None
    throughput_unit: str
    notes: str

    @property
    def is_rate_limited(self) -> bool:
        """§8 -- only a production rate sizes a line against production.

        A sampling instrument has a real hourly rate measured against a sample,
        not against output; dividing the day's production by it is the right
        arithmetic on a basis the two do not share. Stage 5 asks the lookup this
        question directly, and this is where its answer is read rather than
        guessed a second time.
        """
        return self.rate_limited.strip().casefold().startswith("y")


def read_vendor_list(path: Path) -> tuple[dict[str, str], ...]:
    """Every row of the Vendor List, by the header text the file spelled.

    Uninterpreted and unfiltered, because the join reads columns this module
    has no field for and distinguishes a column that is absent from one that is
    blank -- a row that had simply omitted its blanks would report the file as
    missing the column. Dropping a row here for stating no sequence, as this
    reader used to, would also break §4.1's count, which is the only thing
    corroborating the position route's pairing on a file written before the
    identity existed.

    Headers are kept as the file spelled them, unstripped of case or repetition:
    a file carrying both ``Option`` and ``Option `` carries one column spelled
    twice, and the join is what decides whether the two agree.
    """
    if not path.is_file():
        raise MatrixError(
            "E-MTX-031",
            f"No such vendor list: {path}",
            remediation="Check the path, or omit --vendor-list; without it the report states "
            "no model, rating or cost rather than estimating one.",
            context={"path": str(path)},
        )
    workbook = load_workbook(path, data_only=True, read_only=True)
    sheet = workbook.worksheets[0]
    raw = list(sheet.iter_rows(values_only=True))
    workbook.close()
    if not raw:
        return ()

    headers = {position: _cell(cell) for position, cell in enumerate(raw[0]) if _cell(cell)}
    rows: list[dict[str, str]] = []
    for values in raw[1:]:
        cells = [
            (name, _cell(values[position]))
            for position, name in headers.items()
            if position < len(values)
        ]
        if any(text for _, text in cells):
            rows.append(_one_row(cells, number=len(rows) + _FIRST_DATA_ROW))
    return tuple(rows)


def _one_row(cells: list[tuple[str, str]], *, number: int) -> dict[str, str]:
    """One vendor row by header text, refusing a column the file spells twice over.

    `model.vendorjoin` makes this refusal for two columns spelled *differently*
    but resolving alike -- ``Option`` beside ``Option `` -- because those are
    two keys of the mapping it is handed. Two headers spelled byte for byte
    alike are one key before it ever sees them, so the same refusal is made
    here, on the same terms: where they agree either value is right and the
    first is taken; where they disagree the value read would be chosen by
    column order and presented as the only one there was.
    """
    values: dict[str, str] = {}
    for name, text in cells:
        first = values.setdefault(name, text)
        if first != text:
            raise JoinAmbiguous(
                "E-JOIN-013",
                f"Vendor row {number} carries two columns spelled {name!r}, and they do "
                f"not agree: {first!r} and {text!r}.",
                remediation="Two columns of one name are the same column as far as §3.3's "
                "header matching is concerned, so which of them is read would be decided "
                "by file order. Remove or rename one, or make them agree.",
                context={"row": number, "column": name, "values": f"{first!r}, {text!r}"},
            )
    return values


def record(values: Mapping[str, str]) -> VendorRow:
    """One vendor row as the canonical fields it states.

    First non-blank spelling wins where a file names one field under two
    headers -- ``Manufacturing Process Name`` beside ``Manufacturing
    Operation`` -- which is the file's own column order rather than a
    dictionary's, and which stops a blank column shadowing a filled one.
    """
    taken: dict[str, str] = {}
    for header, text in values.items():
        field = _COLUMNS.get(_header_key(header))
        if field is not None and text:
            taken.setdefault(field, text)
    return VendorRow(
        sequence=int(parse_quantity(taken.get("sequence", "")) or 0),
        option=taken.get("option", ""),
        operation=taken.get("operation", ""),
        choice=taken.get("choice", ""),
        model=taken.get("model", ""),
        manufacturer=taken.get("manufacturer", ""),
        category=taken.get("category", ""),
        function=taken.get("function", ""),
        capacity=taken.get("capacity", ""),
        qty=int(parse_quantity(taken.get("qty", "")) or 1),
        cost=parse_quantity(taken.get("cost", "")),
        rating=taken.get("rating", ""),
        rate_limited=taken.get("rate_limited", ""),
        rated_throughput=parse_quantity(taken.get("rated_throughput", "")),
        throughput_unit=taken.get("throughput_unit", ""),
        notes=taken.get("notes", ""),
    )


def rank(choice: str) -> int:
    """Which of §5's two ranked records a choice label names.

    Tolerant, because the label a caller holds came from ``Source.choices`` --
    the file's own text -- and a workbook round-trip writes the integer 1 as
    ``1.0``. Text naming no whole number yields :data:`_NO_RANK`, which is none
    of §5's ranks and which the index therefore refuses by name. It must not
    become ``None`` on the way past: that would say the Vendor List holds no row
    for this line, which is a different fact with a different fix.
    """
    try:
        value = float(choice.strip())
    except ValueError:
        return _NO_RANK
    return int(value) if value.is_integer() else _NO_RANK


def _cell(value: object) -> str:
    """A cell as trimmed text. ``None`` is empty, never the string "None"."""
    return "" if value is None else str(value).strip()


def _header_key(text: str) -> str:
    """A header reduced to what identifies it, for matching.

    §3.3 resolves a column by its header text and never by position, and a real
    supplied file carries ``Equipment Model Name,`` with a trailing comma. The
    same reduction `matrix.combine` and `model.vendorjoin` apply, so a header
    this module reads and one the join reads are the same column or neither is.
    """
    return text.strip().rstrip(",;:.").strip().casefold()
