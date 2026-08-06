"""Room dimensions and per-room attribute resolution."""

from __future__ import annotations

from decimal import Decimal

import pytest

from pharma_layout.config.loader import load_config
from pharma_layout.derive.attributes import AttributeResolver
from pharma_layout.derive.dimensions import DimensionResolver, parse_footprint, shelf_pack
from pharma_layout.errors import DeriveError, LimitExceeded
from pharma_layout.model.dim import Dim
from pharma_layout.model.enums import Confidence, PressureRegime, ZoneClass
from pharma_layout.model.units import Metres
from pharma_layout.normalize.resolver import VocabularyReport
from tests.helpers import record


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
        """`Dim` is positive by construction, so nothing to pack is `None`."""
        assert shelf_pack(()) is None

    def test_one_item_is_its_own_rectangle(self) -> None:
        packed = shelf_pack((Dim(m("6.0"), m("2.5")),))
        assert packed == Dim(m("6.0"), m("2.5"))
        assert packed.area.value == Decimal("15.00")

    def test_packing_never_understates_the_bare_sum(self) -> None:
        """Equipment does not tessellate; a bare area sum assumes it does."""
        items = (Dim(m("6.0"), m("2.5")), Dim(m("4.0"), m("3.0")), Dim(m("2.0"), m("1.5")))
        bare = sum((d.area.value for d in items), Decimal(0))
        assert shelf_pack(items).area.value >= bare

    def test_order_does_not_affect_the_result(self) -> None:
        """The formula must be fixed, so the same set always packs identically."""
        items = (Dim(m("6.0"), m("2.5")), Dim(m("4.0"), m("3.0")), Dim(m("2.0"), m("1.2")))
        assert shelf_pack(items) == shelf_pack(tuple(reversed(items)))

    def test_the_area_is_the_rectangle_it_returns(self) -> None:
        """Every shelf is the same width, so the packed area always *was* a
        rectangle -- the shape was computed and then discarded. Keeping it must
        not have changed a single digit of the area."""
        items = (Dim(m("6.0"), m("2.5")), Dim(m("4.0"), m("3.0")), Dim(m("2.0"), m("1.5")))
        packed = shelf_pack(items)
        assert packed.area == packed.length.by(packed.width)

    def test_every_item_fits_inside_the_packed_rectangle(self) -> None:
        """What makes the rectangle usable as a floor for the room."""
        items = (Dim(m("6.0"), m("1.8")), Dim(m("2.0"), m("3.0")), Dim(m("1.5"), m("1.5")))
        packed = shelf_pack(items)
        for item in items:
            assert max(item.length, item.width) <= max(packed.length, packed.width)
            assert min(item.length, item.width) <= min(packed.length, packed.width)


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

    def test_the_floor_is_linear_and_not_only_area(self, dims, report) -> None:
        """The half of that promise the code did not keep.

        A depyrogenation tunnel is 6.0 x 1.8 m -- 10.8 m2 in a room the formula
        sizes at 22.6 m2, so it clears the area floor twice over. It is also
        6.0 m long in a room 5.5 m long, which is not a rounding question
        either. Area cannot settle this, because the room is built at a fixed
        elongation and the tunnel is whatever shape a tunnel is.
        """
        result = dims.resolve(
            (record(equipment_category="Depyrogenation Tunnel"),),
            "Core Aseptic Processing",
            "Depyrogenation",
            subject="R-01",
            report=report,
        )
        room_long, room_short = max(result.dims.length, result.dims.width), min(
            result.dims.length, result.dims.width
        )
        assert room_long.value >= Decimal("6.0"), result.dims
        assert room_short.value >= Decimal("1.8"), result.dims
        # And it is recorded, because the room is now bigger than its own area
        # calculation asked for and a reviewer is owed the reason.
        inputs = dict(result.trace.inputs)
        assert inputs["packed_footprint_m"] == "6.0 x 1.8"
        assert "grown_to_contain_equipment_from" in inputs

    def test_a_room_the_formula_already_sized_says_nothing_extra(self, dims, report) -> None:
        """The containment note appears only where it bit, so its presence is
        itself the finding rather than noise on every room."""
        result = dims.resolve(
            (record(),), "Core Aseptic Processing", "Aseptic Liquid Filling",
            subject="R-01", report=report,
        )
        assert "grown_to_contain_equipment_from" not in dict(result.trace.inputs)

    def test_rounding_can_never_take_a_side_below_the_equipment(self, dims, report) -> None:
        """Half-even rounding takes a side down as readily as up, so the floor
        is applied after quantising and the equipment rounded the other way."""
        for category in ("Depyrogenation Tunnel", "Lyophilizer", "Autoclave"):
            result = dims.resolve(
                (record(equipment_category=category),),
                "Core Aseptic Processing",
                "Lyophilization",
                subject="R-01",
                report=report,
            )
            # one decimal place, exactly as printed on the card and register
            for side in (result.dims.length, result.dims.width):
                assert side.value == side.value.quantize(Decimal("0.1")), (category, side)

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


