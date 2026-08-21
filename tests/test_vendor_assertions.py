"""Step 3 §16 -- the twenty-one assertions, and §19's release text.

An assertion that cannot yet be evaluated fails and says what it is waiting for.
The alternative -- passing, or being absent from the table -- is a release that
claims a control it does not have, which is the single thing §21's regression
lock exists to stop.
"""

from __future__ import annotations

from dataclasses import replace
from decimal import Decimal
from pathlib import Path

import pytest

from pharma_layout.matrix.combine import combine
from pharma_layout.matrix.plantsource import read_plant
from pharma_layout.matrix.release import write_release
from pharma_layout.vendor.assertions import (
    FAIL_TEXT,
    PARTIAL_TEXT,
    PASS_TEXT,
    a11,
    check_all,
    release_text,
)
from pharma_layout.vendor.evidence import UNSTATED
from pharma_layout.vendor.options import OPTION_COLUMNS, cluster_for, option_rows
from pharma_layout.vendor.vendors import VendorCache

_RULES = {"sip": {"cycle_equipment": []}, "em": {"grade_a_prefixes": []}}


def _spec_texts() -> dict[str, str]:
    """§19's three sentences, read out of the committed script."""
    body = Path("docs/scripts/step-3-vendor-listing.md").read_text()
    section = body.split("## 19. Success / Partial / Fail Text")[1]
    found = {}
    for name in ("PASS", "PARTIAL", "FAIL"):
        line = next(ln for ln in section.splitlines() if ln.startswith(f"{name}:"))
        found[name] = line.split('"', 1)[1].rsplit('"', 1)[0]
    return found


@pytest.fixture
def built(tracked_matrix: Path, tmp_path: Path):
    em2 = write_release(combine(tracked_matrix), tmp_path / "em2.xlsx", rules=_RULES).path
    source = read_plant(em2)
    return source, option_rows(source, VendorCache(), config=None)


@pytest.fixture
def source(tracked_matrix: Path, tmp_path: Path):
    em2 = write_release(combine(tracked_matrix), tmp_path / "em2.xlsx", rules=_RULES).path
    return read_plant(em2)


class TestTheTable:
    def test_it_holds_all_twenty_one_in_order(self, built) -> None:
        found = check_all(*built)
        assert [a.aid for a in found] == [f"A{n}" for n in range(1, 22)]

    def test_the_shape_assertions_pass(self, built) -> None:
        """A1, A2, A3, A11, A13-A16 and A21 are decided by the output's own
        shape, which this stage produces in full."""
        found = {a.aid: a for a in check_all(*built)}
        for aid in ("A1", "A2", "A3", "A11", "A13", "A14", "A15", "A16", "A21"):
            assert found[aid].passed, (aid, found[aid].detail)

    def test_the_evidence_assertions_fail_and_name_what_they_need(self, built) -> None:
        """A8, A9, A12 and A17 need judgements Stage C4 makes. Passing them now
        would be the release claiming a control it does not have.

        A4 is not among them any more, and neither are A6, A7 and A10: all four
        are real since Stage C3. On `built`'s empty cache the three C3 ones pass
        vacuously -- nothing is released for them to catch -- which is what
        `TestA6PassesVacuouslyAndSaysSo` pins."""
        found = {a.aid: a for a in check_all(*built)}
        for aid in ("A8", "A9", "A12", "A17"):
            assert not found[aid].passed, aid
            assert "§" in found[aid].detail, (aid, found[aid].detail)


class TestTheReleaseText:
    def test_the_three_are_the_scripts_sentences_verbatim(self) -> None:
        spec = _spec_texts()
        assert spec["PASS"] == PASS_TEXT
        assert spec["PARTIAL"] == PARTIAL_TEXT
        assert spec["FAIL"] == FAIL_TEXT

    def test_this_stage_releases_partial(self, built) -> None:
        """§19: PARTIAL is "permitted when all unresolved/provisional items are
        visible". They are -- every unfilled column states UNRESOLVED and every
        deferred assertion names its section."""
        assert release_text(check_all(*built)) == PARTIAL_TEXT

    def test_a_zero_row_output_is_a_fail(self, built) -> None:
        """§19: FAIL applies to "a successful zero-row output". A14 is where
        that is caught and it is blocking."""
        source, _rows = built
        assert release_text(check_all(source, [])) == FAIL_TEXT

    def test_a_broken_stable_identity_is_a_fail(self, built) -> None:
        """§19: FAIL applies to broken traceability. A2 is blocking."""
        source, rows = built
        at = OPTION_COLUMNS.index("Equipment Requirement ID")
        damaged = [list(row) for row in rows]
        damaged[0][at] = "ER-NOT-A-REQUIREMENT"
        assert release_text(check_all(source, damaged)) == FAIL_TEXT


