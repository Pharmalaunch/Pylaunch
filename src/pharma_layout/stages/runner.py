"""Run any subset of the three groups, resolving each one's inputs from disk.

The groups are independent, so a run is a *set* of them rather than a sequence:
group 1 alone to re-expand a drugs list, group 3 alone to redraw a facility from
a matrix somebody edited by hand, groups 1 and 2 to re-price without touching
the drawing. What the set does not decide is order -- they always execute
matrix, then vendor, then facility, because "vendor before matrix" is not a
thing anyone means.

**Where an input comes from is a ladder, not a rule.** A stage running alone
needs a file the stage before it would have produced, and there are four honest
places to find one:

1. named on the request, which is a person being explicit
2. written by an earlier stage of *this* run, which is chaining
3. sitting in the output directory from a previous run, which is Tuesday
   picking up where Monday left off
4. nowhere -- and then the error names the stage that makes it, and the command

Rung 3 is the one that makes iterating on a single group practical. Rung 4 is
the one that stops a bare stage call failing twenty frames deep in a reader.

Whichever rung answered, the file then goes through its contract validator, so a
workbook from another tool is checked exactly as hard as one this tool wrote a
second ago.

**The manifest exists because rung 3 has a hazard.** Edit the drugs list, re-run
group 1, and the Vendor List sitting beside the new matrix was built from the
old one. Nothing about the two files says so. So each run records the digest of
what it read and what it wrote, and a later run says plainly when a file it is
about to rely on was built from different bytes. Digests only -- no timestamps,
no absolute paths -- so the record is as reproducible as the artifacts it
describes.
"""

from __future__ import annotations

import hashlib
import json
from collections.abc import Callable, Mapping, Sequence
from dataclasses import dataclass, field
from decimal import Decimal
from enum import StrEnum
from pathlib import Path
from typing import Final

from pharma_layout.chain import (
    CACHE_NAME,
    EM1_NAME,
    EM2_NAME,
    FACILITY_DIR,
    VENDOR_LIST_NAME,
    Entry,
    entry_of,
)
from pharma_layout.config.resolved import ResolvedConfig
from pharma_layout.errors import StageInputMissing
from pharma_layout.stages import facility_stage, matrix_stage, vendor_stage
from pharma_layout.stages.contracts import (
    FacilityInputs,
    FacilityResult,
    MatrixInputs,
    MatrixResult,
    VendorInputs,
    VendorResult,
)
from pharma_layout.vendor.filler import Transport

__all__ = [
    "CACHE_NAME",
    "EM1_NAME",
    "EM2_NAME",
    "FACILITY_DIR",
    "MANIFEST_NAME",
    "VENDOR_LIST_NAME",
    "RunOutcome",
    "StageId",
    "StageRequest",
    "Staleness",
    "run_selected",
]

#: Written beside the artifacts. Not itself an artifact: it describes the run
#: rather than being part of what the run delivers.
MANIFEST_NAME: Final = "run_manifest.json"

#: Where each group leaves its output is :mod:`pharma_layout.chain`'s to say,
#: and is re-exported here because this is where a caller resolving a previous
#: run's leftovers looks for it. Held there rather than here because the chain
#: writes the same five paths and cannot import this module: two spellings of
#: one filename present as a stage reporting its input was never produced while
#: the file sits in the directory under the other name.


class StageId(StrEnum):
    """The three groups, and the order they run in when more than one is asked for."""

    MATRIX = "matrix"
    VENDOR = "vendor"
    FACILITY = "facility"


#: Canonical execution order. A set has none, and every caller that builds one
#: would otherwise have to remember this.
ORDER: Final[tuple[StageId, ...]] = (StageId.MATRIX, StageId.VENDOR, StageId.FACILITY)

#: Which stage produces each file the resolver may be asked for -- so an error
#: about a missing input can name the command that makes it.
_PRODUCER: Final[dict[str, StageId]] = {
    EM2_NAME: StageId.MATRIX,
    VENDOR_LIST_NAME: StageId.VENDOR,
}


@dataclass(frozen=True, slots=True)
class StageRequest:
    """Everything the three groups need, and the paths a caller was explicit about.

    One record rather than three, because a caller running all three should not
    have to build three; and because a setting shared by two of them -- the
    operating day, the option -- has one place to be stated.
    """

    source: Path | None = None
    em2: Path | None = None
    vendor_list: Path | None = None
    cache: Path | None = None
    option: str | None = None
    vendor_choice: str = "1"
    sheet: str | None = None
    transport: Transport | None = None
    transport_name: str = "unfilled"
    refresh: bool = False
    with_options_report: bool = True
    oee: Decimal = Decimal("0.85")
    working_days: int = 300
    operating_hours: int = 24
    strict: bool = False
    allow_fail: tuple[str, ...] = ()


