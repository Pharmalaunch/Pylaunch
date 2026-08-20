"""The twelve-document planning package and its §22 sweep (Step 6 §4, §22).

The package is twelve files that have to agree with each other. Nothing enforces
that at runtime -- a document with a stale room count still opens, still prints,
still reads as authoritative -- so the agreement is enforced here and by the
gates these tests exercise.

The whole package is built once for the module. It is the only way to test what
§22 actually checks: the gates read the files that were written, not the model
they were written from, and a gate that ran against the model would pass on a
writer that dropped a table.
"""

from __future__ import annotations

import hashlib
from decimal import Decimal
from pathlib import Path

import docx
import pytest
from openpyxl import load_workbook

from pharma_layout.config.loader import load_config
from pharma_layout.errors import EXIT_CLEAN, ReportError
from pharma_layout.matrix.build import build, read_drugs
from pharma_layout.matrix.combine import combine
from pharma_layout.matrix.release import write_release
from pharma_layout.matrix.workbook import write_matrix
from pharma_layout.model.dim import DimFormatter
from pharma_layout.model.enums import GateStatus
from pharma_layout.model.units import Scale
from pharma_layout.pipeline import RunContext, generate
from pharma_layout.plan.adjacency import ADJ, ALK, SELF, build_adjacency
from pharma_layout.plan.costing import build_costs, build_schedule
from pharma_layout.plan.loads import build_loads
from pharma_layout.plan.model import PlanningModel, RunParameters
from pharma_layout.plan.orchestrator import (
    MODULES,
    PlanningPackage,
    build_package,
    build_plan,
)

_OPTION = "1 - Premium"


@pytest.fixture(scope="module")
def config():
    return load_config()


@pytest.fixture(scope="module")
def plan(drugs_list: Path, config, tmp_path_factory: pytest.TempPathFactory) -> PlanningModel:
    tmp = tmp_path_factory.mktemp("chain")
    flat = write_matrix(build(read_drugs(drugs_list)), tmp / "em1.xlsx")
    two_tab = write_release(combine(flat), tmp / "em2.xlsx").path
    ctx = RunContext.build(config, tmp / "facility", option=_OPTION)
    facility = generate(two_tab, ctx).model
    return build_plan(
        facility,
        config,
        DimFormatter.from_config(config),
        Scale(config.decimal("layout.units_per_metre")),
        RunParameters(
            option=_OPTION,
            vendor_choice="1",
            oee=Decimal("0.80"),
            working_days=300,
            operating_hours=16,
        ),
    )


@pytest.fixture(scope="module")
def package(plan: PlanningModel, tmp_path_factory: pytest.TempPathFactory) -> PlanningPackage:
    """The whole package, gated. Built once; every test below reads it."""
    return build_package(plan, tmp_path_factory.mktemp("package"))


class TestTheTwelveAreWritten:
    def test_one_file_per_module(self, package: PlanningPackage) -> None:
        assert len(package.artifacts) == len(MODULES) == 13

    def test_the_numbered_names_are_the_dependency_order(
        self, package: PlanningPackage
    ) -> None:
        """§4a's numbered stems are the barrier made visible: the order they
        were written in and the order they sort in are the same list, so a
        module inserted out of sequence is a file out of sequence.

        M8b sorts immediately after M8 because ``_`` precedes ``b`` in the
        codepoint order the filesystem sorts by -- that is how the workbook
        stays adjacent to the prose document it companions."""
        names = [path.name for path in package.artifacts]
        assert names == sorted(names)
        pre = [f"{n:02d}_" for n in range(1, 9)]
        post = [f"{n:02d}_" for n in range(9, 13)]
        expected = [*pre, "08b", *post]
        assert [_stem(name) for name in names] == expected

    def test_the_formats_are_the_ones_section_seven_names(
        self, package: PlanningPackage
    ) -> None:
        workbook_stems = {"03_", "07_", "08b", "09_"}
        for path in package.artifacts:
            expected = ".xlsx" if _stem(path.name) in workbook_stems else ".docx"
            assert path.suffix == expected, path.name

    def test_a_module_that_writes_nothing_halts_the_pipeline(self, tmp_path: Path) -> None:
        """§4 -- the barrier. Eleven more modules running against a file that
        is not there produces eleven documents describing nothing."""
        from pharma_layout.plan import orchestrator  # noqa: PLC0415

        with pytest.raises(ReportError) as caught:
            orchestrator._barrier("M1 test", tmp_path / "never-written.docx")
        assert caught.value.code == "E-RPT-020"


