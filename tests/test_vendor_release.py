"""Step 3 §17 steps 14-16 -- build, assert, write once, reopen once, verify.

The read-back is not redundant with §16. All twenty-one run over row tuples, so
a writer that dropped a row or shifted a column passes every one of them and
ships the damage. This codebase has met that failure once already, in the vendor
overlay, where rows one cell short of their header were padded rather than
refused and every value read back one column early.
"""

from __future__ import annotations

from pathlib import Path

import pytest
from openpyxl import load_workbook

from pharma_layout.errors import MatrixError
from pharma_layout.matrix.combine import combine
from pharma_layout.matrix.release import write_release
from pharma_layout.vendor.assertions import FAIL_TEXT
from pharma_layout.vendor.options import OPTION_COLUMNS
from pharma_layout.vendor.release import (
    RUN_SUMMARY_TAB,
    VENDOR_OPTIONS_TAB,
    write_vendor_release,
)
from pharma_layout.vendor.vendors import VendorCache

_RULES = {"sip": {"cycle_equipment": []}, "em": {"grade_a_prefixes": []}}


@pytest.fixture
def em2(tracked_matrix: Path, tmp_path: Path) -> Path:
    return write_release(combine(tracked_matrix), tmp_path / "em2.xlsx", rules=_RULES).path


class TestTheWorkbook:
    def test_it_has_exactly_the_two_sheets_section_fifteen_names(
        self, em2: Path, tmp_path: Path
    ) -> None:
        """§1: "exactly two sheets named Vendor Options and Run Summary"."""
        found = write_vendor_release(em2, VendorCache(), tmp_path / "v.xlsx", config=None)
        book = load_workbook(found.path)
        assert book.sheetnames == [VENDOR_OPTIONS_TAB, RUN_SUMMARY_TAB]
        book.close()

    def test_the_header_is_section_fifteens_forty_two(
        self, em2: Path, tmp_path: Path
    ) -> None:
        found = write_vendor_release(em2, VendorCache(), tmp_path / "v.xlsx", config=None)
        book = load_workbook(found.path)
        header = [str(c.value) for c in book[VENDOR_OPTIONS_TAB][1]]
        book.close()
        assert header == list(OPTION_COLUMNS)

    def test_an_empty_cache_releases_fail_and_carries_the_assertions(
        self, em2: Path, tmp_path: Path
    ) -> None:
        """§19 lists "blocked downstream configuration" among its FAIL
        conditions. With no cached candidate every configuration is BLOCKED, so
        the plant is not releasable however the twenty-five assertions read --
        each of them is true of what it checks, and none of them is a statement
        about whether anything can actually be built."""
        found = write_vendor_release(em2, VendorCache(), tmp_path / "v.xlsx", config=None)
        assert found.text == FAIL_TEXT
        assert [a.aid for a in found.assertions] == [f"A{n}" for n in range(1, 26)]

    def test_two_writes_are_byte_identical(self, em2: Path, tmp_path: Path) -> None:
        """The determinism this stage must not lose. §1 permits run-to-run
        variance; we do not, and `tests/test_static_guards.py` is why."""
        first = write_vendor_release(em2, VendorCache(), tmp_path / "a.xlsx", config=None)
        second = write_vendor_release(em2, VendorCache(), tmp_path / "b.xlsx", config=None)
        assert first.path.read_bytes() == second.path.read_bytes()


class TestTheWrittenFileIsTheJudgedOne:
    def test_a_dropped_row_is_caught(
        self, em2: Path, tmp_path: Path, monkeypatch: pytest.MonkeyPatch
    ) -> None:
        from pharma_layout.report.xlsx import Sheet  # noqa: PLC0415
        from pharma_layout.vendor import release as module  # noqa: PLC0415

        real = module.write_sheets
        monkeypatch.setattr(
            module,
            "write_sheets",
            lambda built, path: real(
                [
                    Sheet(title=built[0].title, columns=built[0].columns,
                          rows=built[0].rows[:-1]),
                    *built[1:],
                ],
                path,
            ),
        )
        with pytest.raises(MatrixError) as caught:
            write_vendor_release(em2, VendorCache(), tmp_path / "v.xlsx", config=None)
        assert caught.value.code == "E-MTX-034"
