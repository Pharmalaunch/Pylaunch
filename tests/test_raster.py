"""The raster that ships beside the vector.

For every reader without Word 2016 -- Google Docs, Pages, Preview, LibreOffice
-- this image *is* the drawing, so what is proved here is that it carries the
drawing rather than a placeholder, that it reads the bytes actually embedded,
and that it is as reproducible as everything else in the package.
"""

from __future__ import annotations

import io
from collections import Counter
from pathlib import Path

import pytest
from PIL import Image

from pharma_layout.config.loader import load_config
from pharma_layout.errors import RenderError
from pharma_layout.model.dim import DimFormatter
from pharma_layout.model.units import Scale
from pharma_layout.pipeline import RunContext, RunResult, generate
from pharma_layout.programme import build_programme
from pharma_layout.render.plotfit import render_plot_fit
from pharma_layout.render.raster import _flatten, rasterise

_WHITE = (255, 255, 255)


def _svg(body: str, *, width: int = 100, height: int = 100) -> bytes:
    return (
        f'<svg xmlns="http://www.w3.org/2000/svg" width="{width}" height="{height}" '
        f'viewBox="0 0 {width} {height}">{body}</svg>'
    ).encode()


def _image(svg: bytes, *, width_px: int = 100) -> Image.Image:
    return Image.open(io.BytesIO(rasterise(svg, width_px=width_px)))


def _colours(image: Image.Image) -> Counter[tuple[int, int, int]]:
    rgb = image.convert("RGB")
    return Counter(rgb.getpixel((x, y)) for y in range(rgb.height) for x in range(rgb.width))


@pytest.fixture
def config():
    return load_config()


@pytest.fixture
def run(config, matrix: Path, tmp_path: Path) -> RunResult:
    return generate(matrix, RunContext.build(config, tmp_path / "out"))


@pytest.fixture
def drawing(run: RunResult) -> bytes:
    """A real emitted sheet -- the vocabulary the renderer actually produces."""
    return Path(run.sheets[0].path).read_bytes()


class TestItDrawsWhatTheVectorDraws:
    def test_the_output_is_a_png_at_the_asked_width(self, drawing: bytes) -> None:
        image = _image(drawing, width_px=600)
        assert image.format == "PNG"
        assert image.width == 600
        assert image.height > 0

    def test_the_aspect_ratio_follows_the_viewbox(self) -> None:
        image = _image(_svg("", width=200, height=50), width_px=400)
        assert (image.width, image.height) == (400, 100)

    def test_a_drawing_without_a_viewbox_falls_back_to_its_stated_size(self) -> None:
        svg = (b'<svg xmlns="http://www.w3.org/2000/svg" width="200" height="50">'
               b'<rect x="0" y="0" width="200" height="50" fill="#FF0000"/></svg>')
        image = Image.open(io.BytesIO(rasterise(svg, width_px=400)))
        assert (image.width, image.height) == (400, 100)

    def test_a_real_sheet_is_not_a_blank_page(self, drawing: bytes) -> None:
        """The failure this whole module exists to prevent: a reader opening the
        document and finding nothing where the drawing should be."""
        colours = _colours(_image(drawing, width_px=500))
        assert len(colours) > 100, "a drawing has more than a handful of colours"
        ink = sum(count for colour, count in colours.items() if colour != _WHITE)
        assert ink > colours.total() * 0.2, "almost nothing was drawn"

    def test_it_renders_the_bytes_it_is_given(self, run: RunResult, config) -> None:
        """Two drawings must not come out the same picture -- the raster reads
        its input rather than redrawing the model from somewhere else."""
        plot_fit = render_plot_fit(
            run.model,
            config,
            DimFormatter.from_config(config),
            build_programme(run.model, config, Scale(config.decimal("layout.units_per_metre"))),
        )
        sheet = Path(run.sheets[0].path).read_bytes()
        assert rasterise(plot_fit, width_px=300) != rasterise(sheet, width_px=300)


