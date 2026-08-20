"""Step 3 §15 -- the Run Summary sheet.

§15 lists nineteen things this sheet records. The failure mode is a summary that
silently drops the ones the run cannot yet compute: an absent line reads as a
count of zero, and "no hard-gate rejections" is a very different claim from "hard
gates have not been implemented".
"""

from __future__ import annotations

from pathlib import Path

import pytest

from pharma_layout.matrix.combine import combine
from pharma_layout.matrix.release import write_release
from pharma_layout.vendor.options import UNRESOLVED, option_rows
from pharma_layout.vendor.plantsource import read_plant
from pharma_layout.vendor.runsummary import RUN_SUMMARY_COLUMNS, summary_rows
from pharma_layout.vendor.vendors import VendorCache

_RULES = {"sip": {"cycle_equipment": []}, "em": {"grade_a_prefixes": []}}


@pytest.fixture
def built(tracked_matrix: Path, tmp_path: Path):
    em2 = write_release(combine(tracked_matrix), tmp_path / "em2.xlsx", rules=_RULES).path
    source = read_plant(em2)
    return source, option_rows(source, VendorCache(), config=None)


class TestItRecordsWhatSectionFifteenNames:
    def test_it_has_two_columns(self) -> None:
        assert RUN_SUMMARY_COLUMNS == ("Item", "Value")

    def test_it_names_every_item_the_section_lists(self, built) -> None:
        source, rows = built
        stated = {str(row[0]).casefold() for row in summary_rows(source, rows)}
        for wanted in (
            "requirement ids",
            "requirement structure",
            "research clusters",
            "capability mode",
            "approval-free searches",
            "source retrievals",
            "canonical domains",
            "cache reuse",
            "hard-gate rejections",
            "capacity-unit unresolved",
            "composite configurations",
            "unresolved dimensions",
            "provisional",
            "not-ready",
            "interactive_access_skipped",
            "tool_action_skipped",
            "research-budget extensions",
            "row status counts",
            "facility input release status",
            "assertion results",
            # "overall" is deliberately omitted here: the `Overall release
            # status` row is Task 4's, because §19's status is decided by the
            # assertion set (assertions.py, not yet built) and not by the
            # summary itself. Task 4 adds both the row and this expectation.
        ):
            assert any(wanted in item for item in stated), wanted

    def test_an_item_this_stage_cannot_compute_says_unresolved(self, built) -> None:
        """Not omitted, and not zero. "No hard-gate rejections" and "hard gates
        are not implemented" are different facts and only one of them is true."""
        source, rows = built
        stated = {str(row[0]).casefold(): str(row[1]) for row in summary_rows(source, rows)}
        key = next(k for k in stated if "hard-gate rejections" in k)
        assert stated[key] == UNRESOLVED

    def test_the_requirement_count_matches_the_input(self, built) -> None:
        source, rows = built
        stated = {str(row[0]).casefold(): row[1] for row in summary_rows(source, rows)}
        key = next(k for k in stated if "requirement ids" in k)
        assert int(stated[key]) == len({r.rid for r in source.requirements})

    def test_the_row_count_matches_the_sheet_it_summarises(self, built) -> None:
        source, rows = built
        stated = {str(row[0]).casefold(): row[1] for row in summary_rows(source, rows)}
        key = next(k for k in stated if "row status counts" in k)
        assert int(stated[key]) == len(rows)
