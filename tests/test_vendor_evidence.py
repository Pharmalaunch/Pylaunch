"""Step 3 §7 -- the evidence ladder, as data the cache can carry.

§7's levels are not a grading of how good an answer feels. They are a statement
about *what kind of source* supported a fact, and each level carries a different
permission: E1 may state an exact model fact, E4 may not state one at all. A
cache that records the fact and not its level cannot be audited, and §16's A4
cannot be checked over it.
"""

from __future__ import annotations

import re
from pathlib import Path

from pharma_layout.vendor.evidence import (
    LEVELS,
    STATUSES,
    UNSTATED,
    describe,
    may_state_exact_model,
)


def _spec_levels() -> dict[str, str]:
    """§7's evidence table, read out of the committed script.

    Split on the section number rather than its title: the 24 Aug revision
    renamed §7 from "Manufacturer-Source-First Evidence Protocol" to
    "Non-Interactive Indexed Evidence Protocol", and a test keyed to a title is
    a test that goes looking for the wrong document when one is edited.
    """
    body = Path("docs/scripts/step-3-vendor-listing.md").read_text()
    section = body.split("\n## 7.")[1].split("\n## 8.")[0]
    found: dict[str, str] = {}
    for line in section.splitlines():
        cells = [c.strip() for c in line.strip().strip("|").split("|")]
        if len(cells) >= 2 and re.fullmatch(r"E[1-5]", cells[0]):
            found[cells[0]] = cells[1]
    return found


class TestTheLadder:
    def test_it_is_section_sevens_five_levels(self) -> None:
        assert list(LEVELS) == sorted(_spec_levels())

    def test_each_level_carries_the_scripts_own_definition(self) -> None:
        """Not a paraphrase. A reader auditing a row against §7 compares the
        two, and a summary that drifts is worse than a pointer."""
        stated = _spec_levels()
        for level in LEVELS:
            assert describe(level).startswith(stated[level][:40])

    def test_only_e1_may_state_an_exact_model_fact(self) -> None:
        """§7: "Never elevate E2-E5 evidence to E1", and E1 alone is permitted
        for "Exact model facts and final verification"."""
        assert may_state_exact_model("E1")
        for level in ("E2", "E3", "E4", "E5", UNSTATED):
            assert not may_state_exact_model(level), level

    def test_an_unknown_level_is_not_treated_as_exact(self) -> None:
        """A typo in a hand-edited cache must fail closed, not open."""
        assert not may_state_exact_model("e1 ")
        assert not may_state_exact_model("")


class TestTheSourceStatuses:
    def test_they_are_the_three_section_one_a_names_plus_ok(self) -> None:
        """§1A: "classify it as INTERACTIVE_ACCESS_SKIPPED, TOOL_ACTION_SKIPPED,
        or SOURCE_BLOCKED as appropriate". `OK` is the fourth, because a status
        field whose only values are failures cannot say a fetch succeeded."""
        assert set(STATUSES) == {
            "OK",
            "INTERACTIVE_ACCESS_SKIPPED",
            "TOOL_ACTION_SKIPPED",
            "SOURCE_BLOCKED",
        }


class TestTheModelCarriesIt:
    def test_a_cached_source_url_survives_the_read(self) -> None:
        """It has been asked for, returned and thrown away: `filler.PROMPT`
        asks, `REQUIRED_FIELDS` refuses a reply without it, and `VendorModel`
        had no field to put it in. §15's column 38 is what needs it."""
        from pharma_layout.vendor.model import VendorModel  # noqa: PLC0415

        found = VendorModel.from_json(
            {
                "rank": 1,
                "equipment_model_name": "M-1",
                "manufacturer": "Maker",
                "approx_cost_inr": 1,
                "market_rating": 4.0,
                "rated_capacity_display": "x",
                "throughput_limited": False,
                "source_url": "https://example.test/model",
            }
        )
        assert found.source_url == "https://example.test/model"

    def test_an_entry_that_states_no_level_reads_as_unstated(self) -> None:
        """The 94 tracked entries predate the field. They must not be given a
        level they never claimed -- an invented E5 would pass an assertion the
        answer never earned."""
        from pharma_layout.vendor.model import VendorModel  # noqa: PLC0415

        found = VendorModel.from_json(
            {
                "rank": 1,
                "equipment_model_name": "M-1",
                "manufacturer": "Maker",
                "approx_cost_inr": 1,
                "market_rating": 4.0,
                "rated_capacity_display": "x",
                "throughput_limited": False,
            }
        )
        assert found.evidence_level == UNSTATED
        assert found.source_url == ""
        assert found.source_status == "OK"


class TestTheOldImportsStillWork:
    def test_vendors_still_exports_both(self) -> None:
        """Eleven modules import `VendorModel` or `VendorCache` from
        `vendors`. Moving them is for the 500-line rule, not to make every
        caller move with them."""
        from pharma_layout.vendor import model, vendors  # noqa: PLC0415

        assert vendors.VendorModel is model.VendorModel
        assert vendors.VendorCache is model.VendorCache
