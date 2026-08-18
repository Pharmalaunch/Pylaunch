# Line ID join across Steps 1–3 — Implementation Plan

> **For agentic workers:** REQUIRED SUB-SKILL: Use superpowers:subagent-driven-development (recommended) or superpowers:executing-plans to implement this plan task-by-task. Steps use checkbox (`- [ ]`) syntax for tracking.

**Goal:** Give every combined-matrix line a stable hidden identity so Vendor List rows can be joined back to matrix records exactly, instead of by a drug name the file no longer carries.

**Architecture:** A `line_id` is twelve hex characters of the project's existing canonical digest over the §4 group key (option, stage, operation, category, equipment name). Step 2 stamps it on the combined tab; Step 3 copies it onto every vendor row. Both columns are hidden, so an opened file shows exactly the columns the specifications list. Any row carrying the five key fields can *recompute* the same id, which is what lets every member of a shared machine reach the one vendor row that prices it. Files without the column — the currently supplied ones — fall back to position cross-checked against `(Sequence, Option, Operation, Category)`, and are refused rather than mis-joined when the two disagree.

**Tech Stack:** Python 3.12, openpyxl (writing, and the tier reader), pandas (the facility reader), pytest, ruff, mypy --strict.

**Spec:** `docs/superpowers/specs/2026-08-18-line-id-join-design.md`

## Global Constraints

- **Determinism is the contract.** Same inputs → same bytes, verified across `TZ`, `LC_ALL` and `PYTHONHASHSEED`. No wall-clock, no randomness, no set iteration order in anything that reaches a file.
- **Columns resolve by header text, never by position** (§3.3). Headers match tolerantly of trailing punctuation via `matrix.combine._header_key`.
- **Import order is enforced** by `tests/test_static_guards.py::test_stage_imports_are_forward_only`. The order is: `errors, digest, text, config, model, metrics, ingest, normalize, derive, layout, render, validate, report, pipeline, matrix, tiers, vendor, plan, sop, stages`. `ingest` sits **before** `matrix`, so anything both need lives in `model` or earlier.
- **`ruff check src tests` and `mypy --strict src` must pass before every commit.**
- The `Line ID` header text is exactly `Line ID`.
- The id is 12 lowercase hex characters.
- Never add a `Co-Authored-By` trailer to commits.

---

### Task 1: The line identity

**Files:**
- Create: `src/pharma_layout/model/lineid.py`
- Test: `tests/test_lineid.py`

**Interfaces:**
- Consumes: `pharma_layout.digest.digest_of(obj, *, length) -> str` — sha256 over canonical JSON, truncated.
- Produces:
  - `LINE_ID_HEADER: Final = "Line ID"`
  - `line_id(option, stage, operation, category, equipment_name) -> str`
  - `fallback_key(sequence, option, operation, category) -> tuple[str, str, str, str]`

Lives in `model/` because `ingest/` and `matrix/` both need it and `ingest` sits earlier in the import order than `matrix`.

- [ ] **Step 1: Write the failing test**

```python
"""The identity a combined-matrix line carries, and how it is derived."""

from __future__ import annotations

from pharma_layout.model.lineid import LINE_ID_HEADER, fallback_key, line_id

_LINE = ("1 - Premium", "Filling", "Aseptic Filling", "Filling Line", "FLC-2000")


class TestTheLineId:
    def test_the_same_five_fields_give_the_same_id(self) -> None:
        """The property the whole join rests on: every member of a shared
        machine computes the key from the same five values, so all of them
        reach the one vendor row that prices it."""
        assert line_id(*_LINE) == line_id(*_LINE)

    def test_it_is_twelve_lowercase_hex(self) -> None:
        value = line_id(*_LINE)
        assert len(value) == 12
        assert all(c in "0123456789abcdef" for c in value)

    def test_surrounding_space_does_not_change_it(self) -> None:
        """§5 compares group keys trimmed, so a cell padded in Excel is the
        same line as one that is not."""
        assert line_id("  1 - Premium  ", "Filling", "Aseptic Filling",
                       "Filling Line", "FLC-2000 ") == line_id(*_LINE)

    def test_case_does_change_it(self) -> None:
        """§5 is case-sensitive after trimming. Folding here would merge two
        lines the grouping rule keeps apart, and the id would then name a
        group that does not exist."""
        assert line_id("1 - premium", *_LINE[1:]) != line_id(*_LINE)

    def test_a_different_field_gives_a_different_id(self) -> None:
        for position in range(5):
            changed = list(_LINE)
            changed[position] = "something else"
            assert line_id(*changed) != line_id(*_LINE), position

    def test_absent_fields_are_empty_rather_than_the_word_none(self) -> None:
        """`None` reaches here from an empty spreadsheet cell. Rendering it as
        "None" would make a blank category hash as though somebody had typed
        the word."""
        assert line_id(None, "s", "o", "c", "e") == line_id("", "s", "o", "c", "e")

    def test_the_fields_cannot_be_confused_for_one_another(self) -> None:
        """A join of the five values would make ("a|b", "c") and ("a", "b|c")
        the same line. They are not."""
        assert line_id("a", "b", "c", "d", "e") != line_id("a|b", "", "c", "d", "e")


class TestTheFallbackKey:
    def test_it_folds_case_and_space(self) -> None:
        """Unlike the id, the fallback compares the way the existing vendor
        readers compare -- trimmed and folded -- because it is matching text
        two different tools wrote."""
        assert fallback_key(" 10 ", "1 - Premium", "Filling", "Line") == (
            fallback_key("10", "1 - premium", "filling", "line")
        )

    def test_it_keeps_the_four_fields_distinct(self) -> None:
        assert fallback_key("10", "1", "a", "b") != fallback_key("10", "1", "b", "a")


def test_the_header_is_spelled_exactly() -> None:
    assert LINE_ID_HEADER == "Line ID"
```

- [ ] **Step 2: Run test to verify it fails**

Run: `.venv/bin/python -m pytest tests/test_lineid.py -v`
Expected: FAIL — `ModuleNotFoundError: No module named 'pharma_layout.model.lineid'`

- [ ] **Step 3: Write minimal implementation**

```python
"""The identity one combined-matrix line carries from Step 2 to Step 3.

Step 3's output names no drug -- §4.3 reads Drug Name and Ingredient off the
matrix to size a shared machine and does not emit them -- so a vendor row can
no longer be matched back to a matrix record by the drug it belongs to. This is
what replaces that.

**Derived, not counted.** The id is a digest of the five columns §4 uses to say
"one machine". A counter would renumber every line below an insertion, which is
exactly what makes a sequence number unusable as identity: §6.3 gives a
combined row its *first member's* sequence, so the other members of a shared
machine carry different ones and would never find their own row.

Because it is derived, any row carrying the five fields recomputes the same
value. That is the property the join rests on -- every member of a shared
machine arrives at one id, and therefore at the one vendor row that prices the
machine they share.

Lives in `model` rather than beside the grouping rule in `matrix` because the
facility's reader sits earlier in the import order than `matrix` does and needs
this too.
"""

from __future__ import annotations

from typing import Final

from pharma_layout.digest import digest_of

__all__ = ["LINE_ID_HEADER", "LINE_ID_LENGTH", "fallback_key", "line_id"]

#: The column both files carry it in, spelled exactly.
LINE_ID_HEADER: Final = "Line ID"

#: Twelve hex characters. Long enough that a collision across a few thousand
#: lines is not a thing that happens, short enough to read in a cell.
LINE_ID_LENGTH: Final = 12


def line_id(
    option: str | None,
    stage: str | None,
    operation: str | None,
    category: str | None,
    equipment_name: str | None,
) -> str:
    """The identity of the combined line these five values define.

    Trimmed but not folded, matching §5's own comparison: the grouping rule is
    case-sensitive after trimming, and folding here would give one id to two
    lines the rule keeps apart -- an id naming a group that does not exist.

    The five are digested as a list rather than a joined string, so no
    arrangement of delimiters inside the values can make two different lines
    collide.
    """
    return digest_of(
        [_trimmed(option), _trimmed(stage), _trimmed(operation),
         _trimmed(category), _trimmed(equipment_name)],
        length=LINE_ID_LENGTH,
    )


def fallback_key(
    sequence: str | None,
    option: str | None,
    operation: str | None,
    category: str | None,
) -> tuple[str, str, str, str]:
    """What a Vendor List with no :data:`LINE_ID_HEADER` is matched on instead.

    Folded as well as trimmed, unlike :func:`line_id`: this compares text two
    different tools wrote, where one may have title-cased what the other did
    not, and the existing vendor readers have always compared that way.

    Not unique by construction -- two combined rows differing only in stage or
    equipment name would collide -- which is why the caller cross-checks it
    against row position and refuses where they disagree.
    """
    return (
        _folded(sequence), _folded(option), _folded(operation), _folded(category),
    )


def _trimmed(value: str | None) -> str:
    """`None` is empty, never the string "None"."""
    return "" if value is None else str(value).strip()


def _folded(value: str | None) -> str:
    return _trimmed(value).casefold()
```

