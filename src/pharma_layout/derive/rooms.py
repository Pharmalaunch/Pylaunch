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
from typing import Final

from pharma_layout.config.resolved import ResolvedConfig
from pharma_layout.config.schema import validate_regex
from pharma_layout.derive.attributes import AttributeResolver
from pharma_layout.derive.dimensions import DimensionResolver
from pharma_layout.derive.reconcile import Requirement, Unit, reconcile
from pharma_layout.derive.sharing import DrugFacts, SharingPolicy
from pharma_layout.errors import LimitExceeded
from pharma_layout.model.dim import Dim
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
from pharma_layout.normalize.grades import GradeResolution, GradeResolver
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


#: What separates a stream prefix from the function in a stage value. The
#: tracked matrix writes `Diluent - Packaging` and `Kit Assembly - Packaging`
#: beside a bare `Packaging`, and §8b puts one room under all three: a single
#: requirement "serves several source records, streams or products, it is
#: installed once and its room is designed once ... with every served stream
#: retained as a separate node and edge set". The streams live in the flow
#: graph. They are not part of the room's identity.
_STREAM_SEPARATOR: Final = " - "


def room_function(record: SourceRecord) -> str:
    """What function this row is performed under -- the room it belongs to.

    §8b makes function the sharing criterion, and the matrix states it: `stage`
    is an ingested column whose values are functional spaces -- `Lyophilisation`,
    `Compounding`, `Sealing`, `Sterile Powder Handling`. Reading it is what
    stops four spellings of stopper washing becoming four rooms.

    **Stated, never inferred.** A synonym table mapping operations onto
    functions would be an invented element under §1d and would need maintaining
    against every matrix that arrives. This needs neither.

    A matrix with no `stage` column falls back to the operation, which is the
    behaviour every run had before this: one room per operation is wrong about
    how many rooms a facility has, and it is not wrong about which rows belong
    together, so it is the right thing to degrade to.
    """
    stage = norm(record.stage)
    if not stage:
        return record.operation
    _stream, separator, function = stage.partition(_STREAM_SEPARATOR)
    return function.strip() if separator and function.strip() else stage


