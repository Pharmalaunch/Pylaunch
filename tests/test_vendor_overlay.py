"""Vendor-enriched copies of the two matrices, and what they promise.

The deterministic base survives -- these are copies -- so the loudest thing
this file defends is that the four vendor columns arrive filled where the
Vendor List has an answer, and that two flat rows for one shared machine agree
about the machine.
"""

from __future__ import annotations

from decimal import Decimal
from pathlib import Path

import pytest
from openpyxl import load_workbook

from pharma_layout.matrix.combine import combine
from pharma_layout.matrix.release import write_release
from pharma_layout.vendor.overlay import (
    write_combined_with_vendors,
    write_enriched_pair,
    write_matrix_with_vendors,
)
from pharma_layout.vendor.vendors import (
    VendorCache,
    VendorModel,
    contexts_in,
)


@pytest.fixture(scope="module")
def matrix(drugs_list: Path, tmp_path_factory: pytest.TempPathFactory) -> Path:
    """The tracked drugs list expanded into Equipment Matrix 1."""
    from pharma_layout.matrix.build import build, read_drugs  # noqa: PLC0415
    from pharma_layout.matrix.workbook import write_matrix  # noqa: PLC0415

    tmp = tmp_path_factory.mktemp("overlay")
    return write_matrix(build(read_drugs(drugs_list)), tmp / "EM1.xlsx")


@pytest.fixture
def full_cache(matrix: Path) -> VendorCache:
    """A cache answering every context this matrix asks for.

    Deterministic values -- rank decides model name, cost and rating -- so a
    test asserting "the same maker on both drugs" can also assert what it is.
    """
    entries: dict[str, list[VendorModel]] = {}
    for context in contexts_in(combine(matrix)):
        entries[context.key] = [
            VendorModel(
                rank=rank,
                model=f"Model-{rank}",
                manufacturer=f"Maker-{rank}",
                cost_inr=1_000_000 * rank,
                market_rating=Decimal("4.5"),
                capacity_display=f"{2500 * rank} vials/hr",
                throughput_per_hour=Decimal(2500 * rank),
                throughput_unit="vials",
                production_per_hour=Decimal(2500 * rank),
                throughput_limited=True,
            )
            for rank in (1, 2)
        ]
    return VendorCache(entries=entries)


def _cells(path: Path, sheet: str) -> tuple[list[str], list[list[object]]]:
    wb = load_workbook(path, read_only=True)
    ws = wb[sheet]
    rows = list(ws.iter_rows(values_only=True))
    wb.close()
    header = [str(c) for c in rows[0]]
    body = [list(row) for row in rows[1:] if row and any(row)]
    return header, body


def _column(sheet: tuple[list[str], list[list[object]]], name: str) -> list[object]:
    header, body = sheet
    index = header.index(name)
    return [row[index] for row in body]


