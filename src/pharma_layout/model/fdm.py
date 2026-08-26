"""The canonical Facility Data Model.

One model per run, built once and threaded through every stage. Both output
files read from it, which is why they cannot disagree on a value -- the
alternative, recomputing per file, is precisely how the prototype ended up with
a governing document and a drawing that stated different room counts.

:meth:`FacilityDataModel.invariants` is a structural self-check, not a quality
gate. Gates ask whether the layout is *good*; invariants ask whether the model
is *coherent* -- unique ids, no dangling references, every room placed exactly
once. A violation is always a defect in this package rather than a problem with
the user's input, which is why it raises ``InvariantError`` and exits 4.
"""

from __future__ import annotations

from collections.abc import Iterable, Mapping
from dataclasses import dataclass, field
from typing import Any

from pharma_layout.digest import digest_of
from pharma_layout.errors import InvariantError
from pharma_layout.model.entities import (
    Building,
    Equipment,
    EquipmentPlacement,
    FlowLeg,
    ProvenanceNote,
    RoleTags,
    Room,
    SheetPlan,
    SiteElement,
    SourceRecord,
    VehicleRoute,
)
from pharma_layout.model.geometry import Polyline, Rect

__all__ = ["FacilityDataModel", "ScaleCounts"]


@dataclass(frozen=True, slots=True)
class ScaleCounts:
    """What this run actually processed, reported by the scale gate."""

    drugs: int
    source_rows: int
    rooms: int
    equipment_items: int
    buildings: int
    sheets: int
    room_rows: int
    corridors: int


