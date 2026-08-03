"""File 4 -- the area programme document (§17).

The arithmetic is proved in `test_programme.py`; what is proved here is that
the document says what the arithmetic computed, carries every register §17d
names, and is byte-identical between two runs of the same input like every
other artifact.
"""

from __future__ import annotations

import io
import zipfile
from decimal import Decimal
from pathlib import Path

import pytest
from docx import Document

from pharma_layout.config.loader import load_config
from pharma_layout.model.dim import DimFormatter
from pharma_layout.model.enums import RoomKind
from pharma_layout.model.units import Scale
from pharma_layout.pipeline import RunContext, RunResult, generate
from pharma_layout.programme import build_programme
from pharma_layout.render.plotfit import render_plot_fit
from pharma_layout.render.raster import rasterise
from pharma_layout.report.file4 import build_file4, write_file4
from tests.helpers import assert_images_fit, made


@pytest.fixture
def config():
    return load_config()


@pytest.fixture
def formatter(config) -> DimFormatter:
    return DimFormatter.from_config(config)


@pytest.fixture
def scale(config) -> Scale:
    return Scale(config.decimal("layout.units_per_metre"))


@pytest.fixture
def run(config, matrix: Path, tmp_path: Path) -> RunResult:
    return generate(matrix, RunContext.build(config, tmp_path / "out"))


@pytest.fixture
def doc(run: RunResult, config, formatter: DimFormatter, scale: Scale) -> Document:
    return build_file4(run.model, config, formatter, scale)


def _tables(doc: Document) -> dict[str, list[list[str]]]:
    """Every table keyed by its header row, as text."""
    out = {}
    for table in doc.tables:
        rows = [[c.text for c in r.cells] for r in table.rows]
        out[" | ".join(rows[0])] = rows[1:]
    return out


def _find(doc: Document, header_starts: str) -> list[list[str]]:
    for key, rows in _tables(doc).items():
        if key.startswith(header_starts):
            return rows
    raise AssertionError(f"no table starting {header_starts!r} in {list(_tables(doc))}")


class TestTheDocumentSaysWhatWasComputed:
    def test_the_area_matrix_prints_the_programme(
        self, doc: Document, run: RunResult, config, scale: Scale
    ) -> None:
        """The document does no arithmetic of its own; it must print what
        `build_programme` returned, line for line and in order."""
        plan = build_programme(run.model, config, scale)
        rows = _find(doc, "Line item")
        assert len(rows) == len(plan.lines) + 1, rows
        for row, line in zip(rows, plan.lines, strict=False):
            assert row[0] == line.name
            assert row[1] == str(line.area.value.quantize(Decimal("0.01")))
            assert row[3] == line.arithmetic
        assert rows[-1][0] == "BUILDING GROSS AREA"
        assert rows[-1][1] == str(plan.building_gross.value)

    def test_every_area_carries_both_units(self, doc: Document) -> None:
        """§17a asks for the matrix "in both square metres and square feet"."""
        headers = list(_tables(doc))
        assert any(h.startswith("Line item | m") and "ft" in h for h in headers), headers
        for row in _find(doc, "Line item"):
            assert Decimal(row[2]) > Decimal(row[1]), row  # ft2 exceeds m2

    def test_the_plot_matrices_carry_both_units_and_a_running_total(
        self, doc: Document
    ) -> None:
        rows = _find(doc, "Component")
        assert rows and rows[-1][0] == "TOTAL"
        for row in rows[:-1]:
            assert Decimal(row[2]) > Decimal(row[1]) or Decimal(row[1]) == 0
            assert Decimal(row[3]) >= Decimal(row[1])

    def test_the_three_site_figures_are_stated_separately(self, doc: Document) -> None:
        """§17b: "never sum them into one figure"."""
        rows = _find(doc, "Metric")
        names = [r[0] for r in rows]
        assert "Building gross area (programmed)" in names
        assert "Site development area" in names
        assert "Total site parcel" in names


class TestTheSupportingRegisters:
    def test_all_six_registers_are_present(self, doc: Document) -> None:
        """§17d names six, two of which File 1 already builds and this reuses."""
        headings = [p.text for p in doc.paragraphs if p.style.name == "Heading 2"]
        for name in (
            "Utility Register",
            "HVAC / AHU Register",
            "Personnel Transition Register",
            "Site & Circulation Register",
            "Corridor Details",
            "Exterior Access",
        ):
            assert name in headings, headings

    def test_every_change_room_states_the_boundary_it_bridges(
        self, doc: Document, run: RunResult
    ) -> None:
        """`ZoneClass.UNCLASSIFIED_CNC` is 0, so a truthiness test on the
        boundary pair silently blanked every change room starting from
        unclassified -- two of the four on the tracked matrix."""
        change = [r for r in run.model.rooms if r.kind is RoomKind.CHANGE]
        rows = _find(doc, "Room_ID | Room Name | Grade boundary bridged")
        assert len(rows) == len(change) > 0
        for row in rows:
            assert row[2].strip(), row
            assert "→" in row[2], row

    def test_the_utility_register_names_the_rooms_each_utility_serves(
        self, doc: Document, run: RunResult
    ) -> None:
        rows = _find(doc, "Utility |")
        assert rows, "the fixture must name utilities"
        known = {u for r in run.model.records for u in r.utilities}
        assert {row[0] for row in rows} == known
        for row in rows:
            assert int(row[1]) == len(row[2].split(", "))

    def test_the_hvac_register_carries_the_input_text_beside_what_it_became(
        self, doc: Document, run: RunResult
    ) -> None:
        rows = _find(doc, "Room_ID | Room Name | HVAC Classification")
        assert len(rows) == len(run.model.rooms)
        stated = [r for r in rows if r[2].strip()]
        assert stated, "the fixture must carry an HVAC column"
        assert all(r[3].strip() for r in rows), "every room states a zone class"


