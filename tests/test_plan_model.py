"""The canonical Planning Data Model and the §21 tables (Step 6 §8, §21).

Everything the twelve documents say about the facility passes through here, and
almost none of it raises when it is wrong. A machine counted twice produces a
cost that is plausible and too large; a room resolved to the wrong environment
class produces a humidity a reviewer would sign; a keyword table iterated in
sorted order rather than declared order silently reclassifies an inspection room
as a corridor. None of it fails loudly, so all of it is tested.
"""

from __future__ import annotations

from decimal import Decimal
from pathlib import Path

import pytest

from pharma_layout.config.loader import load_config
from pharma_layout.matrix.build import build, read_drugs
from pharma_layout.matrix.combine import combine
from pharma_layout.matrix.release import write_release
from pharma_layout.matrix.workbook import write_matrix
from pharma_layout.model.dim import DimFormatter
from pharma_layout.model.enums import ZoneClass
from pharma_layout.model.units import Scale
from pharma_layout.pipeline import RunContext, generate
from pharma_layout.plan.model import (
    GAP,
    PlanningModel,
    RunParameters,
    build_planning_model,
    parse_quantity,
)
from pharma_layout.plan.tables import PlanningTables

_OPTION = "1 - Premium"


@pytest.fixture(scope="module")
def config():
    return load_config()


@pytest.fixture(scope="module")
def two_tab(drugs_list: Path, tmp_path_factory: pytest.TempPathFactory) -> Path:
    """The Step 2 workbook the whole chain is built from."""
    tmp = tmp_path_factory.mktemp("chain")
    flat = write_matrix(build(read_drugs(drugs_list)), tmp / "em1.xlsx")
    return write_release(combine(flat), tmp / "em2.xlsx").path