@dataclass(frozen=True, slots=True)
class FacilityDataModel:
    """The single source every output reads from."""

    spec_version: str
    #: Which revision of the governing instruction script this run executed
    #: under -- empty when it ran on the extraction committed with the build.
    #: §1f makes the specification version part of every output's identity, and
    #: an artifact that cannot name the document it came from cannot be checked
    #: against that document afterwards.
    instruction_revision: str
    lookup_version: str
    lookup_digest: str
    input_digest: str
    option_selected: str | None
    sharing_policy_id: str
    numbering_scheme: str

    drugs: tuple[str, ...]
    records: tuple[SourceRecord, ...]
    rooms: tuple[Room, ...]
    equipment: tuple[Equipment, ...]
    #: One entry per physical unit, giving §16a's position identity a subject.
    #: Derived rather than approved -- nothing in either input states a plan
    #: coordinate -- so every one is tagged ASSUMED. See `derive/placement.py`.
    #:
    #: Named apart from `placements()`, which answers where a *room* sits on the
    #: sheet. Both are positions and they are positions of different things in
    #: different spaces: a room placement is in drawing units on a sheet, a unit
    #: placement is in metres inside a room, and §16a is a rule about not letting
    #: those two spaces bleed into one another.
    units: tuple[EquipmentPlacement, ...]
    buildings: tuple[Building, ...]
    site: tuple[SiteElement, ...]
    routes: tuple[VehicleRoute, ...]
    flows: tuple[FlowLeg, ...]
    sheets: tuple[SheetPlan, ...]
    roles: RoleTags
    zone_codes: tuple[tuple[str, str], ...]
    assumptions: tuple[ProvenanceNote, ...]
    open_items: tuple[ProvenanceNote, ...]
    counts: ScaleCounts
    site_boundary: Polyline | None = None
    #: Planting slots in the gaps the site parcels leave. Decoration §7f asks
    #: for, placed in layout so the renderer stays a renderer.
    landscaping: tuple[Rect, ...] = ()

    # Index built on demand. Excluded from equality and repr so it can never
    # participate in the field-by-field diff the determinism gate performs.
    _by_id: dict[str, Room] = field(default_factory=dict, compare=False, repr=False, hash=False)

    # ------------------------------------------------------------------ access

    def room(self, room_id: str) -> Room:
        """Look up a room, raising rather than returning None.

        A missing room id anywhere downstream is a broken reference, not a
        condition to branch on.
        """
        if not self._by_id:
            self._by_id.update({r.room_id: r for r in self.rooms})
        try:
            return self._by_id[room_id]
        except KeyError:
            raise InvariantError(
                "E-INV-040",
                f"No room {room_id!r} in the model.",
                context={"room_id": room_id, "room_count": len(self.rooms)},
            ) from None

    def equipment_for(self, room_id: str) -> tuple[Equipment, ...]:
        return tuple(e for e in self.equipment if e.room_id == room_id)

    def placements(self) -> tuple[Any, ...]:
        return tuple(p for b in self.buildings for p in b.placements)

    def placement_of(
        self, room_id: str
    ) -> Any:  # Placement; typed loosely to avoid an import cycle
        for building in self.buildings:
            for placement in building.placements:
                if placement.room_id == room_id:
                    return placement
        raise InvariantError(
            "E-INV-041",
            f"Room {room_id!r} has no placement.",
            context={"room_id": room_id},
        )

    # -------------------------------------------------------------- integrity

    def invariants(self) -> None:
        """Assert the model is internally coherent.

        Run at the end of derive and again at the end of layout, so a stage that
        corrupts a reference is caught at its own boundary rather than surfacing
        as a confusing failure three stages later.
        """
        self._check_unique((r.room_id for r in self.rooms), "room id", "E-INV-042")
        self._check_unique((r.sid for r in self.records), "source record id", "E-INV-043")

        known = {r.room_id for r in self.rooms}
        for item in self.equipment:
            if item.room_id not in known:
                raise InvariantError(
                    "E-INV-044",
                    f"Equipment {item.sid} references unknown room {item.room_id!r}.",
                    context={"sid": item.sid, "room_id": item.room_id},
                )

        for role, room_id in (
            ("material_reception", self.roles.material_reception),
            ("terminus", self.roles.terminus),
            ("internal_dispatch", self.roles.internal_dispatch),
        ):
            if room_id is not None and room_id not in known:
                raise InvariantError(
                    "E-INV-045",
                    f"Role {role} points at unknown room {room_id!r}.",
                    context={"role": role, "room_id": room_id},
                )

        placed = [p.room_id for b in self.buildings for p in b.placements]
        if placed:
            self._check_unique(iter(placed), "placement", "E-INV-046")
            missing = sorted(known - set(placed))
            if missing:
                raise InvariantError(
                    "E-INV-047",
                    f"{len(missing)} room(s) have no placement: {', '.join(missing[:8])}.",
                    context={"missing": len(missing)},
                )

        for leg in self.flows:
            for end in (leg.from_room_id, leg.to_room_id):
                if end not in known:
                    raise InvariantError(
                        "E-INV-048",
                        f"Flow leg {leg.kind.value}#{leg.ordinal} references unknown room {end!r}.",
                        context={"room_id": end},
                    )

    @staticmethod
    def _check_unique(values: Iterable[str], label: str, code: str) -> None:
        seen: set[str] = set()
        for value in values:
            if value in seen:
                raise InvariantError(
                    code,
                    f"Duplicate {label} {value!r}.",
                    context={label.replace(" ", "_"): value},
                )
            seen.add(value)

    # ----------------------------------------------------------------- digest

    def content_digest(self) -> str:
        """Digest of the reader-visible content.

        Covers the values a reviewer would compare, not the whole object graph:
        run timings and cached indexes are excluded by construction because they
        are not part of what the determinism gate compares.
        """
        return digest_of(self.summary(), length=16)

    def summary(self) -> Mapping[str, object]:
        """Compact description for the run report and the digest."""
        return {
            "spec_version": self.spec_version,
            "instruction_revision": self.instruction_revision,
            "lookup_version": self.lookup_version,
            "lookup_digest": self.lookup_digest,
            "input_digest": self.input_digest,
            "option_selected": self.option_selected,
            "sharing_policy": self.sharing_policy_id,
            "numbering_scheme": self.numbering_scheme,
            "drugs": list(self.drugs),
            "counts": {
                "drugs": self.counts.drugs,
                "source_rows": self.counts.source_rows,
                "rooms": self.counts.rooms,
                "equipment_items": self.counts.equipment_items,
                "buildings": self.counts.buildings,
                "sheets": self.counts.sheets,
                "room_rows": self.counts.room_rows,
                "corridors": self.counts.corridors,
            },
            "rooms": [
                {
                    "id": r.room_id,
                    "name": r.name,
                    "zone": r.zone,
                    "zone_class": r.zone_class.label,
                    "kind": r.kind.value,
                    "shared": bool(r.sharing and r.sharing.shared),
                    "confidence": r.confidence.value,
                    "sids": [rec.sid for rec in r.records],
                }
                for r in self.rooms
            ],
            "open_items": len(self.open_items),
        }
