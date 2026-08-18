"""Step 4's two inputs, read once: the master matrix tab and the Vendor List.

The script names its own sources: *"Refer input file - Matrix_2 - Tab 'Matrix
all options & processes' for all remaining fields."* The join it describes
matches on the drug an operation serves, but §4.3 puts no drug on a Vendor
List row: a row there is a machine, and the same machine serving three
products carries none of their names to match on. What identifies a row
instead is the matrix line it was copied from -- its process sequence number,
narrowed by option and operation to the one step that line prices -- which is
also what correctly resolves a shared machine's single Vendor List row against
every master-tab row that uses it, rather than the one whose drug happened to
match.

**All three option tiers are read, deliberately.** Every stage before this one
took a single ``--option`` and refused a stacked matrix by name, because
choosing changes the equipment set and therefore every coordinate on the
drawing. The Consolidated Options Report exists to compare the three, so here
reading all of them is the requirement rather than an oversight -- and the SOP
set still builds against one tier at a time, stated on its own title page.

**A blank cell is absent, never the word "None".** openpyxl hands back ``None``
for an empty cell, and ``str()`` on it produces a four-letter word that reads
downstream as a value somebody supplied. 138 of this matrix's Engineering Notes
cells are empty; rendering them as text would have handed the MACO
difficulty-to-clean criterion a match on every one of them.
"""

from __future__ import annotations

from collections.abc import Iterable, Mapping, Sequence
from dataclasses import dataclass
from decimal import Decimal
from pathlib import Path
from typing import Final

from openpyxl import load_workbook

from pharma_layout.errors import MatrixError
from pharma_layout.matrix.combine import combine
from pharma_layout.text import parse_quantity

__all__ = ["Row", "Source", "VendorRow", "read_source"]

