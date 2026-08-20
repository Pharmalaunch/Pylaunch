"""Reading the drugs list and expanding it into rows (Step 1 §3, §6, §10).

Three jobs, in the order §6 fixes them: normalise every input row into a drug,
build each drug's operation list and check its length against the floor-size
checksum, then emit three priced rows per operation and check the total.

**The gate is the reason this file is shaped the way it is.** §10 requires nine
checks to pass before a workbook is written, all of them counting rather than
inspecting. That is not ceremony: a generator that drops an operation produces a
facility missing a room, and every stage after this one would accept the shorter
list without a murmur. So the count is compared against a number the operation
library derives independently, the comparison happens before anything is
written, and a failure halts instead of trimming.

**Inference is recorded, never silent.** §3 allows a missing field to be inferred
from the ones present -- an ingredient read out of a drug name, a strength
parsed from free text -- and requires the inference to reach Engineering Notes.
A value guessed quietly is indistinguishable from a value that was supplied.
"""

from __future__ import annotations

import re
from collections import Counter
from dataclasses import dataclass, field
from decimal import Decimal, InvalidOperation
from itertools import pairwise
from pathlib import Path
from typing import Any, Final

from openpyxl import load_workbook

from pharma_layout.errors import MatrixError
from pharma_layout.matrix.archetype import classify
from pharma_layout.matrix.attributes import derive, validation_requirement
from pharma_layout.matrix.operations import checksum, operations_for, sequence_numbers
from pharma_layout.matrix.tiers import inversion_note, rank

__all__ = ["Drug", "MatrixRow", "Plan", "build", "read_drugs"]

#: §3 -- the defaults when the source states no alternate basis.
DEFAULT_WORKING_DAYS: Final = 300
DEFAULT_MONTHS: Final = 12
#: §7/§9 -- the working day the unit count is sized against.
DEFAULT_OPERATING_HOURS: Final = 16
#: What Step 1 writes in ``Number of Equipment Required``, and it is one.
#:
#: **Step 1 has no rate to size a line from.** §7's rate table exists to rank
#: the three tiers against one another -- a tier needing four machines costs
#: more than one needing two -- and its figures are a pricing device, deliberately
#: below what a real machine does. Publishing a division by them as a machine
#: count states an engineering quantity this stage has no basis for.
#:
#: It also produced a matrix this tool's own next stage refused. Room sizing
#: honours the column (SPEC-v2 §7e) and caps it at
#: ``limits.max_equipment_qty_per_row`` precisely because the column is
#: sometimes a throughput calculation wearing a machine count's name. Step 1
#: was writing exactly that, so an ordinary high-volume product -- fifty
#: million tablets a year -- generated a matrix that could not be drawn, and
#: died on a limit rather than producing a layout.
#:
#: One is not a placeholder here; it is §8's own answer. §8 sizes a line as
#: ``ceil(demand / (rated x hours x OEE))`` **where a rated throughput is
#: known**, and one machine otherwise. Step 1 knows no rated throughput --
#: that is a fact about a real machine, which Step 3's vendor lookup supplies
#: and freezes. So one is what the formula says, and Step 3 supersedes it with
#: the sized count once there is something to size against.
#:
#: The tier's own figure is not lost: it is recorded in Engineering Notes,
#: named as a pricing assumption, where nothing reads it as a count.
_STEP_ONE_QTY: Final = 1

#: §9 -- the recommended batch size, as a fraction of annual volume. An
#: engineering estimate set once per drug on the Basis sheet, never per row.
_BATCH_DIVISOR: Final = 100
#: §7 -- every operation is offered at exactly three tiers, so every
#: drug-operation pair owns exactly three rows. §10(c) gates on it.
TIERS_PER_OPERATION: Final = 3

#: The headers §3 looks for, by role. Matched on text, never position.
_HEADERS: Final[dict[str, tuple[str, ...]]] = {
    "name": ("drug name", "drug", "product name"),
    "equivalent": ("equivalent", "reference product", "innovator"),
    "dosage": ("dosage", "dose", "dosage form", "strength"),
    "volume": ("annual volume", "annual production", "volume"),
    "working_days": ("working days/year", "working days"),
    "months": ("months/year", "months"),
}

