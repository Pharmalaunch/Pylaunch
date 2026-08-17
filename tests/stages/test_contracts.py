"""What each group promises the next, and what happens when it does not.

These are the tests that make a group *replaceable* rather than merely runnable.
A rewrite of group 2 is acceptable exactly when its output still satisfies
``assert_vendor_list`` -- so what that function requires has to be right, and it
has to be at least as strict as what both downstream readers actually read.
"""

from __future__ import annotations

import shutil
from pathlib import Path

import pytest
from openpyxl import load_workbook

from pharma_layout.errors import StageContractError
from pharma_layout.ingest.sources import COMBINED_SHEET, MASTER_SHEET
from pharma_layout.matrix.combine import COMBINED_TAB, FULL_TAB, KEY_COLUMNS, SUMMARY_TAB
from pharma_layout.stages.contracts import (
    EM2_TABS,
    VENDOR_JOIN_COLUMNS,
    VENDOR_PAYLOAD_COLUMNS,
    assert_em2,
    assert_source_workbook,
    assert_vendor_list,
)


def _copy(src: Path, tmp_path: Path) -> Path:
    target = tmp_path / src.name
    shutil.copy(src, target)
    return target


class TestTheRealArtifactsSatisfyTheirOwnContracts:
    def test_a_freshly_written_em2_passes(self, canned: dict[str, Path]) -> None:
        """The load-bearing sanity check. A contract no real output satisfies is
        a contract that will be deleted the first time it fires."""
        assert_em2(canned["em2"])

    def test_a_freshly_written_vendor_list_passes(self, canned: dict[str, Path]) -> None:
        assert_vendor_list(canned["vendor_list"])

    def test_the_drugs_list_passes_the_entry_contract(self, canned: dict[str, Path]) -> None:
        assert_source_workbook(canned["drugs"])


class TestTheEmTwoContract:
    @pytest.mark.parametrize("tab", EM2_TABS)
    def test_dropping_any_tab_is_refused(
        self, tab: str, canned: dict[str, Path], tmp_path: Path
    ) -> None:
        target = _copy(canned["em2"], tmp_path)
        book = load_workbook(target)
        del book[tab]
        book.save(target)
        with pytest.raises(StageContractError) as caught:
            assert_em2(target)
        assert caught.value.code in {"E-STG-001", "E-STG-002"}
        assert tab in caught.value.message or tab.casefold()[:12] in caught.value.message

    def test_renaming_a_tab_for_one_reader_is_still_refused(
        self, canned: dict[str, Path], tmp_path: Path
    ) -> None:
        """Group 3 matches its sheets by lowercase prefix rather than by exact
        name, so a rename can leave group 2's reader working and group 3's
        finding nothing. That asymmetry is the reason this contract asserts a
        union rather than one reader's needs."""
        target = _copy(canned["em2"], tmp_path)
        book = load_workbook(target)
        book[FULL_TAB].title = "Renamed by hand"
        book.save(target)
        with pytest.raises(StageContractError) as caught:
            assert_em2(target)
        assert caught.value.code in {"E-STG-001", "E-STG-002"}

    def test_a_missing_grouping_column_is_refused(
        self, canned: dict[str, Path], tmp_path: Path
    ) -> None:
        """Grouping is defined by five columns; without them no two records can
        be judged the same machine, and the workbook groups everything or
        nothing without complaining."""
        target = _copy(canned["em2"], tmp_path)
        book = load_workbook(target)
        sheet = book[COMBINED_TAB]
        for cell in sheet[1]:
            if str(cell.value).strip().casefold() == KEY_COLUMNS[0].casefold():
                cell.value = "Renamed"
        book.save(target)
        with pytest.raises(StageContractError) as caught:
            assert_em2(target)
        assert caught.value.code == "E-STG-003"

    def test_a_drugs_list_offered_as_a_step_two_workbook_is_refused(
        self, canned: dict[str, Path]
    ) -> None:
        with pytest.raises(StageContractError):
            assert_em2(canned["drugs"])

    def test_a_file_that_is_not_there_says_so(self, tmp_path: Path) -> None:
        with pytest.raises(StageContractError) as caught:
            assert_em2(tmp_path / "absent.xlsx")
        assert caught.value.code == "E-STG-006"

    def test_a_file_that_is_not_a_workbook_says_so(self, tmp_path: Path) -> None:
        target = tmp_path / "not-a-workbook.xlsx"
        target.write_text("this is plain text", encoding="utf-8")
        with pytest.raises(StageContractError) as caught:
            assert_em2(target)
        assert caught.value.code == "E-STG-007"


