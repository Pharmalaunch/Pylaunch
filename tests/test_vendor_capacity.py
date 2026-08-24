"""Step 3 §10 -- capacity, quantity and unit reconciliation.

The failure this guards is the fabricated conversion. §10: "Do not convert
incomparable units by guess. If the conversion cannot be proven, flag
CAPACITY_UNIT_UNRESOLVED and do not claim final quantity." A count derived from
dividing vials by kilograms looks exactly like a count that means something.
"""

from __future__ import annotations

from dataclasses import replace
from decimal import Decimal
from pathlib import Path

import pytest

from pharma_layout.config.loader import load_config
from pharma_layout.matrix.combine import combine
from pharma_layout.matrix.plantsource import read_plant
from pharma_layout.matrix.release import write_release
from pharma_layout.vendor.capacity import (
    BASES,
    CAPACITY_MARGIN_LOW,
    CAPACITY_UNIT_UNRESOLVED,
    capacity_report,
)
from pharma_layout.vendor.model import Sizing, VendorModel

_RULES = {"sip": {"cycle_equipment": []}, "em": {"grade_a_prefixes": []}}


@pytest.fixture
def source(tracked_matrix: Path, tmp_path: Path):
    em2 = write_release(combine(tracked_matrix), tmp_path / "em2.xlsx", rules=_RULES).path
    return read_plant(em2)


@pytest.fixture
def sterile(source):
    """A requirement that demands every product gate §9 names.

    Mirrors `tests/test_vendor_gates.py`'s fixture of the same name -- built
    from a real `PlantSource` rather than a hand-constructed `Requirement`,
    which the brief for this task forbids.
    """
    return replace(
        source.requirements[0],
        contact_product="Yes",
        cip="Yes",
        sip="Yes",
        grade="Grade A (local zone) with Grade B background",
    )


def _model(**overrides: object) -> VendorModel:
    return VendorModel.from_json(
        {
            "rank": 1,
            "equipment_model_name": "M-1",
            "manufacturer": "Maker",
            "approx_cost_inr": 1_000_000,
            "market_rating": 4.0,
            "rated_capacity_display": "500 vials/hour",
            "throughput_limited": False,
            **overrides,
        }
    )


def _sizing(**overrides: object) -> Sizing:
    fields: dict[str, object] = {
        "demand_per_day": Decimal(1000),
        "effective_capacity": Decimal(1200),
        "units": 1,
        "rate_limited": True,
    }
    fields.update(overrides)
    return Sizing(**fields)  # type: ignore[arg-type]


class TestTheQuantity:
    def test_a_clean_sizing_states_its_units(self, sterile) -> None:
        found = capacity_report(sterile, _model(), _sizing(units=2))
        assert found.units == 2
        assert CAPACITY_UNIT_UNRESOLVED not in found.flags

    def test_an_unreconciled_unit_basis_claims_no_quantity(self, sterile) -> None:
        """§10: "flag CAPACITY_UNIT_UNRESOLVED and do not claim final quantity"."""
        found = capacity_report(
            sterile, _model(), _sizing(unit_mismatch="kg/h against vials/day")
        )
        assert found.units is None
        assert CAPACITY_UNIT_UNRESOLVED in found.flags

    def test_no_sizing_claims_no_quantity(self, sterile) -> None:
        assert capacity_report(sterile, _model(), None).units is None


class TestInstalledGroupCapacity:
    """Step 2 §5: "Installed Group Capacity = C x Q. No other multiplier is
    allowed." and "Never multiply capacity by number of source records"."""

    def test_it_is_capacity_times_quantity(self, sterile) -> None:
        found = capacity_report(
            sterile, _model(), _sizing(effective_capacity=Decimal(500), units=3)
        )
        assert found.installed == Decimal(1500)

    def test_it_is_absent_when_either_factor_is(self, sterile) -> None:
        """§5: "Do not write an installed-group-capacity statement when C or Q
        is unresolved"."""
        assert capacity_report(
            sterile, _model(), _sizing(effective_capacity=None)
        ).installed is None
        assert capacity_report(
            sterile, _model(), _sizing(unit_mismatch="kg")
        ).installed is None

    def test_the_source_record_count_is_not_a_multiplier(self, sterile) -> None:
        """Traceability, not arithmetic. A requirement served by six records
        does not need six machines."""
        many = replace(sterile, source_record_ids=tuple(f"SR-{n}" for n in range(6)))
        one = replace(sterile, source_record_ids=("SR-1",))
        sizing = _sizing(effective_capacity=Decimal(500), units=1)
        assert capacity_report(many, _model(), sizing).installed == (
            capacity_report(one, _model(), sizing).installed
        )


