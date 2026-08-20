"""Step 2 against a matrix that does not follow Step 1's naming convention.

`equipment_matrix_reference.xlsx` is Step 1's own output, so its equipment names
follow §5.4 Rule 4 and `equipment_base` reads their tier wording exactly. That
is why the tier defect shipped: every test we had used a file that could not
exhibit it.

This file is a supplied EM1 for the same two products. It puts the Option tier
in a trailing clause rather than an Automation Level prefix, and labels its
Options with bare digits where Step 1 §7 mandates "1 - Premium". It does not
conform to Step 1 -- and Step 2 §3 still has to derive a tier-invariant base
name from whatever arrives, so it is exactly the file the rule has to survive.
"""

from __future__ import annotations

from pathlib import Path

import pytest

from pharma_layout.config.loader import load_config
from pharma_layout.matrix.assertions import BLOCKING, check_all
from pharma_layout.matrix.combine import (
    COMBINED_TAB,
    FULL_TAB,
    SOURCE_RECORD_ID_HEADER,
    SUMMARY_TAB,
    combine,
    sheets,
)
from pharma_layout.matrix.identity import assign_identity, source_record_ids, tier_bases
from pharma_layout.matrix.plant import PLANT_COLUMNS, plant_rows
from pharma_layout.report.xlsx import Sheet


@pytest.fixture(scope="module")
def supplied() -> Path:
    path = Path(__file__).parent / "fixtures" / "supplied_matrix_reference.xlsx"
    assert path.is_file(), f"{path} is missing"
    return path


@pytest.fixture(scope="module")
def built(supplied: Path):
    rules = load_config().mapping("gmp_normalisation")
    result = combine(supplied)
    index = {name: position for position, name in enumerate(result.source_columns)}
    sids = source_record_ids(result.all_rows)
    return result, index, sids, plant_rows(result.all_rows, index, sids, rules)


class TestTheSuppliedMatrixGroups:
    def test_it_reads_as_one_hundred_and_ninety_five_records(self, built) -> None:
        result, _, _, _ = built
        assert result.processed == 195
        assert len(result.source_columns) == 42

    def test_the_tier_anchor_resolves_every_row(self, built) -> None:
        result, index, _, _ = built
        bases = tier_bases(result.all_rows, index)
        assert len(bases) == 195
        assert len(set(bases.values())) == 54

    def test_the_family_count_falls_from_one_eight_six_to_sixty_two(self, built) -> None:
        """Both numbers, in one place, so the fix cannot be reverted quietly.

        186 is one family per source row per Option -- no grouping at all, and
        §4's stable identity holding for nothing. The `base_by_position=None`
        call is the pre-fix behaviour, kept as the red half of this test rather
        than left in a commit message.
        """
        result, index, _, _ = built
        without = assign_identity(result.all_rows, index)
        assert len(without) == 186

        with_base = assign_identity(
            result.all_rows, index, base_by_position=tier_bases(result.all_rows, index)
        )
        assert len(with_base) == 62

    def test_every_requirement_survives_all_three_option_tiers(self, built) -> None:
        """§4 and A4, which is the failure this whole exercise is about. Before
        the fix not one of the 62 did."""
        result, index, _, _ = built
        found = assign_identity(
            result.all_rows, index, base_by_position=tier_bases(result.all_rows, index)
        )
        option_at = index["Option (1/2/3)"]
        spanning = [
            q for q in found
            if len({str(result.all_rows[p][option_at]).strip() for p in q.positions}) == 3
        ]
        assert len(spanning) == 62

    def test_tab_one_is_one_row_per_requirement_and_option(self, built) -> None:
        _, _, _, rows = built
        assert len(rows) == 186
        ids = {r[PLANT_COLUMNS.index("Equipment Requirement ID")] for r in rows}
        assert len(ids) == 62


class TestTheSuppliedMatrixPassesTheGate:
    def test_every_blocking_assertion_passes(self, built) -> None:
        result, _, sids, rows = built
        summary = next(s for s in sheets(result) if s.title == SUMMARY_TAB)
        workbook = [
            Sheet(COMBINED_TAB, PLANT_COLUMNS, [list(r) for r in rows]),
            Sheet(
                FULL_TAB,
                (SOURCE_RECORD_ID_HEADER, *result.source_columns),
                [[sid, *row] for sid, row in zip(sids, result.all_rows, strict=True)],
            ),
            summary,
        ]
        failed = [
            (a.aid, a.detail) for a in check_all(workbook)
            if a.aid in BLOCKING and not a.passed
        ]
        assert not failed, failed


class TestOurOwnMatrixIsUnchanged:
    """The guard that this generalised the rule rather than swapping one
    convention for another. Step 1's own output must group exactly as before."""

    def test_it_still_finds_thirty_requirements(self, tracked_matrix: Path) -> None:
        rules = load_config().mapping("gmp_normalisation")
        result = combine(tracked_matrix)
        index = {name: position for position, name in enumerate(result.source_columns)}
        sids = source_record_ids(result.all_rows)
        rows = plant_rows(result.all_rows, index, sids, rules)
        ids = {r[PLANT_COLUMNS.index("Equipment Requirement ID")] for r in rows}
        assert len(ids) == 30
        assert len(rows) == 90
