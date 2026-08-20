"""M5's new staffing content and M8b's HVAC options workbook.

The whole-package test already covers writability, disclaimer, sorted order and
byte-identical reruns. What is here is the shape of the new content: the
staffing constants close, every product's operations become a matrix row, and
the HVAC workbook holds three ranked options per HVAC item per room.
"""

from __future__ import annotations

from decimal import Decimal
from pathlib import Path

import pytest
from docx import Document
from openpyxl import load_workbook

from pharma_layout.config.loader import load_config
from pharma_layout.matrix.build import build, read_drugs
from pharma_layout.matrix.combine import combine
from pharma_layout.matrix.release import write_release
from pharma_layout.matrix.workbook import write_matrix
from pharma_layout.model.dim import DimFormatter
from pharma_layout.model.units import Scale
from pharma_layout.pipeline import RunContext, generate
from pharma_layout.plan.documents import m05_flows, m08b_hvac_options
from pharma_layout.plan.model import PlanningModel, RunParameters
from pharma_layout.plan.orchestrator import build_plan

_OPTION = "1 - Premium"


@pytest.fixture(scope="module")
def config():
    return load_config()


@pytest.fixture(scope="module")
def plan(drugs_list: Path, config, tmp_path_factory: pytest.TempPathFactory) -> PlanningModel:
    tmp = tmp_path_factory.mktemp("m05m08b")
    flat = write_matrix(build(read_drugs(drugs_list)), tmp / "em1.xlsx")
    two_tab = write_release(combine(flat), tmp / "em2.xlsx").path
    ctx = RunContext.build(config, tmp / "facility", option=_OPTION)
    facility = generate(two_tab, ctx).model
    return build_plan(
        facility, config,
        DimFormatter.from_config(config),
        Scale(config.decimal("layout.units_per_metre")),
        RunParameters(
            option=_OPTION, vendor_choice="1",
            oee=Decimal("0.80"), working_days=300, operating_hours=16,
        ),
    )


class TestTheStaffingConstantsClose:
    def test_the_net_available_days_are_the_calendar_minus_leave_minus_absenteeism(
        self, plan: PlanningModel
    ) -> None:
        """273 has to be a derivation, not a number written down: a reader who
        edits the leave allowance and reads a stale 273 is a reader debugging
        the wrong number."""
        staffing = plan.tables.staffing
        leave = (
            staffing.public_holidays + staffing.earned_leave
            + staffing.casual_leave + staffing.sick_leave
        )
        expected_after_leave = staffing.working_days - leave
        expected = int(
            Decimal(expected_after_leave)
            * (Decimal(1) - staffing.absenteeism_pct / Decimal(100))
        )
        assert staffing.net_available_days == expected

    def test_the_roster_carries_the_nine_personnel_types_the_spec_names(
        self, plan: PlanningModel
    ) -> None:
        codes = [entry.code for entry in plan.tables.roster]
        assert codes == [
            "P-OPR-A", "P-OPR-C", "P-WH", "P-SUP", "P-QA",
            "P-QC", "P-ENG", "P-MH", "P-HK",
        ]


class TestThePersonnelFlowMatrix:
    def test_every_operation_of_every_product_becomes_a_row(
        self, plan: PlanningModel
    ) -> None:
        rows = m05_flows.personnel_flow_rows(plan)
        expected = sum(len(product.operations) for product in plan.products)
        assert len(rows) == expected

    def test_the_first_operation_of_each_drug_is_entered_from_the_airlock(
        self, plan: PlanningModel
    ) -> None:
        """§13 -- Room-From on step 1 is the entry into the plant, not the
        prior op's room (there is none)."""
        rows = m05_flows.personnel_flow_rows(plan)
        entry = plan.tables.personnel_entry_label
        first_per_drug = {}
        for row in rows:
            first_per_drug.setdefault(row.drug, row)
        for row in first_per_drug.values():
            assert row.room_from == entry, row

    def test_every_row_carries_the_common_support_codes(
        self, plan: PlanningModel
    ) -> None:
        commons = set(plan.tables.personnel_common_codes)
        for row in m05_flows.personnel_flow_rows(plan):
            assert commons.issubset(set(row.people_codes)), row


class TestTheHvacOptionsWorkbook:
    def test_the_writer_places_the_workbook_next_to_the_other_planning_files(
        self, plan: PlanningModel, tmp_path: Path
    ) -> None:
        path = m08b_hvac_options.build(plan, tmp_path)
        assert path.is_file()
        assert path.suffix == ".xlsx"
        assert path.name.startswith("08b_")

    def test_every_room_is_covered_three_times_per_item(
        self, plan: PlanningModel
    ) -> None:
        """Three ranks per item per room, so a reader comparing options for one
        room reads three adjacent rows and nothing else."""
        rows = m08b_hvac_options.option_rows(plan)
        by_room_item: dict[tuple[str, str], list[int]] = {}
        for row in rows:
            by_room_item.setdefault((row.room_id, row.equipment), []).append(row.rank)
        for (room_id, equipment), ranks in by_room_item.items():
            assert sorted(ranks) == [1, 2, 3], (room_id, equipment, ranks)

    def test_the_columns_are_the_eight_the_spec_names(
        self, plan: PlanningModel, tmp_path: Path
    ) -> None:
        path = m08b_hvac_options.build(plan, tmp_path)
        book = load_workbook(path, read_only=True)
        try:
            sheet = book["HVAC Options"]
            headers = [cell.value for cell in next(sheet.iter_rows(min_row=1, max_row=1))]
        finally:
            book.close()
        assert headers == list(m08b_hvac_options._COLUMNS)

    def test_two_calls_produce_the_same_bytes(
        self, plan: PlanningModel, tmp_path: Path
    ) -> None:
        """The overlay is a projection of two deterministic inputs; the file it
        writes has to be too, or the determinism gate fails."""
        a, b = tmp_path / "a", tmp_path / "b"
        a.mkdir()
        b.mkdir()
        first = m08b_hvac_options.build(plan, a)
        second = m08b_hvac_options.build(plan, b)
        assert first.read_bytes() == second.read_bytes()


class TestTheStaffingSectionsAppearInTheDocument:
    def test_the_five_new_headings_are_written(
        self, plan: PlanningModel, tmp_path: Path
    ) -> None:
        """The disclaimer test in the package suite only confirms the file
        opens with the boilerplate; this one confirms the staffing content
        actually reached the page."""
        path = m05_flows.build(plan, tmp_path)
        doc = Document(str(path))
        text = "\n".join(p.text for p in doc.paragraphs)
        text += "\n" + "\n".join(
            cell.text for tbl in doc.tables for row in tbl.rows for cell in row.cells
        )
        assert "Personnel staffing" in text
        assert "personnel roster" in text.casefold()
        assert "End-to-End Personnel-Flow Matrix" in text
        assert "P-OPR-A" in text
        assert plan.tables.personnel_entry_label in text
