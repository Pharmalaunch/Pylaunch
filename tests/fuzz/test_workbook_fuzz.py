"""Hostile workbooks, generated and hand-built.

The reader is the only place untrusted input enters, and a spreadsheet is a
generous source of hostility: merged headers, phantom extents Excel wrote past
the data, a cell holding an essay, numbers where text was meant, and text in
scripts that read the other way.

**The invariant, stated once and asserted everywhere below:** every input
produces either

* a :class:`PharmaLayoutError` carrying a code and -- unless it is an internal
  invariant, where there is nothing the caller can change -- a remediation, or
* a table whose own structure holds: every row keyed by canonical field names,
  no cell longer than the configured ceiling, and a declared row count that is
  never smaller than what was read.

Never a bare traceback, and never a plausible wrong answer.
"""

from __future__ import annotations

from pathlib import Path
from typing import Any

import pandas as pd
import pytest
from hypothesis import HealthCheck, given, settings
from hypothesis import strategies as st

from pharma_layout.config.loader import load_config
from pharma_layout.errors import InvariantError, PharmaLayoutError
from pharma_layout.ingest.workbook import RawTable, read_matrix
from pharma_layout.pipeline import RunContext, generate
from tests.conftest import DEFAULT_ROWS

CONFIG = load_config()
MAX_CHARS = CONFIG.integer("limits.max_cell_chars")

#: Writing a workbook per example dominates the runtime, so the generated
#: cases are deliberately few and pointed rather than exhaustive. The
#: hand-built cases below cover the shapes worth naming.
FUZZ = settings(
    max_examples=25,
    deadline=None,
    suppress_health_check=[HealthCheck.function_scoped_fixture, HealthCheck.too_slow],
)

HEADERS = tuple(DEFAULT_ROWS[0])

#: Cell values chosen to break a parser rather than to look plausible: control
#: characters, right-to-left scripts, combining marks, formula injection, an
#: over-long run, and the types pandas hands back for empty and numeric cells.
#: Excel itself cannot store C0 control characters, so generating them tests
#: openpyxl's writer rather than this reader. They are excluded here and the
#: reader's handling of a corrupt file is asserted directly instead.
_WRITABLE = st.characters(blacklist_categories=("Cs", "Cc"))

CELLS = st.one_of(
    st.text(alphabet=_WRITABLE, max_size=40),
    st.just(""),
    st.just(" \t\n "),
    st.just("مرحبا بالعالم"),  # RTL
    st.just("\u200b‎﻿"),  # zero-width and direction marks
    st.just("é" * 8),  # combining acute, so len != grapheme count
    st.just("=1+1"),
    st.just("X" * (MAX_CHARS + 500)),
    st.just("Line one\nLine two\rLine three"),
    st.integers(min_value=-(10**9), max_value=10**9),
    st.floats(allow_nan=True, allow_infinity=True),
    st.none(),
    st.booleans(),
)


def _write(path: Path, frame: pd.DataFrame, sheet: str = "Equipment Matrix") -> Path:
    frame.to_excel(path, sheet_name=sheet, index=False, header=False)
    return path


def _reads_or_refuses(path: Path) -> RawTable | None:
    """The invariant in one place. Returns the table when one was produced."""
    try:
        table = read_matrix(path, CONFIG)
    except InvariantError as exc:  # a bug in this package, by definition
        pytest.fail(f"internal invariant violated by input: {exc.code} {exc}")
    except PharmaLayoutError as exc:
        assert exc.code.startswith("E-"), f"error without a code: {exc!r}"
        assert exc.remediation and exc.remediation.strip(), f"{exc.code} has no remediation"
        return None

    assert table.row_count == len(table.rows)
    assert table.declared_rows >= table.row_count
    for row in table.rows:
        assert row.index > 0
        for field, value in row.values:
            assert (field == field.strip() and field.islower()) or "_" in field
            assert len(value) <= MAX_CHARS, f"{field} carried {len(value)} chars"
    return table


class TestGeneratedWorkbooks:
    """Whatever the generator produces, the reader states an outcome."""

    @given(
        header=st.lists(st.sampled_from([*HEADERS, "", "Unrelated"]), min_size=1, max_size=14),
        body=st.lists(st.lists(CELLS, min_size=1, max_size=14), min_size=0, max_size=6),
    )
    @FUZZ
    def test_an_arbitrary_grid_is_read_or_refused(
        self, tmp_path: Path, header: list[str], body: list[list[Any]]
    ) -> None:
        frame = pd.DataFrame([header, *body])
        _reads_or_refuses(_write(tmp_path / "fuzz.xlsx", frame))

    @given(cells=st.lists(CELLS, min_size=len(HEADERS), max_size=len(HEADERS)))
    @FUZZ
    def test_a_valid_header_with_hostile_values_is_read_or_refused(
        self, tmp_path: Path, cells: list[Any]
    ) -> None:
        """The header is well-formed, so the reader gets as far as the values."""
        frame = pd.DataFrame([list(HEADERS), cells])
        _reads_or_refuses(_write(tmp_path / "values.xlsx", frame))

    @given(
        sheet=st.text(
            alphabet=st.characters(
                blacklist_categories=("Cs", "Cc"), blacklist_characters="[]:*?/\\"
            ),
            min_size=1,
            max_size=28,
        )
    )
    @FUZZ
    def test_the_sheet_name_does_not_decide_whether_it_parses(
        self, tmp_path: Path, sheet: str
    ) -> None:
        """A matrix is found by its header quorum, not by being called one."""
        frame = pd.DataFrame([list(HEADERS), list(DEFAULT_ROWS[0].values())])
        table = _reads_or_refuses(_write(tmp_path / "named.xlsx", frame, sheet=sheet))
        assert table is not None and table.row_count == 1


