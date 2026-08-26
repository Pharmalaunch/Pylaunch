"""Candidate rooms: the mechanical derivation from matrix rows.

Rooms are never authored. Every one comes out of the same fixed procedure,
applied identically whether the input has two products or two hundred:

1. Group every row across every product by its **derivation key** -- the
   normalised Manufacturing Operation plus the normalised Cleanroom Grade text.
2. Classify each group from its grade text, cross-checked against HVAC.
3. Where a group draws rows from more than one product, ask the sharing policy
   whether it stays one room or splits into one per non-shareable product.
4. Resolve the functional zone, pressure regime, watermark icons and the
   three-component room dimensions.
5. Order the result by ascending zone position, then by the lowest process
   sequence among a room's constituent rows, then by name.

Three details are load-bearing.

**The room name is the operation text of the lowest-sequence constituent row,
reproduced verbatim.** Not the group key, which is casefolded, and not an
abbreviation. The card renders this string and the register prints the same one.

**Grouping is by grade *text*, not by resolved class.** That is what the spec
says, and it matters: ``Grade C/D (support area)`` and ``Grade C/D (infeed)
cascading to Grade A (discharge)`` resolve to different classes and must not
merge, which a class-keyed grouping would achieve only by accident. The cost is
that two rows sharing a grade string but carrying different HVAC text can
resolve differently within one group; that is a genuine contradiction about one
room, recorded as a CONFLICT rather than settled by whichever row was read
first.

**Rooms leave here with an empty ``room_id``.** Numbering is assigned by the
facility assembler once change rooms and support rooms have been inserted,
because inserting a room shifts every number after it. Nothing between here and
there may read the field.
"""

from __future__ import annotations

import re
from collections.abc import Mapping, Sequence
from dataclasses import dataclass

from pharma_layout.config.resolved import ResolvedConfig
from pharma_layout.config.schema import validate_regex
from pharma_layout.derive.attributes import AttributeResolver
from pharma_layout.derive.dimensions import DimensionResolver
from pharma_layout.derive.sharing import DrugFacts, SharingPolicy
from pharma_layout.errors import LimitExceeded
from pharma_layout.model.entities import (
    DEDICATION_SEPARATOR,
    Equipment,
    Room,
    RoomKey,
    SharingDecision,
    SourceRecord,
)
from pharma_layout.model.enums import Confidence, PressureRegime, RoomKind, ZoneClass
from pharma_layout.model.sortkeys import CANDIDATE_ORDER
from pharma_layout.model.trace import RuleTrace, merge_confidence
from pharma_layout.normalize.grades import GradeResolver
from pharma_layout.normalize.resolver import VocabularyReport
from pharma_layout.text import norm, slug

__all__ = [
    "ContainmentDetector",
    "RoomDeriver",
    "SynonymTable",
    "equipment_for",
    "synonym_merges",
]


@dataclass(frozen=True, slots=True)
class SynonymTable:
    """Declared-equivalent operations, merged into one candidate room.

    Off by default and never silent. Two operation strings naming one activity
    -- ``Container Closure Integrity Testing (CCIT)`` and ``Quality/Defect
    Inspection (Container Closure Integrity Check)`` -- correctly derive two
    rooms under the spec's mechanical key. Merging them is a facility decision
    about how the line is actually run, not a text-normalisation detail, so it
    is opt-in and every merge is reported with both source strings.
    """

    enabled: bool
    canonical_by_alias: tuple[tuple[str, tuple[str, str]], ...]

    @classmethod
    def from_config(cls, config: ResolvedConfig) -> SynonymTable:
        pairs: list[tuple[str, tuple[str, str]]] = []
        for group in config.rules("operation_synonyms.groups"):
            canonical, gid = str(group["canonical"]), str(group["id"])
            pairs.append((slug(canonical), (canonical, gid)))
            pairs.extend((slug(alias), (canonical, gid)) for alias in group["aliases"])
        return cls(
            enabled=config.flag("operation_synonyms.enabled"),
            canonical_by_alias=tuple(sorted(pairs)),
        )

    def resolve(self, operation: str) -> tuple[str, str | None]:
        """Return the operation to key on, and the group it belongs to.

        The group id comes back even for the canonical string itself. Whether a
        merge actually *happened* is a property of the finished bucket, not of
        one row -- a bucket holding only canonical rows merged nothing, and
        reporting it would put a phantom entry in Appendix B.
        """
        if not self.enabled:
            return operation, None
        hit = dict(self.canonical_by_alias).get(slug(operation))
        return (operation, None) if hit is None else hit


