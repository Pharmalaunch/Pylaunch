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

    def test_no_product_contact_and_no_grade_is_class_c(self, source) -> None:
        """§8's Class C is "simple support/non-product-contact equipment"."""
        first = source.requirements[0]
        support = replace(
            first, contact_product="No", grade="", sip="No", cip="No", cleaning=""
        )
        assert budget_of(support) == "C"

    def test_everything_else_is_class_b(self, source) -> None:
        """§8's Class B is the default, not a leftover: "standard
        process/packaging equipment"."""
        first = source.requirements[0]
        standard = replace(first, contact_product="Yes", grade="", sip="No")
        assert budget_of(standard) == "B"
