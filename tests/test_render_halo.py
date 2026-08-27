"""A coloured route that stays readable where it crosses a fill.

The reference drawing strokes every route twice: a wide pale casing, then the
colour on top. Ours drew one stroke, so a flow leg crossing a card fill of
similar value became hard to follow at exactly the place a reader is trying to
follow it -- the junction.

The halo is emitted by the canvas rather than by each caller, because a halo
that can be separated from the stroke it protects is worse than no halo: the
drawing would carry a pale line going somewhere no route goes.

**And then it was found to be erasing the drawing.** A casing is a stroke in
the page-ground colour on the flow and route layers, which sit above equipment
bodies and above their identifiers and dimension annotations. It left no ledger
entry, so all thirty-four gates were blind to it -- including the one §16i puts
in charge of exactly this, "verify that no annotation band, label or overlay
occludes the footprint, the mark, the identifier or the annotation". Twenty-eight
were drawn on the tracked facility and two equipment bodies were painted over.

So the second half of this file: the casing carries its own role, and it is
withheld on the parts that would cover what §16i protects. What it is *not* is
lowered out of the way -- casings interrupt an earlier route at thirty-eight
crossings, and that break is how a reader tells a crossing from a junction.
"""

from __future__ import annotations

import re
from decimal import Decimal
from io import StringIO
from itertools import pairwise
from pathlib import Path

import pytest

from pharma_layout.config.loader import load_config
from pharma_layout.errors import RenderError
from pharma_layout.model.geometry import Rect
from pharma_layout.model.units import Units
from pharma_layout.pipeline import RunContext, generate
from pharma_layout.render.canvas import Canvas
from pharma_layout.render.casing import withhold


def canvas() -> Canvas:
    return Canvas(
        sheet_id="s1",
        width=Units(Decimal(100)),
        height=Units(Decimal(100)),
        max_bytes=1 << 20,
    )


def svg(c: Canvas) -> str:
    out = StringIO()
    c.write(out, background="#fff")
    return out.getvalue()


BOUNDS = Rect(Units(Decimal(0)), Units(Decimal(0)), Units(Decimal(10)), Units(Decimal(10)))


class TestTheHaloIsOptional:
    def test_without_one_a_path_emits_a_single_stroke(self) -> None:
        c = canvas()
        c.path("FLOW_LEG", "M0,0 L10,10", BOUNDS, layer="FLOW_MATERIAL", stroke="#c00",
               stroke_width=Decimal("2.2"))
        assert svg(c).count("<path") == 1

    def test_with_one_it_emits_the_casing_first(self) -> None:
        """Order is the whole point: a casing drawn after would erase the route."""
        c = canvas()
        c.path("FLOW_LEG", "M0,0 L10,10", BOUNDS, layer="FLOW_MATERIAL", stroke="#c00",
               stroke_width=Decimal("2.2"), halo="#fff")
        body = svg(c)
        assert body.count("<path") == 2
        assert body.index('stroke="#fff"') < body.index('stroke="#c00"')


class TestTheCasingIsWiderThanWhatItProtects:
    def test_by_the_documented_margin(self) -> None:
        c = canvas()
        c.path("FLOW_LEG", "M0,0 L10,10", BOUNDS, layer="FLOW_MATERIAL", stroke="#c00",
               stroke_width=Decimal("2.2"), halo="#fff")
        widths = [Decimal(w) for w in re.findall(r'stroke-width="([\d.]+)"', svg(c))]
        assert len(widths) == 2
        assert widths[0] > widths[1]

    def test_an_explicit_width_is_honoured(self) -> None:
        c = canvas()
        c.path("FLOW_LEG", "M0,0 L10,10", BOUNDS, layer="FLOW_MATERIAL", stroke="#c00",
               stroke_width=Decimal("2.2"), halo="#fff", halo_width=Decimal("6"))
        widths = re.findall(r'stroke-width="([\d.]+)"', svg(c))
        assert Decimal(widths[0]) == Decimal(6)


class TestTheCasingIsNotAnObject:
    def test_it_leaves_one_ledger_entry_not_two(self) -> None:
        """Every gate counting routes would otherwise count each one twice."""
        c = canvas()
        c.path("FLOW_LEG", "M0,0 L10,10", BOUNDS, layer="FLOW_MATERIAL", stroke="#c00",
               stroke_width=Decimal("2.2"), halo="#fff")
        assert len(c.entries_with_role("FLOW_LEG")) == 1

    def test_it_never_carries_the_dash_of_the_route(self) -> None:
        """A dashed casing shows the background through the gaps, which is the
        one place the route most needs to be legible."""
        c = canvas()
        c.path("FLOW_LEG", "M0,0 L10,10", BOUNDS, layer="FLOW_MATERIAL", stroke="#c00",
               stroke_width=Decimal("2.2"), dash="7 4", halo="#fff")
        first = svg(c).split("<path")[1]
        assert "stroke-dasharray" not in first


