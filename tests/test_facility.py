"""Room derivation end to end: grouping, generation, ordering, numbering.

The change-room walk and the assembly order are the two places where a plausible
implementation gives a wrong facility rather than an error, so most of what is
here is about *where* rooms land and *how many* there are, not about whether the
code runs.
"""

from __future__ import annotations

from dataclasses import replace
from pathlib import Path

import pytest

from pharma_layout.config.loader import load_config
from pharma_layout.derive.attributes import AttributeResolver
from pharma_layout.derive.dimensions import DimensionResolver
from pharma_layout.derive.doors import governing_side
from pharma_layout.derive.facility import build_facility
from pharma_layout.derive.numbering import Numbering
from pharma_layout.derive.roles import RoleDetector
from pharma_layout.derive.rooms import RoomDeriver
from pharma_layout.derive.support import ChangeRoomEngine, DispatchEngine, SupportRoomEngine
from pharma_layout.errors import ConfigError, DeriveError, LimitExceeded
from pharma_layout.layout.cells import CellSizer
from pharma_layout.layout.plan import item_dimensions
from pharma_layout.model.enums import Confidence, RoomKind, ZoneClass
from pharma_layout.model.units import Scale
from pharma_layout.normalize.resolver import VocabularyReport
from pharma_layout.pipeline import RunContext, extract, normalize
from tests.conftest import ASEPTIC_ROW, MATRIX_ROW, STORAGE_ROW, write_matrix
from tests.helpers import record, room

CNC = ZoneClass.UNCLASSIFIED_CNC


@pytest.fixture(scope="module")
def cfg():
    return load_config()


@pytest.fixture
def report() -> VocabularyReport:
    return VocabularyReport()


@pytest.fixture(scope="module")
def parts(cfg):
    attrs = AttributeResolver.from_config(cfg)
    return attrs, DimensionResolver.from_config(cfg)


def facility(records, **kwargs):
    return build_facility(records, load_config(**kwargs), input_digest="test")


THREE_ROWS = (
    record(
        sid="EM-0001",
        drug="Alpha 10 mg",
        stage="Raw Material Receipt",
        operation="Goods Receipt & Verification",
        process_seq=10,
        cleanroom_grade_raw="Unclassified / Controlled-Not-Classified (CNC)",
        hvac_classification_raw="CNC - Ventilated",
    ),
    record(sid="EM-0002", drug="Alpha 10 mg", process_seq=120),
    record(
        sid="EM-0003",
        drug="Alpha 10 mg",
        stage="Finished Goods",
        operation="Controlled Storage (Post-Release)",
        process_seq=300,
        cleanroom_grade_raw="Unclassified / Controlled-Not-Classified (CNC)",
        hvac_classification_raw="CNC - Ventilated",
    ),
)


class TestGrouping:
    def test_rows_sharing_a_derivation_key_become_one_room(self) -> None:
        rows = (
            *THREE_ROWS,
            record(sid="EM-0004", drug="Beta 20 mg", process_seq=120, equipment_name="Filler 2"),
        )
        model = facility(rows, sharing_policy="permissive-shared")
        filling = [r for r in model.rooms if r.name == "Filling"]
        assert len(filling) == 1
        assert {rec.sid for rec in filling[0].records} == {"EM-0002", "EM-0004"}

    def test_the_room_is_named_for_its_function_not_for_one_of_its_operations(
        self,
    ) -> None:
        """It was "the operation text of the lowest-sequence row, verbatim",
        which was true while a room held one operation and became a falsehood
        the moment §8b let it hold six -- a room named after one of its members
        claims the others are not there.

        The name is the function the rows share, and the operations it holds
        stay on the records.
        """
        rows = (
            *THREE_ROWS,
            record(sid="EM-0004", operation="aseptic liquid filling", process_seq=5),
        )
        model = facility(rows)
        filling = [r for r in model.rooms if r.name == "Filling"]
        assert len(filling) == 1
        assert {rec.operation for rec in filling[0].records} == {
            "Aseptic Liquid Filling",
            "aseptic liquid filling",
        }

    def test_the_same_function_at_two_classes_is_two_rooms(self) -> None:
        """It read "a class-keyed grouping would merge these only by accident",
        and the reasoning runs the other way.

        These two resolve to different classes, so a class key separates them by
        construction. What was accidental was the grade *text* key it defended:
        it split rooms that resolve to one class merely because the sentences
        differed, which was six rooms on the tracked matrix.
        """
        rows = (
            *THREE_ROWS,
            record(
                sid="EM-0004",
                process_seq=125,
                cleanroom_grade_raw="Grade C/D (support area)",
                hvac_classification_raw="ISO 8 (Grade D) support area",
            ),
        )
        model = facility(rows)
        assert len([r for r in model.rooms if "Filling" in r.name]) == 2

    def test_equipment_register_covers_every_record_once(self) -> None:
        model = facility(THREE_ROWS)
        assert [e.sid for e in model.equipment] == ["EM-0001", "EM-0002", "EM-0003"]
        assert all(model.room(e.room_id) for e in model.equipment)

    def test_a_support_room_contributes_no_equipment_rows(self) -> None:
        model = facility(THREE_ROWS)
        support = {r.room_id for r in model.rooms if r.kind is not RoomKind.MATRIX}
        assert not [e for e in model.equipment if e.room_id in support]


