"""What the Top Site Context Row shows, resolved from the facility's own interfaces.

§8n: for every logistics role tag and every exterior shutter, create a Site
Context Element carrying its role, the room it serves and the building side it
occupies -- then add the structural elements any external interface implies: a
site entry and security control point, and the external circulation road that
reaches it. The resolved set is the row's authoritative content. A resolved
element absent from the row is blocking; an element drawn without a resolved
source is an invented element and equally blocking.

The row was four names from a config list. A facility with one loading interface
and one with three drew the same four boxes, and one of them -- visitor parking
-- was never resolved from anything at all.

**The structural pair is not hardcoding, and the distinction matters.** §1d
forbids a value justifiable only by one project's data; it explicitly permits a
fixed role-keyed rule resolved fresh each run. "Every facility with an external
logistics interface has a way in from the road" is the second kind. The pair is
emitted only where an interface actually resolved, and a facility with none gets
neither.
"""

from __future__ import annotations

from dataclasses import dataclass

from pharma_layout.config.resolved import ResolvedConfig
from pharma_layout.model.entities import RoleTags

__all__ = ["SiteContextElement", "resolve_site_context"]


@dataclass(frozen=True, slots=True)
class SiteContextElement:
    """One resolved site element, and what it exists for."""

    name: str
    #: `entry`, `circulation`, or the shutter purpose that produced it.
    role: str
    #: The room this interface serves, where one does. Empty on the structural
    #: pair, which serve the site rather than a room.
    room_id: str = ""
    #: Which face of the building it sits on. Filled once the shutter that
    #: expresses this interface is placed; empty at resolution time, because
    #: routing has not happened yet.
    elevation: str = ""

    @property
    def caption(self) -> str:
        """The line under the element.

        Says what a reader needs to check the row against the plan: which room
        this interface reaches, and on which side. Empty for the structural
        pair, which have no room to name and would otherwise carry a caption
        saying nothing.
        """
        if not self.room_id:
            return ""
        side = f" | {self.elevation.casefold()} side" if self.elevation else ""
        return f"serves {self.room_id}{side}"


def resolve_site_context(
    roles: RoleTags, config: ResolvedConfig
) -> tuple[SiteContextElement, ...]:
    """One element per resolved logistics interface, plus what they imply.

    Resolved from the role tags rather than from the shutters, which §8n names
    in the same breath -- "every §8c logistics role tag and every §10 exterior
    shutter". The role tags are the interfaces; the shutters are their physical
    expression, and they are attached during routing, which cannot happen until
    the routes have site boxes to start from. The tags carry the same facts and
    are resolved before either.

    The court names come from `site.route_endpoints` because the vehicle routes
    anchor to them by name. A row that renamed a court would silently detach the
    route that leaves it.

    Ordered entry, road, then inbound and outbound -- the order a vehicle meets
    them, and the order two runs over one facility produce.
    """
    endpoints = dict(
        (str(k), str(v)) for k, v in config.mapping("site.route_endpoints").items()
    )
    interfaces = tuple(
        SiteContextElement(name=endpoints[role], role=role, room_id=room)
        for role, room in (
            ("inbound", roles.material_reception),
            ("outbound", roles.internal_dispatch),
        )
        if room and role in endpoints
    )
    if not interfaces:
        return ()

    names = [str(x) for x in config.seq("site.context_structural")]
    structural = tuple(
        SiteContextElement(name=name, role=role)
        for name, role in zip(names, ("entry", "circulation"), strict=False)
    )
    return structural + interfaces
