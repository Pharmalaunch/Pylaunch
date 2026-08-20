"""Step 2 §7 -- Tab 1, the plant equipment purchasing driver.

The assertion that matters most here is the one about what is absent. §0 says
Tab 1 "is not a drug register", and A3 makes that testable: no product identity,
in a column name or in a cell.
"""

from __future__ import annotations

from pathlib import Path

import pytest

from pharma_layout.matrix.assertions import check_all
from pharma_layout.matrix.checks import _COUNTED, CAPACITY_STATUSES
from pharma_layout.matrix.combine import (
    COMBINED_TAB,
    SUMMARY_TAB,
    Combined,
    combine,
    sheets,
)
from pharma_layout.matrix.identity import GMP_FIELDS, assign_identity, source_record_ids
from pharma_layout.matrix.plant import PLANT_COLUMNS, plant_rows

_RULES = {
    "sip": {"cycle_equipment": []},
    "em": {"grade_a_prefixes": []},
    "hvac": {"label": "DESIGN BASIS"},
}

_COLS = ("Drug Name", "Dosage Form", "Option (1/2/3)", "Manufacturing Stage",
         "Manufacturing Operation", "Process Sequence Number", "Equipment Category",
         "Equipment Name", "Equipment Function", "Automation Level", "PLC Required",
         "SCADA Compatible", "Validation Requirement", "IQ/OQ/PQ Required",
         "Calibration Requirement", "Regulatory References", "Engineering Notes",
         "Number of Equipment Required", "Daily Production", "Equipment Capacity",
         *GMP_FIELDS)


@pytest.fixture
def plant_fixture():
    index = {name: position for position, name in enumerate(_COLS)}
    rows = []
    for option, level in (("1 - Premium", "Fully Automated"),
                          ("2 - Budget", "Semi-Automated (PLC-Assisted / RABS)"),
                          ("3 - Lowest-cost", "Manual (Operator-Controlled)")):
        values = {name: f"{name}-value" for name in _COLS}
        values.update({
            "Drug Name": "Artesunate", "Option (1/2/3)": option,
            "Manufacturing Operation": "Aseptic Filling", "Process Sequence Number": "10",
            "Equipment Category": "Vial Filling System", "Automation Level": level,
            "Equipment Name": f"{level} Vial Filling System",
            "Number of Equipment Required": "2", "Daily Production": "33000",
        })
        rows.append(tuple(values[name] for name in _COLS))
    return rows, index, source_record_ids(rows)


class TestTheColumnList:
    def test_it_is_the_thirty_two_the_script_names(self) -> None:
        assert len(PLANT_COLUMNS) == 32

    def test_sequence_number_is_first(self) -> None:
        """§7's column rule opens with it, and A3 checks it."""
        assert PLANT_COLUMNS[0] == "Sequence Number"

    def test_no_product_identity_column_exists(self) -> None:
        banned = {"drug name", "ingredient", "strength", "dosage form"}
        assert not {c.casefold() for c in PLANT_COLUMNS} & banned


