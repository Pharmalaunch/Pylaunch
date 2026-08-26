"""A coloured route that stays readable where it crosses a fill.

The reference drawing strokes every route twice: a wide pale casing, then the
colour on top. Ours drew one stroke, so a flow leg crossing a card fill of
similar value became hard to follow at exactly the place a reader is trying to
follow it -- the junction.

The halo is emitted by the canvas rather than by each caller, because a halo
that can be separated from the stroke it protects is worse than no halo: the
drawing would carry a pale line going somewhere no route goes.
"""

from __future__ import annotations

import re
from decimal import Decimal
from io import StringIO

from pharma_layout.model.geometry import Rect
from pharma_layout.model.units import Units
from pharma_layout.render.canvas import Canvas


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
