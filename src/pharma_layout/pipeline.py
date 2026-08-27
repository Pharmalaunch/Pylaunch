"""The six stages, and the only module that knows their order.

    extract   -> raw rows            (reading the workbook)
    normalize -> source records      (canonical vocabulary, sentinels resolved)
    derive    -> facility model      (rooms, equipment, dimensions, flows)
    layout    -> facility model      (+ placements, doors, routes, sheets)
    render    -> rendered sheets     (svg bytes + geometry ledger)
    rasterise -> written rasters     (the png beside each drawing, read back)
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
from typing import Final

from pharma_layout.config.resolved import ResolvedConfig
from pharma_layout.derive.facility import build_facility
from pharma_layout.digest import canonical_json, digest_of
from pharma_layout.ingest.sources import has_source_tabs, read_sources
from pharma_layout.ingest.workbook import RawTable, read_matrix
from pharma_layout.layout.plan import build_layout
from pharma_layout.model.dim import DimFormatter
from pharma_layout.model.entities import ProvenanceNote, SourceRecord
from pharma_layout.model.enums import Confidence, GateStatus, Severity
from pharma_layout.model.fdm import FacilityDataModel
from pharma_layout.model.units import Scale
from pharma_layout.naming import artifact_name
from pharma_layout.normalize.rows import normalize_rows
from pharma_layout.render.canvas import RenderedSheet
from pharma_layout.render.release import RasterSheet, write_raster
from pharma_layout.render.sheet import render_sheets
from pharma_layout.report.file1 import write_file1
from pharma_layout.report.file2 import write_file2
from pharma_layout.report.file3 import write_file3
from pharma_layout.report.file4 import write_file4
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
    #: The second run parameter of the revised §5a, beside the option: which
    #: ranked vendor choice a Vendor List row has to carry to be read.
    vendor_choice: str | None = None
    #: The companion Vendor List workbook, where the run has one. Absent is
    #: ordinary rather than exceptional -- the two matrix tabs are enough to
    #: build a facility, and Step 3 has not necessarily run yet.
    vendor_list: Path | None = None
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
        vendor_choice: str | None = None,
        vendor_list: Path | None = None,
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
            vendor_choice=vendor_choice,
            vendor_list=vendor_list,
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
    #: What was rasterised before the gates ran. Empty when `output.emit` does
    #: not ask for a raster, which is a legitimate run rather than a failure.
    rasters: tuple[RasterSheet, ...] = ()


# --------------------------------------------------------------------- stages


def extract(matrix: Path, ctx: RunContext) -> RawTable:
    """Read the workbook: resolve the sheet, map headers, keep raw text.

    A Step 2 workbook carries the two tabs the revised §5a names, and is read
    through the three-source resolver; a flat Equipment Matrix is read the way
    it always was. The shape is detected rather than flagged, because the file
    already says which it is and a flag would be one more thing to get wrong.
    """
    if has_source_tabs(matrix):
        return read_sources(
            matrix,
            ctx.config,
            vendor_list=ctx.vendor_list,
            option=ctx.option,
            vendor_choice=ctx.vendor_choice,
        )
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
    """Place every room, renumber from the packed coordinates, plan the sheets."""
    placed = build_layout(model, ctx.config, ctx.scale).model
    return replace(placed, open_items=(*placed.open_items, *_undelivered(ctx)))


def _undelivered(ctx: RunContext) -> tuple[ProvenanceNote, ...]:
    """What this run does not produce, derived rather than recited.

    The note this replaces was a sentence written when the card carried three
    fields, and it went on being printed after the badge, the pressure regime,
    the equipment block and the watermark were built and the legend was drawn.
    A reader was told four present fields were absent.

    A disclosure that is out of date is worse than none, because someone acts
    on it. So each clause is a question asked at the moment it is written, and
    a clause disappears when the thing it names gets built -- which the §18a
    sheet-set clause just did: it said only the floor plan was drawn, and all
    three pages now are.
    """
    notes: list[ProvenanceNote] = []
    asked = {str(x) for x in ctx.config.seq("output.emit")}
    absent = sorted(asked - EMITTABLE)
    if absent:
        notes.append(
            ProvenanceNote(
                Confidence.ASSUMED,
                "6",
                f"`output.emit` asks for {', '.join(absent)}, which this build has no writer "
                f"for; the run produces {', '.join(sorted(asked & EMITTABLE))}. These are "
                "machine-readable trace exports, not deliverables -- every value they would "
                "carry is already in `model` (the canonical model this run wrote) and in File 1, "
                "the Room Register, which the drawing names as authoritative for all of them.",
                subjects=tuple(absent),
            )
        )
    return tuple(notes)


def render(model: FacilityDataModel, ctx: RunContext) -> tuple[RenderedSheet, ...]:
    """Draw the sheets. The canvas and ledger are real; the composition is minimal."""
    return render_sheets(model, ctx.config, ctx.formatter, ctx.scale, ctx.out_dir)


#: The `output.emit` targets this build can actually write. Named here so the
#: gap between what configuration asks for and what the code produces is a set
#: difference rather than a sentence somebody has to remember to update. A
#: target moves into this set on the day its writer lands, and the disclosure
#: naming it disappears by itself -- `file1` did exactly that when the Room
#: Register writer arrived, having been listed and quietly dropped before it.
EMITTABLE: Final[frozenset[str]] = frozenset(
    {"file1", "equipment", "file3", "file2", "file4", "model", "validation", "raster"}
)


def _emit(ctx: RunContext) -> set[str]:
    """What this run is asked for, intersected with what this build can write."""
    return {str(x) for x in ctx.config.seq("output.emit")} & EMITTABLE


def _drawings(sheets: Sequence[RenderedSheet]) -> tuple[Path, ...]:
    """One path per file, not per sheet.

    A split File 2 is three pages inside one artifact, so three RenderedSheets
    name the same path and listing it three times would report a package of
    five files that has three.
    """
    seen: list[Path] = []
    for sheet in sheets:
        path = Path(sheet.path)
        if path not in seen:
            seen.append(path)
    return tuple(seen)


def rasterise(sheets: tuple[RenderedSheet, ...], ctx: RunContext) -> tuple[RasterSheet, ...]:
    """Write the raster beside each drawing, and read each one back.

    A step of its own, ahead of ``validate``, because §16k's release gate runs
    "after rasterisation" and §16j wants a pass "before rasterisation, and again
    after". While this happened inside ``report()`` there was no moment at which
    either could execute.

    One raster per *drawing*, not per sheet: eight pages of a split File 2 are
    one artifact, and eight RenderedSheets name the same path.
    """
    if "raster" not in _emit(ctx):
        return ()
    return tuple(write_raster(path) for path in _drawings(sheets))


def validate(
    model: FacilityDataModel,
    sheets: tuple[RenderedSheet, ...],
    ctx: RunContext,
    rasters: tuple[RasterSheet, ...] = (),
) -> ValidationReport:
    """Run every enabled gate against the model and what was actually emitted."""
    return run_gates(
        GateContext(
            model=model,
            sheets=sheets,
            config=ctx.config,
            formatter=ctx.formatter,
            rasters=rasters,
        ),
        severity_for=ctx.severity_for,
    )


def _downgrades(validation: ValidationReport, ctx: RunContext) -> tuple[ProvenanceNote, ...]:
    """One open item per gate the run was told to ship past.

    ``--allow-fail`` turns a blocking gate advisory, and the CLI's help has
    always said the downgrade is recorded. Nothing recorded it. The flag was
    reachable only from a terminal, where the operator typing it is the
    operator reading the summary, so the gap stayed invisible -- and it stops
    being invisible the moment a page offers the same button to somebody who
    did not type anything.

    So the *result* is recorded, not the request: a gate that was downgraded
    and then passed anyway raises nothing, because nothing was shipped past.
    Only a check that actually failed and was overridden becomes an open item,
    carrying the gate's own narrative so a reviewer sees what it objected to
    rather than only that something was silenced.
    """
    if not ctx.allow_fail:
        return ()
    return tuple(
        ProvenanceNote(
            Confidence.CONFLICT,
            "20",
            f"{result.gate_id} ({result.title}) failed and was downgraded to advisory for this "
            f"run, so the package was written despite it. The gate reported: {result.narrative}",
            subjects=(result.gate_id,),
        )
        for result in validation.results
        if result.gate_id in ctx.allow_fail and result.status is GateStatus.FAIL
    )


def report(
    model: FacilityDataModel,
    sheets: tuple[RenderedSheet, ...],
    validation: ValidationReport,
    ctx: RunContext,
) -> tuple[Path, ...]:
    """Write the machine artifacts. The governing document arrives in P6."""
    emit = _emit(ctx)
    written: list[Path] = []
    ctx.out_dir.mkdir(parents=True, exist_ok=True)

    if "file1" in emit:
        written.append(write_file1(model, ctx.config, ctx.formatter, ctx.out_dir))
    if "equipment" in emit:
        written.append(write_file2(model, ctx.config, ctx.formatter, ctx.out_dir))
    if "file3" in emit:
        written.append(write_file3(model, ctx.config, ctx.formatter, ctx.scale, ctx.out_dir))
    if "file4" in emit:
        written.append(write_file4(model, ctx.config, ctx.formatter, ctx.scale, ctx.out_dir))
    if "model" in emit:
        path = ctx.out_dir / artifact_name(ctx.config, "model", ".json")
        path.write_text(canonical_json(model.summary(), indent=2) + "\n", encoding="utf-8")
        written.append(path)
    if "validation" in emit:
        path = ctx.out_dir / artifact_name(ctx.config, "validation", ".json")
        path.write_text(canonical_json(validation.summary(), indent=2) + "\n", encoding="utf-8")
        written.append(path)

    drawings = _drawings(sheets)
    written.extend(drawings)

    # §7 makes the raster the deliverable and the vector "its deterministic
    # vector source". It is already written -- the `rasterise` step put it there
    # before the gates ran, because §16k's release check has to be able to read
    # it -- so this lists it rather than producing it a second time.
    if "raster" in emit:
        written.extend(path.with_suffix(".png") for path in drawings)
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
    rasters = rasterise(sheets, ctx)
    validation = validate(model, sheets, ctx, rasters)
    model = replace(model, open_items=(*model.open_items, *_downgrades(validation, ctx)))

    artifacts = (
        report(model, sheets, validation, ctx)
        if not (ctx.strict and not validation.passed)
        else report(model, (), validation, ctx)
    )

    return RunResult(
        model=model,
        sheets=sheets,
        validation=validation,
        artifacts=artifacts,
        rasters=rasters,
    )


def gate_status_counts(validation: ValidationReport) -> dict[str, int]:
    """Convenience for the CLI's run summary."""
    return {s.value: sum(1 for r in validation.results if r.status is s) for s in GateStatus}
