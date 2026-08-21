"""Step 3 §15 -- the Run Summary sheet.

§15 lists nineteen things this sheet records. The failure mode is a summary that
silently drops the ones the run cannot yet compute: an absent line reads as a
count of zero, and "no hard-gate rejections" is a very different claim from "hard
gates have not been implemented".
"""

from __future__ import annotations

from pathlib import Path

import pytest

from pharma_layout.matrix.combine import combine
from pharma_layout.matrix.plantsource import read_plant
from pharma_layout.matrix.release import write_release
from pharma_layout.vendor.options import UNRESOLVED, option_rows
from pharma_layout.vendor.runsummary import RUN_SUMMARY_COLUMNS, summary_rows
from pharma_layout.vendor.vendors import VendorCache

_RULES = {"sip": {"cycle_equipment": []}, "em": {"grade_a_prefixes": []}}


@pytest.fixture
def built(tracked_matrix: Path, tmp_path: Path):
    em2 = write_release(combine(tracked_matrix), tmp_path / "em2.xlsx", rules=_RULES).path
    source = read_plant(em2)
    return source, option_rows(source, VendorCache(), config=None)


class TestItRecordsWhatSectionFifteenNames:
    def test_it_has_two_columns(self) -> None:
        assert RUN_SUMMARY_COLUMNS == ("Item", "Value")

    def test_it_names_every_item_the_section_lists(self, built) -> None:
        from pharma_layout.vendor.assertions import check_all  # noqa: PLC0415

        source, rows = built
        stated = {
            str(row[0]).casefold()
            for row in summary_rows(source, rows, assertions=check_all(source, rows))
        }
        for wanted in (
            "requirement ids",
            "requirement structure",
            "research clusters",
            "capability mode",
            "approval-free searches",
            "source retrievals",
            "canonical domains",
            "cache reuse",
            "hard-gate rejections",
            "capacity-unit unresolved",
            "composite configurations",
            "unresolved dimensions",
            "provisional",
            "not-ready",
            "interactive_access_skipped",
            "tool_action_skipped",
            "research-budget extensions",
            "row status counts",
            "facility input release status",
            "assertion results",
            "overall",
        ):
            assert any(wanted in item for item in stated), wanted

    def test_no_item_says_pending_any_more(self, built) -> None:
        """Every line is computed since Stage C4. The convention survives in the
        cells: an item whose input is absent states UNRESOLVED rather than a
        zero a reader could mistake for a measurement."""
        source, rows = built
        stated = {str(row[0]).casefold(): str(row[1]) for row in summary_rows(source, rows)}
        assert not [k for k in stated if "pending" in k]

    def test_an_item_with_no_input_states_unresolved_not_zero(self, built) -> None:
        """`summary_rows` called without a cache cannot count §1A's retrievals,
        and a zero there would read as a measured fact."""
        source, rows = built
        stated = {str(row[0]).casefold(): str(row[1]) for row in summary_rows(source, rows)}
        key = next(k for k in stated if "accessible source retrievals" in k)
        assert stated[key] == UNRESOLVED

    def test_the_requirement_count_matches_the_input(self, built) -> None:
        source, rows = built
        stated = {str(row[0]).casefold(): row[1] for row in summary_rows(source, rows)}
        key = next(k for k in stated if "requirement ids" in k)
        assert int(stated[key]) == len({r.rid for r in source.requirements})

    def test_the_row_count_matches_the_sheet_it_summarises(self, built) -> None:
        source, rows = built
        stated = {str(row[0]).casefold(): row[1] for row in summary_rows(source, rows)}
        key = next(k for k in stated if "row status counts" in k)
        assert int(stated[key]) == len(rows)


