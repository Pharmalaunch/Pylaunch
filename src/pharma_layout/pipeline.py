"""The six stages, and the only module that knows their order.

    extract   -> raw rows            (reading the workbook)
    normalize -> source records      (canonical vocabulary, sentinels resolved)
    derive    -> facility model      (rooms, equipment, dimensions, flows)
    layout    -> facility model      (+ placements, doors, routes, sheets)
    render    -> rendered sheets     (svg bytes + geometry ledger)
    validate  -> validation report   (computed gates)
    report    -> written artifacts

Each stage is a pure function of the previous stage's output plus the run
context. No stage imports a later one -- ``tests/test_static_guards.py`` proves
it -- which is what keeps every stage independently testable and lets the
determinism gate re-run the whole thing in a fresh interpreter.

**On the stubs.** Several stages below are marked ``M0 STUB``. They exist so the
pipeline runs end to end from day one: a real artifact is written, the CLI works,
the gates execute. Each later phase replaces one stub against a pipeline that
already works, rather than integrating six half-finished stages at the end --
which is where projects of this shape usually slip. Every stub is loud about
being one, in its docstring and in the run report.
"""

from __future__ import annotations

from collections.abc import Sequence
from dataclasses import dataclass, replace
from pathlib import Path

from pharma_layout.config.resolved import ResolvedConfig
from pharma_layout.derive.facility import build_facility
from pharma_layout.digest import canonical_json, digest_of
from pharma_layout.ingest.workbook import RawTable, read_matrix
from pharma_layout.model.dim import DimFormatter
from pharma_layout.model.entities import ProvenanceNote, SourceRecord
from pharma_layout.model.enums import Confidence, GateStatus, Severity
from pharma_layout.model.fdm import FacilityDataModel
from pharma_layout.model.units import Scale
from pharma_layout.normalize.rows import normalize_rows
from pharma_layout.render.canvas import RenderedSheet
from pharma_layout.render.sheet import render_sheets
from pharma_layout.validate.gate import GateContext, ValidationReport, registry
from pharma_layout.validate.runner import run_gates

__all__ = ["RunContext", "RunResult", "generate"]


@dataclass(frozen=True, slots=True)
class RunContext:
    """Everything a stage needs that is not the previous stage's output.

    Assembled once and threaded through, rather than each stage reaching for
    globals. That is what makes a stage callable in a test with a synthetic
    config and no filesystem.
    """

    config: ResolvedConfig
    scale: Scale
    formatter: DimFormatter
    out_dir: Path
    sheet: str | None = None
    option: str | None = None
    strict: bool = False
    allow_fail: tuple[str, ...] = ()

    @classmethod
    def build(
        cls,
        config: ResolvedConfig,
        out_dir: Path,
        *,
        sheet: str | None = None,
        option: str | None = None,
        strict: bool = False,
        allow_fail: Sequence[str] = (),
    ) -> RunContext:
        return cls(
            config=config,
            scale=Scale(config.decimal("layout.units_per_metre")),
            formatter=DimFormatter.from_config(config),
            out_dir=out_dir,
            sheet=sheet,
            option=option,
            strict=strict,
            allow_fail=tuple(sorted(allow_fail)),
        )

    def severity_for(self, gate_id: str) -> Severity | None:
        """Resolve a gate's severity, honouring config and ``--allow-fail``.

        A downgrade requested on the command line is recorded in the
        assumptions appendix by the report stage, so shipping past a gate is an
        auditable act rather than an invisible one.
        """
        if gate_id in self.allow_fail:
            return Severity.ADVISORY
        path = f"gates.{gate_id}"
        if self.config.has(f"{path}.enabled") and not self.config.flag(f"{path}.enabled"):
            return None
        if self.config.has(f"{path}.severity"):
            return Severity(self.config.text(f"{path}.severity"))
        return registry.get(gate_id).default_severity


@dataclass(frozen=True, slots=True)
class RunResult:
    model: FacilityDataModel
    sheets: tuple[RenderedSheet, ...]
    validation: ValidationReport
    artifacts: tuple[Path, ...]


# --------------------------------------------------------------------- stages


def extract(matrix: Path, ctx: RunContext) -> RawTable:
    """Read the workbook: resolve the sheet, map headers, keep raw text."""
    return read_matrix(matrix, ctx.config, sheet=ctx.sheet, option=ctx.option)


def normalize(raw: RawTable, ctx: RunContext) -> tuple[SourceRecord, ...]:
    """Resolve raw cells to typed records with the canonical vocabulary."""
    return normalize_rows(raw, ctx.config).records


