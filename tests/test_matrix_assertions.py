"""Step 2 §10 -- the thirteen mandatory assertions.

These are the script's own acceptance criteria, so they are the definition of
done rather than a commentary on it. §10's halt rule makes A1-A12 blocking:
PASS is not released while one of them fails.

**Every assertion gets a test that breaks it.** An assertion that has never
been seen to fail is not a gate, it is a comment -- and thirteen green
assertions over a workbook nobody broke on purpose is exactly the conformance
claim §10 exists to make impossible.
"""

from __future__ import annotations

from pathlib import Path

import pytest

from pharma_layout.config.loader import load_config
from pharma_layout.matrix.assertions import BLOCKING, Assertion, check_all
from pharma_layout.matrix.combine import (
    COMBINED_TAB,
    FULL_TAB,
    SOURCE_RECORD_ID_HEADER,
    SUMMARY_TAB,
    combine,
    sheets,
)
from pharma_layout.matrix.identity import GMP_FIELDS, source_record_ids
from pharma_layout.matrix.plant import PLANT_COLUMNS, plant_rows
from pharma_layout.report.xlsx import Sheet

_RULES = {
    "sip": {"cycle_equipment": ["autoclave"]},
    "em": {"grade_a_prefixes": [], "grade_a_text": ""},
    "hvac": {"label": "DESIGN BASIS", "numeric_markers": ["ACH"]},
}

_COLS = (
    "Drug Name", "Ingredient", "Strength", "Dosage Form", "Option (1/2/3)",
    "Manufacturing Stage", "Manufacturing Operation", "Process Sequence Number",
    "Equipment Category", "Equipment Name", "Equipment Function", "Equipment Capacity",
    "Automation Level", "PLC Required", "SCADA Compatible", "Validation Requirement",
    "IQ/OQ/PQ Required", "Calibration Requirement", "Regulatory References",
    "Engineering Notes", "Number of Equipment Required", "Daily Production", *GMP_FIELDS,
)
_INDEX = {name: position for position, name in enumerate(_COLS)}

#: Four source rows, one requirement family. Drug A runs it under all three
#: Options; Drug B joins it under Option 1 only -- so Option 1's Tab-1 row is
#: shared across two source records and Options 2 and 3 are dedicated. One
#: portfolio therefore exercises the shared path (A5, A6, A7) and the stable
#: identity path (A4) without either test inventing its own workbook.
_PREMIUM = "Fully Automated"
_BUDGET = "Semi-Automated (PLC-Assisted / RABS)"
_LOWEST = "Manual (Operator-Controlled)"
_PORTFOLIO = (
    ("Artesunate", "1 - Premium", _PREMIUM, "Aseptic Filling", "33000", "2"),
    ("Pantoprazole", "1 - Premium", _PREMIUM, "Vial Filling", "17000", "2"),
    ("Artesunate", "2 - Budget", _BUDGET, "Aseptic Filling", "33000", "2"),
    ("Artesunate", "3 - Lowest-cost", _LOWEST, "Aseptic Filling", "33000", "2"),
)


def _source_rows() -> tuple[tuple[object, ...], ...]:
    rows = []
    for drug, option, level, operation, daily, qty in _PORTFOLIO:
        values = {name: f"{name}-value" for name in _COLS}
        values.update({
            "Drug Name": drug,
            "Ingredient": f"{drug} sodium",
            "Strength": "40 mg",
            "Option (1/2/3)": option,
            "Manufacturing Stage": "Sterile Filling",
            "Manufacturing Operation": operation,
            "Process Sequence Number": "10",
            "Equipment Category": "Vial Filling System",
            "Equipment Name": f"{level} Vial Filling System",
            "Equipment Function": "Filling",
            "Equipment Capacity": "30000",
            "Automation Level": level,
            "Number of Equipment Required": qty,
            "Daily Production": daily,
            "HVAC Classification": "ISO 5 (Grade A)",
        })
        rows.append(tuple(values[name] for name in _COLS))
    return tuple(rows)


