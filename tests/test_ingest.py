"""Reading and normalising an Equipment Matrix.

Fixtures are built in-process rather than committed, so the suite runs without
the user's Downloads folder and every case states its own shape. The cases
themselves are drawn from defects found in the four real workbooks.
"""

from __future__ import annotations

from pathlib import Path

import openpyxl
import pandas as pd
import pytest

from pharma_layout.config.loader import load_config
from pharma_layout.errors import IngestError, LimitExceeded
from pharma_layout.ingest.headers import build_field_specs, degraded_notes, resolve_headers
from pharma_layout.ingest.workbook import options_in, read_matrix
from pharma_layout.model.enums import Confidence
from pharma_layout.normalize.rows import normalize_rows

# A minimal row satisfying every required field.
ROW = {
    "Drug Name": "Product A",
    "Manufacturing Stage": "Filling",
    "Manufacturing Operation": "Aseptic Liquid Filling",
    "Process Sequence Number": "10",
    "Equipment Category": "Liquid Filling Line",
    "Equipment Name": "Filler",
    "Number of Equipment Required": "1",
    "Utility Requirements": "WFI, Compressed Air",
    "HVAC Classification": "ISO 5 (Grade A)",
    "Cleanroom Grade": "Grade A/B",
    "Differential Pressure Requirement": "Positive, cascading",
}


@pytest.fixture(scope="module")
def cfg():
    return load_config()


def write_xlsx(path: Path, sheets: dict[str, list[dict[str, str]]]) -> Path:
    with pd.ExcelWriter(path) as writer:
        for name, rows in sheets.items():
            pd.DataFrame(rows).to_excel(writer, sheet_name=name, index=False)
    return path


def one_sheet(path: Path, rows: list[dict[str, str]], name: str = "Equipment Matrix") -> Path:
    return write_xlsx(path, {name: rows})


class TestSheetResolution:
    def test_the_basis_sheet_is_not_chosen(self, tmp_path: Path, cfg) -> None:
        """Sheet 0 is a Basis tab in a real workbook; reading it yields nonsense."""
        path = write_xlsx(
            tmp_path / "m.xlsx",
            {
                "Basis": [{"Drug Name": "Product A", "Annual Volume (units)": "10000000"}],
                "Equipment Matrix": [ROW],
                "Basis & Assumptions": [{"Note": "prose"}],
            },
        )
        assert read_matrix(path, cfg).sheet == "Equipment Matrix"

    def test_sheet_name_is_irrelevant_only_content_counts(self, tmp_path: Path, cfg) -> None:
        """One real workbook calls its matrix 'Sheet1'."""
        path = one_sheet(tmp_path / "m.xlsx", [ROW], name="Sheet1")
        assert read_matrix(path, cfg).sheet == "Sheet1"

    def test_an_explicit_sheet_wins(self, tmp_path: Path, cfg) -> None:
        path = write_xlsx(tmp_path / "m.xlsx", {"A": [ROW], "B": [ROW]})
        assert read_matrix(path, cfg, sheet="B").sheet == "B"

    def test_a_file_with_no_matrix_is_refused(self, tmp_path: Path, cfg) -> None:
        path = one_sheet(tmp_path / "m.xlsx", [{"Colour": "red", "Size": "3"}])
        with pytest.raises(IngestError) as exc:
            read_matrix(path, cfg)
        assert exc.value.code == "E-ING-002"

    def test_a_missing_file_is_named(self, tmp_path: Path, cfg) -> None:
        with pytest.raises(IngestError) as exc:
            read_matrix(tmp_path / "nope.xlsx", cfg)
        assert exc.value.code == "E-ING-001"


