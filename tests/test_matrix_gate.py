"""Step 1 §10 -- the nine checks that run before a workbook is written.

§10 opens "verify all of the following programmatically (not by eye)" and closes
"Only after all nine checks pass should the workbook be written". Every check is
therefore a refusal, and a refusal that has never been seen to fire is a comment.

Nothing here builds a real matrix. `_gate` takes a `Plan`, so each test hands it
the smallest plan that isolates one check -- which is the only way to exercise a
refusal that a conformant input can never trigger.
"""

from __future__ import annotations

from decimal import Decimal

import pytest

from pharma_layout.errors import MatrixError
from pharma_layout.matrix.build import Drug, Plan, _gate

_POWDER = "Sterile parenteral -- powder-fill sub-path (no lyophilization)"
_LYO = "Sterile parenteral -- liquid-fill-and-lyophilize sub-path"
_OPTIONS = ("3 - Lowest-cost", "2 - Budget", "1 - Premium")


def _drug(name: str, archetype: str = _POWDER) -> Drug:
    return Drug(
        name=name,
        ingredient=f"{name} ingredient",
        strength="10 mg",
        annual_volume=Decimal(1000),
        working_days=250,
        months=12,
        batch_size=Decimal(100),
        archetype=archetype,
    )


def _row(drug: str, operation: str, option: str) -> dict[str, object]:
    return {
        "Drug Name": drug,
        "Ingredient": f"{drug} ingredient",
        "Option (1/2/3)": option,
        "Manufacturing Stage": "Filling",
        "Manufacturing Operation": operation,
        "Equipment Name": "Fully Automated Filling Line for " + operation,
        "Annual Production": 1000,
        "Monthly Production": 83,
        "Daily Production": 4,
        "Recommended Batch Size": 100,
    }


def _plan(drugs, operations_by_drug, *, totals=None) -> Plan:
    rows = tuple(
        _row(drug.name, operation, option)
        for drug in drugs
        for operation in operations_by_drug[drug.name]
        for option in _OPTIONS
    )
    plan = Plan(drugs=tuple(drugs), rows=rows, expected_rows=len(rows))
    plan.per_drug_ops = {
        drug.name: (len(operations_by_drug[drug.name]), len(operations_by_drug[drug.name]))
        for drug in drugs
    }
    if totals is not None:
        plan.option_totals = totals
    return plan


class TestSectionTenG:
    """§10(g): "For every drug, Option 3 total cost <= Option 2 total cost <=
    Option 1 total cost."

    §7 spells out why it is a gate rather than an invariant: "Verify this
    arithmetic for every drug before finalizing; do not proceed if any drug
    fails." `tiers.rank` orders the three tiers per *operation*, which does not
    by itself establish the ordering of their per-drug sums.
    """

    def _totals(self, cheap: int, middle: int, dear: int) -> dict[str, dict[str, int]]:
        return {"A": {"3 - Lowest-cost": cheap, "2 - Budget": middle, "1 - Premium": dear}}

    def test_an_ordered_drug_passes(self) -> None:
        plan = _plan([_drug("A")], {"A": ["Filling"]}, totals=self._totals(10, 40, 100))
        _gate(plan)

    def test_equal_totals_pass(self) -> None:
        """§10(g) is `<=`, not `<`. Two tiers costing the same is ordinary --
        a batch-sized operation prices every tier at one unit."""
        plan = _plan([_drug("A")], {"A": ["Filling"]}, totals=self._totals(40, 40, 40))
        _gate(plan)

    def test_a_drug_whose_budget_beats_its_premium_is_refused(self) -> None:
        plan = _plan([_drug("A")], {"A": ["Filling"]}, totals=self._totals(10, 120, 100))
        with pytest.raises(MatrixError) as caught:
            _gate(plan)
        assert caught.value.code == "E-MTX-017"
        assert "A" in str(caught.value)

    def test_a_drug_whose_lowest_cost_beats_its_budget_is_refused(self) -> None:
        plan = _plan([_drug("A")], {"A": ["Filling"]}, totals=self._totals(50, 40, 100))
        with pytest.raises(MatrixError) as caught:
            _gate(plan)
        assert caught.value.code == "E-MTX-017"

    def test_the_refusal_names_the_offending_totals(self) -> None:
        """A gate that says only "a drug failed" sends its reader back to
        re-derive the arithmetic the gate just did."""
        plan = _plan([_drug("A")], {"A": ["Filling"]}, totals=self._totals(10, 120, 100))
        with pytest.raises(MatrixError) as caught:
            _gate(plan)
        assert "120" in str(caught.value) or "120" in str(caught.value.context)