def _built_sheets(
    *,
    extra_tab1_column: str | None = None,
    unstable_id: bool = False,
    empty_tab1: bool = False,
    summary_rows: list[list[object]] | None = None,
) -> list[Sheet]:
    """The three tabs as the wired workbook will hold them.

    Built from `plant_rows` rather than from literals, so a test that breaks
    one cell is breaking the real output and not a hand-typed imitation of it.
    """
    rows = _source_rows()
    sids = source_record_ids(rows)
    tab1 = [list(row) for row in plant_rows(rows, _INDEX, sids, _RULES)]
    columns = list(PLANT_COLUMNS)

    if extra_tab1_column is not None:
        columns.append(extra_tab1_column)
        for position, row in enumerate(tab1):
            row.append(str(rows[position % len(rows)][_INDEX["Drug Name"]]))
    if unstable_id:
        # One Option's requirement re-numbered: the same family, a different
        # Equipment Requirement ID. Nothing else about the row changes.
        tab1[-1][PLANT_COLUMNS.index("Equipment Requirement ID")] = "ER-0099"
    if empty_tab1:
        tab1 = []

    return [
        Sheet(title=COMBINED_TAB, columns=tuple(columns), rows=tab1),
        Sheet(
            title=FULL_TAB,
            columns=(SOURCE_RECORD_ID_HEADER, *_COLS),
            rows=[[sid, *row] for sid, row in zip(sids, rows, strict=True)],
        ),
        Sheet(
            title=SUMMARY_TAB,
            columns=("Metric", "Count"),
            rows=summary_rows if summary_rows is not None else [["Overall", "PASS"]],
        ),
    ]


def _broken(column: str, value: object, *, row: int = 0) -> list[Sheet]:
    """A correct workbook with one Tab-1 cell replaced."""
    sheets = _built_sheets()
    sheets[0].rows[row][PLANT_COLUMNS.index(column)] = value
    return sheets


def _of(sheets: list[Sheet], aid: str) -> Assertion:
    return next(a for a in check_all(sheets) if a.aid == aid)


def _option_one(sheets: list[Sheet]) -> int:
    """The index of the shared Tab-1 row -- the Option that carries two source
    records. Found rather than assumed, so a change in requirement ordering
    does not quietly point these tests at a dedicated row."""
    at = PLANT_COLUMNS.index("Source Record IDs")
    return next(n for n, row in enumerate(sheets[0].rows) if " ; " in str(row[at]))


class TestTheGateSet:
    def test_all_thirteen_are_reported(self) -> None:
        found = check_all(_built_sheets())
        assert [a.aid for a in found] == [f"A{n}" for n in range(1, 14)]

    def test_every_assertion_states_its_title(self) -> None:
        """§10 names them, and a failure report that says only "A7 failed"
        sends its reader back to a document they may not have."""
        assert all(a.title for a in check_all(_built_sheets()))

    def test_a_correct_workbook_passes_every_blocking_assertion(self) -> None:
        """A1-A12. A13 is the non-blocking one and fails here for a stated
        reason -- see `TestA13`."""
        failed = [a for a in check_all(_built_sheets())[:12] if not a.passed]
        assert not failed, [(a.aid, a.detail) for a in failed]

    def test_a_failure_explains_itself(self) -> None:
        """§10's checkers report rather than raise, so one run lists every
        failure instead of stopping at the first -- which is only useful if
        each one says what it found."""
        a3 = _of(_built_sheets(extra_tab1_column="Drug Name"), "A3")
        assert not a3.passed
        assert a3.detail


class TestSourceAndDetailFidelity:
    def test_a1_fails_on_a_duplicate_source_record_id(self) -> None:
        sheets = _built_sheets()
        sheets[1].rows[1][0] = sheets[1].rows[0][0]
        a1 = _of(sheets, "A1")
        assert not a1.passed
        assert "SR-000001" in a1.detail

    def test_a11_fails_when_a_tab_two_row_loses_a_field(self) -> None:
        """§8 forbids rewriting Tab 2, and a row short of the header is a
        source field that did not survive the id insertion."""
        sheets = _built_sheets()
        sheets[1].rows[0] = sheets[1].rows[0][:-1]
        assert not _of(sheets, "A11").passed