class TestTheMargin:
    def test_headroom_is_reported_as_a_percentage(self, sterile) -> None:
        found = capacity_report(
            sterile, _model(), _sizing(demand_per_day=Decimal(1000),
                                       effective_capacity=Decimal(1200), units=1)
        )
        assert found.margin_pct == pytest.approx(20.0, abs=0.01)

    def test_a_marginal_configuration_is_flagged(self, sterile) -> None:
        """§10: "Require practical headroom; flag CAPACITY_MARGIN_LOW for
        marginal configurations"."""
        found = capacity_report(
            sterile, _model(), _sizing(demand_per_day=Decimal(1000),
                                       effective_capacity=Decimal(1010), units=1)
        )
        assert CAPACITY_MARGIN_LOW in found.flags

    def test_ample_headroom_is_not_flagged(self, sterile) -> None:
        found = capacity_report(
            sterile, _model(), _sizing(demand_per_day=Decimal(1000),
                                       effective_capacity=Decimal(1400), units=1)
        )
        assert CAPACITY_MARGIN_LOW not in found.flags

    def test_no_margin_is_claimed_without_a_capacity(self, sterile) -> None:
        assert capacity_report(
            sterile, _model(), _sizing(effective_capacity=None)
        ).margin_pct is None


class TestTheBasis:
    """§10 names the bases and asks that the one used be recorded -- bullet 2's
    process-relevant basis and bullet 4's "every conversion equation and
    source basis". A hardcoded literal containing the word "hour" passed here
    before regardless of what the model stated (§10 bullet 2's failure this
    review caught on ER-0006: a 2,000 L working-volume mixing vessel reported
    as if it were rated in "units/hour"), so every assertion below is pinned
    against the model's *own* figures, not against a phrase every rate-limited
    row would share.
    """

    def test_a_rate_limited_machine_names_its_own_rate_and_unit(self, sterile) -> None:
        model = _model(rated_throughput_per_hour=500, throughput_unit="vials")
        found = capacity_report(
            sterile, model, _sizing(rate_limited=True, effective_capacity=Decimal(6400))
        )
        assert BASES[0] in found.basis
        assert "500" in found.basis
        assert "vials" in found.basis

    def test_a_different_models_own_figures_are_named_not_a_shared_literal(
        self, sterile
    ) -> None:
        """A basis that read the same for every rate-limited row would pass
        the test above by coincidence -- the number and unit must vary with
        the model, not with a template."""
        model = _model(rated_throughput_per_hour=750, throughput_unit="tablets")
        found = capacity_report(
            sterile, model, _sizing(rate_limited=True, effective_capacity=Decimal(9600))
        )
        assert "750" in found.basis
        assert "tablets" in found.basis
        assert "500" not in found.basis
        assert "vials" not in found.basis

    def test_an_incomparable_nameplate_discloses_the_substitution(self, sterile) -> None:
        """§10 bullet 4: `production_per_hour` stands in for a nameplate rate
        stated in a unit the demand does not share (`units_required`'s §8.5).
        Recording "every conversion equation and source basis" means both
        figures belong in the cell -- the rate that could not be used, and
        the one that was -- not just the number the arithmetic used."""
        model = _model(
            rated_throughput_per_hour=500,
            throughput_unit="litres",
            production_units_per_hour=3500,
        )
        found = capacity_report(
            sterile,
            model,
            _sizing(rate_limited=True, effective_capacity=Decimal(44800)),
            config=load_config(),
        )
        assert BASES[1] in found.basis
        assert "500" in found.basis
        assert "litres" in found.basis
        assert "3500" in found.basis

    def test_a_comparable_unit_is_not_reported_as_a_substitution(self, sterile) -> None:
        model = _model(rated_throughput_per_hour=500, throughput_unit="vials")
        found = capacity_report(
            sterile,
            model,
            _sizing(rate_limited=True, effective_capacity=Decimal(6400)),
            config=load_config(),
        )
        assert BASES[0] in found.basis
        assert BASES[1] not in found.basis

    def test_a_non_rate_limited_machine_states_why_it_takes_one(self, sterile) -> None:
        """§8/§10: storage, a QC workflow or a sampling booth takes one unit
        whatever the volume, and the basis has to say so rather than implying
        a rate nobody used."""
        found = capacity_report(sterile, _model(), _sizing(rate_limited=False, units=1))
        assert BASES[2] in found.basis
        assert "not rate-limited" in found.basis.casefold()


