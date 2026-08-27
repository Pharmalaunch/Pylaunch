"""The Bottom Utility Row says what this facility needs, not what a list says.

§8m: read the resolved utility field of every included record, normalise each
token against a fixed vocabulary, and draw one element per resolved class -- "no
fewer and no more". A resolved element absent from the row is a blocking drawing
failure; an element drawn without a resolved source is an invented element and
equally blocking.

The row used to be three names from `site.bottom_utility_row`, printed whatever
the input contained. That is the defect §1d describes: a value justifiable only
by one project's data. A plant needing water for injection and one needing none
drew the same three boxes.
"""

from __future__ import annotations

from pathlib import Path

import pytest

from pharma_layout.config.loader import load_config
from pharma_layout.derive.utilities import resolve_utilities
from pharma_layout.model.enums import SiteSlot, ZoneClass
from pharma_layout.pipeline import RunContext, generate

FIXTURE = Path(__file__).parent / "fixtures" / "supplied_matrix_reference.xlsx"


@pytest.fixture(scope="module")
def drawn(tmp_path_factory: pytest.TempPathFactory):
    if not FIXTURE.is_file():
        pytest.skip(f"{FIXTURE.name} is not tracked here")
    out = tmp_path_factory.mktemp("utility")
    return generate(FIXTURE, RunContext.build(load_config(), out, option="1"))


def row(result):
    return [e for e in result.model.site if e.slot is SiteSlot.UTILITY_ROW]


class TestTheVocabulary:
    def test_it_carries_the_thirteen_classes_of_the_specification(self) -> None:
        rules = load_config().rules("site.utility_classes")
        assert len(rules) == 13

    def test_order_is_part_of_the_rule(self) -> None:
        """WFI before purified water; UPS before electrical. Both overlap."""
        names = [str(r["value"]) for r in load_config().rules("site.utility_classes")]
        assert names.index("Water for Injection") < names.index("Purified Water")
        assert names.index("Emergency / UPS Power") < names.index("Electrical Supply")

    @pytest.mark.parametrize(
        "token,expected",
        [
            ("WFI", "Water for Injection"),
            ("purified water", "Purified Water"),
            ("clean steam", "Clean Steam"),
            ("plant steam", "Plant Steam"),
            ("chilled water", "Chilled Water"),
            ("oil-free compressed air", "Compressed Air"),
            ("nitrogen NF (0.22 um filtered)", "Process Gases"),
            ("vacuum", "Vacuum"),
            ("process drain", "Process Drain"),
            ("HEPA-filtered HVAC (Grade A/B)", "HVAC / Air Handling"),
            ("UPS-backed control power", "Emergency / UPS Power"),
            ("BMS network", "Control & Monitoring Network"),
            ("Electrical 415 V/3-ph", "Electrical Supply"),
        ],
    )
    def test_a_real_token_resolves_to_its_class(self, token: str, expected: str) -> None:
        import re  # noqa: PLC0415

        from pharma_layout.derive.utilities import _classify  # noqa: PLC0415

        vocabulary = tuple(
            (str(r["value"]), re.compile(str(r["pattern"])))
            for r in load_config().rules("site.utility_classes")
        )
        assert _classify(token, vocabulary) == expected


class TestTheRowIsResolved:
    def test_it_is_no_longer_the_configured_list(self, drawn) -> None:
        fixed = {str(x) for x in load_config().seq("site.bottom_utility_row")}
        drawn_names = {e.name for e in row(drawn)}
        assert drawn_names != fixed

    def test_every_element_traces_to_a_token_in_the_input(self, drawn) -> None:
        """Drawn-without-a-source is an invented element, and equally blocking."""
        resolution = resolve_utilities(drawn.model.rooms, load_config())
        assert {e.utility_class for e in resolution.elements} == {e.name for e in row(drawn)}
        assert all(e.tokens for e in resolution.elements)

    def test_nothing_resolved_is_left_undrawn(self, drawn) -> None:
        resolution = resolve_utilities(drawn.model.rooms, load_config())
        assert len(row(drawn)) == len(resolution.elements)

    def test_the_row_is_marked_derived_rather_than_assumed(self, drawn) -> None:
        """It was derived. The old fixed list was honestly tagged ASSUMED."""
        from pharma_layout.model.enums import Confidence  # noqa: PLC0415

        assert all(e.confidence is Confidence.DERIVED for e in row(drawn))


class TestTheCaption:
    def test_each_element_says_how_many_rooms_and_how_stringent(self, drawn) -> None:
        for element in row(drawn):
            assert "room" in element.caption
            assert "max" in element.caption

    def test_the_counts_are_the_rooms_that_actually_asked(self, drawn) -> None:
        resolution = resolve_utilities(drawn.model.rooms, load_config())
        by_class = {e.utility_class: e for e in resolution.elements}
        served = {r.room_id: r for r in drawn.model.rooms}
        for element in resolution.elements:
            assert element.rooms
            assert all(room_id in served for room_id in element.rooms)
            assert by_class[element.utility_class].caption.startswith(str(len(element.rooms)))

    def test_the_grade_is_the_most_stringent_room_served(self, drawn) -> None:
        resolution = resolve_utilities(drawn.model.rooms, load_config())
        rooms = {r.room_id: r for r in drawn.model.rooms}
        for element in resolution.elements:
            if element.max_grade is None:
                continue
            grades = [rooms[r].zone_class for r in element.rooms]
            assert element.max_grade == max(g for g in grades if g is not ZoneClass.UNRESOLVED)

    def test_it_reaches_the_sheet(self, drawn) -> None:
        """Counted on the master plan alone.

        The site panel shows the same row, so a count across every sheet would
        be a multiple -- and would quietly change again the day a panel is added
        or removed.
        """
        # Whichever kind carries §16n's controlling geometric view: a set that
        # splits names it `floor_plan`, one that does not names it `single`.
        from pharma_layout.layout.sheets import (  # noqa: PLC0415
            KIND_FLOOR_PLAN,
            KIND_SINGLE,
        )

        plan = next(
            p for p in drawn.model.sheets if p.kind in (KIND_FLOOR_PLAN, KIND_SINGLE)
        )
        sheet = next(s for s in drawn.sheets if s.sheet_id == plan.sheet_id)
        # Owned by a utility-row element: the context strip carries captions of
        # its own now, and counting both would make this test a sum of two
        # unrelated numbers.
        captions = [
            e
            for e in sheet.ledger
            if e.role == "SITE_CAPTION" and e.owner_id.startswith(SiteSlot.UTILITY_ROW.value)
        ]
        assert len(captions) == len(row(drawn))


class TestAnUnknownTokenIsRecordedNotInvented:
    def test_no_rooms_resolve_to_no_elements(self) -> None:
        resolution = resolve_utilities((), load_config())
        assert resolution.elements == ()
        assert resolution.unmatched == ()

    def test_the_tracked_facility_leaves_nothing_unmatched(self, drawn) -> None:
        """If this starts failing, the vocabulary needs a word it does not have."""
        resolution = resolve_utilities(drawn.model.rooms, load_config())
        assert resolution.unmatched == ()
