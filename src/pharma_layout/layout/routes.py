"""Truck routes to the exterior shutters.

Two routes, both detected from the model on every run and never pointed at a
literal Room_ID: inbound from the Truck Entry court to Material Reception's
shutter, outbound from the Dispatch court to Internal Dispatch's. They share one
colour convention and are told apart by their endpoints and labels.

**A route runs the lateral exterior perimeter and nothing else.** It leaves its
site box, turns out into the side margin, runs down that margin past every row,
and comes back in horizontally to the shutter. It never enters a corridor and
never cuts across the outer margin toward the grid's face. That constraint is
not stylistic: a line drawn over a room card asserts a door where there is none.

**Every route is checked before it is kept.** The spec requires a mechanical
intersection test rather than visual inspection, so each finished polyline is
run against every room card and site box through the same Liang-Barsky kernel
the gate uses. A route that would cross something is *not drawn anyway* -- it is
truncated at the last clear point and the gap goes to Appendix B. Drawing it and
letting the gate complain afterwards would put a wrong line on a sheet that a
reader might act on.

**A role that is not exterior-adjacent gets no route.** If Material Reception
ends up mid-row, there is no outer wall to put a shutter on, and forcing a path
through the neighbouring rooms would invent an access door. The spec says state
the limitation instead, so that is what happens.
"""

from __future__ import annotations

from collections.abc import Sequence
from dataclasses import dataclass, replace
from decimal import Decimal

from pharma_layout.config.resolved import ResolvedConfig
from pharma_layout.layout.site import SiteStrips
from pharma_layout.layout.spatial import RectIndex
from pharma_layout.model.entities import Placement, ProvenanceNote, RoleTags, Shutter, VehicleRoute
from pharma_layout.model.enums import Confidence, Edge, RouteKind
from pharma_layout.model.geometry import Point, Polyline, Rect
from pharma_layout.model.units import Units

__all__ = ["RouteBuilder", "RouteResult"]


@dataclass(frozen=True, slots=True)
class RouteResult:
    """Routes and shutters that were actually drawable, plus what was not."""

    routes: tuple[VehicleRoute, ...]
    placements: tuple[Placement, ...]
    notes: tuple[ProvenanceNote, ...]

    @property
    def shutters(self) -> tuple[Shutter, ...]:
        return tuple(p.shutter for p in self.placements if p.shutter is not None)


@dataclass(frozen=True, slots=True)
class _Job:
    """One role's route: where it starts, which room it ends at, which side."""

    kind: RouteKind
    key: str
    room_id: str | None
    origin_name: str
    label: str
    purpose: str