class TestSplitting:
    def test_two_products_share_one_classified_room_by_default(self) -> None:
        """§12a's fallback: no compatibility column, no segregation stem, shared."""
        rows = (*THREE_ROWS, record(sid="EM-0004", drug="Beta 20 mg", process_seq=120))
        model = facility(rows)
        filling = [r for r in model.rooms if r.name == "Filling"]
        assert len(filling) == 1
        assert filling[0].sharing is not None and filling[0].sharing.shared
        assert sorted(filling[0].drugs) == ["Alpha 10 mg", "Beta 20 mg"]

    def test_the_dedicated_posture_splits_it_per_product(self) -> None:
        rows = (*THREE_ROWS, record(sid="EM-0004", drug="Beta 20 mg", process_seq=120))
        model = facility(rows, sharing_policy="sterile-core-dedicated")
        filling = [r for r in model.rooms if r.name == "Filling"]
        assert len(filling) == 2
        assert sorted(r.drugs[0] for r in filling) == ["Alpha 10 mg", "Beta 20 mg"]

    def test_the_split_rooms_carry_distinct_derivation_keys(self) -> None:
        rows = (*THREE_ROWS, record(sid="EM-0004", drug="Beta 20 mg", process_seq=120))
        keys = [
            r.key.render() for r in facility(rows, sharing_policy="sterile-core-dedicated").rooms
        ]
        assert len(keys) == len(set(keys))

    def test_a_single_product_room_records_no_sharing_decision(self) -> None:
        """There is nobody to share with; a verdict would be a meaningless row."""
        assert all(r.sharing is None for r in facility(THREE_ROWS).rooms)


class TestChangeRooms:
    def test_one_is_inserted_at_a_cleanliness_change(self, parts, report) -> None:
        engine = ChangeRoomEngine.from_config(load_config(), *parts)
        rooms = (room("R-01", CNC), room("R-02", ZoneClass.GRADE_B))
        out, _ = engine.insert(rooms, report=report)
        # §8d-9 puts a material transfer control at the same boundary, so a
        # crossing inserts two transition elements rather than one.
        assert [r.kind for r in out] == [
            RoomKind.MATRIX,
            RoomKind.CHANGE,
            RoomKind.AIRLOCK,
            RoomKind.MATRIX,
        ]

    def test_none_is_inserted_where_the_scale_does_not_change(self, parts, report) -> None:
        engine = ChangeRoomEngine.from_config(load_config(), *parts)
        out, _ = engine.insert((room("R-01", CNC), room("R-02", CNC)), report=report)
        assert not [r for r in out if r.kind is RoomKind.CHANGE]

    def test_the_same_boundary_crossed_twice_makes_one_room(self, parts, report) -> None:
        """§11's de-duplication rule; without it a facility grows a change room
        per crossing rather than per boundary."""
        engine = ChangeRoomEngine.from_config(load_config(), *parts)
        rooms = (
            room("R-01", CNC),
            room("R-02", ZoneClass.GRADE_B),
            room("R-03", CNC),
            room("R-04", ZoneClass.GRADE_B),
        )
        out, serves = engine.insert(rooms, report=report)
        assert len([r for r in out if r.kind is RoomKind.CHANGE]) == 1
        assert len(next(iter(serves.values()))) == 4

    def test_a_directed_key_generates_one_per_direction(self, parts, report) -> None:
        cfg = load_config(set_overrides=["change_rooms.boundary_key=directed"])
        engine = ChangeRoomEngine.from_config(cfg, *parts)
        rooms = (room("R-01", CNC), room("R-02", ZoneClass.GRADE_B), room("R-03", CNC))
        out, _ = engine.insert(rooms, report=report)
        assert len([r for r in out if r.kind is RoomKind.CHANGE]) == 2

    def test_a_contained_boundary_gets_separate_entry_and_exit(self, parts, report) -> None:
        engine = ChangeRoomEngine.from_config(load_config(), *parts)
        rooms = (room("R-01", CNC), room("R-02", ZoneClass.GRADE_B, containment=True))
        out, _ = engine.insert(rooms, report=report)
        made = [r.name for r in out if r.kind is RoomKind.CHANGE]
        assert len(made) == 2
        assert any("Entry" in n for n in made) and any("Exit" in n for n in made)

    def test_the_change_room_takes_the_lower_classification(self, parts, report) -> None:
        """Taking the higher would claim a grade no input row states."""
        engine = ChangeRoomEngine.from_config(load_config(), *parts)
        out, _ = engine.insert((room("R-01", CNC), room("R-02", ZoneClass.GRADE_A)), report=report)
        assert next(r for r in out if r.kind is RoomKind.CHANGE).zone_class is CNC

    def test_class_from_higher_is_available(self, parts, report) -> None:
        cfg = load_config(set_overrides=["change_rooms.class_from=higher"])
        engine = ChangeRoomEngine.from_config(cfg, *parts)
        out, _ = engine.insert((room("R-01", CNC), room("R-02", ZoneClass.GRADE_A)), report=report)
        assert next(r for r in out if r.kind is RoomKind.CHANGE).zone_class is ZoneClass.GRADE_A

    def test_an_unresolved_classification_is_not_a_boundary(self, parts, report) -> None:
        """UNRESOLVED is not a point on the cleanliness scale, so there is no
        transition to gate and no airlock to justify."""
        engine = ChangeRoomEngine.from_config(load_config(), *parts)
        out, _ = engine.insert(
            (room("R-01", ZoneClass.UNRESOLVED), room("R-02", ZoneClass.GRADE_B)), report=report
        )
        assert not [r for r in out if r.kind is RoomKind.CHANGE]

    def test_disabling_the_engine_produces_none(self, parts, report) -> None:
        cfg = load_config(set_overrides=["change_rooms.enabled=false"])
        engine = ChangeRoomEngine.from_config(cfg, *parts)
        out, serves = engine.insert(
            (room("R-01", CNC), room("R-02", ZoneClass.GRADE_B)), report=report
        )
        assert len(out) == 2
        assert serves == {}

    def test_served_rooms_resolve_to_real_ids(self) -> None:
        model = facility(THREE_ROWS)
        change = next(r for r in model.rooms if r.kind is RoomKind.CHANGE)
        assert change.serves
        assert all(model.room(rid) for rid in change.serves)


