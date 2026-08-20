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
from pharma_layout.matrix.archetype import classify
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


class TestSectionTenI:
    """§10(i): "confirm more than one distinct archetype/process-core was
    actually selected whenever the input contains more than one distinct Dosage
    Form pattern. If every drug in a multi-archetype input received the
    identical process core, the Section 5.2 hash lookup was not consulted per
    drug and the run must be rejected."

    The defect this replaces was two defects. It annotated the appendix and
    returned, against §10's "Halt on any failure" -- and it triggered on
    `drug.archetype`, which is the value under test, so two tablets of different
    strengths were flagged for legitimately sharing an archetype while the
    failure it exists to catch went unexamined.
    """

    def _plan_with(self, patterns: tuple[str, ...], archetypes: tuple[str, ...]) -> Plan:
        drugs = [
            Drug(
                name=f"D{n}",
                ingredient=f"D{n} ingredient",
                strength="10 mg",
                annual_volume=Decimal(1000),
                working_days=250,
                months=12,
                batch_size=Decimal(100),
                archetype=archetype,
                dosage_pattern=pattern,
            )
            for n, (pattern, archetype) in enumerate(zip(patterns, archetypes, strict=True), 1)
        ]
        return _plan(drugs, {drug.name: ["Filling"] for drug in drugs})

    def test_two_dosage_patterns_resolving_to_two_archetypes_pass(self) -> None:
        plan = self._plan_with(("parenteral", "oral"), (_POWDER, "Oral solid (tablet / capsule)"))
        _gate(plan)

    def test_two_dosage_patterns_collapsing_to_one_archetype_are_refused(self) -> None:
        """The §5.2 hash lookup was not consulted per drug."""
        plan = self._plan_with(("parenteral", "oral"), (_POWDER, _POWDER))
        with pytest.raises(MatrixError) as caught:
            _gate(plan)
        assert caught.value.code == "E-MTX-018"

    def test_one_dosage_pattern_collapsing_to_one_archetype_passes(self) -> None:
        """Two tablets of different strengths share a dosage form and therefore
        share an archetype. The old check refused this; §10(i) does not, because
        its precondition -- more than one distinct Dosage Form pattern -- is not
        met."""
        plan = self._plan_with(
            ("oral", "oral"),
            ("Oral solid (tablet / capsule)", "Oral solid (tablet / capsule)"),
        )
        _gate(plan)

    def test_a_single_drug_is_never_refused(self) -> None:
        plan = self._plan_with(("parenteral",), (_POWDER,))
        _gate(plan)

    def test_the_refusal_is_raised_not_recorded(self) -> None:
        """The whole defect: it used to write into `archetype_mix` and return,
        so a workbook was written from a run §10 says must be rejected."""
        plan = self._plan_with(("parenteral", "oral"), (_POWDER, _POWDER))
        with pytest.raises(MatrixError):
            _gate(plan)
        assert "single-archetype input" not in plan.archetype_mix


class TestTheDosageFormPattern:
    """§10(i) needs the *input's* dosage-form family, not the archetype derived
    from it -- comparing the derived value against itself is what made the old
    check test nothing."""

    def test_two_sterile_injectables_share_a_pattern(self) -> None:
        assert (
            classify("Artesunate - powder - intravenous 110 mg/vial").pattern
            == classify("PANTOPRAZOLE SODIUM. Intravenous injection 40 mg").pattern
        )

    def test_they_still_resolve_to_different_archetypes(self) -> None:
        """One dosage-form family, two §5.2 process cores. This is exactly the
        case §10(i)'s precondition must *not* fire on."""
        assert (
            classify("Artesunate - powder - intravenous 110 mg/vial").archetype
            != classify("PANTOPRAZOLE SODIUM. Intravenous injection 40 mg").archetype
        )

    def test_a_tablet_and_an_injectable_differ(self) -> None:
        assert classify("Something 10 mg tablet").pattern != classify("Something injection").pattern


class TestSectionTenE:
    """§10(e): "No row has a blank Drug Name, Option, Ingredient, Manufacturing
    Stage, Manufacturing Operation, Equipment Name, **or production value**."

    The six named columns were checked; the trailing clause was not. A drug
    whose Annual Volume did not parse reaches `_volume`'s `Decimal(0)` fallback
    and produces a full matrix of rows sized against nothing -- which is the
    failure that looks most like success, since every row is present and only
    the numbers are empty.
    """

    _PRODUCTION = (
        "Annual Production",
        "Monthly Production",
        "Daily Production",
        "Recommended Batch Size",
    )

    def _plan_missing(self, column: str, value: object) -> Plan:
        plan = _plan([_drug("A")], {"A": ["Filling"]}, totals={"A": dict.fromkeys(_OPTIONS, 10)})
        for row in plan.rows:
            row[column] = value
        return plan

    @pytest.mark.parametrize("column", _PRODUCTION)
    def test_a_blank_production_value_is_refused(self, column: str) -> None:
        with pytest.raises(MatrixError) as caught:
            _gate(self._plan_missing(column, ""))
        assert caught.value.code == "E-MTX-014"
        assert column in str(caught.value)

    @pytest.mark.parametrize("column", _PRODUCTION)
    def test_a_none_production_value_is_refused(self, column: str) -> None:
        """`None` renders as the string "None" under `str()`, which is not
        blank and would slip past a naive check."""
        with pytest.raises(MatrixError) as caught:
            _gate(self._plan_missing(column, None))
        assert caught.value.code == "E-MTX-014"

    @pytest.mark.parametrize("column", _PRODUCTION)
    def test_a_zero_production_value_is_refused(self, column: str) -> None:
        """Zero is the shape the defect actually takes. `_volume` returns
        `Decimal(0)` for an unparseable Annual Volume, so the row is not blank
        -- it is present, numeric, and sized against nothing."""
        with pytest.raises(MatrixError) as caught:
            _gate(self._plan_missing(column, 0))
        assert caught.value.code == "E-MTX-014"

    def test_a_populated_row_passes(self) -> None:
        plan = _plan([_drug("A")], {"A": ["Filling"]}, totals={"A": dict.fromkeys(_OPTIONS, 10)})
        _gate(plan)
