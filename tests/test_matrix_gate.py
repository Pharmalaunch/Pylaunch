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
from openpyxl import load_workbook

from pharma_layout.errors import MatrixError
from pharma_layout.matrix.archetype import classify
from pharma_layout.matrix.build import Drug, Plan, build, read_drugs
from pharma_layout.matrix.gate import gate
from pharma_layout.matrix.workbook import write_matrix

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
        gate(plan)

    def test_equal_totals_pass(self) -> None:
        """§10(g) is `<=`, not `<`. Two tiers costing the same is ordinary --
        a batch-sized operation prices every tier at one unit."""
        plan = _plan([_drug("A")], {"A": ["Filling"]}, totals=self._totals(40, 40, 40))
        gate(plan)

    def test_a_drug_whose_budget_beats_its_premium_is_refused(self) -> None:
        plan = _plan([_drug("A")], {"A": ["Filling"]}, totals=self._totals(10, 120, 100))
        with pytest.raises(MatrixError) as caught:
            gate(plan)
        assert caught.value.code == "E-MTX-017"
        assert "A" in str(caught.value)

    def test_a_drug_whose_lowest_cost_beats_its_budget_is_refused(self) -> None:
        plan = _plan([_drug("A")], {"A": ["Filling"]}, totals=self._totals(50, 40, 100))
        with pytest.raises(MatrixError) as caught:
            gate(plan)
        assert caught.value.code == "E-MTX-017"

    def test_the_refusal_names_the_offending_totals(self) -> None:
        """A gate that says only "a drug failed" sends its reader back to
        re-derive the arithmetic the gate just did."""
        plan = _plan([_drug("A")], {"A": ["Filling"]}, totals=self._totals(10, 120, 100))
        with pytest.raises(MatrixError) as caught:
            gate(plan)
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
        gate(plan)

    def test_two_dosage_patterns_collapsing_to_one_archetype_are_refused(self) -> None:
        """The §5.2 hash lookup was not consulted per drug."""
        plan = self._plan_with(("parenteral", "oral"), (_POWDER, _POWDER))
        with pytest.raises(MatrixError) as caught:
            gate(plan)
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
        gate(plan)

    def test_a_single_drug_is_never_refused(self) -> None:
        plan = self._plan_with(("parenteral",), (_POWDER,))
        gate(plan)

    def test_the_refusal_is_raised_not_recorded(self) -> None:
        """The whole defect: it used to write into `archetype_mix` and return,
        so a workbook was written from a run §10 says must be rejected."""
        plan = self._plan_with(("parenteral", "oral"), (_POWDER, _POWDER))
        with pytest.raises(MatrixError):
            gate(plan)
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
            gate(self._plan_missing(column, ""))
        assert caught.value.code == "E-MTX-014"
        assert column in str(caught.value)

    @pytest.mark.parametrize("column", _PRODUCTION)
    def test_a_none_production_value_is_refused(self, column: str) -> None:
        """`None` renders as the string "None" under `str()`, which is not
        blank and would slip past a naive check."""
        with pytest.raises(MatrixError) as caught:
            gate(self._plan_missing(column, None))
        assert caught.value.code == "E-MTX-014"

    @pytest.mark.parametrize("column", _PRODUCTION)
    def test_a_zero_production_value_is_refused(self, column: str) -> None:
        """Zero is the shape the defect actually takes. `_volume` returns
        `Decimal(0)` for an unparseable Annual Volume, so the row is not blank
        -- it is present, numeric, and sized against nothing."""
        with pytest.raises(MatrixError) as caught:
            gate(self._plan_missing(column, 0))
        assert caught.value.code == "E-MTX-014"

    def test_a_populated_row_passes(self) -> None:
        plan = _plan([_drug("A")], {"A": ["Filling"]}, totals={"A": dict.fromkeys(_OPTIONS, 10)})
        gate(plan)


