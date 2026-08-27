"""Rooms the facility always has, and the airlocks between the ones it derived.

Three generators, none of which reads an equipment row for its existence:

**Change rooms (§11).** Walk the ordered room sequence and compare each room's
cleanliness scale to the previous room's. Wherever it changes, one change room
is inserted at that exact point. A boundary crossed more than once produces one
change room the first time and is *referenced* by every later crossing -- that
is the spec's de-duplication rule, and it is the difference between five change
rooms and twenty-five.

**Fixed support rooms (§16a, §17a).** Three QC rooms and two utility rooms exist
whatever the matrix contains, generated once per facility and never multiplied
per product. Three further utility rooms exist only where a row's Utility
Requirements text references them -- omitted, never guessed, when unreferenced.

**Internal Dispatch (§10).** A distinct Room_ID from Finished Goods Storage,
sequenced immediately after it. The spec is explicit that this is a two-room
requirement rather than two labels for one room, and the Dispatch gate fails a
facility that has only one.

All of these carry no Source_Record_ID, so they are tagged ASSUMED and the
traceability gate exempts them by kind. A room that is both untraceable *and*
untagged is what the gate exists to catch.
"""

from __future__ import annotations

import re
from collections.abc import Mapping, Sequence
from dataclasses import dataclass

from pharma_layout.config.resolved import ResolvedConfig
from pharma_layout.config.schema import validate_regex
from pharma_layout.derive.attributes import AttributeResolver
from pharma_layout.derive.dimensions import DimensionResolver
from pharma_layout.errors import DeriveError
from pharma_layout.model.entities import Room, RoomKey, SourceRecord
from pharma_layout.model.enums import Confidence, RoomKind, Zone, ZoneClass
from pharma_layout.model.trace import RuleTrace
from pharma_layout.normalize.resolver import VocabularyReport
from pharma_layout.text import slug

__all__ = ["ChangeRoomEngine", "DispatchEngine", "SupportRoomEngine"]


@dataclass(frozen=True, slots=True)
class _Boundary:
    """One cleanliness transition, as the de-duplication rule sees it."""

    lower: ZoneClass
    upper: ZoneClass
    contained: bool
    directed: bool
    #: Only meaningful when ``directed``; the crossing's actual direction.
    ascending: bool

    @property
    def handle(self) -> str:
        arrow = "->" if self.directed and self.ascending else ("<-" if self.directed else "<->")
        tail = "|contained" if self.contained else ""
        return f"{self.lower.name}{arrow}{self.upper.name}{tail}"


@dataclass(frozen=True, slots=True)
class _Builder:
    """The bits every generated room needs and none of them derives."""

    attrs: AttributeResolver
    dims: DimensionResolver

    def room(
        self,
        *,
        name: str,
        zone: Zone,
        zone_class: ZoneClass,
        kind: RoomKind,
        key: RoomKey,
        trace: RuleTrace,
        report: VocabularyReport,
        boundary: tuple[ZoneClass, ZoneClass] | None = None,
        containment: bool = False,
    ) -> Room:
        """Build one room with no equipment behind it."""
        self._check_zone(zone, name)
        sized = self.dims.resolve((), zone, name, subject=key.render(), report=report)
        pressure = self.attrs.pressure_for((), subject=key.render(), report=report)
        return Room(
            room_id="",
            key=key,
            name=name,
            zone=zone,
            zone_class=zone_class,
            background_class=None,
            kind=kind,
            drugs=(),
            sharing=None,
            records=(),
            dims=sized.dims,
            dims_confidence=sized.confidence,
            sizing_method=sized.method,
            pressure=pressure,
            icons=(),
            confidence=Confidence.ASSUMED,
            traces=(trace, sized.trace, pressure.trace),
            lead_process_seq=None,
            containment=containment,
            boundary=boundary,
        )

    def _check_zone(self, zone: Zone, name: str) -> None:
        if zone not in self.attrs.known_zones:
            raise DeriveError(
                "E-DRV-012",
                f"Generated room {name!r} is assigned to zone {zone!r}, which is not in "
                "`zones.sequence`.",
                remediation=f"Add the zone to `zones.sequence`, or correct the room's `zone`. "
                f"Known zones: {', '.join(self.attrs.known_zones)}",
                context={"room": name, "zone": zone},
            )


# --------------------------------------------------------------- change rooms


