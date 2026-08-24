"""The whole run, from a drugs list to the finished set.

Six stages, and until now the only place their order was written down was a
README code block and whatever the operator typed:

    matrix    -> Equipment Matrix 1   (Step 1: drugs list expanded)
    combine   -> Equipment Matrix 2   (Step 2: grouped, three tabs)
    vendors   -> Vendor List          (Step 3: the sizing formula + the cache)
    generate  -> the facility         (the registers, the plan, the schematics)
    plan      -> twelve documents     (the planning set)
    sop       -> the SOP set          (Step 4's manual)

**One definition, because two would disagree.** The command line chained these
by shell; a second front end chaining them again in its own code would be a
second answer to "what is the chain", and the two would drift the first time a
stage grew an argument. Everything that wants to run the whole thing calls
:func:`run_chain` -- the ``run`` command does, and so does the local app.

**Where the run enters is read from the file, not asked.** A drugs list, an
Equipment Matrix and a Step 2 workbook are three different starting points, and
which one is on disk is a fact about the file rather than a question worth
putting to somebody. :func:`entry_of` reads the sheet names and says.

**Filling is still not a side effect.** The chain reads the vendor cache and
runs offline; it fills only when handed a transport, and re-quotes only when
told to, because a re-quote changes prices, which changes machine counts, which
changes room sizes, which changes every coordinate on the drawing. That should
be something a person decided.
"""

from __future__ import annotations

from collections.abc import Callable
from dataclasses import dataclass, field
from decimal import Decimal
from enum import Enum
from pathlib import Path
from typing import Final
from zipfile import BadZipFile

from openpyxl import load_workbook

from pharma_layout.config.resolved import ResolvedConfig
from pharma_layout.errors import MatrixError
from pharma_layout.ingest.sources import has_source_tabs
from pharma_layout.matrix.build import build as build_matrix
from pharma_layout.matrix.build import read_drugs
from pharma_layout.matrix.combine import SOURCE_TABS, combine
from pharma_layout.matrix.plantsource import read_plant
from pharma_layout.matrix.release import Release, write_release
from pharma_layout.matrix.workbook import write_matrix
from pharma_layout.vendor.clusters import cluster_of, clusters_in
from pharma_layout.vendor.filler import FillReport, Transport, fill_cache
from pharma_layout.vendor.options import OPTION_COLUMNS, UNRESOLVED
from pharma_layout.vendor.overlay import write_enriched_pair
from pharma_layout.vendor.release import write_vendor_release
from pharma_layout.vendor.vendors import (
    DEFAULT_OEE,
    DEFAULT_OPERATING_HOURS,
    DEFAULT_WORKING_DAYS,
    VendorCache,
    demands_for,
    legacy_keys_in,
    missing_contexts,
    scales_for,
)

__all__ = [
    "CACHE_NAME",
    "EM1_NAME",
    "EM2_NAME",
    "FACILITY_DIR",
    "VENDOR_LIST_NAME",
    "ChainResult",
    "Entry",
    "Stage",
    "StageReport",
    "chain_refusal",
    "entry_of",
    "run_chain",
]

#: Where each group leaves its output, relative to the run directory. Two front
#: ends write these and one resolver looks for them: this module writes them
#: while chaining, and :mod:`pharma_layout.stages.runner` both writes them and
#: hunts a previous run's leftovers for them. Spelled once here, at the lowest
#: point both can reach -- ``stages`` imports this module and not the reverse --
#: because a second spelling in either is how the two come to disagree about
#: where a file is, and the way that failure presents is a stage reporting that
#: the file it needs was never produced while it sits in the directory under
#: another name.
EM1_NAME: Final = "Equipment_Matrix_1.xlsx"
EM2_NAME: Final = "Equipment_Matrix_2.xlsx"
VENDOR_LIST_NAME: Final = "Vendor_List.xlsx"
CACHE_NAME: Final = "vendor_cache.json"
FACILITY_DIR: Final = "facility"


class Entry(Enum):
    """Which of the three starting points a file is.

    Read from the workbook's sheet names, which is the only evidence that does
    not depend on what somebody named the file.
    """

    DRUGS = "drugs"
    MATRIX = "matrix"
    COMBINED = "combined"

    @property
    def label(self) -> str:
        return _ENTRY_LABELS[self]


_ENTRY_LABELS: Final[dict[Entry, str]] = {
    Entry.DRUGS: "a drugs list",
    Entry.MATRIX: "an Equipment Matrix",
    Entry.COMBINED: "a Step 2 workbook",
}