class TestTheRows:
    def test_one_row_per_requirement_and_option(self, plant_fixture) -> None:
        rows, index, sids = plant_fixture
        built = plant_rows(rows, index, sids, _RULES)
        assert len(built) == 3          # one family, three Options
        assert {r[PLANT_COLUMNS.index("Equipment Requirement ID")] for r in built} == {"ER-0001"}

    def test_every_row_cites_its_source_records(self, plant_fixture) -> None:
        """§7 -- Source Record IDs are the audit link to Tab 2, and are what
        make product identity unnecessary in Tab 1."""
        rows, index, sids = plant_fixture
        built = plant_rows(rows, index, sids, _RULES)
        cited = built[0][PLANT_COLUMNS.index("Source Record IDs")]
        assert cited.startswith("SR-")

    def test_stages_and_processes_are_joined_and_deduplicated(self, plant_fixture) -> None:
        """§7 -- unique values in process order joined by " ; ", not repeated
        once per drug."""
        rows, index, sids = plant_fixture
        built = plant_rows(rows, index, sids, _RULES)
        served = built[0][PLANT_COLUMNS.index("Manufacturing Process(es) Served")]
        assert served.count(";") == 0   # one distinct process in the fixture

    def test_capacity_status_is_one_of_the_four_values(self, plant_fixture) -> None:
        rows, index, sids = plant_fixture
        built = plant_rows(rows, index, sids, _RULES)
        allowed = {
            "CALCULATED", "VENDOR_SIZING_REQUIRED", "UNIT_BASIS_UNRESOLVED", "SCHEDULING_REQUIRED",
        }
        assert {r[PLANT_COLUMNS.index("Capacity Calculation Status")] for r in built} <= allowed

    def test_no_cell_leaks_a_drug_name(self, plant_fixture) -> None:
        """A3 checks cells as well as headers -- §0 forbids product identity
        being "embedded in its equipment requirement text"."""
        rows, index, sids = plant_fixture
        built = plant_rows(rows, index, sids, _RULES)
        assert not any("Artesunate" in str(cell) for row in built for cell in row)


class TestControllerRulingR1:
    """R1: `normalise_sip` must run BEFORE grouping, feeding `assign_identity`
    via `sip_by_position` -- and the same normalised value must land in the
    row's `SIP Required` cell.

    The brief's own fixture sets ``cycle_equipment: []``, so `normalise_sip`
    never fires there and R1's wiring is never actually exercised by
    `TestTheRows`. This fixture uses a non-empty `cycle_equipment` so two rows
    -- one whose raw SIP text needs correcting, one that already states the
    corrected value -- are identical in every other GMP-tier field. If R1's
    wiring is missing (sip normalised only for display, or not fed into
    `assign_identity`), the two rows land in two different families with two
    different Equipment Requirement IDs and are never merged; this test would
    then see 2 built rows instead of 1, and would fail.
    """

    @pytest.fixture
    def autoclave_twins(self):
        index = {name: position for position, name in enumerate(_COLS)}
        base = dict.fromkeys(_COLS, "shared-value")
        base.update({
            "Drug Name": "Artesunate", "Option (1/2/3)": "1 - Premium",
            "Manufacturing Stage": "Sterilisation",
            "Manufacturing Operation": "Terminal Sterilisation",
            "Process Sequence Number": "10", "Equipment Category": "Autoclave",
            "Automation Level": "Fully Automated",
            "Equipment Name": "Fully Automated Autoclave System",
            "Equipment Function": "Sterilisation",
            "Number of Equipment Required": "1", "Daily Production": "100",
        })
        raw_yes = dict(base)
        raw_yes["SIP Required"] = "Yes"   # needs correcting: an autoclave runs a cycle, not SIP
        already_no = dict(base)
        already_no["SIP Required"] = "No"  # already states the corrected value
        rows = [
            tuple(raw_yes[name] for name in _COLS),
            tuple(already_no[name] for name in _COLS),
        ]
        rules = {"sip": {"cycle_equipment": ["autoclave"]}, "em": {"grade_a_prefixes": []},
                 "hvac": {"label": ""}}
        return rows, index, source_record_ids(rows), rules

    def test_the_normalised_twin_and_the_already_correct_row_merge(self, autoclave_twins) -> None:
        rows, index, sids, rules = autoclave_twins
        built = plant_rows(rows, index, sids, rules)
        assert len(built) == 1
        cited = built[0][PLANT_COLUMNS.index("Source Record IDs")]
        assert cited == "SR-000001 ; SR-000002"

    def test_the_merged_row_shows_the_normalised_sip_not_the_raw_yes(self, autoclave_twins) -> None:
        rows, index, sids, rules = autoclave_twins
        built = plant_rows(rows, index, sids, rules)
        assert built[0][PLANT_COLUMNS.index("SIP Required")] == "No"


