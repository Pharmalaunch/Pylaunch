"""Step 3 §8 -- research budgets.

§8 spends deeper effort on equipment that defines the facility and a minimal
path on equipment that does not. The failure this guards is the flat budget:
either every requirement gets Class A's gap-resolution searches, which §8 calls
"research merely to increase citation count", or none does and a
facility-defining machine is accepted on one search.
"""

from __future__ import annotations

from dataclasses import replace
from pathlib import Path

import pytest

from pharma_layout.matrix.combine import combine
from pharma_layout.matrix.plantsource import read_plant
from pharma_layout.matrix.release import write_release
from pharma_layout.vendor.budgets import CLASSES, SHORTLIST, budget_of

_RULES = {"sip": {"cycle_equipment": []}, "em": {"grade_a_prefixes": []}}

#: A real Tab 1 cell, not an impossible empty string -- Step 1 always
#: populates `Cleanroom Grade`, so a test built on `grade=""` would pass on
#: input no register actually produces and could not have caught Class C being
#: structurally unreachable.
_CNC_GRADE = "Unclassified / Controlled-Not-Classified (CNC)"


@pytest.fixture
def source(tracked_matrix: Path, tmp_path: Path):
    em2 = write_release(combine(tracked_matrix), tmp_path / "em2.xlsx", rules=_RULES).path
    return read_plant(em2)


class TestTheClasses:
    def test_they_are_section_eights_three(self) -> None:
        assert CLASSES == ("A", "B", "C")

    def test_the_shortlist_ceiling_is_section_sevens_four(self) -> None:
        """§7: "shortlist no more than four technically plausible
        manufacturer/model families"."""
        assert SHORTLIST == 4

    def test_every_requirement_gets_one(self, source) -> None:
        assert all(budget_of(r) in CLASSES for r in source.requirements)

    def test_product_contact_in_a_graded_room_is_class_a(self, source) -> None:
        """§8's Class A is "facility/GMP-defining". A machine the product
        touches, inside a classified room, defines both."""
        first = source.requirements[0]
        defining = replace(first, contact_product="Yes", grade="Grade A", sip="Yes")
        assert budget_of(defining) == "A"

    def test_no_product_contact_and_unclassified_room_is_class_c(self, source) -> None:
        """§8's Class C is "simple support/non-product-contact equipment".

        Built from a realistic CNC grade cell rather than an empty one: Step 1
        always populates `Cleanroom Grade`, so a room with no classification is
        spelled out (CNC) rather than left blank, and a test that only passes
        on the impossible empty string would not have caught Class C being
        unreachable on any matrix Step 1 actually writes.
        """
        first = source.requirements[0]
        support = replace(
            first, contact_product="No", grade=_CNC_GRADE, sip="No", cip="No"
        )
        assert budget_of(support) == "C"

    def test_no_product_contact_and_no_grade_text_is_also_class_c(self, source) -> None:
        """The degenerate empty-cell case, kept alongside the realistic one."""
        first = source.requirements[0]
        support = replace(first, contact_product="No", grade="", sip="No", cip="No")
        assert budget_of(support) == "C"

    def test_everything_else_is_class_b(self, source) -> None:
        """§8's Class B is the default, not a leftover: "standard
        process/packaging equipment"."""
        first = source.requirements[0]
        standard = replace(first, contact_product="Yes", grade="", sip="No")
        assert budget_of(standard) == "B"


class TestAllThreeAreReachable:
    def test_the_real_register_produces_every_class(self, source) -> None:
        """The defect this guards: a rule that reads as three classes but is
        structurally only ever two on any matrix Step 1 writes. Class C's
        original condition also required an empty `Cleanroom Grade`, which no
        real requirement carries -- Step 1 always fills the column -- so it was
        unreachable regardless of the data. This is the test that would have
        caught it, run against the tracked register rather than a synthetic
        `replace()`."""
        assert {budget_of(r) for r in source.requirements} == {"A", "B", "C"}
