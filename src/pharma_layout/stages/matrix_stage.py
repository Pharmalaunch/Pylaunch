"""Group 1 -- the two Equipment Matrix workbooks.

Step 1 expands a drugs list into a flat matrix; Step 2 groups it onto single
rows for shareable equipment and writes the three-tab workbook every later group
reads. Both live here because a caller wanting one almost always wants the
other, and the second is a pure function of the first.

**This group reads nothing any other group produces.** It takes a drugs list and
returns workbooks; no vendor cache, no facility model, no config beyond the
operating day. That is what makes it the one group that can always run first,
and the one whose bytes never move on the market.
"""

from __future__ import annotations

from pathlib import Path

from pharma_layout.config.resolved import ResolvedConfig
from pharma_layout.stages.contracts import (
    MatrixInputs,
    MatrixResult,
    assert_source_workbook,
)

__all__ = ["run"]


def run(inputs: MatrixInputs, out_dir: Path, config: ResolvedConfig) -> MatrixResult:
    """Write whichever of Step 1 and Step 2 this input does not stand past.

    ``config`` carries §6's normalisation pack, which is the whole of group 1's
    configurable behaviour: Step 1 has none, and Step 2's Tab 1 states a
    corrected SIP, environmental-monitoring, HVAC and pressure requirement where
    the rules say the source's wording was wrong. It used to be accepted and
    deleted here, which was true while Tab 1 was the drug-level tab and stopped
    being true when §7's register was wired in.
    """
    from pharma_layout.chain import Entry, StageReport, _workbooks, entry_of  # noqa: PLC0415

    assert_source_workbook(inputs.source)
    out_dir.mkdir(parents=True, exist_ok=True)

    entry = entry_of(inputs.source)
    reports: list[StageReport] = []
    em1, em2, processed, groups, released = _workbooks(
        inputs.source,
        entry,
        out_dir,
        reports,
        config=config,
        operating_hours=inputs.operating_hours,
        on_stage=None,
    )
    return MatrixResult(
        em2=em2,
        em1=em1 if entry is Entry.DRUGS else None,
        entry=entry.value,
        processed=processed,
        groups=groups,
        release=released.text,
        release_warnings=tuple(
            f"{a.aid} {a.title}: {a.detail}" for a in released.warnings
        ),
    )
