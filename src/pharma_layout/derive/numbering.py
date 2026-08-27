"""Room numbering.

The spec computes Room_ID from the final packed row and column coordinates,
never from the pre-pack candidate order. This module owns the *template* half of
that -- turning an ordinal into ``R-07`` or ``B1-WH-014`` -- and is called twice:
once at the end of derive so every room has an id the registers can cite, and
again by layout once the packing is known.

Assigning here and reassigning there is deliberate. A model whose rooms have no
id is one where every intermediate structure has to carry a second handle, and
the ids the layout stage produces differ only in *order*, never in form. The
determinism gate compares final models, so an intermediate that was renumbered
is invisible to it.

Templates come from config, which means a template can be malformed. Both are
exercised against a sample substitution at load, and any field that reaches
through an attribute or an index is refused: ``{n.__class__}`` is a format
string, but it is not a room number.
"""

from __future__ import annotations

import re
import string
from collections.abc import Mapping, Sequence
from dataclasses import dataclass, replace

from pharma_layout.config.resolved import ResolvedConfig
from pharma_layout.errors import ConfigError
from pharma_layout.model.entities import Room
from pharma_layout.model.enums import RoomKind

__all__ = ["Numbering"]

_SAMPLE: Mapping[str, object] = {"n": 1, "building": "B1", "zone_code": "WH"}

#: The kinds §8d calls transition elements, numbered apart from rooms.
_TRANSITION_KINDS = frozenset({RoomKind.CHANGE, RoomKind.AIRLOCK})


@dataclass(frozen=True, slots=True)
class Numbering:
    """Turns a position in the room sequence into a Room_ID."""

    scheme: str
    flat_template: str
    transition_template: str
    composite_template: str
    flat_max_rooms: int
    zone_codes: tuple[tuple[str, str], ...]

    @classmethod
    def from_config(cls, config: ResolvedConfig) -> Numbering:
        flat = _validated(config, "numbering.flat_template")
        transition = _validated(config, "numbering.transition_template")
        composite = _validated(config, "numbering.composite_template")
        return cls(
            scheme=config.text("numbering.scheme"),
            flat_template=flat,
            transition_template=transition,
            composite_template=composite,
            flat_max_rooms=config.integer("layout.flat_id_threshold"),
            zone_codes=tuple(
                sorted((str(k), str(v)) for k, v in config.mapping("zones.codes").items())
            ),
        )

    def resolved_scheme(self, *, buildings: int, rooms: int) -> str:
        """``auto`` follows §9's threshold rule.

        Flat ids for exactly one building with no more than ``flat_id_threshold``
        rooms; composite otherwise. That threshold is seventy-five and is *not*
        the sixty-room sheet-splitting trigger of §18a -- two different constants
        that a single "when it gets big" number would silently conflate, giving
        composite ids to a facility that only needed a second sheet.
        """
        if self.scheme != "auto":
            return self.scheme
        return "flat" if buildings == 1 and rooms <= self.flat_max_rooms else "composite"

    def apply(self, rooms: Sequence[Room], *, buildings: int = 1) -> tuple[Room, ...]:
        """Number rooms in the order given, which is the packing order.

        **Transitions take their own sequence.** A change room or material
        airlock is a control rather than a space to work in, and one numbered
        `R-04` in a register cannot be read for whether every boundary has one.
        §8d treats them as their own class throughout -- their own adjacency
        proofs, their own sizing rule under §8e-1, their own persisted interlock
        status -- and the identifier is where that starts.

        The two sequences are independent, so inserting a room never renumbers
        a transition and inserting a transition never renumbers a room.
        """
        scheme = self.resolved_scheme(buildings=buildings, rooms=len(rooms))
        codes = dict(self.zone_codes)
        crossing = 0
        per_zone: dict[str, int] = {}
        ordinary = 0
        out: list[Room] = []
        for room in rooms:
            if room.kind in _TRANSITION_KINDS:
                crossing += 1
                out.append(replace(room, room_id=self.transition_template.format(n=crossing)))
                continue
            if scheme == "flat":
                ordinary += 1
                out.append(replace(room, room_id=self.flat_template.format(n=ordinary)))
                continue
            per_zone[room.zone] = per_zone.get(room.zone, 0) + 1
            out.append(
                replace(
                    room,
                    room_id=self.composite_template.format(
                        n=per_zone[room.zone],
                        building="B1",
                        zone_code=codes.get(room.zone, "XX"),
                    ),
                )
            )
        return tuple(out)


def _validated(config: ResolvedConfig, path: str) -> str:
    """Reject a template that reaches past the fields it is given."""
    template = config.text(path)
    for _, field, _, _ in string.Formatter().parse(template):
        if field is None:
            continue
        if not re.fullmatch(r"[a-z_]+", field):
            raise ConfigError(
                "E-CFG-030",
                f"Template `{path}` uses the field {field!r}.",
                remediation="A room-number template may substitute n, building and zone_code "
                "only. Attribute access and indexing are refused because a format string can "
                "reach arbitrary object state.",
                context={"path": path, "field": field},
            )
        if field not in _SAMPLE:
            raise ConfigError(
                "E-CFG-030",
                f"Template `{path}` substitutes {field!r}, which is not supplied.",
                remediation=f"Available fields: {', '.join(sorted(_SAMPLE))}.",
                context={"path": path, "field": field},
            )
    try:
        template.format(**_SAMPLE)
    except (ValueError, KeyError, IndexError) as exc:
        raise ConfigError(
            "E-CFG-030",
            f"Template `{path}` is malformed: {exc}.",
            remediation='Use a str.format template such as "R-{n:02d}".',
            context={"path": path, "template": template},
        ) from exc
    return template