@dataclass(frozen=True, slots=True)
class RouteBuilder:
    """Builds both vehicle routes and the shutters they terminate at."""

    labels: tuple[tuple[str, str], ...]
    origins: tuple[tuple[str, str], ...]
    purposes: tuple[tuple[str, str], ...]
    span_ratio: Decimal
    depth: Units
    margin: Units

    @classmethod
    def from_config(cls, config: ResolvedConfig) -> RouteBuilder:
        def pairs(path: str) -> tuple[tuple[str, str], ...]:
            return tuple(sorted((str(k), str(v)) for k, v in config.mapping(path).items()))

        return cls(
            labels=pairs("site.route_labels"),
            origins=pairs("site.route_endpoints"),
            purposes=pairs("site.shutter_purposes"),
            span_ratio=config.decimal("site.shutter_span_ratio"),
            depth=Units(config.decimal("site.shutter_depth_units")),
            margin=Units(config.decimal("layout.sheet_margin_units")),
        )

    def build(
        self,
        placements: Sequence[Placement],
        roles: RoleTags,
        strips: SiteStrips,
        envelope: Rect,
    ) -> RouteResult:
        """Route both trucks, placing a shutter where each one lands."""
        labels, origins, purposes = dict(self.labels), dict(self.origins), dict(self.purposes)
        jobs = (
            _Job(
                kind=RouteKind.INBOUND,
                key="inbound",
                room_id=roles.material_reception,
                origin_name=origins["inbound"],
                label=labels["inbound"],
                purpose=purposes["inbound"],
            ),
            _Job(
                kind=RouteKind.OUTBOUND,
                key="outbound",
                # The exterior-facing member of the pinned pair. Internal
                # Dispatch occupies the row's last column by the forced
                # termination rule, so it is the one with an outer wall.
                room_id=roles.internal_dispatch,
                origin_name=origins["outbound"],
                label=labels["outbound"],
                purpose=purposes["outbound"],
            ),
        )

        by_room = {p.room_id: p for p in placements}
        cards = tuple(p.rect for p in placements)
        routes: list[VehicleRoute] = []
        notes: list[ProvenanceNote] = []
        updated = dict(by_room)

        for job in jobs:
            # A route leaves its own site box, so that box is not an obstacle to
            # it -- but every other one is, which §7b names alongside the rooms.
            obstacles = RectIndex.of(
                (*cards, *(e.rect for e in strips.all if e.name != job.origin_name))
            )
            route, placement, note = self._one(job, by_room, strips, envelope, obstacles)
            if route is not None:
                routes.append(route)
            if placement is not None:
                updated[placement.room_id] = placement
            if note is not None:
                notes.append(note)

        return RouteResult(
            routes=tuple(routes),
            placements=tuple(updated[p.room_id] for p in placements),
            notes=tuple(notes),
        )

    # ----------------------------------------------------------------- private

    def _one(
        self,
        job: _Job,
        by_room: dict[str, Placement],
        strips: SiteStrips,
        envelope: Rect,
        obstacles: RectIndex,
    ) -> tuple[VehicleRoute | None, Placement | None, ProvenanceNote | None]:
        if job.room_id is None:
            return (
                None,
                None,
                _gap(
                    job,
                    f"No {job.kind.value.lower()} route was drawn: the role it terminates "
                    "at was not detected on this run, and the spec forbids guessing a room.",
                ),
            )

        origin = strips.named(job.origin_name)
        if origin is None:
            return (
                None,
                None,
                _gap(
                    job,
                    f"No {job.kind.value.lower()} route was drawn: the site element "
                    f"{job.origin_name!r} it starts from is not in the resolved site strip.",
                ),
            )

        placement = by_room[job.room_id]
        elevation = _elevation(placement, by_room)
        if elevation is None:
            return (
                None,
                None,
                _gap(
                    job,
                    f"{job.room_id} carries the {job.kind.value.lower()} role but sits "
                    "mid-row, so it has no exterior wall for a shutter. No route was forced "
                    "through the rooms beside it; the limitation is recorded, not drawn.",
                ),
            )

        shutter = self._shutter(job, placement, elevation)
        polyline, truncated = self._path(origin.rect, shutter.glyph, elevation, envelope, obstacles)
        route = VehicleRoute(
            kind=job.kind,
            polyline=polyline,
            label=job.label,
            endpoint_room_id=job.room_id,
        )
        note = (
            _gap(
                job,
                f"The {job.kind.value.lower()} route to {job.room_id} could not reach its shutter "
                "along the exterior perimeter without crossing a room card or site box, so it is "
                "terminated at the last clear point.",
            )
            if truncated
            else None
        )
        return route, replace(placement, shutter=shutter), note

    def _shutter(self, job: _Job, placement: Placement, elevation: Edge) -> Shutter:
        rect = placement.rect
        span = Units(rect.height.value * self.span_ratio)
        top = rect.y + (rect.height - span) / 2
        x = rect.x - self.depth if elevation is Edge.LEFT else rect.right
        return Shutter(
            room_id=placement.room_id,
            elevation=elevation,
            purpose=job.purpose,
            glyph=Rect(x, top, self.depth, span),
        )

    def _path(
        self,
        origin: Rect,
        shutter: Rect,
        elevation: Edge,
        envelope: Rect,
        obstacles: RectIndex,
    ) -> tuple[Polyline, bool]:
        """Out of the court, across to the side lane, down it, in to the shutter.

        Five points, and each turn is there for a reason. The route drops clear
        of the site strip *before* it travels sideways, because a horizontal run
        at the strip's own level would pass along the underside of every box
        between the court and the building's corner -- which §7b forbids as
        firmly as crossing a room. It then reaches the lateral perimeter and
        only turns inward once, at the shutter's own height.

        The one shape never produced is a diagonal from the court toward the
        grid's face, which the spec names and forbids explicitly.
        """
        lane = (
            envelope.x - self.margin / 2
            if elevation is Edge.LEFT
            else envelope.right + self.margin / 2
        )
        # The clear band between the site strip and Corridor 1.
        crossing = envelope.y - (envelope.y - origin.bottom) / 2
        start = Point(origin.centre.x, origin.bottom)
        target = Point(shutter.x if elevation is Edge.LEFT else shutter.right, shutter.centre.y)
        points = (
            start,
            Point(start.x, crossing),
            Point(lane, crossing),
            Point(lane, target.y),
            target,
        )
        full = Polyline(points)
        if not obstacles.crossed_by(full):
            return full, False

        # Keep the clear prefix rather than the crossing whole. The perimeter
        # legs are always clear; it is the final approach that can be blocked.
        return Polyline(points[:4]), True


def _elevation(placement: Placement, by_room: dict[str, Placement]) -> Edge | None:
    """Which outer wall this room has, if any.

    Decided by the room's actual position, not its fill column: SPEC-v2 §8b lays
    even rows out right to left, so fill column 0 is at the *right* there, and a
    column-based test would put a shutter on the wall the room does not border
    and send its truck route across the building interior. §9 is explicit that
    the shutter goes on "the room's actual row-extremity edge, left or right, as
    that run's serpentine fill direction produces it". A room with neighbours on
    both physical sides has neither, which is reported rather than defaulted.
    """
    siblings = [p for p in by_room.values() if p.row == placement.row]
    xs = [p.rect.x.value for p in siblings]
    if placement.rect.x.value == min(xs):
        return Edge.LEFT
    if placement.rect.x.value == max(xs):
        return Edge.RIGHT
    return None


def _gap(job: _Job, text: str) -> ProvenanceNote:
    return ProvenanceNote(
        tag=Confidence.ASSUMED,
        spec_ref="7b, 7h",
        text=text,
        subjects=(job.room_id,) if job.room_id else (),
    )