class TestNonNumericDemandOnANonRateLimitedRequirement:
    """§8: "Equipment that is not production-rate-limited -- storage, a QC
    workflow, a sampling booth -- takes one unit whatever the volume, because
    dividing a daily demand by a throughput it does not have would size it to
    nothing."

    The revised Step 2 workbook states `demand_basis` as prose --
    `"300 pallet positions at 15-25 C / <=60% RH; 30 pallet movements/h"` --
    for exactly the site-configured systems §8 names as not rate-limited. A
    tool that gave up on the row for want of a bare number would size every
    rack in the plant to nothing and drive every capacity cell to UNRESOLVED,
    which is what the first fill against this em2 did.
    """

    def test_a_rack_gets_one_unit_though_its_demand_is_prose(self, source) -> None:
        from pharma_layout.vendor.options import _sizing_for  # noqa: PLC0415

        prose = replace(source.requirements[0], demand_basis="300 pallet positions at 15-25 C")
        rack = VendorModel(
            rank=1, model="R-1", manufacturer="Racks Inc",
            cost_inr=100_000, cost_basis="professional estimate",
            market_rating=Decimal("4"),
            capacity_display="300 positions",
            throughput_per_hour=None,
            throughput_unit=None,
            production_per_hour=None,
            throughput_limited=False,
        )
        sizing = _sizing_for(prose, rack, load_config())
        assert sizing is not None
        assert sizing.units == 1
        assert sizing.rate_limited is False

    def test_a_rate_limited_machine_with_prose_demand_stays_unresolved(self, source) -> None:
        """The other side of the rule. A filler is production-rate-limited;
        without a bare number for demand the division cannot happen, so the
        gate reports UNRESOLVED rather than defaulting to 1 -- which would
        under-provision a plant whose demand is real but wrongly worded."""
        from pharma_layout.vendor.options import _sizing_for  # noqa: PLC0415

        prose = replace(source.requirements[0], demand_basis="30,000 vials per day")
        filler = VendorModel(
            rank=1, model="F-1", manufacturer="Fillers Ltd",
            cost_inr=10_000_000, cost_basis="professional estimate",
            market_rating=Decimal("4"),
            capacity_display="1200 vials/hour",
            throughput_per_hour=Decimal(1200),
            throughput_unit="vials",
            production_per_hour=Decimal(1200),
            throughput_limited=True,
        )
        sizing = _sizing_for(prose, filler, load_config())
        assert sizing is None


