"""Room dimensions and per-room attribute resolution."""

from __future__ import annotations

from decimal import Decimal

import pytest

from pharma_layout.config.loader import load_config
from pharma_layout.derive.attributes import AttributeResolver
from pharma_layout.derive.dimensions import DimensionResolver, shelf_pack
from pharma_layout.errors import DeriveError
from pharma_layout.model.dim import Dim
from pharma_layout.model.entities import SourceRecord
from pharma_layout.model.enums import Confidence, PressureRegime, ZoneClass
from pharma_layout.model.units import Metres
from pharma_layout.normalize.resolver import VocabularyReport


def record(**over: object) -> SourceRecord:
    base = {
        "sid": "EM-0001",
        "row_index": 2,
        "drug": "Product A",
        "ingredient": None,
        "option": None,
        "stage": "Filling",
        "operation": "Aseptic Liquid Filling",
        "process_seq": 10,
        "equipment_category": "Liquid Filling Line",
        "equipment_name": "Filler",
        "equipment_model": None,
        "equipment_function": None,
        "qty": 1,
        "qty_confidence": Confidence.CONFIRMED,
        "utilities": (),
        "cleanroom_grade_raw": "Grade A/B",
        "hvac_classification_raw": "ISO 5 (Grade A)",
        "differential_pressure_raw": "Positive, cascading",
    }
    return SourceRecord(**{**base, **over})  # type: ignore[arg-type]


def m(value: str) -> Metres:
    return Metres(Decimal(value))


@pytest.fixture(scope="module")
def cfg():
    return load_config()


@pytest.fixture(scope="module")
def dims(cfg) -> DimensionResolver:
    return DimensionResolver.from_config(cfg)


@pytest.fixture(scope="module")
def attrs(cfg) -> AttributeResolver:
    return AttributeResolver.from_config(cfg)


@pytest.fixture
def report() -> VocabularyReport:
    return VocabularyReport()


class TestShelfPacking:
    def test_no_equipment_packs_to_nothing(self) -> None:
        assert shelf_pack(()).value == 0

    def test_one_item_is_its_own_area(self) -> None:
        assert shelf_pack((Dim(m("6.0"), m("2.5")),)).value == Decimal("15.00")

    def test_packing_never_understates_the_bare_sum(self) -> None:
        """Equipment does not tessellate; a bare area sum assumes it does."""
        items = (Dim(m("6.0"), m("2.5")), Dim(m("4.0"), m("3.0")), Dim(m("2.0"), m("1.5")))
        bare = sum((d.area.value for d in items), Decimal(0))
        assert shelf_pack(items).value >= bare

    def test_order_does_not_affect_the_result(self) -> None:
        """The formula must be fixed, so the same set always packs identically."""
        items = (Dim(m("6.0"), m("2.5")), Dim(m("4.0"), m("3.0")), Dim(m("2.0"), m("1.2")))
        assert shelf_pack(items) == shelf_pack(tuple(reversed(items)))


