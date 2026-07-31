"""Every declared limit, at its boundary.

The suite already had a test per limit, but each one only pushed *past* the
ceiling -- ten rows against a limit of three. That proves the guard exists; it
cannot tell a correct guard from one that is off by one, and an off-by-one here
rejects a facility that is exactly at its stated capacity.

So each limit is exercised twice: at the largest legal value, which must pass,
and one beyond it, which must raise the documented code. Where a limit is not
an error but a clamp or a terminator, the same pairing applies to its effect.
"""

from __future__ import annotations

from pathlib import Path

import pytest

from pharma_layout.config.loader import load_config
from pharma_layout.derive.facility import build_facility
from pharma_layout.errors import LimitExceeded
from pharma_layout.ingest.workbook import read_matrix
from pharma_layout.layout.sheets import SheetPlanner
from pharma_layout.model.enums import ZoneClass
from pharma_layout.pipeline import RunContext, generate
from tests.conftest import DEFAULT_ROWS, write_matrix
from tests.helpers import record, room
from tests.test_facility import THREE_ROWS

CNC = ZoneClass.UNCLASSIFIED_CNC


def _matrix(path: Path, count: int) -> Path:
    """A workbook of ``count`` distinct rows."""
    rows = [
        {**DEFAULT_ROWS[i % len(DEFAULT_ROWS)], "Process Sequence Number": str((i + 1) * 10)}
        for i in range(count)
    ]
    return write_matrix(path, rows)


class TestRowCeiling:
    """`limits.max_rows` -- E-LIM-002, raised while reading the sheet."""

    def test_exactly_the_limit_is_accepted(self, tmp_path: Path) -> None:
        cfg = load_config(set_overrides=["limits.max_rows=10"])
        assert read_matrix(_matrix(tmp_path / "at.xlsx", 10), cfg).row_count == 10

    def test_one_row_beyond_it_is_refused(self, tmp_path: Path) -> None:
        cfg = load_config(set_overrides=["limits.max_rows=10"])
        with pytest.raises(LimitExceeded) as exc:
            read_matrix(_matrix(tmp_path / "over.xlsx", 11), cfg)
        assert exc.value.code == "E-LIM-002"
        assert exc.value.context["limit"] == 10


class TestCellClamp:
    """`limits.max_cell_chars` -- a clamp, not an error.

    A pathological cell is bounded rather than rejected: the run is about the
    facility, and one over-long model name is not a reason to refuse the file.
    """

    def test_a_cell_of_exactly_the_limit_survives_intact(self, tmp_path: Path) -> None:
        cfg = load_config(set_overrides=["limits.max_cell_chars=40"])
        rows = [{**DEFAULT_ROWS[0], "Equipment Name": "X" * 40}]
        table = read_matrix(write_matrix(tmp_path / "at.xlsx", rows), cfg)
        assert table.rows[0].get("equipment_name") == "X" * 40

    def test_one_character_beyond_it_is_clamped_to_the_limit(self, tmp_path: Path) -> None:
        cfg = load_config(set_overrides=["limits.max_cell_chars=40"])
        rows = [{**DEFAULT_ROWS[0], "Equipment Name": "X" * 41}]
        table = read_matrix(write_matrix(tmp_path / "over.xlsx", rows), cfg)
        assert table.rows[0].get("equipment_name") == "X" * 40


class TestBlankRunTerminator:
    """`limits.blank_run_terminator` -- where the reader decides data has ended.

    Excel writes a phantom extent well past the last real row, so a run of
    blanks has to mean "stop". The boundary is which run length does it: a run
    one short of the terminator must not lose the data that follows.
    """

    def _rows(self, blanks: int) -> list[dict[str, str]]:
        blank = dict.fromkeys(DEFAULT_ROWS[0], "")
        tail = {**DEFAULT_ROWS[1], "Process Sequence Number": "990"}
        return [dict(DEFAULT_ROWS[0]), *([blank] * blanks), tail]

    def test_a_run_one_short_of_the_terminator_is_survivable(self, tmp_path: Path) -> None:
        cfg = load_config(set_overrides=["limits.blank_run_terminator=5"])
        table = read_matrix(write_matrix(tmp_path / "under.xlsx", self._rows(4)), cfg)
        assert table.row_count == 2, "the row after a short blank run was dropped"

    def test_a_run_of_the_terminator_ends_the_read(self, tmp_path: Path) -> None:
        cfg = load_config(set_overrides=["limits.blank_run_terminator=5"])
        table = read_matrix(write_matrix(tmp_path / "at.xlsx", self._rows(5)), cfg)
        assert table.row_count == 1


