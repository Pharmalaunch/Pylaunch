"""Step 6 §4 -- the twelve modules, their barriers, and the §22 sweep.

A module is not begun until the previous module's output is written, closed and
present on disk. That is the barrier, and it is enforced here rather than trusted:
each module returns the path it wrote, the orchestrator checks the file exists and
is not empty, and a failure halts the pipeline where it happened instead of
letting eleven more modules run against a file that is not there.

**The notes accumulate forward.** A module that records an assumption returns a
model carrying it, and the next module starts from that. By Module 12 the register
holds every entry the package raised, which is what §23's closing sentence asks
for -- and it is why the modules run in order rather than in parallel, even though
ten of the twelve would be independent.
"""

from __future__ import annotations

from collections.abc import Callable, Sequence
from dataclasses import dataclass
from pathlib import Path
from typing import Final

from pharma_layout.config.resolved import ResolvedConfig
from pharma_layout.errors import ReportError
from pharma_layout.model.dim import DimFormatter
from pharma_layout.model.fdm import FacilityDataModel
from pharma_layout.model.units import Scale
from pharma_layout.plan.documents import (
    m01_requirements,
    m02_design_basis,
    m03_compliance,
    m04_process_flows,
    m05_flows,
    m06_room_data_sheets,
    m07_adjacency,
    m08_hvac,
    m08b_hvac_options,
    m09_utilities,
    m10_ccs,
    m11_vmp,
    m12_cost,
)
from pharma_layout.plan.gates import PlanValidation, run_plan_gates
from pharma_layout.plan.loads import build_loads
from pharma_layout.plan.model import PlanningModel, RunParameters, build_planning_model

__all__ = ["MODULES", "MODULE_STEMS", "PlanningPackage", "build_package", "build_plan"]

#: §4a, in order. The names are the barrier: a module's file has to be on disk
#: before the next one is begun, and the numbered stems make the written order
#: and the sorted order the same list, which is what §22's first gate checks.
#: Each entry pairs a display title with its build function. The artifact stem
#: each module writes to is derived from :func:`_stem_of` on the module itself
#: -- keeping the naming key next to the callable rather than an index derived
#: from position (which is what an M8b sibling inserted between M8 and M9
#: would silently break).
MODULES: Final[tuple[tuple[str, Callable[[PlanningModel, Path], Path]], ...]] = (
    ("M1  Project Requirements Document", m01_requirements.build),
    ("M2  Design Basis Report", m02_design_basis.build),
    ("M3  Regulatory Compliance Matrix", m03_compliance.build),
    ("M4  Product Process Flow Diagrams", m04_process_flows.build),
    ("M5  Material, Personnel & Waste Flow Diagrams", m05_flows.build),
    ("M6  Room Data Sheets", m06_room_data_sheets.build),
    ("M7  Room Adjacency Matrix", m07_adjacency.build),
    ("M8  HVAC & Pressure-Cascade Concept", m08_hvac.build),
    ("M8b HVAC Equipment-Selection Matrix", m08b_hvac_options.build),
    ("M9  Utility Requirement & Load Matrix", m09_utilities.build),
    ("M10 Contamination Control Strategy", m10_ccs.build),
    ("M11 Validation Master Plan framework", m11_vmp.build),
    ("M12 Project Cost, Schedule, Risk & Assumptions", m12_cost.build),
)

#: The artifact-stem key each module writes with, in module order. Read by the
#: app when it labels downloads: iterating MODULES with an index would give the
#: wrong stem for every module after M8, because M8b sits between M8 and M9 in
#: the pipeline but its stem is ``plan08b`` rather than ``plan09``.
MODULE_STEMS: Final[tuple[str, ...]] = (
    "plan01", "plan02", "plan03", "plan04", "plan05", "plan06",
    "plan07", "plan08", "plan08b", "plan09", "plan10", "plan11", "plan12",
)


@dataclass(frozen=True, slots=True)
class PlanningPackage:
    """What one run of Step 6 produced."""

    plan: PlanningModel
    artifacts: tuple[Path, ...]
    validation: PlanValidation

    @property
    def passed(self) -> bool:
        return self.validation.passed


def build_plan(
    facility: FacilityDataModel,
    config: ResolvedConfig,
    formatter: DimFormatter,
    scale: Scale,
    parameters: RunParameters,
) -> PlanningModel:
    """The §8 model, with the notes the load model raises already folded in.

    Built here rather than left to Module 9, because Module 12 consolidates the
    register and a note raised half-way through the run would otherwise reach
    only the documents written after it.
    """
    plan = build_planning_model(facility, config, formatter, scale, parameters)
    return plan.with_notes(build_loads(plan).notes)


def build_package(
    plan: PlanningModel, out_dir: Path, *, gate: bool = True
) -> PlanningPackage:
    """Run the twelve modules in order, then the §22 sweep."""
    out_dir.mkdir(parents=True, exist_ok=True)
    artifacts = _run_modules(plan, out_dir)

    if not gate:
        return PlanningPackage(plan=plan, artifacts=artifacts, validation=PlanValidation(()))

    def rebuild(scratch: Path) -> Sequence[Path]:
        return _run_modules(plan, scratch)

    return PlanningPackage(
        plan=plan,
        artifacts=artifacts,
        validation=run_plan_gates(plan, artifacts, rebuild=rebuild),
    )


def _run_modules(plan: PlanningModel, out_dir: Path) -> tuple[Path, ...]:
    out_dir.mkdir(parents=True, exist_ok=True)
    written: list[Path] = []
    for name, build in MODULES:
        path = build(plan, out_dir)
        _barrier(name, path)
        written.append(path)
    return tuple(written)


def _barrier(name: str, path: Path) -> None:
    """§4 -- the previous module's output has to be there before the next begins."""
    if path.is_file() and path.stat().st_size > 0:
        return
    raise ReportError(
        "E-RPT-020",
        f"{name} did not leave a usable file at {path}.",
        remediation="The pipeline halts at the barrier rather than running the later modules "
        "against a file that is not there. Re-run with the module's own inputs to see why it "
        "produced nothing.",
        context={"module": name, "path": str(path)},
    )
