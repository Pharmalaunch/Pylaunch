"""Step 3 §15 -- the Run Summary sheet.

§15 lists what this sheet records, and the list is longer than what any one
stage can compute. Every item appears regardless: an item omitted because it
could not be computed reads exactly like an item whose count is zero, and
"no hard-gate rejections" is a claim this stage has no business making while the
hard gates are Stage 3's.

So the items this stage cannot compute state `UNRESOLVED`, which is the same
convention `options.py` uses for the same reason and which §16's assertions
count.
"""

from __future__ import annotations

from collections import Counter
from collections.abc import Sequence
from typing import TYPE_CHECKING, Final

from pharma_layout.vendor.assertions import release_text
from pharma_layout.vendor.options import OPTION_COLUMNS, UNRESOLVED

if TYPE_CHECKING:  # pragma: no cover - typing only
    from pharma_layout.matrix.plantsource import PlantSource
    from pharma_layout.vendor.assertions import Assertion

__all__ = ["RUN_SUMMARY_COLUMNS", "summary_rows"]

RUN_SUMMARY_COLUMNS: Final[tuple[str, ...]] = ("Item", "Value")

#: §15's items this stage cannot yet compute, and the stage that will. Stated
#: rather than omitted, and stated with the reason: a reader deciding whether to
#: trust a blank needs to know it is a gap and not a zero.
_PENDING: Final[tuple[tuple[str, str], ...]] = (
    ("Requirement structure classification", "§4 -- requirement decomposition"),
    ("Capability mode used", "§1A -- the permission-safe capability map"),
    ("Approval-free searches", "§7 -- the evidence protocol"),
    ("Accessible source retrievals", "§7 -- the evidence protocol"),
    ("Canonical domains", "§6 -- evidence caching by canonical domain"),
    ("Hard-gate rejections", "§9 -- the hard technical/GMP gates"),
    ("Capacity-unit unresolved cases", "§10 -- capacity and unit reconciliation"),
    ("Composite configurations", "§4 -- COMPOSITE_MANDATORY handling"),
    ("Provisional rows", "§12 -- row-level Facility Use Status"),
    ("Not-ready rows", "§12 -- row-level Facility Use Status"),
    (
        "INTERACTIVE_ACCESS_SKIPPED / TOOL_ACTION_SKIPPED / SOURCE_BLOCKED events",
        "§1A -- source statuses",
    ),
    ("Research-budget extensions", "§8 -- research budgets and escalation"),
    ("Facility Input Release Status", "§14 -- the configuration release gate"),
)


def summary_rows(
    source: PlantSource,
    rows: Sequence[Sequence[object]],
    *,
    assertions: Sequence[Assertion] = (),
) -> list[list[object]]:
    """§15's Run Summary, in one pass over what was built."""
    at = OPTION_COLUMNS.index("Equipment Manufacturer")
    answered = sum(1 for row in rows if str(row[at]) != UNRESOLVED)
    dimensions_at = OPTION_COLUMNS.index("Equipment Length (m)")

    built: list[list[object]] = [
        ["Requirement IDs", len({r.rid for r in source.requirements})],
        ["Requirement configurations (ID x Option x Variant)", len(source.requirements)],
        ["Research clusters", len(source.requirements)],
        ["Cache reuse (rows answered from cache)", answered],
        ["Row status counts (total rows)", len(rows)],
        [
            "Unresolved dimensions / service / installation data",
            sum(1 for row in rows if str(row[dimensions_at]) == UNRESOLVED),
        ],
    ]
    built.extend([f"{item} -- pending {owner}", UNRESOLVED] for item, owner in _PENDING)
    built.extend(
        [f"Assertion {found.aid} {found.title}", "PASS" if found.passed else "FAIL"]
        for found in assertions
    )
    # Unconditional, unlike the per-assertion rows above: the tally is a fact
    # about whatever `assertions` this call was actually handed, empty or not
    # -- "0 passed, 0 failed" is what's true before Task 4 supplies real ones,
    # not a gap to suppress the way the `_PENDING` lines are.
    built.append(["Assertion results", _tally(assertions)])
    # Guarded, unlike the tally above: `release_text` treats an empty sequence
    # as vacuously PASS (`all(item.passed for item in ())` is `True`), which
    # would misreport "nothing was checked" as "everything passed" -- exactly
    # the fabrication this module's convention forbids. With no assertions to
    # judge from, the status itself is an unresolved fact, not a computed one,
    # so it states `UNRESOLVED` rather than a value the empty input cannot back.
    built.append(
        ["Overall release status", release_text(assertions) if assertions else UNRESOLVED]
    )
    return built


def _tally(assertions: Sequence[Assertion]) -> str:
    counted = Counter("PASS" if found.passed else "FAIL" for found in assertions)
    return f"{counted['PASS']} passed, {counted['FAIL']} failed"