@dataclass(frozen=True, slots=True)
class ContainmentDetector:
    """Whether a room is contained, which is orthogonal to its grade.

    A room can be Grade C *and* contained. Containment is what makes a
    cleanliness boundary generate separate entry and exit airlocks instead of
    one combined change room, so reading it from the text rather than assuming
    it absent changes the room count.
    """

    negative_pressure_implies: bool
    patterns: tuple[tuple[str, re.Pattern[str]], ...]

    @classmethod
    def from_config(cls, config: ResolvedConfig) -> ContainmentDetector:
        timeout = config.integer("limits.regex_timeout_ms")
        return cls(
            negative_pressure_implies=config.flag("vocab.containment.negative_pressure_implies"),
            patterns=tuple(
                (
                    str(rule["id"]),
                    validate_regex(
                        str(rule["pattern"]),
                        rule_id=str(rule["id"]),
                        where="vocab.containment.text_patterns",
                        timeout_ms=timeout,
                    ),
                )
                for rule in config.rules("vocab.containment.text_patterns")
            ),
        )

    def detect(
        self, records: Sequence[SourceRecord], regime: PressureRegime | None
    ) -> tuple[bool, str | None]:
        """Whether the room is contained, and the rule that decided it."""
        if self.negative_pressure_implies and regime is PressureRegime.NEGATIVE:
            return True, "containment.negative_pressure"
        for record in sorted(records, key=lambda r: r.sid):
            haystack = " ".join(
                part
                for part in (
                    record.operation,
                    record.stage,
                    record.cleanroom_grade_raw,
                    record.hvac_classification_raw,
                )
                if part
            )
            hit = next((rid for rid, pat in self.patterns if pat.search(haystack)), None)
            if hit is not None:
                return True, f"containment.{hit}"
        return False, None


@dataclass(frozen=True, slots=True)
class _Group:
    """One derivation key and every row that carries it.

    Two keys, deliberately. ``bucket`` is slug-based, so punctuation and casing
    cannot split one operation into two rooms. ``operation`` and ``grade`` keep
    the readable casefolded text, because that pair is what the explain output
    prints -- a room id is generated from packed coordinates and shifts whenever
    the room set changes, so it is no way to name a room to a reader.
    """

    bucket: tuple[str, str]
    operation: str
    grade: str
    name: str
    records: tuple[SourceRecord, ...]
    synonym_id: str | None
    #: The distinct operation strings folded into this room. More than one only
    #: where a synonym group merged them, and both are named in the appendix.
    merged_from: tuple[str, ...]


@dataclass(frozen=True, slots=True)
class _Classification:
    zone_class: ZoneClass
    background: ZoneClass | None
    confidence: Confidence
    traces: tuple[RuleTrace, ...]


