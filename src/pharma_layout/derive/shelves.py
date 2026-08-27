"""The shelf pack, in one place, because two callers were disagreeing about it.

A room's size and its equipment's positions are the same question asked twice,
and this build asked it of two different functions. `dimensions.shelf_pack`
packs footprints into a *free* rectangle and picks its own shelf width;
`placement._shelves` packs the same units into the room's *fixed* length. A pack
free to choose its width is shallower than one constrained to a span, so a room
grown to hold the first is not big enough to hold the second.

Measured on the tracked matrix, five rooms overflowed and every one of them on
depth rather than length -- `R-01` sized 5.1 x 3.8 for an arrangement the placer
draws at 5.0 x 7.5. Neither packer was wrong; they were answering different
questions, and §8e names the one to ask:

    compute an analytic lower bound for each axis from the packed arrangement,
    construct the candidate at that bound                                -- §8e

So the arrangement is computed first, from the span the room will actually have,
and the room is sized to it. This module is that computation, and both callers
use it, so they cannot hold different opinions about one room.

**This is §8e's first step and not §8e.** The clause goes on to contract each
axis to the smallest feasible value and to record the proof that the next
smaller increment fails; neither happens here. A room sized from this is big
enough for what it holds and is not proven minimal, which is the safe direction
to be wrong in -- an oversized room is a costed inefficiency and an undersized
one is a facility that cannot be built.
"""

from __future__ import annotations

from collections.abc import Sequence
from decimal import Decimal

__all__ = ["Box", "Placed", "extent", "order", "positions"]

#: One body's footprint, unrotated: along its own length axis, then its width.
Box = tuple[Decimal, Decimal]

#: Where one body lands: its origin along the span, its origin across, and
#: whether it was turned to get there.
Placed = tuple[Decimal, Decimal, bool]


def order(boxes: Sequence[Box]) -> tuple[Box, ...]:
    """The order a shelf pack takes them in: largest first.

    Big bodies take their shelves first, which is what makes a shelf pack
    behave. Both callers sort here rather than each keeping its own rule,
    because a sizer predicting a different order from the placer predicts a
    different depth, which is the disagreement this module exists to end.

    Ties need no further key. Two boxes with equal area and equal length have
    equal width, so they are the same rectangle and swapping them cannot move
    the extent -- the placer breaks the same ties by `sid` for a stable drawing
    order, and that choice is invisible here.
    """
    return tuple(sorted(boxes, key=lambda b: (-(b[0] * b[1]), -b[0])))


def _oriented(box: Box, remaining: Decimal, *, turn_first: bool) -> tuple[Decimal, Decimal, bool]:
    """The box's extent along the two axes, and whether it was turned.

    Within one attempt the preferred orientation is used unless it will not fit
    the space left on the shelf and the other one will -- a machine has a front,
    and turning one that did not need turning states an orientation the input
    never gave.
    """
    length, width = box
    first = (width, length, True) if turn_first else (length, width, False)
    second = (length, width, False) if turn_first else (width, length, True)
    if first[0] <= remaining or second[0] > remaining:
        return first
    return second


def positions(span: Decimal, boxes: Sequence[Box], *, turn_first: bool) -> tuple[Placed, ...]:
    """Where each box lands when shelved along ``span``.

    Shelves run along the span. A box that does not fit the current shelf starts
    a new one below it; a box that does not fit the span at all is placed
    regardless and overflows, because that is a fact about the room rather than
    about the drawing -- §16a calls it "an engineering sizing failure" and
    forbids resolving it by shrinking or omitting the body.
    """
    cursor = Decimal(0)
    shelf_top = Decimal(0)
    shelf_depth = Decimal(0)
    out: list[Placed] = []
    for box in boxes:
        along, across, rotated = _oriented(box, span - cursor, turn_first=turn_first)
        if cursor > 0 and cursor + along > span:
            cursor, shelf_top, shelf_depth = Decimal(0), shelf_top + shelf_depth, Decimal(0)
            along, across, rotated = _oriented(box, span, turn_first=turn_first)
        out.append((cursor, shelf_top, rotated))
        cursor = cursor + along
        shelf_depth = max(shelf_depth, across)
    return tuple(out)


def extent(span: Decimal, boxes: Sequence[Box], *, turn_first: bool) -> tuple[Decimal, Decimal]:
    """How far that packing reaches along the span, and how deep it goes.

    The sizer's question. It is the same walk as :func:`positions` and is kept
    beside it rather than derived from it, so the pair cannot drift: a caller
    asking how big a room must be and a caller asking where a body goes are
    reading the same arithmetic.
    """
    cursor = Decimal(0)
    shelf_top = Decimal(0)
    shelf_depth = Decimal(0)
    widest = Decimal(0)
    for box in boxes:
        along, across, _rotated = _oriented(box, span - cursor, turn_first=turn_first)
        if cursor > 0 and cursor + along > span:
            cursor, shelf_top, shelf_depth = Decimal(0), shelf_top + shelf_depth, Decimal(0)
            along, across, _rotated = _oriented(box, span, turn_first=turn_first)
        cursor = cursor + along
        shelf_depth = max(shelf_depth, across)
        widest = max(widest, cursor)
    return widest, shelf_top + shelf_depth