class TestNamedPathologies:
    """The shapes worth naming, built by hand so a failure says what broke."""

    def _grid(self, rows: list[list[Any]]) -> pd.DataFrame:
        return pd.DataFrame(rows)

    def test_no_header_row_at_all(self, tmp_path: Path) -> None:
        body = [list(DEFAULT_ROWS[0].values()) for _ in range(3)]
        assert _reads_or_refuses(_write(tmp_path / "h.xlsx", self._grid(body))) is None

    def test_every_header_duplicated(self, tmp_path: Path) -> None:
        header = [*HEADERS, *HEADERS]
        body = [[*DEFAULT_ROWS[0].values(), *DEFAULT_ROWS[0].values()]]
        _reads_or_refuses(_write(tmp_path / "dup.xlsx", self._grid([header, *body])))

    def test_a_header_row_below_a_title_block(self, tmp_path: Path) -> None:
        """Real files carry a company banner above the table."""
        rows: list[list[Any]] = [
            ["ACME PHARMA", None, None],
            [None, None, None],
            list(HEADERS),
            list(DEFAULT_ROWS[0].values()),
        ]
        table = _reads_or_refuses(_write(tmp_path / "banner.xlsx", self._grid(rows)))
        assert table is not None and table.row_count == 1

    def test_a_single_data_row(self, tmp_path: Path) -> None:
        rows = [list(HEADERS), list(DEFAULT_ROWS[0].values())]
        table = _reads_or_refuses(_write(tmp_path / "one.xlsx", self._grid(rows)))
        assert table is not None and table.row_count == 1

    def test_a_header_with_no_data_rows_reads_empty_and_fails_downstream(
        self, tmp_path: Path
    ) -> None:
        """The reader reports what it found; refusing an empty facility is derive's job.

        Stated here because the alternative -- an empty table travelling
        quietly into layout -- is the plausible wrong answer this suite exists
        to rule out.
        """
        path = _write(tmp_path / "empty.xlsx", self._grid([list(HEADERS)]))
        table = _reads_or_refuses(path)
        assert table is not None and table.row_count == 0

        with pytest.raises(PharmaLayoutError) as exc:
            generate(path, RunContext.build(CONFIG, tmp_path / "out"))
        assert exc.value.code.startswith("E-")

    def test_a_long_blank_run_then_more_data(self, tmp_path: Path) -> None:
        """The phantom extent case: everything past the run is Excel's, not the user's."""
        blank = [None] * len(HEADERS)
        terminator = CONFIG.integer("limits.blank_run_terminator")
        rows = [
            list(HEADERS),
            list(DEFAULT_ROWS[0].values()),
            *[blank] * (terminator + 5),
            list(DEFAULT_ROWS[1].values()),
        ]
        table = _reads_or_refuses(_write(tmp_path / "run.xlsx", self._grid(rows)))
        assert table is not None and table.row_count == 1

    def test_an_option_column_present_on_some_rows_only(self, tmp_path: Path) -> None:
        header = [*HEADERS, "Option (1/2/3)"]
        rows = [
            header,
            [*DEFAULT_ROWS[0].values(), "1 - Premium"],
            [*DEFAULT_ROWS[1].values(), None],
        ]
        _reads_or_refuses(_write(tmp_path / "opt.xlsx", self._grid(rows)))

    def test_a_cell_far_past_the_character_ceiling(self, tmp_path: Path) -> None:
        row = [*DEFAULT_ROWS[0].values()]
        row[HEADERS.index("Equipment Model Name")] = "M" * (MAX_CHARS * 3)
        table = _reads_or_refuses(_write(tmp_path / "big.xlsx", self._grid([list(HEADERS), row])))
        assert table is not None
        assert len(table.rows[0].get("equipment_model") or "") == MAX_CHARS

    def test_numeric_and_boolean_cells_where_text_was_meant(self, tmp_path: Path) -> None:
        row: list[Any] = [42, True, 3.5, None, 10, 7, 1, 2, 1, 0, False, -1, 0.0]
        _reads_or_refuses(_write(tmp_path / "types.xlsx", self._grid([list(HEADERS), row])))

    def test_a_negative_and_a_zero_quantity(self, tmp_path: Path) -> None:
        for value in ("-3", "0"):
            row = [*DEFAULT_ROWS[0].values()]
            row[HEADERS.index("Number of Equipment Required")] = value
            _reads_or_refuses(
                _write(tmp_path / f"qty{value}.xlsx", self._grid([list(HEADERS), row]))
            )

    def test_a_number_too_large_for_a_spreadsheet(self, tmp_path: Path) -> None:
        """The generated case that escaped as a bare traceback, pinned.

        Written as the largest finite float, it is read back as infinity and the
        converter raises OverflowError deciding whether it is a whole number.
        That is an ArithmeticError, so the ValueError clause beside it never saw
        it and the reader's contract -- a code and a remediation, always -- was
        broken by one cell.
        """
        row: list[Any] = [*DEFAULT_ROWS[0].values()]
        row[HEADERS.index("Number of Equipment Required")] = 1.7976931348623155e308
        grid = self._grid([list(HEADERS), row])
        assert _reads_or_refuses(_write(tmp_path / "huge.xlsx", grid)) is None

    def test_a_file_that_is_not_a_workbook(self, tmp_path: Path) -> None:
        path = tmp_path / "not.xlsx"
        path.write_bytes(b"PK\x03\x04 this is not a workbook")
        assert _reads_or_refuses(path) is None

    def test_an_empty_file(self, tmp_path: Path) -> None:
        path = tmp_path / "zero.xlsx"
        path.write_bytes(b"")
        assert _reads_or_refuses(path) is None