class TestHeaderMatching:
    def test_column_order_is_irrelevant(self, tmp_path: Path, cfg) -> None:
        """A real workbook moves the option column from index 38 to index 4."""
        forward = read_matrix(one_sheet(tmp_path / "a.xlsx", [ROW]), cfg)
        reversed_row = dict(reversed(list(ROW.items())))
        backward = read_matrix(one_sheet(tmp_path / "b.xlsx", [reversed_row]), cfg)
        assert forward.field_map.field_names == backward.field_map.field_names

    @pytest.mark.parametrize(
        "header",
        ["Drug Name", "DRUG NAME", "  Drug   Name  ", "drug name", "Product Name"],
    )
    def test_aliases_and_spelling_variants_resolve(self, header: str, cfg) -> None:
        specs = build_field_specs(cfg)
        assert resolve_headers([header], specs).has("drug")

    def test_two_columns_claiming_one_field_is_ambiguous(self, cfg) -> None:
        """Picking either silently would discard the other."""
        specs = build_field_specs(cfg)
        with pytest.raises(IngestError) as exc:
            resolve_headers(["Drug Name", "Product Name"], specs)
        assert exc.value.code == "E-ING-007"

    def test_a_missing_required_field_names_its_nearest_header(self, tmp_path: Path, cfg) -> None:
        row = dict(ROW)
        row["Manufacturing Operations"] = row.pop("Manufacturing Operation")
        with pytest.raises(IngestError) as exc:
            read_matrix(one_sheet(tmp_path / "m.xlsx", [row]), cfg)
        assert exc.value.code == "E-ING-003"
        assert "Manufacturing Operations" in (exc.value.remediation or "")
        assert "ingest.fields.operation.aliases" in (exc.value.remediation or "")

    def test_an_absent_optional_field_reports_what_degrades(self, cfg) -> None:
        """No Ingredient column means the segregation check loses sensitivity."""
        specs = build_field_specs(cfg)
        field_map = resolve_headers(list(ROW), specs)
        notes = degraded_notes(field_map, specs)
        assert any("ingredient" in n for n in notes)


class TestBlankRunsAndLimits:
    def test_a_phantom_row_extent_does_not_inflate_the_record_count(
        self, tmp_path: Path, cfg
    ) -> None:
        """One real file declares 1,048,461 rows for 52 real ones.

        Reproduced the way Excel produces it: a stray value far below the data,
        which makes the sheet's declared extent enormous while the rows between
        are empty. The blank-run terminator must stop before them.
        """
        path = one_sheet(tmp_path / "m.xlsx", [ROW, {**ROW, "Process Sequence Number": "20"}])
        book = openpyxl.load_workbook(path)
        book["Equipment Matrix"].cell(row=900, column=1, value="")
        book["Equipment Matrix"].cell(row=901, column=1, value="stray")
        book.save(path)

        table = read_matrix(path, cfg)
        assert table.row_count == 2
        assert table.skipped_blank > 0
        assert table.declared_rows > 800

    def test_an_internal_blank_row_does_not_end_the_read(self, tmp_path: Path, cfg) -> None:
        rows = [ROW, dict.fromkeys(ROW, ""), {**ROW, "Process Sequence Number": "20"}]
        assert read_matrix(one_sheet(tmp_path / "m.xlsx", rows), cfg).row_count == 2

    def test_the_row_ceiling_is_enforced(self, tmp_path: Path) -> None:
        cfg = load_config(set_overrides=["limits.max_rows=3"])
        rows = [{**ROW, "Process Sequence Number": str(i)} for i in range(10)]
        with pytest.raises(LimitExceeded) as exc:
            read_matrix(one_sheet(tmp_path / "m.xlsx", rows), cfg)
        assert exc.value.code == "E-LIM-002"

    def test_a_long_cell_is_clamped_not_carried(self, tmp_path: Path) -> None:
        cfg = load_config(set_overrides=["limits.max_cell_chars=50"])
        row = {**ROW, "Equipment Name": "X" * 5000}
        table = read_matrix(one_sheet(tmp_path / "m.xlsx", [row]), cfg)
        assert len(table.rows[0].get("equipment_name") or "") == 50


