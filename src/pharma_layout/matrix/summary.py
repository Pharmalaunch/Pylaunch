"""Step 2 §8 and §9 -- the Summary Tab's rows.

Its own module rather than three more functions in :mod:`combine`, for the
reason the plan gives of Tab 1: `combine.py` is close enough to the 500-line
limit that a section's worth of construction crosses it. What lives here is the
report; the counts it reports come from :mod:`identity`, which is what
performed the grouping, so the summary cannot state a number the register
disagrees with.

**The verdict is the point of the tab.** §9 ends by forbidding a PASS over a
workbook with source records and no data rows -- a run that produced nothing
while every count above it still reads like a successful one. Counts alone
cannot say that; a verdict can.
"""

from __future__ import annotations

from collections import Counter
from collections.abc import Sequence
from typing import TYPE_CHECKING, Final

from pharma_layout.matrix.identity import family_index, grouping_counts
from pharma_layout.matrix.plant import (
    CAPACITY_STATUSES,
    MAIN_VARIANT,
    NORMALISED_COLUMNS,
    PLANT_COLUMNS,
    Normalisation,
)

if TYPE_CHECKING:  # pragma: no cover - typing only
    from pharma_layout.matrix.combine import Combined

__all__ = [
    "GROUPING_LABELS",
    "PLANT_LABELS",
    "STATUS_LABELS",
    "SUMMARY_LABELS",
    "UNAVAILABLE",
    "summary_rows",
]

#: §8 -- the three labels, verbatim. Step 3 has read them by these exact
#: spellings since Step 2 first shipped, so §9's rows are appended beneath
#: rather than interleaved.
SUMMARY_LABELS: Final = (
    "Total records processed in input file",
    "Total rows combined:",
    "Total rows not combined:",
)

#: §9 -- what the grouping did. Five of the ten §9 lists, and they are the five
#: that are facts about the *grouping* rather than about Tab 1.
GROUPING_LABELS: Final = (
    "Source rows",
    "Requirement families",
    "Per-Option configurations",
    "Shared requirements",
    "Dedicated requirements",
)

#: §9's remaining four, which are facts about Tab 1 -- its `Configuration
#: Variant`, its `Capacity Calculation Status` and §6's notes. They were
#: deferred while `plant_rows` was unwired: reporting a normalisation count over
#: a tab showing none would be exactly the failure-that-looks-like-success §9's
#: last line exists to prevent, and A13 named their absence rather than letting
#: it pass. Tab 1 is the shipped tab now, so they are true and they are here.
#:
#: **A13 finds two of these by substring**, not by exact label -- "vendor
#: sizing" and "normalisation" -- which is what lets the Summary spell its own
#: rows. Renaming either past those substrings passes every test in this module
#: and fails A13, which is the intended direction: the assertion is the
#: authority on what a release has to state.
PLANT_LABELS: Final = (
    "Split / integrated variants",
    "Capacity mismatches detected",
    "Capacity mismatches repaired",
    "GMP normalisations",
)

#: §7's four statuses, spelled for a reader rather than for a machine, in §7's
#: order. All four are reported, not only the one A13 asks for: a
#: vendor-sizing figure alone cannot be told from a small one because the plant
#: is simple or a large one because three statuses collapsed behind it, and the
#: four together have to account for every row of Tab 1.
STATUS_LABELS: Final = (
    "Capacity status: calculated",
    "Capacity status: vendor sizing required",
    "Capacity status: unit basis unresolved",
    "Capacity status: scheduling required",
)

#: The header the per-normalisation listing sits under, and the two columns it
#: writes. §9 asks for the citation; the values are what make an entry
#: checkable against the tab rather than merely countable.
_LISTING_HEADER: Final = "GMP normalisations, by requirement / Option / source records"

#: Nothing in this generator repairs a capacity mismatch, so the repaired count
#: is 0 -- and says why on the row beneath it. §10's step 1 does ask for repair
#: before writing, so a bare 0 beside a non-zero "detected" reads as a step that
#: was skipped rather than one that was deliberately not taken. §7 is the reason:
#: an unresolved count is deferred to vendor sizing and flagged, not guessed at,
#: because a repaired figure a purchaser cannot trace is worse than a flagged
#: gap they can.
_NO_REPAIRS: Final = 0
_REPAIR_BASIS: Final = (
    "Capacity mismatches repaired -- basis",
    "None repaired by design: §7 defers an unresolved count to vendor sizing and "
    "flags it on the row rather than choosing a figure. §10's repair step covers "
    "narrative and identity consistency, which A4 and A8 gate.",
)

#: What a grouping count says when the input cannot be grouped at all. Not 0 --
#: zero families is a claim about the portfolio, and this is one about the
#: columns it arrived with.
UNAVAILABLE: Final = "UNAVAILABLE"

#: The verdict row's label, and the token §9 forbids over an empty workbook.
_OVERALL: Final = "Overall"
_PASS: Final = "PASS"
_FAIL: Final = "FAIL"


