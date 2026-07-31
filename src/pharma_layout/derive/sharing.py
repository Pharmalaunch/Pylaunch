"""The shared-room engine: which rooms two products may share.

A candidate room drawing rows from two or more products is shared only when
*every* criterion holds for *every* pair of contributing products. Failing that,
it splits into one dedicated room per non-shareable product. That single
decision is the difference between a thirty-room facility and a fifty-room one,
so the interesting part is not the arithmetic but the disclosure.

**Only two of the five spec criteria are decidable from an Equipment Matrix.**
Regulatory segregation is decided by the keyword rule the spec itself supplies.
Product incompatibility is decided by an explicit compatibility column where the
input carries one. The remaining three -- cleaning-validation feasibility,
concurrent-production scheduling, process-technology compatibility -- rest on
studies, demand timelines and container-closure requirements that no matrix
column states.

The honest treatment of those three is not to quietly pass them. Each is
evaluated, recorded as *presumed* rather than *satisfied*, and listed as an open
item naming the rooms it was presumed for. A reviewer then sees exactly which
sharing decisions rest on something nobody checked. The alternative -- returning
``shared=True`` with no trace -- is the silent fallback this codebase exists to
eliminate, and it is exactly how a room count becomes indefensible.

**Every criterion is evaluated, not short-circuited.** A first-failure exit
would be faster and would give the same verdict, but the Sharing Decision
register prints the whole row: a reader should see that four criteria held and
one did not, rather than only the one that fired.
"""

from __future__ import annotations

import dataclasses
import re
from collections.abc import Mapping, Sequence
from dataclasses import dataclass
from typing import Any

from pharma_layout.config.resolved import ResolvedConfig
from pharma_layout.config.schema import validate_regex
from pharma_layout.errors import DeriveError
from pharma_layout.model.entities import CriterionResult, SharingDecision, SourceRecord
from pharma_layout.model.enums import Confidence, ZoneClass
from pharma_layout.text import slug

__all__ = [
    "IMPLEMENTED_TESTS",
    "Criterion",
    "DrugFacts",
    "PairMatrix",
    "SharingPolicy",
    "presumption_notes",
]

#: Where a verdict came from. ``input`` is a statement in the workbook and is
#: the only source the spec tags CONFIRMED; ``derived`` is a spec-supplied rule
#: applied to input text; ``policy`` is a house rule; ``presumed`` means nothing
#: decided it and the configured default applied.
SOURCE_INPUT = "input"
SOURCE_DERIVED = "derived"
SOURCE_POLICY = "policy"
SOURCE_PRESUMED = "presumed"

#: Predicates this module implements. The schema carries the same list as an
#: enum, and this is the second line of defence: a policy can be constructed
#: from a config loaded with validation off, and a test name reaching evaluation
#: unimplemented would decide a room count by falling into a default branch.
IMPLEMENTED_TESTS = frozenset(
    {
        "explicit_compatibility",
        "segregation_stems",
        "field_agreement",
        "classified_zone_dedicated",
        "unstated",
    }
)


@dataclass(frozen=True, slots=True)
class DrugFacts:
    """What is known about one product's contribution to one candidate room."""

    drug: str
    ingredient: str
    compatibility: str | None
    records: tuple[SourceRecord, ...]

    @classmethod
    def of(cls, drug: str, records: Sequence[SourceRecord]) -> DrugFacts:
        ordered = tuple(sorted(records, key=lambda r: r.sid))
        return cls(
            drug=drug,
            # Any row may carry the ingredient; the lowest-sid one that does is
            # used so the choice does not depend on iteration order.
            ingredient=next((r.ingredient for r in ordered if r.ingredient), "") or "",
            compatibility=next((r.compatibility_raw for r in ordered if r.compatibility_raw), None),
            records=ordered,
        )

    def values_of(self, field: str) -> tuple[str, ...]:
        """The distinct non-empty values this product declares for a field."""
        seen = {slug(getattr(record, field)) for record in self.records}
        return tuple(sorted(v for v in seen if v))


