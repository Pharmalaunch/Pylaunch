"""Step 6 §22 -- the blocking quality-gate sweep over the finished package.

Ten checks, and what they have in common is that none of them can be satisfied
by a sentence. Each measures something about the twelve files that were actually
written -- their presence, their arithmetic, their page geometry, their bytes --
against something the model independently says. A document that stated the right
number without computing it would pass a review and fail here.

The determinism gate is the expensive one and the one that matters most: it
rebuilds the whole package into a scratch directory and compares digests. It is
run last, with gating switched off in the rebuild, so the check cannot recurse.
"""

from __future__ import annotations

import hashlib
import tempfile
from collections.abc import Callable, Iterable, Sequence
from dataclasses import dataclass
from decimal import Decimal
from pathlib import Path
from typing import Final

import docx
from docx.oxml.ns import qn
from openpyxl import load_workbook

from pharma_layout.model.enums import GateStatus, Severity
from pharma_layout.plan.costing import build_costs, build_schedule
from pharma_layout.plan.documents import m03_compliance, m11_vmp
from pharma_layout.plan.loads import build_loads
from pharma_layout.plan.model import PlanningModel
from pharma_layout.validate.gate import Evidence, GateResult

__all__ = ["PlanValidation", "run_plan_gates"]

_SPEC: Final = "22"
#: How many mismatching subjects an evidence line names before it summarises.
_SHOWN: Final = 6


@dataclass(frozen=True, slots=True)
class PlanValidation:
    """Every §22 gate and what it found."""

    results: tuple[GateResult, ...]

    @property
    def passed(self) -> bool:
        return not any(result.blocks_release for result in self.results)

    @property
    def blocking(self) -> tuple[GateResult, ...]:
        return tuple(result for result in self.results if result.blocks_release)

    def counts(self) -> dict[str, int]:
        return {
            status.value: sum(1 for r in self.results if r.status is status)
            for status in GateStatus
        }


def run_plan_gates(
    plan: PlanningModel,
    paths: Sequence[Path],
    *,
    rebuild: Callable[[Path], Sequence[Path]] | None = None,
) -> PlanValidation:
    """Run the §22 sweep. ``rebuild`` is how the determinism gate re-runs the package."""
    results = [
        _sequencing(paths),
        _cross_document(plan, paths),
        _traceability(plan),
        _regulatory_coverage(plan),
        _utility_rollup(plan),
        _cost_build_up(plan),
        _schedule_closure(plan),
        _disclaimer(plan, paths),
        _pagination(plan, paths),
        _determinism(paths, rebuild),
    ]
    return PlanValidation(results=tuple(results))


def _result(
    gate_id: str, title: str, evidence: Iterable[Evidence], narrative: str
) -> GateResult:
    items = tuple(evidence)
    if not items:
        return GateResult(
            gate_id=gate_id,
            title=title,
            spec_ref=_SPEC,
            status=GateStatus.NOT_APPLICABLE,
            severity=Severity.BLOCKING,
            evidence=(),
            narrative=narrative,
        )
    holds = all(item.holds for item in items)
    return GateResult(
        gate_id=gate_id,
        title=title,
        spec_ref=_SPEC,
        status=GateStatus.PASS if holds else GateStatus.FAIL,
        severity=Severity.BLOCKING,
        evidence=items,
        narrative=narrative,
    )


# ------------------------------------------------------------------ the gates


def _sequencing(paths: Sequence[Path]) -> GateResult:
    """Every module output present, in dependency order, each one non-empty."""
    present = [path for path in paths if path.is_file() and path.stat().st_size > 0]
    ordered = [path.name for path in paths]
    return _result(
        "P01_MODULE_SEQUENCING",
        "Every module output written, in dependency order",
        (
            Evidence("outputs present and non-empty", str(len(present)), str(len(paths))),
            Evidence(
                "written in module order",
                "yes" if ordered == sorted(ordered) else "no",
                "yes",
                subjects=tuple(ordered),
            ),
        ),
        "A module is not begun until the previous one's file is on disk; the numbered file "
        "names are the order, so sorted names and written order are the same list.",
    )