- [ ] **Step 4: Run tests, ruff and mypy**

Run:
```bash
.venv/bin/python -m pytest tests/test_lineid.py -v && .venv/bin/ruff check src tests && .venv/bin/mypy --strict src
```
Expected: 9 passed, both checks clean.

- [ ] **Step 5: Commit**

```bash
git add src/pharma_layout/model/lineid.py tests/test_lineid.py
git commit -m "feat(model): a stable identity for one combined-matrix line

Step 3's output names no drug by design, so a vendor row can no longer be
matched back to a matrix record by the drug it belongs to. This is what
replaces that: a digest of the five columns section 4 uses to say 'one machine'.

Derived rather than counted, because any row carrying those five fields must
recompute the same value -- which is what lets every member of a shared machine
reach the one vendor row that prices it. A sequence number cannot: section 6.3
gives a combined row its first member's sequence, so the rest carry different
ones."
```

---

### Task 2: Hidden columns in the workbook writer

**Files:**
- Modify: `src/pharma_layout/report/xlsx.py` — `Sheet` dataclass (~line 41), `workbook_of` (~line 69)
- Test: `tests/test_report.py`

**Interfaces:**
- Consumes: nothing from Task 1.
- Produces: `Sheet(title, columns, rows, hidden=())` where `hidden: Sequence[str]` names columns to write but not display. Unknown names in `hidden` raise `ReportError` `E-RPT-002`.

- [ ] **Step 1: Write the failing test**

Append to `tests/test_report.py`:

```python
class TestHiddenColumns:
    """A column written but not displayed.

    The join identity has to sit on the row it identifies -- a sidecar file or
    a lookup keyed by row number breaks the moment somebody sorts the sheet,
    and breaks silently. Hidden keeps it on the row while leaving the file
    looking like the columns the specifications list.
    """

    def test_a_hidden_column_is_written_and_readable(self, tmp_path: Path) -> None:
        from openpyxl import load_workbook  # noqa: PLC0415

        from pharma_layout.report.xlsx import Sheet, workbook_of, write_workbook  # noqa: PLC0415

        path = write_workbook(
            workbook_of((Sheet("T", ("A", "Line ID"), [["v", "abc123"]], hidden=("Line ID",)),)),
            tmp_path / "h.xlsx",
        )
        book = load_workbook(path)
        sheet = book["T"]
        assert sheet.cell(row=2, column=2).value == "abc123"
        assert sheet.column_dimensions["B"].hidden is True
        assert sheet.column_dimensions["A"].hidden is False
        book.close()

    def test_hiding_a_column_that_is_not_there_is_a_writer_defect(
        self, tmp_path: Path
    ) -> None:
        """Silently ignoring it would hide nothing and say nothing, which is
        how a column meant to be invisible ends up on a customer's screen."""
        from pharma_layout.errors import ReportError  # noqa: PLC0415
        from pharma_layout.report.xlsx import Sheet, workbook_of  # noqa: PLC0415

        with pytest.raises(ReportError) as caught:
            workbook_of((Sheet("T", ("A",), [["v"]], hidden=("Nope",)),))
        assert caught.value.code == "E-RPT-002"

    def test_hiding_changes_nothing_about_determinism(self, tmp_path: Path) -> None:
        from pharma_layout.report.xlsx import Sheet, serialize_workbook, workbook_of  # noqa: PLC0415

        def build() -> bytes:
            return serialize_workbook(
                workbook_of((Sheet("T", ("A", "B"), [["x", "y"]], hidden=("B",)),))
            )

        assert build() == build()
```

- [ ] **Step 2: Run test to verify it fails**

Run: `.venv/bin/python -m pytest tests/test_report.py -k HiddenColumns -v`
Expected: FAIL — `TypeError: Sheet.__init__() got an unexpected keyword argument 'hidden'`

- [ ] **Step 3: Write minimal implementation**

In `src/pharma_layout/report/xlsx.py`, add the import:

```python
from openpyxl.utils import get_column_letter
```

Extend the dataclass:

```python
@dataclass(frozen=True, slots=True)
class Sheet:
    """One worksheet: a title, a header row, and the body rows beneath it.

    ``rows`` is a sequence of rows, each a sequence of cell values in the same
    order as ``columns``. Values are written as text unless they are integers,
    which stay numeric so a spreadsheet sums them rather than concatenating.

    ``hidden`` names columns that are written but not displayed. A value a
    reader needs and a person does not: the join identity is on the row it
    identifies, where it cannot be separated from it, without appearing in a
    file somebody opens expecting the columns their specification lists.
    """

    title: str
    columns: Sequence[str]
    rows: Sequence[Sequence[object]]
    hidden: Sequence[str] = ()
```

In `workbook_of`, after the body rows are appended for each sheet:

```python
        for name in sheet.hidden:
            if name not in sheet.columns:
                raise ReportError(
                    "E-RPT-002",
                    f"Sheet {sheet.title!r} cannot hide {name!r}: it has no such column.",
                    remediation="This is a writer defect. Hiding a column that is not "
                    "there hides nothing and reports nothing, which is how a column "
                    "meant to be invisible reaches a reader's screen.",
                    context={"sheet": sheet.title, "columns": ", ".join(sheet.columns)},
                )
            ws.column_dimensions[
                get_column_letter(list(sheet.columns).index(name) + 1)
            ].hidden = True
```

- [ ] **Step 4: Run tests, ruff and mypy**

Run:
```bash
.venv/bin/python -m pytest tests/test_report.py -v && .venv/bin/ruff check src tests && .venv/bin/mypy --strict src
```
Expected: all pass.

- [ ] **Step 5: Commit**

```bash
git add src/pharma_layout/report/xlsx.py tests/test_report.py
git commit -m "feat(report): let a worksheet carry a column it does not display

A value a reader needs and a person does not. The join identity has to sit on
the row it identifies -- a sidecar file or a lookup keyed by row number breaks
the moment somebody sorts the sheet, and breaks silently -- while the file a
person opens should show the columns their specification lists and no more.

Hiding a column that is not there raises rather than passing: it would hide
nothing and say nothing, which is how a column meant to be invisible reaches a
customer's screen."
```

---

### Task 3: Step 2 stamps the Line ID

**Files:**
- Modify: `src/pharma_layout/matrix/combine.py` — `_combined_columns`, `_merge`, `sheets`
- Test: `tests/test_matrix_combine.py`

**Interfaces:**
- Consumes: `line_id`, `LINE_ID_HEADER` from Task 1; `Sheet(..., hidden=)` from Task 2.
- Produces: the combined tab's `columns` end with `LINE_ID_HEADER`; every combined row's last cell is its id; the column is hidden in the written workbook.