class TestSectionTwelveAppendix:
    """§12 -- "required in every deliverable", and it names eleven items.

    Four were missing or partial. The one that matters most is the
    Maximal-Inclusion exclusion log: §10(h) says an exclusion "is only valid if
    the checksum table itself is updated", so an appendix with no exclusion
    section is the only honest report of a run that took none -- but it has to
    say so, or a reader cannot tell that from an appendix that simply forgot.
    """

    def _appendix_rows(self, path):
        book = load_workbook(path, data_only=True)
        rows = [
            [("" if cell is None else str(cell)) for cell in row]
            for row in book["Basis & Assumptions"].iter_rows(values_only=True)
        ]
        book.close()
        return rows

    @pytest.fixture
    def appendix(self, drugs_list, tmp_path):
        return self._appendix_rows(
            write_matrix(build(read_drugs(drugs_list)), tmp_path / "em1.xlsx")
        )

    def test_it_states_how_many_drugs_hit_the_section_four_default(self, appendix) -> None:
        """§12: "including how many drugs hit the Section 4 documented default".
        The archetype distribution alone cannot show this -- a drug that was
        *determined* to be lyophilise and one that *defaulted* to it are the
        same row in that table, and only one of them is an inference."""
        labels = " ".join(row[0].casefold() for row in appendix)
        assert "documented default" in labels

    def test_it_confirms_the_section_ten_i_check(self, appendix) -> None:
        """§12: "confirmation of the archetype-mix check per Section 10(i)".
        A distribution table is evidence for the check; it is not the check's
        verdict."""
        stated = {row[0].casefold(): row[1] for row in appendix if row[0]}
        key = next((k for k in stated if "archetype-mix check" in k), None)
        assert key is not None, sorted(stated)
        assert "confirmed" in stated[key].casefold() or "passed" in stated[key].casefold()

    def test_it_logs_the_maximal_inclusion_exclusions(self, appendix) -> None:
        labels = " ".join(row[0].casefold() for row in appendix)
        assert "maximal-inclusion" in labels

    def test_it_restates_the_basis_sheet_values(self, appendix) -> None:
        """§12: "the Basis-sheet values and formula pattern used for Section 9".
        We state the formula deviation but never the values it replaced."""
        labels = " ".join(row[0].casefold() for row in appendix)
        assert "basis-sheet values" in labels or "basis sheet values" in labels

    def test_no_row_misquotes_the_specification(self, appendix) -> None:
        """The §2 deviation row claimed the section's "own table lists 42". The
        table ends at "| 40 | Engineering Notes |". A workbook that misquotes
        the document it claims to follow is worse than one that stays silent,
        because a reader checking the deviation checks the quote first."""
        text = " ".join(cell for row in appendix for cell in row)
        assert "table lists 42" not in text


class TestSectionTwosColumnSchema:
    """§2: "exact order, 40 columns" and "Do not reorder, rename, drop, or add".

    The workbook wrote 42, adding `Equipment Model Name` and
    `Equipment Manufacturer` after `Equipment Name` and leaving both blank on
    every row -- which Step 3 §3.1 then says it does not read, sourcing both
    fresh. Two columns no producer filled and no consumer used, against a
    section that forbids adding any.
    """

    def test_the_schema_is_section_twos_forty_columns_in_order(self) -> None:
        """Checked against the committed script's own table rather than against
        a list typed here, so a revision that renumbers §2 fails this rather
        than silently agreeing with a stale copy of itself."""
        from pharma_layout.matrix.workbook import COLUMNS  # noqa: PLC0415

        table = _section_two_table()
        assert len(table) == 40, len(table)
        assert list(COLUMNS) == table

    def test_the_written_sheet_carries_exactly_those_columns(
        self, drugs_list, tmp_path
    ) -> None:
        """The constant and the file are two different claims."""
        from pharma_layout.matrix.workbook import COLUMNS  # noqa: PLC0415

        path = write_matrix(build(read_drugs(drugs_list)), tmp_path / "em1.xlsx")
        book = load_workbook(path)
        header = [str(cell.value) for cell in book["Equipment Matrix"][1]]
        book.close()
        assert header == list(COLUMNS)

    def test_no_appendix_row_still_declares_the_two_column_deviation(
        self, drugs_list, tmp_path
    ) -> None:
        """The deviation row was honest while the deviation existed. Left
        standing after it is corrected, it tells a reader to go looking for two
        columns that are not there -- which costs the same time as the original
        misquote did. Read off the §2 row itself rather than the whole sheet:
        "Deviations from the script, stated" is a real heading covering a real
        §9 deviation, and matching the word anywhere would fail on that."""
        from pharma_layout.matrix.workbook import COLUMNS  # noqa: PLC0415

        path = write_matrix(build(read_drugs(drugs_list)), tmp_path / "em1.xlsx")
        book = load_workbook(path)
        rows = [
            [str(cell.value or "") for cell in row]
            for row in book["Basis & Assumptions"].iter_rows()
        ]
        book.close()
        stated = next(row[1] for row in rows if "§2 column count" in row[0]).casefold()
        assert "42" not in stated
        assert "deviation" not in stated
        assert f"{len(COLUMNS)} columns" in stated


def _section_two_table() -> list[str]:
    """§2's column table, read out of the committed script."""
    import re  # noqa: PLC0415
    from pathlib import Path  # noqa: PLC0415

    body = Path("docs/scripts/step-1-equipment-matrix.md").read_text()
    section = body.split("## 2. Output Column Schema")[1].split("## 3.")[0]
    return [name for _, name in re.findall(r"^\| (\d+) \| (.+?) \|$", section, re.M)]