class TestUniqueJoinDeduplication:
    """Fix round 1, Finding 1: `test_stages_and_processes_are_joined_and_
    deduplicated` (above) never exercises `dict.fromkeys` -- `autoclave_twins`
    has identical stage/operation across its two members, and `plant_fixture`
    splits into three single-member Option groups, so the join's dedup step
    could be deleted entirely and every existing test would still pass.

    This fixture puts three members in one Requirement's one Option group
    (same family key, same Option, differing only in Manufacturing Stage and
    Manufacturing Operation), with one repeated value planted in each column,
    so a join that skipped `dict.fromkeys` would produce a visibly longer
    string than a join that used it.
    """

    @pytest.fixture
    def three_stage_members(self):
        index = {name: position for position, name in enumerate(_COLS)}
        base = dict.fromkeys(_COLS, "shared-value")
        base.update({
            "Drug Name": "Artesunate", "Option (1/2/3)": "1 - Premium",
            "Process Sequence Number": "10", "Equipment Category": "Vial Filling System",
            "Automation Level": "Fully Automated",
            "Equipment Name": "Fully Automated Vial Filling System",
            "Equipment Function": "Filling",
            "Number of Equipment Required": "1", "Daily Production": "100",
        })
        # Stage repeats (A, B); Operation repeats (B, C) -- one repeat per column,
        # so each column's dedup is checked independently of the other's.
        overrides = (
            {"Manufacturing Stage": "Formulation", "Manufacturing Operation": "Mixing"},
            {"Manufacturing Stage": "Formulation", "Manufacturing Operation": "Filling"},
            {"Manufacturing Stage": "Packaging", "Manufacturing Operation": "Filling"},
        )
        rows = []
        for override in overrides:
            values = dict(base)
            values.update(override)
            rows.append(tuple(values[name] for name in _COLS))
        return rows, index, source_record_ids(rows)

    def test_repeated_stage_and_operation_values_collapse_to_one_entry(
        self, three_stage_members
    ) -> None:
        """Fails if `_unique_join` stopped deduplicating: without
        `dict.fromkeys`, the three-member join would read
        "Formulation ; Formulation ; Packaging" (stage) and
        "Mixing ; Filling ; Filling" (operation) instead of the two distinct
        values each column actually has."""
        rows, index, sids = three_stage_members
        built = plant_rows(rows, index, sids, _RULES)
        assert len(built) == 1
        stages = built[0][PLANT_COLUMNS.index("Manufacturing Stage(s)")]
        served = built[0][PLANT_COLUMNS.index("Manufacturing Process(es) Served")]
        assert stages == "Formulation ; Packaging"
        assert served == "Mixing ; Filling"


