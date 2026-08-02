"""The facility area programme and the plot derivation (§17a-§17c).

An area figure is only worth its arithmetic, so the tests here are mostly
arithmetic: that the named categories add up to the total that is printed, that
no square metre is counted twice or dropped between them, and that the plot the
derivation describes is the plot whose area is stated beside it.
"""

from __future__ import annotations

from decimal import Decimal
from pathlib import Path

import pytest

from pharma_layout.config.loader import load_config
from pharma_layout.digest import digest_of
from pharma_layout.model.enums import RoomKind
from pharma_layout.pipeline import RunContext, derive, extract, layout, normalize
from pharma_layout.programme import build_programme


@pytest.fixture(scope="module")
def built(real: Path):
    config = load_config()
    ctx = RunContext.build(config, real.parent)
    records = normalize(extract(real, ctx), ctx)
    model = layout(derive(records, ctx, input_digest=digest_of({"n": 1}, length=16)), ctx)
    return model, config, ctx.scale, build_programme(model, config, ctx.scale)


class TestAreaProgramme:
    def test_the_named_lines_sum_to_the_total_that_is_printed(self, built) -> None:
        """§17a: five line items, "summing to the Building Gross Area".

        The whole value of a bottom-up programme is that the total is the sum;
        a figure that did not add up would be a bounding-box remainder wearing
        five labels.
        """
        _, _, _, p = built
        assert len(p.lines) == 5
        total = sum((line.area.value for line in p.lines), Decimal(0))
        assert total.quantize(Decimal("0.01")) == p.building_gross.value

    def test_every_room_is_counted_once_and_only_once(self, built) -> None:
        """Change rooms are their own category, so they must leave the first.

        §17a(1) is the rooms "excluding the change rooms" and §17a(2) is the
        change rooms. Double-counting them would inflate the building silently;
        dropping them would lose four rooms out of the programme.
        """
        model, _, _, p = built
        change = [r for r in model.rooms if r.kind is RoomKind.CHANGE]
        others = [r for r in model.rooms if r.kind is not RoomKind.CHANGE]
        assert change and others, "the fixture must carry both"
        net = sum((r.dims.area.value for r in others), Decimal(0))
        airlocks = sum((r.dims.area.value for r in change), Decimal(0))
        assert p.lines[0].area.value == net
        assert p.lines[1].area.value == airlocks
        every = sum((r.dims.area.value for r in model.rooms), Decimal(0))
        assert net + airlocks == every

    def test_the_allowances_are_the_configured_fraction_of_the_physical_area(
        self, built
    ) -> None:
        """Not of the gross, which would be circular, and not of each other."""
        _, config, _, p = built
        base = sum((line.area.value for line in p.lines[:3]), Decimal(0))
        for line, key in (
            (p.lines[3], "programme.wall_partition_fraction"),
            (p.lines[4], "programme.technical_space_fraction"),
        ):
            assert line.area.value == base * config.decimal(key), line.name

    def test_every_line_shows_its_arithmetic(self, built) -> None:
        """§17a: "with the arithmetic shown so the figure is auditable"."""
        _, _, _, p = built
        assert all(line.arithmetic.strip() for line in p.lines)
        assert "%" in p.lines[3].arithmetic and "%" in p.lines[4].arithmetic

    def test_net_to_gross_is_reported_and_is_the_ratio_it_claims(self, built) -> None:
        _, _, _, p = built
        want = (p.net_room_area.value / p.building_gross.value).quantize(Decimal("0.001"))
        assert p.net_to_gross == want
        assert Decimal("0.2") < p.net_to_gross < Decimal("0.9"), p.net_to_gross


class TestBuildingVersusSite:
    def test_the_parcel_is_the_footprint_plus_the_development(self, built) -> None:
        """§17b: three figures, "never sum them into one" -- and the one sum
        that is defined must hold exactly."""
        _, _, _, p = built
        assert p.building_footprint.value + p.site_development.value == p.total_parcel.value

    def test_the_gross_area_is_not_the_footprint(self, built) -> None:
        """They are different quantities and §17b turns on not conflating them:
        one is programmed bottom-up from categories, the other is the envelope
        measured off the plan."""
        _, _, _, p = built
        assert p.building_gross.value != p.building_footprint.value

    def test_the_site_pictograms_are_not_the_site_area(self, built) -> None:
        """The truck court, gate, ETP and fire-water boxes are a legend strip.

        Summing their drawn rectangles reports about 173 m2 of site works for a
        3300 m2 parcel, which is not a plausible yard -- it is a measurement of
        the diagram. The development area is the ground left over once the
        building stands on the plot.
        """
        model, _, scale, p = built
        pictograms = sum(
            (
                scale.to_metres(e.rect.width).by(scale.to_metres(e.rect.height)).value
                for e in model.site
            ),
            Decimal(0),
        )
        assert model.site, "the fixture must carry site elements"
        assert p.site_development.value > pictograms * 4


class TestPlotDerivation:
    def test_length_times_breadth_reconciles_with_the_parcel(self, built) -> None:
        """§17c says it must, in those words. This is the check that the
        component-by-component derivation describes the plot whose area §17b
        states, rather than a second plot that happens to sit beside it."""
        _, _, _, p = built
        stated = p.plot_breadth.value * p.plot_length.value
        assert abs(stated - p.total_parcel.value) < Decimal("1.0"), (
            stated, p.total_parcel.value
        )

    def test_each_matrix_carries_a_running_total(self, built) -> None:
        """"each row in metres and feet with a running total, so the reader can
        trace how each dimension was formed"."""
        _, _, _, p = built
        for spans in (p.breadth, p.length):
            assert spans
            total = Decimal(0)
            for span in spans:
                total += span.length.value
                assert span.running.value == total.quantize(Decimal("0.01"))

    def test_the_length_stacks_every_row_and_corridor_in_physical_order(
        self, built
    ) -> None:
        """§17c: "stacks, top to bottom ... each Room Row height and each
        corridor width in physical order"."""
        model, _, _, p = built
        building = model.buildings[0]
        named = [s.name for s in p.length]
        for row in building.rows:
            if row.room_ids:
                assert f"Room Row {row.number}" in named
        for band in building.corridors:
            assert f"Corridor {band.number}" in named

    def test_the_block_dimension_is_distinguished_from_the_parcel(self, built) -> None:
        """§17c: the matrix "distinguishes the building block dimension ... from
        the overall site-parcel dimension"."""
        model, _, scale, p = built
        envelope = model.buildings[0].envelope
        block = scale.to_metres(envelope.height).value.quantize(Decimal("0.01"))
        gaps = next(i for i, s in enumerate(p.length) if "separation gaps" in s.name)
        assert p.length[gaps].running.value == block
        assert p.plot_length.value > block, "the parcel must exceed the block"

    def test_the_site_strip_is_not_counted_twice(self, built) -> None:
        """The context strip is drawn *inside* the top margin, not above it.

        Counting the strip band and the margin separately added the same ground
        twice and put the derivation 17 m longer than the plot it describes.
        """
        _, _, _, p = built
        strips = [s for s in p.length if "site-context" in s.name or "utility row" in s.name]
        assert len(strips) == 2, [s.name for s in p.length]


class TestDeterminism:
    def test_the_same_model_gives_the_same_programme(self, built) -> None:
        """A gate recomputes this to check the document; if it were not pure the
        gate would be comparing two different runs."""
        model, config, scale, first = built
        again = build_programme(model, config, scale)
        assert again == first