def _cross_document(plan: PlanningModel, paths: Sequence[Path]) -> GateResult:
    """Every Room_ID and area a workbook states matches the registers.

    Two separate properties, because they fail differently and only one of them
    is a property of an individual sheet.

    *No sheet may name a room the register does not have.* An id nobody can look
    up is a room that does not exist, wherever it appears.

    *The package as a whole must name every room.* A single sheet may
    legitimately name a subset -- the per-equipment sheet has one row per
    machine, so the thirteen rooms holding none are correctly absent from it,
    and demanding they appear would be demanding empty rows. What must not
    happen is a room going unmentioned by all twelve documents.
    """
    expected_ids = {room.room_id for room in plan.rooms}
    expected_area = {room.room_id: _round(room.area) for room in plan.rooms}

    evidence: list[Evidence] = []
    seen: set[str] = set()
    for path in paths:
        if path.suffix != ".xlsx":
            continue
        book = load_workbook(path, data_only=True, read_only=True)
        for sheet in book.worksheets:
            found = _room_ids_in(sheet)
            if not found:
                continue
            seen |= found
            unknown = sorted(found - expected_ids)
            evidence.append(
                Evidence(
                    f"{path.name}:{sheet.title} names only rooms the register has",
                    f"{len(unknown)} unknown of {len(found)}",
                    f"0 unknown of {len(found)}",
                    subjects=tuple(unknown)[:_SHOWN],
                )
            )
            if sheet.title == "Per room":
                evidence.append(_area_evidence(sheet, expected_area, path.name))
        book.close()

    unmentioned = sorted(expected_ids - seen)
    evidence.append(
        Evidence(
            "rooms named somewhere in the package",
            str(len(expected_ids) - len(unmentioned)),
            str(len(expected_ids)),
            subjects=tuple(unmentioned)[:_SHOWN],
        )
    )

    return _result(
        "P02_CROSS_DOCUMENT_CONSISTENCY",
        "Room ids, areas and counts match the source registers everywhere",
        evidence,
        "Every cross-document number traces to the Room Register or the Equipment Matrix, so "
        "the same room is the same room in all twelve files.",
    )


def _room_ids_in(sheet: object) -> set[str]:
    """The Room_IDs in a worksheet's first column, where it has that heading."""
    rows = list(sheet.iter_rows(values_only=True))  # type: ignore[attr-defined]
    if not rows or not rows[0] or str(rows[0][0]).strip() != "Room_ID":
        return set()
    return {str(row[0]).strip() for row in rows[1:] if row and row[0]}


def _area_evidence(sheet: object, expected: dict[str, str], name: str) -> Evidence:
    rows = list(sheet.iter_rows(values_only=True))  # type: ignore[attr-defined]
    header = [str(cell).strip() for cell in rows[0]]
    column = header.index("Area (m2)")
    wrong = [
        str(row[0])
        for row in rows[1:]
        if row and row[0] and str(row[column]).strip() != expected.get(str(row[0]).strip())
    ]
    return Evidence(
        f"{name} areas match the Room Register",
        f"{len(wrong)} differ",
        "0 differ",
        subjects=tuple(wrong)[:_SHOWN],
    )


def _traceability(plan: PlanningModel) -> GateResult:
    """Every requirement, load, cost and qualification row states its basis."""
    compliance = m03_compliance.rows_for(plan)
    loads = build_loads(plan)
    costs = build_costs(plan)
    qualifications = m11_vmp.qualification_rows(plan)

    return _result(
        "P03_TRACEABILITY",
        "Every requirement, load, cost and qualification row states where it came from",
        (
            Evidence(
                "compliance rows with a design provision",
                str(sum(1 for row in compliance if row[1].strip())),
                str(len(compliance)),
            ),
            Evidence(
                "utility rows with a resolved load class",
                str(sum(1 for row in loads.rows if row.utility_class)),
                str(len(loads.rows)),
            ),
            Evidence(
                "cost lines with a stated basis",
                str(sum(1 for line in costs.lines if line.basis.strip())),
                str(len(costs.lines)),
            ),
            Evidence(
                "qualification rows with a stated basis",
                str(sum(1 for item in qualifications if item.basis.strip())),
                str(len(qualifications)),
            ),
        ),
        "A figure whose basis is not stated cannot be audited, only trusted.",
    )