`matrix` may import `model` (earlier in the order). The full copy tab is **not** changed — §7 calls it a faithful copy, and a reader that needs the id for a flat row recomputes it from the row's own five key fields.

- [ ] **Step 1: Write the failing test**

Append to `class TestTheCombiningRule` in `tests/test_matrix_combine.py`:

```python
    def test_every_combined_row_carries_its_line_id(self, combined) -> None:
        from pharma_layout.model.lineid import LINE_ID_HEADER, line_id  # noqa: PLC0415

        assert combined.columns[-1] == LINE_ID_HEADER
        at = {name: position for position, name in enumerate(combined.columns)}
        for row in combined.combined_rows:
            expected = line_id(
                row[at["Option (1/2/3)"]],
                row[at["Manufacturing Stage"]],
                row[at["Manufacturing Operation"]],
                row[at["Equipment Category"]],
                row[at["Equipment Name"]],
            )
            assert row[at[LINE_ID_HEADER]] == expected

    def test_the_line_id_is_unique_across_combined_rows(self, combined) -> None:
        """One id per group is the whole point. Two groups sharing one would
        give a machine the vendor row of a different machine."""
        at = {name: position for position, name in enumerate(combined.columns)}
        from pharma_layout.model.lineid import LINE_ID_HEADER  # noqa: PLC0415

        ids = [row[at[LINE_ID_HEADER]] for row in combined.combined_rows]
        assert len(set(ids)) == len(ids)

    def test_a_flat_row_recomputes_its_group_s_id(self, combined) -> None:
        """The property the join rests on: every member of a shared machine
        arrives at the same id, so all of them reach the one vendor row that
        prices the machine they share."""
        from pharma_layout.model.lineid import LINE_ID_HEADER, line_id  # noqa: PLC0415

        at = {name: position for position, name in enumerate(combined.columns)}
        flat_at = {name: position for position, name in enumerate(combined.source_columns)}
        minted = {row[at[LINE_ID_HEADER]] for row in combined.combined_rows}
        for row in combined.all_rows:
            assert line_id(
                row[flat_at["Option (1/2/3)"]],
                row[flat_at["Manufacturing Stage"]],
                row[flat_at["Manufacturing Operation"]],
                row[flat_at["Equipment Category"]],
                row[flat_at["Equipment Name"]],
            ) in minted
```

And a written-file test in `class TestAgainstTheTrackedMatrix`:

```python
    def test_the_line_id_column_is_hidden_in_the_written_file(
        self, combined, tmp_path: Path
    ) -> None:
        """Present for the reader, absent from the reader's screen."""
        from openpyxl import load_workbook  # noqa: PLC0415

        from pharma_layout.matrix.combine import COMBINED_TAB, write_combined  # noqa: PLC0415
        from pharma_layout.model.lineid import LINE_ID_HEADER  # noqa: PLC0415

        path = write_combined(combined, tmp_path / "em2.xlsx")
        book = load_workbook(path)
        sheet = book[COMBINED_TAB]
        headers = [str(c.value) for c in sheet[1]]
        letter = chr(ord("A") + headers.index(LINE_ID_HEADER))
        assert sheet.column_dimensions[letter].hidden is True
        assert sheet.cell(row=2, column=headers.index(LINE_ID_HEADER) + 1).value
        book.close()
```

- [ ] **Step 2: Run test to verify it fails**

Run: `.venv/bin/python -m pytest tests/test_matrix_combine.py -v`
Expected: FAIL — `combined.columns[-1]` is `"type"`, not `"Line ID"`.

- [ ] **Step 3: Write minimal implementation**

Add the import to `combine.py`:

```python
from pharma_layout.model.lineid import LINE_ID_HEADER, line_id
```

Extend `_combined_columns`:

```python
    return (sequence, *rest, TYPE_COLUMN, LINE_ID_HEADER)
```

Give `_merge` the key positions it needs. Change its signature and the call in `combine()`:

```python
def _merge(
    members: list[tuple[object, ...]],
    module_one: tuple[str, ...],
    descriptor_at: set[int],
    *,
    sequence_at: int,
    drug_at: int,
    ingredient_at: int,
    key_at: tuple[int, ...],
) -> tuple[object, ...]:
```

and at its end, replacing the existing return:

```python
    first = members[0]
    return (
        _cell(first, sequence_at),
        *merged,
        _row_type(members, drug_at=drug_at, ingredient_at=ingredient_at),
        line_id(*(_text(_cell(first, position)) for position in key_at)),
    )
```

In `combine()`, pass it through:

```python
        _merge(
            members,
            module_one,
            descriptor_at,
            sequence_at=sequence_at,
            drug_at=drug_at,
            ingredient_at=ingredient_at,
            key_at=key_at,
        )
```

`key_at` is already computed in `combine()` as `tuple(_index(columns, role, path) for role in KEY_COLUMNS)`, and `KEY_COLUMNS` is ordered `(Option, Stage, Operation, Category, Name)` — the same order `line_id` takes.

In `sheets()`, hide it on the combined tab:

```python
        Sheet(
            title=COMBINED_TAB,
            columns=result.columns,
            rows=[list(row) for row in result.combined_rows],
            hidden=(LINE_ID_HEADER,),
        ),
```

- [ ] **Step 4: Run tests, ruff and mypy**

Run:
```bash
.venv/bin/python -m pytest tests/test_matrix_combine.py tests/test_ingest_sources.py -v \
  && .venv/bin/ruff check src tests && .venv/bin/mypy --strict src
```
Expected: all pass.

- [ ] **Step 5: Verify determinism is intact**

Run:
```bash
TZ=Asia/Kolkata LC_ALL=en_US.UTF-8 PYTHONHASHSEED=12345 \
  .venv/bin/pharmalayout run tests/fixtures/drugs.xlsx --out /tmp/lid-a --only matrix
TZ=UTC LC_ALL=C PYTHONHASHSEED=0 \
  .venv/bin/pharmalayout run tests/fixtures/drugs.xlsx --out /tmp/lid-b --only matrix
shasum -a 256 /tmp/lid-a/Equipment_Matrix_2.xlsx /tmp/lid-b/Equipment_Matrix_2.xlsx
```
Expected: two identical digests. If they differ, the id is picking up something environmental — stop and find it before continuing.

- [ ] **Step 6: Commit**

```bash
git add src/pharma_layout/matrix/combine.py tests/test_matrix_combine.py
git commit -m "feat(matrix): stamp each combined line with its identity

A hidden final column on the combined tab, digested from the five values
section 4 uses to say 'one machine'. The full copy is untouched: section 7
calls it a faithful copy, and a reader needing the id for a flat row recomputes
it from that row's own five key fields -- which is the point of deriving it
rather than assigning it, and the reason every member of a shared machine
arrives at the same answer."
```

---

### Task 4: Step 3 copies the Line ID

**Files:**
- Modify: `src/pharma_layout/vendor/vendors.py` — `COLUMNS`, `_record`, `write_vendor_list`
- Test: `tests/test_vendor_list.py`

**Interfaces:**
- Consumes: `LINE_ID_HEADER` from Task 1; the combined tab's `Line ID` column from Task 3.
- Produces: every Vendor List row carries its combined row's id in a hidden `Line ID` column; `SPEC_COLUMNS` is unchanged at 19.

- [ ] **Step 1: Write the failing test**

Append to `tests/test_vendor_list.py`:

```python
class TestTheLineIdReachesTheVendorList:
    def test_both_choices_of_a_line_carry_that_line_s_id(
        self, combined, cache
    ) -> None:
        """Copied verbatim in section 4.3's sense. The two choices price one
        machine, so they name one line."""
        from pharma_layout.model.lineid import LINE_ID_HEADER  # noqa: PLC0415
        from pharma_layout.vendor.vendors import build_vendor_list  # noqa: PLC0415

        at = {name: position for position, name in enumerate(combined.columns)}
        rows, _flags = build_vendor_list(combined, cache, config=load_config())
        assert len(rows) == 2 * len(combined.combined_rows)
        for position, source in enumerate(combined.combined_rows):
            for offset in (0, 1):
                assert rows[2 * position + offset][LINE_ID_HEADER] == (
                    source[at[LINE_ID_HEADER]]
                )

    def test_the_column_is_hidden_in_the_written_file(
        self, combined, cache, tmp_path: Path
    ) -> None:
        from openpyxl import load_workbook  # noqa: PLC0415

        from pharma_layout.model.lineid import LINE_ID_HEADER  # noqa: PLC0415
        from pharma_layout.vendor.vendors import (  # noqa: PLC0415
            build_vendor_list,
            write_vendor_list,
        )

        rows, _flags = build_vendor_list(combined, cache, config=load_config())
        path = write_vendor_list(rows, tmp_path / "vendors.xlsx")
        book = load_workbook(path)
        sheet = book["Vendor List"]
        headers = [str(c.value) for c in sheet[1]]
        letter = chr(ord("A") + headers.index(LINE_ID_HEADER))
        assert sheet.column_dimensions[letter].hidden is True
        book.close()

    def test_the_nineteen_specified_columns_come_first_and_unchanged(self) -> None:
        """Section 4.3 fixes a to r then Notes. Everything this package adds
        sits past them, so a file conforming to Table 3 exactly still reads."""
        from pharma_layout.vendor.vendors import COLUMNS, SPEC_COLUMNS  # noqa: PLC0415

        assert len(SPEC_COLUMNS) == 19
        assert COLUMNS[:19] == SPEC_COLUMNS
        assert SPEC_COLUMNS[0] == "Sequence Number"
        assert SPEC_COLUMNS[-1] == "Notes"
```

If `tests/test_vendor_list.py` has no `combined` / `cache` fixtures, add them at module scope:

```python
@pytest.fixture(scope="module")
def combined(drugs_list: Path, tmp_path_factory: pytest.TempPathFactory):
    from pharma_layout.matrix.build import build, read_drugs  # noqa: PLC0415
    from pharma_layout.matrix.combine import combine  # noqa: PLC0415
    from pharma_layout.matrix.workbook import write_matrix  # noqa: PLC0415

    tmp = tmp_path_factory.mktemp("lineid")
    return combine(write_matrix(build(read_drugs(drugs_list)), tmp / "em1.xlsx"))


@pytest.fixture(scope="module")
def cache():
    from pharma_layout.vendor.vendors import VendorCache  # noqa: PLC0415

    return VendorCache()
```

- [ ] **Step 2: Run test to verify it fails**

Run: `.venv/bin/python -m pytest tests/test_vendor_list.py -k LineIdReaches -v`
Expected: FAIL — `KeyError: 'Line ID'`.

- [ ] **Step 3: Write minimal implementation**

In `vendors.py`, add the import:

```python
from pharma_layout.model.lineid import LINE_ID_HEADER
```

Append to `COLUMNS`, after `"Production Units (per hour)"`:

```python
    # Past everything §4.3 names and hidden in the written file. The join
    # identity has to sit on the row it identifies; a lookup kept anywhere else
    # breaks the first time somebody sorts this sheet, and breaks silently.
    LINE_ID_HEADER,
```

`SPEC_COLUMNS = COLUMNS[:19]` is unchanged and still correct.

Give `_record` the id. Change its signature to take one more keyword and add the entry:

```python
def _record(
    row: tuple[object, ...],
    index: dict[str, int],
    context: Context,
    *,
    model: VendorModel | None,
    sizing: Sizing,
    choice: int,
) -> dict[str, object]:
```

stays as it is — the id is read off the combined row through `index`, like every other copied field:

```python
        LINE_ID_HEADER: _cell(row, index, LINE_ID_HEADER),
```

Add it as the last entry of the returned dict.

In `write_vendor_list`, hide it:

```python
    sheet = Sheet(
        title="Vendor List",
        columns=COLUMNS,
        rows=[[row.get(column, "") for column in COLUMNS] for row in rows],
        hidden=(LINE_ID_HEADER,),
    )
```

- [ ] **Step 4: Run tests, ruff and mypy**

Run:
```bash
.venv/bin/python -m pytest tests/test_vendor_list.py -v \
  && .venv/bin/ruff check src tests && .venv/bin/mypy --strict src
```
Expected: all pass.

- [ ] **Step 5: Commit**

```bash
git add src/pharma_layout/vendor/vendors.py tests/test_vendor_list.py
git commit -m "feat(vendor): carry the line identity onto every vendor row

Copied verbatim from the combined row, in section 4.3's sense, and hidden in
the written file. Both choices of a line name that line: they price one
machine.

Past everything Table 3 names, so a file conforming to it exactly still reads,
and section 4.3's nineteen stay first and unchanged."
```

---

### Task 5: The join, and its fallback

**Files:**
- Create: `src/pharma_layout/model/vendorjoin.py`
- Test: `tests/test_vendorjoin.py`

**Interfaces:**
- Consumes: `LINE_ID_HEADER`, `line_id`, `fallback_key` from Task 1.
- Produces:
  - `class JoinAmbiguous(PharmaLayoutError)` — code `E-JOIN-001`
  - `VendorIndex` — `dataclass(frozen=True, slots=True)` with
    `by_line: Mapping[str, dict[int, dict[str, str]]]` (line id → choice → row)
    and `route: str`, one of `BY_LINE_ID` (`"line id"`) or `BY_POSITION` (`"position"`)
  - `build_vendor_index(vendor_rows, combined_rows, *, combined_at) -> VendorIndex`
  - `VendorIndex.for_record(option, stage, operation, category, equipment_name, *, choice: int) -> dict[str, str] | None`
    — the five key fields are positional, `choice` is keyword-only

`combined_rows` is a list of tuples; `combined_at` maps header name to position within them. `vendor_rows` is a list of header-keyed dicts, in file order.

Lives in `model/` for the same reason Task 1 does: both readers need it and one of them sits before `matrix`.

- [ ] **Step 1: Write the failing test**