_SCALE: Final = {
    "million": 1_000_000,
    "billion": 1_000_000_000,
    "lakh": 100_000,
    "crore": 10_000_000,
}
_NUMBER: Final = re.compile(r"[\d][\d,\.]*")
#: A strength stated inside a drug name: "110 mg/vial", "40 mg".
_STRENGTH: Final = re.compile(r"(\d[\d.]*\s*(?:mg|mcg|g|ml|iu|units?)\s*(?:/\s*\w+)?)", re.I)
#: Where an API name stops and its presentation begins.
_NAME_STOP: Final = re.compile(
    r"\s*[-.,]|\s+(?:powder|solution|injection|intravenous|for\b|tablet|capsule|cream)",
    re.I,
)


@dataclass(frozen=True, slots=True)
class Drug:
    """One normalised input row, with every inference it required."""

    name: str
    ingredient: str
    strength: str
    annual_volume: Decimal
    working_days: int
    months: int
    batch_size: Decimal
    archetype: str
    notes: tuple[str, ...] = ()
    #: §10(i)'s "Dosage Form pattern" -- the dosage-form family the input text
    #: matched, kept beside the archetype derived from it because the gate has
    #: to compare the two.
    dosage_pattern: str = ""
    #: §12 -- whether §4's documented default supplied the archetype.
    defaulted: bool = False

    @property
    def daily(self) -> Decimal:
        return self.annual_volume / Decimal(self.working_days)

    @property
    def monthly(self) -> Decimal:
        return self.annual_volume / Decimal(self.months)


@dataclass(frozen=True, slots=True)
class MatrixRow(dict[str, Any]):
    """One output row. A mapping so the writer stays column-order agnostic."""


@dataclass(slots=True)
class Plan:
    """Everything a run produced, plus what the appendix has to state."""

    drugs: tuple[Drug, ...]
    rows: tuple[dict[str, Any], ...]
    expected_rows: int
    per_drug_ops: dict[str, tuple[int, int]] = field(default_factory=dict)
    archetype_mix: Counter[str] = field(default_factory=Counter)
    #: §10(g) -- each drug's total cost per Option label, summed across its
    #: operations. Accumulated during expansion rather than read back off the
    #: rows, because §7's price is what ranked the tiers and it is not one of
    #: §2's forty columns; the row cannot be asked what it cost.
    option_totals: dict[str, dict[str, int]] = field(default_factory=dict)


def _cell_text(value: object) -> str:
    """A cell as trimmed text.

    Not `str(value or "")`: that idiom renders a pandas NaN as the string
    "nan", which reads downstream as a real value nobody supplied. A guard in
    `tests/test_static_guards.py` refuses it outright.
    """
    return "" if value is None else str(value).strip()


def _volume(raw: object) -> Decimal:
    """A volume that may be written '10 million' or '10,000,000'."""
    text = _cell_text(raw).lower()
    match = _NUMBER.search(text)
    if match is None:
        return Decimal(0)
    value = Decimal(match.group().replace(",", ""))
    for word, factor in _SCALE.items():
        if word in text:
            return value * factor
    return value


def read_drugs(path: Path) -> tuple[Drug, ...]:
    """§3 -- read the workbook once and normalise every surviving row."""
    if not path.is_file():
        _refuse(
            "E-MTX-005",
            f"No such drugs list: {path}",
            "Check the path to the drugs workbook.",
        )
    workbook = load_workbook(path, data_only=True, read_only=True)
    sheet = workbook.worksheets[0]
    rows = [row for row in sheet.iter_rows(values_only=True) if row and any(row)]
    workbook.close()
    if not rows:
        _refuse(
            "E-MTX-001", f"{path.name} holds no rows.", "Supply a drugs list with a header row."
        )

    header = {_cell_text(cell).lower(): index for index, cell in enumerate(rows[0])}
    columns = {
        role: next((header[a] for a in aliases if a in header), None)
        for role, aliases in _HEADERS.items()
    }
    if columns["name"] is None:
        _refuse(
            "E-MTX-002",
            f"{path.name} has no drug-name column.",
            f"One header must read one of: {', '.join(_HEADERS['name'])}.",
            {"headers": ", ".join(sorted(header))},
        )

    def cell(row: tuple[Any, ...], role: str) -> str:
        index = columns[role]
        return "" if index is None or index >= len(row) else _cell_text(row[index])

    drugs: list[Drug] = []
    for row in rows[1:]:
        name = cell(row, "name")
        if not name:
            continue
        drugs.append(
            _normalise(
                name,
                equivalent=cell(row, "equivalent"),
                dosage=cell(row, "dosage"),
                volume=cell(row, "volume"),
                working_days=cell(row, "working_days"),
                months=cell(row, "months"),
            )
        )
    if not drugs:
        _refuse(
            "E-MTX-003",
            f"{path.name} holds no drug rows.",
            "Every row below the header was blank.",
        )
    return tuple(drugs)