def _regulatory_coverage(plan: PlanningModel) -> GateResult:
    """Every requirement area appears in the matrix with a resolved status."""
    rows = m03_compliance.rows_for(plan)
    areas = {row[0] for row in rows}
    declared = {clause.area for clause in plan.tables.clause_rows}
    labels = {
        plan.tables.status_label(key)
        for key in (m03_compliance.ADDRESSED, m03_compliance.PARTIAL, m03_compliance.TO_BE_DETAILED)
    }
    unresolved = [row[0] for row in rows if row[7] not in labels]
    return _result(
        "P04_REGULATORY_COVERAGE",
        "Every requirement area carries a resolved concept status",
        (
            Evidence("requirement areas present", str(len(areas)), str(len(declared))),
            Evidence(
                "areas with a resolved status",
                str(len(rows) - len(unresolved)),
                str(len(rows)),
                subjects=tuple(unresolved)[:_SHOWN],
            ),
        ),
        "An area with no status is an area nobody has been asked about.",
    )


def _utility_rollup(plan: PlanningModel) -> GateResult:
    """Per-room loads sum to the facility total under the fixed diversity factor."""
    loads = build_loads(plan)
    diversified = dict(loads.facility_total)
    mismatched = [
        column_id
        for column_id, total in loads.undiversified
        if total * loads.diversity != diversified[column_id]
    ]
    machine = [
        column
        for column in loads.machine_columns
        if sum((row.load(column) or Decimal(0) for row in loads.rows), Decimal(0))
        != sum((room.load(column) for room in loads.rooms), Decimal(0))
    ]
    return _result(
        "P05_UTILITY_ROLLUP",
        "Per-room and per-utility loads sum to the facility totals",
        (
            Evidence(
                "utilities whose diversified total is the sum times the factor",
                str(len(loads.columns) - len(mismatched)),
                str(len(loads.columns)),
                subjects=tuple(mismatched)[:_SHOWN],
            ),
            Evidence(
                "machine utilities whose room roll-up equals the equipment rows",
                str(len(loads.machine_columns) - len(machine)),
                str(len(loads.machine_columns)),
                subjects=tuple(machine)[:_SHOWN],
            ),
        ),
        "A roll-up that does not add up is a facility total nobody can size plant from.",
    )


def _cost_build_up(plan: PlanningModel) -> GateResult:
    costs = build_costs(plan)
    return _result(
        "P06_COST_BUILD_UP",
        "The CAPEX line items sum exactly to the Total Installed Cost",
        (
            Evidence("line items sum to the total", str(costs.sums), "True"),
            Evidence("line items", str(len(costs.lines)), str(len(costs.lines))),
        ),
        "Exact equality, in Decimal. A rounding difference here is a total somebody would "
        "reconcile against and fail to.",
    )


def _schedule_closure(plan: PlanningModel) -> GateResult:
    schedule = build_schedule(plan)
    envelope = schedule.last_week - schedule.first_week + 1
    return _result(
        "P07_SCHEDULE_CLOSURE",
        "The phase envelope yields the stated overall duration",
        (
            Evidence("overall duration in weeks", str(schedule.duration_weeks), str(envelope)),
            Evidence(
                "every phase finishes within the envelope",
                str(all(p.finish_week <= schedule.last_week for p in schedule.phases)),
                "True",
            ),
        ),
        "The duration is computed from the phase start and finish weeks, never stated beside "
        "them.",
    )


def _disclaimer(plan: PlanningModel, paths: Sequence[Path]) -> GateResult:
    """§0 -- the professional-responsibility statement, on every one of the twelve."""
    wanted = plan.tables.disclaimer.strip()
    missing = [path.name for path in paths if wanted not in _text_of(path)]
    return _result(
        "P08_STANDARDS_DISCLAIMER",
        "The professional-responsibility statement is present on every output",
        (
            Evidence(
                "outputs carrying the statement",
                str(len(paths) - len(missing)),
                str(len(paths)),
                subjects=tuple(missing),
            ),
        ),
        "Verbatim, never softened, never omitted -- including on the three workbooks, which "
        "carry it on their scope worksheet because a workbook has no cover page.",
    )


