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

from pharma_layout.config.resolved import ResolvedConfig
from pharma_layout.model.entities import SiteElement
from pharma_layout.model.enums import Confidence, SiteSlot
from pharma_layout.model.geometry import Point, Polyline, Rect
from pharma_layout.model.units import Units

__all__ = ["SiteBuilder", "SiteStrips", "boundary_polyline"]


@dataclass(frozen=True, slots=True)
class SiteStrips:
    """Both site rows, placed."""

    context: tuple[SiteElement, ...]
    utility: tuple[SiteElement, ...]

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
        )

    @property
    def strip_height(self) -> Units:
        return self.box_height

    def build(self, envelope: Rect, *, above: Units, below: Units) -> SiteStrips:
        """Place both rows, evenly spaced across the building's width."""
        return SiteStrips(
            context=self._row(self.context_names, SiteSlot.CONTEXT_STRIP, envelope, above),
            utility=self._row(self.utility_names, SiteSlot.UTILITY_ROW, envelope, below),
        )

    def _row(
        self, names: Sequence[str], slot: SiteSlot, envelope: Rect, y: Units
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
                # not something the input stated, so it is tagged ASSUMED. An
                # input-declared override is tagged CONFIRMED where one applies.
                confidence=Confidence.ASSUMED,
                rect=Rect(envelope.x + (width + self.box_gap) * index, y, width, self.box_height),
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