@dataclass(frozen=True, slots=True)
class ChangeRoomEngine:
    """Inserts personnel transitions wherever the cleanliness scale changes."""

    enabled: bool
    zone: Zone
    directed: bool
    class_from_lower: bool
    split_on_containment: bool
    combined_template: str
    entry_template: str
    exit_template: str
    material_template: str
    builder: _Builder

    @classmethod
    def from_config(
        cls, config: ResolvedConfig, attrs: AttributeResolver, dims: DimensionResolver
    ) -> ChangeRoomEngine:
        return cls(
            enabled=config.flag("change_rooms.enabled"),
            zone=config.text("change_rooms.zone"),
            directed=config.text("change_rooms.boundary_key") == "directed",
            class_from_lower=config.text("change_rooms.class_from") == "lower",
            split_on_containment=config.flag("change_rooms.split_on_containment"),
            combined_template=config.text("change_rooms.name_template"),
            entry_template=config.text("change_rooms.entry_name_template"),
            exit_template=config.text("change_rooms.exit_name_template"),
            material_template=config.text("change_rooms.material_name_template"),
            builder=_Builder(attrs, dims),
        )

    def insert(
        self, ordered: Sequence[Room], *, report: VocabularyReport
    ) -> tuple[tuple[Room, ...], Mapping[str, tuple[str, ...]]]:
        """Return the sequence with change rooms inserted, and what each serves.

        ``serves`` is keyed and valued by :meth:`RoomKey.render`, not by room id:
        numbering happens after this runs, precisely because inserting a room
        shifts every number after it.
        """
        if not self.enabled:
            return tuple(ordered), {}

        out: list[Room] = []
        emitted: dict[str, tuple[str, ...]] = {}
        serves: dict[str, list[str]] = {}
        previous: Room | None = None

        for room in ordered:
            boundary = self._boundary(previous, room)
            if boundary is not None:
                if boundary.handle not in emitted:
                    made = self._rooms_for(boundary, report=report)
                    emitted[boundary.handle] = tuple(r.key.render() for r in made)
                    out.extend(made)
                for handle in emitted[boundary.handle]:
                    crossing = serves.setdefault(handle, [])
                    crossing.extend(
                        r.key.render()
                        for r in (previous, room)
                        if r is not None and r.key.render() not in crossing
                    )
            out.append(room)
            previous = room

        return tuple(out), {k: tuple(v) for k, v in sorted(serves.items())}

    def _boundary(self, previous: Room | None, room: Room) -> _Boundary | None:
        if previous is None or previous.zone_class is room.zone_class:
            return None
        if ZoneClass.UNRESOLVED in (previous.zone_class, room.zone_class):
            # An unresolved classification is not a point on the cleanliness
            # scale, so there is no boundary to gate. The room itself is already
            # reported as unresolved; inventing an airlock here would add a room
            # nobody can justify.
            return None
        ascending = room.zone_class > previous.zone_class
        return _Boundary(
            lower=min(previous.zone_class, room.zone_class),
            upper=max(previous.zone_class, room.zone_class),
            contained=previous.containment or room.containment,
            directed=self.directed,
            ascending=ascending,
        )

    def _rooms_for(self, boundary: _Boundary, *, report: VocabularyReport) -> tuple[Room, ...]:
        pair = (boundary.lower, boundary.upper)
        zone_class = boundary.lower if self.class_from_lower else boundary.upper
        labels = {"lower": boundary.lower.label, "upper": boundary.upper.label}

        # Three cases, and the middle one was missing.
        #
        # A *contained* boundary splits into an entry and an exit airlock, both
        # made here from one boundary record. A *directed* boundary is already
        # two records -- the ascending crossing and the descending one -- and
        # each made itself a room from the combined template, so a facility drew
        # `Change Room (Grade C to Grade A)` twice with nothing on either saying
        # which was the way in. §8d-12 requires the egress chain be "arranged so
        # the egress chain cannot serve as an uncontrolled entry route", and
        # that is a property a reviewer checks on the drawing: two rooms of one
        # name cannot be checked at all.
        #
        # So a directed record takes the template for the direction it runs.
        made: tuple[tuple[str, str], ...]
        if boundary.contained and self.split_on_containment:
            made = ((self.entry_template, "entry"), (self.exit_template, "exit"))
        elif boundary.directed:
            made = (
                ((self.entry_template, "entry"),)
                if boundary.ascending
                else ((self.exit_template, "exit"),)
            )
        else:
            made = ((self.combined_template, "combined"),)
        # §8d-9: "Personnel and materials do not share a transition element by
        # default; material uses a separate validated material-transfer
        # control." One per boundary, beside the personnel transition rather
        # than instead of it -- a facility that generated only change rooms sent
        # every material crossing through a gowning room by omission, which is
        # the combined arrangement §8d permits only where "the input explicitly
        # establishes" it.
        made = (*made, (self.material_template, "material"))
        return tuple(
            self._one(
                template,
                boundary,
                labels=labels,
                pair=pair,
                zone_class=zone_class,
                suffix=suffix,
                report=report,
            )
            for template, suffix in made
        )

    def _one(
        self,
        template: str,
        boundary: _Boundary,
        *,
        labels: Mapping[str, str],
        pair: tuple[ZoneClass, ZoneClass],
        zone_class: ZoneClass,
        suffix: str,
        report: VocabularyReport,
    ) -> Room:
        name = template.format(**labels)
        trace = RuleTrace.of(
            f"change_room.{suffix}",
            name,
            confidence=Confidence.ASSUMED,
            inputs={"boundary": boundary.handle, "classified_as": zone_class.name},
            spec_ref="8d, 11, 12a",
            note="Generated at a cleanliness-scale change in the ordered room sequence. One "
            "room per distinct boundary, referenced by every crossing of it."
            + (
                " Split into entry and exit because one side of the boundary is contained."
                if suffix in ("entry", "exit")
                else ""
            )
            + (
                " A material transfer control rather than a change room: §8d-9 forbids "
                "personnel and materials sharing a transition element unless the input "
                "explicitly establishes a compliant combined arrangement, and none does."
                if suffix == "material"
                else ""
            ),
            matched=False,
        )
        return self.builder.room(
            name=name,
            zone=self.zone,
            zone_class=zone_class,
            kind=RoomKind.AIRLOCK if suffix == "material" else RoomKind.CHANGE,
            # No dedication token. It means "this room is dedicated to one
            # product" -- `G13_SCALE_PERFORMANCE` counts rooms carrying one and
            # asks which sharing criterion decided each -- and the suffix was
            # riding in it as a general disambiguator. That was invisible while
            # `entry`/`exit` appeared only at a contained boundary; the material
            # airlock put a token on four rooms of every facility and the gate
            # reported four dedications no criterion could explain.
            #
            # The name already separates them: a change room, an entry airlock
            # and a material airlock at one boundary are three different names
            # and therefore three different slugs.
            key=RoomKey(slug(name), boundary.handle.casefold()),
            trace=trace,
            report=report,
            boundary=pair,
            containment=boundary.contained,
        )


