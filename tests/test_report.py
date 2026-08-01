"""File 1 -- the Room Register workbook, and the deterministic writer beneath it.

Two things are being proved here. The first is that the workbook says what the
model says: the columns are the pack's, the values are the card's, and no room
is dropped or reordered. The second is that it says it the same way every time --
an .xlsx is a ZIP of XML with a timestamp in every member, and File 1 has to be
byte-identical across runs the way the drawing already is, or the determinism
contract holds for three artifacts out of four.
"""

from __future__ import annotations

import hashlib
import io
import zipfile
from pathlib import Path

import pytest
from openpyxl import load_workbook

from pharma_layout.config.loader import load_config
from pharma_layout.errors import ReportError
from pharma_layout.model.dim import DimFormatter
from pharma_layout.model.sortkeys import room_id_sort_value
from pharma_layout.pipeline import RunContext, RunResult, generate
from pharma_layout.report.file1 import build_file1
from pharma_layout.report.xlsx import Sheet, serialize_workbook, workbook_of

_EPOCH_ZIP = (1980, 1, 1, 0, 0, 0)


@pytest.fixture
def config():
    return load_config()


@pytest.fixture
def formatter(config) -> DimFormatter:
    return DimFormatter.from_config(config)


@pytest.fixture
def run(config, matrix: Path, tmp_path: Path) -> RunResult:
    return generate(matrix, RunContext.build(config, tmp_path / "out"))


def _sheets(data: bytes) -> dict[str, list[tuple[object, ...]]]:
    wb = load_workbook(io.BytesIO(data))
    return {name: list(wb[name].iter_rows(values_only=True)) for name in wb.sheetnames}


# --------------------------------------------------------------- the writer


class TestDeterministicWorkbook:
    def _book(self) -> bytes:
        return serialize_workbook(
            workbook_of(
                (
                    Sheet("One", ("A", "B"), (("x", 1), ("y", 2))),
                    Sheet("Two", ("C",), (("z",),)),
                )
            )
        )

    def test_the_same_workbook_serialises_to_identical_bytes(self) -> None:
        assert self._book() == self._book()

    def test_no_wall_clock_reaches_the_archive(self) -> None:
        """Every member timestamp is the fixed epoch, not a build time."""
        with zipfile.ZipFile(io.BytesIO(self._book())) as z:
            stamps = {info.date_time for info in z.infolist()}
        assert stamps == {_EPOCH_ZIP}

    def test_the_core_properties_carry_no_build_time(self) -> None:
        """openpyxl overwrites `modified` with utcnow(); it must be pinned back."""
        with zipfile.ZipFile(io.BytesIO(self._book())) as z:
            core = z.read("docProps/core.xml").decode("utf-8")
        assert "1980-01-01T00:00:00Z" in core
        assert "2026" not in core and "2025" not in core

    def test_integers_stay_numeric_and_blanks_are_empty(self) -> None:
        sheets = _sheets(self._book())
        assert sheets["One"][1] == ("x", 1)  # the 1 is a number, not "1"

    def test_a_workbook_needs_at_least_one_sheet(self) -> None:
        with pytest.raises(ReportError) as exc:
            workbook_of(())
        assert exc.value.code == "E-RPT-001"

    @pytest.mark.parametrize("title", ["", "a" * 32, "bad/name", "colon:here"])
    def test_an_illegal_sheet_title_is_refused(self, title: str) -> None:
        with pytest.raises(ReportError) as exc:
            workbook_of((Sheet(title, ("A",), ()),))
        assert exc.value.code == "E-RPT-002"


# ------------------------------------------------------------- Room Register