#: The Vendor List's own column spellings, which differ from the matrix's for
#: the fields the join needs. Mapped here rather than taught to the shared
#: alias table, which every other source is read through.
_VENDOR_COLUMNS: Final[dict[str, str]] = {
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


def _cell(value: object) -> str:
    """A cell as trimmed text. ``None`` is empty, never the string "None"."""
    return "" if value is None else str(value).strip()


@dataclass(frozen=True, slots=True)
class Row:
    """One row of the master tab: one drug, one option, one operation."""

    index: int
    drug: str
    ingredient: str
    strength: str
    dosage_form: str
    option: str
    stage: str
    operation: str
    sequence: int
    description: str
    equipment_category: str
    equipment_name: str
    equipment_function: str
    equipment_capacity: str
    qty: int
    batch_size: str
    annual: str
    monthly: str
    daily: str
    material_of_construction: str
    contact_product: str
    cip: str
    sip: str
    automation: str
    plc: str
    scada: str
    utilities: str
    hvac: str
    grade: str
    differential_pressure: str
    monitoring: str
    cpp: str
    cqa: str
    in_process_controls: str
    sampling: str
    cleaning_method: str
    validation: str
    iq_oq_pq: str
    calibration: str
    regulatory: str
    notes: str

    @property
    def key(self) -> tuple[int, str, str]:
        """The Vendor List join key: the matrix line, not the drug on it.

        §4.3 puts no drug on a Vendor List row, so a drug-and-ingredient key
        would match nothing there. The sequence number is this row's line;
        option and operation narrow it to the one step that line prices, which
        is also what lets several drugs sharing one machine all resolve to the
        same Vendor List row rather than each needing their own.
        """
        return (self.sequence, self.option.strip().casefold(), self.operation.strip().casefold())

    @property
    def signature(self) -> tuple[str, str]:
        """§0.2 -- the equipment-sharing signature: name and capacity."""
        return (self.equipment_name.strip().casefold(), self.equipment_capacity.strip().casefold())

    @property
    def is_contact_product(self) -> bool:
        return self.contact_product.casefold().startswith("y")

    @property
    def is_automated(self) -> bool:
        """Whether the step runs a GxP computerised system."""
        return any(v.casefold().startswith("y") for v in (self.plc, self.scada))


@dataclass(frozen=True, slots=True)
class VendorRow:
    """One Vendor List row: one ranked choice for one matrix line.

    Carries no drug: §4.3 puts none on this row, because a row here is a
    machine and the same machine can serve several products. ``sequence``
    is what ties it back to the matrix line it was priced from.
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

    @property
    def key(self) -> tuple[int, str, str]:
        return (self.sequence, self.option.strip().casefold(), self.operation.strip().casefold())


@dataclass(frozen=True, slots=True)
class Source:
    """Both inputs, joined and indexed once."""

    matrix_path: Path
    vendor_path: Path | None
    rows: tuple[Row, ...]
    vendors: tuple[VendorRow, ...]

    @property
    def options(self) -> tuple[str, ...]:
        """Every option tier the matrix stacks, in the matrix's own order.

        Sorted, because the tier names begin with their number -- "1 - Premium",
        "2 - Budget" -- so alphabetical order is the tier order the script's
        comparison table prints them in.
        """
        return tuple(sorted({row.option for row in self.rows if row.option}))

    @property
    def drugs(self) -> tuple[str, ...]:
        """Unique drug names in order of first appearance.

        §0.1 letters the Sections by that order, so it is the file's order and
        not an alphabetical one -- Section A is whichever drug the matrix names
        first, which is what a reader comparing the two will expect.
        """
        seen: list[str] = []
        for row in self.rows:
            if row.drug and row.drug not in seen:
                seen.append(row.drug)
        return tuple(seen)

    def for_option(self, option: str) -> tuple[Row, ...]:
        """Every row of one tier, in process order within each drug."""
        wanted = option.strip().casefold()
        chosen = [r for r in self.rows if r.option.strip().casefold() == wanted]
        order = {name: n for n, name in enumerate(self.drugs)}
        return tuple(sorted(chosen, key=lambda r: (order.get(r.drug, 0), r.sequence, r.index)))

    def vendor_for(self, row: Row, choice: str) -> VendorRow | None:
        """The Vendor List row for one matrix record at one ranked choice."""
        wanted = row.option.strip().casefold()
        return next(
            (
                v
                for v in self.vendors
                if v.key == row.key
                and v.option.strip().casefold() == wanted
                and v.choice.strip() == choice.strip()
            ),
            None,
        )

    def choices(self) -> tuple[str, ...]:
        """The ranked choices the Vendor List actually carries."""
        return tuple(sorted({v.choice.strip() for v in self.vendors if v.choice.strip()}))


def read_source(matrix: Path, vendor_list: Path | None = None) -> Source:
    """Read the master tab and, where one is supplied, the Vendor List."""
    result = combine(matrix)
    # The full copy's headers, not the combined tab's: this reads
    # `all_rows`, which are the input's records in the input's column
    # order. The two lists diverged when the sequence moved to the front.
    columns = list(result.source_columns)
    rows = tuple(
        _row(index, dict(zip(columns, values, strict=False)))
        for index, values in enumerate(result.all_rows, start=2)
    )
    if not rows:
        raise MatrixError(
            "E-MTX-030",
            f"{matrix.name} yielded no matrix rows.",
            remediation="The SOP set is built from the master tab; an empty one has no drugs "
            "to write a Section for.",
            context={"path": str(matrix)},
        )
    return Source(
        matrix_path=matrix,
        vendor_path=vendor_list,
        rows=rows,
        vendors=_vendor_rows(vendor_list) if vendor_list else (),
    )


def _row(index: int, values: Mapping[str, object]) -> Row:
    def text(*names: str) -> str:
        return next((_cell(values[name]) for name in names if name in values), "")

    return Row(
        index=index,
        drug=text("Drug Name"),
        ingredient=text("Ingredient"),
        strength=text("Strength"),
        dosage_form=text("Dosage Form"),
        option=text("Option (1/2/3)", "Option"),
        stage=text("Manufacturing Stage"),
        operation=text("Manufacturing Operation"),
        sequence=int(parse_quantity(text("Process Sequence Number")) or 0),
        description=text("Detailed Process Description"),
        equipment_category=text("Equipment Category"),
        equipment_name=text("Equipment Name"),
        equipment_function=text("Equipment Function"),
        equipment_capacity=text("Equipment Capacity"),
        qty=int(parse_quantity(text("Number of Equipment Required")) or 1),
        batch_size=text("Recommended Batch Size"),
        annual=text("Annual Production"),
        monthly=text("Monthly Production"),
        daily=text("Daily Production"),
        material_of_construction=text("Material of Construction"),
        contact_product=text("Contact Product? (Yes/No)"),
        cip=text("CIP Required"),
        sip=text("SIP Required"),
        automation=text("Automation Level"),
        plc=text("PLC Required"),
        scada=text("SCADA Compatible"),
        utilities=text("Utility Requirements"),
        hvac=text("HVAC Classification"),
        grade=text("Cleanroom Grade"),
        differential_pressure=text("Differential Pressure Requirement"),
        monitoring=text("Environmental Monitoring Requirement"),
        cpp=text("Critical Process Parameters"),
        cqa=text("Critical Quality Attributes"),
        in_process_controls=text("In-process Controls"),
        sampling=text("Sampling Requirement"),
        cleaning_method=text("Cleaning Method"),
        validation=text("Validation Requirement"),
        iq_oq_pq=text("IQ/OQ/PQ Required"),
        calibration=text("Calibration Requirement"),
        regulatory=text("Regulatory References"),
        notes=text("Engineering Notes"),
    )


def _vendor_rows(path: Path) -> tuple[VendorRow, ...]:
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

    # A header appearing twice folds to the same field, so the later position
    # wins and the join still reads one column rather than a coin flip.
    fields: dict[int, str] = {}
    for position, cell in enumerate(raw[0]):
        field = _VENDOR_COLUMNS.get(_cell(cell).casefold())
        if field is not None:
            fields[position] = field

    return tuple(
        built
        for values in raw[1:]
        if values and any(_cell(v) for v in values)
        and (built := _vendor_row(values, fields)) is not None
    )


def _vendor_row(values: Sequence[object], fields: Mapping[int, str]) -> VendorRow | None:
    taken = {
        field: _cell(values[position])
        for position, field in fields.items()
        if position < len(values)
    }
    sequence = int(parse_quantity(taken.get("sequence", "")) or 0)
    if not sequence:
        # No line to join to. Silent rather than an error, per this module's
        # own rule: an unrecognised or absent header yields no rows, not a
        # failure, and the contract in `stages.contracts` is what turns that
        # silence into a sentence.
        return None
    return VendorRow(
        sequence=sequence,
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


def distinct(values: Iterable[str]) -> tuple[str, ...]:
    """Every distinct non-blank value, sorted -- the package's one dedupe."""
    return tuple(sorted({value.strip() for value in values if value and value.strip()}))
