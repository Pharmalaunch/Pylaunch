"""The Top Site Context Row is the interfaces this facility resolved.

§8n: one element per logistics role tag and exterior shutter, plus the
structural elements any external interface implies. The row was four names from
a config list -- a facility with one loading interface and one with three drew
the same four boxes, and one of them, visitor parking, was never resolved from
anything at all.

Also here: a guard that the tracked reference facility passes its own gates.
That is not decoration. The critical-zone work put two new roles on the spec
card, `G27_CARD_CONTENT_RESTRICTION` correctly refused them as withheld fields,
and the suite stayed green through a commit because nothing asserted that this
fixture releases. It does now.
"""

from __future__ import annotations

from pathlib import Path

import pytest

from pharma_layout.config.loader import load_config
from pharma_layout.derive.sitecontext import resolve_site_context
from pharma_layout.model.entities import RoleTags
from pharma_layout.model.enums import Confidence, SiteSlot
from pharma_layout.pipeline import RunContext, generate

FIXTURE = Path(__file__).parent / "fixtures" / "supplied_matrix_reference.xlsx"


@pytest.fixture(scope="module")
def drawn(tmp_path_factory: pytest.TempPathFactory):
    if not FIXTURE.is_file():
        pytest.skip(f"{FIXTURE.name} is not tracked here")
    out = tmp_path_factory.mktemp("context")
    return generate(FIXTURE, RunContext.build(load_config(), out, option="1"))


def strip(result):
    return [e for e in result.model.site if e.slot is SiteSlot.CONTEXT_STRIP]


class TestTheReferenceFacilityReleases:
    def test_no_gate_blocks_it(self, drawn) -> None:
        """The guard that was missing when G27 started failing unnoticed."""
        assert drawn.validation.passed, [r.gate_id for r in drawn.validation.blocking]

    def test_and_the_gate_set_is_not_empty(self, drawn) -> None:
        """A vacuous pass would be worse than a failure."""
        assert len(drawn.validation.results) > 20


class TestTheRowIsResolved:
    def test_every_element_traces_to_an_interface_or_what_one_implies(self, drawn) -> None:
        elements = resolve_site_context(drawn.model.roles, load_config())
        assert {e.name for e in elements} == {e.name for e in strip(drawn)}

    def test_a_facility_with_no_interface_gets_no_row(self) -> None:
        """Including the structural pair: they exist because an interface does."""
        empty = RoleTags(material_reception=None, terminus=None, internal_dispatch=None)
        assert resolve_site_context(empty, load_config()) == ()

    def test_each_interface_names_the_room_it_serves(self, drawn) -> None:
        served = {e.caption for e in strip(drawn) if e.caption}
        rooms = {r.room_id for r in drawn.model.rooms}
        assert served
        assert all(any(f"serves {r}" == c for r in rooms) for c in served)

    def test_the_structural_pair_carries_no_caption(self, drawn) -> None:
        """They serve the site rather than a room, and a caption would say nothing."""
        elements = resolve_site_context(drawn.model.roles, load_config())
        assert [e.caption for e in elements if e.role in {"entry", "circulation"}] == ["", ""]

    def test_the_row_is_marked_derived(self, drawn) -> None:
        assert all(e.confidence is Confidence.DERIVED for e in strip(drawn))

    def test_visitor_parking_is_gone(self, drawn) -> None:
        """It was in the fixed list and resolved from nothing."""
        assert not [e for e in strip(drawn) if "parking" in e.name.casefold()]


class TestTheRoutesStillReachIt:
    def test_a_court_keeps_the_name_its_route_anchors_to(self, drawn) -> None:
        """A renamed court would silently detach the route that leaves it."""
        endpoints = {
            str(v) for v in load_config().mapping("site.route_endpoints").values()
        }
        assert endpoints <= {e.name for e in strip(drawn)}

    def test_every_route_is_still_drawn_end_to_end(self, drawn) -> None:
        assert drawn.model.routes
        for route in drawn.model.routes:
            assert len(route.polyline.points) > 1
            assert route.endpoint_room_id