#: Both predicates are borrowed rather than restated. A file this module calls a
#: matrix is exactly a file :func:`combine` can open, and one it calls combined
#: is exactly one Step 5's reader treats as three sources -- restating either
#: set here produced a workbook the two halves disagreed about, which is how
#: this comment came to be written.


class Stage(Enum):
    """The six, in the order they run."""

    MATRIX = "matrix"
    COMBINE = "combine"
    VENDORS = "vendors"
    FACILITY = "generate"
    PLANNING = "plan"
    SOP = "sop"


@dataclass(frozen=True, slots=True)
class StageReport:
    """What one stage produced, for a caller that wants to show progress."""

    stage: Stage
    artifacts: tuple[Path, ...]
    #: One line a person can read. Not parsed by anything.
    headline: str
    skipped: bool = False


@dataclass(frozen=True, slots=True)
class ChainResult:
    """Everything the run produced, and what it had to say about it."""

    entry: Entry
    option: str
    reports: tuple[StageReport, ...]
    #: The intermediate workbooks, kept because the later stages read them and
    #: a reviewer opening the folder should find the inputs beside the outputs.
    matrix: Path | None
    combined: Path
    vendor_list: Path
    cache: Path
    fill: FillReport | None
    #: Contexts the cache still cannot answer. Their rows carry the lookup
    #: marker; a run with these is honest rather than wrong.
    unanswered: tuple[str, ...]
    blocking: tuple[str, ...] = field(default_factory=tuple)
    #: Step 2 §12's release sentence, released "only after all blocking
    #: assertions pass". Carried rather than composed by whoever prints it: a
    #: run that Step 2 refused never reaches the line that would set it, so
    #: there is no way to report the sentence over a workbook that failed.
    release: str = ""
    #: §10's non-blocking failures, one line each. A13 is the only assertion
    #: that can be here, and "PASS, and the Summary is short a count" is two
    #: facts -- printing the first alone is what A13 exists to prevent.
    release_warnings: tuple[str, ...] = field(default_factory=tuple)

    @property
    def artifacts(self) -> tuple[Path, ...]:
        return tuple(path for report in self.reports for path in report.artifacts)

    @property
    def passed(self) -> bool:
        return not self.blocking


def entry_of(path: Path) -> Entry:
    """Which starting point this workbook is.

    Sheet names, in one pass, deciding between three shapes. A Step 2 workbook
    carries both of its own tabs; an Equipment Matrix carries one; anything
    else with rows is a drugs list, which is the shape with no reserved tab name
    at all and therefore the one that has to be inferred last.
    """
    if not path.is_file():
        raise MatrixError(
            "E-MTX-005",
            f"No such input file: {path}",
            remediation="Check the path to the drugs list or Equipment Matrix.",
            context={"path": str(path)},
        )
    try:
        workbook = load_workbook(path, read_only=True)
        names = {str(name).strip().casefold() for name in workbook.sheetnames}
        workbook.close()
    except (OSError, ValueError, BadZipFile) as exc:
        raise MatrixError(
            "E-MTX-006",
            f"{path.name} could not be opened as a workbook.",
            remediation="Supply an .xlsx or .xlsm file saved by Excel or this tool.",
            context={"path": str(path), "reason": str(exc)[:120]},
        ) from exc

    if has_source_tabs(path):
        return Entry.COMBINED
    if any(tab in names for tab in SOURCE_TABS):
        return Entry.MATRIX
    return Entry.DRUGS


def chain_refusal(matrix: Path) -> str:
    """Why the chain cannot run on this workbook, or empty where it can.

    **Every stage that can refuse for a column is asked here, and nowhere
    else.** The facility stage draws from a flat thirteen-column sheet; Step 2
    needs the forty-two Step 1 writes, because grouping is defined by Option,
    Stage, Operation, Category and Name, and a sheet with no Option column has
    no tiers to group within; Step 3 then needs five more for its cache key.

    A caller asking "can I offer the whole package?" must not answer it by
    listing those stages itself. The first version of that question lived in
    the app and asked only Step 2, so a workbook with an Option column and no
    Equipment Function passed the check and failed two stages later, having
    already written half a package. A stage that grows a requirement now has one
    place to be added to, next to the code that runs it.

    Asked by *doing* the work rather than by inspecting headers: the stages own
    what they need, and a list of required columns kept here would be a second
    statement of it -- right until one of them changed.
    """
    try:
        legacy_keys_in(combine(matrix))
    except MatrixError as exc:
        return exc.message
    return ""


