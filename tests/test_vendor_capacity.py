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

from pharma_layout.matrix.combine import combine
from pharma_layout.matrix.plantsource import read_plant
from pharma_layout.matrix.release import write_release
from pharma_layout.vendor.capacity import (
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
    """§10 names the bases and asks that the one used be recorded."""

    def test_a_rate_limited_machine_states_a_throughput_basis(self, sterile) -> None:
        found = capacity_report(sterile, _model(), _sizing(rate_limited=True))
        assert "hour" in found.basis

    def test_a_non_rate_limited_machine_states_why_it_takes_one(self, sterile) -> None:
        """§8/§10: storage, a QC workflow or a sampling booth takes one unit
        whatever the volume, and the basis has to say so rather than implying
        a rate nobody used."""
        found = capacity_report(sterile, _model(), _sizing(rate_limited=False, units=1))
        assert "not rate-limited" in found.basis.casefold()