@dataclass(frozen=True, slots=True)
class PairMatrix:
    """Every criterion evaluated for every pair, computed once per room."""

    drugs: tuple[str, ...]
    by_pair: Mapping[tuple[str, str], tuple[CriterionResult, ...]]

    def results(self) -> tuple[CriterionResult, ...]:
        return tuple(r for pair in sorted(self.by_pair) for r in self.by_pair[pair])

    def may_share(self, a: str, b: str) -> bool:
        found = self.by_pair.get((a, b)) or self.by_pair.get((b, a))
        return all(r.shared for r in found) if found else True


@dataclass(frozen=True, slots=True)
class Criterion:
    """One sharing criterion and the predicate that decides it."""

    id: str
    origin: str
    spec_ref: str
    title: str
    test: str
    field: str | None
    min_scale: int | None
    assume_satisfied_when_unstated: bool
    report: bool
    note: str

    @property
    def is_policy(self) -> bool:
        return self.origin == "policy"


def _record_fields() -> frozenset[str]:
    return frozenset(f.name for f in dataclasses.fields(SourceRecord))


@dataclass(frozen=True, slots=True)
class SharingPolicy:
    """The configured criteria, applied to candidate rooms."""

    policy_id: str
    grouping: str
    criteria: tuple[Criterion, ...]
    stems: tuple[str, ...]
    shared_pattern: re.Pattern[str]
    dedicated_pattern: re.Pattern[str]

    @classmethod
    def from_config(cls, config: ResolvedConfig) -> SharingPolicy:
        timeout = config.integer("limits.regex_timeout_ms")
        known = _record_fields()
        criteria = tuple(_criterion(raw, known) for raw in config.rules("sharing.criteria"))
        grouping = config.text("sharing.grouping")
        if grouping != "greedy_clique_cover":
            raise DeriveError(
                "E-DRV-006",
                f"Unknown sharing grouping strategy {grouping!r}.",
                remediation="`sharing.grouping` accepts greedy_clique_cover. A strategy with no "
                "implementation must not fall through to a default, because the fallback would "
                "silently change the room count.",
                context={"grouping": grouping},
            )
        return cls(
            policy_id=config.text("sharing.policy_id"),
            grouping=grouping,
            criteria=criteria,
            stems=tuple(str(s).casefold() for s in config.seq("vocab.segregation_stems")),
            shared_pattern=validate_regex(
                config.text("sharing.compatibility_vocab.shared"),
                rule_id="compatibility.shared",
                where="sharing.compatibility_vocab.shared",
                timeout_ms=timeout,
            ),
            dedicated_pattern=validate_regex(
                config.text("sharing.compatibility_vocab.dedicated"),
                rule_id="compatibility.dedicated",
                where="sharing.compatibility_vocab.dedicated",
                timeout_ms=timeout,
            ),
        )

    # ------------------------------------------------------------- evaluation

    def evaluate(self, facts: Sequence[DrugFacts], zone_class: ZoneClass) -> PairMatrix:
        """Every criterion for every pair, computed once.

        The decision and the partition both need this, and computing it twice
        was doubling the cost of the most expensive step in derive.
        """
        ordered = sorted(facts, key=lambda f: f.drug)
        return PairMatrix(
            drugs=tuple(f.drug for f in ordered),
            by_pair={
                (left.drug, right.drug): self._pair(left, right, zone_class)
                for i, left in enumerate(ordered)
                for right in ordered[i + 1 :]
            },
        )

    def decide(
        self, facts: Sequence[DrugFacts], zone_class: ZoneClass, matrix: PairMatrix | None = None
    ) -> SharingDecision:
        """The verdict, with one representative result per criterion."""
        matrix = matrix if matrix is not None else self.evaluate(facts, zone_class)
        every = matrix.results()
        shared = all(r.shared for r in every)
        summary = self._summarise(every)
        return SharingDecision(
            shared=shared,
            confidence=self._confidence(summary),
            results=summary,
            rationale=self._rationale(summary, shared=shared, drugs=len(matrix.drugs)),
            # The count as measured. It used to be floored at one, which
            # reported a pair evaluated for a room that had only one product
            # and so had no pair to evaluate.
            pairs_evaluated=len(matrix.by_pair),
        )

    def _summarise(self, results: Sequence[CriterionResult]) -> tuple[CriterionResult, ...]:
        """One result per criterion: the failing pair, or any pair if none failed.

        Pairs that agree are interchangeable as evidence, and a register listing
        all of them for two hundred products is unreadable rather than thorough.
        The first failure is kept because it is the one that decided the room.
        """
        chosen: dict[str, CriterionResult] = {}
        for result in results:
            held = chosen.get(result.criterion_id)
            if held is None or (held.shared and not result.shared):
                chosen[result.criterion_id] = result
        return tuple(chosen[c.id] for c in self.criteria if c.id in chosen)

    def groups(
        self,
        facts: Sequence[DrugFacts],
        zone_class: ZoneClass,
        matrix: PairMatrix | None = None,
    ) -> tuple[tuple[str, ...], ...]:
        """Partition products into groups that may share one room.

        A room shared by three products needs all three pairs to be compatible,
        so every group must be a clique. Greedy first-fit over sorted names is
        deterministic and always yields valid groups; it is not guaranteed
        minimal, which is registered as an assumption rather than presented as
        an optimum.
        """
        matrix = matrix if matrix is not None else self.evaluate(facts, zone_class)
        cover: list[list[str]] = []
        for drug in matrix.drugs:
            for group in cover:
                if all(matrix.may_share(member, drug) for member in group):
                    group.append(drug)
                    break
            else:
                cover.append([drug])
        return tuple(tuple(group) for group in cover)

    # ----------------------------------------------------------------- detail

    def _pair(
        self, left: DrugFacts, right: DrugFacts, zone_class: ZoneClass
    ) -> tuple[CriterionResult, ...]:
        return tuple(
            self._evaluate(criterion, left, right, zone_class) for criterion in self.criteria
        )

    def _evaluate(
        self, criterion: Criterion, left: DrugFacts, right: DrugFacts, zone_class: ZoneClass
    ) -> CriterionResult:
        match criterion.test:
            case "explicit_compatibility":
                verdict = self._explicit(left, right)
            case "segregation_stems":
                verdict = self._stems(left, right)
            case "field_agreement":
                verdict = self._agreement(criterion, left, right)
            case "classified_zone_dedicated":
                verdict = self._classified(criterion, zone_class)
            case "unstated":
                verdict = None
            case _:  # pragma: no cover - refused at construction
                raise DeriveError(
                    "E-DRV-005",
                    f"Sharing criterion {criterion.id!r} names test {criterion.test!r}, "
                    "which has no implementation.",
                    remediation="Set `test` to one of explicit_compatibility, "
                    "segregation_stems, field_agreement, classified_zone_dedicated, unstated.",
                    context={"criterion": criterion.id, "test": criterion.test},
                )

        if verdict is None:
            verdict = self._presume(criterion)
        shared, source, rule_suffix, rationale = verdict
        return CriterionResult(
            criterion_id=criterion.id,
            drug_a=left.drug,
            drug_b=right.drug,
            shared=shared,
            source=source,
            rule_id=f"{criterion.id}.{rule_suffix}",
            rationale=rationale,
        )

    def _presume(self, criterion: Criterion) -> tuple[bool, str, str, str]:
        if criterion.assume_satisfied_when_unstated:
            return (
                True,
                SOURCE_PRESUMED,
                "presumed",
                "Nothing in the input decides this criterion; it is presumed satisfied and "
                "listed for reviewer confirmation.",
            )
        return (
            False,
            SOURCE_PRESUMED,
            "unresolved",
            "Nothing in the input decides this criterion, and the configuration requires a "
            "positive clearance before two products may share a room.",
        )

    def _explicit(self, left: DrugFacts, right: DrugFacts) -> tuple[bool, str, str, str] | None:
        stated = [(f.drug, f.compatibility) for f in (left, right) if f.compatibility]
        if not stated:
            return None
        for drug, text in stated:
            if self.dedicated_pattern.search(text):
                return (
                    False,
                    SOURCE_INPUT,
                    "explicit_dedicated",
                    f"{drug} declares {text!r} in its compatibility column, which the input "
                    "makes authoritative.",
                )
        if all(self.shared_pattern.search(text) for _, text in stated):
            # Named, not counted as "both": one product may state a
            # compatibility and the other say nothing, and a register row
            # reading "both products declare sharing permitted" when one of
            # them declared nothing is a false statement about the input.
            who = " and ".join(drug for drug, _ in stated)
            return (
                True,
                SOURCE_INPUT,
                "explicit_shared",
                f"{who} declare{'s' if len(stated) == 1 else ''} sharing permitted; an explicit "
                "input statement overrides the keyword fallback."
                + ("" if len(stated) > 1 else " The other product states nothing."),
            )
        # Something was written and neither pattern read it. That is a stated
        # value nobody could interpret, which is a reviewer question rather than
        # silence -- so it does not take the unstated path.
        unreadable = ", ".join(f"{drug}={text!r}" for drug, text in stated)
        return (
            True,
            SOURCE_PRESUMED,
            "unreadable",
            f"The compatibility column states {unreadable}, which matches neither the shared nor "
            "the dedicated pattern. Presumed satisfied and flagged; extend "
            "`sharing.compatibility_vocab` to read it.",
        )

    def _stems(self, left: DrugFacts, right: DrugFacts) -> tuple[bool, str, str, str]:
        for facts in (left, right):
            haystack = f"{facts.drug} {facts.ingredient}".casefold()
            hit = next((stem for stem in self.stems if stem in haystack), None)
            if hit is not None:
                return (
                    False,
                    SOURCE_DERIVED,
                    f"stem_{slug(hit)}",
                    f"{facts.drug} matches the segregation stem {hit!r}, so it is never shared "
                    "with any other product regardless of the other criteria.",
                )
        return (
            True,
            SOURCE_DERIVED,
            "no_stem",
            "Neither product's name or ingredient matches a segregation stem.",
        )

    def _agreement(
        self, criterion: Criterion, left: DrugFacts, right: DrugFacts
    ) -> tuple[bool, str, str, str] | None:
        field = criterion.field
        if field is None:  # pragma: no cover - refused at construction
            raise DeriveError(
                "E-DRV-005",
                f"Sharing criterion {criterion.id!r} uses field_agreement without naming a field.",
                remediation="Add a `field` naming a source-record field.",
                context={"criterion": criterion.id},
            )
        ours, theirs = left.values_of(field), right.values_of(field)
        if not ours or not theirs:
            return None
        if ours == theirs:
            return (
                True,
                SOURCE_INPUT,
                "agrees",
                f"Both products declare the same {field.replace('_', ' ')} in this room.",
            )
        return (
            False,
            SOURCE_INPUT,
            "differs",
            f"{left.drug} declares {', '.join(ours)} and {right.drug} declares "
            f"{', '.join(theirs)} for {field.replace('_', ' ')}.",
        )

    def _classified(
        self, criterion: Criterion, zone_class: ZoneClass
    ) -> tuple[bool, str, str, str] | None:
        floor = criterion.min_scale
        if floor is None:  # pragma: no cover - refused at construction
            raise DeriveError(
                "E-DRV-005",
                f"Sharing criterion {criterion.id!r} uses classified_zone_dedicated without a "
                "`min_scale`.",
                remediation="Add `min_scale`, the cleanliness scale at or above which a room is "
                "dedicated per product. 1 is Grade D.",
                context={"criterion": criterion.id},
            )
        if int(zone_class) >= floor:
            return (
                False,
                SOURCE_POLICY,
                "classified",
                f"{zone_class.label} is at or above the dedication threshold, so this room is "
                "dedicated per product under the facility's sharing policy.",
            )
        return (
            True,
            SOURCE_POLICY,
            "unclassified",
            f"{zone_class.label} is below the dedication threshold.",
        )

    # -------------------------------------------------------------- reporting

    @staticmethod
    def _confidence(results: tuple[CriterionResult, ...]) -> Confidence:
        """Tag the decision by what actually decided it.

        The spec is explicit that an input-declared compatibility statement is
        CONFIRMED and the keyword fallback is ASSUMED. Extended here to the two
        remaining sources: a house policy is a deliberate rule rather than a
        guess, so DERIVED; a presumption is ASSUMED.
        """
        deciding = next((r for r in results if not r.shared), None)
        if deciding is not None:
            return {
                SOURCE_INPUT: Confidence.CONFIRMED,
                SOURCE_DERIVED: Confidence.DERIVED,
                SOURCE_POLICY: Confidence.DERIVED,
                SOURCE_PRESUMED: Confidence.ASSUMED,
            }[deciding.source]
        if any(r.source == SOURCE_PRESUMED for r in results):
            return Confidence.ASSUMED
        if all(r.source == SOURCE_INPUT for r in results):
            return Confidence.CONFIRMED
        return Confidence.DERIVED

    @staticmethod
    def _rationale(results: tuple[CriterionResult, ...], *, shared: bool, drugs: int) -> str:
        if not shared:
            deciding = next(r for r in results if not r.shared)
            return (
                f"Dedicated per product: {deciding.rationale} "
                f"({deciding.criterion_id}, {drugs} products contributing)."
            )
        presumed = sorted({r.criterion_id for r in results if r.source == SOURCE_PRESUMED})
        if presumed:
            return (
                f"Shared across {drugs} products. {len(presumed)} criteria were presumed rather "
                f"than decided from the input ({', '.join(presumed)}); each is listed as an open "
                "item for reviewer confirmation."
            )
        return f"Shared across {drugs} products; every criterion decided from the input."