class TestTheSummaryTab:
    """§9 -- the Summary Tab reports what the grouping did.

    **Four of §9's six counts land here, not all six.** `source rows`,
    `requirement families`, `shared requirements` and `dedicated requirements`
    are facts about the grouping this workbook performed, and `sheets()` can
    derive every one of them from the `Combined` it is handed. `vendor sizing
    required` and `gmp normalisations` describe Tab 1's `Capacity Calculation
    Status` and §6's notes -- both produced by `plant_rows`, which needs the
    rules pack `sheets()` has no route to, and both describing a Tab 1 that is
    not wired into the workbook yet (controller ruling R16). Reporting
    "gmp normalisations: 12" over a Tab 1 showing none would be exactly the
    failure-that-looks-like-success §9's last line exists to prevent, so those
    two arrive with the wiring, in the re-key plan, where they become true.
    """

    def test_it_reports_the_counts_it_can_stand_behind(self, tracked_matrix: Path) -> None:
        """A summary missing one of these is how a grouping nobody checked
        reaches a purchase decision unnoticed."""
        result = combine(tracked_matrix)
        summary = next(s for s in sheets(result) if s.title == SUMMARY_TAB)
        stated = {str(row[0]).casefold() for row in summary.rows}
        for wanted in (
            "source rows",
            "requirement families",
            "per-option configurations",
            "shared requirements",
            "dedicated requirements",
        ):
            assert any(wanted in item for item in stated), wanted

    def test_configurations_count_the_option_rows_tab_one_will_hold(
        self, tracked_matrix: Path
    ) -> None:
        """§9's "per-Option configurations" is one per requirement per Option
        it appears under -- which is exactly the row `plant_rows` emits, so the
        two are checked against each other rather than each against a number
        typed here."""
        result = combine(tracked_matrix)
        index = {name: position for position, name in enumerate(result.source_columns)}
        built = plant_rows(result.all_rows, index, source_record_ids(result.all_rows), _RULES)
        summary = next(s for s in sheets(result) if s.title == SUMMARY_TAB)
        stated = {str(row[0]).casefold(): row[1] for row in summary.rows}
        assert stated["per-option configurations"] == len(built)
        assert stated["per-option configurations"] >= stated["requirement families"]

    def test_the_three_section_eight_labels_still_lead_verbatim(
        self, tracked_matrix: Path
    ) -> None:
        """§8 fixes their spelling and Step 3 has read them since. §9's rows
        are appended beneath, never interleaved."""
        result = combine(tracked_matrix)
        summary = next(s for s in sheets(result) if s.title == SUMMARY_TAB)
        assert [str(row[0]) for row in summary.rows[:3]] == [
            "Total records processed in input file",
            "Total rows combined:",
            "Total rows not combined:",
        ]

    def test_the_families_counted_are_the_ones_assign_identity_finds(
        self, tracked_matrix: Path
    ) -> None:
        """The count has to come from the grouping rather than from a second
        rule spelled here, or the summary can disagree with the register it
        describes."""
        result = combine(tracked_matrix)
        index = {name: position for position, name in enumerate(result.source_columns)}
        expected = len(assign_identity(result.all_rows, index))
        summary = next(s for s in sheets(result) if s.title == SUMMARY_TAB)
        stated = {str(row[0]).casefold(): row[1] for row in summary.rows}
        assert stated["requirement families"] == expected
        assert expected > 0

    def test_shared_and_dedicated_partition_the_families(self, tracked_matrix: Path) -> None:
        """Every requirement is one or the other. A pair that does not add up
        means one was counted twice or not at all."""
        result = combine(tracked_matrix)
        summary = next(s for s in sheets(result) if s.title == SUMMARY_TAB)
        stated = {str(row[0]).casefold(): row[1] for row in summary.rows}
        assert (
            stated["shared requirements"] + stated["dedicated requirements"]
            == stated["requirement families"]
        )

    def test_a_dedicated_requirement_is_not_counted_shared_for_spanning_options(
        self, tracked_matrix: Path
    ) -> None:
        """Every family spans all three Options, so a count that read "more
        than one source row" as shared would report every requirement shared
        and none dedicated -- while Tab 1 wrote "Dedicated." on those same
        rows. Sharing is what happens *within* an Option, because that is what
        a purchase decision is made under."""
        result = combine(tracked_matrix)
        summary = next(s for s in sheets(result) if s.title == SUMMARY_TAB)
        stated = {str(row[0]).casefold(): row[1] for row in summary.rows}
        assert stated["dedicated requirements"] > 0

    def test_a_nonzero_input_never_reports_pass_with_no_rows(self) -> None:
        """§9's last line, and A12: "Do not report PASS when source records
        exist but either Tab 1 or Tab 2 has zero data rows." This is the
        failure that looks like success, so the zero-row workbook is built
        here rather than hoped for -- a real input can never produce it, which
        is exactly why the guard is untested unless it is constructed."""
        empty = Combined(
            columns=("Process Sequence Number", "type"),
            combined_rows=(),
            all_rows=(),
            processed=5,
            combined=5,
            not_combined=0,
        )
        summary = next(s for s in sheets(empty) if s.title == SUMMARY_TAB)
        verdict = {str(row[0]).casefold(): str(row[1]) for row in summary.rows}
        assert verdict["overall"] != "PASS"

    def test_a_workbook_with_rows_on_both_tabs_reports_pass(
        self, tracked_matrix: Path
    ) -> None:
        """The verdict has to be able to say PASS, or the row above proves
        nothing about the guard and only that the cell is never PASS."""
        result = combine(tracked_matrix)
        summary = next(s for s in sheets(result) if s.title == SUMMARY_TAB)
        verdict = {str(row[0]).casefold(): str(row[1]) for row in summary.rows}
        assert verdict["overall"] == "PASS"