@pytest.fixture(scope="module")
def plan(two_tab: Path, config, tmp_path_factory: pytest.TempPathFactory) -> PlanningModel:
    out = tmp_path_factory.mktemp("facility")
    ctx = RunContext.build(config, out, option=_OPTION)
    facility = generate(two_tab, ctx).model
    return build_planning_model(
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


class TestAMachineIsCountedOnce:
    def test_a_shared_machine_collapses_to_one(self, plan: PlanningModel) -> None:
        """The Equipment Register lists a shared machine once per drug it serves.

        Cost, utility load and qualification scope all ask a different question
        -- how many machines are there -- and answering it from the register's
        row count buys the machine twice, powers it twice and qualifies it
        twice. On the tracked chain that overstated the equipment line by a
        third of a billion rupees.
        """
        assert len(plan.machines) <= len(plan.facility.equipment)
        # A machine answering more than one row, which is what "shared" means.
        # It used to be a machine holding more than one register *item*: the
        # collapse happened here. §8e's plant-level reconciliation now does it
        # upstream, in derive, so an item already is one machine and the rows it
        # answers are on the item. Counting items again would find nothing and
        # conclude the fixture had no sharing.
        shared = [m for m in plan.machines if len(m.sids) > 1]
        assert shared, "the fixture must hold at least one shared machine"
        assert [m for m in plan.machines if len(m.drugs) > 1], (
            "and at least one serving both products"
        )

    def test_every_placed_item_belongs_to_exactly_one_machine(
        self, plan: PlanningModel
    ) -> None:
        """No row may be dropped by the collapse, and none counted twice.

        Compared row for row rather than item for item: a register item now
        answers several source rows after §8e's plant-level reconciliation, and
        `machine.sids` reports all of them. Comparing against the lead sids
        alone would have called a machine answering four rows a duplicate.
        """
        collapsed = [sid for machine in plan.machines for sid in machine.sids]
        rows = [
            sid
            for item in plan.facility.equipment
            for sid in (item.sids or (item.sid,))
        ]
        assert sorted(collapsed) == sorted(rows)

    def test_the_group_takes_the_largest_count_not_the_sum(
        self, plan: PlanningModel
    ) -> None:
        """Step 3 summed every drug's demand before dividing by the rate, so
        the count on each record is already the count for the group. Adding
        them would size the plant against the same demand twice."""
        for machine in plan.machines:
            assert machine.qty == max(item.qty for item in machine.items)

    def test_the_cost_uses_machines_and_not_register_rows(
        self, plan: PlanningModel
    ) -> None:
        by_machine = plan.equipment_cost_total
        by_row = sum(
            (
                price * Decimal(record.qty)
                for record in plan.facility.records
                if (price := parse_quantity(record.detail.equipment_cost)) is not None
            ),
            Decimal(0),
        )
        assert by_machine <= by_row


class TestWhatTheModelRefusesToInvent:
    def test_an_unparseable_volume_is_absent_rather_than_zero(self) -> None:
        """A zero would sum silently into a capacity total; None cannot."""
        assert parse_quantity("no digits here") is None
        assert parse_quantity(None) is None

    def test_a_spreadsheets_own_spellings_all_read_as_one_number(self) -> None:
        for text in ("33000000", "33,000,000", "33000000.0", "3.3E+7"):
            assert parse_quantity(text) == Decimal(text.replace(",", ""))

    def test_a_room_with_no_sourced_pressure_records_a_gap(
        self, plan: PlanningModel
    ) -> None:
        unsourced = {r.room_id for r in plan.rooms if not r.room.pressure.is_sourced}
        if not unsourced:
            pytest.skip("every room in this fixture states a differential")
        subjects = {note.subject for note in plan.notes if note.kind == GAP}
        assert unsourced <= subjects

    def test_every_room_records_the_concept_defaults_it_took(
        self, plan: PlanningModel
    ) -> None:
        """§23 -- a value taken from §21 because the input was silent is never
        assumed invisibly."""
        subjects = {note.subject for note in plan.notes}
        assert {room.room_id for room in plan.rooms} <= subjects


class TestTheTablesAnswerByKey:
    def test_every_grade_the_model_can_produce_has_a_row(self, config) -> None:
        """A missing row would silently omit a value from a Room Data Sheet.

        Every member, not only the ones this fixture happens to reach: a
        different matrix reaches the others, and the failure would surface as a
        blank in a delivered document rather than here.
        """
        tables = PlanningTables(config)
        for zone_class in ZoneClass:
            assert tables.air(zone_class).airflow
            assert tables.finishes(zone_class).floor
            assert tables.filtration(zone_class).terminal
            assert tables.building_rate(zone_class) > 0
            assert tables.grade_colour(zone_class).startswith("#")

    def test_the_name_decides_the_environment_before_the_grade_does(
        self, config
    ) -> None:
        """A cold room is a cold room whether or not it is classified, and a
        dispensing booth's humidity band is what makes it one."""
        tables = PlanningTables(config)
        assert tables.environment_class("Cold Room", ZoneClass.GRADE_C) == "cold_chain"
        assert tables.environment_class("Dispensing Booth", ZoneClass.GRADE_C) == "dispensing"
        assert tables.environment_class("Filling Room", ZoneClass.GRADE_B) == "classified"
        assert tables.environment_class("Corridor", ZoneClass.UNCLASSIFIED_CNC) == "unclassified"

    def test_keyword_order_is_declared_and_not_alphabetical(self, config) -> None:
        """Sorted iteration would make "Inspection Airlock" a corridor, because
        circulation sorts before inspection. §1.2 asks for sorted iteration
        where order would otherwise be incidental; here it is semantic."""
        tables = PlanningTables(config)
        assert tables.lighting("Inspection Airlock").design_lux > 1000

    def test_an_unmatched_category_takes_the_support_row_not_nothing(
        self, config
    ) -> None:
        """A record with no row would drop out of the facility total silently."""
        tables = PlanningTables(config)
        assert tables.utility_class("A Machine Nobody Has Heard Of") == "support"
        assert tables.utility_factor("support", "electrical_kw") > 0

    def test_a_column_a_class_does_not_use_reads_as_zero(self, config) -> None:
        """§21g leaves a cell blank where the class draws none of that utility.
        A blank that read as "unknown" would put a gap in a column that sums."""
        tables = PlanningTables(config)
        assert tables.utility_factor("weighing", "wfi_lh") == 0

    def test_an_unrated_machine_takes_the_nominal_band(self, config) -> None:
        """The factor is already the figure for a machine doing its job;
        scaling it with no evidence would be inventing evidence."""
        tables = PlanningTables(config)
        assert tables.capacity_band(None).factor == 1

    @pytest.mark.parametrize(
        ("utilisation", "expected"),
        [(Decimal(10), "0.7"), (Decimal(50), "0.7"), (Decimal(80), "1.0"), (Decimal(140), "1.3")],
    )
    def test_the_capacity_bands_are_the_published_ones(
        self, config, utilisation: Decimal, expected: str
    ) -> None:
        assert PlanningTables(config).capacity_band(utilisation).factor == Decimal(expected)


class TestTheCascadeFollowsTheGrades:
    def test_the_highest_grade_holds_the_highest_pressure(
        self, plan: PlanningModel
    ) -> None:
        """§21f. A cascade that fell the other way would drive dirty air into
        the cleanest room in the building."""
        by_grade = {
            room.zone_class: room.target_dp for room in plan.rooms if not room.containment
        }
        ordered = sorted(by_grade, reverse=True)
        pressures = [by_grade[grade] for grade in ordered]
        assert pressures == sorted(pressures, reverse=True)

    def test_unclassified_is_the_reference_and_holds_zero(
        self, plan: PlanningModel
    ) -> None:
        for room in plan.rooms:
            if room.zone_class is ZoneClass.UNCLASSIFIED_CNC:
                assert room.target_dp == 0
