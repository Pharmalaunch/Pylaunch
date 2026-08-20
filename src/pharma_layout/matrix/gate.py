"""Step 1 §10 -- the nine checks that run before a workbook is written.

§10 opens "verify all of the following programmatically (not by eye), using
hash-map/counter-based checks (O(N)), never nested per-row comparison loops" and
closes "Only after all nine checks pass should the workbook be written". So every
check here counts rather than compares, and every one of them refuses rather than
reports: §10's own instruction between the two is "Halt on any failure".

Split out of :mod:`build` when the checks grew past what that module could hold
under the 500-line rule. The seam is a real one -- everything here runs after the
rows exist and writes nothing -- but the coupling is deliberate and one way:
this reads :class:`~pharma_layout.matrix.build.Plan` and never builds one.
"""

from __future__ import annotations

from collections import Counter
from decimal import Decimal, InvalidOperation
from itertools import pairwise
from typing import TYPE_CHECKING, Final

from pharma_layout.errors import MatrixError

if TYPE_CHECKING:  # pragma: no cover - typing only
    from pharma_layout.matrix.build import Plan

__all__ = ["gate", "refuse"]

#: §7's three tiers per operation, which §10(c) counts.
TIERS_PER_OPERATION: Final = 3


def _cell_text(value: object) -> str:
    """A cell as trimmed text.

    Not `str(value or "")`: that idiom renders a pandas NaN as the string
    "nan", which reads downstream as a real value nobody supplied. A guard in
    `tests/test_static_guards.py` refuses it outright.
    """
    return "" if value is None else str(value).strip()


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


def gate(plan: Plan) -> None:
    """§10 -- the nine checks, all counting, before anything is written."""
    rows = plan.rows
    names = {drug.name for drug in plan.drugs}

    if len(names) != len(plan.drugs):
        refuse("E-MTX-010", "Two input rows carry the same drug name.",
                "Drug names key every later join; make them distinct.")

    produced = {row["Drug Name"] for row in rows}
    if produced != names:
        refuse("E-MTX-011", f"{len(names - produced)} drug(s) produced no rows.",
                "Every source drug must appear in the output (§10b).",
                {"missing": ", ".join(sorted(names - produced))})

    per_pair = Counter((row["Drug Name"], row["Manufacturing Operation"]) for row in rows)
    wrong = {p: c for p, c in per_pair.items() if c != TIERS_PER_OPERATION}
    if wrong:
        pair, count = next(iter(wrong.items()))
        refuse("E-MTX-012", f"{len(wrong)} drug-operation pair(s) do not have exactly 3 options.",
                "Each operation is offered at three tiers (§10c).",
                {"example": f"{pair[1]} on {pair[0]} has {count}"})

    keys = Counter((row["Drug Name"], row["Manufacturing Operation"], row["Option (1/2/3)"])
                   for row in rows)
    duplicates = [key for key, count in keys.items() if count > 1]
    if duplicates:
        refuse("E-MTX-013", f"{len(duplicates)} duplicate (drug, operation, option) key(s).",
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
            refuse("E-MTX-014", f"A row leaves {', '.join(empty)} blank.",
                    "These columns are never empty, and a production value is never zero "
                    "(§10e).",
                    {"drug": row["Drug Name"], "operation": row["Manufacturing Operation"]})

    if len(rows) != plan.expected_rows:
        refuse("E-MTX-015",
                f"Built {len(rows)} rows; the checksums require {plan.expected_rows}.",
                "An operation or option was dropped or duplicated (§10f).")

    for name, totals in plan.option_totals.items():
        ordered = [totals.get(label, 0) for label in _COST_ORDER]
        if any(cheaper > dearer for cheaper, dearer in pairwise(ordered)):
            refuse("E-MTX-017",
                    f"{name}: option totals {', '.join(str(total) for total in ordered)} are not "
                    "in cost order.",
                    "§10g requires Option 3 total <= Option 2 total <= Option 1 total for every "
                    "drug; §7 asks for the arithmetic to be verified rather than assumed from "
                    "the per-operation ranking.",
                    {"drug": name, **dict(zip(_COST_ORDER, ordered, strict=True))})

    for name, (built, required) in plan.per_drug_ops.items():
        if built != required:
            refuse("E-MTX-016",
                    f"{name}: {built} operations against a required floor of {required}.",
                    "The floor-size checksum is a numeric equality, not a guideline (§10h).")

    patterns = {drug.dosage_pattern for drug in plan.drugs}
    cores = {drug.archetype for drug in plan.drugs}
    if len(patterns) > 1 and len(cores) == 1:
        refuse("E-MTX-018",
                f"{len(plan.drugs)} drugs span {len(patterns)} dosage-form patterns but received "
                f"one process core ({next(iter(cores))}).",
                "§10i rejects the run: the §5.2 hash lookup was not consulted per drug. The "
                "trigger is the *input's* dosage-form patterns, not the archetypes derived from "
                "them -- two tablets of different strengths share both and are not a failure.",
                {"patterns": ", ".join(sorted(patterns)), "core": next(iter(cores))})


def refuse(
    code: str, message: str, remediation: str, context: dict[str, object] | None = None
) -> None:
    raise MatrixError(code, message, remediation=remediation, context=context)
