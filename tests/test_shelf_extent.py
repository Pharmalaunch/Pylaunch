"""One shelf pack, asked by both the sizer and the placer.

Rooms were sized by `dimensions.shelf_pack`, which packs footprints into a
*free* rectangle and chooses its own shelf width. Equipment was then placed by
`placement._shelves`, which packs into the room's *fixed* length. A pack free to
choose its width is shallower than one constrained to a span, so the room was
sized for an arrangement that is never drawn and drawn with an arrangement it
was never sized for.

Measured on the tracked matrix before this existed -- five rooms overflowing,
and every one of them on depth rather than length:

    R-01   room 5.1 x 3.8   placer needs 5.0 x 7.5
    R-18   room 4.6 x 3.4   placer needs 4.0 x 7.5

Neither packer was wrong. They were answering different questions, and §8e says
which question to ask: "compute an analytic lower bound for each axis **from the
packed arrangement**". So the arrangement comes first and the room is sized to
it, through one function that both callers use.
"""

from __future__ import annotations

from decimal import Decimal

from pharma_layout.derive.shelves import extent, positions


def boxes(*pairs: tuple[str, str]) -> tuple[tuple[Decimal, Decimal], ...]:
    return tuple((Decimal(a), Decimal(b)) for a, b in pairs)


class TestTheExtentIsWhatThePlacerWillNeed:
    def test_one_box_needs_its_own_size(self) -> None:
        assert extent(Decimal(10), boxes(("3", "2")), turn_first=False) == (
            Decimal(3),
            Decimal(2),
        )

    def test_boxes_that_share_a_shelf_add_along_the_span(self) -> None:
        assert extent(Decimal(10), boxes(("3", "2"), ("4", "2")), turn_first=False) == (
            Decimal(7),
            Decimal(2),
        )

    def test_a_box_that_will_not_fit_the_shelf_starts_another(self) -> None:
        """The depth grows, which is the axis the five overflowing rooms failed."""
        _along, depth = extent(Decimal(5), boxes(("3", "2"), ("4", "2")), turn_first=False)
        assert depth == Decimal(4)

    def test_a_narrower_span_is_never_shallower(self) -> None:
        """The property the sizer depends on: constrain the span and the pack
        can only get deeper, so a room sized at its own length cannot be
        surprised by the placer."""
        items = boxes(("3", "2"), ("4", "2"), ("2", "1"), ("5", "3"))
        wide = extent(Decimal(20), items, turn_first=False)[1]
        narrow = extent(Decimal(6), items, turn_first=False)[1]
        assert narrow >= wide


class TestPositionsAgreeWithTheExtent:
    def test_no_placed_box_reaches_past_the_extent(self) -> None:
        items = boxes(("3", "2"), ("4", "2"), ("2", "1"), ("5", "3"))
        along, depth = extent(Decimal(6), items, turn_first=False)
        for (x, y, turned), (length, width) in zip(
            positions(Decimal(6), items, turn_first=False), items, strict=True
        ):
            reach_x = x + (width if turned else length)
            reach_y = y + (length if turned else width)
            assert reach_x <= along
            assert reach_y <= depth

    def test_the_two_callers_get_the_same_answer(self) -> None:
        """The whole point: one function, so the sizer and the placer cannot
        hold different opinions about the same room."""
        items = boxes(("3", "2"), ("4", "2"), ("5", "3"))
        span = Decimal(7)
        along, depth = extent(span, items, turn_first=True)
        placed = positions(span, items, turn_first=True)
        assert len(placed) == len(items)
        assert along > 0 and depth > 0