class TestTheGatesPass:
    def test_every_gate_passes_on_a_real_chain(self, package: PlanningPackage) -> None:
        failed = [r.gate_id for r in package.validation.results if r.status is GateStatus.FAIL]
        assert failed == []
        assert package.passed

    def test_all_ten_gates_ran(self, package: PlanningPackage) -> None:
        assert len(package.validation.results) == 10

    def test_the_disclaimer_is_on_every_output_verbatim(
        self, plan: PlanningModel, package: PlanningPackage
    ) -> None:
        """§0 forbids softening or omitting it, and three of the twelve are
        workbooks with no cover page -- which is exactly where an omission
        would go unnoticed."""
        wanted = plan.tables.disclaimer
        for path in package.artifacts:
            assert wanted in _text_of(path), path.name

    def test_two_runs_produce_identical_bytes(
        self, plan: PlanningModel, package: PlanningPackage, tmp_path: Path
    ) -> None:
        """The contract everything else rests on. Checked here as well as by
        the gate, because a gate that reported its own success would be the
        one thing in the package nobody was checking."""
        again = build_package(plan, tmp_path / "again", gate=False)
        first = {p.name: _digest(p) for p in package.artifacts}
        second = {p.name: _digest(p) for p in again.artifacts}
        assert first == second


class TestTheArithmeticCloses:
    def test_the_cost_lines_sum_exactly_to_the_total(self, plan: PlanningModel) -> None:
        """Exact, in Decimal. A rounding difference is a total somebody would
        reconcile against and fail to."""
        costs = build_costs(plan)
        assert sum((line.amount for line in costs.lines), Decimal(0)) == costs.total
        assert costs.sums

    def test_the_equipment_line_is_the_vendor_sum_over_machines(
        self, plan: PlanningModel
    ) -> None:
        costs = build_costs(plan)
        equipment = next(line for line in costs.lines if line.name == "Process equipment")
        assert equipment.amount == plan.equipment_cost_total

    def test_the_duration_is_the_envelope_and_not_a_stated_number(
        self, plan: PlanningModel
    ) -> None:
        schedule = build_schedule(plan)
        assert schedule.duration_weeks == schedule.last_week - schedule.first_week + 1
        assert all(phase.finish_week <= schedule.last_week for phase in schedule.phases)

    def test_the_facility_total_is_the_room_sum_under_the_diversity_factor(
        self, plan: PlanningModel
    ) -> None:
        loads = build_loads(plan)
        for (name, raw), (same, diversified) in zip(
            loads.undiversified, loads.facility_total, strict=True
        ):
            assert name == same
            assert raw * loads.diversity == diversified

    def test_a_machine_utility_rolls_up_from_the_equipment_rows(
        self, plan: PlanningModel
    ) -> None:
        loads = build_loads(plan)
        for column in loads.machine_columns:
            rows = sum((r.load(column) or Decimal(0) for r in loads.rows), Decimal(0))
            rooms = sum((r.load(column) for r in loads.rooms), Decimal(0))
            assert rows == rooms, column

    def test_a_room_derived_utility_is_blank_on_an_equipment_row(
        self, plan: PlanningModel
    ) -> None:
        """§21g derives these three from the room. Zero would say the machine
        draws none, which is a different claim and a false one."""
        loads = build_loads(plan)
        for column in loads.room_columns:
            assert all(row.load(column) is None for row in loads.rows), column