class TestTheDriverIsComplete:
    def test_a2_fails_when_a_source_record_reaches_no_tab_one_row(self) -> None:
        """An orphaned source record is a machine nobody was asked to buy."""
        sheets = _built_sheets()
        at = PLANT_COLUMNS.index("Source Record IDs")
        row = _option_one(sheets)
        sheets[0].rows[row][at] = str(sheets[0].rows[row][at]).split(" ; ")[0]
        a2 = _of(sheets, "A2")
        assert not a2.passed
        assert "SR-" in a2.detail

    def test_a2_fails_when_one_record_drives_two_configurations_in_an_option(self) -> None:
        sheets = _built_sheets()
        at = PLANT_COLUMNS.index("Source Record IDs")
        shared, other = _option_one(sheets), None
        other = next(n for n in range(len(sheets[0].rows)) if n != shared)
        sheets[0].rows[other][PLANT_COLUMNS.index("Option (1/2/3)")] = sheets[0].rows[shared][
            PLANT_COLUMNS.index("Option (1/2/3)")
        ]
        sheets[0].rows[other][at] = sheets[0].rows[shared][at]
        assert not _of(sheets, "A2").passed

    def test_a6_fails_when_a_grouped_operation_disappears(self) -> None:
        """§7 joins every grouped operation into Processes Served. One dropped
        is a process the plant is no longer equipped for, with nothing on the
        sheet to say so."""
        sheets = _built_sheets()
        row = _option_one(sheets)
        at = PLANT_COLUMNS.index("Manufacturing Process(es) Served")
        sheets[0].rows[row][at] = str(sheets[0].rows[row][at]).split(" ; ")[0]
        a6 = _of(sheets, "A6")
        assert not a6.passed
        assert "Vial Filling" in a6.detail


class TestThePlantView:
    def test_a3_passes_on_a_correct_workbook(self) -> None:
        assert _of(_built_sheets(), "A3").passed

    def test_a3_fails_when_a_product_column_reaches_tab_one(self) -> None:
        """The assertion has to be able to fail, or it tests nothing."""
        a3 = _of(_built_sheets(extra_tab1_column="Drug Name"), "A3")
        assert not a3.passed
        assert "Drug Name" in a3.detail

    def test_a3_fails_when_a_product_identity_leaks_into_a_cell(self) -> None:
        """§0 prohibits the identity, not merely the column heading -- a drug
        name in Engineering Notes is the same leak with better manners."""
        a3 = _of(_broken("Engineering Notes", "Sized for Artesunate campaigns"), "A3")
        assert not a3.passed
        assert "Artesunate" in a3.detail

    def test_a3_fails_when_the_first_column_is_not_the_sequence_number(self) -> None:
        sheets = _built_sheets()
        sheets[0] = Sheet(
            title=COMBINED_TAB,
            columns=("Equipment Requirement ID", *PLANT_COLUMNS[1:]),
            rows=sheets[0].rows,
        )
        assert not _of(sheets, "A3").passed


class TestStableIdentity:
    def test_a4_passes_when_one_family_keeps_one_id_across_options(self) -> None:
        assert _of(_built_sheets(), "A4").passed

    def test_a4_fails_when_an_id_moves_between_options(self) -> None:
        a4 = _of(_built_sheets(unstable_id=True), "A4")
        assert not a4.passed
        assert "ER-0099" in a4.detail

    def test_a4_fails_when_one_id_carries_two_sequence_numbers(self) -> None:
        """The other direction of the same pairing. An id whose Sequence Number
        moves between Options is as unstable as one whose id moves, and §4
        requires both to hold."""
        a4 = _of(_broken("Sequence Number", 2, row=1), "A4")
        assert not a4.passed
        assert "ER-0001" in a4.detail


class TestShareability:
    def test_a5_fails_when_two_option_tiers_are_combined(self) -> None:
        """§10 forbids it by name. A row that merges a Premium and a Manual
        machine describes a purchase nobody can make."""
        sheets = _built_sheets()
        row = _option_one(sheets)
        sheets[0].rows[row][PLANT_COLUMNS.index("Option (1/2/3)")] = "3 - Lowest-cost"
        assert not _of(sheets, "A5").passed

    def test_a5_fails_when_shared_records_disagree_on_hard_gmp(self) -> None:
        """Two machines sharing a Tab-1 row must be one machine. A different
        material of construction means they are not."""
        sheets = _built_sheets()
        sheets[1].rows[1][1 + _INDEX["Material of Construction"]] = "SS 304"
        a5 = _of(sheets, "A5")
        assert not a5.passed
        assert "Material of Construction" in a5.detail