class TestRoomCeiling:
    """`limits.max_rooms` -- E-LIM-003, raised once the room set is complete.

    The count includes generated support rooms, so the boundary is measured
    against the derived facility rather than the row count.
    """

    def _rooms(self, **kwargs: object) -> int:
        model = build_facility(THREE_ROWS, load_config(**kwargs), input_digest="test")
        return len(model.rooms)

    def test_exactly_the_limit_is_accepted(self) -> None:
        derived = self._rooms()
        assert self._rooms(set_overrides=[f"limits.max_rooms={derived}"]) == derived

    def test_one_room_beyond_it_is_refused(self) -> None:
        derived = self._rooms()
        with pytest.raises(LimitExceeded) as exc:
            self._rooms(set_overrides=[f"limits.max_rooms={derived - 1}"])
        assert exc.value.code == "E-LIM-003"
        assert exc.value.context["observed"] == derived


class TestEquipmentPerRoom:
    """`limits.max_equipment_items_per_room` -- E-LIM-004."""

    ROWS = (
        *THREE_ROWS,
        record(sid="EM-0004", drug="Alpha 10 mg", process_seq=120, equipment_name="Filler 2"),
    )

    def test_a_room_holding_exactly_the_limit_is_accepted(self) -> None:
        cfg = load_config(set_overrides=["limits.max_equipment_items_per_room=2"])
        model = build_facility(self.ROWS, cfg, input_digest="test")
        assert max(len(r.records) for r in model.rooms) == 2

    def test_one_item_beyond_it_is_refused(self) -> None:
        cfg = load_config(set_overrides=["limits.max_equipment_items_per_room=1"])
        with pytest.raises(LimitExceeded) as exc:
            build_facility(self.ROWS, cfg, input_digest="test")
        assert exc.value.code == "E-LIM-004"


class TestSheetCeiling:
    """`limits.max_sheets` -- E-LIM-005, counted over the whole sheet set.

    The set is campus + one floor plan per building + index, so the ceiling
    bounds the delivered pages and not just the floor plans.
    """

    ROOMS = tuple(room(f"R-{i:03d}", CNC) for i in range(61))

    def test_exactly_the_limit_is_accepted(self) -> None:
        planned = len(SheetPlanner.from_config(load_config()).plan(self.ROOMS))
        cfg = load_config(set_overrides=[f"limits.max_sheets={planned}"])
        assert len(SheetPlanner.from_config(cfg).plan(self.ROOMS)) == planned

    def test_one_sheet_beyond_it_is_refused(self) -> None:
        planned = len(SheetPlanner.from_config(load_config()).plan(self.ROOMS))
        cfg = load_config(set_overrides=[f"limits.max_sheets={planned - 1}"])
        with pytest.raises(LimitExceeded) as exc:
            SheetPlanner.from_config(cfg).plan(self.ROOMS)
        assert exc.value.code == "E-LIM-005"
        assert exc.value.context["observed"] == planned


class TestEmittedSizeCeiling:
    """`limits.max_svg_bytes` -- E-LIM-001, accumulated as the canvas emits.

    The counter sums element XML, which is smaller than the finished file: the
    document wrapper, the stylesheet and the embedded font are not element
    bytes. So the boundary is stated against the counter, not the file size --
    a ceiling under the emitted total must raise, and the real default must not.
    """

    def test_the_default_ceiling_renders_the_whole_drawing(self, tmp_path: Path) -> None:
        result = generate(
            write_matrix(tmp_path / "m.xlsx"),
            RunContext.build(load_config(), tmp_path / "out"),
        )
        assert result.sheets and result.sheets[0].byte_count > 2048

    def test_a_ceiling_below_the_emitted_total_is_refused(self, tmp_path: Path) -> None:
        cfg = load_config(set_overrides=["limits.max_svg_bytes=2048"])
        with pytest.raises(LimitExceeded) as exc:
            generate(
                write_matrix(tmp_path / "m.xlsx"),
                RunContext.build(cfg, tmp_path / "out"),
            )
        assert exc.value.code == "E-LIM-001"
        assert exc.value.context["limit"] == 2048