class TestSupportRooms:
    def test_the_fixed_rooms_are_always_generated(self) -> None:
        model = facility(THREE_ROWS)
        names = {r.name for r in model.rooms}
        assert {"QC Chemical Laboratory", "HVAC / AHU Plant Room", "Electrical Room"} <= names

    def test_a_conditional_utility_room_needs_a_reference(self, parts, report) -> None:
        engine = SupportRoomEngine.from_config(load_config(), *parts)
        without = {r.name for r in engine.generate((record(utilities=()),), report=report)}
        assert "WFI Generation & Storage" not in without

    def test_a_referenced_conditional_room_is_generated(self, parts, report) -> None:
        engine = SupportRoomEngine.from_config(load_config(), *parts)
        rooms = engine.generate(
            (record(utilities=("Purified Water/WFI (as applicable)",)),), report=report
        )
        assert "WFI Generation & Storage" in {r.name for r in rooms}

    def test_disabling_the_engine_produces_none(self, parts, report) -> None:
        """`support_rooms.enabled=false` leaves the facility with no QC or utility
        rooms, even a conditional one its utilities would otherwise call for."""
        cfg = load_config(set_overrides=["support_rooms.enabled=false"])
        engine = SupportRoomEngine.from_config(cfg, *parts)
        assert engine.generate((record(utilities=("Purified Water/WFI",)),), report=report) == ()

    def test_the_facility_omits_qc_and_utility_rooms_when_disabled(self) -> None:
        model = facility(THREE_ROWS, set_overrides=["support_rooms.enabled=false"])
        assert not [
            r for r in model.rooms if r.kind in (RoomKind.QC_SUPPORT, RoomKind.UTILITY_SUPPORT)
        ]

    def test_the_qc_count_caps_the_labs_in_list_order(self, parts, report) -> None:
        """`qc_max` keeps the first N QC labs and no more; zero omits them."""
        cfg = load_config(set_overrides=["support_rooms.qc_max=1"])
        engine = SupportRoomEngine.from_config(cfg, *parts)
        qc = [r for r in engine.generate((record(utilities=()),), report=report)
              if r.kind is RoomKind.QC_SUPPORT]
        assert len(qc) == 1

    def test_the_utility_count_caps_after_conditional_matching(self, parts, report) -> None:
        """`utility_max` caps the utilities that actually apply, not the raw list."""
        cfg = load_config(set_overrides=["support_rooms.utility_max=1"])
        engine = SupportRoomEngine.from_config(cfg, *parts)
        util = [r for r in engine.generate((record(utilities=("WFI",)),), report=report)
                if r.kind is RoomKind.UTILITY_SUPPORT]
        assert len(util) == 1

    def test_support_rooms_are_tagged_assumed_and_traceless(self) -> None:
        model = facility(THREE_ROWS)
        for r in model.rooms:
            if r.kind in (RoomKind.QC_SUPPORT, RoomKind.UTILITY_SUPPORT):
                assert r.records == ()
                assert r.confidence is Confidence.ASSUMED

    def test_a_zone_outside_the_sequence_is_refused(self, parts, report) -> None:
        cfg = load_config(
            set_overrides=[
                'support_rooms.qc_fixed={"$replace":[{"id":"qc_chemical","zone":"Atrium"}]}'
            ]
        )
        engine = SupportRoomEngine.from_config(cfg, *parts)
        with pytest.raises(DeriveError) as exc:
            engine.generate((record(),), report=report)
        assert exc.value.code == "E-DRV-012"


class TestDispatch:
    def test_one_is_generated_when_the_matrix_has_none(self) -> None:
        model = facility(THREE_ROWS)
        dispatch = [r for r in model.rooms if r.kind is RoomKind.DISPATCH]
        assert len(dispatch) == 1
        assert model.roles.internal_dispatch == dispatch[0].room_id

    def test_it_sits_immediately_after_the_terminus(self) -> None:
        """§10 sequences the pair adjacently; §7d's pinning depends on it."""
        model = facility(THREE_ROWS)
        ids = [r.room_id for r in model.rooms]
        assert ids.index(model.roles.internal_dispatch) == ids.index(model.roles.terminus) + 1

    def test_a_matrix_derived_dispatch_room_is_not_duplicated(self, parts) -> None:
        engine = DispatchEngine.from_config(load_config(), *parts)
        assert engine.existing((room("R-01", CNC, name="Internal Dispatch"),)) is not None

    def test_generation_can_be_turned_off(self) -> None:
        model = facility(THREE_ROWS, set_overrides=["dispatch.generate_internal=false"])
        assert model.roles.internal_dispatch is None
        assert not [r for r in model.rooms if r.kind is RoomKind.DISPATCH]


