"""Module 12 -- the Project Cost, Schedule, Risk & Assumptions Report (Step 6 §20).

The order-of-magnitude business case, and the last module: it consolidates every
document's Assumptions & Gaps Register into one package-level appendix, which is
what §23's closing sentence asks for.

**Both numbers a reader might act on are checkable from the page.** The cost
lines are printed with the basis that produced each, and they sum to the stated
total exactly. The schedule bars are printed with their start and finish weeks,
and the overall duration is the envelope of those weeks rather than a figure
typed beside them. §22 gates both, and both gates would fail against a document
that stated a number instead of showing one.
"""

from __future__ import annotations

from decimal import Decimal
from pathlib import Path

from docx.document import Document
from docx.shared import Length

from pharma_layout.naming import artifact_name
from pharma_layout.plan.costing import CostModel, ScheduleModel, build_costs, build_schedule
from pharma_layout.plan.diagrams import schedule_svg
from pharma_layout.plan.model import PlanningModel
from pharma_layout.plan.writers import (
    diagram_of,
    gaps_section,
    heading,
    new_document,
    note,
    paragraph,
    place_diagram,
    row,
    table,
    write_document,
)

__all__ = ["build"]

TITLE = "Project Cost, Schedule, Risk & Assumptions Report"
_SUBTITLE = (
    "A concept business case: what the facility costs at order-of-magnitude, how long it "
    "takes, what threatens it, and everything the package assumed to say so."
)


def build(plan: PlanningModel, out_dir: Path) -> Path:
    doc, available = new_document(plan, TITLE, _SUBTITLE)
    costs = build_costs(plan)
    schedule = build_schedule(plan)

    _capex(plan, doc, costs)
    _schedule(plan, doc, schedule, available=available)
    _risks(plan, doc)
    _consolidated(plan, doc)

    heading(doc, "5  Professional responsibility")
    note(doc, plan.tables.disclaimer)

    return write_document(
        doc, plan.config, out_dir / artifact_name(plan.config, "plan12", ".docx")
    )


def _capex(plan: PlanningModel, doc: Document, costs: CostModel) -> None:
    heading(doc, "1  Concept CAPEX build-up")
    note(doc, plan.tables.currency_note)
    built = table(doc, ("Line item", f"Amount ({costs.currency})", "Basis"))
    for line in costs.lines:
        row(built, (line.name, _money(line.amount), line.basis))
    row(
        built,
        ("TOTAL INSTALLED COST", _money(costs.total), "sum of the line items above"),
        bold=True,
    )

    heading(doc, "Building and fit-out by grade", level=2)
    by_grade = table(doc, ("Grade", "Room area (m2)", f"Rate ({costs.currency}/m2)", "Amount"))
    for zone_class, area, amount in costs.by_grade:
        row(
            by_grade,
            (
                zone_class.label,
                _round(area),
                _money(plan.tables.building_rate(zone_class)),
                _money(amount),
            ),
        )
    if costs.unpriced:
        note(
            doc,
            f"{costs.unpriced} placed machine(s) carry no price in the Vendor List "
            f"and contribute nothing to the equipment line. The figure understates the "
            f"equipment cost by whatever those machines are worth; each is named in the "
            f"Assumptions & Gaps Register.",
        )


def _schedule(
    plan: PlanningModel,
    doc: Document,
    schedule: ScheduleModel,
    *,
    available: tuple[Length, Length],
) -> None:
    heading(doc, "2  Project schedule")
    critical = ", ".join(phase.name for phase in schedule.critical_path)
    paragraph(
        doc,
        f"The phased template runs from week {schedule.first_week} to week "
        f"{schedule.last_week}: an indicative overall duration of "
        f"{schedule.duration_weeks} weeks. The concept critical path finishes with "
        f"{critical}, and the design team confirms both the durations and the overlaps.",
    )
    built = table(doc, ("Phase", "Weeks", "Starts", "Finishes", "Overlap"))
    for phase in schedule.phases:
        row(
            built,
            (
                phase.name,
                str(phase.weeks),
                f"week {phase.start_week}",
                f"week {phase.finish_week}",
                phase.overlap,
            ),
        )
    place_diagram(
        doc,
        plan,
        "Schedule bar chart",
        diagram_of("Project schedule", schedule_svg(plan, schedule)),
        available=available,
        caption=(
            f"One bar per phase on its start week. The darker bars are the phases that reach "
            f"week {schedule.last_week} and therefore set the duration."
        ),
        level=2,
    )


def _risks(plan: PlanningModel, doc: Document) -> None:
    heading(doc, "3  Risk register")
    note(
        doc,
        "The standard concept risk set, with fixed likelihood-times-impact scoring. A "
        "project-specific risk assessment replaces this once the design is developed.",
    )
    built = table(doc, ("Risk", "Category", "L x I", "Mitigation theme", "Owner"))
    for risk in plan.tables.risks:
        row(built, (risk.risk, risk.category, risk.score, risk.mitigation, risk.owner))


def _consolidated(plan: PlanningModel, doc: Document) -> None:
    heading(doc, "4  Consolidated assumptions & gaps")
    note(
        doc,
        f"Every assumption and gap recorded by any of the twelve documents, in one place. "
        f"{len(plan.notes)} entr{'y' if len(plan.notes) == 1 else 'ies'} across the package.",
    )
    gaps_section(doc, plan)


def _money(value: Decimal) -> str:
    return str(value.quantize(Decimal("0.01")))


def _round(value: Decimal) -> str:
    return str(value.quantize(Decimal("0.01")))