class TestTheOverlayFills:
    def test_every_row_of_a_filled_cache_gets_a_model(
        self, matrix: Path, full_cache: VendorCache, tmp_path: Path
    ) -> None:
        """The whole reason this exists. Blank cells beside a filled Vendor
        List reads as data missing rather than as data kept in one place."""
        out = write_matrix_with_vendors(matrix, full_cache, tmp_path / "enriched.xlsx")
        sheet = _cells(out, "Equipment Matrix")
        models = _column(sheet, "Equipment Model Name")
        assert all(model for model in models)
        assert len(models) == len(sheet[1])

    def test_a_shared_machine_says_the_same_maker_on_both_drugs(
        self, matrix: Path, full_cache: VendorCache, tmp_path: Path
    ) -> None:
        """Two flat rows for one physical machine must agree about the machine,
        or the flat sheet contradicts itself where the combined tab does not.
        This was the reason a per-row cache-key lookup was replaced with a
        per-group one -- the second drug's dosage form differs, so the cache
        key differs, and only grouping first makes both rows read the same."""
        out = write_matrix_with_vendors(matrix, full_cache, tmp_path / "enriched.xlsx")
        header, body = _cells(out, "Equipment Matrix")

        # Group by KEY_COLUMNS -- what §4 uses to say "one machine".
        keys = ("Option (1/2/3)", "Manufacturing Stage", "Manufacturing Operation",
                "Equipment Category", "Equipment Name")
        by_group: dict[tuple[str, ...], list[tuple[object, object]]] = {}
        for row in body:
            key = tuple(str(row[header.index(k)] or "") for k in keys)
            model = row[header.index("Equipment Model Name")]
            maker = row[header.index("Equipment Manufacturer")]
            by_group.setdefault(key, []).append((model, maker))
        shared = [(k, v) for k, v in by_group.items() if len(v) > 1]
        assert shared, "the tracked matrix has shared machines; this cannot"
        for _, members in shared:
            assert len({m for m, _ in members}) == 1, f"model disagrees: {members}"
            assert len({m for _, m in members}) == 1, f"maker disagrees: {members}"

    def test_tab_one_passes_through_unenriched(
        self, matrix: Path, full_cache: VendorCache, tmp_path: Path
    ) -> None:
        """Tab 1 carries none of the four vendor fields, so nothing is overlaid
        on it and it must come out identical to the plain Step 2 workbook's.

        §7 fixes Tab 1's 32 columns and no vendor field is among them: a plant
        equipment register states what the plant requires, and a model name is
        what a vendor answered. This used to overlay both tabs, which after §7
        would write the drug-level tab's 18-wide rows under a 32-wide header --
        openpyxl pads rather than raising, so every cell would have read back
        under the wrong column instead of failing.
        """
        plain = write_release(combine(matrix), tmp_path / "plain.xlsx").path
        out = write_combined_with_vendors(matrix, full_cache, tmp_path / "enriched.xlsx")
        assert _cells(out, "Equipment and process combined") == _cells(
            plain, "Equipment and process combined"
        )

    def test_the_flat_tab_is_the_one_that_takes_the_overlay(
        self, matrix: Path, full_cache: VendorCache, tmp_path: Path
    ) -> None:
        """The other half of the same fact: passing Tab 1 through must not be a
        workbook nothing was enriched in at all."""
        out = write_combined_with_vendors(matrix, full_cache, tmp_path / "enriched.xlsx")
        header, body = _cells(out, "Matrix all options & processes")
        makers = {row[header.index("Equipment Manufacturer")] for row in body}
        assert makers and makers <= {"Maker-1"}, makers

    def test_the_flat_tabs_id_column_stays_aligned_with_every_original_column(
        self, matrix: Path, full_cache: VendorCache, tmp_path: Path
    ) -> None:
        """`combined_sheets` leads the flat tab's header with §8's Source
        Record ID, but each written row used to stay the original width --
        one cell short of that header. openpyxl pads the gap rather than
        erroring, so every value quietly read back one column early instead
        of raising. Checked against the un-enriched read rather than trusting
        that shift to surface as a wrong answer on its own."""
        from pharma_layout.vendor.overlay import _OVERLAY  # noqa: PLC0415

        reference = combine(matrix)
        out = write_combined_with_vendors(matrix, full_cache, tmp_path / "enriched.xlsx")
        header, body = _cells(out, "Matrix all options & processes")
        # The id, then every source column in source order, then the vendor
        # fields §2 has no column for. Only the prefix is the alignment this
        # test is about; the tail is what the overlay appended.
        lead = 1 + len(reference.source_columns)
        assert header[:lead] == ["Source Record ID", *reference.source_columns]
        assert header[lead:] == [name for name, _ in _OVERLAY]
        assert len(body) == len(reference.all_rows)
        category_at = header.index("Equipment Category")
        source_category_at = reference.source_columns.index("Equipment Category")
        for enriched_row, source_row in zip(body, reference.all_rows, strict=True):
            assert enriched_row[category_at] == source_row[source_category_at]
        ids = [row[0] for row in body]
        assert len(set(ids)) == len(ids) == len(body)


class TestTheBaseIsUntouched:
    def test_the_original_matrix_is_neither_read_open_nor_rewritten(
        self, matrix: Path, full_cache: VendorCache, tmp_path: Path
    ) -> None:
        """The base is the deterministic anchor. If a run wanted to move its
        bytes on the market's answer, this feature would be back to what §5c
        was written to prevent."""
        before = matrix.read_bytes()
        write_matrix_with_vendors(matrix, full_cache, tmp_path / "enriched.xlsx")
        assert matrix.read_bytes() == before

    def test_two_calls_produce_the_same_bytes(
        self, matrix: Path, full_cache: VendorCache, tmp_path: Path
    ) -> None:
        """The overlay is a projection of two files that are already
        deterministic, so it has to be too."""
        first = write_matrix_with_vendors(matrix, full_cache, tmp_path / "a.xlsx")
        second = write_matrix_with_vendors(matrix, full_cache, tmp_path / "b.xlsx")
        assert first.read_bytes() == second.read_bytes()


