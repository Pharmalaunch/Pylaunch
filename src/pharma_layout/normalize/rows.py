"""Raw rows to typed source records.

Where ingest reports what the file *said*, this stage decides what it *means*.
Keeping the two apart is what lets an ingest report quote a cell verbatim while
the model holds a resolved value with a trace back to it.

Numeric fields are the strict part. A process sequence that will not parse is an
error rather than a row to skip: sequence order drives the material-flow trace,
so a dropped row is a missing leg on the drawing that nobody would notice. A
quantity of zero or below is likewise refused -- a room cannot contain minus two
filling lines, and accepting it would put the number straight into a register.
"""

from __future__ import annotations

from collections.abc import Sequence
from dataclasses import dataclass

from pharma_layout.config.resolved import ResolvedConfig
from pharma_layout.errors import IngestError
from pharma_layout.ingest.workbook import RawRow, RawTable
from pharma_layout.model.engineering import EngineeringDetail
from pharma_layout.model.entities import SourceRecord
from pharma_layout.model.enums import Confidence
from pharma_layout.text import CellState, classify, split_tokens

__all__ = ["NormalizeResult", "normalize_rows"]

_MAX_REPORTED = 20

#: The engineering block's fields, and the canonical ingest field each reads.
#: A table rather than twenty-seven keyword arguments because the two names
#: differ in exactly one place -- the matrix spells the cleaning column
#: "Cleaning Method" and this reader has always called that field
#: ``cleaning_validation`` -- and a table makes that one difference visible
#: instead of burying it in a call site.
_DETAIL_FIELDS: tuple[tuple[str, str], ...] = tuple(
    sorted(
        {
            **{name: name for name in EngineeringDetail.__dataclass_fields__},
            "cleaning_method": "cleaning_validation",
        }.items()
    )
)


@dataclass(frozen=True, slots=True)
class NormalizeResult:
    records: tuple[SourceRecord, ...]
    #: Fields that fell back to a default, with the rows affected.
    defaulted: tuple[tuple[str, int], ...]


def normalize_rows(table: RawTable, config: ResolvedConfig) -> NormalizeResult:
    """Turn a read table into typed source records."""
    sentinels = frozenset(str(s).casefold() for s in config.seq("ingest.sentinels.not_applicable"))
    paren_aware = config.flag("ingest.utility_split.paren_aware")
    delimiter = config.text("ingest.utility_split.delimiter")

    records: list[SourceRecord] = []
    defaulted: list[tuple[str, int]] = []

    for ordinal, row in enumerate(table.rows, start=1):

        def cell(field: str, source: RawRow = row) -> str | None:
            classified = classify(source.get(field), sentinels)
            return None if classified.state is CellState.ABSENT else classified.text

        drug = _required_text(cell("drug"), "drug", row, table)
        operation = _required_text(cell("operation"), "operation", row, table)

        qty_text = cell("qty")
        if qty_text is None:
            # The spec permits defaulting an absent quantity to one, tagged
            # ASSUMED. Absent is not the same as zero, which is refused below.
            qty, qty_confidence = 1, Confidence.ASSUMED
            defaulted.append(("qty", row.index))
        else:
            qty, qty_confidence = _positive_int(qty_text, "qty", row, table), Confidence.CONFIRMED

        utilities_text = cell("utilities")
        utilities = (
            split_tokens(utilities_text, delimiter, paren_aware=paren_aware)
            if utilities_text
            else ()
        )

        records.append(
            SourceRecord(
                sid=f"EM-{ordinal:04d}",
                row_index=row.index,
                drug=drug,
                ingredient=cell("ingredient"),
                option=cell("option"),
                stage=cell("stage") or "",
                operation=operation,
                process_seq=_required_int(cell("process_seq"), "process_seq", row, table),
                equipment_category=cell("equipment_category") or "",
                equipment_name=cell("equipment_name") or "",
                equipment_model=cell("equipment_model"),
                equipment_function=cell("equipment_function"),
                qty=qty,
                qty_confidence=qty_confidence,
                utilities=utilities,
                cleanroom_grade_raw=cell("cleanroom_grade"),
                hvac_classification_raw=cell("hvac_classification"),
                differential_pressure_raw=cell("differential_pressure"),
                compatibility_raw=cell("compatibility"),
                equipment_footprint_raw=cell("equipment_footprint"),
                engineering=EngineeringDetail(
                    **{attr: cell(field) for attr, field in _DETAIL_FIELDS}
                ),
            )
        )

    _reject_duplicate_sequences(records, table)
    return NormalizeResult(records=tuple(records), defaulted=tuple(defaulted))


