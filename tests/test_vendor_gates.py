"""Step 3 §9 -- the eleven hard technical/GMP gates.

§9 compares what a requirement demands against what a candidate supports, and
names three outcomes for the comparison: pass, reject, and HARD_GATE_UNRESOLVED
-- "never rank as compliant". The register forces a fourth: its 27 non-contact,
unclassified requirements have no sterile boundary, no product contact and no
classified room, so five of the eleven gates have nothing to bind on.

The failures this guards, in the order they would do damage:

* **The tautology.** A gate reading the demand column for both sides passes by
  construction and A6 becomes a check that cannot fail.
* **Applicability folded into PASS.** A warehouse rack would then report five
  GMP compliances nobody established.
* **Applicability folded into UNRESOLVED.** Every rack in the plant is withheld
  forever and the sheet is unusable.
* **A missing candidate reported as REJECT.** That is a fabricated finding about
  a machine that was never named -- §16's A5.
"""

from __future__ import annotations

from decimal import Decimal
from pathlib import Path

import pytest

from pharma_layout.matrix.combine import combine
from pharma_layout.matrix.plantsource import read_plant
from pharma_layout.matrix.release import write_release
from pharma_layout.vendor.gates import GATES, OUTCOMES, gate_report
from pharma_layout.vendor.model import Sizing, VendorModel

_RULES = {"sip": {"cycle_equipment": []}, "em": {"grade_a_prefixes": []}}
_CNC_GRADE = "Unclassified / Controlled-Not-Classified (CNC)"

_SUPPORT_FIELDS = (
    "supports_moc",
    "supports_cleaning",
    "supports_sterilisation",
    "supports_barrier",
    "supports_containment",
    "supports_automation",
    "supports_utilities",
    "supports_environment",
    "supports_qualification",
)

#: The five §9 gates that bind only on a contact/sterile/classified requirement.
_PRODUCT_GATES = frozenset(
    {
        "product contact / MOC",
        "cleaning / CIP",
        "sterilization / SIP",
        "aseptic barrier / sterile path",
        "environment",
    }
)


@pytest.fixture
def source(tracked_matrix: Path, tmp_path: Path):
    em2 = write_release(combine(tracked_matrix), tmp_path / "em2.xlsx", rules=_RULES).path
    return read_plant(em2)


@pytest.fixture
def sterile(source):
    """A requirement that demands every product gate §9 names."""
    from dataclasses import replace  # noqa: PLC0415

    return replace(
        source.requirements[0],
        contact_product="Yes",
        cip="Yes",
        sip="Yes",
        grade="Grade A (local zone) with Grade B background",
    )