class TestTheEvidenceItemsAreComputedNow:
    """§1A's six items, no longer `_PENDING` -- read off the cache Task 6
    connects `option_rows` to."""

    def test_with_no_cache_every_item_still_states_unresolved(self, built) -> None:
        """A summary built with no cache in scope has nothing to compute
        these from, and a zero here would be indistinguishable from a
        measured count of zero."""
        source, rows = built
        stated = {str(row[0]).casefold(): row[1] for row in summary_rows(source, rows)}
        for wanted in (
            "capability mode",
            "approval-free searches",
            "accessible source retrievals",
            "canonical domains",
            "research-budget extensions",
        ):
            key = next(k for k in stated if wanted in k)
            assert stated[key] == UNRESOLVED, wanted

    def test_a_filled_cache_states_real_counts(self, built) -> None:
        from decimal import Decimal  # noqa: PLC0415

        from pharma_layout.vendor.clusters import cluster_of  # noqa: PLC0415
        from pharma_layout.vendor.model import VendorModel  # noqa: PLC0415

        source, rows = built
        key = cluster_of(source.requirements[0]).key
        researched = VendorModel(
            rank=1,
            model="M-1",
            manufacturer="Maker",
            cost_inr=1_000_000,
            market_rating=Decimal("4.0"),
            capacity_display="500 vials/hour",
            throughput_per_hour=Decimal(500),
            throughput_unit="vials",
            production_per_hour=Decimal(500),
            throughput_limited=True,
            evidence_level="E1",
            source_url="https://maker.test/m-1",
            source_domain="maker.test",
            source_status="OK",
        )
        blocked = VendorModel(
            rank=2,
            model="M-2",
            manufacturer="Maker Two",
            cost_inr=1_500_000,
            market_rating=Decimal("4.0"),
            capacity_display="500 vials/hour",
            throughput_per_hour=Decimal(500),
            throughput_unit="vials",
            production_per_hour=Decimal(500),
            throughput_limited=True,
            evidence_level="E5",
            source_status="SOURCE_BLOCKED",
        )
        cache = VendorCache(entries={key: [researched, blocked]})
        stated = {
            str(row[0]).casefold(): row[1]
            for row in summary_rows(source, rows, cache=cache)
        }

        mode_key = next(k for k in stated if "capability mode" in k)
        assert stated[mode_key] == "SAFE_LOCAL + SAFE_RESEARCH"

        searches_key = next(k for k in stated if "approval-free searches" in k)
        assert int(stated[searches_key]) >= 1

        retrievals_key = next(k for k in stated if "accessible source retrievals" in k)
        assert int(stated[retrievals_key]) >= 1

        domains_key = next(k for k in stated if "canonical domains" in k)
        assert int(stated[domains_key]) >= 1

        events_key = next(k for k in stated if "source_blocked" in k)
        assert int(stated[events_key]) >= 1

    def test_a_cluster_over_the_shortlist_is_a_research_budget_extension(
        self, built
    ) -> None:
        """§7's shortlist is at most four; a migrated cluster three old
        entries reached can carry more, and that is what an extension is."""
        from decimal import Decimal  # noqa: PLC0415

        from pharma_layout.vendor.clusters import cluster_of  # noqa: PLC0415
        from pharma_layout.vendor.model import VendorModel  # noqa: PLC0415

        source, rows = built
        key = cluster_of(source.requirements[0]).key
        models = [
            VendorModel(
                rank=n,
                model=f"M-{n}",
                manufacturer=f"Maker-{n}",
                cost_inr=1_000_000,
                market_rating=Decimal("4.0"),
                capacity_display="500 vials/hour",
                throughput_per_hour=Decimal(500),
                throughput_unit="vials",
                production_per_hour=Decimal(500),
                throughput_limited=True,
            )
            for n in range(1, 6)
        ]
        cache = VendorCache(entries={key: models})
        stated = {
            str(row[0]).casefold(): row[1]
            for row in summary_rows(source, rows, cache=cache)
        }
        key_row = next(k for k in stated if "research-budget extensions" in k)
        assert int(stated[key_row]) >= 1


class TestNothingIsPendingAnyMore:
    """§4's structures, §9's rejections, §10's unit cases, §12's row statuses
    and §14's release tally were the last deferred lines. Stage C4 computes
    them all."""

    def test_the_pending_table_is_gone(self) -> None:
        import pharma_layout.vendor.runsummary as module  # noqa: PLC0415

        assert not hasattr(module, "_PENDING")

    def test_every_section_c_item_is_stated(self, built) -> None:
        source, rows = built
        stated = {str(row[0]) for row in summary_rows(source, rows)}
        for item in (
            "Requirement structure classification",
            "Hard-gate rejections",
            "Composite configurations",
            "Capacity-unit unresolved cases",
            "Provisional rows",
            "Not-ready rows",
            "Facility Input Release Status",
        ):
            assert item in stated, item

    def test_the_release_status_is_a_tally_not_one_word(self, built) -> None:
        """A plant has many configurations; stating the worst of them as though
        it were a fact about all of them reads as a decision somebody made."""
        source, rows = built
        stated = {str(row[0]): str(row[1]) for row in summary_rows(source, rows)}
        found = stated["Facility Input Release Status"]
        assert any(ch.isdigit() for ch in found), found

    def test_the_structure_tally_is_stated_per_structure(self, built) -> None:
        """"90" answers nothing a reader wanted to know; which of §4's five the
        register fell into is the whole point of classifying it."""
        source, rows = built
        stated = {str(row[0]): str(row[1]) for row in summary_rows(source, rows)}
        tally = stated["Requirement structure classification"]
        assert "SINGLE" in tally
        assert any(ch.isdigit() for ch in tally)

    def test_rejections_are_counted_not_guessed(self, built) -> None:
        """A cache that established no gate rejects nothing -- unresolved is not
        rejected, and reporting it as such would invent a purchasing finding."""
        source, rows = built
        stated = {str(row[0]): str(row[1]) for row in summary_rows(source, rows)}
        assert stated["Hard-gate rejections"] == "0"