@dataclass(frozen=True, slots=True)
class Staleness:
    """One file a stage relied on that has changed since a later file read it."""

    stage: StageId
    input_name: str
    built_from: str
    found: str

    @property
    def message(self) -> str:
        return (
            f"{self.stage.value}: {self.input_name} has changed since the outputs "
            f"beside it were built (was {self.built_from[:12]}, now {self.found[:12]})."
        )


@dataclass(frozen=True, slots=True)
class RunOutcome:
    """What this run did, per group, plus anything it noticed was out of date."""

    matrix: MatrixResult | None = None
    vendor: VendorResult | None = None
    facility: FacilityResult | None = None
    stale: tuple[Staleness, ...] = field(default_factory=tuple)

    @property
    def ran(self) -> tuple[StageId, ...]:
        return tuple(
            stage
            for stage, result in (
                (StageId.MATRIX, self.matrix),
                (StageId.VENDOR, self.vendor),
                (StageId.FACILITY, self.facility),
            )
            if result is not None
        )

    @property
    def artifacts(self) -> tuple[Path, ...]:
        written: list[Path] = []
        for result in (self.matrix, self.vendor, self.facility):
            if result is not None:
                written.extend(result.artifacts)
        return tuple(written)


def run_selected(
    selected: frozenset[StageId] | Sequence[StageId],
    request: StageRequest,
    out_dir: Path,
    config: ResolvedConfig,
    *,
    on_stage: Callable[[StageId], None] | None = None,
) -> RunOutcome:
    """Run the chosen groups, in canonical order, resolving each one's inputs.

    ``selected`` is a set: naming a stage twice runs it once, and naming them
    out of order runs them in order. An empty selection is legal and does
    nothing, which is what a caller filtering by a flag will occasionally pass.
    """
    wanted = frozenset(selected)
    out_dir.mkdir(parents=True, exist_ok=True)
    manifest = _load_manifest(out_dir)

    produced: dict[str, Path] = {}
    stale: list[Staleness] = []
    given_em2 = _source_if_combined(request.source)
    matrix: MatrixResult | None = None
    vendor: VendorResult | None = None
    facility: FacilityResult | None = None

    for stage in ORDER:
        if stage not in wanted:
            continue
        if on_stage is not None:
            on_stage(stage)

        if stage is StageId.MATRIX:
            source = _resolve(
                "the drugs list or Equipment Matrix",
                explicit=request.source,
                produced=produced,
                out_dir=out_dir,
                filename=None,
                stage=stage,
            )
            matrix = matrix_stage.run(
                MatrixInputs(source=source, operating_hours=request.operating_hours),
                out_dir,
                config,
            )
            produced[EM2_NAME] = matrix.em2
            if matrix.em1 is not None:
                produced[EM1_NAME] = matrix.em1
            _record(manifest, stage, inputs={"source": source}, outputs=matrix.artifacts)

        elif stage is StageId.VENDOR:
            em2 = _resolve(
                "the Step 2 workbook",
                explicit=request.em2 or given_em2,
                produced=produced,
                out_dir=out_dir,
                filename=EM2_NAME,
                stage=stage,
            )
            stale.extend(_check(manifest, StageId.VENDOR, {EM2_NAME: em2}))
            vendor = vendor_stage.run(
                VendorInputs(
                    em2=em2,
                    cache=request.cache,
                    transport=request.transport,
                    transport_name=request.transport_name,
                    refresh=request.refresh,
                    with_options_report=request.with_options_report,
                    oee=request.oee,
                    working_days=request.working_days,
                    operating_hours=request.operating_hours,
                ),
                out_dir,
                config,
            )
            produced[VENDOR_LIST_NAME] = vendor.vendor_list
            _record(manifest, stage, inputs={EM2_NAME: em2}, outputs=vendor.artifacts)

        else:
            em2 = _resolve(
                "the Step 2 workbook",
                explicit=request.em2 or given_em2,
                produced=produced,
                out_dir=out_dir,
                filename=EM2_NAME,
                stage=stage,
            )
            # Absent is ordinary: two matrix tabs are enough to build a
            # facility, so an unresolvable vendor list is a fact rather than a
            # failure -- but one named explicitly and missing is a typo.
            vendor_list = (
                _resolve(
                    "the Vendor List",
                    explicit=request.vendor_list,
                    produced=produced,
                    out_dir=out_dir,
                    filename=VENDOR_LIST_NAME,
                    stage=stage,
                )
                if request.vendor_list is not None
                else _optional(produced, out_dir, VENDOR_LIST_NAME)
            )
            relied: dict[str, Path] = {EM2_NAME: em2}
            if vendor_list is not None:
                relied[VENDOR_LIST_NAME] = vendor_list
            stale.extend(_check(manifest, StageId.FACILITY, relied))
            facility = facility_stage.run(
                FacilityInputs(
                    em2=em2,
                    vendor_list=vendor_list,
                    option=request.option,
                    vendor_choice=request.vendor_choice,
                    sheet=request.sheet,
                    strict=request.strict,
                    allow_fail=request.allow_fail,
                ),
                out_dir / FACILITY_DIR,
                config,
            )
            _record(manifest, stage, inputs=relied, outputs=facility.artifacts)

    _save_manifest(out_dir, manifest)
    return RunOutcome(matrix=matrix, vendor=vendor, facility=facility, stale=tuple(stale))


