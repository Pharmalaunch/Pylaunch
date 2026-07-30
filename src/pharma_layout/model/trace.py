"""Derivation traces: how a value came to be what it is.

Every derived value carries the rule that produced it *and the inputs that fed
that rule*.  A bare rule id would say which branch was taken; a trace says why,
and that difference is what makes ``pharmalayout explain R-17`` able to print a
chain a reviewer can follow from spreadsheet row to packed coordinate.

This is the feature that justifies the project.  An auditor asking "why is this
room Grade B?" gets the source rows, the pattern that matched, what the
independent HVAC cross-check said, and the confidence tag -- not an assurance
that the code is correct.
"""

from __future__ import annotations

from collections.abc import Mapping, Sequence
from dataclasses import dataclass
from typing import Any

from pharma_layout.model.enums import Confidence

__all__ = ["RuleTrace", "Traced", "merge_confidence"]


@dataclass(frozen=True, slots=True)
class RuleTrace:
    """One resolution step.

    ``rule_id`` matches a rule in the config, so a trace and the table that
    produced it share a handle -- the same one merge directives and the
    unmatched-value report use.
    """

    rule_id: str
    inputs: tuple[tuple[str, str], ...]
    output: str
    confidence: Confidence
    spec_ref: str = ""
    note: str = ""
    matched: bool = True

    @classmethod
    def of(
        cls,
        rule_id: str,
        output: object,
        *,
        confidence: Confidence,
        inputs: Mapping[str, object] | None = None,
        spec_ref: str = "",
        note: str = "",
        matched: bool = True,
    ) -> RuleTrace:
        """Build a trace, normalising inputs to a sorted tuple of pairs.

        Sorted so two traces of the same resolution are equal regardless of the
        order the caller happened to assemble them -- traces are part of the
        model, and the model is compared field by field by the determinism gate.
        """
        pairs = tuple(sorted((k, str(v)) for k, v in (inputs or {}).items()))
        return cls(
            rule_id=rule_id,
            inputs=pairs,
            output=str(output),
            confidence=confidence,
            spec_ref=spec_ref,
            note=note,
            matched=matched,
        )

    def describe(self) -> str:
        """One line for the explain output."""
        shown = ", ".join(f"{k}={v!r}" for k, v in self.inputs)
        tail = f"  [{self.spec_ref}]" if self.spec_ref else ""
        flag = "" if self.matched else "  (no rule matched; default applied)"
        return f"{self.output}   rule {self.rule_id}  <- {shown}{tail}{flag}"


@dataclass(frozen=True, slots=True)
class Traced:
    """A value together with how it was derived.

    Deliberately not generic over the value type.  Traced values are stored in
    the model and serialised, so the value is always something with a stable
    string form; a generic wrapper would invite putting an arbitrary object in
    and discovering at write time that it has no canonical representation.
    """

    value: Any
    trace: RuleTrace

    @property
    def confidence(self) -> Confidence:
        return self.trace.confidence

    @property
    def is_default(self) -> bool:
        """True when no rule matched and a fallback was applied.

        Every one of these is reported. A default that nobody sees is the
        silent-fallback failure this codebase is built to avoid.
        """
        return not self.trace.matched


def merge_confidence(items: Sequence[Confidence]) -> Confidence:
    """Combine provenance tags for a value derived from several sources.

    The weakest wins, except that CONFLICT dominates everything: a room whose
    inputs disagree is quarantined regardless of how well-sourced its other
    fields are.
    """
    if not items:
        return Confidence.ASSUMED
    if Confidence.CONFLICT in items:
        return Confidence.CONFLICT
    order = [Confidence.ASSUMED, Confidence.DERIVED, Confidence.CONFIRMED]
    return min(items, key=order.index)