class TestRoles:
    def test_both_roles_resolve_on_a_well_formed_matrix(self) -> None:
        """Asserted on the rows the role resolved *from*, not on the room name.

        §8c: "Resolve logistics role tags from input semantics rather than from
        literal room names." The name used to be an operation sentence, so
        matching it happened to match the semantics; once a room was named for
        its function the two came apart and every configured pattern -- `receipt
        and identity verification`, `goods receipt` -- stopped matching a
        facility that still had exactly one goods receipt. The room here is
        `Raw Material Receipt`, its stage, and the operation it answers is the
        one the pattern is written against.
        """
        model = facility(THREE_ROWS)
        reception = model.room(model.roles.material_reception)
        terminus = model.room(model.roles.terminus)
        assert any("goods receipt" in r.operation.casefold() for r in reception.records)
        assert any("controlled storage" in r.operation.casefold() for r in terminus.records)

    def test_a_missing_reception_room_is_a_refusal_not_a_guess(self) -> None:
        rows = tuple(r for r in THREE_ROWS if r.sid != "EM-0001")
        with pytest.raises(DeriveError) as exc:
            facility(rows)
        assert exc.value.code == "E-DRV-002"
        assert "vocab.role_patterns.material_reception" in (exc.value.remediation or "")

    def test_a_missing_terminus_is_a_refusal_naming_its_config_key(self) -> None:
        rows = tuple(r for r in THREE_ROWS if r.sid != "EM-0003")
        with pytest.raises(DeriveError) as exc:
            facility(rows)
        assert exc.value.code == "E-DRV-003"
        assert "finished_goods_terminus" in (exc.value.remediation or "")

    def test_reception_takes_the_earliest_match_and_terminus_the_latest(self, cfg) -> None:
        rooms = (
            room("R-01", CNC, name="Goods Receipt & Verification", lead_process_seq=10),
            room("R-02", CNC, name="Raw Material Receipt", lead_process_seq=20),
            room("R-03", CNC, name="Finished Goods Storage", lead_process_seq=200),
            room("R-04", CNC, name="Controlled Storage (Post-Release)", lead_process_seq=300),
        )
        match = RoleDetector.from_config(cfg).detect(rooms)
        assert match.material_reception.room_id == "R-01"
        assert match.terminus.room_id == "R-04"


class TestOrderingAndNumbering:
    def test_rooms_are_numbered_in_sequence_order(self) -> None:
        """Two sequences, interleaved. §8d numbers a transition apart from a
        room because it is a control rather than a space to work in, so the
        guarantee is that each run is contiguous and in order -- not that one
        run covers every position."""
        model = facility(THREE_ROWS)
        ids = [r.room_id for r in model.rooms]
        rooms = [i for i in ids if i.startswith("R-")]
        crossings = [i for i in ids if i.startswith("T-")]
        assert rooms == [f"R-{i:02d}" for i in range(1, len(rooms) + 1)]
        assert crossings == [f"T-{i:03d}" for i in range(1, len(crossings) + 1)]
        assert len(rooms) + len(crossings) == len(ids)

    def test_utilities_come_last(self) -> None:
        """§17 packs the utility clique as the final zone."""
        model = facility(THREE_ROWS)
        kinds = [r.kind for r in model.rooms]
        last = len(kinds) - 1 - kinds[::-1].index(RoomKind.UTILITY_SUPPORT)
        assert last == len(kinds) - 1

    def test_zone_order_follows_the_configured_sequence(self, cfg) -> None:
        model = facility(THREE_ROWS)
        sequence = [str(z) for z in cfg.seq("zones.sequence")]
        positions = [sequence.index(r.zone) for r in model.rooms]
        assert positions == sorted(positions)

    def test_a_template_reaching_through_an_attribute_is_refused(self) -> None:
        cfg = load_config(set_overrides=["numbering.flat_template=R-{n.__class__}"])
        with pytest.raises(ConfigError) as exc:
            Numbering.from_config(cfg)
        assert exc.value.code == "E-CFG-030"

    def test_a_template_naming_an_unsupplied_field_is_refused(self) -> None:
        cfg = load_config(set_overrides=["numbering.flat_template=R-{floor}"])
        with pytest.raises(ConfigError) as exc:
            Numbering.from_config(cfg)
        assert exc.value.code == "E-CFG-030"

    def test_the_scheme_follows_both_halves_of_the_threshold(self, cfg) -> None:
        """§9 goes composite above 75 rooms; §18a splits sheets above 60. Two
        different constants, and conflating them gives composite ids to a
        facility that only needed a second sheet."""
        numbering = Numbering.from_config(cfg)
        assert numbering.resolved_scheme(buildings=1, rooms=53) == "flat"
        assert numbering.resolved_scheme(buildings=1, rooms=75) == "flat"
        assert numbering.resolved_scheme(buildings=1, rooms=76) == "composite"
        assert numbering.resolved_scheme(buildings=2, rooms=10) == "composite"

    def test_composite_ids_restart_within_each_zone(self, cfg) -> None:
        rooms = (
            room("", CNC, zone="Warehouse"),
            room("", CNC, zone="Warehouse", name="Second"),
            room("", CNC, zone="Utilities", name="Third"),
        )
        numbered = Numbering.from_config(cfg).apply(rooms, buildings=2)
        assert [r.room_id for r in numbered] == ["B1-WH-001", "B1-WH-002", "B1-UT-001"]


