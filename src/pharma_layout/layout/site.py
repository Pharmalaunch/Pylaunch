"""The site: context strip above the building, utility row below it.

Entrance and access elements at the front of the plot, bulk utility
infrastructure at the service perimeter. The split is a vertical-position
decision rather than a content rule, and both rows come from a versioned default
sequence applied identically whatever the input contains -- never a per-project
list. Where the input's facility-level fields declare their own set, that
override is tagged CONFIRMED rather than ASSUMED, because someone stated it.

**These boxes are schematic annotation, not dimension-scaled space.** Every room
card on the sheet is proportional to its real footprint; a site box is not,
because no input states how deep a truck court is. Sizing them in sheet units
rather than metres is the honest expression of that difference -- a box scaled
from an invented depth would look like a measurement.

The boxes are what the vehicle routes start from, so their positions are part of
the geometry rather than decoration: move a box and the route that leaves it
moves with it.
"""

from __future__ import annotations

from collections.abc import Sequence
from dataclasses import dataclass
from decimal import Decimal
from itertools import pairwise
from typing import Final

from pharma_layout.config.resolved import ResolvedConfig
from pharma_layout.derive.sitecontext import SiteContextElement
from pharma_layout.derive.utilities import UtilityElement
from pharma_layout.model.entities import SiteElement
from pharma_layout.model.enums import Confidence, SiteSlot
from pharma_layout.model.geometry import Point, Polyline, Rect
from pharma_layout.model.units import Units

__all__ = ["SiteBuilder", "SiteStrips", "boundary_polyline"]


#: Clearance kept either side of a planting slot, so a tree never touches the
#: parcel beside it.
_PLANTING_MARGIN: Final = Decimal(4)
#: Below this a tree glyph is a smudge rather than a tree, and the slot is
#: skipped instead of being drawn illegibly.
_MIN_PLANTING: Final = Decimal(12)


@dataclass(frozen=True, slots=True)
class SiteStrips:
    """Both site rows, placed."""

    context: tuple[SiteElement, ...]
    utility: tuple[SiteElement, ...]
    landscaping: tuple[Rect, ...] = ()

    @property
    def all(self) -> tuple[SiteElement, ...]:
        return (*self.context, *self.utility)

    def named(self, name: str) -> SiteElement | None:
        """Look one up by its resolved name, for a route endpoint."""
        return next((e for e in self.all if e.name == name), None)

    def boxes(self) -> tuple[Rect, ...]:
        return tuple(e.rect for e in self.all)