def run_chain(
    source: Path,
    config: ResolvedConfig,
    out_dir: Path,
    *,
    option: str,
    vendor_choice: str = "1",
    cache: Path | None = None,
    transport: Transport | None = None,
    transport_name: str = "unfilled",
    refresh: bool = False,
    with_options_report: bool = True,
    oee: Decimal = DEFAULT_OEE,
    working_days: int = DEFAULT_WORKING_DAYS,
    operating_hours: int = DEFAULT_OPERATING_HOURS,
    gate: bool = True,
    on_stage: Callable[[Stage], None] | None = None,
    on_lookup: Callable[[int, int], None] | None = None,
) -> ChainResult:
    """Run every stage the input does not already stand past.

    ``transport`` is the whole of the network surface. Pass none and the run is
    offline: the cache is read, anything missing is flagged, and the vendor rows
    say so. Pass one and the contexts the cache lacks are answered, once, and
    written as they arrive -- so a run interrupted at the ninetieth of
    ninety-four keeps eighty-nine.

    ``on_stage`` and ``on_lookup`` are for a caller drawing a progress bar. They
    are told what happened; they cannot change what happens.
    """
    from pharma_layout.stages.contracts import assert_em2, assert_source_workbook  # noqa: PLC0415

    assert_source_workbook(source)
    entry = entry_of(source)
    out_dir.mkdir(parents=True, exist_ok=True)
    cache_path = cache if cache is not None else out_dir / CACHE_NAME

    reports: list[StageReport] = []
    matrix_path, combined_path, _processed, _groups, released = _workbooks(
        source,
        entry,
        out_dir,
        reports,
        config=config,
        operating_hours=operating_hours,
        on_stage=on_stage,
    )

    # The barrier between groups. Every later stage reads this file rather than
    # anything group 1 left in memory, so a matrix that lost a tab has to fail
    # here -- naming the file -- rather than four stages on, naming a column.
    assert_em2(combined_path)

    vendor_path, fill, unanswered, _enriched, _report, _rows, _answered = _vendors(
        combined_path,
        out_dir,
        reports,
        config=config,
        cache_path=cache_path,
        transport=transport,
        transport_name=transport_name,
        refresh=refresh,
        with_options_report=with_options_report,
        oee=oee,
        working_days=working_days,
        operating_hours=operating_hours,
        on_stage=on_stage,
        on_lookup=on_lookup,
    )

    blocking = _documents(
        combined_path,
        config,
        out_dir,
        reports,
        option=option,
        vendor_choice=vendor_choice,
        vendor_list=vendor_path,
        oee=oee,
        working_days=working_days,
        operating_hours=operating_hours,
        gate=gate,
        on_stage=on_stage,
    )

    return ChainResult(
        entry=entry,
        option=option,
        reports=tuple(reports),
        matrix=matrix_path,
        combined=combined_path,
        vendor_list=vendor_path,
        cache=cache_path,
        fill=fill,
        unanswered=unanswered,
        blocking=blocking,
        release=released.text,
        release_warnings=tuple(
            f"{a.aid} {a.title}: {a.detail}" for a in released.warnings
        ),
    )


def _workbooks(
    source: Path,
    entry: Entry,
    out_dir: Path,
    reports: list[StageReport],
    *,
    config: ResolvedConfig,
    operating_hours: int,
    on_stage: Callable[[Stage], None] | None,
) -> tuple[Path | None, Path, int, int, Release]:
    """Step 1 and Step 2 -- whichever of them this input does not stand past.

    Returns the two paths, the two counts and Step 2's release. The counts are
    returned rather than left to be read back out of the stage report's
    sentence: a caller parsing prose for a number gets a different answer the
    day the sentence is reworded, and the sentence is written for a person. The
    release carries §12's text and §10's thirteen results for the same reason --
    a caller that recomposed either would be stating a conclusion it did not
    reach.
    """
    matrix_path: Path | None = None
    if entry is Entry.DRUGS:
        _announce(on_stage, Stage.MATRIX)
        drugs = read_drugs(source)
        plan = build_matrix(drugs, operating_hours=operating_hours)
        matrix_path = out_dir / EM1_NAME
        write_matrix(plan, matrix_path, operating_hours=operating_hours)
        reports.append(
            StageReport(
                Stage.MATRIX,
                (matrix_path,),
                f"{len(plan.rows)} row(s) from {len(plan.drugs)} drug(s)",
            )
        )
    else:
        reports.append(
            StageReport(Stage.MATRIX, (), f"the input is already {entry.label}", skipped=True)
        )
        matrix_path = source if entry is Entry.MATRIX else None

    _announce(on_stage, Stage.COMBINE)
    readable = matrix_path if matrix_path is not None else source
    result = combine(readable)
    combined_path = out_dir / EM2_NAME
    # §10 step 1: "Run A1-A13 in memory ... before writing." The tabs are built,
    # judged, and the same objects written -- so nothing reaches disk that the
    # halt rule forbids releasing, and a later stage cannot read a workbook this
    # one refused. §10's assertions had no caller at all before this line.
    released = write_release(result, combined_path, rules=config.mapping("gmp_normalisation"))
    reports.append(
        StageReport(
            Stage.COMBINE,
            (combined_path,),
            f"{result.processed} record(s) into {result.groups} group(s)",
        )
    )
    return matrix_path, combined_path, result.processed, result.groups, released