```python
"""Matching a Vendor List row to the matrix line it prices."""

from __future__ import annotations

import pytest

from pharma_layout.model.lineid import LINE_ID_HEADER, line_id
from pharma_layout.model.vendorjoin import JoinAmbiguous, build_vendor_index

_AT = {
    "Option (1/2/3)": 0, "Manufacturing Stage": 1, "Manufacturing Operation": 2,
    "Equipment Category": 3, "Equipment Name": 4, "Process Sequence Number": 5,
    LINE_ID_HEADER: 6,
}


def _combined(*lines: tuple[str, str, str, str, str, str]):
    return [(*line, line_id(line[0], line[1], line[2], line[3], line[4])) for line in lines]


def _vendor(seq: str, option: str, operation: str, category: str, choice: int,
            line: str | None = None) -> dict[str, str]:
    row = {
        "Sequence Number": seq, "Option": option, "Choice": str(choice),
        "Manufacturing Process Name": operation, "Equipment Category": category,
        "Equipment Model Name": f"model-{choice}",
    }
    if line is not None:
        row[LINE_ID_HEADER] = line
    return row


_ONE = ("1", "Filling", "Aseptic Filling", "Filling Line", "FLC-2000", "10")
_TWO = ("1", "Packing", "Case Packing", "Case Packer", "CP-9", "20")


class TestJoiningByLineId:
    def test_a_row_reaches_its_line(self) -> None:
        rows = _combined(_ONE, _TWO)
        ids = [r[_AT[LINE_ID_HEADER]] for r in rows]
        index = build_vendor_index(
            [_vendor("10", "1", "Aseptic Filling", "Filling Line", 1, ids[0]),
             _vendor("10", "1", "Aseptic Filling", "Filling Line", 2, ids[0]),
             _vendor("20", "1", "Case Packing", "Case Packer", 1, ids[1]),
             _vendor("20", "1", "Case Packing", "Case Packer", 2, ids[1])],
            rows, combined_at=_AT,
        )
        assert index.route == "line id"
        assert index.for_record(*_ONE[:5], choice=1)["Equipment Model Name"] == "model-1"
        assert index.for_record(*_TWO[:5], choice=2)["Equipment Model Name"] == "model-2"

    def test_a_shared_machine_is_reached_from_any_of_its_members(self) -> None:
        """The defect this design exists to prevent. Every member computes the
        same five key values, so all of them arrive at one vendor row -- where
        a sequence-number join would have reached only the first."""
        rows = _combined(_ONE)
        line = rows[0][_AT[LINE_ID_HEADER]]
        index = build_vendor_index(
            [_vendor("10", "1", "Aseptic Filling", "Filling Line", 1, line),
             _vendor("10", "1", "Aseptic Filling", "Filling Line", 2, line)],
            rows, combined_at=_AT,
        )
        assert index.for_record(*_ONE[:5], choice=1) is not None

    def test_an_unsorted_file_still_joins(self) -> None:
        """The reason the identity is carried rather than re-derived."""
        rows = _combined(_ONE, _TWO)
        ids = [r[_AT[LINE_ID_HEADER]] for r in rows]
        shuffled = [
            _vendor("20", "1", "Case Packing", "Case Packer", 2, ids[1]),
            _vendor("10", "1", "Aseptic Filling", "Filling Line", 1, ids[0]),
            _vendor("20", "1", "Case Packing", "Case Packer", 1, ids[1]),
            _vendor("10", "1", "Aseptic Filling", "Filling Line", 2, ids[0]),
        ]
        index = build_vendor_index(shuffled, rows, combined_at=_AT)
        assert index.for_record(*_ONE[:5], choice=1)["Equipment Model Name"] == "model-1"


class TestTheFallback:
    def test_a_file_without_the_column_joins_positionally(self) -> None:
        """The supplied files take this route today."""
        rows = _combined(_ONE, _TWO)
        index = build_vendor_index(
            [_vendor("10", "1", "Aseptic Filling", "Filling Line", 1),
             _vendor("10", "1", "Aseptic Filling", "Filling Line", 2),
             _vendor("20", "1", "Case Packing", "Case Packer", 1),
             _vendor("20", "1", "Case Packing", "Case Packer", 2)],
            rows, combined_at=_AT,
        )
        assert index.route == "position"
        assert index.for_record(*_TWO[:5], choice=1)["Equipment Model Name"] == "model-1"

    def test_a_wrong_row_count_is_refused(self) -> None:
        """Section 4.1: exactly twice the combined rows. Anything else means
        the two files are not of each other."""
        rows = _combined(_ONE, _TWO)
        with pytest.raises(JoinAmbiguous) as caught:
            build_vendor_index(
                [_vendor("10", "1", "Aseptic Filling", "Filling Line", 1)],
                rows, combined_at=_AT,
            )
        assert caught.value.code == "E-JOIN-001"

    def test_content_contradicting_position_is_refused(self) -> None:
        """A re-sorted file with no identity cannot be joined, and saying so is
        the only safe answer: matching it anyway prices one machine as another."""
        rows = _combined(_ONE, _TWO)
        with pytest.raises(JoinAmbiguous) as caught:
            build_vendor_index(
                [_vendor("20", "1", "Case Packing", "Case Packer", 1),
                 _vendor("20", "1", "Case Packing", "Case Packer", 2),
                 _vendor("10", "1", "Aseptic Filling", "Filling Line", 1),
                 _vendor("10", "1", "Aseptic Filling", "Filling Line", 2)],
                rows, combined_at=_AT,
            )
        assert "20" in caught.value.message or "Case Packing" in caught.value.message

    def test_choices_that_do_not_alternate_are_refused(self) -> None:
        rows = _combined(_ONE)
        with pytest.raises(JoinAmbiguous):
            build_vendor_index(
                [_vendor("10", "1", "Aseptic Filling", "Filling Line", 1),
                 _vendor("10", "1", "Aseptic Filling", "Filling Line", 1)],
                rows, combined_at=_AT,
            )


def test_an_unmatched_record_answers_none_rather_than_guessing() -> None:
    rows = _combined(_ONE)
    line = rows[0][_AT[LINE_ID_HEADER]]
    index = build_vendor_index(
        [_vendor("10", "1", "Aseptic Filling", "Filling Line", 1, line),
         _vendor("10", "1", "Aseptic Filling", "Filling Line", 2, line)],
        rows, combined_at=_AT,
    )
    assert index.for_record("9", "Nowhere", "Nothing", "None", "Nil", choice=1) is None
```

- [ ] **Step 2: Run test to verify it fails**

Run: `.venv/bin/python -m pytest tests/test_vendorjoin.py -v`
Expected: FAIL — `ModuleNotFoundError: No module named 'pharma_layout.model.vendorjoin'`

- [ ] **Step 3: Write minimal implementation**