class TestThePrimitives:
    def test_a_filled_rectangle_lands_where_it_was_placed(self) -> None:
        image = _image(_svg('<rect x="10" y="20" width="30" height="40" fill="#FF0000"/>'))
        assert image.convert("RGB").getpixel((25, 40)) == (255, 0, 0)
        assert image.convert("RGB").getpixel((5, 5)) == _WHITE

    def test_translucent_ink_blends_instead_of_landing_solid(self) -> None:
        """A 10%-opacity black shadow written straight through, alpha dropped at
        save, is a solid black box -- which is what the site strips and every
        card shadow became before the surface was made RGB."""
        image = _image(_svg('<rect x="0" y="0" width="100" height="100" '
                            'fill="#000000" opacity="0.1"/>'))
        red, green, blue = image.convert("RGB").getpixel((50, 50))
        assert red == green == blue
        assert 200 < red < 250, f"expected a pale grey, got {red}"

    def test_none_is_no_paint_at_all(self) -> None:
        image = _image(_svg('<rect x="10" y="10" width="50" height="50" fill="none"/>'))
        assert set(_colours(image)) == {_WHITE}

    def test_a_dashed_line_has_gaps_and_a_plain_one_does_not(self) -> None:
        solid = _image(_svg('<path d="M 0 50 L 100 50" stroke="#000000" stroke-width="2"/>'))
        dashed = _image(_svg('<path d="M 0 50 L 100 50" stroke="#000000" stroke-width="2" '
                             'stroke-dasharray="6 6"/>'))
        assert _colours(dashed)[_WHITE] > _colours(solid)[_WHITE]

    def test_a_closed_path_fills_and_an_open_one_does_not(self) -> None:
        closed = _image(_svg('<path d="M 20 20 L 80 20 L 80 80 Z" fill="#00FF00"/>'))
        open_ = _image(_svg('<path d="M 20 20 L 80 20 L 80 80" fill="#00FF00"/>'))
        assert _colours(closed)[(0, 255, 0)] > 1000
        assert _colours(open_)[(0, 255, 0)] == 0

    def test_an_arc_bulges_away_from_its_chord(self) -> None:
        """A door swing drawn as its chord is a straight line where the reader
        expects a quarter circle, and nothing else in the drawing would say so."""
        arc = _image(_svg('<path d="M 20 80 A 60 60 0 0 1 80 20" stroke="#000000" '
                          'stroke-width="3" fill="none"/>'))
        chord = _image(_svg('<path d="M 20 80 L 80 20" stroke="#000000" '
                            'stroke-width="3" fill="none"/>'))
        assert _colours(arc)[_WHITE] != _colours(chord)[_WHITE]
        assert arc.convert("RGB").getpixel((50, 50)) == _WHITE, "the chord's midpoint is inked"

    def test_a_dashed_border_keeps_the_corner_radius_it_was_given(self) -> None:
        """Fourteen site strips are rounded *and* dashed. Walking the border as
        four straight edges drew square corners against their own rounded fill."""
        rounded = _image(_svg('<rect x="10" y="10" width="80" height="80" fill="none" '
                              'rx="20" stroke="#000000" stroke-width="2" '
                              'stroke-dasharray="4 3"/>'))
        square = _image(_svg('<rect x="10" y="10" width="80" height="80" fill="none" '
                             'stroke="#000000" stroke-width="2" stroke-dasharray="4 3"/>'))
        # the square border puts ink in the very corner; the rounded one cuts it away
        assert square.convert("RGB").getpixel((11, 11)) != _WHITE
        assert rounded.convert("RGB").getpixel((11, 11)) == _WHITE

    def test_a_circle_and_an_ellipse_are_both_drawn(self) -> None:
        circle = _image(_svg('<circle cx="50" cy="50" r="30" fill="#0000FF"/>'))
        ellipse = _image(_svg('<ellipse cx="50" cy="50" rx="40" ry="10" fill="#0000FF"/>'))
        assert _colours(circle)[(0, 0, 255)] > 1000
        assert _colours(ellipse)[(0, 0, 255)] > 500