class TestDemandAndCapacity:
    def test_a7_fails_when_shared_demand_drops_a_member(self) -> None:
        """§7 sums Daily Production across the members. A demand basis short
        of the portfolio it serves sizes the machine too small."""
        assert not _of(_broken("Plant Capacity Requirement / Demand Basis", "33000",
                               row=_option_one(_built_sheets())), "A7").passed

    def test_a7_fails_on_a_blindly_summed_equipment_count(self) -> None:
        """§10 names this one: two source records each needing 2 machines are
        not four machines, they are the same two."""
        sheets = _built_sheets()
        row = _option_one(sheets)
        sheets[0].rows[row][PLANT_COLUMNS.index("Conceptual Number of Equipment Required")] = "4"
        a7 = _of(sheets, "A7")
        assert not a7.passed
        assert "4" in a7.detail

    def test_a8_fails_when_the_status_contradicts_the_quantity(self) -> None:
        """CALCULATED over a quantity nobody calculated is the narrative
        contradiction §10 forbids."""
        assert not _of(_broken("Conceptual Number of Equipment Required",
                               "TBD-VENDOR-SIZING"), "A8").passed

    def test_a8_fails_on_a_status_outside_the_four(self) -> None:
        assert not _of(_broken("Capacity Calculation Status", "OK"), "A8").passed

    def test_a8_fails_when_installed_capacity_cannot_meet_the_demand(self) -> None:
        """30000 per unit x 2 units is 60000. A CALCULATED row claiming to
        serve 90000 states a capacity it does not have."""
        assert not _of(_broken("Plant Capacity Requirement / Demand Basis", "90000"), "A8").passed


class TestTheGmpWording:
    def test_a9_fails_when_sip_is_promoted_above_its_source(self) -> None:
        """§6.1 only ever removes a claim. Promoting one invents a plant
        requirement no source record stated."""
        sheets = _built_sheets()
        for row in sheets[1].rows:
            row[1 + _INDEX["SIP Required"]] = "No"
        sheets[0].rows[0][PLANT_COLUMNS.index("SIP Required")] = "Yes"
        a9 = _of(sheets, "A9")
        assert not a9.passed
        assert "SIP" in a9.detail

    def test_a9_fails_when_sip_is_lowered_with_nothing_to_explain_it(self) -> None:
        """A GMP requirement the source stated and the plant sheet drops is a
        compliance downgrade. §9 requires the normalisation be listed."""
        sheets = _built_sheets()
        for row in sheets[1].rows:
            row[1 + _INDEX["SIP Required"]] = "Yes"
        sheets[0].rows[0][PLANT_COLUMNS.index("SIP Required")] = "No"
        sheets[0].rows[0][PLANT_COLUMNS.index("Engineering Notes")] = ""
        assert not _of(sheets, "A9").passed

    def test_a10_fails_when_hvac_wording_changes_with_no_note(self) -> None:
        assert not _of(_broken("HVAC Classification / Design Basis",
                               "20 ACH — DESIGN BASIS"), "A10").passed

    def test_a10_fails_when_a_classification_is_labelled_a_design_basis(self) -> None:
        """§6.3's whole point: "ISO 5 (Grade A)" is a regulatory requirement,
        not a planning figure, and labelling it tells a reader that a stated
        requirement is unverified."""
        sheets = _built_sheets()
        sheets[0].rows[0][PLANT_COLUMNS.index("HVAC Classification / Design Basis")] = (
            "Grade A — DESIGN BASIS"
        )
        sheets[0].rows[0][PLANT_COLUMNS.index("Engineering Notes")] = "labelled (§6.3)."
        a10 = _of(sheets, "A10")
        assert not a10.passed
        assert "DESIGN BASIS" in a10.detail


class TestTheWorkbookItself:
    def test_a12_fails_on_a_zero_row_output(self) -> None:
        """§9: "Do not report PASS when source records exist but either Tab 1
        or Tab 2 has zero data rows." """
        a12 = _of(_built_sheets(empty_tab1=True), "A12")
        assert not a12.passed

    def test_a12_fails_when_a_required_sheet_is_missing(self) -> None:
        sheets = _built_sheets()
        a12 = next(a for a in check_all(sheets[:2]) if a.aid == "A12")
        assert not a12.passed
        assert SUMMARY_TAB in a12.detail

    def test_a12_fails_on_a_fourth_sheet(self) -> None:
        """§10 says "exactly three required sheets"; Step 3 locates its input
        by sheet name and a fourth is a shape it was not promised."""
        sheets = [*_built_sheets(), Sheet(title="Notes", columns=("a",), rows=[["b"]])]
        assert not _of(sheets, "A12").passed