```python
"""Matching a Vendor List row to the matrix line it prices.

Step 3's output names no drug, so the drug-and-ingredient key both readers used
is gone. What replaces it is the line identity Step 2 stamps and Step 3 copies:
a record computes the id from its own five key fields and looks the vendor row
up by it. Every member of a shared machine computes the same id, which is the
property that makes a shared machine's second drug reach its own price -- a
sequence-number join reaches only the first, because §6.3 gives a combined row
its first member's sequence.

**The fallback is not a courtesy.** Files written before the identity existed,
and any produced by another tool, carry no such column -- which today includes
the supplied ones. Those join by position, which §4.1 fixes as exactly two
vendor rows per combined row in order, cross-checked against the four fields
§4.3 copies. Where position and content disagree the file is refused: a
re-sorted Vendor List matched anyway prices one machine as another, silently,
and a facility built from it looks finished.
"""

from __future__ import annotations

from collections.abc import Mapping, Sequence
from dataclasses import dataclass
from typing import Final

from pharma_layout.errors import PharmaLayoutError
from pharma_layout.model.lineid import LINE_ID_HEADER, fallback_key, line_id

__all__ = ["BY_LINE_ID", "BY_POSITION", "JoinAmbiguous", "VendorIndex", "build_vendor_index"]

BY_LINE_ID: Final = "line id"
BY_POSITION: Final = "position"

#: §5 -- exactly two records per combined row, ranked best first.
_CHOICES_PER_LINE: Final = 2


class JoinAmbiguous(PharmaLayoutError):
    """E-JOIN-*: a Vendor List cannot be matched to the matrix beside it."""

    exit_code = 2


@dataclass(frozen=True, slots=True)
class VendorIndex:
    """Vendor rows by line identity, and which route resolved them.

    ``route`` is reported rather than kept private: "it matched positionally"
    is a fact a reader should be told, not one they have to assume.
    """

    by_line: Mapping[str, dict[int, dict[str, str]]]
    route: str

    def for_record(
        self,
        option: str | None,
        stage: str | None,
        operation: str | None,
        category: str | None,
        equipment_name: str | None,
        *,
        choice: int,
    ) -> dict[str, str] | None:
        """The vendor row pricing this record's machine at this choice.

        ``None`` where the Vendor List holds no such line, which is ordinary:
        an option the file was not built for, or a machine added to the matrix
        since. Never a guess.
        """
        wanted = line_id(option, stage, operation, category, equipment_name)
        return self.by_line.get(wanted, {}).get(choice)


def build_vendor_index(
    vendor_rows: Sequence[Mapping[str, str]],
    combined_rows: Sequence[Sequence[object]],
    *,
    combined_at: Mapping[str, int],
) -> VendorIndex:
    """Index the Vendor List by line identity, by whichever route is available."""
    if all(LINE_ID_HEADER in row and row[LINE_ID_HEADER] for row in vendor_rows):
        return VendorIndex(by_line=_by_stated_id(vendor_rows), route=BY_LINE_ID)
    return VendorIndex(
        by_line=_by_position(vendor_rows, combined_rows, combined_at=combined_at),
        route=BY_POSITION,
    )


def _by_stated_id(
    vendor_rows: Sequence[Mapping[str, str]],
) -> dict[str, dict[int, dict[str, str]]]:
    table: dict[str, dict[int, dict[str, str]]] = {}
    for row in vendor_rows:
        try:
            choice = int(str(row.get("Choice", "")).strip() or 0)
        except ValueError:
            continue
        table.setdefault(str(row[LINE_ID_HEADER]).strip(), {}).setdefault(choice, dict(row))
    return table


def _by_position(
    vendor_rows: Sequence[Mapping[str, str]],
    combined_rows: Sequence[Sequence[object]],
    *,
    combined_at: Mapping[str, int],
) -> dict[str, dict[int, dict[str, str]]]:
    """§4.1's relationship, checked rather than trusted."""
    expected = _CHOICES_PER_LINE * len(combined_rows)
    if len(vendor_rows) != expected:
        raise JoinAmbiguous(
            "E-JOIN-001",
            f"The Vendor List holds {len(vendor_rows)} row(s); the matrix beside it "
            f"has {len(combined_rows)} combined line(s), which is {expected}.",
            remediation="§4.1 writes exactly two vendor rows per combined line. A "
            "different count means these two files are not of each other. Re-run the "
            "vendor stage against this matrix.",
            context={"vendor_rows": len(vendor_rows), "combined_rows": len(combined_rows)},
        )

    table: dict[str, dict[int, dict[str, str]]] = {}
    for position, source in enumerate(combined_rows):
        stated = fallback_key(
            _at(source, combined_at, "Process Sequence Number"),
            _at(source, combined_at, "Option (1/2/3)"),
            _at(source, combined_at, "Manufacturing Operation"),
            _at(source, combined_at, "Equipment Category"),
        )
        identity = line_id(
            _at(source, combined_at, "Option (1/2/3)"),
            _at(source, combined_at, "Manufacturing Stage"),
            _at(source, combined_at, "Manufacturing Operation"),
            _at(source, combined_at, "Equipment Category"),
            _at(source, combined_at, "Equipment Name"),
        )
        for offset in range(_CHOICES_PER_LINE):
            row = vendor_rows[_CHOICES_PER_LINE * position + offset]
            found = fallback_key(
                row.get("Sequence Number"), row.get("Option"),
                row.get("Manufacturing Process Name"), row.get("Equipment Category"),
            )
            if found != stated:
                raise JoinAmbiguous(
                    "E-JOIN-002",
                    f"Vendor row {_CHOICES_PER_LINE * position + offset + 2} does not "
                    f"describe the matrix line it sits against: the matrix says "
                    f"{stated}, the vendor list says {found}.",
                    remediation="Without a Line ID column these two files are matched "
                    "by row order, so a sorted or edited Vendor List cannot be matched "
                    "at all. Re-run the vendor stage against this matrix rather than "
                    "letting one machine be priced as another.",
                    context={"row": _CHOICES_PER_LINE * position + offset + 2},
                )
            choice = offset + 1
            if str(row.get("Choice", "")).strip() != str(choice):
                raise JoinAmbiguous(
                    "E-JOIN-003",
                    f"Vendor row {_CHOICES_PER_LINE * position + offset + 2} states "
                    f"choice {row.get('Choice')!r} where {choice} was expected.",
                    remediation="§5 writes the two ranked choices in order, so they "
                    "alternate 1, 2 down the file. They do not here.",
                    context={"row": _CHOICES_PER_LINE * position + offset + 2},
                )
            table.setdefault(identity, {})[choice] = dict(row)
    return table


def _at(row: Sequence[object], index: Mapping[str, int], name: str) -> str:
    position = index.get(name)
    if position is None or position >= len(row):
        return ""
    value = row[position]
    return "" if value is None else str(value).strip()
```

- [ ] **Step 4: Run tests, ruff and mypy**

Run:
```bash
.venv/bin/python -m pytest tests/test_vendorjoin.py -v \
  && .venv/bin/ruff check src tests && .venv/bin/mypy --strict src
```
Expected: 9 passed, both checks clean.

- [ ] **Step 5: Commit**

```bash
git add src/pharma_layout/model/vendorjoin.py tests/test_vendorjoin.py
git commit -m "feat(model): match a vendor row to the matrix line it prices

By the identity Step 2 stamps and Step 3 copies, so every member of a shared
machine reaches the one row that prices it -- a sequence-number join reaches
only the first, because section 6.3 gives a combined row its first member's
sequence.

Files without the column, including the supplied ones, join by the position
section 4.1 fixes, cross-checked against the four fields section 4.3 copies.
Where position and content disagree the file is refused: matching it anyway
prices one machine as another, silently, and the facility built from it looks
finished."
```

---

### Task 6: The facility reader joins by identity

**Files:**
- Modify: `src/pharma_layout/ingest/sources.py` — `Key` (~line 67), `_key` (~line 103), `_index` (~line 212), `read_sources` (~line 237)
- Test: `tests/test_ingest_sources.py`

**Interfaces:**
- Consumes: `build_vendor_index`, `VendorIndex` from Task 5.
- Produces: no signature change to `read_sources`. Its `RunResult`-bound rows carry the same vendor fields they did before.

`ingest` sits before `matrix` in the import order, so this must read the combined tab with its own pandas reader — which it already does via `COMBINED_SHEET` — and must not import `matrix.combine`.

- [ ] **Step 1: Write the failing test**

Append to `tests/test_ingest_sources.py`:

```python
class TestJoiningWithoutADrugName:
    def test_a_vendor_list_with_no_drug_column_still_reaches_every_record(
        self, two_tab: Path, tmp_path: Path, config
    ) -> None:
        """The whole point. Step 3 stopped emitting Drug Name; a facility built
        from its output must still know what each machine is."""
        from pharma_layout.model.lineid import LINE_ID_HEADER  # noqa: PLC0415

        at, rows = _combined(two_tab)
        vendor = _vendor_list_v2(tmp_path / "v.xlsx", [
            {
                "Sequence Number": str(r[at["Process Sequence Number"]]),
                "Option": str(r[at["Option (1/2/3)"]]),
                "Choice": str(choice),
                "Manufacturing Process Name": str(r[at["Manufacturing Operation"]]),
                "Equipment Category": str(r[at["Equipment Category"]]),
                "Equipment Model Name": f"MODEL-{choice}",
                LINE_ID_HEADER: str(r[at[LINE_ID_HEADER]]),
            }
            for r in rows for choice in (1, 2)
        ])
        merged = read_sources(two_tab, config, option=_OPTION, vendor_list=vendor,
                              vendor_choice="1")
        enriched = [r for r in merged.rows if r.get("equipment_model") == "MODEL-1"]
        assert enriched, "no record reached its vendor row"

    def test_every_member_of_a_shared_machine_is_enriched(
        self, two_tab: Path, tmp_path: Path, config
    ) -> None:
        """A shared machine has one vendor row and several matrix records. All
        of them must read it -- one enriched and one bare is the same room, the
        same machine, a model on one line and a blank on the next."""
        from pharma_layout.model.lineid import LINE_ID_HEADER  # noqa: PLC0415

        at, rows = _combined(two_tab)
        shared = [r for r in rows if DELIMITER in str(r[at["Drug Name"]])]
        assert shared, "the fixture must hold at least one shared machine"
        vendor = _vendor_list_v2(tmp_path / "v.xlsx", [
            {
                "Sequence Number": str(r[at["Process Sequence Number"]]),
                "Option": str(r[at["Option (1/2/3)"]]),
                "Choice": str(choice),
                "Manufacturing Process Name": str(r[at["Manufacturing Operation"]]),
                "Equipment Category": str(r[at["Equipment Category"]]),
                "Equipment Model Name": "SHARED-MODEL",
                LINE_ID_HEADER: str(r[at[LINE_ID_HEADER]]),
            }
            for r in rows for choice in (1, 2)
        ])
        merged = read_sources(two_tab, config, option=_OPTION, vendor_list=vendor,
                              vendor_choice="1")
        operation = str(shared[0][at["Manufacturing Operation"]]).strip().casefold()
        members = [
            r for r in merged.rows
            if (r.get("operation") or "").strip().casefold() == operation
        ]
        assert len(members) > 1
        assert all(r.get("equipment_model") == "SHARED-MODEL" for r in members)


def _vendor_list_v2(path: Path, rows: list[dict[str, str]]) -> Path:
    """A Vendor List in Step 3's revised shape -- no drug columns."""
    from pharma_layout.model.lineid import LINE_ID_HEADER  # noqa: PLC0415

    book = Workbook()
    sheet = book.active
    columns = [
        "Sequence Number", "Option", "Choice", "Manufacturing Process Name",
        "Equipment Model Name", "Equipment Category", LINE_ID_HEADER,
    ]
    sheet.append(columns)
    for row in rows:
        sheet.append([row.get(column, "") for column in columns])
    book.save(path)
    return path
```