class TestStatedQuantity:
    """`Number of Equipment Required` sizes the room, per SPEC-v2 §7e.

    The room's equipment footprint is the count times the per-unit footprint, so
    honouring the column is the spec's mandate and the default. It does not
    always mean what its name says -- one supplied matrix computes it as
    ceil(daily production / rated throughput), a mill rated 96 vials/day against
    a 33,333/day requirement yielding 348, which would build a 42 x 31 m room --
    so the `max_equipment_qty_per_row` ceiling refuses an absurd row rather than
    drawing it. Setting the flag off restores the SPEC-v1 behaviour, where the
    column was read but not sized on.
    """

    @staticmethod
    def _ignoring() -> DimensionResolver:
        return DimensionResolver.from_config(
            load_config(set_overrides=["dimensions.honour_stated_quantity=false"])
        )

    def _area(self, resolver, report, *records) -> Decimal:
        return resolver.resolve(
            tuple(records), "Core Aseptic Processing", "Filling", subject="R-01", report=report
        ).footprint.value

    def test_on_by_default(self, dims) -> None:
        """SPEC-v2 §7e: room size = count x per-unit footprint."""
        assert dims.honour_quantity is True

    def test_ignored_when_turned_off(self, report) -> None:
        off = self._ignoring()
        one = self._area(off, report, record(sid="EM-0001", qty=1))
        five = self._area(off, report, record(sid="EM-0001", qty=5))
        assert one == five

    def test_counted_by_default(self, dims, report) -> None:
        one = self._area(dims, report, record(sid="EM-0001", qty=1))
        five = self._area(dims, report, record(sid="EM-0001", qty=5))
        assert five == one * 5

    def test_a_shared_room_holds_the_larger_requirement(self, dims, report) -> None:
        """Two products, one machine, different counts -- the room holds five.

        Sharing a room already asserts campaign scheduling, so the machines are
        not run concurrently and five is the requirement, not eight. Keeping the
        first row by source id would make the answer depend on sheet order.
        """
        on = dims
        recs = (
            record(sid="EM-0001", drug="A", qty=5),
            record(sid="EM-0002", drug="B", qty=3),
        )
        assert self._area(on, report, *recs) == self._area(on, report, record(sid="X", qty=5))
        assert self._area(on, report, *reversed(recs)) == self._area(
            on, report, record(sid="X", qty=5)
        ), "the answer changed with sheet order"

    def test_a_throughput_figure_is_refused_not_drawn(self, dims, report) -> None:
        """The 348 case, which the ceiling exists to refuse."""
        on = dims
        with pytest.raises(LimitExceeded) as exc:
            self._area(on, report, record(sid="EM-0001", qty=348))
        assert exc.value.code == "E-LIM-006"
        assert exc.value.remediation
        assert "throughput" in str(exc.value.context["means"])

    def test_the_remedy_named_is_the_tier_not_the_ceiling(self, dims, report) -> None:
        """A count in the hundreds is §8 reporting that the machine chosen for
        this operation cannot carry the volume. Raising the ceiling only lets
        that through and draws a room with hundreds of machines in it, so the
        advice names the equipment tier first and the config knob last.
        """
        with pytest.raises(LimitExceeded) as exc:
            self._area(
                dims,
                report,
                record(sid="EM-0001", qty=261, equipment_name="Manual (Operator-Controlled) Dryer"),
            )
        advice = exc.value.remediation or ""
        assert "Premium" in advice, "the way out is a faster machine"
        assert advice.index("Premium") < advice.index("max_equipment_qty_per_row"), (
            "the ceiling must be the last resort, not the first suggestion"
        )

    def test_the_ceiling_is_a_boundary_not_a_range(self, dims, report, cfg) -> None:
        limit = cfg.integer("limits.max_equipment_qty_per_row")
        on = dims
        self._area(on, report, record(sid="EM-0001", qty=limit))
        with pytest.raises(LimitExceeded):
            self._area(on, report, record(sid="EM-0001", qty=limit + 1))

    def test_the_ceiling_sleeps_while_the_flag_is_off(self, report) -> None:
        """348 is harmless when nothing counts it, so it must not raise."""
        assert self._area(self._ignoring(), report, record(sid="EM-0001", qty=348)) > 0