class TestExtractingDailyDemandFromProse:
    """§8 sizes machines against daily demand, and the revised Step 2 workbook
    states that demand as prose -- \"12,000 vials/h rated throughput (installed
    144,000 vials/day...); required net line rate...\" for filling lines, and
    \"Aggregate plant demand across 2 served process(es): 65,000 stoppers/day
    total required\" for component preparation.

    A tool that gives up on the prose sizes every rate-limited row to nothing
    (Number of Equipment Required stays UNRESOLVED, Indicative Cost cannot be
    computed) -- 208 of 293 rows on the tracked em2. The prose is machine-
    written and follows a small set of patterns; extracting the first \"N/day\"
    or \"N/h\" figure is what the reference workbook's tool does.
    """

    def test_extract_daily_demand_prefers_per_day(self) -> None:
        from pharma_layout.vendor.sizing import extract_daily_demand  # noqa: PLC0415

        # "N/day" is preferred over "N/h" when both present
        assert extract_daily_demand(
            "Aggregate plant demand: 65,000 stoppers/day total required "
            "(individual: 35,000 stoppers/day + 30,000 stoppers/day)"
        ) == Decimal(65_000)

    def test_it_multiplies_hourly_by_operating_hours(self) -> None:
        from pharma_layout.vendor.sizing import extract_daily_demand  # noqa: PLC0415

        # A demand-marked "N/h" applies operating_hours: 2,864 x 16 = 45,824
        assert extract_daily_demand(
            "required net line rate 2,864 vials/h"
        ) == Decimal(45_824)

    def test_it_skips_supply_marked_numbers_and_takes_the_demand_one(self) -> None:
        """The bug this test caught: ER-0027's prose says "12,000 vials/h rated
        throughput (installed 144,000 vials/day at 12 effective productive
        h/day); required net line rate 2,864 vials/h." All three numbers had
        /day or /h endings; the first two describe machine SUPPLY (what a line
        can produce), the third is DEMAND (what it must produce). Taking the
        first /day gave 144,000, dividing by a smaller-capacity Option 3 model
        asked "how many small machines match one big machine's output", and
        sized the capping requirement to 27 units -- past the max-per-row
        limit, which is when the run finally failed rather than silently
        over-provisioning."""
        from pharma_layout.vendor.sizing import extract_daily_demand  # noqa: PLC0415

        prose = (
            "12,000 vials/h rated throughput (installed 144,000 vials/day "
            "at 12 effective productive h/day); required net line rate "
            "2,864 vials/h. Installed group capacity = per-unit 12,000 vials/h."
        )
        # Only "2,864 vials/h" is demand-marked. 2,864 x 16 = 45,824.
        assert extract_daily_demand(prose) == Decimal(45_824)

    def test_a_prose_with_only_supply_returns_none(self) -> None:
        """"Rated throughput" alone tells the extractor what the line CAN
        produce, not what it MUST. Returning any number for it would size the
        plant against the machine's own capacity, which is a tautology (always
        one machine). None is the honest answer, and `_sizing_for` treats the
        rate-limited row as unresolved rather than defaulting to 1 -- which is
        the same reading as "the source stated a supply, not a demand"."""
        from pharma_layout.vendor.sizing import extract_daily_demand  # noqa: PLC0415

        assert extract_daily_demand("12,000 vials/h rated throughput") is None

    def test_it_returns_none_for_prose_with_no_extractable_rate(self) -> None:
        from pharma_layout.vendor.sizing import extract_daily_demand  # noqa: PLC0415

        # Batch-volume prose: no rate given, sizing is genuinely unresolved
        assert extract_daily_demand(
            "Governing batch/working volume: largest required batch volume 481.30 L"
        ) is None

    def test_a_rate_limited_row_with_extractable_demand_sizes(self, source) -> None:
        from pharma_layout.vendor.model import VendorModel  # noqa: PLC0415
        from pharma_layout.vendor.options import _sizing_for  # noqa: PLC0415

        # Component-preparation-style demand: extract 65,000/day, divide by
        # (rate x hours x OEE) = 1200 * 16 * 0.8 = 15360, yields 5 units
        rate_limited = replace(
            source.requirements[0],
            demand_basis=(
                "Aggregate plant demand across 2 served process(es): "
                "65,000 stoppers/day total required"
            ),
        )
        vendor = VendorModel(
            rank=1, model="F-1", manufacturer="Fillers Ltd",
            cost_inr=10_000_000, cost_basis="professional estimate",
            market_rating=Decimal("4"),
            capacity_display="1200 stoppers/hour",
            throughput_per_hour=Decimal(1200),
            throughput_unit="stoppers",
            production_per_hour=Decimal(1200),
            throughput_limited=True,
        )
        sizing = _sizing_for(rate_limited, vendor, load_config())
        assert sizing is not None
        assert sizing.rate_limited is True
        assert sizing.units == 5