def _required_text(value: str | None, field: str, row: RawRow, table: RawTable) -> str:
    if value:
        return value
    raise IngestError(
        "E-ING-005",
        f"Row {row.index} has no {field}.",
        remediation=f"Every row needs a {field}; a blank one cannot be grouped into a room.",
        context={"path": table.path, "sheet": table.sheet, "row": row.index, "field": field},
    )


def _required_int(value: str | None, field: str, row: RawRow, table: RawTable) -> int:
    if value is None:
        raise IngestError(
            "E-ING-005",
            f"Row {row.index} has no {field}.",
            remediation="Process sequence ordering drives the material-flow trace, so a blank "
            "one would silently drop a leg from the drawing.",
            context={"path": table.path, "sheet": table.sheet, "row": row.index, "field": field},
        )
    return _parse_int(value, field, row, table)


def _positive_int(value: str, field: str, row: RawRow, table: RawTable) -> int:
    parsed = _parse_int(value, field, row, table)
    if parsed <= 0:
        raise IngestError(
            "E-ING-008",
            f"Row {row.index} declares a {field} of {parsed}.",
            remediation="A room cannot contain zero or fewer of an item. Remove the row, or "
            "correct the count.",
            context={"path": table.path, "row": row.index, "field": field, "value": value},
        )
    return parsed


def _parse_int(value: str, field: str, row: RawRow, table: RawTable) -> int:
    """Parse an integer, tolerating the decimal form spreadsheets produce.

    Excel stores whole numbers as floats often enough that ``"30.0"`` is common
    and meaningless. A genuinely fractional value is still refused: a sequence
    of 30.5 or two-and-a-half filling lines means the column holds something
    other than what its name says.
    """
    text = value.replace(",", "").strip()
    try:
        return int(text)
    except ValueError:
        pass
    try:
        as_float = float(text)
    except ValueError:
        as_float = None
    if as_float is not None and as_float.is_integer():
        return int(as_float)
    raise IngestError(
        "E-ING-006",
        f"Row {row.index}: {field} is {value!r}, which is not a whole number.",
        remediation=f"`{field}` must be an integer.",
        context={"path": table.path, "sheet": table.sheet, "row": row.index, "value": value},
    )


def _reject_duplicate_sequences(records: Sequence[SourceRecord], table: RawTable) -> None:
    """Two rows may share a sequence number; the same row twice may not.

    A drug legitimately has several equipment items at one process step, so
    ``(drug, seq)`` repeating is normal. What is not normal is the identical
    ``(drug, seq, equipment)`` triple appearing twice -- that is a copy-paste in
    the source, and it would double-count the item in the Equipment Register
    and draw two watermark icons for one machine.
    """
    seen: dict[tuple[str, int, str], int] = {}
    clashes: list[str] = []
    for record in records:
        key = (record.drug, record.process_seq, record.equipment_name.casefold())
        if key in seen:
            clashes.append(f"rows {seen[key]} and {record.row_index}: {record.equipment_name}")
        seen[key] = record.row_index

    if clashes:
        shown = "\n    ".join(clashes[:_MAX_REPORTED])
        more = (
            f"\n    (+{len(clashes) - _MAX_REPORTED} more)" if len(clashes) > _MAX_REPORTED else ""
        )
        raise IngestError(
            "E-ING-009",
            f"{len(clashes)} duplicated equipment row(s) in {table.sheet!r}.",
            remediation=f"The same drug, process sequence and equipment appear twice:\n    "
            f"{shown}{more}\n  Each would be counted separately in the Equipment Register.",
            context={"path": table.path, "sheet": table.sheet, "duplicates": len(clashes)},
        )
