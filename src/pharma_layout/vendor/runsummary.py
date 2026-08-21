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
from pharma_layout.vendor.budgets import SHORTLIST
from pharma_layout.vendor.clusters import clusters_in
from pharma_layout.vendor.evidence import STATUSES, UNSTATED
from pharma_layout.vendor.options import OPTION_COLUMNS, UNRESOLVED
from pharma_layout.vendor.structure import STRUCTURES, structures_in

if TYPE_CHECKING:  # pragma: no cover - typing only
    from pharma_layout.matrix.plantsource import PlantSource
    from pharma_layout.vendor.assertions import Assertion
    from pharma_layout.vendor.vendors import VendorCache

__all__ = ["RUN_SUMMARY_COLUMNS", "summary_rows"]

RUN_SUMMARY_COLUMNS: Final[tuple[str, ...]] = ("Item", "Value")

#: §15's items this stage cannot yet compute, and the stage that will. Stated
#: rather than omitted, and stated with the reason: a reader deciding whether to
#: trust a blank needs to know it is a gap and not a zero.
_PENDING: Final[tuple[tuple[str, str], ...]] = (
    ("Capacity-unit unresolved cases", "§10 -- capacity and unit reconciliation"),
    ("Provisional rows", "§12 -- row-level Facility Use Status"),
    ("Not-ready rows", "§12 -- row-level Facility Use Status"),
    ("Facility Input Release Status", "§14 -- the configuration release gate"),
)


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
    mode = "SAFE_LOCAL + SAFE_RESEARCH" if researched else "SAFE_LOCAL only"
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