class TestTheCasingIsAnObjectTheLedgerCanSee:
    """It leaves no ledger entry, and it is a stroke in the page-ground colour.

    Measured on the supplied facility: twenty-eight of them, at layers 70, 72
    and 80, over equipment bodies at layer 50 and their annotations at 54. Two
    bodies are erased by one today. `G41_PRE_RASTER_COMPLETENESS` reports zero
    occlusions on the same run and is not wrong about anything it can see --
    every gate in this build reads the ledger, and these were not in it.

    So the casing keeps its own role rather than the route's: a gate counting
    routes still counts routes, and a gate asking what covers a body can find
    the one object that was painting over it in the colour of the paper.
    """

    def test_it_carries_a_role_of_its_own(self) -> None:
        c = canvas()
        c.path("FLOW_LEG", "M0,0 L10,10", BOUNDS, layer="FLOW_MATERIAL", stroke="#c00",
               stroke_width=Decimal("2.2"), halo="#fff")
        assert len(c.entries_with_role("FLOW_LEG_CASING")) == 1

    def test_the_casing_is_recorded_beneath_the_route_it_protects(self) -> None:
        c = canvas()
        c.path("FLOW_LEG", "M0,0 L10,10", BOUNDS, layer="FLOW_MATERIAL", stroke="#c00",
               stroke_width=Decimal("2.2"), halo="#fff")
        casing = c.entries_with_role("FLOW_LEG_CASING")[0]
        route = c.entries_with_role("FLOW_LEG")[0]
        assert casing.ordinal < route.ordinal

    def test_every_element_above_the_ground_is_claimed_by_the_ledger(self) -> None:
        """The identity, not a baseline.

        One element is unclaimed by construction -- the canvas ground written
        by `write` itself, which is the whole sheet in the paper colour at the
        bottom of every layer and can therefore occlude nothing, there being
        nothing beneath it. Every other element is a drawn object and every
        drawn object is one a gate must be able to see.
        """
        c = canvas()
        c.path("FLOW_LEG", "M0,0 L10,10", BOUNDS, layer="FLOW_MATERIAL", stroke="#c00",
               stroke_width=Decimal("2.2"), halo="#fff")
        c.rect("CARD_FILL", BOUNDS, layer="CARD_FILL", fill="#eee")
        body = svg(c)
        drawn = sum(body.count(f"<{tag}") for tag in ("rect", "path", "text", "circle", "ellipse"))
        assert drawn - 1 == sum(e.primitive_count for e in c.ledger)


class TestWithholdingTheCasingOverAnObstacle:
    """`render.casing.withhold` on its own, before anything calls it."""

    BLOCK = Rect(Units(Decimal(4)), Units(Decimal(0)), Units(Decimal(2)), Units(Decimal(10)))

    def test_a_crossing_run_is_split_in_two(self) -> None:
        out = withhold("M0,5 L10,5", [self.BLOCK], Decimal("2.2"))
        assert out.count("M") == 2

    def test_it_stops_half_a_stroke_clear_of_the_block(self) -> None:
        """A casing that merely touched a body would still cover its edge."""
        out = withhold("M0,5 L10,5", [self.BLOCK], Decimal("2.2"))
        assert out == "M0,5 L2.9,5 M7.1,5 L10,5"

    def test_a_run_that_misses_it_is_returned_unchanged(self) -> None:
        assert withhold("M0,20 L10,20", [self.BLOCK], Decimal("2.2")) == "M0,20 L10,20"

    def test_no_blocks_is_no_change(self) -> None:
        assert withhold("M0,5 L10,5", [], Decimal("2.2")) == "M0,5 L10,5"

    def test_a_diagonal_is_clipped_by_the_same_arithmetic(self) -> None:
        """Every route this build draws is orthogonal. Relying on that would
        make the first diagonal one erase a body in silence."""
        out = withhold("M0,0 L10,10", [self.BLOCK], Decimal("2.2"))
        assert out.count("M") == 2

    def test_an_arc_is_refused_rather_than_approximated(self) -> None:
        with pytest.raises(RenderError):
            withhold("M0,5 A3,3 0 1 0 6,5", [self.BLOCK], Decimal("2.2"))


