"""Quality-gate types and registry.

The prototype's thirty-odd gates were literal ``"PASS"`` strings with hand-
written prose beside them. Nothing computed; nothing could fail. The matrix
workbook supplied for this project makes the cost concrete -- its own basis
sheet certifies "Total input rows processed: 147 ... Gate b: PASS" over a sheet
holding 49 rows, a self-certification nobody recomputed after deleting a third
of the data.

The fix is structural rather than procedural. A :class:`GateResult` cannot be
constructed without :class:`Evidence`, and its narrative is rendered *from* that
evidence inside the gate function. There is no code path that produces a status
without the measurement behind it, so a hardcoded PASS is unrepresentable rather
than merely discouraged.

Three further rules the runner enforces:

* A gate that raises becomes a FAIL carrying the exception. A crashing check
  must never read as a passing one.
* A gate whose dependency failed reports ``BLOCKED``, not ``FAIL`` -- its own
  answer is unknown, and collapsing the two would overstate the defect count.
* Severity is configuration. Shipping past a gate is possible, but it is
  recorded in the assumptions appendix, so it becomes an auditable decision
  rather than a silent one.
"""

from __future__ import annotations

from collections.abc import Callable, Iterable, Mapping, Sequence
from dataclasses import dataclass, field

from pharma_layout.errors import InvariantError
from pharma_layout.model.enums import GateStatus, Severity

__all__ = [
    "Evidence",
    "Gate",
    "GateContext",
    "GateResult",
    "ValidationReport",
    "gate",
    "registry",
]

_MAX_SUBJECTS = 25


@dataclass(frozen=True, slots=True)
class Evidence:
    """One measurement a gate made.

    ``observed`` and ``expected`` are strings rather than numbers because a gate
    may measure a count, a ratio, a room id or a set, and the report renders
    them uniformly. The value is in their being *present*, not in their type.
    """

    metric: str
    observed: str
    expected: str
    subjects: tuple[str, ...] = ()

    @property
    def holds(self) -> bool:
        return self.observed == self.expected

    def render(self) -> str:
        line = f"{self.metric}: {self.observed} (expected {self.expected})"
        if self.subjects:
            shown = ", ".join(self.subjects[:_MAX_SUBJECTS])
            more = (
                f" +{len(self.subjects) - _MAX_SUBJECTS} more"
                if len(self.subjects) > _MAX_SUBJECTS
                else ""
            )
            line += f"\n    {shown}{more}"
        return line


@dataclass(frozen=True, slots=True)
class GateResult:
    """The outcome of one gate, inseparable from its evidence."""

    gate_id: str
    title: str
    spec_ref: str
    status: GateStatus
    severity: Severity
    evidence: tuple[Evidence, ...]
    narrative: str

    def __post_init__(self) -> None:
        # NOT_APPLICABLE and BLOCKED are the only outcomes that legitimately
        # have nothing to show: the first because there was nothing to measure,
        # the second because the measurement never ran.
        needs_evidence = self.status in (GateStatus.PASS, GateStatus.FAIL)
        if needs_evidence and not self.evidence:
            raise InvariantError(
                "E-INV-050",
                f"Gate {self.gate_id} reported {self.status.value} with no evidence.",
                context={"gate": self.gate_id, "status": self.status.value},
            )

    @property
    def blocks_release(self) -> bool:
        return self.status is GateStatus.FAIL and self.severity is Severity.BLOCKING

    def render(self) -> str:
        mark = {"PASS": "PASS", "FAIL": "FAIL", "NOT_APPLICABLE": "n/a ", "BLOCKED": "----"}[
            self.status.value
        ]
        return f"[{mark}] {self.gate_id}  {self.title}"


@dataclass(frozen=True, slots=True)
class GateContext:
    """Everything a gate is allowed to look at.

    Deliberately includes the render ledger. A gate reads what was *emitted*
    rather than re-deriving what should have been, which is the difference
    between checking the drawing and checking the intent behind it.
    """

    model: object
    sheets: tuple[object, ...]
    config: object
    #: The one dimension formatter the run used. Present so a gate can
    #: re-render a register value and compare it to what the card shows,
    #: rather than trusting that the two agree.
    formatter: object = None
    #: What was rasterised before the gates ran, one record per drawing. §16k's
    #: release check runs "after rasterisation", so it needs the file rather
    #: than the intention to write one. Empty when the run emits no raster.
    rasters: tuple[object, ...] = ()
    results: Mapping[str, GateResult] = field(default_factory=dict)

    def result(self, gate_id: str) -> GateResult | None:
        return self.results.get(gate_id)


#: A gate returns its evidence; the decorator turns that into a result.
GateFn = Callable[[GateContext], Sequence[Evidence]]