@pytest.fixture
def warehouse(source):
    """A requirement that demands none of them."""
    from dataclasses import replace  # noqa: PLC0415

    return replace(
        source.requirements[0],
        contact_product="No",
        cip="No",
        sip="No",
        grade=_CNC_GRADE,
        pressure="Not applicable (unclassified area)",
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


def _supporting(**overrides: object) -> VendorModel:
    """A candidate that establishes every gate -- what a re-filled cache holds."""
    return _model(**{**dict.fromkeys(_SUPPORT_FIELDS, "supported"), **overrides})


def _sizing(**overrides: object) -> Sizing:
    fields: dict[str, object] = {
        "demand_per_day": Decimal(1000),
        "effective_capacity": Decimal(1200),
        "units": 1,
        "rate_limited": True,
    }
    fields.update(overrides)
    return Sizing(**fields)  # type: ignore[arg-type]


class TestTheTable:
    def test_section_nine_has_eleven_gates(self) -> None:
        assert len(GATES) == 11

    def test_the_outcomes_are_four_not_two(self) -> None:
        """§9 names reject and HARD_GATE_UNRESOLVED; the register forces
        NOT_APPLICABLE on top."""
        assert OUTCOMES == ("PASS", "REJECT", "UNRESOLVED", "NOT_APPLICABLE")

    def test_every_gate_is_judged_exactly_once(self, sterile) -> None:
        report = gate_report(sterile, _supporting(), structure="SINGLE", sizing=_sizing())
        assert [verdict.gate for verdict in report.verdicts] == list(GATES)


class TestApplicability:
    def test_a_non_contact_unclassified_row_skips_the_five_product_gates(
        self, warehouse
    ) -> None:
        report = gate_report(
            warehouse, _supporting(), structure="SITE_CONFIGURED_SYSTEM", sizing=_sizing()
        )
        skipped = {v.gate for v in report.verdicts if v.outcome == "NOT_APPLICABLE"}
        assert skipped >= _PRODUCT_GATES

    def test_a_sterile_contact_row_binds_them(self, sterile) -> None:
        report = gate_report(sterile, _supporting(), structure="SINGLE", sizing=_sizing())
        skipped = {v.gate for v in report.verdicts if v.outcome == "NOT_APPLICABLE"}
        assert not (_PRODUCT_GATES & skipped)

    def test_inapplicable_gates_do_not_block_release(self, warehouse) -> None:
        """Folding NOT_APPLICABLE into UNRESOLVED withholds every rack forever."""
        report = gate_report(
            warehouse, _supporting(), structure="SITE_CONFIGURED_SYSTEM", sizing=_sizing()
        )
        assert report.released is True

    def test_inapplicable_gates_are_not_reported_as_passes(self, warehouse) -> None:
        """Folding NOT_APPLICABLE into PASS claims five compliances nobody
        established."""
        report = gate_report(
            warehouse, _supporting(), structure="SITE_CONFIGURED_SYSTEM", sizing=_sizing()
        )
        assert all(report.of(gate).outcome == "NOT_APPLICABLE" for gate in _PRODUCT_GATES)


class TestTheThreeStatuses:
    def test_all_supported_is_released(self, sterile) -> None:
        report = gate_report(sterile, _supporting(), structure="SINGLE", sizing=_sizing())
        assert report.status == "RELEASED"
        assert report.released is True

    def test_one_unknown_is_hard_gate_unresolved(self, sterile) -> None:
        report = gate_report(
            sterile,
            _supporting(supports_sterilisation="unknown"),
            structure="SINGLE",
            sizing=_sizing(),
        )
        assert report.status == "HARD_GATE_UNRESOLVED"
        assert report.released is False

    def test_one_not_supported_is_rejected(self, sterile) -> None:
        report = gate_report(
            sterile,
            _supporting(supports_barrier="not_supported"),
            structure="SINGLE",
            sizing=_sizing(),
        )
        assert report.status == "REJECTED"
        assert report.released is False

    def test_reject_outranks_unresolved(self, sterile) -> None:
        """A known failure is not softened by an unestablished gate."""
        report = gate_report(
            sterile,
            _supporting(supports_barrier="not_supported", supports_moc="unknown"),
            structure="SINGLE",
            sizing=_sizing(),
        )
        assert report.status == "REJECTED"


class TestTheStructuralGates:
    def test_a_composite_is_unresolved_until_every_component_passes(self, sterile) -> None:
        """§4: every mandatory component must independently pass."""
        report = gate_report(
            sterile, _supporting(), structure="COMPOSITE_MANDATORY", sizing=_sizing()
        )
        assert report.of("complete function").outcome == "UNRESOLVED"
        assert report.released is False

    def test_an_unreconciled_unit_basis_is_unresolved(self, sterile) -> None:
        report = gate_report(
            sterile,
            _supporting(),
            structure="SINGLE",
            sizing=_sizing(unit_mismatch="kg/h against vials/day"),
        )
        assert report.of("capacity").outcome == "UNRESOLVED"
        assert "kg/h" in report.of("capacity").detail

    def test_no_sizing_is_unresolved_rather_than_passed(self, sterile) -> None:
        report = gate_report(sterile, _supporting(), structure="SINGLE", sizing=None)
        assert report.of("capacity").outcome == "UNRESOLVED"


class TestNoCandidate:
    def test_an_unresearched_cluster_is_unresolved_not_rejected(self, sterile) -> None:
        """A gap in the research is not a finding about a machine. Reporting it
        as REJECT invents a verdict on a model that was never named."""
        report = gate_report(sterile, None, structure="SINGLE", sizing=_sizing())
        assert report.status == "HARD_GATE_UNRESOLVED"
        assert all(verdict.outcome != "REJECT" for verdict in report.verdicts)


class TestTheLegacyCache:
    def test_a_cache_that_answered_no_gate_releases_nothing(self, sterile) -> None:
        """Measured: the tracked cache's 94 entries carry no capability field
        at all, so every gate is unknown and nothing is released."""
        report = gate_report(sterile, _model(), structure="SINGLE", sizing=_sizing())
        assert report.status == "HARD_GATE_UNRESOLVED"

    def test_it_is_not_reported_as_a_rejection(self, sterile) -> None:
        report = gate_report(sterile, _model(), structure="SINGLE", sizing=_sizing())
        assert all(verdict.outcome != "REJECT" for verdict in report.verdicts)
