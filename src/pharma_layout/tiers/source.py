"""Step 4's two inputs, read once: the master matrix tab and the Vendor List.

The script names its own sources: *"Refer input file - Matrix_2 - Tab 'Matrix
all options & processes' for all remaining fields."* The join it describes
matches on the drug an operation serves, but §4.3 puts no drug on a Vendor
List row: a row there is a machine, and the same machine serving three
products carries none of their names to match on. What identifies a row
instead is the line identity Step 2 stamps and Step 3 copies, and
:mod:`pharma_layout.model.vendorjoin` owns the matching of one to the other --
by that identity where the file states it, by row position cross-checked
against the four fields §4.3 copies where it does not, and a refusal naming the
row at fault wherever neither can be done with certainty.

**Not the sequence number, which cannot answer for a shared machine.** §6.3
gives a combined row its *first member's* sequence, so the other members carry
different ones and ask about a line the Vendor List never wrote down. Matching
this file's 147 master records on it reached 109 of them and reported the
other 38 as machines nobody priced. Every member recomputes one identity
instead, and arrives at the one row pricing the machine they share.

:mod:`pharma_layout.tiers.vendorlist` is what reads the Vendor List into the
shape the join matches on and turns a matched row back into a
:class:`~pharma_layout.tiers.vendorlist.VendorRow`. What stays here is the
master tab, and the one place the two files are put against each other.

**Nothing here handles a refusal.** ``VendorIndex.for_record`` answers ``None``
for one thing only -- the Vendor List holds no row for this line -- and
:meth:`Source.vendor_for` can hand that straight to the tier model precisely
because it cannot also mean "something was wrong and was passed over". Every
other way the two files can fail to match raises while :func:`read_source` is
building the index, and travels out of here as it stands.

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

from collections.abc import Mapping
from dataclasses import dataclass
from pathlib import Path

from pharma_layout.errors import MatrixError
from pharma_layout.matrix.combine import combine
from pharma_layout.matrix.identity import source_record_ids
from pharma_layout.matrix.plantsource import read_plant
from pharma_layout.model.vendorjoin import JoinAmbiguous, for_requirement, refuse_unpaired
from pharma_layout.text import parse_quantity
from pharma_layout.tiers.vendorlist import VendorRow, rank, read_vendor_list, record

__all__ = ["Row", "Source", "VendorRow", "read_source"]


def _cell(value: object) -> str:
    """A cell as trimmed text. ``None`` is empty, never the string "None"."""
    return "" if value is None else str(value).strip()


@dataclass(frozen=True, slots=True)
class Row:
    """One row of the master tab: one drug, one option, one operation."""

    index: int
    #: §8's id for this record, and the bridge §18 joins a vendor row through.
    source_record_id: str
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
class Source:
    """Both inputs, joined and indexed once."""

    matrix_path: Path
    vendor_path: Path | None
    rows: tuple[Row, ...]
    vendors: tuple[VendorRow, ...]
    #: The Vendor List indexed by line identity, or ``None`` where the run was
    #: given no Vendor List at all -- which is not the same as one that priced
    #: nothing, and the report says so rather than reporting a cost of zero.
    #:
    #: Required, with no default, though ``None`` is a legitimate value for it.
    #: A default would make "no Vendor List at all" the silent fallback for a
    #: caller who forgot the field, and that fallback answers ``None`` to every
    #: lookup -- the one thing ``None`` is allowed to mean here. Stating it is
    #: cheap; arriving at it by omission is not.
    #: §18's key per Source Record ID, and the Vendor Options rows to look it
    #: up in. Replaces the `VendorIndex` the superseded revision built: §18 joins
    #: on Equipment Requirement ID + Option + Configuration Variant + Choice,
    #: which are stated on both sides, so there is no digest to index by.
    requirements: Mapping[str, tuple[str, str, str]]
    vendor_rows: tuple[Mapping[str, str], ...]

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
        """The Vendor Options row for one matrix record at one ranked choice.

        Matched by §18's key, which this record reaches through the Source
        Record ID §8 gave it: the id names the requirement, and the requirement
        plus Option, Variant and Choice names the vendor row. Every member of a
        shared machine cites the same requirement, so all of them reach the one
        row that prices it. ``None`` says the file holds no row for that
        requirement, and says nothing else.
        """
        if not self.vendor_rows:
            return None
        key = self.requirements.get(row.source_record_id.strip().casefold())
        if key is None:
            return None
        found = for_requirement(self.vendor_rows, *key, choice=rank(choice))
        return None if found is None else record(found)

    def choices(self) -> tuple[str, ...]:
        """The ranked choices the Vendor List actually carries.

        Read off every row of the file rather than off the rows that resolved,
        and it can be: `model.vendorjoin` asks ``_choice_of`` of every row on
        both routes and refuses anything that is not one of §5's two
        (``E-JOIN-005``), so no row surviving :func:`read_source` can put a rank
        here that §5 does not write. A stray row appended to the file is caught
        before that -- with a ``Line ID`` it must name a line of this matrix and
        must not fill a rank twice (``E-JOIN-008``, ``E-JOIN-004``); without
        one it sends the file down the position route, where §4.1's count no
        longer holds (``E-JOIN-001``).
        """
        return tuple(sorted({v.choice.strip() for v in self.vendors if v.choice.strip()}))


def read_source(matrix: Path, vendor_list: Path | None = None) -> Source:
    """Read the master tab and, where one is supplied, the Vendor List.

    The two are matched against each other here, once, and a pair that cannot
    be matched with certainty refuses here rather than at the first lookup that
    finds nothing. The one thing done to a refusal on its way out is to write
    the file's path into it: the join is handed rows and knows no filename, and
    a user running several vendor files against one matrix is told which row of
    which file is at fault only if somebody who knows the path says so.
    """
    result = combine(matrix)
    # The full copy's headers, not the combined tab's: this reads
    # `all_rows`, which are the input's records in the input's column
    # order. The two lists diverged when the sequence moved to the front.
    columns = list(result.source_columns)
    ids = source_record_ids(result.all_rows)
    rows = tuple(
        _row(index, sid, dict(zip(columns, values, strict=False)))
        for index, (sid, values) in enumerate(
            zip(ids, result.all_rows, strict=True), start=2
        )
    )
    if not rows:
        raise MatrixError(
            "E-MTX-030",
            f"{matrix.name} yielded no matrix rows.",
            remediation="The SOP set is built from the master tab; an empty one has no drugs "
            "to write a Section for.",
            context={"path": str(matrix)},
        )
    if vendor_list is None:
        return Source(
            matrix_path=matrix,
            vendor_path=None,
            rows=rows,
            vendors=(),
            requirements={},
            vendor_rows=(),
        )
    priced = read_vendor_list(vendor_list)
    try:
        refuse_unpaired(priced)
    except JoinAmbiguous as refusal:
        refusal.context.setdefault("vendor list", str(vendor_list))
        raise
    plant = read_plant(matrix)
    return Source(
        matrix_path=matrix,
        vendor_path=vendor_list,
        rows=rows,
        vendors=tuple(record(row) for row in priced),
        requirements={
            sid.strip().casefold(): requirement.key
            for requirement in plant.requirements
            for sid in requirement.source_record_ids
        },
        vendor_rows=tuple(priced),
    )


def _row(index: int, source_record_id: str, values: Mapping[str, object]) -> Row:
    def text(*names: str) -> str:
        return next((_cell(values[name]) for name in names if name in values), "")

    return Row(
        index=index,
        source_record_id=source_record_id,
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