class TestOptions:
    def test_stacked_options_are_never_auto_picked(self, tmp_path: Path, cfg) -> None:
        """The choice changes every derived dimension, so guessing is worse than failing."""
        rows = [
            {**ROW, "Option (1/2/3)": "1 - Premium"},
            {**ROW, "Option (1/2/3)": "2 - Budget", "Process Sequence Number": "20"},
        ]
        with pytest.raises(IngestError) as exc:
            read_matrix(one_sheet(tmp_path / "m.xlsx", rows), cfg)
        assert exc.value.code == "E-ING-004"
        assert "1 - Premium" in (exc.value.remediation or "")

    def test_an_option_prefix_selects(self, tmp_path: Path, cfg) -> None:
        """'1' must select '1 - Premium'; the value is a prefixed string, not an int."""
        rows = [
            {**ROW, "Option (1/2/3)": "1 - Premium"},
            {**ROW, "Option (1/2/3)": "2 - Budget", "Process Sequence Number": "20"},
        ]
        table = read_matrix(one_sheet(tmp_path / "m.xlsx", rows), cfg, option="1")
        assert table.option_selected == "1 - Premium"
        assert table.row_count == 1

    def test_a_single_option_needs_no_flag(self, tmp_path: Path, cfg) -> None:
        rows = [{**ROW, "Option (1/2/3)": "1 - Premium"}]
        assert read_matrix(one_sheet(tmp_path / "m.xlsx", rows), cfg).option_selected == (
            "1 - Premium"
        )

    def test_the_options_can_be_listed_without_choosing_one(self, tmp_path: Path, cfg) -> None:
        """A caller that means to *offer* the choice needs to ask it separately.

        `read_matrix` refuses to guess and says so in an error, which is the
        right answer for a command line -- the operator reruns with --option.
        The page cannot rerun anything, so it asks first and puts the options
        in front of a person.
        """
        rows = [
            {**ROW, "Option (1/2/3)": "1 - Premium"},
            {**ROW, "Option (1/2/3)": "2 - Budget", "Process Sequence Number": "20"},
            {**ROW, "Option (1/2/3)": "2 - Budget", "Process Sequence Number": "30"},
        ]
        found = options_in(one_sheet(tmp_path / "m.xlsx", rows), cfg)
        assert [(o.value, o.rows) for o in found] == [("1 - Premium", 1), ("2 - Budget", 2)]

    def test_each_option_reports_what_tells_it_apart(self, tmp_path: Path, cfg) -> None:
        """The row count alone does not.

        Every tier carries the same operations, so a chooser offering three of
        them reads "49 rows, 49 rows, 49 rows" -- three identical labels against
        a decision that changes every machine in the plant and its capital cost.
        The automation level is the thing that differs, so it travels beside the
        count and the person choosing has something to choose on.
        """
        rows = [
            {**ROW, "Option (1/2/3)": "1 - Premium", "Automation Level": "Fully Automated"},
            {**ROW, "Option (1/2/3)": "2 - Budget", "Automation Level": "Manual",
             "Process Sequence Number": "20"},
        ]
        offered = options_in(one_sheet(tmp_path / "m.xlsx", rows), cfg)
        found = {o.value: o.character for o in offered}
        assert found == {"1 - Premium": "Fully Automated", "2 - Budget": "Manual"}

    def test_the_character_is_the_rule_not_the_outlier(self, tmp_path: Path, cfg) -> None:
        """A tier can hold one operation nobody builds a machine for at that
        grade. Naming the exception would describe the option by its outlier."""
        rows = [
            {**ROW, "Option (1/2/3)": "2 - Budget", "Automation Level": "Semi-Automated"},
            {**ROW, "Option (1/2/3)": "2 - Budget", "Automation Level": "Semi-Automated",
             "Process Sequence Number": "20"},
            {**ROW, "Option (1/2/3)": "2 - Budget", "Automation Level": "Manual",
             "Process Sequence Number": "30"},
        ]
        found = options_in(one_sheet(tmp_path / "m.xlsx", rows), cfg)
        assert [o.character for o in found] == ["Semi-Automated"]

    def test_an_input_stating_no_automation_level_says_nothing(
        self, tmp_path: Path, cfg
    ) -> None:
        """Empty rather than invented. A hand-supplied matrix need not carry the
        column, and a made-up tier name would be worse than a bare row count."""
        rows = [{**ROW, "Option (1/2/3)": "1 - Premium"}]
        assert options_in(one_sheet(tmp_path / "m.xlsx", rows), cfg)[0].character == ""

    def test_listing_options_agrees_with_reading_them(self, tmp_path: Path, cfg) -> None:
        """Both go through one scan, so neither can name a sheet the other does not."""
        rows = [
            {**ROW, "Option (1/2/3)": "1 - Premium"},
            {**ROW, "Option (1/2/3)": "2 - Budget", "Process Sequence Number": "20"},
        ]
        path = one_sheet(tmp_path / "m.xlsx", rows)
        offered = tuple(o.value for o in options_in(path, cfg))
        assert offered == read_matrix(path, cfg, option="1").options

    def test_a_workbook_with_no_option_column_offers_nothing(self, tmp_path: Path, cfg) -> None:
        """Empty means "stacks no options", never "has one this cannot see"."""
        assert options_in(one_sheet(tmp_path / "m.xlsx", [ROW]), cfg) == ()

    def test_an_unknown_option_is_refused(self, tmp_path: Path, cfg) -> None:
        rows = [
            {**ROW, "Option (1/2/3)": "1 - Premium"},
            {**ROW, "Option (1/2/3)": "2 - Budget", "Process Sequence Number": "20"},
        ]
        with pytest.raises(IngestError) as exc:
            read_matrix(one_sheet(tmp_path / "m.xlsx", rows), cfg, option="9")
        assert exc.value.code == "E-ING-004"


