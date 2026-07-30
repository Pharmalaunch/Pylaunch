"""The one path from free text to a canonical value.

Every vocabulary mapping in the system goes through :class:`RuleSet`. That
single funnel is what makes three things possible at once:

* **Nothing resolves silently.** A rule marked ``matched: false`` is a
  fallback, and every use of one is recorded. The unmatched-value report, the
  Appendix B open items and the console warning all read the same list, so a
  value that was guessed cannot fail to be disclosed.
* **Order is explicit and reviewable.** First match wins, and rules carry
  stable ids, so a report can say *which* rule fired rather than only what it
  produced.
* **Correct-but-lucky resolutions are visible too.** A rule flagged
  ``report_always`` is reported even when it matches. Grade strings need this:
  ``Grade A (local zone) with Grade B background`` resolves correctly, but only
  because a two-zone rule ran before the single-grade ones. A reviewer should
  see that the ambiguity existed, not just the answer.
"""

from __future__ import annotations

import re
from collections.abc import Mapping, Sequence
from dataclasses import dataclass, field
from typing import Any

from pharma_layout.config.schema import validate_regex
from pharma_layout.errors import ConfigError
from pharma_layout.model.enums import Confidence
from pharma_layout.model.trace import RuleTrace

__all__ = ["Resolution", "Rule", "RuleSet", "Unmatched", "VocabularyReport"]


@dataclass(frozen=True, slots=True)
class Rule:
    """One compiled pattern and what it produces."""

    id: str
    pattern: re.Pattern[str]
    value: str | None
    value_group: int | None
    background_group: int | None
    matched: bool
    report_always: bool
    severity: str
    note: str
    confidence: Confidence

    @classmethod
    def compile(cls, raw: Mapping[str, Any], *, where: str, timeout_ms: int) -> Rule:
        rule_id = str(raw["id"])
        if "value" not in raw and "value_from_group" not in raw:
            raise ConfigError(
                "E-CFG-028",
                f"Rule {rule_id!r} at `{where}` produces nothing.",
                remediation="Give it a `value`, or a `value_from_group` naming a capture group.",
                context={"rule_id": rule_id, "path": where},
            )
        return cls(
            id=rule_id,
            pattern=validate_regex(
                str(raw["pattern"]), rule_id=rule_id, where=where, timeout_ms=timeout_ms
            ),
            value=None if "value" not in raw else str(raw["value"]),
            value_group=None if "value_from_group" not in raw else int(raw["value_from_group"]),
            background_group=(
                None if "background_from_group" not in raw else int(raw["background_from_group"])
            ),
            matched=bool(raw.get("matched", True)),
            report_always=bool(raw.get("report_always", False)),
            severity=str(raw.get("severity", "info")),
            note=str(raw.get("note", "")),
            confidence=Confidence(str(raw.get("confidence", "DERIVED"))),
        )


@dataclass(frozen=True, slots=True)
class Resolution:
    """A resolved value together with how it was reached."""

    value: str | None
    background: str | None
    rule_id: str
    matched: bool
    severity: str
    trace: RuleTrace

    @property
    def is_default(self) -> bool:
        """True when a fallback produced this rather than a real match."""
        return not self.matched


@dataclass(frozen=True, slots=True)
class Unmatched:
    """A value that was defaulted, or matched by a rule wanting review."""

    field: str
    raw: str
    resolved_to: str | None
    rule_id: str
    severity: str
    note: str
    occurrences: int
    subjects: tuple[str, ...]

    def render(self) -> str:
        arrow = self.resolved_to or "(nothing)"
        line = f"{self.field}: {self.raw!r} -> {arrow}  [{self.rule_id}] x{self.occurrences}"
        return f"{line}\n    {self.note}" if self.note else line