def summary_rows(
    result: Combined,
    *,
    plant: Sequence[Sequence[object]] = (),
    normalisations: Sequence[Normalisation] = (),
) -> list[list[object]]:
    """§9's ten items, then its verdict, then its per-normalisation listing.

    ``plant`` and ``normalisations`` are Tab 1 and the §6 rewrites that built
    it, handed over by :func:`~pharma_layout.matrix.combine.sheets` from the one
    call that produced both. Counting off the rows that ship rather than
    re-deriving them is the whole point: a Summary that ran the grouping or the
    §6 rules a second time could state a number the tab beside it disagrees
    with, and a reader has no way to tell which of the two is wrong.

    Both default to empty, and an empty Tab 1 reports four honest zeros. That is
    not a placeholder: a workbook with no requirements has no split variants and
    no normalisations, and :func:`_verdict` is what refuses to call such a run a
    PASS when the input had records.
    """
    index = family_index(result.source_columns)
    grouping = None if index is None else grouping_counts(result.all_rows, index)
    stated: tuple[object, ...] = (
        (len(result.all_rows), *(UNAVAILABLE,) * 4)
        if grouping is None
        else (
            grouping.source_rows,
            grouping.families,
            grouping.configurations,
            grouping.shared,
            grouping.dedicated,
        )
    )
    values = (result.processed, result.combined, result.not_combined, *stated)
    rows: list[list[object]] = [
        [label, value]
        for label, value in zip((*SUMMARY_LABELS, *GROUPING_LABELS), values, strict=True)
    ]
    rows.extend(_plant_counts(plant, normalisations))
    rows.append([_OVERALL, _verdict(result)])
    rows.extend(_listing(normalisations))
    return rows


def _plant_counts(
    plant: Sequence[Sequence[object]], normalisations: Sequence[Normalisation]
) -> list[list[object]]:
    """§9's four Tab-1 facts, and §7's four statuses behind one of them."""
    variant_at = PLANT_COLUMNS.index("Configuration Variant")
    status_at = PLANT_COLUMNS.index("Capacity Calculation Status")
    seen = Counter(str(row[status_at]).strip() for row in plant)

    # "Mismatch" is every row whose arithmetic did not resolve -- the three
    # statuses that are not CALCULATED. Two of them publish no count at all and
    # the third publishes one pending a changeover study, so all three are
    # differences a purchaser has to settle before ordering.
    detected = sum(seen[status] for status in CAPACITY_STATUSES[1:])
    splits = sum(1 for row in plant if str(row[variant_at]).strip() != MAIN_VARIANT)

    counts = (splits, detected, _NO_REPAIRS, len(normalisations))
    rows: list[list[object]] = [
        [label, value] for label, value in zip(PLANT_LABELS, counts, strict=True)
    ]
    rows.insert(PLANT_LABELS.index("Capacity mismatches repaired") + 1, list(_REPAIR_BASIS))
    rows.extend(
        [label, seen[status]]
        for label, status in zip(STATUS_LABELS, CAPACITY_STATUSES, strict=True)
    )
    rows.extend([f"GMP normalisations: {column}", n] for column, n in _by_column(normalisations))
    return rows


def _by_column(normalisations: Sequence[Normalisation]) -> list[tuple[str, int]]:
    """How many rewrites each §6 rule made, in §6's own order.

    Every rule is listed, including the ones that fired on nothing. A rule
    missing from the report reads as a rule that did not apply here, and a rule
    reading 0 reads as one that applied and changed nothing -- and only the
    second of those is a fact this can stand behind.
    """
    seen = Counter(entry.column for entry in normalisations)
    return [(column, seen[column]) for column in NORMALISED_COLUMNS]


def _listing(normalisations: Sequence[Normalisation]) -> list[list[object]]:
    """§9's listing: every rewrite, cited and checkable.

    The count above it is a number a reader cannot look up. This is what makes
    it findable -- the citation is §9's own key, and the two values are what let
    a reviewer decide the rule was right rather than only that it ran.
    """
    if not normalisations:
        return []
    rows: list[list[object]] = [[_LISTING_HEADER, ""]]
    rows.extend(
        [entry.citation, f"{entry.column} || FROM: {entry.was} || TO: {entry.now}"]
        for entry in normalisations
    )
    return rows


def _verdict(result: Combined) -> str:
    """§9's last line -- PASS is a claim, withheld where the workbook cannot
    support it.

    Two ways it cannot: §8's identity failing means a record was counted twice
    or not at all, and source records with no data row on a tab mean the run
    produced nothing. :func:`~pharma_layout.matrix.combine.combine` raises on
    the first and cannot produce the second, which is precisely why both are
    checked here -- a `Combined` assembled any other way reaches this function
    unvalidated, and an unchecked verdict is a PASS nobody derived.
    """
    if result.combined + result.not_combined != result.processed:
        return _FAIL
    if result.processed and not (result.combined_rows and result.all_rows):
        return _FAIL
    return _PASS
