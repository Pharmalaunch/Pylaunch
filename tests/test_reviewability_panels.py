"""§16n: the same approved model, less of it at a time.

The master plan carries every mandatory layer, so a reader auditing one thing --
where a grade changes, where product goes, which rooms a utility serves -- reads
it through everything else. A panel is that plan with layers dropped.

The rule that makes a panel trustworthy is that it may filter visibility and
*nothing else*: never move, resize, regroup, reclassify, simplify geometry,
infer a missing object or alter a route. These tests assert that property
directly, because it is the only thing separating a panel from a second drawing.
"""

from __future__ import annotations

import collections
from pathlib import Path

import pytest

from pharma_layout.config.loader import load_config
from pharma_layout.layout.sheets import KIND_PANEL
from pharma_layout.model.panels import PANELS, panel
from pharma_layout.pipeline import RunContext, generate
from pharma_layout.render.canvas import LAYER
from pharma_layout.render.panels import layers_for

FIXTURE = Path(__file__).parent / "fixtures" / "supplied_matrix_reference.xlsx"


@pytest.fixture(scope="module")
def drawn(tmp_path_factory: pytest.TempPathFactory):
    if not FIXTURE.is_file():
        pytest.skip(f"{FIXTURE.name} is not tracked here")
    out = tmp_path_factory.mktemp("panels")
    return generate(FIXTURE, RunContext.build(load_config(), out, option="1"))


def sheet(result, code: str):
    plan = next(p for p in result.model.sheets if p.panel_code == code)
    return next(s for s in result.sheets if s.sheet_id == plan.sheet_id)


def master(result):
    """§16n's "controlling geometric view", whichever kind carries it.

    A set that splits names it `floor_plan`; a set that does not names the same
    drawing `single`. Looking for one spelling found nothing the day panels
    started publishing on an unsplit set -- which is a helper asserting how the
    sheet set is *built*, when every test using it is about what the panels
    show.
    """
    from pharma_layout.layout.sheets import KIND_FLOOR_PLAN, KIND_SINGLE  # noqa: PLC0415

    plan = next(
        p for p in result.model.sheets if p.kind in (KIND_FLOOR_PLAN, KIND_SINGLE)
    )
    return next(s for s in result.sheets if s.sheet_id == plan.sheet_id)


def roles(sheet_) -> collections.Counter:
    return collections.Counter(e.role for e in sheet_.ledger)


class TestTheDefinitions:
    def test_every_panel_names_layers_that_exist(self) -> None:
        for view in PANELS:
            assert layers_for(view) <= set(LAYER.values()), view.code

    def test_every_panel_drops_something(self) -> None:
        """A view that hid nothing would be the master plan with a new title."""
        for view in PANELS:
            assert layers_for(view), view.code

    def test_the_codes_are_unique_and_ordered(self) -> None:
        codes = [v.code for v in PANELS]
        assert codes == sorted(codes)
        assert len(set(codes)) == len(codes)

    def test_an_unknown_code_names_the_set(self) -> None:
        with pytest.raises(KeyError) as caught:
            panel("V-99")
        assert "V-01" in str(caught.value)


class TestTheyArePublished:
    def test_one_sheet_per_panel(self, drawn) -> None:
        published = [p for p in drawn.model.sheets if p.kind == KIND_PANEL]
        assert [p.panel_code for p in published] == [v.code for v in PANELS]

    def test_each_carries_its_heading_and_its_question(self, drawn) -> None:
        for view in PANELS:
            found = roles(sheet(drawn, view.code))
            assert found["PANEL_HEADING"] == 1, view.code
            assert found["PANEL_QUESTION"] == 1, view.code

    def test_they_can_be_switched_off(self, tmp_path: Path) -> None:
        if not FIXTURE.is_file():
            pytest.skip(f"{FIXTURE.name} is not tracked here")
        config = load_config(set_overrides=["sheets.reviewability_panels=false"])
        result = generate(FIXTURE, RunContext.build(config, tmp_path, option="1"))
        assert not [p for p in result.model.sheets if p.kind == KIND_PANEL]


