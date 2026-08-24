"""Step 3 -- the vendor list and the equipment-count formula.

The count is the output that matters: it decides how many machines a room holds,
which decides the room's size, which decides the whole layout. §8.6 publishes a
worked illustration, so the arithmetic is checked against numbers this
implementation did not produce.

The rest is about not fabricating. A context the cache cannot answer must leave
the sourced fields empty and say so, because a plausible-looking model name
nobody can trace is worse than a blank.
"""

from __future__ import annotations

import json
import math
from decimal import Decimal
from pathlib import Path

import pytest

from pharma_layout.config.loader import load_config
from pharma_layout.matrix.build import build, read_drugs
from pharma_layout.matrix.combine import combine
from pharma_layout.matrix.plantsource import read_plant
from pharma_layout.matrix.release import write_release
from pharma_layout.matrix.workbook import write_matrix
from pharma_layout.model.lineid import LINE_ID_HEADER
from pharma_layout.vendor.clusters import Cluster
from pharma_layout.vendor.filler import PROMPT, REQUIRED_FIELDS
from pharma_layout.vendor.vendors import (
    CHOICES,
    COLUMNS,
    DEFAULT_OEE,
    LOOKUP_FAILED,
    SPEC_COLUMNS,
    VendorCache,
    VendorModel,
    build_vendor_list,
    legacy_keys_in,
    missing_contexts,
    units_required,
    write_vendor_list,
)

_HOURS = 16
_DAYS = 300


def _model(
    rank: int,
    rate: int | None,
    *,
    limited: bool = True,
    unit: str = "vials",
    converted: int | None = None,
) -> VendorModel:
    return VendorModel(
        rank=rank,
        model=f"Model-{rank}",
        manufacturer=f"Maker-{rank}",
        cost_inr=1_000_000 * rank,
        market_rating=Decimal("4.5"),
        capacity_display=f"{rate} units/hr" if rate else "batch-sized",
        throughput_per_hour=None if rate is None else Decimal(rate),
        throughput_unit=unit,
        production_per_hour=None if converted is None else Decimal(converted),
        throughput_limited=limited,
    )


@pytest.fixture
def combined(drugs_list: Path, tmp_path: Path):
    return combine(write_matrix(build(read_drugs(drugs_list)), tmp_path / "em1.xlsx"))


#: Step 2's own rule inputs, reduced to what the plant tab needs.
_RULES = {"sip": {"cycle_equipment": []}, "em": {"grade_a_prefixes": []}}


@pytest.fixture
def source(tracked_matrix: Path, tmp_path: Path):
    """The plant register `missing_contexts` reads §6's clusters from."""
    em2 = write_release(combine(tracked_matrix), tmp_path / "em2.xlsx", rules=_RULES).path
    return read_plant(em2)


@pytest.fixture
def cache() -> VendorCache:
    """An empty cache -- the tests that need one care about the join, not the
    lookup, and an empty cache still writes every row §5 requires."""
    return VendorCache()


@pytest.fixture
def full_cache(combined) -> VendorCache:
    """A cache answering every key, so the plumbing can be exercised."""
    entries = {
        key: [_model(1, 2500), _model(2, 1800)] for key in legacy_keys_in(combined)
    }
    return VendorCache(entries=entries)


#: One resolved configuration for the whole module. §8's unit check reads the
#: declared production vocabulary from it, and a test that skipped it would be
#: testing a division this stage no longer performs.
CONFIG = load_config()