@dataclass(frozen=True, slots=True)
class RoomDeriver:
    """Turns normalised records into ordered candidate rooms."""

    attrs: AttributeResolver
    dims: DimensionResolver
    grades: GradeResolver
    policy: SharingPolicy
    containment: ContainmentDetector
    synonyms: SynonymTable
    max_items_per_room: int

    @classmethod
    def from_config(cls, config: ResolvedConfig) -> RoomDeriver:
        return cls(
            attrs=AttributeResolver.from_config(config),
            dims=DimensionResolver.from_config(config),
            grades=GradeResolver.from_config(config),
            policy=SharingPolicy.from_config(config),
            containment=ContainmentDetector.from_config(config),
            synonyms=SynonymTable.from_config(config),
            max_items_per_room=config.integer("limits.max_equipment_items_per_room"),
        )

    # ------------------------------------------------------------------ public

    def candidates(
        self, records: Sequence[SourceRecord], *, report: VocabularyReport
    ) -> tuple[Room, ...]:
        """Derive every matrix-linked room, in candidate order."""
        rooms = [
            room for group in self._grouped(records) for room in self._rooms_for(group, report)
        ]
        return tuple(sorted(rooms, key=CANDIDATE_ORDER(self.attrs.zone_position)))

    # ----------------------------------------------------------------- private

    def _grouped(self, records: Sequence[SourceRecord]) -> tuple[_Group, ...]:
        """Bucket rows by derivation key.

        The bucket dictionary is local and never leaves this method; the result
        is sorted before it is returned, so insertion order cannot reach an
        output.
        """
        buckets: dict[tuple[str, str], list[SourceRecord]] = {}
        resolved: dict[tuple[str, str], tuple[str, str | None]] = {}
        originals: dict[tuple[str, str], set[str]] = {}
        for record in sorted(records, key=lambda r: r.sid):
            operation, group_id = self.synonyms.resolve(record.operation)
            key = (slug(operation), slug(record.cleanroom_grade_raw))
            buckets.setdefault(key, []).append(record)
            resolved.setdefault(key, (operation, group_id))
            originals.setdefault(key, set()).add(record.operation)

        groups: list[_Group] = []
        for key in sorted(buckets):
            rows = tuple(sorted(buckets[key], key=lambda r: (r.process_seq, r.sid)))
            canonical, group_id = resolved[key]
            sources = tuple(sorted(originals[key]))
            # A group id alone does not mean a merge occurred: a bucket holding
            # only the canonical string merged nothing.
            merged = group_id if len(sources) > 1 else None
            # The name is the operation text of the lowest-sequence row,
            # verbatim -- unless a merge occurred, in which case the canonical
            # string is what every member now means.
            groups.append(
                _Group(
                    bucket=key,
                    operation=norm(canonical).casefold(),
                    grade=norm(rows[0].cleanroom_grade_raw).casefold(),
                    name=canonical if merged is not None else rows[0].operation,
                    records=rows,
                    synonym_id=merged,
                    merged_from=sources,
                )
            )
        return tuple(groups)

    def _rooms_for(self, group: _Group, report: VocabularyReport) -> tuple[Room, ...]:
        classification = self._classify(group, report)

        by_drug: dict[str, list[SourceRecord]] = {}
        for record in group.records:
            by_drug.setdefault(record.drug, []).append(record)
        facts = tuple(DrugFacts.of(drug, by_drug[drug]) for drug in sorted(by_drug))

        if len(facts) == 1:
            # A single-product room needs no sharing decision: there is nobody
            # to share with. An affirmative decision here would put a
            # meaningless row in the Sharing Decision register.
            return (
                self._build(group, classification, facts, decision=None, token="", report=report),
            )

        matrix = self.policy.evaluate(facts, classification.zone_class)
        decision = self.policy.decide(facts, classification.zone_class, matrix)
        cover = self.policy.groups(facts, classification.zone_class, matrix)
        if len(cover) == 1:
            return (
                self._build(
                    group, classification, facts, decision=decision, token="", report=report
                ),
            )

        by_name = {f.drug: f for f in facts}
        return tuple(
            self._build(
                group,
                classification,
                tuple(by_name[d] for d in members),
                decision=decision,
                token=DEDICATION_SEPARATOR.join(members),
                report=report,
            )
            for members in cover
        )

    def _classify(self, group: _Group, report: VocabularyReport) -> _Classification:
        """Resolve the group's cleanliness class from its constituent rows.

        Every row in a group carries the same grade string by construction, but
        not necessarily the same HVAC text, so the oracle can reach different
        answers within one group. The lowest-sequence row governs, and any
        disagreeing row makes the room a CONFLICT -- quarantined and reported,
        never settled by read order.
        """
        resolutions = tuple(
            (
                record.sid,
                self.grades.resolve(
                    record.cleanroom_grade_raw,
                    record.hvac_classification_raw,
                    subject=group.name,
                    report=report,
                ),
            )
            for record in group.records
        )
        governing = resolutions[0][1]
        divergent = sorted(
            {sid for sid, r in resolutions if r.zone_class is not governing.zone_class}
        )
        if not divergent:
            return _Classification(
                governing.zone_class, governing.background, governing.confidence, governing.traces
            )

        conflict = RuleTrace.of(
            "grade.group_disagreement",
            " vs ".join(sorted({r.zone_class.label for _, r in resolutions})),
            confidence=Confidence.CONFLICT,
            inputs={
                "grade": group.grade,
                "rows": ", ".join(divergent),
                "governing": governing.zone_class.name,
            },
            spec_ref="12a, 21",
            note="Rows sharing this room's derivation key resolve to different classifications, "
            "because their HVAC text differs. The room is quarantined rather than classified "
            "by read order.",
            matched=False,
        )
        return _Classification(
            governing.zone_class,
            governing.background,
            Confidence.CONFLICT,
            (*governing.traces, conflict),
        )

    def _build(
        self,
        group: _Group,
        classification: _Classification,
        facts: Sequence[DrugFacts],
        *,
        decision: SharingDecision | None,
        token: str,
        report: VocabularyReport,
    ) -> Room:
        records = tuple(sorted((r for f in facts for r in f.records), key=lambda r: r.sid))
        if len(records) > self.max_items_per_room:
            raise LimitExceeded(
                "E-LIM-004",
                f"Room {group.name!r} would hold {len(records)} equipment items.",
                limit_key="limits.max_equipment_items_per_room",
                limit=self.max_items_per_room,
                observed=len(records),
                context={"room": group.name},
            )

        key = RoomKey(group.operation, group.grade, token)
        subject = key.render()
        lead = min(records, key=lambda r: (r.process_seq, r.sid))

        zone = self.attrs.zone_for(
            group.name, lead.stage, classification.zone_class, subject=subject, report=report
        )
        pressure = self.attrs.pressure_for(records, subject=subject, report=report)
        icons = self.attrs.icons_for(records, subject=subject, report=report)
        sized = self.dims.resolve(records, zone.zone, group.name, subject=subject, report=report)
        contained, containment_rule = self.containment.detect(records, pressure.regime)

        traces = [*classification.traces, zone.trace, pressure.trace, sized.trace]
        if group.synonym_id is not None:
            traces.append(
                RuleTrace.of(
                    f"synonym.{group.synonym_id}",
                    group.name,
                    confidence=Confidence.DERIVED,
                    inputs={
                        "merged_from": " | ".join(group.merged_from),
                        "rows": ", ".join(r.sid for r in records),
                    },
                    spec_ref="8h, 12a",
                    note="Declared-equivalent operations merged into one room by the synonym "
                    "table. Merging two rooms is a facility decision rather than a text "
                    "normalisation, so every source string is named here and in Appendix B.",
                )
            )
        if containment_rule is not None:
            traces.append(
                RuleTrace.of(
                    containment_rule,
                    "contained",
                    confidence=Confidence.DERIVED,
                    inputs={"room": group.name},
                    spec_ref="11",
                    note="Containment is orthogonal to the grade, and makes this room's "
                    "boundaries generate separate entry and exit airlocks.",
                )
            )

        return Room(
            room_id="",
            key=key,
            name=group.name,
            zone=zone.zone,
            zone_class=classification.zone_class,
            background_class=classification.background,
            kind=RoomKind.MATRIX,
            drugs=tuple(sorted(f.drug for f in facts)),
            sharing=decision,
            records=records,
            dims=sized.dims,
            dims_confidence=sized.confidence,
            sizing_method=sized.method,
            pressure=pressure,
            icons=icons,
            confidence=merge_confidence([t.confidence for t in traces]),
            traces=tuple(traces),
            lead_process_seq=lead.process_seq,
            containment=contained,
        )