# -------------------------------------------------------------- support rooms


@dataclass(frozen=True, slots=True)
class _FixedRoom:
    id: str
    name: str
    zone: Zone
    zone_class: ZoneClass
    when: re.Pattern[str] | None


@dataclass(frozen=True, slots=True)
class SupportRoomEngine:
    """Generates the QC and utility rooms the facility always has."""

    qc: tuple[_FixedRoom, ...]
    utility: tuple[_FixedRoom, ...]
    builder: _Builder
    #: When off, the facility-level QC and utility rooms are not generated. The
    #: exterior Utility Yard / ETP / Fire Water parcels live in `site` and are
    #: unaffected; no gate blocks on the absence of these rooms.
    enabled: bool
    #: How many QC laboratories and utility rooms to keep, in pack order. A cap:
    #: the default keeps the whole list, a smaller number takes the first few, and
    #: zero is the same as none of that kind. The utility cap applies after the
    #: conditional rooms have been filtered against the matrix's utilities.
    qc_max: int
    utility_max: int

    @classmethod
    def from_config(
        cls, config: ResolvedConfig, attrs: AttributeResolver, dims: DimensionResolver
    ) -> SupportRoomEngine:
        timeout = config.integer("limits.regex_timeout_ms")

        def read(path: str) -> tuple[_FixedRoom, ...]:
            return tuple(
                _FixedRoom(
                    id=str(raw["id"]),
                    name=str(raw["name"]),
                    zone=str(raw["zone"]),
                    zone_class=ZoneClass[str(raw["zone_class"])],
                    when=(
                        None
                        if "when_utility_matches" not in raw
                        else validate_regex(
                            str(raw["when_utility_matches"]),
                            rule_id=str(raw["id"]),
                            where=path,
                            timeout_ms=timeout,
                        )
                    ),
                )
                for raw in config.rules(path)
            )

        return cls(
            qc=read("support_rooms.qc_fixed"),
            utility=(
                *read("support_rooms.utility_fixed"),
                *read("support_rooms.utility_conditional"),
            ),
            builder=_Builder(attrs, dims),
            enabled=config.flag("support_rooms.enabled"),
            qc_max=config.integer("support_rooms.qc_max"),
            utility_max=config.integer("support_rooms.utility_max"),
        )

    def generate(
        self, records: Sequence[SourceRecord], *, report: VocabularyReport
    ) -> tuple[Room, ...]:
        """QC rooms first, then utilities, which the spec packs last.

        The counts are caps in pack order: the QC list is taken up to ``qc_max``,
        and the utility list -- after its conditional rooms are filtered against
        the matrix -- up to ``utility_max``. Both default to the full list, so
        the caps only ever remove rooms, never invent them.
        """
        if not self.enabled:
            return ()
        utilities = " ; ".join(sorted({u for r in records for u in r.utilities}))
        qc = self.qc[: self.qc_max]
        util = tuple(
            u for u in self.utility if u.when is None or u.when.search(utilities)
        )[: self.utility_max]
        return tuple(
            self._room(spec, kind, report=report)
            for spec, kind in (
                *((q, RoomKind.QC_SUPPORT) for q in qc),
                *((u, RoomKind.UTILITY_SUPPORT) for u in util),
            )
        )

    def _room(self, spec: _FixedRoom, kind: RoomKind, *, report: VocabularyReport) -> Room:
        conditional = spec.when is not None
        trace = RuleTrace.of(
            f"support_room.{spec.id}",
            spec.name,
            confidence=Confidence.ASSUMED,
            inputs={"kind": kind.value},
            spec_ref="17a" if kind is RoomKind.UTILITY_SUPPORT else "16a",
            note=(
                "Generated because a row's Utility Requirements text references it."
                if conditional
                else "Generated once at facility level whatever the matrix contains, never "
                "multiplied per product."
            )
            + " Carries no Source_Record_ID, so it is tagged ASSUMED.",
            matched=False,
        )
        return self.builder.room(
            name=spec.name,
            zone=spec.zone,
            zone_class=spec.zone_class,
            kind=kind,
            key=RoomKey(slug(spec.name), spec.zone_class.name.casefold()),
            trace=trace,
            report=report,
        )