def _normalise(
    name: str,
    *,
    equivalent: str,
    dosage: str,
    volume: str,
    working_days: str,
    months: str,
) -> Drug:
    notes: list[str] = []
    classification = classify(name, dosage, equivalent)
    notes.extend(classification.notes)

    stop = _NAME_STOP.search(name)
    ingredient = (name[: stop.start()] if stop else name).strip(" -.,").title()
    notes.append(
        f"Ingredient '{ingredient}' was inferred from the drug name; the source has no "
        "ingredient column (§3)."
    )

    strength_match = _STRENGTH.search(name) or _STRENGTH.search(dosage)
    strength = strength_match.group(1).strip() if strength_match else ""
    if strength and dosage and dosage.lower() not in strength.lower():
        strength = f"{strength} ({dosage})"
    if not strength:
        strength = dosage or "Not stated in source"
        notes.append("Strength: no strength pattern found in the drug name; the dosage text "
                     "was carried through unchanged (§3).")

    days = int(_volume(working_days)) or DEFAULT_WORKING_DAYS
    every = int(_volume(months)) or DEFAULT_MONTHS
    if not working_days:
        notes.append(
            f"Working days/year: the source stated no alternate basis, so §3's default of "
            f"{DEFAULT_WORKING_DAYS} was applied and recorded on the Basis sheet."
        )

    annual = _volume(volume)
    return Drug(
        name=name.strip(),
        ingredient=ingredient,
        strength=strength,
        annual_volume=annual,
        working_days=days,
        months=every,
        batch_size=annual / Decimal(_BATCH_DIVISOR) if annual else Decimal(0),
        archetype=classification.archetype,
        dosage_pattern=classification.pattern,
        defaulted=classification.defaulted,
        notes=tuple(notes),
    )


def build(drugs: tuple[Drug, ...], *, operating_hours: int = DEFAULT_OPERATING_HOURS) -> Plan:
    """§6 -- expand every drug into three priced rows per operation."""
    plan = Plan(drugs=drugs, rows=(), expected_rows=0)
    rows: list[dict[str, Any]] = []
    expected = 0

    for drug in drugs:
        operations = operations_for(drug.archetype)
        required = checksum(drug.archetype)
        if len(operations) != required:
            _refuse(
                "E-MTX-004",
                f"{drug.name}: built {len(operations)} operations, the §5.3 checksum requires "
                f"{required}.",
                "The operation library and the checksum table disagree; reconcile before running.",
                {"archetype": drug.archetype},
            )
        plan.per_drug_ops[drug.name] = (len(operations), required)
        plan.archetype_mix[drug.archetype] += 1
        expected += required * TIERS_PER_OPERATION

        sterile = "parenteral" in drug.archetype.lower() or "ophthalmic" in drug.archetype.lower()
        for sequence, operation in zip(sequence_numbers(len(operations)), operations, strict=True):
            attributes, gaps = derive(operation, drug.archetype, sterile=sterile)
            priced = rank(attributes["Equipment Category"], drug.daily, operating_hours)
            inversion = inversion_note(priced)
            totals = plan.option_totals.setdefault(drug.name, {})
            for entry in priced:
                totals[entry.option] = totals.get(entry.option, 0) + entry.price
            rows.extend(
                _row(
                    drug,
                    operation,
                    sequence=sequence,
                    attributes=attributes,
                    entry=entry,
                    gaps=gaps,
                    inversion=inversion,
                )
                for entry in priced
            )

    plan.rows = tuple(rows)
    plan.expected_rows = expected
    _gate(plan)
    return plan