class TestTheAssertionsAreRealNow:
    def _cache(self, key: str, **overrides: object):
        from pharma_layout.vendor.model import VendorCache, VendorModel  # noqa: PLC0415

        fields = {
            "rank": 1,
            "model": "M-1",
            "manufacturer": "Maker",
            "cost_inr": 1_000_000,
            "market_rating": Decimal("4.0"),
            "capacity_display": "500 vials/hour",
            "throughput_per_hour": Decimal(500),
            "throughput_unit": "vials",
            "production_per_hour": Decimal(500),
            "throughput_limited": True,
            "evidence_level": "E1",
            "source_url": "https://maker.test/m-1",
            "source_status": "OK",
            "model_availability": "current",
            "dimension_source": "manufacturer datasheet",
        }
        fields.update(overrides)
        first = VendorModel(**fields)
        second = replace(first, rank=2)
        return VendorCache(entries={key: [first, second]})

    def _full_cache(self, source):
        from pharma_layout.vendor.model import VendorCache  # noqa: PLC0415

        entries: dict[str, list] = {}
        for requirement in source.requirements:
            key = cluster_for(source, requirement)
            entries[key] = self._cache(key).entries[key]
        return VendorCache(entries=entries)

    def _unstated_cache(self, source):
        from pharma_layout.vendor.model import VendorCache  # noqa: PLC0415

        entries: dict[str, list] = {}
        for requirement in source.requirements:
            key = cluster_for(source, requirement)
            entries[key] = self._cache(key, evidence_level=UNSTATED).entries[key]
        return VendorCache(entries=entries)

    def test_a4_passes_over_evidence_that_states_itself(self, source) -> None:
        """A4 PRIMARY EVIDENCE: "Every named emitted manufacturer/model has
        traceable evidence from the strongest approval-free source available"."""
        rows = option_rows(source, self._full_cache(source), config=None)
        found = {a.aid: a for a in check_all(source, rows)}
        assert found["A4"].passed, found["A4"].detail

    def test_a4_fails_over_a_legacy_cache_that_states_none(self, source) -> None:
        """The 94 tracked answers were never asked where their figures came
        from. A4 is the assertion that catches exactly that, and a migration
        that stamped a level onto them would have defeated it."""
        rows = option_rows(source, self._unstated_cache(source), config=None)
        found = {a.aid: a for a in check_all(source, rows)}
        assert not found["A4"].passed
        assert "UNSTATED" in found["A4"].detail

    def test_a5_fails_where_a_model_is_named_with_no_evidence_at_all(
        self, source
    ) -> None:
        """A5 AUTHENTICITY: "No manufacturer/model, dimension, capacity,
        clearance, cost or second choice is fabricated." A named model resting
        on nothing is the shape a fabrication takes."""
        rows = option_rows(source, self._unstated_cache(source), config=None)
        found = {a.aid: a for a in check_all(source, rows)}
        assert not found["A5"].passed

    def test_a18_to_a20_read_the_recorded_capability_map(self, source) -> None:
        """Not a probe. The run that researched is over; what it recorded is
        the only evidence of how it behaved."""
        rows = option_rows(source, self._full_cache(source), config=None)
        found = {a.aid: a for a in check_all(source, rows)}
        for aid in ("A18", "A19", "A20"):
            assert found[aid].passed, (aid, found[aid].detail)


class TestA11UnderSectionThirteensCeiling:
    """§13 makes two Choices a ceiling conditioned on verification, so A11's
    question changed: not "does every key have two", but "does a single Choice
    say why it is single"."""

    def _keyed(self, rows, key_at=(1, 2, 3)):
        head = tuple(rows[0][n] for n in key_at)
        return [r for r in rows if tuple(r[n] for n in key_at) == head]

    def _blank_flags(self, rows):
        at = OPTION_COLUMNS.index("Status / Flags")
        return [tuple("" if n == at else v for n, v in enumerate(r)) for r in rows]

    def test_both_slots_unresolved_still_passes(self, source) -> None:
        """The unresearched case: two slots, neither claiming a model. A1
        reports the gap; A11 has nothing to object to."""
        rows = option_rows(source, VendorCache(), config=None)
        assert a11(source, rows)[0] is True

    def test_a_flagged_single_choice_passes(self, source) -> None:
        rows = option_rows(source, VendorCache(), config=None)
        group = self._keyed(rows)
        at = OPTION_COLUMNS.index("Status / Flags")
        flagged = tuple(
            "ONLY_ONE_VERIFIED_CHOICE" if n == at else v for n, v in enumerate(group[0])
        )
        assert a11(source, [flagged])[0] is True

    def test_an_unflagged_single_choice_fails(self, source) -> None:
        rows = option_rows(source, VendorCache(), config=None)
        bare = self._blank_flags(self._keyed(rows))[:1]
        passed, detail = a11(source, bare)
        assert passed is False
        assert "ONLY_ONE_VERIFIED_CHOICE" in detail

    def test_two_choices_naming_one_model_fails(self, source) -> None:
        """§16's A5 -- "no second choice is fabricated" -- seen from the sheet."""
        rows = option_rows(source, VendorCache(), config=None)
        group = self._keyed(rows)
        at = OPTION_COLUMNS.index("Equipment Model Name")
        same = [tuple("M-1" if n == at else v for n, v in enumerate(r)) for r in group]
        passed, detail = a11(source, same)
        assert passed is False
        assert "same model" in detail

    def test_more_than_two_choices_fails(self, source) -> None:
        rows = option_rows(source, VendorCache(), config=None)
        group = self._keyed(rows)
        passed, detail = a11(source, [*group, group[0]])
        assert passed is False
        assert "at most two" in detail


class TestA6PassesVacuouslyAndSaysSo:
    """§9's gates cannot release a candidate the cache never described, so on a
    cache that answered no gate A6's "every released Choice passes" is true of
    an empty set.

    That is the correct report and not a defect -- but a reader seeing PASS
    would otherwise conclude the gates were satisfied, so the detail line states
    what the pass rests on. This is the plan's stated risk, pinned."""

    def test_it_passes_with_nothing_released(self, built) -> None:
        found = {a.aid: a for a in check_all(*built)}
        assert found["A6"].passed is True

    def test_the_detail_names_the_released_count(self, built) -> None:
        found = {a.aid: a for a in check_all(*built)}
        assert "0 released" in found["A6"].detail

    def test_a7_and_a10_state_what_they_counted(self, built) -> None:
        found = {a.aid: a for a in check_all(*built)}
        assert "composite configuration" in found["A7"].detail
        assert "multi-unit row" in found["A10"].detail