class TestDimensionFormula:
    def test_area_is_the_sum_of_three_components(self, dims, report) -> None:
        result = dims.resolve(
            (record(),),
            "Core Aseptic Processing",
            "Aseptic Liquid Filling",
            subject="R-01",
            report=report,
        )
        inputs = dict(result.trace.inputs)
        packed = Decimal(inputs["packed_footprint_m2"])
        circulation = Decimal(inputs["circulation_m2"])
        buffer_ = Decimal(inputs["process_buffer_m2"])
        assert Decimal(inputs["optimum_m2"]) == packed + circulation + buffer_

    def test_the_inflation_cap_is_respected(self, dims, cfg, report) -> None:
        cap = cfg.decimal("dimensions.max_inflation_multiple")
        result = dims.resolve(
            (record(),),
            "Core Aseptic Processing",
            "Aseptic Liquid Filling",
            subject="R-01",
            report=report,
        )
        assert result.dims.area.ratio_to(result.optimum) <= cap

    def test_the_packed_footprint_is_an_absolute_floor(self, dims, report) -> None:
        """Equipment that does not fit in its own room is not a rounding question."""
        result = dims.resolve(
            (record(equipment_category="Lyophilizer"),),
            "Core Aseptic Processing",
            "Lyophilization",
            subject="R-01",
            report=report,
        )
        assert result.dims.area.value >= result.footprint.value

    def test_a_matching_operation_gets_its_process_buffer(self, dims, report) -> None:
        with_buffer = dims.resolve(
            (record(),),
            "Core Aseptic Processing",
            "Aseptic Liquid Filling",
            subject="R-01",
            report=report,
        )
        without = dims.resolve(
            (record(),),
            "Core Aseptic Processing",
            "Wholly Unremarkable Step",
            subject="R-02",
            report=report,
        )
        assert Decimal(dict(with_buffer.trace.inputs)["process_buffer_m2"]) > 0
        assert Decimal(dict(without.trace.inputs)["process_buffer_m2"]) == 0
        assert with_buffer.dims.area.value > without.dims.area.value

    def test_a_room_with_no_equipment_falls_back_to_its_zone(self, dims, report) -> None:
        result = dims.resolve((), "Change Rooms", "Change Room", subject="R-01", report=report)
        assert result.confidence is Confidence.ASSUMED
        assert result.trace.rule_id == "dim.zone_default"

    def test_an_unknown_zone_is_an_error_not_a_guess(self, dims, report) -> None:
        with pytest.raises(DeriveError) as exc:
            dims.resolve((), "Atrium", "Loitering", subject="R-01", report=report)
        assert exc.value.code == "E-DRV-011"

    def test_dimensions_are_reproducible(self, dims, report) -> None:
        args = ((record(),), "Core Aseptic Processing", "Aseptic Liquid Filling")
        first = dims.resolve(*args, subject="R-01", report=report)
        second = dims.resolve(*args, subject="R-01", report=VocabularyReport())
        assert first.dims == second.dims

    def test_more_equipment_yields_a_larger_room(self, dims, report) -> None:
        one = dims.resolve(
            (record(),), "Core Aseptic Processing", "Filling", subject="R-01", report=report
        )
        two = dims.resolve(
            (record(), record(sid="EM-0002", equipment_category="Lyophilizer")),
            "Core Aseptic Processing",
            "Filling",
            subject="R-02",
            report=report,
        )
        assert two.dims.area.value > one.dims.area.value

    def test_every_dimension_carries_its_working(self, dims, report) -> None:
        """The trace is what `explain` prints; a bare number is not auditable."""
        result = dims.resolve(
            (record(),), "Core Aseptic Processing", "Filling", subject="R-01", report=report
        )
        inputs = dict(result.trace.inputs)
        for key in ("packed_footprint_m2", "circulation_m2", "process_buffer_m2", "optimum_m2"):
            assert key in inputs


class TestFootprintLookup:
    def test_a_known_category_resolves_from_the_table(self, dims) -> None:
        footprint, rule = dims.footprint_for(record(equipment_category="Lyophilizer"))
        assert rule == "footprint.equipment_category"
        assert footprint.length.value == Decimal("4.0")

    def test_lookup_ignores_case_and_punctuation(self, dims) -> None:
        a, _ = dims.footprint_for(record(equipment_category="Lyophilizer"))
        b, _ = dims.footprint_for(record(equipment_category="  LYOPHILIZER  "))
        assert a == b

    def test_an_unknown_category_uses_the_fallback_and_says_so(self, dims) -> None:
        """A silent fallback here would give a whole facility one room size."""
        _, rule = dims.footprint_for(record(equipment_category="Warp Core"))
        assert rule == "footprint.fallback"