def derive(
    records: tuple[SourceRecord, ...], ctx: RunContext, *, input_digest: str
) -> FacilityDataModel:
    """Build the canonical model: rooms, sharing, dimensions, provenance."""
    return build_facility(
        records, ctx.config, input_digest=input_digest, option_selected=ctx.option
    )


def layout(model: FacilityDataModel, ctx: RunContext) -> FacilityDataModel:
    """M0 STUB -- place rooms on sheets. Replaced in P3.

    Returns the model unchanged, so the renderer draws from dimensions alone.
    The real implementation packs cards sized from each room's own footprint,
    wraps rows at the width or ten-room limit, inserts corridor bands, derives
    door edges from row position, routes the flow overlay and *renumbers* the
    rooms from the packed coordinates -- the ids derive assigned reflect the
    candidate order, which §9 forbids as a final numbering.
    """
    _ = ctx
    return replace(
        model,
        counts=replace(model.counts, buildings=1, sheets=1),
        open_items=(
            *model.open_items,
            ProvenanceNote(
                Confidence.ASSUMED,
                "7a, 9, 18",
                "Layout and rendering are still stubs in this build: rooms are drawn on a plain "
                "grid with no corridors, doors, routes or flow overlay, and Room_IDs follow the "
                "candidate order rather than the packed reading order.",
            ),
        ),
    )


def render(model: FacilityDataModel, ctx: RunContext) -> tuple[RenderedSheet, ...]:
    """Draw the sheets. The canvas and ledger are real; the composition is minimal."""
    return render_sheets(model, ctx.config, ctx.formatter, ctx.scale, ctx.out_dir)


def validate(
    model: FacilityDataModel, sheets: tuple[RenderedSheet, ...], ctx: RunContext
) -> ValidationReport:
    """Run every enabled gate against the model and what was actually emitted."""
    return run_gates(
        GateContext(model=model, sheets=sheets, config=ctx.config, formatter=ctx.formatter),
        severity_for=ctx.severity_for,
    )


def report(
    model: FacilityDataModel,
    sheets: tuple[RenderedSheet, ...],
    validation: ValidationReport,
    ctx: RunContext,
) -> tuple[Path, ...]:
    """Write the machine artifacts. The governing document arrives in P6."""
    emit = {str(x) for x in ctx.config.seq("output.emit")}
    written: list[Path] = []
    ctx.out_dir.mkdir(parents=True, exist_ok=True)

    if "model" in emit:
        path = ctx.out_dir / "model.json"
        path.write_text(canonical_json(model.summary(), indent=2) + "\n", encoding="utf-8")
        written.append(path)
    if "validation" in emit:
        path = ctx.out_dir / "validation.json"
        path.write_text(canonical_json(validation.summary(), indent=2) + "\n", encoding="utf-8")
        written.append(path)

    written.extend(Path(s.path) for s in sheets)
    return tuple(written)


# ------------------------------------------------------------------ orchestration


def generate(matrix: Path, ctx: RunContext) -> RunResult:
    """Run the whole pipeline.

    Artifacts are written even when a blocking gate fails. A reviewer who needs
    to see *why* something failed should not have to re-run with a different
    flag to get the drawing that failed; ``--strict`` inverts that for callers
    who would rather have nothing than something wrong.

    A failed gate is reported, not raised. Whether it should stop a build is
    policy, and policy belongs to the caller -- the CLI turns it into exit
    code 3, while a programmatic user checks ``result.validation.passed``.
    """
    table = extract(matrix, ctx)
    records = normalize(table, ctx)
    input_digest = digest_of(
        {
            "records": [
                {
                    "sid": r.sid,
                    "drug": r.drug,
                    "operation": r.operation,
                    "grade": r.cleanroom_grade_raw,
                    "seq": r.process_seq,
                }
                for r in records
            ],
            "sheet": table.sheet,
            "option": table.option_selected,
        },
        length=16,
    )

    model = layout(derive(records, ctx, input_digest=input_digest), ctx)
    model.invariants()

    sheets = render(model, ctx)
    validation = validate(model, sheets, ctx)

    artifacts = (
        report(model, sheets, validation, ctx)
        if not (ctx.strict and not validation.passed)
        else report(model, (), validation, ctx)
    )

    return RunResult(model=model, sheets=sheets, validation=validation, artifacts=artifacts)


def gate_status_counts(validation: ValidationReport) -> dict[str, int]:
    """Convenience for the CLI's run summary."""
    return {s.value: sum(1 for r in validation.results if r.status is s) for s in GateStatus}