class TestTheCanvasDrawsTheCasingTheCallerCleared:
    def test_the_casing_uses_the_supplied_geometry(self) -> None:
        c = canvas()
        c.path("FLOW_LEG", "M0,5 L10,5", BOUNDS, layer="FLOW_MATERIAL", stroke="#c00",
               stroke_width=Decimal("2.2"), halo="#fff", halo_d="M0,5 L2,5")
        casing = svg(c).split("<path")[1]
        assert 'd="M0,5 L2,5"' in casing

    def test_the_route_itself_is_never_the_one_that_gives_way(self) -> None:
        """§16a makes the body physical and the casing presentation. The route
        paints its own ink and hides nothing, so it is drawn entire."""
        c = canvas()
        c.path("FLOW_LEG", "M0,5 L10,5", BOUNDS, layer="FLOW_MATERIAL", stroke="#c00",
               stroke_width=Decimal("2.2"), halo="#fff", halo_d="M0,5 L2,5")
        route = svg(c).split("<path")[2]
        assert 'd="M0,5 L10,5"' in route

    def test_a_casing_cleared_to_nothing_is_not_drawn_at_all(self) -> None:
        """An empty element is still an element, and §16k counts elements."""
        c = canvas()
        c.path("FLOW_LEG", "M0,5 L10,5", BOUNDS, layer="FLOW_MATERIAL", stroke="#c00",
               stroke_width=Decimal("2.2"), halo="#fff", halo_d="")
        assert svg(c).count("<path") == 1
        assert not c.entries_with_role("FLOW_LEG_CASING")


FIXTURE = Path(__file__).parent / "fixtures" / "supplied_matrix_reference.xlsx"


@pytest.fixture(scope="module")
def facility(tmp_path_factory: pytest.TempPathFactory):
    if not FIXTURE.is_file():
        pytest.skip(f"{FIXTURE.name} is not tracked here")
    out = tmp_path_factory.mktemp("casing")
    return generate(FIXTURE, RunContext.build(load_config(), out, option="1"))


def _segments(path_xml: str) -> list[tuple[Decimal, Decimal, Decimal, Decimal]]:
    """One stroked segment's covered box, half the stroke either side."""
    d = re.search(r'd="([^"]+)"', path_xml)
    w = re.search(r'stroke-width="([\d.]+)"', path_xml)
    if not d or not w:
        return []
    half = Decimal(w.group(1)) / 2
    out: list[tuple[Decimal, Decimal, Decimal, Decimal]] = []
    for run in d.group(1).split("M")[1:]:
        pts = [(Decimal(a), Decimal(b)) for a, b in re.findall(r"([-\d.]+),([-\d.]+)", run)]
        out.extend(
            (min(x1, x2) - half, min(y1, y2) - half, max(x1, x2) + half, max(y1, y2) + half)
            for (x1, y1), (x2, y2) in pairwise(pts)
        )
    return out


class TestNoCasingErasesAnEquipmentBodyOnTheTrackedFacility:
    """The measurement this was built from: eight overlaps on `EM-0039#1` and
    `EM-0042#1`, from twenty-eight casings no gate could see.

    Read from the emitted bytes rather than from the ledger, because the
    ledger records a path's *bounds* and a casing's bounds is the whole
    rectangle its route turns inside. Occlusion is about painted area, and for
    a stroked path the two differ by orders of magnitude.
    """

    def test_no_stroked_casing_segment_meets_a_drawn_body(self, facility) -> None:
        ground = str(load_config().text("palette.paper"))
        svg_text = Path(facility.sheets[0].path).read_text(encoding="utf-8")
        casings = [
            p for p in svg_text.split("<path")[1:] if f'stroke="{ground}"' in p.split(">")[0]
        ]
        assert casings, "the tracked facility draws routes, and every route is cased"
        bodies = [
            e.rect for s in facility.sheets for e in s.ledger if e.role == "EQUIPMENT_BODY"
        ]
        assert bodies, "the tracked facility draws equipment"
        hits = [
            (bx, by)
            for casing in casings
            for (ax, ay, ar, ab) in _segments(casing)
            for body in bodies
            if (bx := body.x.value) < ar
            and body.right.value > ax
            and (by := body.y.value) < ab
            and body.bottom.value > ay
        ]
        assert hits == []


class TestASplitPathStaysSplit:
    """Our own callers pass one run. A caller that did not would otherwise have
    got a casing across a gap the route never crossed."""

    def test_two_subpaths_are_not_joined_by_a_phantom_segment(self) -> None:
        out = withhold("M0,0 L1,0 M9,0 L10,0", [], Decimal("2.2"))
        assert out == "M0,0 L1,0 M9,0 L10,0"

    def test_and_are_clipped_independently(self) -> None:
        block = Rect(Units(Decimal(0)), Units(Decimal(-1)), Units(Decimal(2)), Units(Decimal(2)))
        out = withhold("M0,0 L1,0 M9,0 L10,0", [block], Decimal("2.2"))
        assert out == "M9,0 L10,0"