# ---------------------------------------------------------------- resolution


def _source_if_combined(source: Path | None) -> Path | None:
    """The source, when the source is itself the Step 2 workbook.

    A run that starts from a Step 2 workbook already skips Step 1, because
    :func:`entry_of` recognises the shape. The vendor and facility groups read
    that same workbook, so a caller who supplied it has already named the file
    they need -- and asking them to name it twice is how ``--only facility``
    came to refuse the very workbook it was handed and tell the reader to go
    and produce it.

    Read from the file's tabs, never from its name or the caller's intent: a
    drugs list offered as the source is still a drugs list, and still belongs
    at Step 1.
    """
    if source is None or not source.is_file():
        return None
    return source if entry_of(source) is Entry.COMBINED else None


def _resolve(
    what: str,
    *,
    explicit: Path | None,
    produced: Mapping[str, Path],
    out_dir: Path,
    filename: str | None,
    stage: StageId,
) -> Path:
    """The four-rung ladder. First rung that answers wins."""
    if explicit is not None:
        if not explicit.is_file():
            raise StageInputMissing(
                "E-STG-101",
                f"No such file: {explicit}",
                remediation=f"{stage.value} was given this path for {what}; check it.",
                context={"path": str(explicit), "stage": stage.value},
            )
        return explicit

    if filename is not None:
        if filename in produced:
            return produced[filename]
        previous = out_dir / filename
        if previous.is_file():
            return previous

    producer = _PRODUCER.get(filename or "")
    hint = (
        f"Run `pharmalayout run <input> --out {out_dir} --only {producer.value}` first, "
        f"or pass the file explicitly."
        if producer is not None
        else "Pass the input file to this command."
    )
    raise StageInputMissing(
        "E-STG-102",
        f"{stage.value} needs {what} and none was given or found in {out_dir}.",
        remediation=hint,
        context={
            "stage": stage.value,
            "looked_for": filename or "(an explicit path)",
            "out_dir": str(out_dir),
        },
    )


def _optional(produced: Mapping[str, Path], out_dir: Path, filename: str) -> Path | None:
    """Rungs 2 and 3 only, for an input whose absence is ordinary."""
    if filename in produced:
        return produced[filename]
    previous = out_dir / filename
    return previous if previous.is_file() else None


# ------------------------------------------------------------------ manifest


def _digest(path: Path) -> str:
    return hashlib.sha256(path.read_bytes()).hexdigest() if path.is_file() else ""


def _load_manifest(out_dir: Path) -> dict[str, dict[str, dict[str, str]]]:
    path = out_dir / MANIFEST_NAME
    if not path.is_file():
        return {}
    try:
        loaded = json.loads(path.read_text(encoding="utf-8"))
    except (OSError, ValueError):
        # A corrupt manifest costs a staleness warning, not a run. It describes
        # the run rather than contributing to it.
        return {}
    return loaded if isinstance(loaded, dict) else {}


def _save_manifest(out_dir: Path, manifest: Mapping[str, dict[str, dict[str, str]]]) -> None:
    """Digests only, sorted, so two identical runs write identical bytes."""
    (out_dir / MANIFEST_NAME).write_text(
        json.dumps(manifest, indent=2, sort_keys=True) + "\n", encoding="utf-8"
    )


def _record(
    manifest: dict[str, dict[str, dict[str, str]]],
    stage: StageId,
    *,
    inputs: Mapping[str, Path],
    outputs: Sequence[Path],
) -> None:
    manifest[stage.value] = {
        "inputs": {name: _digest(path) for name, path in sorted(inputs.items())},
        "outputs": {path.name: _digest(path) for path in sorted(outputs, key=lambda p: p.name)},
    }


def _check(
    manifest: Mapping[str, dict[str, dict[str, str]]],
    stage: StageId,
    relied: Mapping[str, Path],
) -> list[Staleness]:
    """Whether this stage's existing outputs were built from these same inputs.

    Reported rather than raised: the run about to happen will refresh them, and
    a caller re-running the stage deliberately does not need to be stopped. What
    they need is to be told when they *have not* re-run something.
    """
    recorded = manifest.get(stage.value, {}).get("inputs", {})
    found: list[Staleness] = []
    for name, path in sorted(relied.items()):
        was = recorded.get(name)
        now = _digest(path)
        if was and now and was != now:
            found.append(Staleness(stage=stage, input_name=name, built_from=was, found=now))
    return found
