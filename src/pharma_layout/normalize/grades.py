"""Cleanroom grade resolution, cross-checked against HVAC classification.

`Cleanroom Grade` is not a single-valued field in any real matrix. Three of the
four values in the supplied workbook name *two* zones:

===================================================  ================  =========
value                                                naive substring   correct
===================================================  ================  =========
Grade A (local zone) with Grade B background         Grade A           Grade B
Grade C/D (infeed) cascading to Grade A (discharge)  **Grade B**       Grade A
Grade C/D (support area)                             **Grade B**       Grade D
Unclassified / Controlled-Not-Classified (CNC)       Unclassified      correct
===================================================  ================  =========

Eight of forty-nine rows mis-graded, and in both wrong cases Grade B appears
nowhere in the source text -- it is produced by a combined-pattern rule firing
on a string it was not written for. Worse, the twenty-three rows that resolve
correctly do so only because ``grade a`` happens to be tested before
``grade b``; reorder the list and 47% of the file changes classification.

Two mechanisms fix that.

**Two-zone parsing.** A grade string resolves to a *pair* -- the critical zone
and the background it sits in -- and configuration decides which governs. The
spec's own treatment of ``Grade A/B`` (resolve to B, "the qualified background;
Grade A is local first-air within it") is the precedent.

**An independent oracle.** `HVAC Classification` states ISO classes, which are
unambiguous where the grade prose is not, and the workbooks label their own
numbers (``ISO 5 (Grade A) within ISO 7 (Grade B) background``). Reading it
separately and comparing gives a second opinion from a different column. On the
supplied input it agrees with the correct reading in all eight mis-graded rows,
so the disagreement flag catches every one of them.

What happens on disagreement is configuration, not a decision baked in here:
prefer the oracle (default, tagged DERIVED and listed for review), prefer the
stated grade, quarantine the room as a conflict, or warn.
"""

from __future__ import annotations

from dataclasses import dataclass

from pharma_layout.config.resolved import ResolvedConfig
from pharma_layout.errors import NormalizeError
from pharma_layout.model.enums import Confidence, ZoneClass
from pharma_layout.model.trace import RuleTrace
from pharma_layout.normalize.resolver import RuleSet, VocabularyReport

__all__ = ["GradeResolution", "GradeResolver"]


def _to_zone_class(token: str | None) -> ZoneClass | None:
    if token is None:
        return None
    try:
        return ZoneClass[token]
    except KeyError:
        return None


@dataclass(frozen=True, slots=True)
class GradeResolution:
    """A room's classification and everything that went into it."""

    zone_class: ZoneClass
    background: ZoneClass | None
    confidence: Confidence
    traces: tuple[RuleTrace, ...]
    stated: ZoneClass | None
    oracle: ZoneClass | None
    disagreed: bool

    @property
    def is_conflict(self) -> bool:
        return self.confidence is Confidence.CONFLICT