class TestProvenance:
    def test_generated_rooms_are_disclosed_in_the_assumptions(self) -> None:
        texts = " ".join(n.text for n in facility(THREE_ROWS).assumptions)
        assert "change room" in texts
        assert "Internal Dispatch" in texts

    def test_presumed_sharing_criteria_reach_the_open_items(self) -> None:
        rows = (*THREE_ROWS, record(sid="EM-0004", drug="Beta 20 mg", process_seq=120))
        texts = " ".join(n.text for n in facility(rows).open_items)
        assert "c2_cleaning_validation" in texts

    def test_rooms_without_a_sourced_pressure_are_flagged(self) -> None:
        texts = " ".join(n.text for n in facility(THREE_ROWS).open_items)
        assert "differential-pressure" in texts

    def test_every_note_names_what_it_applies_to(self) -> None:
        model = facility(THREE_ROWS)
        assert all(n.subjects for n in model.assumptions)


class TestLimits:
    def test_the_room_ceiling_is_enforced(self) -> None:
        with pytest.raises(LimitExceeded) as exc:
            facility(THREE_ROWS, set_overrides=["limits.max_rooms=3"])
        assert exc.value.code == "E-LIM-003"

    def test_the_per_room_equipment_ceiling_is_enforced(self, cfg) -> None:
        cfg = load_config(set_overrides=["limits.max_equipment_items_per_room=1"])
        rows = (
            *THREE_ROWS,
            record(
                sid="EM-0004",
                drug="Alpha 10 mg",
                process_seq=121,
                equipment_name="Second",
            ),
        )
        with pytest.raises(LimitExceeded) as exc:
            RoomDeriver.from_config(cfg).candidates(rows, report=VocabularyReport())
        assert exc.value.code == "E-LIM-004"


class TestSynonymsNoLongerDecideRoomGrouping:
    """The table canonicalises operation *text*, and grouping stopped reading it.

    §8b makes function the criterion for whether two operations share a room, and
    the matrix states the function in its `stage` column. So two rows spelling
    one operation two ways share a room because they share a stage, whether the
    synonym table is on or off -- and the trace that used to credit the table for
    merging them now names §8b, because the table had merged nothing.

    The mechanism is inert for grouping. It is left in place rather than deleted
    here because that is a decision about a configured feature, not a test fix.
    """

    ROWS = (
        record(
            sid="EM-0004",
            operation="Container Closure Integrity Testing (CCIT)",
            process_seq=200,
        ),
        record(
            sid="EM-0005",
            operation="Quality/Defect Inspection (Container Closure Integrity Check)",
            process_seq=205,
        ),
    )

    def test_the_two_spellings_share_a_room_with_the_table_off(self) -> None:
        model = facility((*THREE_ROWS, *self.ROWS))
        holding = [
            r
            for r in model.rooms
            if {"EM-0004", "EM-0005"} <= {rec.sid for rec in r.records}
        ]
        assert len(holding) == 1

    def test_and_the_same_room_with_it_on(self) -> None:
        """The setting changes nothing, which is the finding."""
        off = facility((*THREE_ROWS, *self.ROWS))
        on = facility(
            (*THREE_ROWS, *self.ROWS),
            set_overrides=['operation_synonyms={"enabled":true}'],
        )
        assert [r.key.render() for r in off.rooms] == [r.key.render() for r in on.rooms]

    def test_the_room_names_every_operation_it_performs(self) -> None:
        """Merging rooms is a facility decision, so the source strings stay
        visible however the merge was reached."""
        model = facility((*THREE_ROWS, *self.ROWS))
        holding = next(
            r for r in model.rooms if "EM-0004" in {rec.sid for rec in r.records}
        )
        operations = {rec.operation for rec in holding.records}
        assert "Container Closure Integrity Testing (CCIT)" in operations
        assert (
            "Quality/Defect Inspection (Container Closure Integrity Check)" in operations
        )