class TestRoomRegister:
    def test_the_workbook_carries_the_register_and_the_appendix(
        self, run: RunResult, config, formatter: DimFormatter
    ) -> None:
        sheets = _sheets(serialize_workbook(build_file1(run.model, config, formatter)))
        assert list(sheets) == ["Room Register", "Assumptions & Open Items"]

    def test_the_header_is_the_configured_column_set(
        self, run: RunResult, config, formatter: DimFormatter
    ) -> None:
        sheets = _sheets(serialize_workbook(build_file1(run.model, config, formatter)))
        wanted = tuple(str(c) for c in config.seq("registers.room.columns"))
        assert sheets["Room Register"][0] == wanted

    def test_there_is_one_row_per_room_in_room_id_order(
        self, run: RunResult, config, formatter: DimFormatter
    ) -> None:
        sheets = _sheets(serialize_workbook(build_file1(run.model, config, formatter)))
        body = sheets["Room Register"][1:]
        assert len(body) == len(run.model.rooms)
        ids = [row[0] for row in body]
        assert ids == sorted(ids, key=room_id_sort_value)
        assert set(ids) == {room.room_id for room in run.model.rooms}

    def test_every_dimension_is_the_formatter_the_drawing_uses(
        self, run: RunResult, config, formatter: DimFormatter
    ) -> None:
        """The one-source guarantee: the register cell is the card's own string."""
        sheets = _sheets(serialize_workbook(build_file1(run.model, config, formatter)))
        columns = list(sheets["Room Register"][0])
        dim_col = columns.index("Room Dimensions")
        by_id = {row[0]: row for row in sheets["Room Register"][1:]}
        for room in run.model.rooms:
            assert by_id[room.room_id][dim_col] == formatter.render(room.dims)

    def test_a_generated_room_has_no_source_record_id(
        self, run: RunResult, config, formatter: DimFormatter
    ) -> None:
        """A change or support room links to no matrix row, so the cell is blank."""
        sheets = _sheets(serialize_workbook(build_file1(run.model, config, formatter)))
        columns = list(sheets["Room Register"][0])
        sid_col = columns.index("Source_Record_ID(s)")
        by_id = {row[0]: row for row in sheets["Room Register"][1:]}
        generated = [r for r in run.model.rooms if not r.records]
        assert generated, "the calibration fixture always generates change rooms"
        for room in generated:
            assert not by_id[room.room_id][sid_col]

    def test_the_shared_column_reads_yes_only_for_shared_rooms(
        self, run: RunResult, config, formatter: DimFormatter
    ) -> None:
        sheets = _sheets(serialize_workbook(build_file1(run.model, config, formatter)))
        columns = list(sheets["Room Register"][0])
        col = columns.index("Shared (2+ drugs)")
        by_id = {row[0]: row for row in sheets["Room Register"][1:]}
        for room in run.model.rooms:
            expected = "Yes" if (room.sharing and room.sharing.shared) else "No"
            assert by_id[room.room_id][col] == expected

    def test_an_unknown_sort_is_refused(
        self, run: RunResult, formatter: DimFormatter
    ) -> None:
        """The model does not depend on the sort, so a good run supplies it and
        a pack naming an ordering that does not exist is refused at write time."""
        bad = load_config(set_overrides=["registers.room.sort=by_vibes"])
        with pytest.raises(ReportError) as exc:
            build_file1(run.model, bad, formatter)
        assert exc.value.code == "E-RPT-004"


# ------------------------------------------------------- Assumptions appendix


class TestAssumptionsAppendix:
    def test_it_lists_every_assumption_then_every_open_item(
        self, run: RunResult, config, formatter: DimFormatter
    ) -> None:
        sheets = _sheets(serialize_workbook(build_file1(run.model, config, formatter)))
        body = sheets["Assumptions & Open Items"][1:]
        assert len(body) == len(run.model.assumptions) + len(run.model.open_items)
        kinds = [row[0] for row in body]
        assert kinds == ["Assumption"] * len(run.model.assumptions) + ["Open item"] * len(
            run.model.open_items
        )

    def test_each_note_text_is_carried_verbatim(
        self, run: RunResult, config, formatter: DimFormatter
    ) -> None:
        sheets = _sheets(serialize_workbook(build_file1(run.model, config, formatter)))
        items = {row[3] for row in sheets["Assumptions & Open Items"][1:]}
        for note in (*run.model.assumptions, *run.model.open_items):
            assert note.text in items


# --------------------------------------------------------- pipeline wiring


class TestFile1IsEmitted:
    def test_generate_writes_a_room_register_xlsx(self, run: RunResult) -> None:
        xlsx = [p for p in run.artifacts if p.suffix == ".xlsx"]
        assert len(xlsx) == 1, run.artifacts
        assert xlsx[0].name.startswith("ROOM_REGISTER")
        assert xlsx[0].is_file()

    def test_the_emitted_file_opens_and_carries_the_rooms(self, run: RunResult) -> None:
        xlsx = next(p for p in run.artifacts if p.suffix == ".xlsx")
        wb = load_workbook(xlsx)
        assert wb["Room Register"].max_row - 1 == len(run.model.rooms)

    def test_two_runs_write_the_same_bytes(
        self, config, matrix: Path, tmp_path: Path
    ) -> None:
        def digest(where: str) -> str:
            result = generate(matrix, RunContext.build(config, tmp_path / where))
            xlsx = next(p for p in result.artifacts if p.suffix == ".xlsx")
            return hashlib.sha256(xlsx.read_bytes()).hexdigest()

        assert digest("a") == digest("b")

    def test_file1_is_no_longer_disclosed_as_undelivered(self, run: RunResult) -> None:
        """The undelivered note named File 1 until its writer landed."""
        undelivered = [n for n in run.model.open_items if "output.emit" in n.text]
        assert undelivered, "the trace-export note should still fire for geometry/decisions/ingest"
        assert all("file1" not in n.text.split("produces")[0] for n in undelivered)