class TestTheUnitsMustMatch:
    """§8.5 -- demand and capacity have to be counted in the same thing.

    The demand is units of product a day. A rate in kilograms an hour, litres
    an hour or cases an hour is a rate for a different quantity, and dividing
    one by the other yields a number with no meaning that nonetheless looks
    exactly like a machine count. This is the common case, not the exotic one:
    of the frozen cache's rate-limited models, fourteen are litres, ten cases,
    six cartons and five kilograms.
    """

    @pytest.mark.parametrize("unit", ["kg", "liters", "L", "cases", "cartons"])
    def test_a_rate_in_another_quantity_is_flagged_not_divided(self, unit: str) -> None:
        sizing = units_required(Decimal(166_667), _model(1, 50, unit=unit), config=CONFIG)
        assert sizing.units == 0, "unresolved, never a count"
        assert sizing.unit_mismatch == unit
        assert sizing.effective_capacity is None

    @pytest.mark.parametrize("unit", ["vials", "units", "tablets"])
    def test_a_rate_in_the_demand_s_own_unit_is_sized(self, unit: str) -> None:
        sizing = units_required(Decimal(166_667), _model(1, 2500, unit=unit), config=CONFIG)
        assert sizing.units > 0
        assert not sizing.unit_mismatch

    def test_the_dryer_that_asked_for_261_machines(self) -> None:
        """The case this was found from. A fluid-bed dryer rated 50 kg/hr against
        166,667 units a day divides to 260.4 and buys 261 machines -- which is
        not a room, and is not a dryer problem either. It is the division being
        made across two different quantities."""
        naive = Decimal(166_667) / (Decimal(50) * Decimal(16) * Decimal("0.80"))
        assert math.ceil(naive) == 261, "the arithmetic that produced the report"
        sizing = units_required(Decimal(166_667), _model(1, 50, unit="kg"), config=CONFIG)
        assert sizing.units == 0

    @pytest.mark.parametrize("unit", ["kg", "liters", "cases", "cartons"])
    def test_a_supplied_conversion_makes_the_machine_sizeable(self, unit: str) -> None:
        """The point of asking for it. A dryer really is sold by the kilogram,
        and refusing to size it is honest but useless -- so the lookup is asked
        for the same machine's rate in the unit the demand is counted in, and
        where it answers, that is what the division uses."""
        sizing = units_required(
            Decimal(166_667), _model(1, 50, unit=unit, converted=3000), config=CONFIG
        )
        assert sizing.units == 5, "166,667 / (3000 x 16 x 0.80) = 4.34 -> 5"
        assert not sizing.unit_mismatch

    def test_the_nameplate_is_kept_beside_the_conversion(self) -> None:
        """Both, not one. A reader checking why a dryer was sized at five needs
        the 50 kg/hr it is sold as and the 3,000 units an hour that produced the
        five, or the figure cannot be argued with."""
        model = _model(1, 50, unit="kg", converted=3000)
        assert model.throughput_per_hour == Decimal(50)
        assert model.throughput_unit == "kg"
        assert model.production_per_hour == Decimal(3000)

    def test_a_conversion_of_zero_is_not_a_conversion(self) -> None:
        """Zero would divide to an infinite machine count if it reached the
        arithmetic. It means the same as absent: unresolved."""
        sizing = units_required(
            Decimal(166_667), _model(1, 50, unit="kg", converted=0), config=CONFIG
        )
        assert sizing.units == 0
        assert sizing.unit_mismatch == "kg"

    def test_a_conversion_is_ignored_where_the_nameplate_already_fits(self) -> None:
        """A machine rated in vials is sized on its vials. The conversion is a
        fallback for a mismatch, not a second opinion about a rate that was
        already comparable."""
        native = units_required(Decimal(166_667), _model(1, 2500), config=CONFIG)
        both = units_required(
            Decimal(166_667), _model(1, 2500, converted=99), config=CONFIG
        )
        assert native.units == both.units

    def test_a_mismatch_is_distinct_from_a_missing_rate(self) -> None:
        """Both are unresolved and the remedies differ: one needs the lookup
        answered, the other needs a conversion nobody has supplied."""
        missing = units_required(Decimal(100), _model(1, None, limited=True), config=CONFIG)
        mismatch = units_required(Decimal(100), _model(1, 50, unit="kg"), config=CONFIG)
        assert missing.units == mismatch.units == 0
        assert not missing.unit_mismatch
        assert mismatch.unit_mismatch == "kg"


