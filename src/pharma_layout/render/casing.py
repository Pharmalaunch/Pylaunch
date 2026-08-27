"""Where a route's casing is withheld, and why it has to be somewhere.

A casing is the wide pale stroke drawn beneath a route so the route stays
followable where it crosses a fill of similar value. It is painted in the
*page-ground colour*, and it is emitted on the flow and route layers -- above
equipment bodies, above their identifiers and dimension annotations, above room
card text. Over a fill it separates. Over a drawn object it erases.

§16a classifies both sides of that: an equipment body is physical, a casing is
presentation, and presentation "does not reduce the drawing area available to
equipment". §16i closes it numerically -- "verify that no annotation band, label
or overlay occludes the footprint, the mark, the identifier or the annotation".
So where the two meet, the casing is what gives way; the route line itself is
untouched, because a route paints its own ink and hides nothing.

**Withheld, not shortened.** The casing stops before the body and resumes after
it, as two subpaths of one element. Trimming the whole run back to the first
crossing would leave the rest of the route uncased, and moving it would make a
pale line that goes somewhere no route goes.

**Not the same as a crossing break.** Where two routes cross, the later one's
casing interrupts the earlier -- thirty-eight times on the tracked facility --
and that break is what tells a reader the lines cross rather than join. It is
kept: the casing keeps its layer, and only the segments over a physical body
are withheld.
"""

from __future__ import annotations

import re
from collections.abc import Sequence
from decimal import Decimal
from itertools import pairwise

from pharma_layout.errors import RenderError
from pharma_layout.model.geometry import Rect
from pharma_layout.model.units import CONTEXT, dec
from pharma_layout.render.canvas import fmt

__all__ = ["withhold"]

_NUMBER = r"[-+]?(?:\d*\.\d+|\d+)"
_POINT = re.compile(rf"([ML])\s*({_NUMBER}),({_NUMBER})")
#: Anything that is not a point-taking `M` or `L`. A casing is only ever asked
#: for on a polyline, so an arc or a close here means the caller changed and
#: this did not -- refused rather than approximated, because a casing drawn from
#: geometry this module guessed at would be a pale line somewhere no route goes.
_UNSUPPORTED = re.compile(r"[AaCcQqSsTtHhVvZz]")

#: Two points make a segment, and one makes nothing to clip.
_MIN_RUN = 2

Pair = tuple[Decimal, Decimal]


def withhold(d: str, blocks: Sequence[Rect], width: Decimal) -> str:
    """``d`` with every part that would paint over a block removed.

    ``width`` is the casing's own stroke width; each block is grown by half of
    it, because a stroke paints half its width either side of the line it
    follows and a casing that merely touched a body would still cover its edge.
    """
    if not blocks:
        return d
    if _UNSUPPORTED.search(d):
        raise RenderError(
            "E-RND-012",
            "A casing was asked for on a path this module cannot clip.",
            remediation="Casings are drawn on polylines; `M` and `L` are the whole vocabulary.",
            context={"d": d[:80]},
        )
    # Split at each `M`, so a path already in two pieces is not joined by a
    # phantom segment between the end of one and the start of the next. Our own
    # callers pass a single run; a caller that did not would otherwise have got
    # a casing across a gap the route never crossed.
    subpaths: list[list[Pair]] = []
    for command, x, y in _POINT.findall(d):
        if command == "M" or not subpaths:
            subpaths.append([])
        subpaths[-1].append((dec(x), dec(y)))
    if all(len(run) < _MIN_RUN for run in subpaths):
        return d
    half = CONTEXT.divide(dec(width), Decimal(2))
    boxes = [_grown(b, half) for b in blocks]

    runs: list[list[Pair]] = []
    for subpath in subpaths:
        # Reset per subpath, so two pieces that happen to meet at a point are
        # not welded into one by the continuity test below.
        here: list[list[Pair]] = []
        for start, end in pairwise(subpath):
            for a, b in _outside(start, end, boxes):
                if here and here[-1][-1] == a:
                    here[-1].append(b)
                else:
                    here.append([a, b])
        runs.extend(here)
    return " ".join(
        "M" + " L".join(f"{fmt(x)},{fmt(y)}" for x, y in run) for run in runs
    )


def _grown(block: Rect, half: Decimal) -> tuple[Decimal, Decimal, Decimal, Decimal]:
    return (
        CONTEXT.subtract(block.x.value, half),
        CONTEXT.subtract(block.y.value, half),
        CONTEXT.add(block.right.value, half),
        CONTEXT.add(block.bottom.value, half),
    )


def _outside(
    start: Pair, end: Pair, boxes: Sequence[tuple[Decimal, Decimal, Decimal, Decimal]]
) -> list[tuple[Pair, Pair]]:
    """The parts of one segment that lie outside every box, in order."""
    covered = sorted(
        span for box in boxes if (span := _inside(start, end, box)) is not None
    )
    kept: list[tuple[Decimal, Decimal]] = []
    cursor = Decimal(0)
    for lo, hi in covered:
        if lo > cursor:
            kept.append((cursor, lo))
        cursor = max(cursor, hi)
    if cursor < Decimal(1):
        kept.append((cursor, Decimal(1)))
    return [(_at(start, end, lo), _at(start, end, hi)) for lo, hi in kept if hi > lo]


def _inside(
    start: Pair, end: Pair, box: tuple[Decimal, Decimal, Decimal, Decimal]
) -> tuple[Decimal, Decimal] | None:
    """The parameter interval of the segment that falls within ``box``.

    Liang-Barsky, so a diagonal segment is handled by the same arithmetic as an
    orthogonal one. Every route this build draws is orthogonal; relying on that
    would make the first diagonal one erase a body silently.
    """
    lo, hi = Decimal(0), Decimal(1)
    deltas = (
        CONTEXT.subtract(end[0], start[0]),
        CONTEXT.subtract(end[1], start[1]),
    )
    for axis, (near, far) in enumerate(((box[0], box[2]), (box[1], box[3]))):
        delta = deltas[axis]
        origin = start[axis]
        if delta == 0:
            if origin < near or origin > far:
                return None
            continue
        first = CONTEXT.divide(CONTEXT.subtract(near, origin), delta)
        second = CONTEXT.divide(CONTEXT.subtract(far, origin), delta)
        lo = max(lo, min(first, second))
        hi = min(hi, max(first, second))
        if lo >= hi:
            return None
    return (lo, hi)


def _at(start: Pair, end: Pair, t: Decimal) -> Pair:
    return (
        CONTEXT.add(start[0], CONTEXT.multiply(CONTEXT.subtract(end[0], start[0]), t)),
        CONTEXT.add(start[1], CONTEXT.multiply(CONTEXT.subtract(end[1], start[1]), t)),
    )
