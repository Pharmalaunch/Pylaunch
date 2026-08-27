"""§16a's governing invariant: one transform, and no second scale anywhere.

    the drawn width of an equipment body equals its approved physical width
    multiplied by the drawing scale of §18, and its drawn length equals its
    approved physical length multiplied by the same scale

Stated for equipment, and §16a states the same rule for the room it sits in: a
room card "is drawn by transforming its own approved coordinates and is never
drawn as a unit rectangle scaled to a layout cell". A card that is not itself
true to scale cannot hold true-scale equipment, so the room is where this starts.

Width already held before this file existed -- all 43 rooms on the tracked
equipment matrix were drawn at exactly `length x units_per_metre`. Height did
not, on any of them. `card.height_mode: uniform` gave every card the same one,
and even `scaled` left 30 of 43 inflated, because the card grew downward to fit
its own text:

    height = max(base, self.min_height, self.bands(room, width, item_dims).height)

§16a forbids that in as many words -- an annotation band "does not reduce the
drawing area available to equipment or create a nested coordinate space" -- and
the worst case was not marginal: `R-33` is 3.2 m wide, wants 134 units, and was
drawn at 336.

The ratio identity is asserted too, but as corroboration and never on its own.
§16a is explicit about why: "a ratio can be satisfied by a room and its
equipment sharing the same wrong local factor".
"""

from __future__ import annotations

from decimal import Decimal
from pathlib import Path

import pytest

from pharma_layout.config.loader import load_config
from pharma_layout.pipeline import RunContext, generate

FIXTURE = Path(__file__).parent / "fixtures" / "equipment_matrix_reference.xlsx"

#: §16a permits "only pixel-rounding tolerance". Half a unit is a hundredth of a
#: millimetre at this scale -- below anything a plotter resolves -- so it absorbs
#: rounding without absorbing a second scale factor.
TOLERANCE = Decimal("0.5")


@pytest.fixture(scope="module")
def drawn(tmp_path_factory: pytest.TempPathFactory):
    if not FIXTURE.is_file():
        pytest.skip(f"{FIXTURE.name} is not tracked here")
    out = tmp_path_factory.mktemp("truescale")
    return generate(FIXTURE, RunContext.build(load_config(), out, option="1"))


def cards(result) -> list[tuple[str, object, object]]:
    """Every drawn room rectangle, paired with the room it claims to be."""
    rooms = {r.room_id: r for r in result.model.rooms}
    return [
        (e.owner_id, rooms[e.owner_id], e.rect)
        for sheet in result.sheets
        for e in sheet.ledger
        if e.role == "CARD_FILL" and e.owner_id in rooms
    ]


def scale() -> Decimal:
    return load_config().decimal("layout.units_per_metre")


class TestTheAbsoluteSizeIdentity:
    """Invariant 1, and §16a calls it the governing one."""

    def test_every_card_is_its_room_wide(self, drawn) -> None:
        off = [
            f"{rid}: {room.dims.length} m -> {rect.width.value:.1f}, "
            f"want {room.dims.length.value * scale():.1f}"
            for rid, room, rect in cards(drawn)
            if abs(rect.width.value - room.dims.length.value * scale()) > TOLERANCE
        ]
        assert off == []

    def test_every_card_is_its_room_deep(self, drawn) -> None:
        off = [
            f"{rid}: {room.dims.width} m -> {rect.height.value:.1f}, "
            f"want {room.dims.width.value * scale():.1f}"
            for rid, room, rect in cards(drawn)
            if abs(rect.height.value - room.dims.width.value * scale()) > TOLERANCE
        ]
        assert off == []

    def test_and_the_fixture_can_tell_the_difference(self, drawn) -> None:
        """A facility of identical rooms would pass both of those vacuously."""
        sizes = {(r.dims.length.value, r.dims.width.value) for _, r, _ in cards(drawn)}
        assert len(sizes) > 5, "the fixture must hold rooms of materially different size"


