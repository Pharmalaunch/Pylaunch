"""Which rooms the vehicle routes and the finished-goods chain connect to.

Detected from operation and stage text on every run. The spec is emphatic that
these are never a literal Room_ID: ids come from packed coordinates and move the
moment the room set changes, so a hardcoded endpoint would silently point at the
wrong room. It is equally emphatic that an undetected role is not to be guessed
-- the inbound truck route has to terminate somewhere real, and picking the
nearest plausible room would put a shutter on a wall that has no dock behind it.

So a missing role is a refusal, not a fallback. The error names the config key
whose pattern would find it, which is the one edit that resolves it.

Where several rooms match, the tie-break follows the direction of the flow:
material reception is the *earliest* matching room by process sequence, and the
finished-goods terminus the *latest*. A facility with both a raw-material
receipt bay and a component receipt bay has two matches for reception, and the
truck route belongs at the first step of the chain.
"""

from __future__ import annotations

import re
from collections.abc import Sequence
from dataclasses import dataclass

from pharma_layout.config.resolved import ResolvedConfig
from pharma_layout.config.schema import validate_regex
from pharma_layout.errors import DeriveError
from pharma_layout.model.entities import Room

__all__ = ["RoleDetector", "RoleMatch"]

_NO_SEQUENCE = 10**9

#: Room names listed in the error before it switches to a count. Enough to spot
#: the one that should have matched, few enough to read in a terminal.
_MAX_LISTED = 20


@dataclass(frozen=True, slots=True)
class RoleMatch:
    """The two rooms the routes attach to, before numbering."""

    material_reception: Room
    terminus: Room


@dataclass(frozen=True, slots=True)
class RoleDetector:
    """Finds the §7b reception room and the §10 finished-goods terminus."""

    reception: re.Pattern[str]
    terminus: re.Pattern[str]

    @classmethod
    def from_config(cls, config: ResolvedConfig) -> RoleDetector:
        timeout = config.integer("limits.regex_timeout_ms")
        return cls(
            reception=validate_regex(
                config.text("vocab.role_patterns.material_reception"),
                rule_id="role.material_reception",
                where="vocab.role_patterns.material_reception",
                timeout_ms=timeout,
            ),
            terminus=validate_regex(
                config.text("vocab.role_patterns.finished_goods_terminus"),
                rule_id="role.finished_goods_terminus",
                where="vocab.role_patterns.finished_goods_terminus",
                timeout_ms=timeout,
            ),
        )

    def detect(self, rooms: Sequence[Room]) -> RoleMatch:
        return RoleMatch(
            material_reception=self._one(
                rooms,
                self.reception,
                earliest=True,
                role="Material Reception",
                key="vocab.role_patterns.material_reception",
                code="E-DRV-002",
                why="The inbound truck route runs to this room's exterior wall and terminates at "
                "its shutter, so there is nowhere to draw it from.",
            ),
            terminus=self._one(
                rooms,
                self.terminus,
                earliest=False,
                role="Finished Goods Storage terminus",
                key="vocab.role_patterns.finished_goods_terminus",
                code="E-DRV-003",
                why="Internal Dispatch is pinned immediately adjacent to this room and the "
                "outbound truck route terminates at its shutter.",
            ),
        )

    def _one(
        self,
        rooms: Sequence[Room],
        pattern: re.Pattern[str],
        *,
        earliest: bool,
        role: str,
        key: str,
        code: str,
        why: str,
    ) -> Room:
        matches = [room for room in rooms if pattern.search(_haystack(room))]
        if not matches:
            names = sorted({room.name for room in rooms})
            shown = "\n    ".join(names[:_MAX_LISTED])
            overflow = len(names) - _MAX_LISTED
            more = f"\n    (+{overflow} more)" if overflow > 0 else ""
            raise DeriveError(
                code,
                f"No room matches the {role} pattern.",
                remediation=f"{why} Extend `{key}` to match one of the derived rooms:\n    "
                f"{shown}{more}",
                context={"role": role, "config_key": key, "rooms": len(rooms)},
            )
        return sorted(matches, key=lambda r: _order(r, earliest=earliest))[0]


def _haystack(room: Room) -> str:
    """The text a role pattern is matched against.

    The room name, its stage text, and **the operations it performs**. §8c is
    explicit that a role comes from "input semantics rather than from literal
    room names", and until §8b the room name *was* an operation sentence, so
    matching the name happened to match the semantics. Once a room was named for
    its function the two came apart, and every configured pattern -- `receipt
    and identity verification`, `quarantine storage of incoming` -- stopped
    matching a facility that still had exactly one goods receipt.

    So the operations are searched directly. They are what the input said; the
    name is now a summary of them.
    """
    stages = sorted({record.stage for record in room.records if record.stage})
    operations = sorted({record.operation for record in room.records if record.operation})
    return " ; ".join((room.name, *stages, *operations))


def _order(room: Room, *, earliest: bool) -> tuple[object, ...]:
    sequence = room.lead_process_seq if room.lead_process_seq is not None else _NO_SEQUENCE
    return ((sequence if earliest else -sequence), room.key.render())