def _row(
    drug: Drug,
    operation: Any,
    *,
    sequence: int,
    attributes: dict[str, str],
    entry: Any,
    gaps: list[str],
    inversion: str,
) -> dict[str, Any]:
    category = attributes["Equipment Category"]
    notes = [*gaps]
    if inversion:
        notes.append(inversion)
    if entry.units > 1:
        # Recorded, not published as a count. See `_STEP_ONE_QTY` for why the
        # column beside it says one.
        notes.append(
            f"Tier ranking assumed {entry.units} unit(s) of this machine to carry the "
            f"daily volume at {entry.capacity}. That figure prices the three tiers "
            f"against each other; it is not a machine count, because the rate behind "
            f"it is this generator's own pricing rate and not a real machine's. "
            f"Step 3 sizes the line from the rated throughput the vendor lookup "
            f"records (§8)."
        )
    return {
        "Drug Name": drug.name,
        "Ingredient": drug.ingredient,
        "Strength": drug.strength,
        "Option (1/2/3)": entry.option,
        "Dosage Form": drug.archetype,
        "Manufacturing Stage": operation.stage,
        "Manufacturing Operation": operation.name,
        "Detailed Process Description": (
            f"{operation.name}: {operation.stage.lower()} step for {drug.ingredient}, "
            f"executed on {entry.tier.label.lower()} equipment."
        ),
        "Process Sequence Number": sequence,
        "Equipment Category": category,
        "Equipment Name": f"{entry.tier.label} {category} for {operation.name}",
        "Equipment Model Name": "",
        "Equipment Manufacturer": "",
        "Equipment Function": f"{operation.name} within the {operation.stage} stage.",
        "Equipment Capacity": entry.capacity,
        "Number of Equipment Required": _STEP_ONE_QTY,
        "Recommended Batch Size": drug.batch_size,
        "Annual Production": drug.annual_volume,
        "Monthly Production": drug.monthly,
        "Daily Production": drug.daily,
        "Automation Level": entry.tier.label,
        "PLC Required": entry.tier.plc,
        "SCADA Compatible": entry.tier.scada,
        "Utility Requirements": _utilities(attributes),
        "Critical Process Parameters": _cpp(operation),
        "Critical Quality Attributes": _cqa(attributes),
        "In-process Controls": f"In-process checks appropriate to {operation.name}.",
        "Sampling Requirement": "In-process sampling per batch record.",
        "Calibration Requirement": _calibration(category),
        "Validation Requirement": validation_requirement(
            operation,
            contact=attributes["Contact Product? (Yes/No)"] == "Yes",
            plc=entry.tier.plc == "Yes",
        ),
        "Engineering Notes": " ".join(notes),
        **attributes,
    }


def _utilities(attributes: dict[str, str]) -> str:
    if attributes["Contact Product? (Yes/No)"] == "Yes":
        return "Purified Water/WFI (as applicable), Clean/Compressed Air, Electrical Power"
    return "Electrical Power, HVAC"


def _cpp(operation: Any) -> str:
    return f"Time, temperature and the parameters governing {operation.name.lower()}."


def _cqa(attributes: dict[str, str]) -> str:
    if attributes["Cleanroom Grade"].startswith("Grade A"):
        return "Sterility, particulate matter, container closure integrity, assay/potency"
    return "Assay/potency, uniformity, appearance"


def _calibration(category: str) -> str:
    """Rule 7 -- 6-monthly by default; balances and testers run to their own cycle."""
    lowered = category.lower()
    if "weighing" in lowered or "balance" in lowered:
        return "6-monthly calibration (balance/weighing element)"
    if "tester" in lowered or "integrity" in lowered:
        return "Per-use verification + annual full calibration"
    return "6-monthly calibration (temperature/pressure/flow/weight sensors as applicable)"


#: §10(e)'s "production value" -- the four columns §9 derives from the Basis
#: sheet. Named here because the clause does not name them and the reader of a
#: refusal needs to know which four were checked.
_PRODUCTION_COLUMNS: Final = (
    "Annual Production",
    "Monthly Production",
    "Daily Production",
    "Recommended Batch Size",
)


def _positive(value: object) -> bool:
    """Whether a production cell states a number above zero.

    Blank, `None` and unparseable all read as absent. So does zero: §9 sizes
    every tier from these figures, and a zero volume prices three tiers at one
    unit each and ranks them by a tie -- an answer, arrived at from nothing.
    """
    text = _cell_text(value)
    if not text:
        return False
    try:
        return Decimal(text.replace(",", "")) > 0
    except InvalidOperation:
        return False


#: §10(g)'s comparison order: cheapest label first. Spelled here rather than
#: derived from `tiers.rank`'s return order, because the gate exists to catch a
#: disagreement with that function and must not read its answer to do so.
_COST_ORDER: Final = ("3 - Lowest-cost", "2 - Budget", "1 - Premium")


