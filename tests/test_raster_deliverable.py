"""§16h and §7: the floor plan's deliverable is the PNG, not the vector.

    Module 2E writes the Room Register workbook as '2E - Room Register.xlsx'
    and the floor plan as '2E - Floor-Plan.png' with its deterministic vector
    source as '2E - Floor-Plan.svg'                                     -- §7

The raster was the deliverable and the SVG its source from the day that clause
was written, and this build emitted only the SVG. `render/raster.py` had existed
and worked the whole time -- it is what puts the drawing into the Schematic
Diagrams document for readers whose viewer cannot show a vector -- but nothing
in the facility pipeline ever called it, so the file §7 names did not exist.

§16h adds the constraint on *how*: "in-process vector rasteriser, then in-process
two-dimensional drawing library driven from the same display list, then the
built-in standard-runtime implementation; no network, installation or external
executable is permitted at any position". `rasterise` is the second of those --
it parses the emitted SVG back and replays it onto a Pillow canvas -- which is
why it rasterises the bytes that ship rather than drawing a second time.

This does not rename anything. §7's fixed file names carry no project value and
ours embed the client and the revision; changing that breaks `output.artifact_stem`,
`EMITTABLE`, the app's grouping and `tests/test_naming.py` at once, and is a
decision rather than a wiring job.
"""

from __future__ import annotations

from pathlib import Path

import pytest

from pharma_layout.config.loader import load_config
from pharma_layout.pipeline import RunContext, generate

FIXTURE = Path(__file__).parent / "fixtures" / "equipment_matrix_reference.xlsx"

#: PNG's first eight bytes. A file named .png that is not one is the failure
#: this catches -- an empty file, or an SVG with the wrong suffix, both of which
#: satisfy "the path exists" and neither of which a viewer can open.
PNG_MAGIC = b"\x89PNG\r\n\x1a\n"


@pytest.fixture(scope="module")
def run(tmp_path_factory: pytest.TempPathFactory):
    if not FIXTURE.is_file():
        pytest.skip(f"{FIXTURE.name} is not tracked here")
    out = tmp_path_factory.mktemp("raster")
    return generate(FIXTURE, RunContext.build(load_config(), out, option="1"))


def rasters(run) -> list[Path]:
    return sorted(p for p in run.artifacts if p.suffix == ".png")


def vectors(run) -> list[Path]:
    return sorted(p for p in run.artifacts if p.suffix == ".svg")


class TestTheRasterIsProduced:
    def test_every_emitted_sheet_has_one(self, run) -> None:
        """One raster per vector, so a split set does not lose a page."""
        assert vectors(run), "the run emitted no drawing at all"
        assert len(rasters(run)) == len(vectors(run))

    def test_it_is_reported_as_an_artifact(self, run) -> None:
        """A file on disk the run does not list is a file nobody collects."""
        for path in rasters(run):
            assert path.is_file()

    def test_it_is_actually_a_png(self, run) -> None:
        for path in rasters(run):
            assert path.read_bytes()[:8] == PNG_MAGIC, path.name

    def test_it_carries_the_drawing_rather_than_a_placeholder(self, run) -> None:
        """A 200-byte PNG is a blank page with the right magic number."""
        for path in rasters(run):
            assert path.stat().st_size > 20_000, f"{path.name} is {path.stat().st_size} bytes"

    def test_it_sits_beside_its_own_vector(self, run) -> None:
        """§7 pairs them by name: the raster and its "deterministic vector source"."""
        assert {p.with_suffix("") for p in rasters(run)} == {
            p.with_suffix("") for p in vectors(run)
        }


class TestItIsDeterministic:
    def test_the_same_drawing_gives_the_same_bytes(self, run, tmp_path: Path) -> None:
        """§16h's whole point: no host font stack, no clock, no external binary.

        Checked across two runs rather than by re-rasterising one SVG, so a
        source of variation anywhere in the pipeline is caught rather than only
        one inside the rasteriser.
        """
        again = generate(FIXTURE, RunContext.build(load_config(), tmp_path / "again", option="1"))
        assert [p.read_bytes() for p in rasters(again)] == [
            p.read_bytes() for p in rasters(run)
        ]


class TestItCanBeTurnedOff:
    def test_dropping_it_from_emit_drops_the_file(self, tmp_path: Path) -> None:
        """And nothing else changes: the vector is unaffected either way."""
        config = load_config(
            set_overrides=['output.emit=["file1","equipment","file2","file4","model","validation"]']
        )
        out = generate(FIXTURE, RunContext.build(config, tmp_path / "off", option="1"))
        assert [p for p in out.artifacts if p.suffix == ".png"] == []
        assert [p for p in out.artifacts if p.suffix == ".svg"]