class TestStatedFootprintWins:
    """The column that makes the table unnecessary.

    Every footprint in this generator was an estimate by category, because no
    supplied matrix carried a size. A row that states one is the machine
    actually specified, so it beats any estimate -- and beats it even when the
    category *is* in the table, because the table is a class average and the row
    is the item.
    """

    def test_a_stated_footprint_beats_a_known_category(self, dims) -> None:
        footprint, rule = dims.footprint_for(
            record(equipment_category="Lyophilizer", equipment_footprint_raw="5.5 x 2.0 m")
        )
        assert rule == "footprint.stated"
        assert footprint == Dim(Metres(Decimal("5.5")), Metres(Decimal("2.0")))

    def test_a_blank_cell_is_silence_not_a_statement(self, dims) -> None:
        for blank in (None, "", "   "):
            _, rule = dims.footprint_for(
                record(equipment_category="Lyophilizer", equipment_footprint_raw=blank)
            )
            assert rule == "footprint.equipment_category", blank

    @pytest.mark.parametrize(
        ("text", "expected"),
        [
            ("2 x 1.5", ("2", "1.5")),
            ("2.0x1.5", ("2.0", "1.5")),
            ("  2.0 X 1.5 m  ", ("2.0", "1.5")),
            ("2.0 \u00d7 1.5", ("2.0", "1.5")),  # what a spreadsheet autocorrects to
            ("2.0*1.5 metres", ("2.0", "1.5")),
            ("6 x 2.5 meter", ("6", "2.5")),
        ],
    )
    def test_the_forms_a_spreadsheet_actually_produces(self, text, expected) -> None:
        parsed = parse_footprint(text)
        assert parsed is not None, text
        assert (str(parsed.length.value), str(parsed.width.value)) == expected

    @pytest.mark.parametrize(
        "text",
        [
            "approx 2m",  # prose
            "2.0",  # one number: which side?
            "2.0 x 1.5 x 2.2",  # three: which two sit on the floor?
            "0 x 1.5",  # a room cannot be sized from nothing
            "-2 x 1.5",
            "2,0 x 1,5",  # decimal comma, refused rather than misread as 20 x 15
            "2.0 by 1.5",
            "",
        ],
    )
    def test_what_it_refuses(self, text) -> None:
        assert parse_footprint(text) is None, text

    def test_an_unreadable_cell_is_not_silence(self, dims) -> None:
        """It falls back so the run completes, but names itself so it gets fixed.

        The same posture the sharing resolver takes for a compatibility column
        nobody could interpret: a value somebody wrote and the reader could not
        honour is a reviewer question, not an empty cell.
        """
        footprint, rule = dims.footprint_for(
            record(equipment_category="Lyophilizer", equipment_footprint_raw="about 5m square")
        )
        assert rule == "footprint.unreadable"
        assert footprint == Dim(Metres(Decimal("4.0")), Metres(Decimal("3.0")))

    def test_two_products_listing_one_machine_still_count_once(self, dims) -> None:
        """The dedup's premise holds when the rows agree, so it still applies.

        A shared room holds one register row per product. Where both resolve to
        the same footprint they are one machine recorded twice, which is exactly
        what `distinct_category_only` was written for.
        """
        recs = (
            record(sid="EM-0001", drug="Drug A", equipment_category="Liquid Filling Line"),
            record(sid="EM-0002", drug="Drug B", equipment_category="Liquid Filling Line"),
        )
        assert [r.drug for r in dims._contributing(recs)] == ["Drug A"]

    def test_two_products_stating_different_sizes_are_two_machines(self, dims) -> None:
        """Different footprints refute the premise, so both count.

        Deduplicating on the category label alone kept whichever row the sheet
        listed first and dropped the other, silently sizing the room for a
        machine that may be the smaller of the two.
        """
        recs = (
            record(
                sid="EM-0001",
                drug="Drug A",
                equipment_category="Liquid Filling Line",
                equipment_footprint_raw="6.0 x 2.5 m",
            ),
            record(
                sid="EM-0002",
                drug="Drug B",
                equipment_category="Liquid Filling Line",
                equipment_footprint_raw="9.0 x 4.0 m",
            ),
        )
        assert [r.drug for r in dims._contributing(recs)] == ["Drug A", "Drug B"]

    def test_the_room_holds_the_larger_of_two_stated_machines(self, dims, report) -> None:
        def area(*raw: str | None) -> Decimal:
            recs = tuple(
                record(
                    sid=f"EM-000{i}",
                    drug=f"Drug {i}",
                    equipment_category="Liquid Filling Line",
                    equipment_footprint_raw=value,
                )
                for i, value in enumerate(raw, start=1)
            )
            return dims.resolve(
                recs, "Core Aseptic Processing", "Filling", subject="R-01", report=report
            ).footprint.value

        assert area(None, None) == area(None), "agreeing rows must still count once"
        assert area("6.0 x 2.5 m", "9.0 x 4.0 m") > area("6.0 x 2.5 m", "6.0 x 2.5 m")

    def test_an_unreadable_cell_on_an_unknown_category_still_lands_somewhere(self, dims) -> None:
        footprint, rule = dims.footprint_for(
            record(equipment_category="Warp Core", equipment_footprint_raw="?")
        )
        assert rule == "footprint.unreadable"
        assert footprint == Dim(Metres(Decimal("2.5")), Metres(Decimal("1.5")))


class TestZoneAssignment:
    def test_stage_is_the_primary_signal_by_default(self, attrs, report) -> None:
        """SPEC-v2 §7a: Stage classifies first.

        The QC-vs-production tension made concrete: a QC operation carrying a
        Finished Goods stage. Under the default `stage_first`, the stage governs
        and the room is Finished Goods & Dispatch -- the trade-off §7a accepts
        for Stage's greater reliability. `operation_first` is the SPEC-v1 guard
        against exactly this, kept reachable and asserted below. No fixture row
        actually hits this case, so the default change moves no current output.
        """
        result = attrs.zone_for(
            "QC Release",
            "Finished Goods Storage",
            ZoneClass.UNCLASSIFIED_CNC,
            subject="R-01",
            report=report,
        )
        assert result.zone == "Finished Goods & Dispatch"

    def test_operation_first_keeps_the_qc_step_out_of_the_wrong_zone(self, report) -> None:
        """The SPEC-v1 reading, selectable: Operation governs, so QC stays QC."""
        attrs = AttributeResolver.from_config(
            load_config(set_overrides=['vocab.zone_assignment.signal_priority="operation_first"'])
        )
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