class TestTheVendorListContract:
    @pytest.mark.parametrize("column", VENDOR_JOIN_COLUMNS + VENDOR_PAYLOAD_COLUMNS)
    def test_dropping_any_required_column_is_refused(
        self, column: str, canned: dict[str, Path], tmp_path: Path
    ) -> None:
        """Both vendor readers are tolerant -- an unrecognised header is skipped
        and a missing one yields no rows rather than an error. So the failure
        this converts into a sentence is a facility built with every vendor
        field blank and no complaint anywhere."""
        target = _copy(canned["vendor_list"], tmp_path)
        book = load_workbook(target)
        sheet = book.worksheets[0]
        for cell in sheet[1]:
            if str(cell.value).strip().casefold() == column:
                cell.value = f"Renamed {column}"
        book.save(target)
        with pytest.raises(StageContractError) as caught:
            assert_vendor_list(target)
        assert caught.value.code in {"E-STG-004", "E-STG-005"}
        assert column in caught.value.message

    def test_an_empty_workbook_says_it_has_no_header(self, tmp_path: Path) -> None:
        from openpyxl import Workbook  # noqa: PLC0415

        target = tmp_path / "empty.xlsx"
        Workbook().save(target)
        with pytest.raises(StageContractError) as caught:
            assert_vendor_list(target)
        assert caught.value.code == "E-STG-009"


class TestTheContractsDoNotDriftBelowTheirReaders:
    def test_the_em2_tabs_cover_both_readers(self) -> None:
        """Group 2 resolves tabs by exact name and group 3 by lowercase prefix.
        If either reader's constants move, this fails rather than the contract
        silently accepting a file one of them cannot read."""
        folded = {tab.casefold() for tab in EM2_TABS}
        assert {COMBINED_TAB.casefold(), FULL_TAB.casefold(), SUMMARY_TAB.casefold()} <= folded
        assert any(tab.startswith(MASTER_SHEET) for tab in folded)
        assert any(tab.startswith(COMBINED_SHEET) for tab in folded)

    def test_the_vendor_join_keys_are_what_both_readers_match_on(self) -> None:
        """Both readers key rows on drug, ingredient, option and operation. A
        contract requiring fewer would pass a file that joins to nothing."""
        from pharma_layout.ingest.sources import _VENDOR_ALIASES  # noqa: PLC0415
        from pharma_layout.tiers.source import _VENDOR_COLUMNS  # noqa: PLC0415

        required = set(VENDOR_JOIN_COLUMNS)
        # Every join column the contract names is one at least one reader maps.
        known = set(_VENDOR_COLUMNS) | set(_VENDOR_ALIASES) | {"drug name", "option"}
        assert required <= known, sorted(required - known)

        # And the four fields those readers join on are all covered.
        for field in ("drug", "ingredient", "option", "operation"):
            mapped = {
                header
                for header, name in {**_VENDOR_COLUMNS, **_VENDOR_ALIASES}.items()
                if name == field
            }
            assert mapped & required or field in {"drug", "option"}, field

    def test_the_payload_columns_are_what_the_downstream_reads(self) -> None:
        from pharma_layout.tiers.source import _VENDOR_COLUMNS  # noqa: PLC0415

        assert set(VENDOR_PAYLOAD_COLUMNS) <= set(_VENDOR_COLUMNS)