class TestNormalisation:
    def _records(self, tmp_path: Path, cfg, rows: list[dict[str, str]]):
        table = read_matrix(one_sheet(tmp_path / "m.xlsx", rows), cfg)
        return normalize_rows(table, cfg)

    def test_na_survives_as_a_sourced_value(self, tmp_path: Path, cfg) -> None:
        """The defect: 45 of one workbook's 120 rows say N/A here."""
        row = {**ROW, "Differential Pressure Requirement": "N/A"}
        record = self._records(tmp_path, cfg, [row]).records[0]
        assert record.differential_pressure_raw == "N/A"

    def test_a_blank_cell_is_none_not_the_string_nan(self, tmp_path: Path, cfg) -> None:
        row = {**ROW, "Differential Pressure Requirement": ""}
        record = self._records(tmp_path, cfg, [row]).records[0]
        assert record.differential_pressure_raw is None

    def test_utilities_split_respects_brackets(self, tmp_path: Path, cfg) -> None:
        row = {**ROW, "Utility Requirements": "Nitrogen (inerting, as applicable), Power"}
        record = self._records(tmp_path, cfg, [row]).records[0]
        assert record.utilities == ("Nitrogen (inerting, as applicable)", "Power")

    def test_an_absent_quantity_defaults_to_one_and_is_tagged(self, tmp_path: Path, cfg) -> None:
        row = {**ROW, "Number of Equipment Required": ""}
        result = self._records(tmp_path, cfg, [row])
        assert result.records[0].qty == 1
        assert result.records[0].qty_confidence is Confidence.ASSUMED
        assert result.defaulted

    @pytest.mark.parametrize("qty", ["0", "-2"])
    def test_a_non_positive_quantity_is_refused(self, tmp_path: Path, cfg, qty: str) -> None:
        """A room cannot contain zero or fewer of an item."""
        with pytest.raises(IngestError) as exc:
            self._records(tmp_path, cfg, [{**ROW, "Number of Equipment Required": qty}])
        assert exc.value.code == "E-ING-008"

    def test_a_spreadsheet_float_sequence_parses(self, tmp_path: Path, cfg) -> None:
        """Excel writes whole numbers as '30.0' often enough to matter."""
        row = {**ROW, "Process Sequence Number": "30.0"}
        assert self._records(tmp_path, cfg, [row]).records[0].process_seq == 30

    def test_a_fractional_sequence_is_refused(self, tmp_path: Path, cfg) -> None:
        with pytest.raises(IngestError) as exc:
            self._records(tmp_path, cfg, [{**ROW, "Process Sequence Number": "30.5"}])
        assert exc.value.code == "E-ING-006"

    def test_a_blank_sequence_is_refused_not_skipped(self, tmp_path: Path, cfg) -> None:
        """A skipped row is a missing flow leg nobody would notice."""
        with pytest.raises(IngestError) as exc:
            self._records(tmp_path, cfg, [{**ROW, "Process Sequence Number": ""}])
        assert exc.value.code == "E-ING-005"

    def test_two_items_at_one_step_are_allowed(self, tmp_path: Path, cfg) -> None:
        rows = [ROW, {**ROW, "Equipment Name": "Second Filler"}]
        assert len(self._records(tmp_path, cfg, rows).records) == 2

    def test_the_identical_row_twice_is_refused(self, tmp_path: Path, cfg) -> None:
        """Same drug, sequence and equipment would double-count in the register."""
        with pytest.raises(IngestError) as exc:
            self._records(tmp_path, cfg, [ROW, dict(ROW)])
        assert exc.value.code == "E-ING-009"

    def test_source_ids_are_assigned_in_row_order(self, tmp_path: Path, cfg) -> None:
        rows = [ROW, {**ROW, "Process Sequence Number": "20"}]
        records = self._records(tmp_path, cfg, rows).records
        assert [r.sid for r in records] == ["EM-0001", "EM-0002"]

    def test_reading_is_deterministic(self, tmp_path: Path, cfg) -> None:
        rows = [ROW, {**ROW, "Process Sequence Number": "20"}]
        path = one_sheet(tmp_path / "m.xlsx", rows)
        first = normalize_rows(read_matrix(path, cfg), cfg).records
        second = normalize_rows(read_matrix(path, cfg), cfg).records
        assert first == second