def _criterion(raw: Mapping[str, Any], known_fields: frozenset[str]) -> Criterion:
    """Build one criterion, refusing anything with no implementation.

    Validation happens here rather than at evaluation time so a mis-typed test
    name fails on the first run with a config error, not on the first input that
    happens to reach that branch.
    """
    cid = str(raw["id"])
    test = str(raw["test"])
    field = None if "field" not in raw else str(raw["field"])

    if test not in IMPLEMENTED_TESTS:
        raise DeriveError(
            "E-DRV-005",
            f"Sharing criterion {cid!r} names test {test!r}, which has no implementation.",
            remediation=f"Set `test` to one of: {', '.join(sorted(IMPLEMENTED_TESTS))}",
            context={"criterion": cid, "test": test},
        )
    if test == "field_agreement" and (field is None or field not in known_fields):
        raise DeriveError(
            "E-DRV-005",
            f"Sharing criterion {cid!r} compares source-record field {field!r}, which does not "
            "exist.",
            remediation=f"Set `field` to one of: {', '.join(sorted(known_fields))}",
            context={"criterion": cid, "field": str(field)},
        )
    if test == "classified_zone_dedicated" and "min_scale" not in raw:
        raise DeriveError(
            "E-DRV-005",
            f"Sharing criterion {cid!r} uses classified_zone_dedicated without a `min_scale`.",
            remediation="Add `min_scale`: the cleanliness scale at or above which a room is "
            "dedicated per product. 1 is Grade D, 3 is Grade B.",
            context={"criterion": cid},
        )

    return Criterion(
        id=cid,
        origin=str(raw["origin"]),
        spec_ref=str(raw["spec_ref"]),
        title=str(raw["title"]),
        test=test,
        field=field,
        min_scale=None if "min_scale" not in raw else int(raw["min_scale"]),
        assume_satisfied_when_unstated=str(raw["when_unstated"]) == "assume_satisfied",
        report=bool(raw["report"]),
        note=str(raw["note"]),
    )


def presumption_notes(
    decisions: Sequence[tuple[str, SharingDecision]], criteria: Sequence[Criterion]
) -> tuple[tuple[Criterion, tuple[str, ...]], ...]:
    """Group presumed criteria by the rooms they were presumed for.

    One appendix entry per criterion naming its rooms, rather than one per room
    naming its criteria: a reviewer confirming cleaning-validation feasibility
    wants the list of rooms in front of them at once.
    """
    by_id: dict[str, list[str]] = {}
    seen: dict[str, set[str]] = {}
    for room_id, decision in decisions:
        for result in decision.results:
            if result.source != SOURCE_PRESUMED:
                continue
            # Membership through a set, not a list scan. With the per-pair
            # results this walked ten million entries and rescanned a growing
            # list for each; the list is kept alongside only for stable order.
            known = seen.setdefault(result.criterion_id, set())
            if room_id not in known:
                known.add(room_id)
                by_id.setdefault(result.criterion_id, []).append(room_id)
    return tuple((c, tuple(by_id[c.id])) for c in criteria if c.report and c.id in by_id)
