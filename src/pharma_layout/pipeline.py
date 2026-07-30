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
from decimal import Decimal
from pathlib import Path

from pharma_layout.config.resolved import ResolvedConfig
from pharma_layout.digest import canonical_json, digest_of
from pharma_layout.errors import DeriveError
from pharma_layout.model.dim import Dim, DimFormatter
from pharma_layout.model.entities import (
    PressureResolution,
    ProvenanceNote,
    RoleTags,
    Room,
    RoomKey,
    SourceRecord,
)
from pharma_layout.model.enums import Confidence, GateStatus, RoomKind, Severity, ZoneClass
from pharma_layout.model.fdm import FacilityDataModel, ScaleCounts
from pharma_layout.model.trace import RuleTrace
from pharma_layout.model.units import Metres, Scale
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
    strict: bool = False
    allow_fail: tuple[str, ...] = ()

    @classmethod
    def build(
        cls,
        config: ResolvedConfig,
        out_dir: Path,
        *,
        strict: bool = False,
        allow_fail: Sequence[str] = (),
    ) -> RunContext:
        return cls(
            config=config,
            scale=Scale(config.decimal("layout.units_per_metre")),
            formatter=DimFormatter.from_config(config),
            out_dir=out_dir,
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


def extract(matrix: Path, ctx: RunContext) -> tuple[tuple[dict[str, str], ...], str]:
    """M0 STUB -- read the workbook into raw rows. Replaced in P1.

    Returns a fixed two-row table so the downstream stages have something
    shaped like real input. The real reader resolves the sheet by header
    quorum, aliases columns, and distinguishes a blank cell from an explicit
    'not applicable'.
    """
    _ = ctx
    rows = (
        {
            "drug": "Product A",
            "operation": "Goods Receipt & Verification",
            "stage": "Raw Material Receipt",
            "cleanroom_grade": "Unclassified / Controlled-Not-Classified (CNC)",
            "process_seq": "10",
            "equipment_category": "Goods Receipt Station",
            "equipment_name": "Receiving Station",
            "qty": "1",
            "utilities": "Electrical Power",
            "hvac_classification": "CNC - Ventilated",
            "differential_pressure": "Room-neutral / not classified",
        },
        {
            "drug": "Product A",
            "operation": "Aseptic Liquid Filling",
            "stage": "Filling",
            "cleanroom_grade": "Grade A (local zone) with Grade B background",
            "process_seq": "20",
            "equipment_category": "Liquid Filling Line",
            "equipment_name": "Filling Line",
            "qty": "1",
            "utilities": "WFI, Compressed Air",
            "hvac_classification": "ISO 5 (Grade A) within ISO 7 (Grade B) background",
            "differential_pressure": "Positive, cascading from Grade A outward",
        },
    )
    return rows, f"stub:{matrix.name}"


def normalize(raw: tuple[dict[str, str], ...], ctx: RunContext) -> tuple[SourceRecord, ...]:
    """M0 STUB -- resolve raw cells to the canonical vocabulary. Replaced in P1.

    The real implementation runs the ordered rule lists, records every
    unmatched value, and cross-checks the grade column against HVAC.
    """
    _ = ctx
    return tuple(
        SourceRecord(
            sid=f"EM-{i + 1:04d}",
            row_index=i + 1,
            drug=row["drug"],
            ingredient=None,
            option=None,
            stage=row["stage"],
            operation=row["operation"],
            process_seq=int(row["process_seq"]),
            equipment_category=row["equipment_category"],
            equipment_name=row["equipment_name"],
            equipment_model=None,
            equipment_function=None,
            qty=int(row["qty"]),
            qty_confidence=Confidence.CONFIRMED,
            utilities=tuple(s.strip() for s in row["utilities"].split(",")),
            cleanroom_grade_raw=row["cleanroom_grade"],
            hvac_classification_raw=row["hvac_classification"],
            differential_pressure_raw=row["differential_pressure"],
        )
        for i, row in enumerate(raw)
    )


def derive(
    records: tuple[SourceRecord, ...], ctx: RunContext, *, input_digest: str
) -> FacilityDataModel:
    """M0 STUB -- build the canonical model. Replaced in P2.

    One room per record, no sharing engine, no change rooms, no support rooms.
    The real implementation groups by derivation key, evaluates the five
    sharing criteria per drug pair, inserts change rooms at grade boundaries
    and computes dimensions from the three-component area formula.
    """
    if not records:
        raise DeriveError(
            "E-DRV-001",
            "No equipment rows survived ingest, so no room can be derived.",
            remediation="Check the input with `pharmalayout inspect`; an empty facility is "
            "worse than a refusal.",
            context={"records": 0},
        )

    cfg = ctx.config
    zones = cfg.seq("zones.sequence")
    default_zone = str(zones[0])
    fallback = cfg.mapping("dimensions.room_dim_assumed_by_zone")[default_zone]

    rooms = tuple(
        Room(
            room_id=f"R-{i + 1:02d}",
            key=RoomKey(rec.operation.lower(), (rec.cleanroom_grade_raw or "").lower()),
            name=rec.operation,
            zone=default_zone,
            zone_class=ZoneClass.UNCLASSIFIED_CNC,
            background_class=None,
            kind=RoomKind.MATRIX,
            drugs=(rec.drug,),
            sharing=None,
            records=(rec,),
            dims=Dim(Metres(Decimal(str(fallback[0]))), Metres(Decimal(str(fallback[1])))),
            dims_confidence=Confidence.ASSUMED,
            pressure=PressureResolution(
                None,
                rec.sid,
                rec.differential_pressure_raw,
                RuleTrace.of("stub.pressure", "unresolved", confidence=Confidence.ASSUMED),
            ),
            icons=(),
            confidence=Confidence.ASSUMED,
            traces=(RuleTrace.of("stub.derive", rec.operation, confidence=Confidence.ASSUMED),),
            lead_process_seq=rec.process_seq,
        )
        for i, rec in enumerate(records)
    )

    model = FacilityDataModel(
        spec_version=cfg.text("meta.spec_version"),
        lookup_version=cfg.text("meta.lookup_version"),
        lookup_digest=cfg.digest(),
        input_digest=input_digest,
        option_selected=None,
        sharing_policy_id="stub",
        numbering_scheme="flat",
        drugs=tuple(sorted({r.drug for r in records})),
        records=records,
        rooms=rooms,
        equipment=(),
        buildings=(),
        site=(),
        routes=(),
        flows=(),
        sheets=(),
        roles=RoleTags(),
        zone_codes=tuple(sorted((str(k), str(v)) for k, v in cfg.mapping("zones.codes").items())),
        assumptions=(),
        open_items=(
            ProvenanceNote(
                Confidence.ASSUMED,
                "M0",
                "This package was produced by the walking-skeleton pipeline. Room derivation, "
                "layout and rendering are stubs; no value on it is engineering-meaningful.",
            ),
        ),
        counts=ScaleCounts(
            drugs=len({r.drug for r in records}),
            source_rows=len(records),
            rooms=len(rooms),
            equipment_items=0,
            buildings=0,
            sheets=0,
            room_rows=0,
            corridors=0,
        ),
    )
    model.invariants()
    return model


def layout(model: FacilityDataModel, ctx: RunContext) -> FacilityDataModel:
    """M0 STUB -- place rooms on sheets. Replaced in P3.

    Returns the model unchanged, so the renderer draws from dimensions alone.
    The real implementation packs cards sized from each room's own footprint,
    wraps rows at the width or ten-room limit, inserts corridor bands, derives
    door edges from row position and routes the flow overlay.
    """
    _ = ctx
    return replace(model, counts=replace(model.counts, buildings=1, sheets=1))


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
    raw, source_note = extract(matrix, ctx)
    records = normalize(raw, ctx)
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
            "source": source_note,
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