class TestZoneAssignment:
    def test_operation_text_is_checked_before_stage(self, attrs, report) -> None:
        """A QC step shares its stage label with the production step it samples."""
        result = attrs.zone_for(
            "QC Release",
            "Finished Goods Storage",
            ZoneClass.UNCLASSIFIED_CNC,
            subject="R-01",
            report=report,
        )
        assert result.zone == "Quality Control"

    def test_stage_text_resolves_when_the_operation_does_not(self, attrs, report) -> None:
        result = attrs.zone_for(
            "Unremarkable Step",
            "Secondary Packaging",
            ZoneClass.UNCLASSIFIED_CNC,
            subject="R-01",
            report=report,
        )
        assert result.zone == "Secondary Packaging"

    def test_an_unrecognised_pair_defaults_by_scale_and_is_reported(self, attrs, report) -> None:
        result = attrs.zone_for(
            "Wholly Unknown", "Also Unknown", ZoneClass.GRADE_A, subject="R-07", report=report
        )
        assert result.trace.rule_id == "zone.default_by_scale"
        assert not result.trace.matched
        assert any(e.field == "zone" for e in report.open_items())

    def test_the_scale_default_rises_with_cleanliness(self, attrs, report) -> None:
        clean = attrs.zone_for("?", "?", ZoneClass.GRADE_A, subject="a", report=report).zone
        dirty = attrs.zone_for(
            "?", "?", ZoneClass.UNCLASSIFIED_CNC, subject="b", report=report
        ).zone
        assert clean != dirty


class TestPressure:
    def test_a_sourced_regime_cites_its_record(self, attrs, report) -> None:
        result = attrs.pressure_for((record(),), subject="R-01", report=report)
        assert result.regime is PressureRegime.STRONG_POSITIVE
        assert result.source_sid == "EM-0001"

    def test_an_explicit_not_applicable_is_a_sourced_answer(self, attrs, report) -> None:
        """N/A means someone decided, which is not the same as nobody writing anything."""
        result = attrs.pressure_for(
            (record(differential_pressure_raw="N/A"),), subject="R-01", report=report
        )
        assert result.regime is PressureRegime.AMBIENT_NA
        assert result.is_sourced

    def test_an_absent_regime_is_never_defaulted_to_ambient(self, attrs, report) -> None:
        """Ambient is a real requirement, not a placeholder for silence."""
        result = attrs.pressure_for(
            (record(differential_pressure_raw=None),), subject="R-01", report=report
        )
        assert result.regime is None
        assert not result.is_sourced
        assert result.trace.rule_id == "pressure.absent"

    def test_a_room_with_no_records_has_no_regime(self, attrs, report) -> None:
        assert attrs.pressure_for((), subject="R-01", report=report).regime is None


class TestIcons:
    def test_one_icon_per_item_not_per_category(self, attrs, report) -> None:
        """The count must equal the detail-block line count, so they can be read together."""
        records = (
            record(sid="EM-0001"),
            record(sid="EM-0002"),
            record(sid="EM-0003", equipment_category="Lyophilizer"),
        )
        icons = attrs.icons_for(records, subject="R-01", report=report)
        assert len(icons) == 3

    def test_icons_follow_source_id_order(self, attrs, report) -> None:
        records = (record(sid="EM-0003"), record(sid="EM-0001"), record(sid="EM-0002"))
        icons = attrs.icons_for(records, subject="R-01", report=report)
        assert [i.sid for i in icons] == ["EM-0001", "EM-0002", "EM-0003"]

    def test_each_icon_carries_a_recipe_and_colour(self, attrs, report) -> None:
        icon = attrs.icons_for((record(),), subject="R-01", report=report)[0]
        assert icon.recipe_id
        assert icon.colour.startswith("#")

    def test_an_unknown_category_still_gets_a_recipe(self, attrs, report) -> None:
        """A room with equipment must never render without a watermark."""
        icon = attrs.icons_for(
            (record(equipment_category="Warp Core"),), subject="R-01", report=report
        )[0]
        assert icon.recipe_id == "station"