class TestTheOtherPhysicalObjects:
    """§16a's physical list is longer than the room, and the rule is the same.

    "Physical objects are room envelopes, corridors, transitions, doors and
    openings, equipment bodies and installed envelopes..." -- so a corridor band
    and a door opening take the one transform exactly as a card does.
    """

    def test_every_door_opening_is_its_approved_width(self, drawn) -> None:
        """Invariant 5's second half: a wrongly drawn object must not be
        legitimised by a correct label.

        The opening was clamped to a quarter of the room's width, which narrowed
        29 of these 43 doors -- `R-34`'s 4.6 m opening was drawn at 2.4 m with
        "4.6 m" printed against it by the same run.
        """
        rooms = {r.room_id: r for r in drawn.model.rooms}
        off = []
        seen = set()
        for sheet in drawn.sheets:
            for e in sheet.ledger:
                if e.role != "DOOR_OPENING" or e.owner_id not in rooms or e.owner_id in seen:
                    continue
                seen.add(e.owner_id)
                door = rooms[e.owner_id].door
                if door is None:
                    continue
                want = door.length.value * scale()
                if abs(e.rect.width.value - want) > TOLERANCE:
                    off.append(f"{e.owner_id}: {door.length} m -> {e.rect.width.value:.1f}")
        assert seen, "the fixture draws no doors"
        assert off == []

    def test_no_opening_reaches_past_its_own_wall(self, drawn) -> None:
        """What the clamp was protecting, asserted directly instead.

        Measured before removing it: the widest door on any tracked fixture is
        63% of its wall, so the clamp was buying nothing the geometry did not
        already give. Asserting the property is what makes that safe to rely on.
        """
        walls = {}
        for sheet in drawn.sheets:
            for e in sheet.ledger:
                if e.role == "CARD_FILL" and e.owner_id:
                    walls.setdefault(e.owner_id, e.rect)
        out = [
            f"{e.owner_id}: {e.rect.x.value:.1f}..{e.rect.right.value:.1f} "
            f"outside {walls[e.owner_id].x.value:.1f}..{walls[e.owner_id].right.value:.1f}"
            for sheet in drawn.sheets
            for e in sheet.ledger
            if e.role == "DOOR_OPENING"
            and e.owner_id in walls
            and (
                e.rect.x.value < walls[e.owner_id].x.value - TOLERANCE
                or e.rect.right.value > walls[e.owner_id].right.value + TOLERANCE
            )
        ]
        assert out == []

    def test_every_corridor_band_is_its_approved_clear_width(self, drawn) -> None:
        want = load_config().decimal("layout.corridor_width_m") * scale()
        bands = [
            e.rect.height.value
            for sheet in drawn.sheets
            for e in sheet.ledger
            if e.role == "CORRIDOR_BAND"
        ]
        assert bands, "the fixture draws no corridors"
        assert all(abs(b - want) <= TOLERANCE for b in bands), sorted(set(bands))


class TestTheScaleBarSaysSomethingTrue:
    """A graphic scale on a true drawing has to be holdable against it."""

    def test_each_division_is_one_metre(self, drawn) -> None:
        """It was thirty units -- 0.68 m at this scale, a round number of nothing.

        Defensible while the caption read "NOT TO SCALE", because an
        uncalibrated bar on a schematic measures nothing and says so. Not
        defensible beside rooms, corridors and doors that all take the one
        transform.
        """
        widths = {
            e.rect.width.value
            for sheet in drawn.sheets
            for e in sheet.ledger
            if e.role == "SCALE_DIVISION"
        }
        assert widths, "the sheet draws no scale bar"
        assert widths == {scale()}

    def test_the_caption_names_what_is_still_assumed_and_nothing_else(self, drawn) -> None:
        """§22g's rule, applied to a drawing: no unqualified claim either way.

        And no stale one. This caption has been wrong in both directions: "NOT
        TO SCALE" while the rooms were true, then "EQUIPMENT SHOWN
        SCHEMATICALLY" while the bodies were. A disclaimer that goes on
        disclaiming something that has become true is the same defect as one
        that never applied.

        What is still assumed is where a machine stands, never how big it is.
        """
        labels = [
            str(e.text)
            for sheet in drawn.sheets
            for e in sheet.ledger
            if e.role == "SCALE_LABEL"
        ]
        assert labels
        for label in labels:
            assert "ARRANGEMENT ASSUMED" in label, label
            assert "NOT TO SCALE" not in label, label

    def test_the_metre_symbol_survives_the_house_capitals(self, drawn) -> None:
        """`M` is mega. The sheet is set in capitals and this run is exempt."""
        labels = [
            str(e.text)
            for sheet in drawn.sheets
            for e in sheet.ledger
            if e.role == "SCALE_LABEL"
        ]
        assert labels
        assert all(" m " in label and " M " not in label for label in labels), labels