class TestTheSizingFormula:
    def test_it_reproduces_the_published_worked_illustration(self) -> None:
        """§8.6: two drugs at 10,000,000 and 6,000,000 a year over 300 working
        days give 53,333 a day. A 2,500/hr model at 16 hours and 80% OEE needs
        two machines; an 1,800/hr model needs three."""
        demand = Decimal(10_000_000) / _DAYS + Decimal(6_000_000) / _DAYS
        assert round(demand) == 53333

        faster = units_required(
            demand, _model(1, 2500), config=CONFIG, oee=DEFAULT_OEE, operating_hours=_HOURS
        )
        slower = units_required(
            demand, _model(2, 1800), config=CONFIG, oee=DEFAULT_OEE, operating_hours=_HOURS
        )
        assert faster.effective_capacity == Decimal(32000)
        assert (faster.units, slower.units) == (2, 3)

    def test_the_two_choices_may_legitimately_differ(self) -> None:
        """§8: the counts are computed independently because the models run at
        different rates, so a pair disagreeing is correct, not a bug."""
        demand = Decimal(53333)
        assert units_required(demand, _model(1, 2500), config=CONFIG).units != units_required(
            demand, _model(2, 1800), config=CONFIG
        ).units

    def test_equipment_that_is_not_rate_limited_takes_one_unit(self) -> None:
        """Storage, a QC workflow, a sampling booth. Dividing a daily demand by
        a throughput it does not have would size it to nothing."""
        for demand in (Decimal(1), Decimal(10_000_000)):
            sizing = units_required(demand, _model(1, None, limited=False), config=CONFIG)
            assert sizing.units == 1
            assert not sizing.rate_limited

    def test_a_step_that_exists_always_buys_at_least_one_machine(self) -> None:
        assert units_required(Decimal("0.4"), _model(1, 2500), config=CONFIG).units == 1

    def test_a_rate_limited_model_with_no_rate_is_unresolved_not_one(self) -> None:
        """§8.5 -- a missing throughput is a flag, not a default. Silently
        writing 1 would understate the plant by however many machines it needs."""
        sizing = units_required(Decimal(53333), _model(1, None, limited=True), config=CONFIG)
        assert sizing.units == 0
        assert sizing.rate_limited

    def test_more_operating_hours_never_needs_more_machines(self) -> None:
        demand = Decimal(53333)
        counts = [
            units_required(demand, _model(1, 2500), config=CONFIG, operating_hours=hours).units
            for hours in (8, 16, 24)
        ]
        assert counts == sorted(counts, reverse=True)

    def test_a_lower_oee_never_needs_fewer_machines(self) -> None:
        """OEE derates nameplate to sustained output; derating harder can only
        need the same number of machines or more."""
        demand = Decimal(53333)
        strict = units_required(demand, _model(1, 2500), config=CONFIG, oee=Decimal("0.50")).units
        lenient = units_required(demand, _model(1, 2500), config=CONFIG, oee=Decimal("0.95")).units
        assert strict >= lenient


class TestTheCacheKey:
    """The pre-cluster key `build_vendor_list` still reads a `Combined` row
    by (`legacy_keys_in`/`vendors._legacy_key`). Its folding and its
    Option-sensitivity are what `cache_key`/`Context` used to be tested for
    here; both moved with the live path onto §6's Research Cluster, and are
    covered there now (`tests/test_vendor_clusters.py`). What is still this
    module's to test is `VendorCache` itself: that a key -- whichever shape
    it is -- round-trips through the JSON file a person edits by hand.
    """

    def test_a_cache_round_trips_through_json(self, tmp_path: Path) -> None:
        """The file is meant to be opened and corrected by hand, so it has to
        survive being read back."""
        cluster = Cluster(
            "Cat", "sterile", "steel; yes", "CIP",
            "positive", "power", "grade b", "fully automated",
        )
        payload = {
            cluster.key: {
                "source": "test",
                "models": [
                    {
                        "rank": 1,
                        "equipment_model_name": "M",
                        "manufacturer": "Mk",
                        "approx_cost_inr": 500000,
                        "market_rating": 4.2,
                        "rated_capacity_display": "2,500 units/hr",
                        "rated_throughput_per_hour": 2500,
                        "throughput_unit": "vials",
                        "throughput_limited": True,
                    }
                ],
            }
        }
        path = tmp_path / "cache.json"
        path.write_text(json.dumps(payload), encoding="utf-8")
        loaded = VendorCache.load(path).ranked(cluster.key, 1)
        assert loaded is not None
        assert (loaded.model, loaded.cost_inr) == ("M", 500000)
        assert loaded.throughput_per_hour == Decimal(2500)

    def test_an_absent_cache_file_is_empty_rather_than_an_error(self, tmp_path: Path) -> None:
        """A first run has no cache. That is the ordinary case, not a failure."""
        assert VendorCache.load(tmp_path / "nothing.json").entries == {}


