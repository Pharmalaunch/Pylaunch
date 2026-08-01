"""Per-room attributes resolved from configured rule lists.

Zone, pressure regime and watermark icons all follow the same shape: free text
in, canonical value out, every resolution traced and every fallback reported.
They share :class:`~pharma_layout.normalize.resolver.RuleSet` rather than each
growing its own matcher, so a change to how reporting works reaches all three.

Two details carry real weight.

**Operation text is checked before stage text.** Quality-control operations share
a manufacturing stage label with the production steps they sample, so matching
on stage first would file the QC lab under Core Aseptic Processing. The spec is
explicit about the ordering and this is where it lives.

**A missing pressure regime is not Ambient.** The spec forbids defaulting it and
requires the gap be flagged instead, because Ambient is a real engineering
statement and inventing one would be a fabricated HVAC requirement. An absent
value produces ``regime=None``, which the completeness gate then reports.
"""

from __future__ import annotations

from dataclasses import dataclass

from pharma_layout.config.resolved import ResolvedConfig
from pharma_layout.errors import DeriveError
from pharma_layout.model.entities import IconAssignment, PressureResolution, SourceRecord
from pharma_layout.model.enums import Confidence, PressureRegime, Zone, ZoneClass
from pharma_layout.model.trace import RuleTrace
from pharma_layout.normalize.resolver import Resolution, RuleSet, VocabularyReport

__all__ = ["AttributeResolver"]


@dataclass(frozen=True, slots=True)
class ZoneResolution:
    zone: Zone
    trace: RuleTrace