@dataclass(frozen=True, slots=True)
class GradeResolver:
    """Resolves the grade column, optionally cross-checked against HVAC."""

    grade_rules: RuleSet
    hvac_rules: RuleSet
    governing: str
    oracle_enabled: bool
    on_disagreement: str
    override_confidence: Confidence

    @classmethod
    def from_config(cls, config: ResolvedConfig) -> GradeResolver:
        timeout = config.integer("limits.regex_timeout_ms")
        return cls(
            grade_rules=RuleSet.from_config(
                "cleanroom_grade",
                "vocab.zone_class.rules",
                config.rules("vocab.zone_class.rules"),
                timeout,
            ),
            hvac_rules=RuleSet.from_config(
                "hvac_classification",
                "vocab.hvac_oracle.iso_rules",
                config.rules("vocab.hvac_oracle.iso_rules"),
                timeout,
            ),
            governing=config.text("vocab.zone_class.governing"),
            oracle_enabled=config.flag("vocab.hvac_oracle.enabled"),
            on_disagreement=config.text("vocab.hvac_oracle.on_disagreement"),
            override_confidence=Confidence(config.text("vocab.hvac_oracle.confidence_on_override")),
        )

    def resolve(
        self,
        grade_text: str | None,
        hvac_text: str | None,
        *,
        subject: str,
        report: VocabularyReport,
    ) -> GradeResolution:
        """Classify one row's grade, reconciling the two columns."""
        if not grade_text:
            # No grade at all resolves to the safe default -- never a guessed
            # classified grade -- and is reported so the room is reviewable.
            trace = RuleTrace.of(
                "grade.absent",
                ZoneClass.UNCLASSIFIED_CNC.name,
                confidence=Confidence.ASSUMED,
                inputs={"cleanroom_grade": ""},
                note="No cleanroom grade stated; resolved to the safe default.",
                matched=False,
            )
            return GradeResolution(
                ZoneClass.UNCLASSIFIED_CNC, None, Confidence.ASSUMED, (trace,), None, None, False
            )

        stated = self.grade_rules.resolve(grade_text, subject=subject, report=report)
        critical = _to_zone_class(stated.value)
        background = _to_zone_class(stated.background)
        governing = self._governing(critical, background)

        if governing is None:
            raise NormalizeError(
                "E-NRM-001",
                f"Grade rule {stated.rule_id!r} produced {stated.value!r}, "
                "which is not a zone class.",
                remediation="A grade rule must yield one of GRADE_A..GRADE_D, "
                "UNCLASSIFIED_CNC or UNRESOLVED.",
                context={"rule_id": stated.rule_id, "value": str(stated.value)},
            )

        traces = [stated.trace, *self._governing_trace(critical, background, governing)]
        if not self.oracle_enabled or not hvac_text:
            confidence = Confidence.ASSUMED if stated.is_default else Confidence.CONFIRMED
            return GradeResolution(
                governing, background, confidence, tuple(traces), governing, None, False
            )

        oracle_res = self.hvac_rules.resolve(hvac_text, subject=subject, report=report)
        oracle = _to_zone_class(oracle_res.value)
        traces.append(oracle_res.trace)

        # The oracle abstains rather than guessing when the HVAC text carries no
        # ISO class or grade label at all.
        if oracle is None or oracle is ZoneClass.UNRESOLVED:
            confidence = Confidence.ASSUMED if stated.is_default else Confidence.CONFIRMED
            return GradeResolution(
                governing, background, confidence, tuple(traces), governing, None, False
            )

        if oracle == governing:
            # Two independent columns agreeing is the strongest evidence
            # available, and stronger than either alone.
            return GradeResolution(
                governing, background, Confidence.CONFIRMED, tuple(traces), governing, oracle, False
            )

        return self._reconcile(
            governing,
            oracle,
            background=background,
            traces=traces,
            grade_text=grade_text,
            hvac_text=hvac_text,
            subject=subject,
        )

    def _governing(
        self, critical: ZoneClass | None, background: ZoneClass | None
    ) -> ZoneClass | None:
        """Pick which half of a two-zone value classifies the room."""
        if background is None:
            return critical
        return background if self.governing == "background" else critical

    def _governing_trace(
        self, critical: ZoneClass | None, background: ZoneClass | None, governing: ZoneClass
    ) -> tuple[RuleTrace, ...]:
        """Record which half of a two-zone value won, and which lost.

        Without this the chain reads ``Grade A (local zone) with Grade B
        background -> GRADE_A`` and then the room is Grade B, with nothing
        between the two. A reviewer asking why cannot be answered by the trace,
        which is the one thing the trace exists for. The half that did not
        govern is kept as an input, because it is the room's background
        environment and the register carries it.
        """
        if background is None or critical is None:
            return ()
        return (
            RuleTrace.of(
                f"grade.governing_{self.governing}",
                governing.name,
                confidence=Confidence.DERIVED,
                inputs={"critical": critical.name, "background": background.name},
                spec_ref="12b",
                note=f"A two-zone grade string states both. The {self.governing} zone classifies "
                "the room; the other is recorded as its background. Grade A within a Grade B "
                "background is the spec's own example: the room is Grade B, and Grade A is the "
                "local first-air condition inside it.",
            ),
        )

    def _reconcile(
        self,
        stated: ZoneClass,
        oracle: ZoneClass,
        *,
        background: ZoneClass | None,
        traces: list[RuleTrace],
        grade_text: str,
        hvac_text: str,
        subject: str,
    ) -> GradeResolution:
        """Apply the configured policy when the two columns disagree."""
        detail = {
            "stated_grade": grade_text,
            "stated_class": stated.name,
            "hvac_text": hvac_text,
            "hvac_class": oracle.name,
            "room": subject,
        }

        match self.on_disagreement:
            case "prefer_hvac":
                traces.append(
                    RuleTrace.of(
                        "hvac_oracle.override",
                        oracle.name,
                        confidence=self.override_confidence,
                        inputs=detail,
                        note="The stated grade and the HVAC classification disagree. The ISO "
                        "class is unambiguous where the grade prose is not, so it governs; "
                        "the room is listed for reviewer sign-off.",
                    )
                )
                return GradeResolution(
                    oracle,
                    background,
                    self.override_confidence,
                    tuple(traces),
                    stated,
                    oracle,
                    True,
                )
            case "prefer_grade":
                traces.append(
                    RuleTrace.of(
                        "hvac_oracle.deferred",
                        stated.name,
                        confidence=Confidence.DERIVED,
                        inputs=detail,
                        note="The HVAC classification disagrees with the stated grade; the "
                        "stated grade governs by configuration.",
                    )
                )
                return GradeResolution(
                    stated, background, Confidence.DERIVED, tuple(traces), stated, oracle, True
                )
            case "conflict":
                traces.append(
                    RuleTrace.of(
                        "hvac_oracle.conflict",
                        f"{stated.name} vs {oracle.name}",
                        confidence=Confidence.CONFLICT,
                        inputs=detail,
                        note="Two input columns disagree and cannot both be honoured. The room "
                        "is quarantined rather than resolved by preferring one silently.",
                    )
                )
                return GradeResolution(
                    stated, background, Confidence.CONFLICT, tuple(traces), stated, oracle, True
                )
            case "warn":
                traces.append(
                    RuleTrace.of(
                        "hvac_oracle.warned",
                        stated.name,
                        confidence=Confidence.DERIVED,
                        inputs=detail,
                        note="The HVAC classification disagrees; recorded without changing the "
                        "classification.",
                    )
                )
                return GradeResolution(
                    stated, background, Confidence.DERIVED, tuple(traces), stated, oracle, True
                )

        raise NormalizeError(
            "E-NRM-002",
            f"Unknown disagreement policy {self.on_disagreement!r}.",
            remediation="Set `vocab.hvac_oracle.on_disagreement` to prefer_hvac, prefer_grade, "
            "conflict or warn.",
            context={"policy": self.on_disagreement},
        )