class TestTheOutputShape:
    def test_two_records_per_combined_row(self, combined, full_cache) -> None:
        rows, _ = build_vendor_list(combined, full_cache, config=CONFIG)
        assert len(rows) == combined.groups * len(CHOICES)

    def test_every_source_row_has_both_a_choice_one_and_a_choice_two(
        self, combined, full_cache
    ) -> None:
        """§5 -- every combined-tab row yields both ranked choices, never one.
        A row here is a machine rather than a drug, so what identifies it is
        the matrix line it was copied from -- sequence number, option and
        operation -- and not a drug name the row no longer carries."""
        rows, _ = build_vendor_list(combined, full_cache, config=CONFIG)
        pairs: dict[tuple[str, str, str], set[int]] = {}
        for row in rows:
            key = (
                str(row["Sequence Number"]),
                str(row["Option"]),
                str(row["Manufacturing Process Name"]),
            )
            pairs.setdefault(key, set()).add(int(row["Choice"]))
        assert all(choices == set(CHOICES) for choices in pairs.values())

    def test_the_copied_fields_are_identical_across_a_pair(
        self, combined, full_cache
    ) -> None:
        """§5 -- the two records differ only in the sourced fields, the choice
        and the count. A copied field drifting between them would mean the pair
        no longer describes one decision."""
        rows, _ = build_vendor_list(combined, full_cache, config=CONFIG)
        copied = (
            "Sequence Number",
            "Option",
            "Manufacturing Process Name",
            "Equipment Category",
            "Equipment Function",
        )
        for first, second in zip(rows[::2], rows[1::2], strict=True):
            assert [first[c] for c in copied] == [second[c] for c in copied]

    def test_the_spec_columns_lead_in_order_and_extras_trail_them(self) -> None:
        """§4.3 fixes the order of the columns it names -- a to r, then Notes
        -- and says nothing about what may follow them. Those two facts cut
        two different ways.

        A column added past what §4.3 names is harmless: a reader who opens
        this file expecting Table 3 exactly finds every column it lists, in
        the order it lists them, and can simply stop reading before the ones
        it does not recognise. That is what lets this package carry the
        typed throughput fields below -- the cache answers rate-limited,
        rated throughput, its unit and the converted rate as typed values,
        and discarding them after Step 3 already paid for the lookup is how
        a weighing station's "0.01 mg readability" became a throughput, a
        skid rated in litres qualified on the word "vials" from the far end
        of its own sentence, and a palletizer's cases per hour was divided
        into a demand counted in vials -- three different wrong parses of a
        number this file could just have carried.

        A column moved *inside* the block §4.3 names is not harmless. It
        still opens, still looks like Table 3, and puts the wrong value under
        every header downstream of the move -- silently, because nothing
        about a reordered spreadsheet looks broken.
        """
        assert COLUMNS[: len(SPEC_COLUMNS)] == SPEC_COLUMNS
        assert len(COLUMNS) > len(SPEC_COLUMNS), "nothing is carried past what §4.3 fixes"
        assert COLUMNS[len(SPEC_COLUMNS) :] == (
            "Equipment Cost Range (INR)",
            "Cost Basis",
            "Rate Limited",
            "Rated Throughput (per hour)",
            "Throughput Unit",
            "Production Units (per hour)",
            LINE_ID_HEADER,
        )

    def test_rate_limited_says_yes_no_or_nothing_at_all(self, combined) -> None:
        """Three states, not two. A blank read as "No" would silently exempt an
        unanswered context from the sizing formula -- the opposite of what an
        unanswered context should do."""
        rows, _ = build_vendor_list(combined, VendorCache(), config=CONFIG)
        assert {row["Rate Limited"] for row in rows} == {""}

    def test_an_unlooked_up_context_states_no_rate_rather_than_zero(
        self, combined
    ) -> None:
        """A machine with no cached model is not a machine that makes nothing an
        hour, and a consumer dividing a day's demand by zero finds that out the
        hard way."""
        rows, _ = build_vendor_list(combined, VendorCache(), config=CONFIG)
        assert {row["Rated Throughput (per hour)"] for row in rows} == {""}
        assert {row["Throughput Unit"] for row in rows} == {""}