class TestTheVocabularyIsClosed:
    """The canvas emits `M`, `L`, `A` and `Z`. Anything else is refused."""

    def test_the_four_implemented_commands_all_draw(self) -> None:
        subpaths = _flatten("M 0 0 L 10 0 A 5 5 0 0 1 20 0 Z", 1.0)
        assert subpaths, "nothing was traced"
        points, closed = subpaths[0]
        assert closed
        assert len(points) > 3, "the arc was drawn as its chord"

    @pytest.mark.parametrize("command", ["C", "Q", "H", "V", "S", "T"])
    def test_an_unimplemented_command_is_refused_not_approximated(
        self, command: str
    ) -> None:
        """The tokeniser used to match only known letters, so an unknown one was
        dropped and its coordinates were read as more arguments to the command
        before it -- geometry drawn in the wrong place, with no error and no way
        for a reader of the document to tell."""
        with pytest.raises(RenderError) as caught:
            _flatten(f"M 0 0 L 10 0 {command} 1 1 2 2 3 3 4 4", 1.0)
        assert caught.value.code == "E-RND-010"

    def test_a_command_short_of_its_arguments_is_refused(self) -> None:
        with pytest.raises(RenderError):
            _flatten("M 0 0 A 5 5 0 0 1", 1.0)

    def test_an_exponent_is_a_number_and_not_a_command(self) -> None:
        """Matching every letter as a command must not break `1e2`."""
        (points, _), = _flatten("M 1e2 0 L 2e2 0", 1.0)
        assert points == [(100.0, 0.0), (200.0, 0.0)]

    def test_a_moveto_with_extra_pairs_continues_as_a_lineto(self) -> None:
        (points, _), = _flatten("M 0 0 5 5 10 10", 1.0)
        assert points == [(0.0, 0.0), (5.0, 5.0), (10.0, 10.0)]


class TestText:
    def test_text_is_rendered_at_all(self) -> None:
        image = _image(_svg('<text x="10" y="50" font-size="20" fill="#000000">R-01</text>'))
        assert len(_colours(image)) > 1, "no glyphs reached the surface"

    def test_bold_is_heavier_than_regular(self) -> None:
        """Pillow's bundled face has one weight, and half the strings on the
        floor plan are bold -- every room number, every row banner. Rendering
        them all regular loses the hierarchy the drawing reads by."""
        def ink(weight: str) -> int:
            image = _image(_svg(f'<text x="10" y="60" font-size="24" fill="#000000" '
                                f'font-weight="{weight}">R-01</text>'), width_px=200)
            return _colours(image).total() - _colours(image)[_WHITE]

        assert ink("bold") > ink("normal") * 1.2

    def test_the_three_anchors_place_a_string_differently(self) -> None:
        """`text-anchor` is how every centred label in the drawing is placed; an
        anchor ignored would pile every room number against its left wall."""
        def centroid(anchor: str) -> float:
            image = _image(_svg(f'<text x="50" y="50" font-size="16" fill="#000000" '
                                f'text-anchor="{anchor}">WWWW</text>'))
            pixels = [(x, y) for x in range(100) for y in range(100)
                      if image.convert("RGB").getpixel((x, y)) != _WHITE]
            assert pixels, f"nothing drawn for {anchor}"
            return sum(x for x, _ in pixels) / len(pixels)

        start, middle, end = centroid("start"), centroid("middle"), centroid("end")
        assert end < middle < start

    def test_letter_spacing_widens_the_run(self) -> None:
        def width(spacing: str) -> int:
            image = _image(_svg(f'<text x="5" y="50" font-size="16" fill="#000000" '
                                f'letter-spacing="{spacing}">ABCD</text>'), width_px=200)
            columns = [x for x in range(200)
                       if any(image.convert("RGB").getpixel((x, y)) != _WHITE for y in range(100))]
            return max(columns) - min(columns)

        assert width("4") > width("0")


class TestDeterminism:
    def test_two_renders_of_one_drawing_are_byte_identical(self, drawing: bytes) -> None:
        assert rasterise(drawing, width_px=400) == rasterise(drawing, width_px=400)

    def test_no_timestamp_reaches_the_png(self, drawing: bytes) -> None:
        """A tIME chunk would move the bytes with the clock, exactly the leak the
        archive normaliser closes for every other file in the package."""
        assert b"tIME" not in rasterise(drawing, width_px=200)
