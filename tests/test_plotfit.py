"""The plot-fit schematic (§17e).

§17e asks for a *second*, plainer drawing of the same layout: boxes where the
rooms are, three lines of text in each, a door, a shutter where there is one,
corridors named, and the plot dimensioned on the outside. What is proved here is
that it draws exactly that, that it draws the layout rather than a layout of its
own, and that the plot it dimensions is the one §17c derived.
"""

from __future__ import annotations

import html
import re
from decimal import Decimal
from pathlib import Path

import pytest

from pharma_layout.config.loader import load_config
from pharma_layout.metrics import metrics_for
from pharma_layout.model.dim import DimFormatter
from pharma_layout.model.units import Scale
from pharma_layout.pipeline import RunContext, RunResult, generate
from pharma_layout.programme import Programme, build_programme
from pharma_layout.render.plotfit import render_plot_fit

_RECT = re.compile(r'<rect\b[^>]*?\bx="([-\d.]+)"[^>]*?\by="([-\d.]+)"[^>]*?'
                   r'\bwidth="([\d.]+)"[^>]*?\bheight="([\d.]+)"')
_TEXT = re.compile(r"<text\b[^>]*>(.*?)</text>", re.DOTALL)
_PATH = re.compile(r'<path\b[^>]*?\bd="([^"]+)"[^>]*?\bstroke-width="([\d.]+)"')
#: The door mark's weight. The canvas emits no ids or layer groups, so a path's
#: stroke width is what distinguishes a door from a shutter or a dimension line.
_DOOR_STROKE = "3.2"
_SIZE = re.compile(rb'<svg\b[^>]*?\bwidth="([\d.]+)"[^>]*?\bheight="([\d.]+)"')


@pytest.fixture
def config():
    return load_config()


@pytest.fixture
def run(config, matrix: Path, tmp_path: Path) -> RunResult:
    return generate(matrix, RunContext.build(config, tmp_path / "out"))


@pytest.fixture
def programme(run: RunResult, config) -> Programme:
    return build_programme(run.model, config, Scale(config.decimal("layout.units_per_metre")))


@pytest.fixture
def svg(run: RunResult, config, programme: Programme) -> str:
    formatter = DimFormatter.from_config(config)
    return render_plot_fit(run.model, config, formatter, programme).decode("utf-8")


def _texts(svg: str) -> list[str]:
    return [html.unescape(re.sub(r"<[^>]+>", "", t)).strip() for t in _TEXT.findall(svg)]


def _rects(svg: str) -> list[tuple[Decimal, Decimal, Decimal, Decimal]]:
    return [tuple(Decimal(v) for v in m.groups()) for m in _RECT.finditer(svg)]


class TestItDrawsTheLayoutAndNotItsOwn:
    def test_every_room_gets_one_box(self, svg: str, run: RunResult) -> None:
        boxes = sum(1 for _ in _RECT.finditer(svg))
        expected = (
            len(run.model.rooms)
            + sum(len(b.corridors) for b in run.model.buildings)
            + len(run.model.site)
            + 1  # the sheet background
        )
        assert boxes == expected

    def test_the_boxes_are_the_placements_moved_wholesale(
        self, svg: str, run: RunResult
    ) -> None:
        """A schematic that re-derived positions could disagree with the floor
        plan about where a room is. Every room box must therefore be the same
        placement moved by one shared offset -- one rigid translation of the
        whole layout, never a per-room adjustment.

        The tolerance is `canvas.fmt`'s own: coordinates are written to one
        decimal, so a box may sit half a step from where the arithmetic put it,
        and no further.
        """
        half_step = Decimal("0.05")
        drawn = set(_rects(svg))
        candidates: list[tuple[str, list[tuple[Decimal, Decimal]]]] = []
        for building in run.model.buildings:
            for placement in building.placements:
                rect = placement.rect
                fits = [
                    (x - rect.x.value, y - rect.y.value)
                    for x, y, w, h in drawn
                    if (w, h) == (rect.width.value, rect.height.value)
                ]
                assert fits, f"{placement.room_id} is not drawn at its placed size"
                candidates.append((placement.room_id, fits))

        def misplaced(shift: tuple[Decimal, Decimal]) -> list[str]:
            """Rooms this one shift cannot account for -- ideally none."""
            return [
                room_id
                for room_id, fits in candidates
                if not any(
                    abs(dx - shift[0]) <= half_step and abs(dy - shift[1]) <= half_step
                    for dx, dy in fits
                )
            ]

        failures = [misplaced(shift) for shift in candidates[0][1]]
        assert any(not f for f in failures), (
            f"no single shift places every room; the closest leaves {min(failures, key=len)}"
        )

    def test_nothing_is_drawn_outside_the_canvas(self, svg: str) -> None:
        match = _SIZE.search(svg.encode())
        assert match is not None
        width, height = (Decimal(v.decode()) for v in match.groups())
        for x, y, w, h in _rects(svg):
            assert x >= 0 and y >= 0
            assert x + w <= width
            assert y + h <= height