class TestA13:
    """§10's one non-blocking assertion, and the only one that fails on a
    correct workbook today.

    A13 asks the Summary Tab to report unresolved vendor sizing and every
    plant-level GMP normalisation. Both are facts about Tab 1, which is not yet
    wired into `sheets()` (controller ruling R16), so `summary_rows` does not
    report them and A13 says so by name. Marking it passed instead would be a
    conformance claim over an absent report -- which is the failure A13 exists
    to catch.
    """

    def test_it_fails_while_the_summary_omits_the_two_counts(self) -> None:
        a13 = _of(_built_sheets(), "A13")
        assert not a13.passed
        assert "vendor sizing" in a13.detail.casefold()

    def test_it_passes_once_the_summary_reports_them(self) -> None:
        sheets = _built_sheets(summary_rows=[
            ["Vendor sizing required", 0],
            ["GMP normalisations", 0],
            ["Overall", "PASS"],
        ])
        assert _of(sheets, "A13").passed

    def test_it_fails_when_the_summary_reports_pass_over_a_blocking_failure(self) -> None:
        """§10's halt rule. A summary that says PASS while A3 is failing is
        the release this whole section exists to prevent."""
        sheets = _built_sheets(extra_tab1_column="Drug Name", summary_rows=[
            ["Vendor sizing required", 0],
            ["GMP normalisations", 0],
            ["Overall", "PASS"],
        ])
        a13 = _of(sheets, "A13")
        assert not a13.passed
        assert "A3" in a13.detail


@pytest.mark.parametrize("aid", [f"A{n}" for n in range(1, 14)])
def test_no_assertion_crashes_on_an_empty_workbook(aid: str) -> None:
    """A gate set that raises on a malformed workbook cannot report on one,
    and a malformed workbook is precisely when its report is needed."""
    found = next(a for a in check_all([]) if a.aid == aid)
    assert not found.passed
    assert found.detail


class TestTheTrackedPortfolio:
    """The fixtures above prove each check can fail. This proves the twelve
    blocking ones pass over a workbook nobody built to satisfy them.

    The reference matrix is Step 1's own output for two real products -- the
    one independent input this chain has -- run through the real config pack
    rather than the stub `_RULES` above. A gate green only on data shaped to
    please it is a gate that has never been tested.
    """

    def _emitted(self, tracked_matrix: Path) -> list[Sheet]:
        """The workbook the tool writes, read from the function that writes it.

        This used to hand-assemble Tab 1 from `plant_rows`, because `sheets()`
        did not yet emit it (R16) -- scaffolding that let the blocking
        assertions be checked against the workbook that was coming. The wiring
        landed, so the scaffold is the thing it was standing in for, and asking
        `sheets()` directly is what keeps this test about the shipped file
        rather than about a second assembly of it that could drift.
        """
        rules = load_config().mapping("gmp_normalisation")
        return list(sheets(combine(tracked_matrix), rules=rules))

    def test_every_blocking_assertion_passes(self, tracked_matrix: Path) -> None:
        failed = [
            (a.aid, a.detail)
            for a in check_all(self._emitted(tracked_matrix))
            if a.aid in BLOCKING and not a.passed
        ]
        assert not failed, failed

    def test_a13_passes_over_the_workbook_the_tool_writes(
        self, tracked_matrix: Path
    ) -> None:
        """§10's one non-blocking assertion. It named the Summary's two missing
        counts from the day it was written until the Summary reported them;
        this is the other end of that."""
        a13 = _of(self._emitted(tracked_matrix), "A13")
        assert a13.passed, a13.detail

    def test_a13_still_names_a_count_the_summary_drops(
        self, tracked_matrix: Path
    ) -> None:
        """The half that has to keep working now the real one passes. A13 is
        the authority on what a release must state, and an assertion that only
        ever passes is one nobody would notice going blind."""
        built = self._emitted(tracked_matrix)
        summary = next(sheet for sheet in built if sheet.title == SUMMARY_TAB)
        stripped = [
            row for row in summary.rows if "normalisation" not in str(row[0]).casefold()
        ]
        without = [
            Sheet(title=sheet.title, columns=sheet.columns, rows=sheet.rows)
            if sheet.title != SUMMARY_TAB
            else Sheet(title=sheet.title, columns=sheet.columns, rows=stripped)
            for sheet in built
        ]
        a13 = _of(without, "A13")
        assert not a13.passed
        assert "normalisation" in a13.detail.casefold()