class TestTheyFilterAndNothingElse:
    #: A panel's own furniture, which is not drawing content and is exempt.
    #: `PAGE_BREAK` joined them the day panels began publishing on an unsplit
    #: set: the master is the first page and has no rule above it, every panel
    #: after it does, and the rule is where one page ends rather than anything
    #: the panel claims about the facility.
    FURNITURE = frozenset({"PANEL_HEADING", "PANEL_QUESTION", "PAGE_BREAK"})

    def test_no_panel_shows_anything_the_master_plan_does_not(self, drawn) -> None:
        """The property that separates a panel from a second drawing."""
        shown = roles(master(drawn))
        for view in PANELS:
            for role, count in roles(sheet(drawn, view.code)).items():
                if role in self.FURNITURE:
                    continue
                assert count <= shown[role], f"{view.code} shows more {role} than the plan"

    def test_the_rooms_are_the_same_rooms_at_the_same_size(self, drawn) -> None:
        """Never move, resize or regroup.

        Compared as shape and horizontal position, not as absolute coordinates:
        the sheets stack vertically on one canvas, so every panel's cards sit at
        a different page `y` by construction. That offset is *where the page is*,
        not where the room is -- and the test below pins it to a single constant
        per panel, which is what proves nothing moved relative to anything else.
        """
        def shape(sheet_):
            return {
                e.owner_id: (str(e.rect.x), str(e.rect.width), str(e.rect.height))
                for e in sheet_.ledger
                if e.role == "CARD_FILL"
            }

        expected = shape(master(drawn))
        for view in PANELS:
            assert shape(sheet(drawn, view.code)) == expected, view.code

    def test_every_room_on_a_panel_is_offset_by_the_same_amount(self, drawn) -> None:
        """One constant per panel: the page moved, and nothing on it did."""
        plan_y = {
            e.owner_id: e.rect.y.value for e in master(drawn).ledger if e.role == "CARD_FILL"
        }
        for view in PANELS:
            offsets = {
                e.rect.y.value - plan_y[e.owner_id]
                for e in sheet(drawn, view.code).ledger
                if e.role == "CARD_FILL"
            }
            assert len(offsets) == 1, view.code

    def test_a_hidden_layer_leaves_no_ledger_entry(self, drawn) -> None:
        """A gate reading a panel asks what a reader of that panel can see."""
        zoning = roles(sheet(drawn, "V-01"))
        assert zoning["FLOW_LEG"] == 0
        assert zoning["SITE_BOX"] == 0
        assert zoning["TRUCK_ROUTE"] == 0


class TestEachPanelAnswersItsOwnQuestion:
    def test_zoning_keeps_the_doors_and_drops_the_traces(self, drawn) -> None:
        found = roles(sheet(drawn, "V-01"))
        assert found["DOOR_OPENING"] == roles(master(drawn))["DOOR_OPENING"]
        assert found["FLOW_LEG"] == 0

    def test_material_and_personnel_are_separate_panels(self, drawn) -> None:
        """They were one layer; a panel could not have separated them."""
        material = roles(sheet(drawn, "V-02"))["FLOW_LEG"]
        personnel = roles(sheet(drawn, "V-03"))["FLOW_LEG"]
        assert material > 0
        assert personnel > 0
        assert material + personnel == roles(master(drawn))["FLOW_LEG"]

    def test_the_site_panel_keeps_the_site_and_drops_the_interior(self, drawn) -> None:
        found = roles(sheet(drawn, "V-05"))
        assert found["SITE_BOX"] == roles(master(drawn))["SITE_BOX"]
        assert found["DOOR_OPENING"] == 0

    def test_the_utility_row_reaches_the_site_panel(self, drawn) -> None:
        """Which is the question that panel exists to answer."""
        assert roles(sheet(drawn, "V-05"))["SITE_CAPTION"] > 0