@dataclass(frozen=True, slots=True)
class Gate:
    """A registered check."""

    gate_id: str
    title: str
    spec_ref: str
    default_severity: Severity
    requires: tuple[str, ...]
    fn: GateFn
    narrative_template: str

    def run(self, ctx: GateContext, severity: Severity) -> GateResult:
        """Execute, converting any exception into a FAIL rather than a crash."""
        for dependency in self.requires:
            prior = ctx.result(dependency)
            if prior is not None and prior.status is not GateStatus.PASS:
                return GateResult(
                    self.gate_id,
                    self.title,
                    self.spec_ref,
                    GateStatus.BLOCKED,
                    severity,
                    (),
                    f"Not evaluated: {dependency} did not pass.",
                )
        try:
            evidence = tuple(self.fn(ctx))
        except Exception as exc:  # noqa: BLE001 - a crashing gate must not read as PASS
            return GateResult(
                self.gate_id,
                self.title,
                self.spec_ref,
                GateStatus.FAIL,
                severity,
                (Evidence("gate_execution", type(exc).__name__, "no error", (str(exc)[:200],)),),
                f"The check raised {type(exc).__name__}; treated as a failure because a gate "
                f"that cannot complete has not passed.",
            )

        if not evidence:
            return GateResult(
                self.gate_id,
                self.title,
                self.spec_ref,
                GateStatus.NOT_APPLICABLE,
                severity,
                (),
                "Nothing in this run was subject to this check.",
            )

        failures = tuple(e for e in evidence if not e.holds)
        status = GateStatus.FAIL if failures else GateStatus.PASS
        return GateResult(
            self.gate_id,
            self.title,
            self.spec_ref,
            status,
            severity,
            evidence,
            self._narrate(evidence, failures),
        )

    def _narrate(self, evidence: tuple[Evidence, ...], failures: tuple[Evidence, ...]) -> str:
        """Render prose from the measurements, never from an author's assumption."""
        if failures:
            return "; ".join(e.render().splitlines()[0] for e in failures)
        values = {e.metric: e.observed for e in evidence}
        try:
            return self.narrative_template.format(**values)
        except (KeyError, IndexError):
            # A template referring to a metric the gate did not produce is a
            # defect, but reporting the raw measurements is more useful than
            # failing the run over prose.
            return "; ".join(e.render().splitlines()[0] for e in evidence)


class _Registry:
    """Gate registry, kept ordered by id so runs are reproducible."""

    def __init__(self) -> None:
        self._gates: dict[str, Gate] = {}

    def add(self, g: Gate) -> None:
        if g.gate_id in self._gates:
            raise InvariantError(
                "E-INV-051",
                f"Gate {g.gate_id} is registered twice.",
                context={"gate": g.gate_id},
            )
        self._gates[g.gate_id] = g

    def all(self) -> tuple[Gate, ...]:
        """Every gate, dependency-ordered with ascending id as the tie-break."""
        return tuple(_topological(self._gates))

    def get(self, gate_id: str) -> Gate:
        try:
            return self._gates[gate_id]
        except KeyError:
            raise InvariantError(
                "E-INV-052", f"No gate {gate_id!r}.", context={"gate": gate_id}
            ) from None

    def ids(self) -> tuple[str, ...]:
        return tuple(sorted(self._gates))

    def __len__(self) -> int:
        return len(self._gates)


def _topological(gates: Mapping[str, Gate]) -> Iterable[Gate]:
    """Order by dependency, breaking ties on gate id so the order is stable."""
    done: set[str] = set()
    remaining = dict(sorted(gates.items()))
    while remaining:
        ready = [
            g for g in remaining.values() if all(d in done or d not in gates for d in g.requires)
        ]
        if not ready:
            cycle = ", ".join(sorted(remaining))
            raise InvariantError(
                "E-INV-053",
                f"Gate dependencies form a cycle among: {cycle}.",
                context={"gates": cycle},
            )
        for g in ready:
            yield g
            done.add(g.gate_id)
            del remaining[g.gate_id]


registry = _Registry()


def gate(
    *,
    id: str,  # shadows the builtin deliberately: reads naturally at the decoration site
    title: str,
    spec_ref: str,
    severity: Severity = Severity.BLOCKING,
    requires: tuple[str, ...] = (),
    narrative: str = "",
) -> Callable[[GateFn], GateFn]:
    """Register a gate.

    The function returns evidence; the framework decides PASS or FAIL from
    whether every measurement holds. A gate cannot assert its own status, which
    is the point.
    """

    def decorate(fn: GateFn) -> GateFn:
        registry.add(
            Gate(
                gate_id=id,
                title=title,
                spec_ref=spec_ref,
                default_severity=severity,
                requires=requires,
                fn=fn,
                narrative_template=narrative or "{}",
            )
        )
        return fn

    return decorate


@dataclass(frozen=True, slots=True)
class ValidationReport:
    """Every gate result for one run."""

    results: tuple[GateResult, ...]

    @property
    def failures(self) -> tuple[GateResult, ...]:
        return tuple(r for r in self.results if r.status is GateStatus.FAIL)

    @property
    def blocking(self) -> tuple[GateResult, ...]:
        return tuple(r for r in self.results if r.blocks_release)

    @property
    def passed(self) -> bool:
        return not self.blocking

    def counts(self) -> Mapping[str, int]:
        out: dict[str, int] = {s.value: 0 for s in GateStatus}
        for r in self.results:
            out[r.status.value] += 1
        return out

    def summary(self) -> Mapping[str, object]:
        return {
            "counts": dict(self.counts()),
            "blocking_failures": [r.gate_id for r in self.blocking],
            "results": [
                {
                    "gate_id": r.gate_id,
                    "title": r.title,
                    "spec_ref": r.spec_ref,
                    "status": r.status.value,
                    "severity": r.severity.value,
                    "narrative": r.narrative,
                    "evidence": [
                        {
                            "metric": e.metric,
                            "observed": e.observed,
                            "expected": e.expected,
                            "subjects": list(e.subjects),
                        }
                        for e in r.evidence
                    ],
                }
                for r in self.results
            ],
        }
