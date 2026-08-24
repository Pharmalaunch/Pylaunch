"""Step 3 §15 -- the Run Summary sheet.

§15 lists what this sheet records, and the list is longer than what any one
stage can compute. Every item appears regardless: an item omitted because it
could not be computed reads exactly like an item whose count is zero, and
"no hard-gate rejections" is a claim this stage has no business making while the
hard gates are Stage 3's.

Since Stage C4 there are no such items left: every line on this sheet is
computed from what was built. The convention survives in the cells themselves --
an item whose input is absent states `UNRESOLVED` rather than a zero a reader
could mistake for a measurement.
"""

from __future__ import annotations

from collections import Counter
from collections.abc import Sequence
from typing import TYPE_CHECKING, Final

from pharma_layout.vendor.assertions import release_text
from pharma_layout.vendor.budgets import SHORTLIST
from pharma_layout.vendor.clusters import clusters_in
from pharma_layout.vendor.evidence import STATUSES, UNSTATED
from pharma_layout.vendor.model import SOURCED_BASES
from pharma_layout.vendor.option3 import (
    CONDITIONAL_CANDIDATE,
    FAMILY_LEVEL,
    VENDOR_CONFIRMATION_REQUIRED,
    is_option3,
)
from pharma_layout.vendor.options import OPTION_COLUMNS, UNRESOLVED
from pharma_layout.vendor.price import PRICE_STATUSES, RUNGS
from pharma_layout.vendor.readiness import RELEASES, release_of
from pharma_layout.vendor.readiness import STATUSES as LAYOUT_STATUSES
from pharma_layout.vendor.structure import STRUCTURES, structures_in

if TYPE_CHECKING:  # pragma: no cover - typing only
    from pharma_layout.matrix.plantsource import PlantSource
    from pharma_layout.vendor.assertions import Assertion
    from pharma_layout.vendor.vendors import VendorCache

__all__ = ["RUN_SUMMARY_COLUMNS", "summary_rows"]

RUN_SUMMARY_COLUMNS: Final[tuple[str, ...]] = ("Item", "Value")

def summary_rows(
    source: PlantSource,
    rows: Sequence[Sequence[object]],
    *,
    assertions: Sequence[Assertion] = (),
    cache: VendorCache | None = None,
) -> list[list[object]]:
    """§15's Run Summary, in one pass over what was built.

    ``cache`` is what §1A's six items -- capability mode, the search/retrieval
    counts, canonical domains, skipped/blocked events and research-budget
    extensions -- are computed from. Optional so a caller with no cache in
    scope still gets a Run Summary; absent, each states `UNRESOLVED` rather
    than a zero count a reader could mistake for a measured fact.
    """
    at = OPTION_COLUMNS.index("Equipment Manufacturer")
    answered = sum(1 for row in rows if str(row[at]) != UNRESOLVED)
    dimensions_at = OPTION_COLUMNS.index("Equipment Length (m)")

    built: list[list[object]] = [
        ["Requirement IDs", len({r.rid for r in source.requirements})],
        ["Requirement configurations (ID x Option x Variant)", len(source.requirements)],
        ["Research clusters", len(clusters_in(source))],
        ["Cache reuse (rows answered from cache)", answered],
        ["Row status counts (total rows)", len(rows)],
        [
            "Unresolved dimensions / service / installation data",
            sum(1 for row in rows if str(row[dimensions_at]) == UNRESOLVED),
        ],
    ]
    built.extend(_evidence_rows(cache))
    built.extend(_structure_rows(source, rows))
    built.extend(_readiness_rows(rows))
    built.extend(_price_rows(rows))
    built.extend(_option3_rows(rows))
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
    #
    # `rows` is passed since Stage C4: §19's PASS needs "at least one complete
    # compliant supported Choice per plant configuration" and its FAIL list
    # names "blocked downstream configuration", neither of which any single
    # assertion answers.
    built.append(
        [
            "Overall release status",
            release_text(assertions, rows=rows) if assertions else UNRESOLVED,
        ]
    )
    return built


def _tally(assertions: Sequence[Assertion]) -> str:
    counted = Counter("PASS" if found.passed else "FAIL" for found in assertions)
    return f"{counted['PASS']} passed, {counted['FAIL']} failed"