class TestNothingIsFabricated:
    def test_an_empty_cache_answers_nothing_for_every_key(self, combined) -> None:
        rows, _flags = build_vendor_list(combined, VendorCache(), config=CONFIG)
        assert rows
        assert all(row["Equipment Model Name"] == "" for row in rows)

    def test_an_unanswered_row_leaves_the_sourced_fields_blank_and_says_so(
        self, combined
    ) -> None:
        """§7.5 -- write the calculated fields, leave the sourced ones empty,
        put a marker in Notes. Nothing silently fabricated."""
        rows, flags = build_vendor_list(combined, VendorCache(), config=CONFIG)
        assert rows
        assert all(row["Equipment Model Name"] == "" for row in rows)
        assert all(row["Notes"] == LOOKUP_FAILED for row in rows)
        assert any(LOOKUP_FAILED in flag for flag in flags)

    def test_a_half_filled_cache_answers_what_it_can(self, combined) -> None:
        keys = legacy_keys_in(combined)
        partial = VendorCache(entries={keys[0]: [_model(1, 2500), _model(2, 1800)]})
        rows, flags = build_vendor_list(combined, partial, config=CONFIG)
        answered = [row for row in rows if row["Equipment Model Name"]]
        assert len(answered) == len(CHOICES)
        assert len(flags) >= (len(keys) - 1) * len(CHOICES)


class TestDeterminism:
    def test_two_builds_from_one_cache_agree(self, combined, full_cache) -> None:
        first, _ = build_vendor_list(combined, full_cache, config=CONFIG)
        second, _ = build_vendor_list(combined, full_cache, config=CONFIG)
        assert first == second

    def test_two_writes_are_byte_identical(
        self, combined, full_cache, tmp_path: Path
    ) -> None:
        rows, _ = build_vendor_list(combined, full_cache, config=CONFIG)
        a = write_vendor_list(rows, tmp_path / "a.xlsx")
        b = write_vendor_list(rows, tmp_path / "b.xlsx")
        assert a.read_bytes() == b.read_bytes()

    def test_the_run_parameters_actually_move_the_answer(
        self, combined, full_cache
    ) -> None:
        """If they did not, recording them in the output would be theatre."""
        base, _ = build_vendor_list(combined, full_cache, config=CONFIG, operating_hours=8)
        wide, _ = build_vendor_list(combined, full_cache, config=CONFIG, operating_hours=24)
        assert [row["Number of Equipment Required"] for row in base] != [
            row["Number of Equipment Required"] for row in wide
        ]


class TestTheLineIdReachesTheVendorList:
    def test_both_choices_of_a_line_carry_that_line_s_id(
        self, combined, cache
    ) -> None:
        """Copied verbatim in section 4.3's sense. The two choices price one
        machine, so they name one line.

        The expected side goes through the writer's own cell rule -- a `None`
        is the empty string and never the word "None". Comparing against the
        raw cell asserted the copy *and* that the cell needed no handling, so a
        blank or padded identity would have failed here as a copying fault,
        which it would not be.
        """
        at = {name: position for position, name in enumerate(combined.columns)}
        rows, _flags = build_vendor_list(combined, cache, config=CONFIG)
        assert len(rows) == 2 * len(combined.combined_rows)
        for position, source in enumerate(combined.combined_rows):
            stated = source[at[LINE_ID_HEADER]]
            expected = "" if stated is None else str(stated).strip()
            assert expected, "the combined line states no identity to copy"
            for offset in (0, 1):
                assert rows[2 * position + offset][LINE_ID_HEADER] == expected

    def test_the_column_is_hidden_in_the_written_file(
        self, combined, cache, tmp_path: Path
    ) -> None:
        from openpyxl import load_workbook  # noqa: PLC0415

        rows, _flags = build_vendor_list(combined, cache, config=CONFIG)
        path = write_vendor_list(rows, tmp_path / "vendors.xlsx")
        book = load_workbook(path)
        sheet = book["Vendor List"]
        headers = [str(c.value) for c in sheet[1]]
        letter = chr(ord("A") + headers.index(LINE_ID_HEADER))
        assert sheet.column_dimensions[letter].hidden is True
        book.close()

    def test_the_nineteen_specified_columns_come_first_and_unchanged(self) -> None:
        """Section 4.3 fixes a to r then Notes. Everything this package adds
        sits past them, so a file conforming to Table 3 exactly still reads."""
        assert len(SPEC_COLUMNS) == 19
        assert COLUMNS[:19] == SPEC_COLUMNS
        assert SPEC_COLUMNS[0] == "Sequence Number"
        assert SPEC_COLUMNS[-1] == "Notes"