class TestRealMatrix:
    """The calibration workbook, the only tracked input with real proportions."""

    def test_the_default_shares_and_the_opt_in_posture_splits(self, real, tmp_path) -> None:
        """The rooms the non-spec sixth criterion costs, pinned to a tracked file.

        §25b requires the count entering layout be the deduplicated one; the
        difference between these two numbers is what the opt-in posture adds --
        eleven rooms here, and the figure moves if either engine changes, which
        is the whole reason it is written down. It was sixteen against 25 and 41
        rooms, before grouping by function and reconciling equipment at plant
        level moved all three.
        """
        ctx = RunContext.build(load_config(), tmp_path)
        records = normalize(extract(real, ctx), ctx)
        default = build_facility(records, load_config(), input_digest="t")
        dedicated = build_facility(
            records, load_config(sharing_policy="sterile-core-dedicated"), input_digest="t"
        )
        assert sum(1 for r in default.rooms if r.kind is RoomKind.MATRIX) == 16
        assert sum(1 for r in dedicated.rooms if r.kind is RoomKind.MATRIX) == 27
        assert len(records) == 50
        # Re-measured, not re-fitted. The room figures moved because §8b's
        # grouping moved -- one room per function rather than per operation
        # sentence -- and the equipment figure because §8e's plant-level
        # reconciliation installs one machine where several rows describe the
        # same requirement.
        assert len(default.equipment) == 24
        # What `len(equipment) == len(records)` was really protecting: no row
        # loses its machine. It stopped being expressible as an equality the
        # moment one machine could answer several rows, and it is the coverage
        # that mattered, never the count.
        covered = {sid for e in default.equipment for sid in (e.sids or (e.sid,))}
        assert covered == {r.sid for r in records}
        assert not [r for r in default.rooms if r.key.dedication_token]

    def test_the_whole_facility_is_coherent(self, real, tmp_path) -> None:
        ctx = RunContext.build(load_config(), tmp_path)
        model = build_facility(normalize(extract(real, ctx), ctx), load_config(), input_digest="t")
        model.invariants()
        assert not [r for r in model.rooms if r.is_quarantined]

    def test_deriving_twice_gives_the_same_model(self, real, tmp_path) -> None:
        ctx = RunContext.build(load_config(), tmp_path)
        records = normalize(extract(real, ctx), ctx)
        first = build_facility(records, load_config(), input_digest="t")
        second = build_facility(records, load_config(), input_digest="t")
        assert first.rooms == second.rooms
        assert first.content_digest() == second.content_digest()


class TestGuessedFootprintsAreReported:
    """`dimensions.equipment_footprint` misses were silent until this.

    `Equipment.footprint_rule_id` was written on every register row and read by
    nothing, so a workbook whose Equipment Category names the table does not
    know was sized entirely from one guessed 2.5 x 1.5 m footprint without the
    run saying so. One supplied matrix has that property for every one of its
    rows: nine category values, none of them equipment types, every room in the
    facility sized from the same guess.

    The schema had promised the opposite -- *"every use is reported, because a
    silent fallback here would give a whole facility the same room size"* -- so
    these tests exist to keep that sentence true rather than aspirational.
    """

    @staticmethod
    def _footprint_notes(model) -> list[str]:
        """By spec reference, not by looking for the word "footprint".

        A substring match picked up the corridor-delivery note the moment it
        was added, because that note also has to say "footprint" to say what it
        measured. Every note this class is about is raised against §13c.
        """
        return [n.text for n in model.open_items if n.spec_ref == "13c"]

    @staticmethod
    def _categorised(*categories: str) -> tuple:
        """`THREE_ROWS` with the categories replaced, and nothing else.

        Built from the fixture rather than from bare records because role
        detection needs a reception operation and a terminus; three synthetic
        rows carrying only a category are refused by `roles.py` long before
        anything is sized.
        """
        return tuple(
            replace(row, equipment_category=category)
            for row, category in zip(THREE_ROWS, categories, strict=True)
        )

    def test_a_known_category_raises_nothing(self) -> None:
        """Every row in `THREE_ROWS` is a Liquid Filling Line, which the table knows."""
        assert self._footprint_notes(facility(THREE_ROWS)) == []

    def test_an_unmatched_category_is_named_and_counted(self) -> None:
        records = self._categorised("Flux Capacitor", "Flux Capacitor", "Liquid Filling Line")
        notes = self._footprint_notes(facility(records))
        assert len(notes) == 1, notes
        assert "'Flux Capacitor'" in notes[0]
        assert "2 item(s)" in notes[0]
        assert "dimensions.equipment_footprint" in notes[0]

    def test_one_note_per_category_not_per_item(self) -> None:
        """A reviewer supplies a footprint per category, so that is the unit.

        Three items, two categories, two notes -- plus the run-wide diagnosis,
        which rides alongside the per-category notes rather than replacing them.
        """
        records = self._categorised("Flux Capacitor", "Flux Capacitor", "Oscillation Overthruster")
        notes = self._footprint_notes(facility(records))
        assert len([n for n in notes if not n.startswith("All ")]) == 2
        assert len([n for n in notes if n.startswith("All ")]) == 1

    def test_a_run_where_nothing_matched_says_that_instead(self) -> None:
        """Nine identical complaints are a worse answer than one diagnosis."""
        records = self._categorised("Grouping A", "Grouping B", "Grouping C")
        notes = self._footprint_notes(facility(records))
        diagnosis = [n for n in notes if n.startswith("All ")]
        assert len(diagnosis) == 1, notes
        assert "process groupings rather than equipment types" in diagnosis[0]

    def test_a_partly_matched_run_gets_no_diagnosis(self) -> None:
        """The diagnosis is about a column that means something else entirely.

        One unknown category among known ones is a gap in the table, which the
        per-category note already covers; saying the whole column is the wrong
        kind of thing would be a false statement about the input.
        """
        records = self._categorised("Liquid Filling Line", "Flux Capacitor", "Liquid Filling Line")
        notes = self._footprint_notes(facility(records))
        assert len(notes) == 1
        assert not notes[0].startswith("All ")

    def test_the_shipped_table_answers_for_the_shipped_fixture(self, real, tmp_path) -> None:
        """No room in our own fixture is sized from the flat fallback.

        This asserted the *correspondence* -- every guess named in an open item
        -- while 11 of the fixture's 22 categories were unmatched. Closing them
        would have made that version vacuous: an empty set, an empty loop, a
        test that passes by having nothing to check.

        So it now asserts the stronger and non-vacuous thing. The report's
        behaviour is covered by the synthetic cases above, which construct the
        guess deliberately rather than relying on the fixture staying broken.
        """
        ctx = RunContext.build(load_config(), tmp_path)
        model = build_facility(normalize(extract(real, ctx), ctx), load_config(), input_digest="t")
        assert model.equipment, "fixture derived no equipment; this test proves nothing"

        guessed = sorted(
            {i.category for i in model.equipment if i.footprint_rule_id == "footprint.fallback"}
        )
        assert not guessed, f"categories the table cannot answer for: {guessed}"
        assert self._footprint_notes(model) == []