@dataclass
class VocabularyReport:
    """Accumulates everything a reviewer needs to see about resolution.

    Mutable by design -- it is filled during one ingest pass and frozen into
    tuples on the way out. Nothing downstream ever holds the mutable form.
    """

    _seen: dict[tuple[str, str, str], list[str]] = field(default_factory=dict, repr=False)
    _notes: dict[tuple[str, str, str], tuple[str | None, str, str]] = field(
        default_factory=dict, repr=False
    )

    def note(self, field_name: str, raw: str, resolution: Resolution, subject: str) -> None:
        key = (field_name, raw, resolution.rule_id)
        self._seen.setdefault(key, []).append(subject)
        self._notes[key] = (resolution.value, resolution.severity, resolution.trace.note)

    def entries(self) -> tuple[Unmatched, ...]:
        """Every recorded resolution, sorted so two runs report identically."""
        out = [
            Unmatched(
                field=field_name,
                raw=raw,
                resolved_to=self._notes[(field_name, raw, rule_id)][0],
                rule_id=rule_id,
                severity=self._notes[(field_name, raw, rule_id)][1],
                note=self._notes[(field_name, raw, rule_id)][2],
                occurrences=len(subjects),
                subjects=tuple(sorted(set(subjects))),
            )
            for (field_name, raw, rule_id), subjects in self._seen.items()
        ]
        return tuple(sorted(out, key=lambda e: (e.field, e.raw, e.rule_id)))

    def open_items(self) -> tuple[Unmatched, ...]:
        """Only those needing a reviewer decision."""
        return tuple(e for e in self.entries() if e.severity in ("open_item", "conflict"))


@dataclass(frozen=True, slots=True)
class RuleSet:
    """An ordered list of rules for one field."""

    field: str
    path: str
    rules: tuple[Rule, ...]

    @classmethod
    def from_config(
        cls, field_name: str, path: str, raw_rules: Sequence[Mapping[str, Any]], timeout_ms: int
    ) -> RuleSet:
        return cls(
            field=field_name,
            path=path,
            rules=tuple(Rule.compile(r, where=path, timeout_ms=timeout_ms) for r in raw_rules),
        )

    def try_resolve(
        self, text: str, *, subject: str = "", report: VocabularyReport | None = None
    ) -> Resolution | None:
        """Apply the rules in order, returning ``None`` when none matches.

        For rule lists that are deliberately partial. Zone assignment is the
        case: operation text is consulted first and stage text second, and
        neither list carries a catch-all because the fallback is a
        cleanliness-scale default belonging to neither. A catch-all in the first
        list would stop the second from ever being reached.

        Recording happens here rather than at each call site, so a caller cannot
        forget to disclose a defaulted value.
        """
        for rule in self.rules:
            match = rule.pattern.search(text)
            if match is None:
                continue
            resolution = self._build(rule, match, text)
            if (rule.report_always or not rule.matched) and report is not None:
                report.note(self.field, text, resolution, subject)
            return resolution
        return None

    def resolve(
        self, text: str, *, subject: str = "", report: VocabularyReport | None = None
    ) -> Resolution:
        """Apply the rules in order; the first match wins.

        For a *total* rule list -- one that must always produce a value. Grade,
        pressure and icon lists are total: they end in a catch-all whose job is
        to report the value as unmatched rather than let it vanish.
        """
        resolution = self.try_resolve(text, subject=subject, report=report)
        if resolution is not None:
            return resolution

        # A total rule list with no catch-all is a config defect, not a runtime
        # condition to absorb: it would leave a value with no resolution at all.
        raise ConfigError(
            "E-CFG-029",
            f"No rule in `{self.path}` matched {text[:80]!r}, and there is no catch-all.",
            remediation='Add a final rule with pattern "(?s).*" and `matched: false` so an '
            "unrecognised value is reported rather than crashing. If the list is meant to be "
            "partial, the caller should use `try_resolve`.",
            context={"field": self.field, "path": self.path, "value": text[:200]},
        )

    def _build(self, rule: Rule, match: re.Match[str], text: str) -> Resolution:
        value = rule.value
        if rule.value_group is not None:
            captured = match.group(rule.value_group)
            value = self._as_value(captured)
        background = None
        if rule.background_group is not None:
            background = self._as_value(match.group(rule.background_group))

        trace = RuleTrace.of(
            rule.id,
            value,
            confidence=rule.confidence,
            inputs={self.field: text},
            spec_ref=self.path,
            note=rule.note,
            matched=rule.matched,
        )
        return Resolution(value, background, rule.id, rule.matched, rule.severity, trace)

    @staticmethod
    def _as_value(captured: str | None) -> str | None:
        """Turn a captured grade letter into the canonical enum name.

        A rule may capture either a bare letter -- ``([abcd])`` from a two-zone
        grade string -- or an already-canonical token. Both are normalised here
        so a rule author does not have to spell out ``GRADE_B`` in a group.
        """
        if captured is None:
            return None
        token = captured.strip().upper()
        if len(token) == 1 and token in "ABCD":
            return f"GRADE_{token}"
        return token