def _gate(plan: Plan) -> None:
    """§10 -- the nine checks, all counting, before anything is written."""
    rows = plan.rows
    names = {drug.name for drug in plan.drugs}

    if len(names) != len(plan.drugs):
        _refuse("E-MTX-010", "Two input rows carry the same drug name.",
                "Drug names key every later join; make them distinct.")

    produced = {row["Drug Name"] for row in rows}
    if produced != names:
        _refuse("E-MTX-011", f"{len(names - produced)} drug(s) produced no rows.",
                "Every source drug must appear in the output (§10b).",
                {"missing": ", ".join(sorted(names - produced))})

    per_pair = Counter((row["Drug Name"], row["Manufacturing Operation"]) for row in rows)
    wrong = {p: c for p, c in per_pair.items() if c != TIERS_PER_OPERATION}
    if wrong:
        pair, count = next(iter(wrong.items()))
        _refuse("E-MTX-012", f"{len(wrong)} drug-operation pair(s) do not have exactly 3 options.",
                "Each operation is offered at three tiers (§10c).",
                {"example": f"{pair[1]} on {pair[0]} has {count}"})

    keys = Counter((row["Drug Name"], row["Manufacturing Operation"], row["Option (1/2/3)"])
                   for row in rows)
    duplicates = [key for key, count in keys.items() if count > 1]
    if duplicates:
        _refuse("E-MTX-013", f"{len(duplicates)} duplicate (drug, operation, option) key(s).",
                "Each combination appears once (§10d).", {"example": str(duplicates[0])})

    required_blank = ("Drug Name", "Option (1/2/3)", "Ingredient", "Manufacturing Stage",
                      "Manufacturing Operation", "Equipment Name")
    for row in rows:
        empty = [field_ for field_ in required_blank if not _cell_text(row[field_])]
        # §10(e) ends "or production value", which is a different test from the
        # six above: these columns are numbers, and the value that fails is not
        # a blank cell but a zero. `_volume` returns Decimal(0) for an Annual
        # Volume it could not parse, so an unreadable input produces a complete
        # matrix sized against nothing -- every row present, only the arithmetic
        # empty, which is the shape a reader is least likely to question.
        empty += [column for column in _PRODUCTION_COLUMNS if not _positive(row.get(column))]
        if empty:
            _refuse("E-MTX-014", f"A row leaves {', '.join(empty)} blank.",
                    "These columns are never empty, and a production value is never zero "
                    "(§10e).",
                    {"drug": row["Drug Name"], "operation": row["Manufacturing Operation"]})

    if len(rows) != plan.expected_rows:
        _refuse("E-MTX-015",
                f"Built {len(rows)} rows; the checksums require {plan.expected_rows}.",
                "An operation or option was dropped or duplicated (§10f).")

    for name, totals in plan.option_totals.items():
        ordered = [totals.get(label, 0) for label in _COST_ORDER]
        if any(cheaper > dearer for cheaper, dearer in pairwise(ordered)):
            _refuse("E-MTX-017",
                    f"{name}: option totals {', '.join(str(total) for total in ordered)} are not "
                    "in cost order.",
                    "§10g requires Option 3 total <= Option 2 total <= Option 1 total for every "
                    "drug; §7 asks for the arithmetic to be verified rather than assumed from "
                    "the per-operation ranking.",
                    {"drug": name, **dict(zip(_COST_ORDER, ordered, strict=True))})

    for name, (built, required) in plan.per_drug_ops.items():
        if built != required:
            _refuse("E-MTX-016",
                    f"{name}: {built} operations against a required floor of {required}.",
                    "The floor-size checksum is a numeric equality, not a guideline (§10h).")

    patterns = {drug.dosage_pattern for drug in plan.drugs}
    cores = {drug.archetype for drug in plan.drugs}
    if len(patterns) > 1 and len(cores) == 1:
        _refuse("E-MTX-018",
                f"{len(plan.drugs)} drugs span {len(patterns)} dosage-form patterns but received "
                f"one process core ({next(iter(cores))}).",
                "§10i rejects the run: the §5.2 hash lookup was not consulted per drug. The "
                "trigger is the *input's* dosage-form patterns, not the archetypes derived from "
                "them -- two tablets of different strengths share both and are not a failure.",
                {"patterns": ", ".join(sorted(patterns)), "core": next(iter(cores))})


def _refuse(
    code: str, message: str, remediation: str, context: dict[str, object] | None = None
) -> None:
    raise MatrixError(code, message, remediation=remediation, context=context)
