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

from typing import TYPE_CHECKING, Final

from pharma_layout.matrix.identity import family_index, grouping_counts

if TYPE_CHECKING:  # pragma: no cover - typing only
    from pharma_layout.matrix.combine import Combined

__all__ = ["GROUPING_LABELS", "SUMMARY_LABELS", "UNAVAILABLE", "summary_rows"]

#: §8 -- the three labels, verbatim. Step 3 has read them by these exact
#: spellings since Step 2 first shipped, so §9's rows are appended beneath
#: rather than interleaved.
SUMMARY_LABELS: Final = (
    "Total records processed in input file",
    "Total rows combined:",
    "Total rows not combined:",
)

#: §9 -- what the grouping did. Five of the ten §9 lists, and they are the five
#: that are facts about the *grouping*.
#:
#: The other four -- split/integrated variants, vendor-sizing-required rows,
#: capacity mismatches detected/repaired, and GMP normalizations -- are facts
#: about Tab 1: its `Configuration Variant`, its `Capacity Calculation Status`
#: and §6's notes, all produced by
#: :func:`~pharma_layout.matrix.plant.plant_rows` over a Tab 1 not yet wired
#: into the workbook. Reporting them over a tab that shows none would be
#: exactly the failure-that-looks-like-success §9's last line exists to
#: prevent, so they land with the wiring, where they become true. A13 reports
#: their absence in the meantime rather than letting it pass unnoticed.
GROUPING_LABELS: Final = (
    "Source rows",
    "Requirement families",
    "Per-Option configurations",
    "Shared requirements",
    "Dedicated requirements",
)

#: What a grouping count says when the input cannot be grouped at all. Not 0 --
#: zero families is a claim about the portfolio, and this is one about the
#: columns it arrived with.
UNAVAILABLE: Final = "UNAVAILABLE"

#: The verdict row's label, and the token §9 forbids over an empty workbook.
_OVERALL: Final = "Overall"
_PASS: Final = "PASS"
_FAIL: Final = "FAIL"


def summary_rows(result: Combined) -> list[list[object]]:
    """§8's three counts, then §9's four, then §9's verdict."""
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
    rows.append([_OVERALL, _verdict(result)])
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