def equipment_for(rooms: Sequence[Room], dims: DimensionResolver) -> tuple[Equipment, ...]:
    """Build the Equipment Register: one row per item per room.

    Generated from the same room objects the drawing renders, so the register
    and the cards cannot state different equipment. Support rooms contribute
    nothing here, which is the spec's coverage rule rather than an omission.
    """
    return tuple(
        _equipment_row(room, record, dims)
        for room in rooms
        for record in sorted(room.records, key=lambda r: r.sid)
    )


#: How much a footprint is worth, by the rule that produced it. Anything not
#: named here is a table hit -- ``footprint.equipment_category`` and its
#: siblings from the key chain -- which is this generator's own estimate.
_FOOTPRINT_CONFIDENCE: Mapping[str, Confidence] = {
    "footprint.stated": Confidence.CONFIRMED,
    "footprint.fallback": Confidence.ASSUMED,
    "footprint.unreadable": Confidence.ASSUMED,
}


def _equipment_row(room: Room, record: SourceRecord, dims: DimensionResolver) -> Equipment:
    footprint, rule = dims.footprint_for(record)
    return Equipment(
        sid=record.sid,
        room_id=room.room_id,
        name=record.equipment_name,
        model=record.equipment_model,
        category=record.equipment_category,
        qty=record.qty,
        qty_confidence=record.qty_confidence,
        dims=footprint,
        # Three grades, because there are three ways to arrive at a footprint.
        # A size the row states is the input speaking, so CONFIRMED; a table hit
        # is this generator's estimate for that category, so DERIVED; the flat
        # fallback -- and a stated value nobody could read, which lands on the
        # table or the fallback anyway -- is ASSUMED.
        dims_confidence=_FOOTPRINT_CONFIDENCE.get(rule, Confidence.DERIVED),
        footprint_rule_id=rule,
        drug=record.drug,
    )


def synonym_merges(rooms: Sequence[Room]) -> Mapping[str, tuple[str, ...]]:
    """Rooms produced by a synonym merge, keyed by rule id, for Appendix B."""
    merged: dict[str, list[str]] = {}
    for room in rooms:
        for trace in room.traces:
            if trace.rule_id.startswith("synonym."):
                merged.setdefault(trace.rule_id, []).append(room.room_id)
    return {k: tuple(v) for k, v in sorted(merged.items())}