class TestTheFourCapacityStatuses:
    """§7 names four values for `Capacity Calculation Status`.

    `_equipment_count` reached two of them, while `matrix/checks.py::a8` has
    been validating against all four -- so two of that assertion's branches
    could never fire, and a workbook could never say which of the two distinct
    reasons a count was unresolved.
    """

    def _members(self, *, counts, capacities, operations):
        index = {name: position for position, name in enumerate(_COLS)}
        rows = []
        for count, capacity, operation in zip(counts, capacities, operations, strict=True):
            values = {name: f"{name}-value" for name in _COLS}
            values.update({
                "Drug Name": "Artesunate", "Option (1/2/3)": "1 - Premium",
                "Manufacturing Stage": "Sterile Filling",
                "Manufacturing Operation": operation,
                "Process Sequence Number": "10",
                "Equipment Category": "Vial Filling System",
                "Automation Level": "Fully Automated",
                "Equipment Name": "Fully Automated Vial Filling System",
                "Equipment Function": "Filling",
                "Number of Equipment Required": count,
                "Equipment Capacity": capacity,
                "Daily Production": "1000",
            })
            rows.append(tuple(values[name] for name in _COLS))
        return rows, index, source_record_ids(rows)

    def _status(self, built):
        return built[0][PLANT_COLUMNS.index("Capacity Calculation Status")]

    def _quantity(self, built):
        return built[0][PLANT_COLUMNS.index("Conceptual Number of Equipment Required")]

    def test_agreed_numeric_counts_on_one_operation_are_calculated(self) -> None:
        rows, index, sids = self._members(
            counts=["2", "2"], capacities=["500", "500"], operations=["Filling", "Filling"]
        )
        assert self._status(plant_rows(rows, index, sids, _RULES)) == "CALCULATED"

    def test_disagreeing_counts_still_require_vendor_sizing(self) -> None:
        rows, index, sids = self._members(
            counts=["2", "3"], capacities=["500", "500"], operations=["Filling", "Filling"]
        )
        assert self._status(plant_rows(rows, index, sids, _RULES)) == "VENDOR_SIZING_REQUIRED"

    def test_an_unreconcilable_capacity_basis_is_reported_as_such(self) -> None:
        """Counts agree, but one member states its capacity in words. A count
        agreed across two bases that cannot be compared is a coincidence, not a
        calculation, and §7 has a value that says exactly that."""
        rows, index, sids = self._members(
            counts=["2", "2"],
            capacities=["500 vials/h", "batch-sized"],
            operations=["Filling", "Filling"],
        )
        built = plant_rows(rows, index, sids, _RULES)
        assert self._status(built) == "UNIT_BASIS_UNRESOLVED"
        assert self._quantity(built) == "TBD-VENDOR-SIZING", (
            "a count reached over two bases that cannot be compared is not a quantity "
            "anybody may purchase against, so no figure is published"
        )

    def test_the_same_figure_on_two_unit_spellings_still_calculates(self) -> None:
        """"500 vials/h" and "500 units/hr" state one figure. Refusing to
        reconcile them would report an unresolved basis over an agreement."""
        rows, index, sids = self._members(
            counts=["2", "2"],
            capacities=["500 vials/h", "500 units/hr"],
            operations=["Filling", "Filling"],
        )
        assert self._status(plant_rows(rows, index, sids, _RULES)) == "CALCULATED"

    def test_one_unit_serving_two_operations_needs_a_scheduling_study(self) -> None:
        """§7's fourth value. Two operations on one machine within one Option is
        a changeover question no arithmetic on the row can answer."""
        rows, index, sids = self._members(
            counts=["2", "2"], capacities=["500", "500"], operations=["Filling", "Sealing"]
        )
        built = plant_rows(rows, index, sids, _RULES)
        assert self._status(built) == "SCHEDULING_REQUIRED"
        assert self._quantity(built) == "2", (
            "unlike UNIT_BASIS_UNRESOLVED this publishes its count -- the open question "
            "is whether one working day holds both operations, not how many machines"
        )

    def test_every_emitted_status_is_one_the_script_names(self) -> None:
        """The list `checks.a8` validates against is the list §7 fixes, and
        every branch here has to land inside it."""
        for counts, capacities, operations in (
            (["2", "2"], ["500", "500"], ["Filling", "Filling"]),
            (["2", "3"], ["500", "500"], ["Filling", "Filling"]),
            (["2", "2"], ["500 vials/h", "batch-sized"], ["Filling", "Filling"]),
            (["2", "2"], ["500", "500"], ["Filling", "Sealing"]),
        ):
            rows, index, sids = self._members(
                counts=counts, capacities=capacities, operations=operations
            )
            assert self._status(plant_rows(rows, index, sids, _RULES)) in CAPACITY_STATUSES