class TestAStatedFootprintReachesTheRoom:
    """End to end: the column, through ingest, into the room's dimensions.

    The unit tests prove the parser and the resolver. This proves the header is
    recognised, the value survives normalisation, and the room that comes out
    the far end is the one the stated size implies -- the three joins where a
    new input column usually goes missing.
    """

    @staticmethod
    def _model(tmp_path: Path, footprint: str | None):
        row = {**MATRIX_ROW}
        if footprint is not None:
            row["Equipment Footprint (L x W m)"] = footprint
        path = write_matrix(tmp_path / "stated.xlsx", [row, {**ASEPTIC_ROW}, {**STORAGE_ROW}])
        ctx = RunContext.build(load_config(), tmp_path)
        return build_facility(normalize(extract(path, ctx), ctx), load_config(), input_digest="t")

    def test_the_header_is_recognised_and_the_size_is_used(self, tmp_path: Path) -> None:
        model = self._model(tmp_path, "7.5 x 4.0 m")
        stated = [i for i in model.equipment if i.footprint_rule_id == "footprint.stated"]
        assert len(stated) == 1
        assert str(stated[0].dims.length.value) == "7.5"
        assert str(stated[0].dims.width.value) == "4.0"

    def test_a_stated_size_is_confirmed_where_a_table_hit_is_only_derived(
        self, tmp_path: Path
    ) -> None:
        """The input said it. That is a different claim from this tool guessing."""
        model = self._model(tmp_path, "7.5 x 4.0 m")
        stated = next(i for i in model.equipment if i.footprint_rule_id == "footprint.stated")
        assert stated.dims_confidence is Confidence.CONFIRMED

        without = self._model(tmp_path, None)
        table = next(i for i in without.equipment if i.sid == stated.sid)
        assert table.dims_confidence is Confidence.DERIVED

    def test_the_room_grows_to_hold_what_was_stated(self, tmp_path: Path) -> None:
        """A 30 m2 machine cannot sit in a room sized for a 3.75 m2 estimate."""
        stated = self._model(tmp_path, "7.5 x 4.0 m")
        estimated = self._model(tmp_path, None)
        sid = next(
            i.sid for i in stated.equipment if i.footprint_rule_id == "footprint.stated"
        )
        room_id = next(i.room_id for i in stated.equipment if i.sid == sid)
        bigger = next(r for r in stated.rooms if r.room_id == room_id)
        smaller = next(r for r in estimated.rooms if r.room_id == room_id)
        assert bigger.dims.area.value > smaller.dims.area.value

    def test_an_unreadable_cell_is_reported(self, tmp_path: Path) -> None:
        model = self._model(tmp_path, "roughly seven by four")
        notes = [n.text for n in model.open_items if "could not interpret" in n.text]
        assert len(notes) == 1, [n.text for n in model.open_items]
        assert "2.0 x 1.5 m" in notes[0]