class TestWhatACostIsAndIsNot:
    """A price in this package is an estimate, and has to look like one.

    Nothing published states the purchase price of pharmaceutical capital
    equipment -- it is quoted, configured and negotiated -- so the lookup is
    asked for a professional estimate and returns one. The dimensions already
    carry `Dimension Source` saying whether they were read off a datasheet or
    inferred; the cost carried nothing, so a round-number guess was displayed
    with exactly the authority of a measured fact.
    """

    def test_a_model_records_where_its_cost_came_from(self) -> None:
        model = VendorModel.from_json({
            "rank": 1, "equipment_model_name": "X", "manufacturer": "Y",
            "approx_cost_inr": 20_000_000, "market_rating": 4.0,
            "rated_capacity_display": "1000 L", "throughput_limited": False,
            "cost_basis": "professional estimate",
        })
        assert model.cost_basis == "professional estimate"

    def test_a_model_records_the_range_around_that_estimate(self) -> None:
        """§15 of the Step 3 script names the column "Indicative Equipment Cost
        INR / Range". A point value implies a precision an estimate does not
        have; the range is what an estimate honestly is."""
        model = VendorModel.from_json({
            "rank": 1, "equipment_model_name": "X", "manufacturer": "Y",
            "approx_cost_inr": 20_000_000, "market_rating": 4.0,
            "rated_capacity_display": "1000 L", "throughput_limited": False,
            "cost_low_inr": 16_000_000, "cost_high_inr": 26_000_000,
        })
        assert (model.cost_low_inr, model.cost_high_inr) == (16_000_000, 26_000_000)

    def test_a_cache_written_before_these_fields_still_loads(self) -> None:
        """The tracked cache holds 94 expensively-bought contexts and knows
        nothing of these fields. Requiring them would invalidate it."""
        model = VendorModel.from_json({
            "rank": 1, "equipment_model_name": "X", "manufacturer": "Y",
            "approx_cost_inr": 20_000_000, "market_rating": 4.0,
            "rated_capacity_display": "1000 L", "throughput_limited": False,
        })
        assert model.cost_basis == "unstated"
        assert (model.cost_low_inr, model.cost_high_inr) == (None, None)

    def test_the_point_estimate_survives_for_the_cost_model(self) -> None:
        """Module 12's equipment line and the options report both sum
        `cost_inr`. The range is added beside it, never in place of it."""
        model = VendorModel.from_json({
            "rank": 1, "equipment_model_name": "X", "manufacturer": "Y",
            "approx_cost_inr": 20_000_000, "market_rating": 4.0,
            "rated_capacity_display": "1000 L", "throughput_limited": False,
            "cost_low_inr": 16_000_000, "cost_high_inr": 26_000_000,
        })
        assert model.cost_inr == 20_000_000

    def test_the_vendor_list_states_the_range_and_the_basis(self) -> None:
        assert "Cost Basis" in COLUMNS
        assert "Equipment Cost Range (INR)" in COLUMNS
        assert "Equipment Cost (INR)" in COLUMNS

    def test_the_lookup_is_asked_for_both(self) -> None:
        """A column the prompt never asks for is a column that is always blank."""
        assert "cost_basis" in REQUIRED_FIELDS
        assert "cost_low_inr" in REQUIRED_FIELDS
        assert "cost_high_inr" in REQUIRED_FIELDS
        assert "quotation" in PROMPT