def _text_of(path: Path) -> str:
    if path.suffix == ".docx":
        return "\n".join(p.text for p in docx.Document(str(path)).paragraphs)
    book = load_workbook(path, data_only=True, read_only=True)
    try:
        return "\n".join(
            str(cell)
            for sheet in book.worksheets
            for row in sheet.iter_rows(values_only=True)
            for cell in row
            if cell is not None
        )
    finally:
        book.close()


def _pagination(plan: PlanningModel, paths: Sequence[Path]) -> GateResult:
    """§7.1 -- every diagram shares a page with the title that introduces it."""
    limit = _diagram_ceiling(plan)
    bound = 0
    oversized: list[str] = []
    total = 0
    for path in paths:
        if path.suffix != ".docx":
            continue
        for held, height in _diagrams_in(path):
            total += 1
            bound += int(held)
            if height > limit:
                oversized.append(f"{path.name}:{height}")
    return _result(
        "P09_DIAGRAM_PAGINATION",
        "Every diagram sits on the same page as its section title",
        (
            Evidence("diagrams bound to a keep-with-next title", str(bound), str(total)),
            Evidence(
                "diagrams within the page space beneath their title",
                str(total - len(oversized)),
                str(total),
                subjects=tuple(oversized)[:_SHOWN],
            ),
        ),
        "The title carries keep-with-next and the drawing is scaled to the space the page "
        "leaves beneath it, so a title never stands alone at the foot of a page.",
    )


def _diagram_ceiling(plan: PlanningModel) -> int:
    """The tallest a drawing may be, in EMU, given the page and the reserves."""
    from docx.shared import Cm  # noqa: PLC0415 - a unit constructor, not a dependency

    page_height = Cm(29.7) - Cm(2.0) * 2
    reserve = Cm(float(plan.tables.diagram_number("title_reserve_cm")))
    caption = Cm(float(plan.tables.diagram_number("note_reserve_cm")))
    return int(page_height - reserve - caption)


def _diagrams_in(path: Path) -> tuple[tuple[bool, int], ...]:
    """Each embedded drawing: whether its title holds it, and how tall it is.

    Walked over the body's own child order, because that order is the reading
    order and the binding §7.1 asks for is a statement about what precedes what.
    """
    document = docx.Document(str(path))
    found: list[tuple[bool, int]] = []
    held = False
    for block in document.element.body.iterchildren():
        if block.tag != qn("w:p"):
            continue
        extents = block.findall(f".//{qn('wp:extent')}")
        if extents:
            found.extend((held, int(extent.get("cy") or 0)) for extent in extents)
            held = False
            continue
        keep = block.findall(f".//{qn('w:keepNext')}")
        if keep:
            held = True
        elif block.xpath("string(.)").strip():
            held = False
    return tuple(found)


def _determinism(
    paths: Sequence[Path], rebuild: Callable[[Path], Sequence[Path]] | None
) -> GateResult:
    """The same inputs, run twice, produce byte-identical containers."""
    if rebuild is None:
        return _result(
            "P10_DETERMINISM",
            "An unchanged input, run twice, yields byte-identical output",
            (),
            "No rebuild was offered, so the package was not re-run and nothing was compared.",
        )
    with tempfile.TemporaryDirectory() as scratch:
        again = rebuild(Path(scratch))
        first = {path.name: _digest(path) for path in paths}
        second = {path.name: _digest(path) for path in again}
    differing = sorted(name for name, digest in first.items() if second.get(name) != digest)
    return _result(
        "P10_DETERMINISM",
        "An unchanged input, run twice, yields byte-identical output",
        (
            Evidence(
                "outputs identical across two runs",
                str(len(first) - len(differing)),
                str(len(first)),
                subjects=tuple(differing),
            ),
        ),
        "The contract the whole package rests on: only a change to the inputs or to the "
        "fixed tables changes an output.",
    )


def _digest(path: Path) -> str:
    return hashlib.sha256(path.read_bytes()).hexdigest()


def _round(value: Decimal) -> str:
    return str(value.quantize(Decimal("0.01")))