class TestTheThreeLinesInEveryRoom:
    def test_each_room_states_its_number_and_its_dimension(
        self, svg: str, run: RunResult, config
    ) -> None:
        texts = _texts(svg)
        formatter = DimFormatter.from_config(config)
        for room in run.model.rooms:
            assert room.room_id in texts, room.room_id
            assert formatter.render(room.dims) in texts, room.room_id

    def test_the_door_dimension_is_the_registers_word_for_word(
        self, svg: str, run: RunResult, config
    ) -> None:
        """One formatter, as everywhere else -- the schematic must not round the
        opening differently from the Room Register printing the same room."""
        formatter = DimFormatter.from_config(config)
        texts = _texts(svg)
        doored = [r for r in run.model.rooms if r.door is not None]
        assert doored, "the fixture must have doors"
        for room in doored:
            assert f"Dr {formatter.render(room.door)}" in texts, room.room_id

    def test_no_label_is_wider_or_taller_than_the_box_holding_it(
        self, run: RunResult, config
    ) -> None:
        """Three lines in a box is only a drawing if they stay inside it. The
        widest is measured against the narrowest room, not against an average."""
        formatter, metrics = DimFormatter.from_config(config), metrics_for(config)
        for building in run.model.buildings:
            for placement in building.placements:
                room = run.model.room(placement.room_id)
                lines = [(room.room_id, Decimal("11"), True),
                         (formatter.render(room.dims), Decimal("9"), False)]
                if room.door is not None:
                    lines.append((f"Dr {formatter.render(room.door)}", Decimal("7.5"), False))
                widest = max(metrics.advance(t, s, bold=b) for t, s, b in lines)
                assert widest <= placement.rect.width.value, room.room_id
                assert Decimal(11 * len(lines)) <= placement.rect.height.value, room.room_id

    def test_a_room_without_a_door_states_only_two_lines(
        self, svg: str, run: RunResult
    ) -> None:
        for room in run.model.rooms:
            if room.door is None:
                assert not any(t.startswith("Dr ") and room.room_id in t for t in _texts(svg))


class TestTheOpeningsAndTheCorridors:
    def test_one_door_mark_per_placed_door_at_the_placements_own_width(
        self, svg: str, run: RunResult
    ) -> None:
        """The mark is the placement's hinge-to-leaf span, so the schematic and
        the floor plan cut the same opening in the same wall."""
        spans = sorted(
            round(abs(p.door.leaf_end.x.value - p.door.hinge.x.value), 4)
            for b in run.model.buildings
            for p in b.placements
            if p.door is not None
        )
        marks = [d for d, stroke in _PATH.findall(svg) if stroke == _DOOR_STROKE]
        drawn = sorted(
            round(Decimal(end) - Decimal(start), 4)
            for start, end in (
                re.fullmatch(r"M ([-\d.]+) ([-\d.]+) L ([-\d.]+) \2", d).group(1, 3)
                for d in marks
            )
        )
        assert drawn == spans

    def test_a_shutter_is_drawn_only_where_the_layout_placed_one(
        self, svg: str, run: RunResult
    ) -> None:
        placed = sum(
            1 for b in run.model.buildings for p in b.placements if p.shutter is not None
        )
        assert svg.count('stroke-dasharray="7 4"') == placed

    def test_every_corridor_is_named_in_its_band_and_under_its_rooms(
        self, svg: str, run: RunResult
    ) -> None:
        texts = _texts(svg)
        for building in run.model.buildings:
            for band in building.corridors:
                assert f"Corridor {band.number}" in texts
        served = sum(
            1
            for b in run.model.buildings
            for row in b.rows
            for _ in row.room_ids
            if row.corridor is not None
        )
        bands = sum(len(b.corridors) for b in run.model.buildings)
        assert sum(t.startswith("Corridor ") for t in texts) == served + bands


class TestThePlotIsTheOneSeventeenCDerived:
    def test_both_plot_dimensions_are_printed_in_metres_and_feet(
        self, svg: str, programme: Programme, config
    ) -> None:
        """§17e: the plot size shown "must match §17c". It matches by being the
        same number -- read off the programme, never re-measured here."""
        feet = config.decimal("programme.feet_per_metre")
        texts = _texts(svg)
        for label, metres in (
            ("breadth", programme.plot_breadth.value),
            ("length", programme.plot_length.value),
        ):
            want = (
                f"Plot {label} {metres} m  "
                f"({(metres * feet).quantize(Decimal('0.01'))} ft)"
            )
            assert want in texts, texts

    def test_the_site_strip_and_utility_row_are_both_shown(
        self, svg: str, run: RunResult
    ) -> None:
        texts = _texts(svg)
        assert run.model.site, "the fixture must carry site elements"
        for element in run.model.site:
            assert element.name in texts, element.name


class TestDeterminism:
    def test_two_renders_of_one_model_are_byte_identical(
        self, run: RunResult, config, programme: Programme
    ) -> None:
        formatter = DimFormatter.from_config(config)
        first = render_plot_fit(run.model, config, formatter, programme)
        second = render_plot_fit(run.model, config, formatter, programme)
        assert first == second

    def test_the_drawing_is_uppercased_by_nobody(self, svg: str) -> None:
        """`2.5 x 1.5 m` uppercased reads as mega, not metres, so this canvas
        runs with `upper=False` and every string is passed verbatim."""
        texts = _texts(svg)
        assert any(t.startswith("Corridor ") for t in texts)
        assert not any(t.startswith("CORRIDOR ") for t in texts)
        assert not any(" X " in t for t in texts), "a dimension was uppercased"