class TestNothingElseOnTheSheetContradictsTheBar:
    """The caption was checked, and the title block said the opposite.

    `test_the_caption_names_what_is_still_assumed_and_nothing_else` scoped
    itself to `SCALE_LABEL`, so it enforced §22g on one object while the pill in
    the banner read "ILLUSTRATIVE / NOT-TO-SCALE" on all eight pages of the same
    drawing -- in larger type, at the head, above a bar calibrated to four real
    metres at a stated 44.0 units/m.

    A reader does not read one text run. They read the sheet, and a sheet that
    says both things has told them nothing. So the rule is the sheet's, not the
    caption's: where the drawing states a rate, nothing drawn on it may deny
    that it has one.
    """

    #: Both spellings. The stamp hyphenated it and the caption did not, which is
    #: how a search for one of them missed the other for as long as it did.
    DENIALS = ("NOT TO SCALE", "NOT-TO-SCALE")

    def _runs(self, drawn) -> list[tuple[str, str]]:
        return [
            (str(e.role), str(e.text))
            for sheet in drawn.sheets
            for e in sheet.ledger
            if e.text
        ]

    def test_the_sheet_states_a_rate(self, drawn) -> None:
        """The premise the rule rests on. Without it there is nothing to deny."""
        rates = [text for _role, text in self._runs(drawn) if "units/m" in text]
        assert rates, "the scale bar states no rate, so §22g has no claim to check"

    def test_no_text_run_anywhere_denies_it(self, drawn) -> None:
        offending = [
            (role, text)
            for role, text in self._runs(drawn)
            for denial in self.DENIALS
            if denial in text.upper()
        ]
        assert offending == []

    def test_the_title_block_names_what_the_caption_names(self, drawn) -> None:
        """Not the same words -- a pill is not a sentence -- but the same fact.

        Asserted against the emitted stamp rather than against a literal, so a
        stamp rewritten to say something else has to say this much.
        """
        stamps = {text for role, text in self._runs(drawn) if role == "BANNER_STAMP"}
        assert stamps, "the banner draws no stamp"
        for stamp in stamps:
            assert "ARRANGEMENT ASSUMED" in stamp.upper(), stamp


class TestTheRatioIdentity:
    """Invariant 1's corroboration. Never the primary test -- §16a says why."""

    def test_two_rooms_are_drawn_in_the_proportion_they_are(self, drawn) -> None:
        drawn_cards = sorted(cards(drawn), key=lambda c: c[1].dims.length.value)
        small, large = drawn_cards[0], drawn_cards[-1]
        approved = large[1].dims.length.value / small[1].dims.length.value
        rendered = large[2].width.value / small[2].width.value
        assert abs(rendered - approved) < Decimal("0.01"), (
            f"{large[0]} is {approved:.2f}x {small[0]} and was drawn {rendered:.2f}x"
        )


class TestNoDegenerateUniformity:
    """Invariant 6, pointed at rooms.

    The failure §16a describes -- "not a visibly wrong drawing but a plausible
    one in which every body has silently become the same convenient shape" -- is
    exactly what `card.height_mode: uniform` did to 43 of 43 cards, and no gate
    noticed because every one of them was individually plausible.
    """

    def test_rooms_of_different_depth_are_drawn_at_different_depths(self, drawn) -> None:
        by_depth: dict[Decimal, set[Decimal]] = {}
        for _, room, rect in cards(drawn):
            by_depth.setdefault(room.dims.width.value, set()).add(rect.height.value)
        collapsed = [
            f"{a} m and {b} m both drawn at {next(iter(by_depth[a]))}"
            for a in by_depth
            for b in by_depth
            if a < b and by_depth[a] & by_depth[b]
        ]
        assert collapsed == []
