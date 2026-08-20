"""Step 3 §3 -- input discovery, traceability and single-pass indexing.

The failure this guards is a reader that finds its sheets by position. Step 2
writes three tabs and Step 1 writes three; a vendor stage that took "the first
sheet" would read a Basis tab on one input and a plant register on the other,
and produce a workbook of rows about nothing.
"""

from __future__ import annotations

from pathlib import Path

import pytest

from pharma_layout.errors import MatrixError
from pharma_layout.matrix.combine import combine
from pharma_layout.matrix.release import write_release
from pharma_layout.vendor.plantsource import read_plant

_RULES = {"sip": {"cycle_equipment": []}, "em": {"grade_a_prefixes": []}}


@pytest.fixture
def em2(tracked_matrix: Path, tmp_path: Path) -> Path:
    return write_release(combine(tracked_matrix), tmp_path / "em2.xlsx", rules=_RULES).path


class TestItReadsThePlantRegister:
    def test_one_requirement_per_tab_one_row(self, em2: Path) -> None:
        from openpyxl import load_workbook  # noqa: PLC0415

        source = read_plant(em2)
        book = load_workbook(em2)
        rows = sum(1 for row in book["Equipment and process combined"].iter_rows(
            min_row=2, values_only=True) if any(row))
        book.close()
        assert len(source.requirements) == rows

    def test_a_requirement_carries_its_stable_identity(self, em2: Path) -> None:
        """§3: "Plant-level data must expose Sequence Number, Equipment
        Requirement ID, Option, and Source Record IDs"."""
        first = read_plant(em2).requirements[0]
        assert first.rid.startswith("ER-")
        assert first.sequence
        assert first.option
        assert first.source_record_ids
        assert all(sid.startswith("SR-") for sid in first.source_record_ids)

    def test_an_absent_configuration_variant_reads_as_main(self, em2: Path) -> None:
        """§3: "If Configuration Variant is absent, use MAIN"."""
        assert {r.variant for r in read_plant(em2).requirements} == {"MAIN"}

    def test_every_cited_record_resolves_to_a_tab_two_row(self, em2: Path) -> None:
        """§3's traceability bridge, checked rather than assumed."""
        source = read_plant(em2)
        cited = {sid for r in source.requirements for sid in r.source_record_ids}
        assert cited
        assert cited <= set(source.by_record)


class TestItRefusesRatherThanInventsAGrouping:
    def test_a_workbook_without_tab_one_is_refused(self, tmp_path: Path) -> None:
        """§3: "If stable identity cannot be established, stop with FAIL rather
        than inventing a grouping"."""
        from openpyxl import Workbook  # noqa: PLC0415

        book = Workbook()
        book.active.title = "Something else"
        book.active.append(["Drug Name"])
        path = tmp_path / "not-em2.xlsx"
        book.save(path)
        with pytest.raises(MatrixError) as caught:
            read_plant(path)
        assert caught.value.code == "E-MTX-035"

    def test_a_tab_one_without_requirement_ids_is_refused(
        self, em2: Path, tmp_path: Path
    ) -> None:
        from openpyxl import load_workbook  # noqa: PLC0415

        book = load_workbook(em2)
        sheet = book["Equipment and process combined"]
        for cell in sheet[1]:
            if str(cell.value).strip() == "Equipment Requirement ID":
                cell.value = "Renamed"
        path = tmp_path / "broken.xlsx"
        book.save(path)
        book.close()
        with pytest.raises(MatrixError) as caught:
            read_plant(path)
        assert caught.value.code == "E-MTX-035"
        assert "Equipment Requirement ID" in caught.value.message