# ----------------------------------------------------------------- dispatch


@dataclass(frozen=True, slots=True)
class DispatchEngine:
    """The §10 Internal Dispatch room, generated unless the matrix has one.

    Generating a second one where a matrix row already names the operation would
    give one function two Room_IDs, which is the mirror image of the defect §10
    guards against.
    """

    enabled: bool
    name: str
    pattern: re.Pattern[str]
    raw_pattern: str
    zone: Zone
    zone_class: ZoneClass
    builder: _Builder

    @classmethod
    def from_config(
        cls, config: ResolvedConfig, attrs: AttributeResolver, dims: DimensionResolver
    ) -> DispatchEngine:
        raw = config.text("dispatch.detect_pattern")
        return cls(
            enabled=config.flag("dispatch.generate_internal"),
            name=config.text("dispatch.internal_name"),
            pattern=validate_regex(
                raw,
                rule_id="dispatch.detect",
                where="dispatch.detect_pattern",
                timeout_ms=config.integer("limits.regex_timeout_ms"),
            ),
            raw_pattern=raw,
            zone=config.text("dispatch.zone"),
            zone_class=ZoneClass[config.text("dispatch.zone_class")],
            builder=_Builder(attrs, dims),
        )

    def existing(self, rooms: Sequence[Room]) -> Room | None:
        """A matrix-derived room already serving as Internal Dispatch."""
        return next((room for room in rooms if self.pattern.search(room.name)), None)

    def generate(self, *, report: VocabularyReport) -> Room:
        trace = RuleTrace.of(
            "dispatch.internal_generated",
            self.name,
            confidence=Confidence.ASSUMED,
            inputs={"detect_pattern": self.raw_pattern},
            spec_ref="10",
            note="No matrix row names an Internal Dispatch operation, and the spec makes the "
            "room a mandatory second Room_ID distinct from Finished Goods Storage. Generated "
            "and tagged ASSUMED; the External Dispatch Court is a site element, not a room.",
            matched=False,
        )
        return self.builder.room(
            name=self.name,
            zone=self.zone,
            zone_class=self.zone_class,
            kind=RoomKind.DISPATCH,
            key=RoomKey(slug(self.name), self.zone_class.name.casefold()),
            trace=trace,
            report=report,
        )