def _vendors(
    combined_path: Path,
    out_dir: Path,
    reports: list[StageReport],
    *,
    config: ResolvedConfig,
    cache_path: Path,
    transport: Transport | None,
    transport_name: str,
    refresh: bool,
    with_options_report: bool,
    oee: Decimal,
    working_days: int,
    operating_hours: int,
    on_stage: Callable[[Stage], None] | None,
    on_lookup: Callable[[int, int], None] | None,
) -> tuple[Path, FillReport | None, tuple[str, ...], tuple[Path, ...], Path | None, int, int]:
    """Step 3 -- fill what was asked for, then size and write the list.

    Returns the list, the fill report, the unanswered keys, the enriched copies
    and the two counts -- everything a caller could want, rather than a subset
    plus a sentence they would have to parse the rest back out of.
    """
    _announce(on_stage, Stage.VENDORS)
    source = read_plant(combined_path)

    fill: FillReport | None = None
    if transport is not None:
        # The scale travels with the question in both forms: a sentence §7.4's
        # template reads, and the number the scale gate checks the answer
        # against. Omitting them asked every cluster with "Production scale:
        # not stated" one paragraph above the line telling the model to name
        # equipment appropriate to the scale stated above.
        clusters = [cluster_of(members[0]) for members in clusters_in(source).values()]
        fill = fill_cache(
            clusters,
            cache_path,
            transport,
            model_name=transport_name,
            scales=scales_for(source, working_days=working_days),
            demands=demands_for(source, working_days=working_days),
            refresh=refresh,
            progress=on_lookup,
        )

    cache = VendorCache.load(cache_path) if cache_path.is_file() else VendorCache()
    unanswered = tuple(sorted(cluster.key for cluster in missing_contexts(source, cache)))

    vendor_path = out_dir / VENDOR_LIST_NAME
    # Step 3 §17 steps 14-16: build both sheets, run §16's twenty-five in memory,
    # write once, reopen once, verify. The release carries §19's PASS/PARTIAL/FAIL
    # text, which is a consequence of the assertion set rather than a sentence
    # this stage composes for itself.
    released = write_vendor_release(combined_path, cache, vendor_path, config=config)
    rows = released.rows

    # Vendor-enriched copies of Matrix 1 and 2, beside the originals rather
    # than in place of them. The base workbooks are deterministic and stay
    # byte-identical -- these are for a reader who opens the matrix expecting
    # to see what the tool knows about model, maker, cost and rating instead of
    # four blank columns beside a filled Vendor List. Written only where the
    # cache holds something to overlay, and skipped where every row would be
    # blank: two identical-looking files with no difference to a reader would
    # be worse than one honest one.
    enriched: tuple[Path, ...] = ()
    if answered_any := any(m for k, entry in cache.entries.items() for m in entry):
        enriched = write_enriched_pair(
            combined_path, cache, out_dir, rules=config.mapping("gmp_normalisation")
        )
    del answered_any

    # The Consolidated Options Report compares the three equipment tiers against
    # the prices this stage just resolved, so it is this stage's answer. It was
    # produced by the SOP set until the tier model both read moved to a package
    # neither owns.
    report: tuple[Path, ...] = ()
    if with_options_report:
        report = (
            _options_report(
                combined_path,
                vendor_path,
                out_dir,
                config,
                oee=oee,
                working_days=working_days,
                operating_hours=operating_hours,
            ),
        )

    # §15's rows are tuples in `OPTION_COLUMNS` order, not dicts. A row counts as
    # answered when the cache named a manufacturer for it -- `UNRESOLVED` is what
    # a row says when it did not, and §1 forbids leaving that blank.
    at = OPTION_COLUMNS.index("Equipment Manufacturer")
    answered = sum(1 for row in rows if str(row[at]) != UNRESOLVED)
    # The cache is listed only where one exists. An offline run against a cache
    # nobody has filled writes no such file, and naming it would send a reader
    # looking for something the run deliberately did not create.
    written: tuple[Path, ...] = (vendor_path,)
    if cache_path.is_file():
        written = (*written, cache_path)
    written = (*written, *report, *enriched)
    reports.append(
        StageReport(
            Stage.VENDORS,
            written,
            f"{len(rows)} row(s), {answered} with a vendor model",
        )
    )
    written_report = report[0] if report else None
    return vendor_path, fill, unanswered, enriched, written_report, len(rows), answered