class TestTheAdjacencyMatrix:
    def test_it_is_square_and_symmetric(self, plan: PlanningModel) -> None:
        matrix = build_adjacency(plan)
        assert len(matrix.codes) == len(matrix.room_ids) == len(plan.rooms)
        for a in matrix.room_ids:
            for b in matrix.room_ids:
                assert matrix.code(a, b) == matrix.code(b, a)

    def test_the_diagonal_is_the_room_itself(self, plan: PlanningModel) -> None:
        matrix = build_adjacency(plan)
        assert all(matrix.code(r, r) == SELF for r in matrix.room_ids)

    def test_no_grade_crossing_pair_is_a_bare_adjacency(
        self, plan: PlanningModel
    ) -> None:
        """§15's governing rule. A grade boundary marked ADJ is an open door
        between two classifications, and a design team reading the matrix would
        have no reason to look for the airlock that is not there."""
        matrix = build_adjacency(plan)
        for a in matrix.room_ids:
            for b in matrix.room_ids:
                if a == b or matrix.code(a, b) != ADJ:
                    continue
                assert plan.plan_for(a).zone_class == plan.plan_for(b).zone_class, (a, b)

    def test_an_airlock_cell_really_does_cross_a_boundary(
        self, plan: PlanningModel
    ) -> None:
        matrix = build_adjacency(plan)
        crossings = [
            (a, b)
            for a in matrix.room_ids
            for b in matrix.room_ids
            if matrix.code(a, b) == ALK
        ]
        assert crossings, "the fixture must hold at least one grade boundary"
        for a, b in crossings:
            assert plan.plan_for(a).zone_class != plan.plan_for(b).zone_class


class TestTheComplianceMatrix:
    def test_every_requirement_area_appears_once_with_a_status(
        self, plan: PlanningModel, package: PlanningPackage
    ) -> None:
        path = next(p for p in package.artifacts if p.name.startswith("03_"))
        book = load_workbook(path, read_only=True)
        rows = list(book["Compliance Matrix"].iter_rows(values_only=True))
        book.close()

        areas = [str(row[0]) for row in rows[1:]]
        declared = [clause.area for clause in plan.tables.clause_rows]
        assert areas == declared
        labels = {
            plan.tables.status_label(key)
            for key in ("addressed", "partial", "to_be_detailed")
        }
        assert all(str(row[7]) in labels for row in rows[1:])


class TestTheCommandLine:
    def test_it_writes_the_twelve_and_the_package_it_built_them_from(
        self, drugs_list: Path, tmp_path: Path, capsys: pytest.CaptureFixture[str]
    ) -> None:
        from pharma_layout.cli import main  # noqa: PLC0415

        flat = write_matrix(build(read_drugs(drugs_list)), tmp_path / "em1.xlsx")
        two_tab = write_release(combine(flat), tmp_path / "em2.xlsx").path
        out = tmp_path / "planning"

        code = main(
            ["plan", str(two_tab), "--out", str(out), "--option", _OPTION, "--no-gates"]
        )
        assert code == EXIT_CLEAN
        assert len(sorted(out.glob("*.docx")) + sorted(out.glob("*.xlsx"))) == 13
        assert (out / "facility").is_dir()
        assert "planning document(s)" in capsys.readouterr().out


def _text_of(path: Path) -> str:
    if path.suffix == ".docx":
        return "\n".join(p.text for p in docx.Document(str(path)).paragraphs)
    book = load_workbook(path, data_only=True, read_only=True)
    try:
        return "\n".join(
            str(cell)
            for sheet in book.worksheets
            for row in sheet.iter_rows(values_only=True)
            for cell in row
            if cell is not None
        )
    finally:
        book.close()


def _digest(path: Path) -> str:
    return hashlib.sha256(path.read_bytes()).hexdigest()


def _stem(name: str) -> str:
    """First three characters of a plan artifact name -- ``01_``, ``08b`` -- so
    an M8b sibling can share the same test as its numbered kin."""
    return name[:3]