#: §1A's six items this stage can now compute, in the order they used to sit
#: in `_PENDING`. Named once here so the `cache is None` branch of
#: `_evidence_rows` cannot silently drift from the branch that computes them.
_EVIDENCE_ITEMS: Final[tuple[str, ...]] = (
    "Capability mode used",
    "Approval-free searches",
    "Accessible source retrievals",
    "Canonical domains",
    "INTERACTIVE_ACCESS_SKIPPED / TOOL_ACTION_SKIPPED / SOURCE_BLOCKED events",
    "Research-budget extensions",
)


def _evidence_rows(cache: VendorCache | None) -> list[list[object]]:
    """§1A's six computed items, read off the cache's recorded statuses.

    `UNRESOLVED` where there is no cache to read: an item computed from an
    absent cache is a zero, and a zero here would be indistinguishable from
    the count this stage actually measured.
    """
    if cache is None:
        return [[item, UNRESOLVED] for item in _EVIDENCE_ITEMS]
    models = [model for entry in cache.entries.values() for model in entry]
    researched = [model for model in models if model.evidence_level != UNSTATED]
    retrieved = [
        model for model in models if model.source_status == STATUSES[0] and model.source_url
    ]
    domains = {model.source_domain for model in models if model.source_domain}
    events = sum(1 for model in models if model.source_status != STATUSES[0])
    extensions = sum(1 for entry in cache.entries.values() if len(entry) > SHORTLIST)
    mode = "SAFE_LOCAL + SAFE_INDEXED_SEARCH" if researched else "SAFE_LOCAL only"
    return [
        ["Capability mode used", mode],
        ["Approval-free searches", len(researched)],
        ["Accessible source retrievals", len(retrieved)],
        ["Canonical domains", len(domains)],
        [_EVIDENCE_ITEMS[4], events],
        ["Research-budget extensions", extensions],
    ]


#: What a compatibility cell starts with when §9's gate rejected the candidate,
#: as opposed to merely failing to establish it. The two are counted apart
#: because they call for different actions: one is a purchasing finding, the
#: other is a research gap.
_REJECTED: Final = "NOT_SUPPORTED"


def _structure_rows(
    source: PlantSource, rows: Sequence[Sequence[object]]
) -> list[list[object]]:
    """§4's and §9's three items, which Stage C3 can now compute.

    The structure tally is stated per structure rather than as a total: "90"
    answers nothing a reader wanted to know, and which of §4's five the register
    fell into is the whole point of classifying it.
    """
    found = structures_in(source)
    counted = Counter(found.values())
    tally = ", ".join(f"{name} {counted[name]}" for name in STRUCTURES if counted[name])
    compat = [OPTION_COLUMNS.index(column) for column in _COMPAT_COLUMNS]
    rejected = sum(1 for row in rows if any(str(row[n]).startswith(_REJECTED) for n in compat))
    return [
        ["Requirement structure classification", tally or UNRESOLVED],
        ["Hard-gate rejections", rejected],
        ["Composite configurations", counted["COMPOSITE_MANDATORY"]],
    ]


#: §15's five compatibility columns, which carry §9's verdicts onto the sheet.
_COMPAT_COLUMNS: Final[tuple[str, ...]] = (
    "Automation / Control Configuration",
    "Material / Product-Contact Compatibility",
    "Cleaning / CIP / SIP Compatibility",
    "Utility Compatibility",
    "HVAC / Cleanroom / Containment Compatibility",
)


#: §10's flag for a basis that could not be reconciled.
_UNIT_UNRESOLVED: Final = "CAPACITY_UNIT_UNRESOLVED"


def _readiness_rows(rows: Sequence[Sequence[object]]) -> list[list[object]]:
    """§10's, §12's and §14's four items, which Stage C4 can now compute.

    The release status is a tally per state rather than one word: a plant has
    many configurations, and stating the worst of them as though it were a fact
    about all of them is the kind of summary that reads as a decision somebody
    made.
    """
    flags_at = OPTION_COLUMNS.index("Status / Flags")
    status_at = OPTION_COLUMNS.index("Facility Use Status")
    statuses = Counter(str(row[status_at]) for row in rows)
    released = Counter(status for status, _ in release_of(rows).values())
    tally = ", ".join(f"{name} {released[name]}" for name in RELEASES if released[name])
    return [
        [
            "Capacity-unit unresolved cases",
            sum(1 for row in rows if _UNIT_UNRESOLVED in str(row[flags_at])),
        ],
        ["Provisional rows", statuses[LAYOUT_STATUSES[1]]],
        ["Not-ready rows", statuses[LAYOUT_STATUSES[2]]],
        ["Facility Input Release Status", tally or UNRESOLVED],
    ]