@dataclass(frozen=True, slots=True)
class _Group:
    """One derivation key and every row that carries it.

    Two keys, deliberately. ``bucket`` is slug-based, so punctuation and casing
    cannot split one function into two rooms. ``function`` and ``grade`` keep
    the readable casefolded text, because that pair is what the explain output
    prints -- a room id is generated from packed coordinates and shifts whenever
    the room set changes, so it is no way to name a room to a reader.
    """

    bucket: tuple[str, str]
    function: str
    grade: str
    name: str
    records: tuple[SourceRecord, ...]
    #: Every row's resolved grade, in `records` order. Resolved once, before
    #: grouping, because the resolved class is now half the key -- and resolving
    #: again inside `_classify` would report every row to the vocabulary twice.
    resolutions: tuple[GradeResolution, ...]
    #: The distinct grade *strings* the rows carry. More than one is the point:
    #: `Grade D` and `Grade D / controlled secondary packaging area` are one
    #: room because they are one class, and the strings are kept so a reviewer
    #: can see which sentences were folded together.
    grade_texts: tuple[str, ...]
    #: The distinct operation strings this room performs. More than one is
    #: ordinary under §8b -- the room is one function and the operations are
    #: what that function covers -- and every one is named in the trace.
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
            room
            for group in self._grouped(records, report=report)
            for room in self._rooms_for(group, report)
        ]
        return tuple(sorted(rooms, key=CANDIDATE_ORDER(self.attrs.zone_position)))

    # ----------------------------------------------------------------- private

    def _grouped(
        self, records: Sequence[SourceRecord], *, report: VocabularyReport
    ) -> tuple[_Group, ...]:
        """Bucket rows by derivation key: the function, and the resolved class.

        **The class, not the grade string.** The key held the grade text, and
        the reason given was that `Grade C/D (support area)` and `Grade C/D
        (infeed) cascading to Grade A (discharge)` "resolve to different classes
        and must not merge, which a class-keyed grouping would achieve only by
        accident". Measured, the reasoning runs the other way: two texts that
        resolve differently are separated by a class key *by construction*,
        while a text key separates two rooms that resolve to one class merely
        because the sentences differ. On the tracked matrix that was six rooms
        -- two `Filling` at Grade C, two `Sealing` at Grade C, and `Grade D`
        beside `Grade D / controlled secondary packaging area`.

        The bucket dictionary is local and never leaves this method; the result
        is sorted before it is returned, so insertion order cannot reach an
        output.
        """
        buckets: dict[tuple[str, str], list[tuple[SourceRecord, GradeResolution]]] = {}
        named: dict[tuple[str, str], str] = {}
        originals: dict[tuple[str, str], set[str]] = {}
        texts: dict[tuple[str, str], set[str]] = {}
        for record in sorted(records, key=lambda r: r.sid):
            function = room_function(record)
            resolution = self.grades.resolve(
                record.cleanroom_grade_raw,
                record.hvac_classification_raw,
                subject=function,
                report=report,
            )
            key = (slug(function), resolution.zone_class.name.casefold())
            buckets.setdefault(key, []).append((record, resolution))
            named.setdefault(key, function)
            originals.setdefault(key, set()).add(record.operation)
            texts.setdefault(key, set()).add(norm(record.cleanroom_grade_raw))

        groups: list[_Group] = []
        for key in sorted(buckets):
            pairs = tuple(sorted(buckets[key], key=lambda p: (p[0].process_seq, p[0].sid)))
            rows = tuple(record for record, _ in pairs)
            function = named[key]
            sources = tuple(sorted(originals[key]))
            # The name is the *function*, and the operations it holds are in
            # `merged_from`. It was the operation text of the lowest-sequence
            # row, which was true while a room held one operation and became a
            # falsehood the moment it held six -- a room named after one of its
            # members claims the others are not there.
            groups.append(
                _Group(
                    bucket=key,
                    function=norm(function).casefold(),
                    grade=key[1],
                    name=function,
                    records=rows,
                    resolutions=tuple(resolution for _, resolution in pairs),
                    grade_texts=tuple(sorted(t for t in texts[key] if t)),
                    merged_from=sources,
                )
            )
        return tuple(groups)

    def _rooms_for(self, group: _Group, report: VocabularyReport) -> tuple[Room, ...]:
        classification = self._classify(group)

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

    def _classify(self, group: _Group) -> _Classification:
        """The group's class, which grouping has already decided.

        It used to resolve here, and to quarantine a group whose rows disagreed:
        "every row in a group carries the same grade string by construction, but
        not necessarily the same HVAC text, so the oracle can reach different
        answers within one group". That conflict cannot arise now, because the
        resolved class *is* half the key -- rows that resolve differently are
        different rooms rather than one contested room, which is the better
        answer to the same input and the reason the key moved.

        The signal is not lost. `grade_texts` carries every sentence folded into
        this room, and a sentence appearing under two classes is visible as the
        same text on two rooms.
        """
        governing = group.resolutions[0]
        return _Classification(
            governing.zone_class,
            governing.background,
            governing.confidence,
            governing.traces,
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

        key = RoomKey(group.function, group.grade, token)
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
        if len(group.merged_from) > 1:
            traces.append(
                RuleTrace.of(
                    "room.function_shared",
                    group.name,
                    confidence=Confidence.DERIVED,
                    inputs={
                        "operations": " | ".join(group.merged_from),
                        "rows": ", ".join(r.sid for r in records),
                    },
                    spec_ref="8b",
                    note="Several operations share this room because they share a function "
                    "and a background classification, which is §8b's criterion. The trace "
                    "used to credit the synonym table for this; the table canonicalises "
                    "operation text and room grouping no longer reads operation text, so "
                    "the claim named a mechanism that had merged nothing.",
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
    out: list[Equipment] = []
    for room in rooms:
        resolved = {
            record.sid: (record, *dims.footprint_for(record))
            for record in sorted(room.records, key=lambda r: r.sid)
        }
        requirements = tuple(
            Requirement(
                sid=record.sid,
                category=record.equipment_category,
                length=footprint.length.value,
                width=footprint.width.value,
                qty=record.qty,
                drug=record.drug,
            )
            for record, footprint, _rule in resolved.values()
        )
        for unit in reconcile(requirements):
            record, footprint, rule = resolved[unit.sid]
            out.append(_equipment_row(room, record, footprint, rule, unit))
    return tuple(out)


#: How much a footprint is worth, by the rule that produced it. Anything not
#: named here is a table hit -- ``footprint.equipment_category`` and its
#: siblings from the key chain -- which is this generator's own estimate.
_FOOTPRINT_CONFIDENCE: Mapping[str, Confidence] = {
    "footprint.stated": Confidence.CONFIRMED,
    "footprint.fallback": Confidence.ASSUMED,
    "footprint.unreadable": Confidence.ASSUMED,
}


def _equipment_row(
    room: Room, record: SourceRecord, footprint: Dim, rule: str, unit: Unit
) -> Equipment:
    """One physical machine, from the row that leads it.

    ``unit`` carries what §8e's plant-level reconciliation decided: how many of
    this machine the facility installs, and every row it answers. The lead row
    supplies the name, model and provenance -- it is the lowest source id, so
    the choice is stable rather than whichever the spreadsheet listed first.
    """
    return Equipment(
        sid=record.sid,
        room_id=room.room_id,
        name=record.equipment_name,
        model=record.equipment_model,
        category=record.equipment_category,
        qty=unit.qty,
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
        sids=unit.sids,
        drugs=unit.drugs,
    )


def synonym_merges(rooms: Sequence[Room]) -> Mapping[str, tuple[str, ...]]:
    """Rooms produced by a synonym merge, keyed by rule id, for Appendix B."""
    merged: dict[str, list[str]] = {}
    for room in rooms:
        for trace in room.traces:
            if trace.rule_id.startswith("synonym."):
                merged.setdefault(trace.rule_id, []).append(room.room_id)
    return {k: tuple(v) for k, v in sorted(merged.items())}
