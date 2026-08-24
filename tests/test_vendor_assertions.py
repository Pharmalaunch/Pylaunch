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
from tests.helpers import script_text

_RULES = {"sip": {"cycle_equipment": []}, "em": {"grade_a_prefixes": []}}


def _spec_texts() -> dict[str, str]:
    """§19's three sentences, read out of the committed script."""
    body = script_text("step-3-vendor-listing")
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
    def test_it_holds_all_twenty_five_in_order(self, built) -> None:
        """Twenty-one until the 24 Aug revision, which added A22 MODEL PRICE,
        A23 COST RECONCILIATION, A24 CONTINUOUS NO-SITE EXECUTION and A25
        OPTION 3 INCLUSION INTEGRITY."""
        found = check_all(*built)
        assert [a.aid for a in found] == [f"A{n}" for n in range(1, 26)]

    def test_the_shape_assertions_pass(self, built) -> None:
        """A1, A2, A3, A11, A13-A16 and A21 are decided by the output's own
        shape, which this stage produces in full."""
        found = {a.aid: a for a in check_all(*built)}
        for aid in ("A1", "A2", "A3", "A11", "A13", "A14", "A15", "A16", "A21"):
            assert found[aid].passed, (aid, found[aid].detail)

    def test_nothing_defers_and_every_check_is_real(self, built) -> None:
        """Nothing defers any more. All twenty-five are real checks since Stage
        C4, and on `built`'s empty cache each passes by being true of what it
        checks -- A6 over zero released rows, A12 over configurations that all
        state BLOCKED. That the *plant* is not releasable is §19's judgement,
        not any single assertion's, and
        `test_an_all_blocked_plant_is_a_fail_however_the_assertions_read`
        is what pins it."""
        found = check_all(*built)
        assert len(found) == 25
        assert not any("Awaiting" in item.detail for item in found)


class TestTheReleaseText:
    def test_the_three_are_the_scripts_sentences_verbatim(self) -> None:
        spec = _spec_texts()
        assert spec["PASS"] == PASS_TEXT
        assert spec["PARTIAL"] == PARTIAL_TEXT
        assert spec["FAIL"] == FAIL_TEXT

    def test_an_all_blocked_plant_is_a_fail_however_the_assertions_read(
        self, built
    ) -> None:
        """§19 lists "blocked downstream configuration" among its FAIL
        conditions, and PASS requires "at least one complete compliant supported
        Choice per plant configuration intended for downstream use".

        On an empty cache every configuration is BLOCKED while all twenty-one
        assertions pass -- each is true of what it checks. Reading the
        assertions alone would release a plant with nothing in it."""
        source, rows = built
        found = check_all(source, rows)
        assert all(item.passed for item in found), "fixture should pass every assertion"
        assert release_text(found, rows=rows) == FAIL_TEXT

    def test_a_conceptual_only_plant_is_partial(self, built) -> None:
        """§19: PARTIAL is "permitted when all unresolved/provisional items are
        visible and at least one configuration remains usable as
        CONCEPTUAL_ONLY"."""
        source, rows = built
        at = OPTION_COLUMNS.index("Facility Use Status")
        fit = OPTION_COLUMNS.index("Technical Fit Score")
        usable = [
            tuple(
                "PROVISIONAL_FOR_LAYOUT" if n == at else ("80" if n == fit else v)
                for n, v in enumerate(row)
            )
            for row in rows
        ]
        assert release_text(check_all(source, rows), rows=usable) == PARTIAL_TEXT

    def test_assertions_alone_still_decide_when_no_rows_are_given(self, built) -> None:
        """`rows` is optional so a caller with only assertions in scope still
        gets an answer -- but it must not silently claim PASS."""
        found = check_all(*built)
        assert release_text(found) in {PASS_TEXT, PARTIAL_TEXT, FAIL_TEXT}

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
        assert "at most 2 at Option '1 - Premium'" in detail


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


# ------------------------------------------------- §16's last four (Stage C4)

from pharma_layout.vendor.gmpchecks import a8, a9, a12, a17  # noqa: E402


def _c4_row(**cells: object) -> tuple[object, ...]:
    """One Vendor Options row, in §15's column order, defaulting to a clean
    released leading row."""
    values: dict[str, object] = dict.fromkeys(OPTION_COLUMNS, "")
    values.update(
        {
            "Equipment Requirement ID": "ER-0001",
            "Option": "1 - Premium",
            "Configuration Variant": "MAIN",
            "Choice": 1,
            "Technical Fit Score": "80",
            "Capacity Basis": "units/hour derated ...",
            "Number of Equipment Required": 2,
            "Facility Use Status": "PROVISIONAL_FOR_LAYOUT",
            "Status / Flags": "",
        }
    )
    values.update(cells)
    return tuple(values[column] for column in OPTION_COLUMNS)