class TestOnlyTwoStatusesPublishACount:
    """The distinction between §7's two caveat statuses, which is easy to lose.

    Both mean "not finished". Only one of them can still name a number: a
    changeover study does not change the machine count, and an unreconcilable
    unit basis means there is no figure whose meaning the workbook can state.
    `checks.a8` enforces the pairing; this fixes it from the producing side too,
    so a change to either has to be a deliberate change to both.
    """

    def test_the_pairing_matches_what_a8_enforces(self) -> None:
        assert set(_COUNTED) == {"CALCULATED", "SCHEDULING_REQUIRED"}

    def test_every_status_a8_does_not_count_publishes_the_placeholder(self) -> None:
        assert set(CAPACITY_STATUSES) - set(_COUNTED) == {
            "VENDOR_SIZING_REQUIRED",
            "UNIT_BASIS_UNRESOLVED",
        }


class TestTheSummaryReportsTheWholeRun:
    """§9 names ten items. Five were reported plus the verdict; the other four
    described a Tab 1 that was not in the workbook, and A13 has been failing by
    design and naming exactly them. Task 4 put Tab 1 in the workbook.
    """

    def test_it_reports_all_ten_of_section_nines_items(self, tracked_matrix: Path) -> None:
        result = combine(tracked_matrix)
        summary = next(s for s in sheets(result, rules=_RULES) if s.title == SUMMARY_TAB)
        stated = {str(row[0]).casefold() for row in summary.rows}
        for wanted in (
            "source rows",
            "requirement families",
            "per-option configurations",
            "shared requirements",
            "dedicated requirements",
            "split",
            "vendor sizing",
            "capacity mismatch",
            "normalisation",
            "overall",
        ):
            assert any(wanted in item for item in stated), wanted

    def test_it_reports_all_four_capacity_statuses_beside_the_one_a13_asks_for(
        self, tracked_matrix: Path
    ) -> None:
        """§7 names four and a reader comparing counts needs all of them: a
        vendor-sizing figure alone cannot be told from a small one because the
        plant is simple or a large one because three statuses collapsed into it.
        The four must also account for every row of Tab 1."""
        result = combine(tracked_matrix)
        built = sheets(result, rules=_RULES)
        summary = next(s for s in built if s.title == SUMMARY_TAB)
        tab1 = next(s for s in built if s.title == COMBINED_TAB)
        stated = {str(row[0]).casefold(): row[1] for row in summary.rows}
        counted = 0
        for status in CAPACITY_STATUSES:
            # §7 spells them for a machine; the Summary spells them for a
            # reader. Derived from the constant rather than typed here, so a
            # status added to §7 fails this rather than going unreported.
            wanted = status.replace("_", " ").casefold()
            key = next((k for k in stated if wanted in k), None)
            assert key is not None, status
            counted += int(stated[key])
        assert counted == len(tab1.rows)

    def test_it_lists_every_normalisation_by_requirement_option_and_record(
        self, tracked_matrix: Path
    ) -> None:
        """§9: "List every normalization that changes Tab-1 SIP/EM/HVAC wording
        relative to source using Equipment Requirement ID + Option + Source
        Record IDs". A count alone cannot be checked against the tab -- the
        listing is what makes a claimed normalisation findable."""
        rules = {"em": {"grade_a_prefixes": ["grade a"], "grade_a_text": "REWRITTEN"}}
        result = combine(tracked_matrix)
        built = sheets(result, rules=rules)
        summary = next(s for s in built if s.title == SUMMARY_TAB)
        tab1 = next(s for s in built if s.title == COMBINED_TAB)

        cited = [row for row in summary.rows if str(row[0]).startswith("ER-")]
        assert cited, "no per-normalisation rows"

        rid_at = PLANT_COLUMNS.index("Equipment Requirement ID")
        option_at = PLANT_COLUMNS.index("Option (1/2/3)")
        sids_at = PLANT_COLUMNS.index("Source Record IDs")
        real = {
            f"{row[rid_at]} / Option {row[option_at]} / {row[sids_at]}" for row in tab1.rows
        }
        for row in cited:
            assert str(row[0]) in real, row[0]

    def test_the_normalisation_count_equals_the_listing_it_is_a_count_of(
        self, tracked_matrix: Path
    ) -> None:
        """The failure this pair exists to stop is a count nobody can look up.
        A number and a list that disagree is worse than either alone."""
        rules = {"em": {"grade_a_prefixes": ["grade a"], "grade_a_text": "REWRITTEN"}}
        summary = next(
            s for s in sheets(combine(tracked_matrix), rules=rules) if s.title == SUMMARY_TAB
        )
        stated = {str(row[0]).casefold(): row[1] for row in summary.rows}
        listed = [row for row in summary.rows if str(row[0]).startswith("ER-")]
        key = next(k for k in stated if "gmp normalisation" in k)
        assert int(stated[key]) == len(listed)

    def test_a13_now_passes(self, tracked_matrix: Path) -> None:
        built = sheets(combine(tracked_matrix), rules=_RULES)
        a13 = next(a for a in check_all(built) if a.aid == "A13")
        assert a13.passed, a13.detail

    def test_the_verdict_still_refuses_pass_over_an_empty_workbook(self) -> None:
        """§9's last line, which Task 5 must not have loosened."""
        empty = Combined(
            columns=("Process Sequence Number", "type"),
            source_columns=(),
            combined_rows=(),
            all_rows=(),
            processed=5,
            combined=5,
            not_combined=0,
        )
        summary = next(s for s in sheets(empty) if s.title == SUMMARY_TAB)
        verdict = {str(row[0]).casefold(): str(row[1]) for row in summary.rows}
        assert verdict["overall"] != "PASS"

    def test_a_repaired_count_of_zero_says_why_it_is_zero(
        self, tracked_matrix: Path
    ) -> None:
        """§10's step 1 asks for repair before writing, so a bare 0 beside a
        non-zero "detected" reads as a step that was skipped. It was not taken,
        which is a different fact and the one §7 supports."""
        summary = next(
            s for s in sheets(combine(tracked_matrix), rules=_RULES) if s.title == SUMMARY_TAB
        )
        stated = {str(row[0]).casefold(): str(row[1]) for row in summary.rows}
        assert stated["capacity mismatches repaired"] == "0"
        basis = stated["capacity mismatches repaired -- basis"]
        assert "§7" in basis and "vendor sizing" in basis