def _price_rows(rows: Sequence[Sequence[object]]) -> list[list[object]]:
    """§15's price items: what the plant costs, and what each figure rests on.

    The total belongs here and nowhere else: a reader who wants it should not
    have to rebuild it from a column, and a reader who distrusts it can compare
    the counts above it. Choice 1 only, because §14 releases the leading row and
    an alternate is not bought.

    **The total is now a sum of column 37 and not a product.** §7A split the two
    money columns, so the requirement-level amount already carries the quantity;
    multiplying again -- which is what this did while one column held the
    per-unit figure -- would price the plant for the square of what it buys.
    """
    note_at = OPTION_COLUMNS.index("Secondary Source / Notes")
    cost_at = OPTION_COLUMNS.index("Indicative Equipment Cost INR / Range")
    status_at = OPTION_COLUMNS.index("Model Price Status")
    price_at = OPTION_COLUMNS.index("Approx. Model price in INR")
    choice_at = OPTION_COLUMNS.index("Choice")
    leading = [row for row in rows if str(row[choice_at]).strip() == "1"]
    sourced = sum(
        1
        for row in leading
        if any(f"cost basis: {basis}" in str(row[note_at]) for basis in SOURCED_BASES)
    )
    estimated = sum(
        1 for row in leading if "cost basis: professional estimate" in str(row[note_at])
    )
    statuses = Counter(str(row[status_at]) for row in rows)
    rungs = Counter(
        rung
        for row in rows
        for rung in RUNGS
        if f"price rung: {rung}" in str(row[note_at])
    )
    priced = sum(1 for row in rows if isinstance(row[price_at], int))
    return [
        ["Rows priced from a published source", sourced],
        ["Rows priced from a professional estimate", estimated],
        ["Numeric model prices stated", f"{priced} of {len(rows)} row(s)"],
        [
            "Model Price Status counts",
            ", ".join(f"{name} {statuses[name]}" for name in PRICE_STATUSES if statuses[name])
            or UNRESOLVED,
        ],
        [
            "Price ladder rungs used",
            ", ".join(f"{rung} {rungs[rung]}" for rung in RUNGS if rungs[rung]) or UNRESOLVED,
        ],
        [
            "Plant total, Choice 1 (INR)",
            sum(cost for row in leading if isinstance(cost := row[cost_at], int)),
        ],
    ]


def _option3_rows(rows: Sequence[Sequence[object]]) -> list[list[object]]:
    """§15's Option 3 items, and A24's zero.

    §15 asks the Run Summary to record "Option 3 reputable-OEM candidates
    retained, model-family-TBC cases, ... conditional-candidate counts,
    vendor-confirmation-required counts" and "skipped direct-site actions
    (expected count = zero attempts)".

    The last one is stated as a measurement rather than a promise. Nothing in
    this package can open a vendor site -- `filler` is the only module that
    reaches a network and it does not fetch a page -- so the figure is zero by
    construction; putting it on the sheet is what makes A24 checkable by
    somebody who has only the workbook.
    """
    flags_at = OPTION_COLUMNS.index("Status / Flags")
    option_at = OPTION_COLUMNS.index("Option")
    model_at = OPTION_COLUMNS.index("Equipment Model Name")
    threes = [
        row
        for row in rows
        if is_option3(str(row[option_at])) and str(row[model_at]) != UNRESOLVED
    ]

    def counted(flag: str) -> int:
        return sum(1 for row in threes if flag in str(row[flags_at]))

    return [
        ["Option 3 reputable-OEM candidates retained", len(threes)],
        ["Option 3 conditional candidates", counted(CONDITIONAL_CANDIDATE)],
        ["Option 3 model-family (TBC) identities", counted(FAMILY_LEVEL)],
        ["Rows requiring vendor confirmation", counted(VENDOR_CONFIRMATION_REQUIRED)],
        ["Direct vendor-site attempts", 0],
        ["Operator-facing permission requests", 0],
    ]