class TestThePlotFitSchematic:
    """§17e -- the plain drawing, on the page rather than beside it."""

    def test_the_schematic_is_the_last_section(self, doc: Document) -> None:
        headings = [p.text for p in doc.paragraphs if p.style.name == "Heading 1"]
        assert headings[-1] == "Plot-fit schematic", headings

    def test_it_is_embedded_as_the_vector_itself(
        self, run: RunResult, config, formatter: DimFormatter, scale: Scale, tmp_path: Path
    ) -> None:
        """The same contract File 3 holds: the SVG travels in the archive, so
        the document is a function of the model's bytes and not of a rasteriser."""
        path = write_file4(run.model, config, formatter, scale, made(tmp_path))
        with zipfile.ZipFile(io.BytesIO(path.read_bytes())) as archive:
            svgs = [n for n in archive.namelist() if n.endswith(".svg")]
            assert len(svgs) == 1, archive.namelist()
            drawing = archive.read(svgs[0]).decode("utf-8")
        for room in run.model.rooms:
            assert f">{room.room_id}<" in drawing, room.room_id

    def test_the_raster_beside_the_vector_is_the_drawing_itself(
        self, run: RunResult, config, formatter: DimFormatter, scale: Scale, tmp_path: Path
    ) -> None:
        """The reader without Word 2016 sees only this image, so it has to be
        the schematic and not a note about where to open the file."""
        path = write_file4(run.model, config, formatter, scale, made(tmp_path))
        with zipfile.ZipFile(io.BytesIO(path.read_bytes())) as archive:
            svg = next(n for n in archive.namelist() if n.endswith(".svg"))
            png = next(n for n in archive.namelist() if n.endswith(".png"))
            assert archive.read(png) == rasterise(archive.read(svg))

    def test_the_schematic_fits_the_page_it_is_placed_on(
        self, run: RunResult, config, formatter: DimFormatter, scale: Scale, tmp_path: Path
    ) -> None:
        """This file sets A4 with 2 cm margins; sizing the drawing against File
        3's 1 cm page ran it 2.3 cm past the column and onto the next sheet."""
        path = write_file4(run.model, config, formatter, scale, made(tmp_path))
        assert_images_fit(Document(str(path)))

    def test_the_drawing_is_the_one_the_renderer_makes(
        self, run: RunResult, config, formatter: DimFormatter, scale: Scale, tmp_path: Path
    ) -> None:
        """File 4 must embed `render_plot_fit`'s output unaltered -- no second
        drawing path that could fall behind the renderer's own tests."""
        expected = render_plot_fit(
            run.model, config, formatter, build_programme(run.model, config, scale)
        )
        path = write_file4(run.model, config, formatter, scale, made(tmp_path))
        with zipfile.ZipFile(io.BytesIO(path.read_bytes())) as archive:
            name = next(n for n in archive.namelist() if n.endswith(".svg"))
            assert archive.read(name) == expected


class TestDeterminism:
    def test_two_runs_write_identical_bytes(
        self, run: RunResult, config, formatter: DimFormatter, scale: Scale, tmp_path: Path
    ) -> None:
        """Same contract as every other artifact: a .docx is a ZIP with a
        timestamp in every member, so the epoch pinning and the archive
        normaliser have to reach this file too."""
        first = write_file4(run.model, config, formatter, scale, made(tmp_path / "a"))
        second = write_file4(run.model, config, formatter, scale, made(tmp_path / "b"))
        assert first.read_bytes() == second.read_bytes()

    def test_no_wall_clock_reaches_the_archive(
        self, run: RunResult, config, formatter: DimFormatter, scale: Scale, tmp_path: Path
    ) -> None:
        path = write_file4(run.model, config, formatter, scale, made(tmp_path / "c"))
        with zipfile.ZipFile(io.BytesIO(path.read_bytes())) as archive:
            assert {i.date_time for i in archive.infolist()} == {(1980, 1, 1, 0, 0, 0)}
            core = archive.read("docProps/core.xml").decode("utf-8")
        assert "2026" not in core and "2025" not in core
        assert "python-docx" not in core