class TestACarriedCandidateIsNotAnAnswer:
    """Stage C5's migration copies a pre-C5 entry forward as a *candidate*: it
    forces `supports_automation` to `unknown` and stamps `automation_stated:
    False`, so §9's gate reports HARD_GATE_UNRESOLVED and the row is withheld
    rather than passing on a verdict nobody gave.

    Its plan said `--fill` would then "top up only what is flagged". It did not:
    the flag was written and nothing read it, so `missing_contexts` -- which
    asks only whether a rank exists -- reported every carried cluster as
    answered. The consequence was that a migrated cache could never be topped
    up, only replaced wholesale with `--refresh`, and the sheet stayed at
    nothing released.
    """

    def _cluster_key(self, source):
        from pharma_layout.vendor.clusters import clusters_in  # noqa: PLC0415

        return next(iter(clusters_in(source)))

    def _cache(self, key: str, *, stated: bool):
        from pharma_layout.vendor.model import VendorCache, VendorModel  # noqa: PLC0415

        raw: dict[str, object] = {
            "rank": 1,
            "equipment_model_name": "M-1",
            "manufacturer": "Maker",
            "approx_cost_inr": 1_000_000,
            "cost_basis": "professional estimate",
            "market_rating": 4.0,
            "rated_capacity_display": "500 vials/hour",
            "throughput_limited": False,
            "automation_stated": stated,
        }
        return VendorCache(
            entries={key: [VendorModel.from_json({**raw, "rank": n}) for n in (1, 2)]}
        )

    def test_a_cluster_answered_against_the_automation_demand_is_not_missing(
        self, source
    ) -> None:
        key = self._cluster_key(source)
        missing = {c.key for c in missing_contexts(source, self._cache(key, stated=True))}
        assert key not in missing

    def test_a_carried_candidate_is_missing(self, source) -> None:
        """The flag's whole purpose. Without this the entry looks answered, and
        the one field that makes it unusable is the one nothing re-asks."""
        key = self._cluster_key(source)
        missing = {c.key for c in missing_contexts(source, self._cache(key, stated=False))}
        assert key in missing

    def test_a_fill_clears_the_flag_so_it_converges(self) -> None:
        """A flag nothing sets is a cluster that is missing for ever. `_entry`
        stamps it, because since Stage C5 the prompt does state the automation
        architecture the answer was judged against."""
        from pharma_layout.vendor.clusters import Cluster  # noqa: PLC0415
        from pharma_layout.vendor.filler import _entry  # noqa: PLC0415

        cluster = Cluster(
            category="filler",
            sterile="yes",
            contact="ss316l",
            cleaning="cip",
            containment="none",
            utilities="power",
            cleanroom="grade a",
            automation="fully automated",
        )
        entry = _entry(cluster, [{"rank": 1}], "cli")
        assert all(model["automation_stated"] is True for model in entry["models"])

    def test_the_entry_records_the_automation_it_was_asked_against(self) -> None:
        """`asked` is what the entry says the question was. It listed seven axes
        and the prompt has stated eight since Stage C5, so a reader comparing
        the two could not see which automation tier the answer belongs to."""
        from pharma_layout.vendor.clusters import Cluster  # noqa: PLC0415
        from pharma_layout.vendor.filler import _entry  # noqa: PLC0415

        cluster = Cluster(
            category="filler",
            sterile="yes",
            contact="ss316l",
            cleaning="cip",
            containment="none",
            utilities="power",
            cleanroom="grade a",
            automation="fully automated",
        )
        assert _entry(cluster, [{"rank": 1}], "cli")["asked"]["automation"] == (
            "fully automated"
        )

    def test_a_fill_leaves_nothing_missing(self, source, tmp_path: Path) -> None:
        """The invariant the two tests above exist to protect, and the one that
        actually broke: `fill_cache` decided reuse from "does the entry have
        models" while `missing_contexts` decided missing from the flag, so a
        fill reported eighty-four clusters missing and then reused all
        eighty-four. The report and the behaviour described different runs.

        A stub transport, because what is measured is the plumbing: a fill that
        answers every cluster must leave `missing_contexts` empty, or a second
        `--fill` does the same work again for ever.
        """
        from pharma_layout.vendor.clusters import cluster_of, clusters_in  # noqa: PLC0415
        from pharma_layout.vendor.filler import fill_cache  # noqa: PLC0415

        gates = (
            "supports_moc", "supports_cleaning", "supports_sterilisation",
            "supports_barrier", "supports_containment", "supports_utilities",
            "supports_environment", "supports_qualification", "supports_data_integrity",
            "supports_automation", "supports_function", "supports_oem_capability",
        )
        reply = json.dumps([
            {
                "rank": rank,
                "equipment_model_name": f"STUB-{rank}",
                "manufacturer": f"Stub Co {rank}",
                "approx_cost_inr": 1_000_000 * rank,
                "cost_basis": "professional estimate",
                "cost_low_inr": None,
                "cost_high_inr": None,
                "price_source_url": None,
                "market_rating": 4.0,
                "rated_capacity_display": "1200 units/hour",
                "rated_throughput_per_hour": 1200,
                "throughput_unit": "units",
                "production_units_per_hour": 1200,
                "throughput_limited": True,
                "length_m": 2.4, "width_m": 1.6, "height_m": 2.1,
                "dimension_source": "manufacturer datasheet",
                "source_model_reference": f"STUB-{rank}",
                "service_clearance": "1.0 m all sides",
                "evidence_level": "E1",
                "source_url": f"https://stub.invalid/{rank}",
                "source_title": "Stub datasheet",
                "model_availability": "current",
                **dict.fromkeys(gates, "supported"),
            }
            for rank in (1, 2)
        ])

        cache_path = tmp_path / "cache.json"
        clusters = [cluster_of(members[0]) for members in clusters_in(source).values()]
        assert missing_contexts(source, VendorCache()), "an empty cache must have work"

        report = fill_cache(clusters, cache_path, lambda _prompt: reply, model_name="stub")
        assert report.failed == [], report.failed
        assert report.filled == len(clusters)
        assert missing_contexts(source, VendorCache.load(cache_path)) == []

    def test_a_second_fill_asks_nothing(self, source, tmp_path: Path) -> None:
        """The other half. A flag a fill sets but never satisfies would make
        every run re-ask everything, which is the cost §6's caching exists to
        avoid."""
        from pharma_layout.vendor.clusters import cluster_of, clusters_in  # noqa: PLC0415
        from pharma_layout.vendor.filler import fill_cache  # noqa: PLC0415

        asked: list[str] = []

        def once(prompt: str) -> str:
            asked.append(prompt)
            return json.dumps([
                {
                    "rank": rank, "equipment_model_name": f"S-{rank}",
                    "manufacturer": "Stub", "approx_cost_inr": 1_000,
                    "cost_basis": "professional estimate",
                    "cost_low_inr": None, "cost_high_inr": None,
                    "price_source_url": None, "market_rating": 4.0,
                    "rated_capacity_display": "x", "rated_throughput_per_hour": None,
                    "throughput_unit": None, "production_units_per_hour": None,
                    "throughput_limited": False, "length_m": None, "width_m": None,
                    "height_m": None, "dimension_source": "unavailable",
                    "source_model_reference": "", "service_clearance": "",
                    "evidence_level": "E5", "source_url": None, "source_title": None,
                    "model_availability": "current",
                    **dict.fromkeys(
                        (
                            "supports_moc", "supports_cleaning", "supports_sterilisation",
                            "supports_barrier", "supports_containment",
                            "supports_utilities", "supports_environment",
                            "supports_qualification", "supports_data_integrity",
                            "supports_automation", "supports_function",
                            "supports_oem_capability",
                        ),
                        "unknown",
                    ),
                }
                for rank in (1, 2)
            ])

        cache_path = tmp_path / "cache.json"
        clusters = [cluster_of(members[0]) for members in clusters_in(source).values()]
        fill_cache(clusters, cache_path, once, model_name="stub")
        first = len(asked)
        assert first == len(clusters)

        fill_cache(clusters, cache_path, once, model_name="stub")
        assert len(asked) == first, "a second fill re-asked answered clusters"