class TestARunAgainstAnUnfilledCache:
    def test_rows_stay_blank_rather_than_the_writer_refusing(
        self, matrix: Path, tmp_path: Path
    ) -> None:
        """The overlay is a courtesy; a run without a filled cache still writes
        the base workbooks, and this writes what it can. A refusal here would
        leave somebody without the file the base already produced."""
        out = write_matrix_with_vendors(matrix, VendorCache(), tmp_path / "empty.xlsx")
        sheet = _cells(out, "Equipment Matrix")
        models = _column(sheet, "Equipment Model Name")
        assert models and all(m in (None, "") for m in models)


class TestThePair:
    def test_both_files_are_written_beside_the_original(
        self, matrix: Path, full_cache: VendorCache, tmp_path: Path
    ) -> None:
        em1, em2 = write_enriched_pair(matrix, full_cache, tmp_path)
        assert em1.is_file() and em1.name == "Equipment_Matrix_1_with_vendors.xlsx"
        assert em2.is_file() and em2.name == "Equipment_Matrix_2_with_vendors.xlsx"
        # The originals were not touched; separate paths.
        assert matrix not in (em1, em2)


class TestTheOverlayCarriesEveryFieldItPromises:
    """`write_matrix_with_vendors` says "model, maker, cost and rating filled".

    Two of the four had nowhere to go. `_overlay` writes a field only where the
    matrix already has a column of that name, and §2's forty include neither
    `Equipment Cost (INR)` nor `Market Rating` -- so the cache answered, the
    overlay looked up the column, found none, and dropped the value without a
    word. The enriched copy is not a §2 artifact, so the columns it needs are
    appended: the first forty stay §2's schema in §2's order, and what the
    vendor stage learned comes after them.
    """

    def _header(self, path: Path, sheet: str) -> list[str]:
        return _cells(path, sheet)[0]

    def test_the_enriched_matrix_carries_all_four_vendor_columns(
        self, matrix: Path, full_cache: VendorCache, tmp_path: Path
    ) -> None:
        from pharma_layout.vendor.overlay import _OVERLAY  # noqa: PLC0415

        out = write_matrix_with_vendors(matrix, full_cache, tmp_path / "enriched.xlsx")
        header, body = _cells(out, _sheet_of(out))
        for column, _attr in _OVERLAY:
            assert column in header, column
            filled = {row[header.index(column)] for row in body}
            assert filled - {"", None}, f"{column} is empty on every row"

    def test_section_twos_forty_lead_the_enriched_matrix_in_order(
        self, matrix: Path, full_cache: VendorCache, tmp_path: Path
    ) -> None:
        """Appended, not interleaved. A reader diffing the base against the
        enriched copy should find the first forty identical rather than two
        files whose columns have to be matched up by name."""
        from pharma_layout.matrix.workbook import COLUMNS  # noqa: PLC0415

        out = write_matrix_with_vendors(matrix, full_cache, tmp_path / "enriched.xlsx")
        header = self._header(out, _sheet_of(out))
        assert header[: len(COLUMNS)] == list(COLUMNS)

    def test_the_enriched_step_two_workbook_carries_them_too(
        self, matrix: Path, full_cache: VendorCache, tmp_path: Path
    ) -> None:
        """Tab 2's enriched copy is the per-drug view of the same machines, and
        a field present on one and missing from the other is the disagreement
        this pair of files exists to avoid."""
        from pharma_layout.vendor.overlay import _OVERLAY  # noqa: PLC0415

        out = write_combined_with_vendors(matrix, full_cache, tmp_path / "enriched2.xlsx")
        header, body = _cells(out, "Matrix all options & processes")
        for column, _attr in _OVERLAY:
            assert column in header, column
            filled = {row[header.index(column)] for row in body}
            assert filled - {"", None}, f"{column} is empty on every row"


def _sheet_of(path: Path) -> str:
    """The enriched flat matrix keeps whatever tab name the source used."""
    book = load_workbook(path)
    name = book.sheetnames[0]
    book.close()
    return name
