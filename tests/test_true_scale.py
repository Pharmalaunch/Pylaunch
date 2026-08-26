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