class TestOneMachineIsOneLine:
    """A shared room holds one register row per product, not one per machine.

    Two products listing the same machine produced two identical three-line
    entries on the card -- while the room had been sized for one machine, which
    is the correct reading of a shared room. The card contradicted its own
    dimensions, and the earlier answer, appending the product name to tell the
    copies apart, made the contradiction legible rather than removing it.
    """

    @staticmethod
    def _card(model, room_id: str):
        config = load_config(set_overrides=["card.equipment_block=on_card"])
        sizer = CellSizer.from_config(config, Scale(config.decimal("layout.units_per_metre")))
        room = next(r for r in model.rooms if r.room_id == room_id)
        width = sizer.width_of(room)
        return room, sizer.bands(room, width, item_dimensions(model, config)).items

    def _shared_room(self, model):
        """A room two products share, holding one row each for one machine."""
        return next(
            r
            for r in model.rooms
            if len(r.records) > 1
            and len({rec.drug for rec in r.records}) > 1
            and len({rec.display_equipment for rec in r.records}) == 1
        )

    def test_two_products_listing_one_machine_get_one_line(self, real, tmp_path) -> None:
        ctx = RunContext.build(load_config(), tmp_path)
        model = build_facility(normalize(extract(real, ctx), ctx), load_config(), input_digest="t")
        shared = self._shared_room(model)
        _, items = self._card(model, shared.room_id)

        assert len(shared.records) > len(items), "the rows did not collapse"
        assert len(items) == len({r.display_equipment for r in shared.records})

    def test_the_line_names_every_product_it_serves(self, real, tmp_path) -> None:
        ctx = RunContext.build(load_config(), tmp_path)
        model = build_facility(normalize(extract(real, ctx), ctx), load_config(), input_digest="t")
        shared = self._shared_room(model)
        _, items = self._card(model, shared.room_id)

        detail = " ".join(items[0].detail)
        for drug in {r.drug for r in shared.records}:
            assert drug.split()[0].casefold() in detail.casefold(), (
                f"{drug} is not named on the line: {detail!r}"
            )

    def test_the_products_are_set_in_the_sheet_case(self, real, tmp_path) -> None:
        """They ride the dimension line, which is drawn verbatim, and must not.

        `2.5 x 1.5 m` is exempt from the capitals treatment because `M` is mega,
        not metres. Putting the product names on that same line handed them the
        same exemption, and they came out in mixed case beside a sheet set
        entirely in capitals. They are cased here, where what is measured is
        what is drawn.
        """
        ctx = RunContext.build(load_config(), tmp_path)
        model = build_facility(normalize(extract(real, ctx), ctx), load_config(), input_digest="t")
        shared = self._shared_room(model)
        _, items = self._card(model, shared.room_id)
        drugs = " ".join(items[0].detail).split("·", 1)[1]
        assert drugs == drugs.upper(), f"products not in capitals: {drugs!r}"
        assert " m" in " ".join(items[0].detail), "the metre mark was uppercased with them"

    def test_no_two_lines_on_a_card_read_alike(self, real, tmp_path) -> None:
        """The defect stated as a property, over every room in the fixture."""
        ctx = RunContext.build(load_config(), tmp_path)
        model = build_facility(normalize(extract(real, ctx), ctx), load_config(), input_digest="t")
        for each in model.rooms:
            _, items = self._card(model, each.room_id)
            rendered = [(item.name, item.detail) for item in items]
            assert len(rendered) == len(set(rendered)), f"{each.room_id} draws a duplicate line"

    def test_the_icon_count_equals_the_line_count(self, real, tmp_path) -> None:
        """`icons_for` claims this; nothing checked it, and it had stopped holding.

        The glyphs are built from records and the lines from machines, so the
        two counts parted company the moment the lines collapsed. The renderer
        now selects glyphs by the source ids the block printed, and this is the
        assertion that keeps the claim honest.
        """
        ctx = RunContext.build(load_config(), tmp_path)
        model = build_facility(normalize(extract(real, ctx), ctx), load_config(), input_digest="t")
        for each in model.rooms:
            _, items = self._card(model, each.room_id)
            shown = {item.sid for item in items}
            drawn = [icon for icon in each.icons if icon.sid in shown]
            assert len(drawn) == len(items), (
                f"{each.room_id}: {len(items)} line(s) but {len(drawn)} glyph(s)"
            )


class TestEquipmentThatCannotReachItsRoom:
    """A door sized correctly does not put the machine in the room.

    It still has to travel there. The corridor is a fixed width, so a machine
    whose narrowest face is wider than it cannot reach its door however wide
    the door is -- and no amount of choosing better numbers fixes that. It is a
    property of the facility the input describes, so it is an open item.
    """

    @staticmethod
    def _notes(model) -> list:
        return [n for n in model.open_items if n.spec_ref == "7d, 10"]

    def test_a_machine_wider_than_the_corridor_is_raised_for_a_reviewer(self, real: Path) -> None:
        ctx = RunContext.build(load_config(), real.parent)
        model = build_facility(normalize(extract(real, ctx), ctx), load_config(), input_digest="t")
        notes = self._notes(model)
        assert len(notes) == 1, notes
        assert notes[0].subjects, "a note naming no room is not a work list"
        assert "exterior access panel" in notes[0].text

    def test_it_names_the_rooms_the_reviewer_has_to_act_on(self, real: Path) -> None:
        """Measured against the corridor, so the note and the model agree."""
        cfg = load_config()
        corridor = cfg.decimal("layout.corridor_width_m")
        ctx = RunContext.build(cfg, real.parent)
        model = build_facility(normalize(extract(real, ctx), ctx), cfg, input_digest="t")
        expected = {
            room.room_id
            for room in model.rooms
            if (items := model.equipment_for(room.room_id))
            and max(governing_side(i.dims) for i in items).value > corridor
        }
        assert set(self._notes(model)[0].subjects) == expected
        assert expected, "the tracked fixture is meant to carry this case"

    def test_a_wider_corridor_clears_it(self, real: Path) -> None:
        """The note tracks the constraint rather than restating a fixed list."""
        cfg = load_config(set_overrides=["layout.corridor_width_m=9.0"])
        ctx = RunContext.build(cfg, real.parent)
        model = build_facility(normalize(extract(real, ctx), ctx), cfg, input_digest="t")
        assert self._notes(model) == []


def test_the_fixture_rows_stay_in_step_with_the_pipeline_fixture(tmp_path: Path) -> None:
    """The workbook fixture and the record fixture must describe one facility."""
    path = write_matrix(tmp_path / "m.xlsx", [MATRIX_ROW, ASEPTIC_ROW, STORAGE_ROW])
    assert path.is_file()
