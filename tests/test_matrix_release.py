"""Step 2 §11 step 9 and §12 -- what a release returns, and that the file is it.

Two failures this covers, and they are different in kind. §12's success text is
a sentence the script requires and nothing emitted; §11's step 9 is a *check on
the writer*, which every in-memory assertion is blind to by construction -- they
judge the objects, and what ships is the bytes.
"""

from __future__ import annotations

import re
from pathlib import Path

import pytest
from openpyxl import load_workbook

from pharma_layout.errors import MatrixError
from pharma_layout.matrix.combine import COMBINED_TAB, FULL_TAB, SUMMARY_TAB, combine
from pharma_layout.matrix.release import SUCCESS_TEXT, write_release
from pharma_layout.report.xlsx import Sheet
from tests.helpers import script_text

_RULES = {"sip": {"cycle_equipment": []}, "em": {"grade_a_prefixes": []}}


def _spec_success_text() -> str:
    """§12's sentence, read out of the committed script."""
    body = script_text("step-2-plant-level-combined-matrix")
    found = re.search(r"SUCCESS TEXT: [^\"]*\"(.+?)\"", body)
    assert found, "the script states no SUCCESS TEXT"
    return found.group(1)


class TestTheSuccessText:
    """§12: "Only after all blocking assertions pass" -- so the text is a
    consequence of the gate, not a string a caller prints beside it."""

    def test_it_is_the_scripts_sentence_verbatim(self) -> None:
        assert _spec_success_text() == SUCCESS_TEXT

    def test_a_release_returns_it(self, tracked_matrix: Path, tmp_path: Path) -> None:
        found = write_release(combine(tracked_matrix), tmp_path / "em2.xlsx", rules=_RULES)
        assert found.text == SUCCESS_TEXT
        assert found.path.exists()

    def test_it_carries_the_thirteen_results(self, tracked_matrix: Path, tmp_path: Path) -> None:
        """§11 step 9 returns "the .xlsx plus concise PASS/FAIL". A13 is not
        blocking, so a release can be honest and still have something to say."""
        found = write_release(combine(tracked_matrix), tmp_path / "em2.xlsx", rules=_RULES)
        assert [a.aid for a in found.assertions] == [f"A{n}" for n in range(1, 14)]


class TestTheWrittenFileIsTheJudgedOne:
    """§11 step 9 -- reopen and verify what was written.

    Every assertion in §10 runs over `Sheet` objects. A writer that dropped a
    row, truncated a header or shifted a column would pass all thirteen and ship
    the damage, because nothing had looked at the file. This module has already
    met that failure once: rows one cell short of their header, which openpyxl
    pads rather than refusing.
    """

    def _tamper(self, monkeypatch: pytest.MonkeyPatch, change) -> None:
        from pharma_layout.matrix import release as module  # noqa: PLC0415

        real = module.write_sheets
        monkeypatch.setattr(
            module, "write_sheets", lambda built, path: real(change(list(built)), path)
        )

    def test_a_dropped_row_is_caught(
        self, tracked_matrix: Path, tmp_path: Path, monkeypatch: pytest.MonkeyPatch
    ) -> None:
        def drop(built: list[Sheet]) -> list[Sheet]:
            first = built[0]
            built[0] = Sheet(title=first.title, columns=first.columns, rows=first.rows[:-1])
            return built

        self._tamper(monkeypatch, drop)
        with pytest.raises(MatrixError) as caught:
            write_release(combine(tracked_matrix), tmp_path / "em2.xlsx", rules=_RULES)
        assert caught.value.code == "E-MTX-027"
        assert COMBINED_TAB in caught.value.message

    def test_a_renamed_header_is_caught(
        self, tracked_matrix: Path, tmp_path: Path, monkeypatch: pytest.MonkeyPatch
    ) -> None:
        def rename(built: list[Sheet]) -> list[Sheet]:
            first = built[0]
            columns = ("Renamed", *first.columns[1:])
            built[0] = Sheet(title=first.title, columns=columns, rows=first.rows)
            return built

        self._tamper(monkeypatch, rename)
        with pytest.raises(MatrixError) as caught:
            write_release(combine(tracked_matrix), tmp_path / "em2.xlsx", rules=_RULES)
        assert caught.value.code == "E-MTX-027"

    def test_a_changed_requirement_id_is_caught(
        self, tracked_matrix: Path, tmp_path: Path, monkeypatch: pytest.MonkeyPatch
    ) -> None:
        """The stable ids §11 names. A row count and a header can both agree
        while the identity a purchase order is placed against has moved."""

        def edit(built: list[Sheet]) -> list[Sheet]:
            first = built[0]
            rows = [list(row) for row in first.rows]
            rows[0][first.columns.index("Equipment Requirement ID")] = "ER-9999"
            built[0] = Sheet(title=first.title, columns=first.columns, rows=rows)
            return built

        self._tamper(monkeypatch, edit)
        with pytest.raises(MatrixError) as caught:
            write_release(combine(tracked_matrix), tmp_path / "em2.xlsx", rules=_RULES)
        assert caught.value.code == "E-MTX-027"

    def test_an_untampered_release_passes_and_reads_back_whole(
        self, tracked_matrix: Path, tmp_path: Path
    ) -> None:
        """The check has to be one a real release gets through, and the file it
        cleared has to be the three-tab workbook §3.2 describes."""
        found = write_release(combine(tracked_matrix), tmp_path / "em2.xlsx", rules=_RULES)
        book = load_workbook(found.path)
        assert book.sheetnames == [COMBINED_TAB, FULL_TAB, SUMMARY_TAB]
        book.close()