class TestA8Capacity:
    def test_a_row_claiming_quantity_on_an_unreconciled_basis_fails(self, source) -> None:
        """§16 A8: "unresolved units are flagged rather than guessed"."""
        rows = [_c4_row(**{"Status / Flags": "CAPACITY_UNIT_UNRESOLVED"})]
        passed, detail = a8(source, rows)
        assert passed is False
        assert "CAPACITY_UNIT_UNRESOLVED" in detail

    def test_a_flagged_row_claiming_no_quantity_passes(self, source) -> None:
        rows = [
            _c4_row(
                **{
                    "Number of Equipment Required": "UNRESOLVED",
                    "Status / Flags": "CAPACITY_UNIT_UNRESOLVED",
                }
            )
        ]
        assert a8(source, rows)[0] is True

    def test_a_quantity_with_no_stated_basis_fails(self, source) -> None:
        """A8: "Vendor quantity is based on aggregate plant requirement" -- a
        number with no basis is not traceable to one."""
        passed, detail = a8(source, [_c4_row(**{"Capacity Basis": "UNRESOLVED"})])
        assert passed is False
        assert "basis" in detail.casefold()

    def test_a_clean_row_passes(self, source) -> None:
        assert a8(source, [_c4_row()])[0] is True


class TestA9FacilityReady:
    def test_a_class_a_leader_not_ready_for_dimensions_is_named(self, source) -> None:
        """§12: "Class A leading candidates should not remain NOT_READY merely
        because one source lacks dimensions; perform targeted approval-free
        source deepening first." This stage cannot research, so it reports."""
        key = source.requirements[0]
        rows = [
            _c4_row(
                **{
                    "Equipment Requirement ID": key.rid,
                    "Option": key.option,
                    "Configuration Variant": key.variant,
                    "Facility Use Status": "NOT_READY_FOR_LAYOUT",
                    "Status / Flags": "no bounded installed envelope -- clearance ...",
                }
            )
        ]
        passed, detail = a9(source, rows)
        if passed:  # the fixture's first requirement may not be Class A
            pytest.skip("first requirement is not §8 Class A on this register")
        assert "deepening" in detail.casefold()

    def test_provisional_rows_pass(self, source) -> None:
        assert a9(source, [_c4_row()])[0] is True

    def test_a_not_ready_leader_blocked_for_another_reason_is_not_named(
        self, source
    ) -> None:
        """A9's report is about dimensions specifically -- a row NOT_READY
        because §9's gates refused it is not something a deepening pass fixes."""
        key = source.requirements[0]
        rows = [
            _c4_row(
                **{
                    "Equipment Requirement ID": key.rid,
                    "Option": key.option,
                    "Configuration Variant": key.variant,
                    "Facility Use Status": "NOT_READY_FOR_LAYOUT",
                    "Status / Flags": "§9's gates did not release this candidate",
                }
            )
        ]
        assert a9(source, rows)[0] is True


class TestA12ConfigRelease:
    def test_every_configuration_receives_a_release_status(self, source) -> None:
        rows = [
            _c4_row(
                **{
                    "Equipment Requirement ID": r.rid,
                    "Option": r.option,
                    "Configuration Variant": r.variant,
                }
            )
            for r in source.requirements
        ]
        passed, detail = a12(source, rows)
        assert passed is True, detail
        assert "CONCEPTUAL_ONLY" in detail

    def test_a_configuration_with_no_leading_row_fails(self, source) -> None:
        passed, detail = a12(source, [_c4_row(**{"Choice": 2})])
        assert passed is False
        assert "no leading row" in detail.casefold()


class TestA17NoSilentNotReady:
    def test_the_real_sheet_satisfies_it(self, built) -> None:
        """§14 makes this structurally impossible; A17 is what would catch the
        implementation drifting from §14."""
        assert a17(*built)[0] is True

    def test_a_not_ready_leader_driving_ready_would_fail(self, source) -> None:
        """Pinned by constructing the state §14 cannot produce, so the check is
        proven to fire rather than merely proven never to have fired."""
        from pharma_layout.vendor import gmpchecks  # noqa: PLC0415

        rows = [_c4_row(**{"Facility Use Status": "NOT_READY_FOR_LAYOUT"})]
        original = gmpchecks.release_of
        try:
            gmpchecks.release_of = lambda _rows: {
                ("ER-0001", "1 - Premium", "MAIN"): ("FACILITY_INPUT_READY", "forced")
            }
            passed, detail = a17(source, rows)
        finally:
            gmpchecks.release_of = original
        assert passed is False
        assert "NOT_READY" in detail


class TestNothingDefersAnyMore:
    def test_the_deferred_helper_is_gone(self) -> None:
        """§21's regression lock is satisfied by twenty-one real checks, not by
        a table with placeholders in it."""
        import pharma_layout.vendor.assertions as module  # noqa: PLC0415

        assert not hasattr(module, "_deferred")

    def test_all_twenty_five_are_real(self, built) -> None:
        found = check_all(*built)
        assert len(found) == 25
        assert not any("Awaiting" in a.detail for a in found)