def _options_report(
    combined_path: Path,
    vendor_list: Path,
    out_dir: Path,
    config: ResolvedConfig,
    *,
    oee: Decimal,
    working_days: int,
    operating_hours: int,
) -> Path:
    """The Consolidated Options Report, from the matrix and the list beside it.

    Deferred imports for the same reason the document stages use them: this
    reaches the Word writers, and a caller that only wanted :func:`entry_of`
    should not pay for them.
    """
    from pharma_layout.tiers.model import build_tier_model  # noqa: PLC0415
    from pharma_layout.tiers.source import read_source  # noqa: PLC0415
    from pharma_layout.vendor.options_report import build_options_report  # noqa: PLC0415

    model = build_tier_model(
        read_source(combined_path, vendor_list),
        config,
        working_days=working_days,
        operating_hours=operating_hours,
        oee=oee,
    )
    return build_options_report(model, out_dir)


def _documents(
    combined_path: Path,
    config: ResolvedConfig,
    out_dir: Path,
    reports: list[StageReport],
    *,
    option: str,
    vendor_choice: str,
    vendor_list: Path,
    oee: Decimal,
    working_days: int,
    operating_hours: int,
    gate: bool,
    on_stage: Callable[[Stage], None] | None,
) -> tuple[str, ...]:
    """The facility, the planning set and the SOP set -- Step 4's manual is the last of the three.

    Deferred imports, matching the command line's: these pull in the document
    writers, and a caller that only wanted :func:`entry_of` should not pay for
    them.
    """
    from pharma_layout.plan.model import RunParameters  # noqa: PLC0415
    from pharma_layout.plan.orchestrator import build_package, build_plan  # noqa: PLC0415
    from pharma_layout.sop.orchestrator import build_sop_package  # noqa: PLC0415
    from pharma_layout.stages import facility_stage  # noqa: PLC0415
    from pharma_layout.stages.contracts import FacilityInputs  # noqa: PLC0415

    _announce(on_stage, Stage.FACILITY)
    facility = facility_stage.run(
        FacilityInputs(
            em2=combined_path,
            vendor_list=vendor_list,
            option=option,
            vendor_choice=vendor_choice,
        ),
        out_dir / FACILITY_DIR,
        config,
    )
    blocking = list(facility.blocking)
    reports.append(
        StageReport(
            Stage.FACILITY,
            facility.artifacts,
            f"{facility.rooms} room(s), {facility.corridors} corridor(s)",
        )
    )

    _announce(on_stage, Stage.PLANNING)
    planning_dir = out_dir / "planning"
    plan = build_plan(
        facility.model,
        config,
        facility.formatter,
        facility.scale,
        RunParameters(
            option=option,
            vendor_choice=vendor_choice,
            oee=oee,
            working_days=working_days,
            operating_hours=operating_hours,
        ),
    )
    package = build_package(plan, planning_dir, gate=gate)
    blocking.extend(r.gate_id for r in package.validation.blocking)
    reports.append(
        StageReport(
            Stage.PLANNING,
            tuple(package.artifacts),
            f"{len(package.artifacts)} document(s), {len(plan.notes)} assumption(s)",
        )
    )

    _announce(on_stage, Stage.SOP)
    sop_dir = out_dir / "sop"
    sop = build_sop_package(
        combined_path,
        config,
        sop_dir,
        vendor_list=vendor_list,
        option=option,
        working_days=working_days,
        operating_hours=operating_hours,
        oee=oee,
        gate=gate,
    )
    blocking.extend(r.gate_id for r in sop.validation.blocking)
    reports.append(
        StageReport(
            Stage.SOP,
            tuple(sop.artifacts),
            f"{len(sop.sections)} section(s), "
            f"{len(sop.reconciliation.blocking)} blocking open item(s)",
        )
    )
    return tuple(blocking)


def _announce(on_stage: Callable[[Stage], None] | None, stage: Stage) -> None:
    if on_stage is not None:
        on_stage(stage)