@dataclass(frozen=True, slots=True)
class SiteBuilder:
    """Lays out both site rows across the building's width."""

    context_names: tuple[str, ...]
    utility_names: tuple[str, ...]
    pictograms: tuple[tuple[str, str], ...]
    box_height: Units
    box_gap: Units
    tree_size: Units

    @classmethod
    def from_config(cls, config: ResolvedConfig) -> SiteBuilder:
        return cls(
            context_names=tuple(str(x) for x in config.seq("site.context_strip")),
            utility_names=tuple(str(x) for x in config.seq("site.bottom_utility_row")),
            pictograms=tuple(
                sorted((str(k), str(v)) for k, v in config.mapping("site.pictograms").items())
            ),
            box_height=Units(config.decimal("site.box_height_units")),
            box_gap=Units(config.decimal("site.box_gap_units")),
            tree_size=Units(config.decimal("site.landscaping_size_units")),
        )

    @property
    def strip_height(self) -> Units:
        return self.box_height

    def build(
        self,
        envelope: Rect,
        *,
        above: Units,
        below: Units,
        utilities: Sequence[UtilityElement] = (),
        context: Sequence[SiteContextElement] = (),
    ) -> SiteStrips:
        """Place both rows, evenly spaced across the building's width.

        Both rows come from the caller's resolved elements where it resolved any --
        §8m makes it one element per class the facility's own records require,
        no fewer and no more. The configured `site.bottom_utility_row` remains
        as the fallback for a caller that resolved none, which is what a model
        built before the resolver existed produces.
        """
        top = (
            self._row(
                tuple(c.name for c in context),
                SiteSlot.CONTEXT_STRIP,
                envelope,
                above,
                captions=tuple(c.caption for c in context),
                confidence=Confidence.DERIVED,
            )
            if context
            else self._row(self.context_names, SiteSlot.CONTEXT_STRIP, envelope, above)
        )
        utility = (
            self._row(
                tuple(u.utility_class for u in utilities),
                SiteSlot.UTILITY_ROW,
                envelope,
                below,
                captions=tuple(u.caption for u in utilities),
                confidence=Confidence.DERIVED,
            )
            if utilities
            else self._row(self.utility_names, SiteSlot.UTILITY_ROW, envelope, below)
        )
        return SiteStrips(
            context=top,
            utility=utility,
            landscaping=self._landscaping(top, envelope) + self._landscaping(utility, envelope),
        )

    def _landscaping(self, row: tuple[SiteElement, ...], envelope: Rect) -> tuple[Rect, ...]:
        """A planting slot in each gap the parcels leave, and at both ends.

        §7f asks for landscaping on the site, and a strip of parcels with bare
        paper between them does not read as a site. Placed here rather than in
        the renderer for the same reason every other rectangle is: the renderer
        draws what it is given, and a second thing computing positions is a
        second layout engine.

        The gaps are what the row already leaves, so nothing moves to make room
        and a slot too narrow to plant is simply not planted.
        """
        if not row or self.tree_size.value <= 0:
            return ()
        gaps = [(envelope.x, row[0].rect.x)]
        gaps += [(a.rect.right, b.rect.x) for a, b in pairwise(row)]
        gaps.append((row[-1].rect.right, envelope.right))

        slots: list[Rect] = []
        for left, right in gaps:
            # The slot fits the gap rather than the gap having to fit a fixed
            # slot: the parcels are placed first and are not moved to make room
            # for planting. A gap too narrow to read as a tree is left empty.
            side = min(self.tree_size, (right - left) - Units(_PLANTING_MARGIN))
            if side.value < _MIN_PLANTING:
                continue
            centre = Units((left.value + right.value) / Decimal(2))
            slots.append(
                Rect(
                    centre - side / Decimal(2),
                    row[0].rect.bottom - side - Units(Decimal(4)),
                    side,
                    side,
                )
            )
        return tuple(slots)

    def _row(
        self,
        names: Sequence[str],
        slot: SiteSlot,
        envelope: Rect,
        y: Units,
        *,
        captions: Sequence[str] = (),
        confidence: Confidence = Confidence.ASSUMED,
    ) -> tuple[SiteElement, ...]:
        if not names:
            return ()
        count = len(names)
        spare = envelope.width - self.box_gap * (count - 1)
        width = Units(spare.value / count)
        recipes = dict(self.pictograms)
        return tuple(
            SiteElement(
                slot=slot,
                index=index + 1,
                name=name,
                pictogram_id=recipes.get(name, "tank"),
                # The default sequence is a versioned reference implementation,
                # not something the input stated, so it is tagged ASSUMED. A row
                # resolved from the records is DERIVED, because it was.
                confidence=confidence,
                rect=Rect(envelope.x + (width + self.box_gap) * index, y, width, self.box_height),
                caption=captions[index] if index < len(captions) else "",
            )
            for index, name in enumerate(names)
        )


def boundary_polyline(sheet: Rect, offset: Units) -> Polyline:
    """The property line, routed along the outer margin of the whole sheet.

    Subject to the identical never-cross-a-room rule as the vehicle routes, and
    checked by the same gate against the same geometry kernel -- which is why it
    is built here as a polyline rather than drawn as a rectangle in the
    renderer. A rectangle would be invisible to a segment-intersection test.
    """
    left = sheet.x + offset
    top = sheet.y + offset
    right = sheet.right - offset
    bottom = sheet.bottom - offset
    corners = (
        Point(left, top),
        Point(right, top),
        Point(right, bottom),
        Point(left, bottom),
        Point(left, top),
    )
    return Polyline(corners)