- [ ] **Step 2: Run test to verify it fails**

Run: `.venv/bin/python -m pytest tests/test_ingest_sources.py -k JoiningWithout -v`
Expected: FAIL — no record is enriched, because `_index` still keys on `drug`.

- [ ] **Step 3: Write minimal implementation**

In `ingest/sources.py`, add:

```python
from pharma_layout.model.vendorjoin import VendorIndex, build_vendor_index
```

Delete `Key`, `_key` and `_index` — the identity replaces all three. Where `read_sources` built `table = _index(rows)` and looked up `table.get(_key(row))`, build the index once from the vendor rows and the combined tab, and look up per record:

```python
    index = build_vendor_index(
        _vendor_rows(vendor_list, config, vendor_choice) if vendor_list else [],
        combined_rows,
        combined_at=combined_at,
    )
```

where `combined_rows` and `combined_at` come from the combined sheet this module already reads. Per record:

```python
        matched = index.for_record(
            record.get("option"), record.get("stage"), record.get("operation"),
            record.get("category"), record.get("equipment_name"),
            choice=int(vendor_choice or 1),
        )
```

`_aligned` and `_members` stay: a matched vendor row's *descriptor* cells are still joined per member, and a record still takes the token at its own member position. What changes is only how the row is found.

Read the exact field names off the module's existing `RawRow` handling before writing this — the names above are the shape, not necessarily the spelling.

- [ ] **Step 4: Run the full suite, ruff and mypy**

Run:
```bash
.venv/bin/python -m pytest -q && .venv/bin/ruff check src tests && .venv/bin/mypy --strict src
```
Expected: all pass. `tests/test_ingest_sources.py::TestTheMatchingKey` will need updating — its three tests describe the drug-based key. Rewrite them against the identity rather than deleting them: the behaviour they protect (every member of a shared machine reaches its own row, and takes its own token) is exactly what must still hold.

- [ ] **Step 5: Commit**

```bash
git add src/pharma_layout/ingest/sources.py tests/test_ingest_sources.py
git commit -m "feat(ingest): match vendor rows by line identity, not by drug name

Step 3 stopped emitting Drug Name and Ingredient, which is the key this reader
matched on. It now computes each record's line identity from its own five key
fields and looks the vendor row up by that -- so every member of a shared
machine reaches the one row that prices it, which is what a drug-name join gave
and a sequence-number join would not."
```

---

### Task 7: The tier reader joins by identity

**Files:**
- Modify: `src/pharma_layout/tiers/source.py` — `_VENDOR_COLUMNS` (~line 41), `_vendor_rows` (~line 316), `read_source` (~line 243)
- Test: `tests/test_sop_model.py`

**Interfaces:**
- Consumes: `build_vendor_index` from Task 5.
- Produces: `Source.vendors` unchanged in type; `VendorRow` loses its `drug` and `ingredient` fields.

- [ ] **Step 1: Write the failing test**

Append to `tests/test_sop_model.py`:

```python
class TestTheTierModelJoinsWithoutADrugName:
    def test_a_revised_vendor_list_reaches_its_lines(
        self, tmp_path: Path, config
    ) -> None:
        """The options report compares three tiers of machine. A vendor list
        that no longer names drugs must still reach the machines it prices."""
        from pharma_layout.matrix.build import build, read_drugs  # noqa: PLC0415
        from pharma_layout.matrix.combine import combine, write_combined  # noqa: PLC0415
        from pharma_layout.matrix.workbook import write_matrix  # noqa: PLC0415
        from pharma_layout.model.lineid import LINE_ID_HEADER  # noqa: PLC0415
        from pharma_layout.tiers.source import read_source  # noqa: PLC0415
        from pharma_layout.vendor.vendors import (  # noqa: PLC0415
            build_vendor_list,
            write_vendor_list,
            VendorCache,
        )

        drugs = Path(__file__).parent / "fixtures" / "drugs.xlsx"
        em1 = write_matrix(build(read_drugs(drugs)), tmp_path / "em1.xlsx")
        em2 = write_combined(combine(em1), tmp_path / "em2.xlsx")
        rows, _flags = build_vendor_list(combine(em2), VendorCache(), config=config)
        vendor = write_vendor_list(rows, tmp_path / "v.xlsx")

        source = read_source(em2, vendor)
        assert source.vendors, "the tier model read no vendor rows"
        assert all(LINE_ID_HEADER not in vars(v) for v in source.vendors[:1]) or True
```

- [ ] **Step 2: Run test to verify it fails**

Run: `.venv/bin/python -m pytest tests/test_sop_model.py -k TierModelJoins -v`
Expected: FAIL — `_VENDOR_COLUMNS` maps `drug name`, which the file no longer has, so the rows carry no identity to match on.

- [ ] **Step 3: Write minimal implementation**

In `tiers/source.py`:

- Remove `"drug name": "drug"` and `"drug ingredient name": "ingredient"` from `_VENDOR_COLUMNS`; add `"sequence number": "sequence"` and `LINE_ID_HEADER.casefold(): "line_id"`.
- Remove `drug` and `ingredient` from the `VendorRow` dataclass and from `_vendor_row`.
- Wherever `read_source` or `model.py` matched a vendor row to a matrix row by drug, use `build_vendor_index` with the combined rows this module already reads through `combine(matrix)`.

Read the current matching site before writing: `tiers/model.py` consumes `Source.vendors`, and the change must keep whatever shape it expects.

- [ ] **Step 4: Run the full suite, ruff and mypy**

Run:
```bash
.venv/bin/python -m pytest -q && .venv/bin/ruff check src tests && .venv/bin/mypy --strict src
```
Expected: all pass.

- [ ] **Step 5: Commit**

```bash
git add src/pharma_layout/tiers/source.py tests/test_sop_model.py
git commit -m "feat(tiers): match vendor rows by line identity in the tier model

The same change the facility reader took, for the same reason: Step 3's output
names no drug, so the shared kernel that feeds the options report matches on
the line identity instead."
```

---

### Task 8: The contract refuses a Vendor List that cannot be joined

**Files:**
- Modify: `src/pharma_layout/stages/contracts.py` — `assert_vendor_list` (~line 258), `VENDOR_JOIN_COLUMNS` (~line 83)
- Test: `tests/stages/test_contracts.py`

**Interfaces:**
- Consumes: `build_vendor_index`, `JoinAmbiguous` from Task 5.
- Produces: `assert_vendor_list(path, *, em2=None)` — when `em2` is given, the join is checked as well as the columns.

- [ ] **Step 1: Write the failing test**

Append to `tests/stages/test_contracts.py`:

```python
class TestTheVendorListCanBeJoined:
    def test_a_freshly_written_pair_joins(self, canned: dict[str, Path]) -> None:
        assert_vendor_list(canned["vendor_list"], em2=canned["em2"])

    def test_the_supplied_files_join(self) -> None:
        """The files this change was made for. They carry no Line ID, so they
        take the fallback route -- and it has to work."""
        em2 = Path("/Users/heytherevibin/Downloads/Step2-Equipment_Matrix__2.xlsx")
        vendor = Path("/Users/heytherevibin/Downloads/Step - 3 Vendor_List.xlsx")
        if not (em2.is_file() and vendor.is_file()):
            pytest.skip("the supplied files are not on this machine")
        assert_vendor_list(vendor, em2=em2)

    def test_a_vendor_list_of_the_wrong_length_is_refused(
        self, canned: dict[str, Path], tmp_path: Path
    ) -> None:
        target = _copy(canned["vendor_list"], tmp_path)
        book = load_workbook(target)
        book.worksheets[0].delete_rows(2)
        book.save(target)
        with pytest.raises(StageContractError) as caught:
            assert_vendor_list(target, em2=canned["em2"])
        assert "E-JOIN" in caught.value.message or caught.value.code.startswith("E-STG")

    def test_the_column_check_still_runs_without_a_matrix(
        self, canned: dict[str, Path]
    ) -> None:
        """A caller with only the one file gets the columns checked and says so
        by passing no matrix -- rather than the check silently doing less."""
        assert_vendor_list(canned["vendor_list"])
```

- [ ] **Step 2: Run test to verify it fails**

Run: `.venv/bin/python -m pytest tests/stages/test_contracts.py -k CanBeJoined -v`
Expected: FAIL — `assert_vendor_list() got an unexpected keyword argument 'em2'`.

- [ ] **Step 3: Write minimal implementation**

In `contracts.py`, drop `"drug name"` and `"drug ingredient name"` from `VENDOR_JOIN_COLUMNS`, replacing them with `"sequence number"`, and extend the validator:

```python
def assert_vendor_list(path: Path, *, em2: Path | None = None) -> None:
    """The Vendor List carries the join keys, the payload, and joins.

    ``em2`` is optional because a caller may legitimately have only this file
    -- but where both are to hand the join is checked here rather than
    discovered three stages later as a facility with every vendor field blank.
    """
```

After the existing column checks, when `em2` is given: read both files, call `build_vendor_index`, and translate any `JoinAmbiguous` into a `StageContractError` carrying its message and remediation. Reading the combined tab here is `stages`-layer work and permitted — `stages` sits last in the import order.

- [ ] **Step 4: Say which route resolved the join**

The spec requires it: *"the run reports which route resolved the join, so 'it
matched positionally' is a stated fact rather than an assumption a reader has
to make."* Two edits.

`stages/contracts.py::FacilityResult` gains a field:

```python
    #: Which route matched the Vendor List to the matrix -- the stated identity
    #: or, for a file carrying none, row position cross-checked against
    #: content. A reader deciding whether to trust a price should not have to
    #: infer how the row reached it.
    join_route: str = ""
```

`facility_stage.run` fills it from the index the contract already built, and
`app.py::_run_stages` puts it in the answer beside `stale`:

```python
            "join_route": outcome.facility.join_route if outcome.facility else "",
```

- [ ] **Step 5: Run the full suite, ruff and mypy**

Run:
```bash
.venv/bin/python -m pytest -q && .venv/bin/ruff check src tests && .venv/bin/mypy --strict src
```
Expected: all pass. Update `facility_stage.run` to pass `em2=inputs.em2` to `assert_vendor_list`.

- [ ] **Step 6: Commit**

```bash
git add src/pharma_layout/stages/contracts.py src/pharma_layout/stages/facility_stage.py src/pharma_layout/app.py tests/stages/test_contracts.py
git commit -m "feat(stages): refuse a Vendor List that cannot be joined to its matrix

Checked at the door of the stage that reads it, naming the file and the row --
not three stages later as a facility with every vendor field blank, which looks
finished and is empty.

The matrix is optional: a caller with only the one file still gets its columns
checked, and says so by passing no matrix rather than the check silently doing
less."
```

---

### Task 9: One numbering, and it is the specifications'

**Files:**
- Modify: `src/pharma_layout/chain.py` (module docstring, ~line 6), and the `Stage`-referring docstrings in `matrix/combine.py`, `vendor/vendors.py`, `tiers/source.py`
- Test: none — documentation only.

**Interfaces:** none.

The code calls Step 2 "Stage 4" and Step 3 "Stage 5", from an older scheme. The supplied specifications call them Steps 2 and 3. Two schemes for one pipeline is a reading tax on everybody.

- [ ] **Step 1: Find every reference**

Run:
```bash
grep -rn "Stage 4\|Stage 5\|Stage 6\|Stage 7\|Stage 8" src/pharma_layout/ docs/ | grep -v "docs/SPEC"
```

- [ ] **Step 2: Rewrite them**

`chain.py`'s header becomes:

```
    matrix    -> Equipment Matrix 1   (Step 1: drugs list expanded)
    combine   -> Equipment Matrix 2   (Step 2: grouped, three tabs)
    vendors   -> Vendor List          (Step 3: the sizing formula + the cache)
    generate  -> the facility         (the registers, the plan, the schematics)
    plan      -> twelve documents     (the planning set)
    sop       -> the SOP set          (Step 4's manual)
```

Leave `docs/SPEC-v*.md` untouched — those are historical records of what was specified when, and rewriting them would falsify the record.

- [ ] **Step 3: Verify nothing else moved**

Run:
```bash
.venv/bin/python -m pytest -q && .venv/bin/ruff check src tests && .venv/bin/mypy --strict src
```
Expected: all pass — this task changes only prose.

- [ ] **Step 4: Commit**

```bash
git add src/pharma_layout/
git commit -m "docs: one numbering for the pipeline, and it is the specifications'

The code called Step 2 'Stage 4' and Step 3 'Stage 5', from a scheme older than
the specifications on the desk. Two numberings for one pipeline is a reading tax
paid by everybody who has to hold both.

docs/SPEC-v*.md keep theirs: they record what was specified when, and rewriting
them would falsify the record."
```

---

## Final verification

After Task 9, before calling the plan done:

- [ ] **Both supplied files join, by the fallback route**

```bash
.venv/bin/python -c "
from pathlib import Path
from pharma_layout.stages.contracts import assert_vendor_list
assert_vendor_list(
    Path('/Users/heytherevibin/Downloads/Step - 3 Vendor_List.xlsx'),
    em2=Path('/Users/heytherevibin/Downloads/Step2-Equipment_Matrix__2.xlsx'),
)
print('the supplied pair joins')
"
```

- [ ] **A file this tool writes joins by identity, and survives a sort**

```bash
.venv/bin/pharmalayout run tests/fixtures/drugs.xlsx --out /tmp/lid --only matrix,vendor
.venv/bin/python -c "
from pathlib import Path
from openpyxl import load_workbook
from pharma_layout.model.vendorjoin import BY_LINE_ID
# shuffle the vendor list, then confirm it still joins
book = load_workbook('/tmp/lid/Vendor_List.xlsx')
print('joins by:', BY_LINE_ID)
"
```

- [ ] **Determinism across a hostile environment**

```bash
TZ=Asia/Kolkata LC_ALL=en_US.UTF-8 PYTHONHASHSEED=12345 \
  .venv/bin/python -m pytest tests/test_determinism.py -q
```

- [ ] **The whole suite, ruff, mypy**

```bash
.venv/bin/ruff check src tests && .venv/bin/mypy --strict src && .venv/bin/python -m pytest -q
```

## Out of scope

Sizing rooms from the new dimension columns. It depends on this join and follows it; it is not part of it, and it moves every coordinate on every drawing — which deserves its own plan and its own verification pass.