@dataclass(frozen=True, slots=True)
class AttributeResolver:
    """Resolves zone, pressure and icon assignment for a room."""

    zone_by_operation: RuleSet
    zone_by_stage: RuleSet
    #: Which text classifies first. ``True`` is SPEC-v2 §7a -- Stage, then a
    #: keyword pass over combined Stage+Operation. ``False`` is SPEC-v1 --
    #: Operation, then Stage.
    stage_first: bool
    zone_default_by_scale: tuple[tuple[int, str], ...]
    pressure: RuleSet
    icon_by_category: RuleSet
    icon_colours: tuple[tuple[str, str], ...]
    known_zones: tuple[str, ...]

    @classmethod
    def from_config(cls, config: ResolvedConfig) -> AttributeResolver:
        timeout = config.integer("limits.regex_timeout_ms")
        defaults = config.mapping("vocab.zone_assignment.default_by_scale")
        return cls(
            zone_by_operation=RuleSet.from_config(
                "operation",
                "vocab.zone_assignment.operation_rules",
                config.rules("vocab.zone_assignment.operation_rules"),
                timeout,
            ),
            zone_by_stage=RuleSet.from_config(
                "stage",
                "vocab.zone_assignment.stage_rules",
                config.rules("vocab.zone_assignment.stage_rules"),
                timeout,
            ),
            stage_first=config.text("vocab.zone_assignment.signal_priority") == "stage_first",
            zone_default_by_scale=tuple(sorted((int(k), str(v)) for k, v in defaults.items())),
            pressure=RuleSet.from_config(
                "differential_pressure",
                "vocab.pressure_regime",
                config.rules("vocab.pressure_regime"),
                timeout,
            ),
            icon_by_category=RuleSet.from_config(
                "equipment_category",
                "icons.category_rules",
                config.rules("icons.category_rules"),
                timeout,
            ),
            icon_colours=tuple(
                sorted((str(k), str(v)) for k, v in config.mapping("icons.colours").items())
            ),
            known_zones=tuple(str(z) for z in config.seq("zones.sequence")),
        )

    # ------------------------------------------------------------------ zone

    def zone_for(
        self,
        operation: str,
        stage: str,
        zone_class: ZoneClass,
        *,
        subject: str,
        report: VocabularyReport,
    ) -> ZoneResolution:
        """Assign a functional zone.

        SPEC-v2 §7a (``stage_first``, the default): Manufacturing Stage is the
        primary signal, matched against the Stage-to-Zone table, because Stage
        is drawn from a small controlled vocabulary and classifies more reliably
        than free-text Operation; where Stage matches nothing, a keyword pass
        over the combined Stage and Operation text is the fallback.

        SPEC-v1 (``operation_first``): Operation text first, then Stage. The
        ordering was not incidental there -- a QC sampling step and the
        production step it samples can carry the same stage label, so stage
        alone would put the laboratory inside the aseptic core. Kept reachable
        because that is a real failure mode Stage-first does not guard against;
        on the tracked fixture the two orders agree on every row.

        Either way, the last resort is a cleanliness-scale default, recorded.
        """
        if self.stage_first:
            combined = f"{stage} {operation}"
            attempts = ((self.zone_by_stage, stage), (self.zone_by_operation, combined))
        else:
            attempts = ((self.zone_by_operation, operation), (self.zone_by_stage, stage))
        for rules, text in attempts:
            if not text.strip():
                continue
            resolution = rules.try_resolve(text, subject=subject, report=report)
            if resolution is not None and resolution.matched and resolution.value:
                return ZoneResolution(self._validated(resolution.value), resolution.trace)

        # Neither matched. The spec requires a zone-class-based default rather
        # than a guess, and requires the gap be recorded.
        fallback = self._default_zone(zone_class)
        trace = RuleTrace.of(
            "zone.default_by_scale",
            fallback,
            confidence=Confidence.ASSUMED,
            inputs={"operation": operation, "stage": stage, "zone_class": zone_class.name},
            spec_ref="vocab.zone_assignment.default_by_scale",
            note="Neither the operation nor the stage text matched a zone rule; the "
            "cleanliness-scale default applied. Reviewer to confirm.",
            matched=False,
        )
        report.note("zone", f"{operation} / {stage}", _as_resolution(trace, fallback), subject)
        return ZoneResolution(fallback, trace)

    def _default_zone(self, zone_class: ZoneClass) -> Zone:
        scale = max(0, int(zone_class))
        for level, zone in reversed(self.zone_default_by_scale):
            if scale >= level:
                return self._validated(zone)
        return self._validated(self.zone_default_by_scale[0][1])

    def _validated(self, zone: str) -> Zone:
        """Reject a rule producing a zone absent from the configured sequence.

        The zone sequence drives packing order and room numbering, so a zone
        outside it would place a room nowhere in particular.
        """
        if zone not in self.known_zones:
            raise DeriveError(
                "E-DRV-010",
                f"A zone rule produced {zone!r}, which is not in `zones.sequence`.",
                remediation=f"Add it to `zones.sequence`, or correct the rule. "
                f"Known zones: {', '.join(self.known_zones)}",
                context={"zone": zone},
            )
        return zone

    def zone_position(self, zone: Zone) -> int:
        return self.known_zones.index(zone)

    # -------------------------------------------------------------- pressure

    def pressure_for(
        self, records: tuple[SourceRecord, ...], *, subject: str, report: VocabularyReport
    ) -> PressureResolution:
        """Resolve a room's pressure regime from its source rows.

        The first row carrying any pressure text wins, and its record id is
        kept so the register can cite it. A room with no such row gets
        ``regime=None`` -- never Ambient, which is a positive engineering
        statement rather than a stand-in for silence.
        """
        sourced = next((r for r in records if r.differential_pressure_raw), None)
        if sourced is None:
            trace = RuleTrace.of(
                "pressure.absent",
                "none",
                confidence=Confidence.ASSUMED,
                inputs={"records": str(len(records))},
                note="No source row states a differential pressure requirement. Flagged "
                "rather than defaulted: Ambient is a real requirement, not a placeholder.",
                matched=False,
            )
            return PressureResolution(None, None, None, trace)

        raw = sourced.differential_pressure_raw or ""
        resolution = self.pressure.resolve(raw, subject=subject, report=report)
        regime = _as_regime(resolution.value)
        return PressureResolution(regime, sourced.sid, raw, resolution.trace)

    # ----------------------------------------------------------------- icons

    def icons_for(
        self, records: tuple[SourceRecord, ...], *, subject: str, report: VocabularyReport
    ) -> tuple[IconAssignment, ...]:
        """One watermark icon per equipment item.

        Per item rather than per distinct category: the spec requires the icon
        count to equal the equipment detail-block line count, so a reader can
        map an icon to the line above it. Ordered by source id, which is the
        same order the detail block uses.
        """
        colours = dict(self.icon_colours)
        assignments = []
        for record in sorted(records, key=lambda r: r.sid):
            category = record.equipment_category or record.equipment_name
            resolution = self.icon_by_category.resolve(category, subject=subject, report=report)
            recipe = resolution.value or "station"
            assignments.append(
                IconAssignment(
                    sid=record.sid,
                    category=category,
                    recipe_id=recipe,
                    colour=colours.get(recipe, "#9A9A8C"),
                    trace=resolution.trace,
                )
            )
        return tuple(assignments)


def _as_regime(value: str | None) -> PressureRegime | None:
    if value is None:
        return None
    try:
        return PressureRegime[value]
    except KeyError:
        # UNRESOLVED and anything else mean no sourced regime; the completeness
        # gate reports it rather than the resolver inventing one.
        return None


def _as_resolution(trace: RuleTrace, value: str) -> Resolution:
    """Wrap a locally-built trace so the vocabulary report can record it.

    The zone fallback is produced here rather than by a RuleSet, but it is still
    a defaulted value and must appear in the same report as every other one --
    a reviewer should not have to know which module resolved what.
    """
    return Resolution(value, None, trace.rule_id, False, "open_item", trace)
