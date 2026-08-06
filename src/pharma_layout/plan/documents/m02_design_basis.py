"""Module 2 -- the Design Basis Report (Step 6 §10).

The engineering basis the concept rests on: what the plant has to make, what it
was sized against, what area it occupies and what environment it holds.

**The area programme is restated, never recomputed.** §10.3 says so in as many
words, and the reason is the one that governs the whole package: a second
arithmetic for the same quantity produces a second answer, and the reader has no
way to tell which of the two is the building. Every area figure here is the
:class:`~pharma_layout.programme.Programme` object's own, printed.

**The capacity reconciliation is the section worth reading.** §10.2 asks for the
chain in full -- required annual units, to units a day at the working calendar
and the OEE, then a line-rate check against what the selected equipment can
actually do. Each step is shown, so a reader can see where a demand exceeds a
line rather than being handed a machine count to trust.
"""

from __future__ import annotations

from decimal import Decimal
from pathlib import Path

from docx.document import Document

from pharma_layout.config.resolved import ResolvedConfig
from pharma_layout.model.enums import RoomKind
from pharma_layout.model.throughput import is_comparable
from pharma_layout.naming import artifact_name
from pharma_layout.plan.model import PlanningModel, ProductPlan, parse_quantity
from pharma_layout.plan.writers import (
    bullets,
    gaps_section,
    heading,
    new_document,
    note,
    paragraph,
    row,
    table,
    write_document,
)

__all__ = ["build"]

TITLE = "Design Basis Report"
_SUBTITLE = (
    "The capacity, area, classification, flow, environmental and utility basis the "
    "concept design is developed from."
)


def build(plan: PlanningModel, out_dir: Path) -> Path:
    doc, _available = new_document(plan, TITLE, _SUBTITLE)

    _philosophy(plan, doc)
    _capacity_basis(plan, doc)
    _facility_basis(plan, doc)
    _classification_basis(plan, doc)
    _flow_basis(plan, doc)
    _environmental_basis(plan, doc)
    _utility_basis(plan, doc)
    _margins(plan, doc)
    gaps_section(doc, plan)

    return write_document(
        doc, plan.config, out_dir / artifact_name(plan.config, "plan02", ".docx")
    )


def _philosophy(plan: PlanningModel, doc: Document) -> None:
    heading(doc, "1  Design philosophy & standards")
    paragraph(
        doc,
        "The facility is developed as a classified manufacturing building with unidirectional "
        "material, personnel and waste flows, a pressure cascade descending from the highest "
        "grade outward, and personnel transitions at every grade boundary. Every engineering "
        "parameter not stated by the input is taken from a fixed concept table keyed to grade, "
        "room role or equipment category, and is recorded in the Assumptions & Gaps Register.",
    )
    bullets(doc, plan.tables.standards)


def _capacity_basis(plan: PlanningModel, doc: Document) -> None:
    heading(doc, "2  Capacity basis")
    parameters = plan.parameters
    note(
        doc,
        f"Units per day = annual volume / {parameters.working_days} working days. "
        f"Available line output per day = rated hourly throughput x "
        f"{parameters.operating_hours} operating hours x {parameters.oee} OEE. The line-rate "
        f"check compares the two for the highest-rate operation of each product.",
    )
    built = table(
        doc,
        (
            "Product",
            "Annual units",
            "Units/day",
            "Line rate check",
            "Basis",
        ),
    )
    for product in plan.products:
        row(built, (product.name, *_reconciliation(plan, product)))


def _reconciliation(plan: PlanningModel, product: ProductPlan) -> tuple[str, str, str, str]:
    """§10.2 -- annual volume to a daily figure, then against the line."""
    parameters = plan.parameters
    if product.annual is None:
        return ("not stated", "not derivable", "not derivable", "the input states no volume")

    per_day = product.annual / Decimal(parameters.working_days)
    rated = _best_rate(product, plan.config)
    if rated is None:
        return (
            str(product.annual),
            _round(per_day),
            "not derivable",
            "no operation states a rate in a unit the demand is also counted in",
        )
    available = rated * Decimal(parameters.operating_hours) * parameters.oee
    verdict = "within the line rate" if available >= per_day else "EXCEEDS the line rate"
    return (
        str(product.annual),
        _round(per_day),
        f"{_round(available)} available/day -- {verdict}",
        f"{_round(rated)}/hour x {parameters.operating_hours} h x {parameters.oee}",
    )


def _best_rate(product: ProductPlan, config: ResolvedConfig) -> Decimal | None:
    """The lowest rated capacity among the product's operations.

    The slowest machine on a line is the line's rate, so the check is against
    the minimum and not the maximum: sizing against the fastest step would
    report a line as adequate when its bottleneck is not.

    Only rates the demand can be compared against count. The rate and its unit
    are read from the columns the vendor lookup recorded; the capacity display
    beside them is prose for a human, and three separate attempts to recover a
    throughput from it each produced a number that looked like an answer.
    """
    rates = [
        rate
        for record in product.records
        if is_comparable(record.detail.throughput_unit, config)
        and (rate := parse_quantity(record.detail.rated_throughput)) is not None
        and rate > 0
    ]
    return min(rates) if rates else None


def _facility_basis(plan: PlanningModel, doc: Document) -> None:
    heading(doc, "3  Facility basis")
    programme = plan.programme
    note(
        doc,
        "Restated from the Area Programme, never recomputed. Any difference between these "
        "figures and that document would be a defect in this one.",
    )
    built = table(doc, ("Line item", "Area (m2)", "How it was computed"))
    for line in programme.lines:
        row(built, (line.name, line.area.value, line.arithmetic))
    row(
        built,
        ("BUILDING GROSS AREA", programme.building_gross.value, "sum of the line items above"),
        bold=True,
    )
    zones = sorted({room.room.zone for room in plan.rooms})
    paragraph(
        doc,
        f"{len(plan.rooms)} rooms across {len(zones)} functional zone(s): {', '.join(zones)}. "
        f"Net-to-gross efficiency {programme.net_to_gross}; total site parcel "
        f"{programme.total_parcel.value} m2.",
    )


def _classification_basis(plan: PlanningModel, doc: Document) -> None:
    heading(doc, "4  Classification basis")
    paragraph(
        doc,
        f"The grades present are "
        f"{', '.join(zone_class.label for zone_class in plan.zone_classes)}. The highest "
        f"grade named governs the design of the areas that adjoin it: "
        f"{plan.highest_grade.label} sets the filtration, the recovery time and the top of "
        f"the pressure cascade, and every lower grade steps down from it.",
    )


def _flow_basis(plan: PlanningModel, doc: Document) -> None:
    heading(doc, "5  Flow basis")
    changes = [room for room in plan.rooms if room.room.kind is RoomKind.CHANGE]
    bullets(
        doc,
        (
            "Material: receipt, dispensing, processing, filling and packing, dispatch -- one "
            "direction, corridor-routed, never re-entering a cleaner area it has left.",
            f"Personnel: entry, gowning, classified work, de-gowning, exit -- through the "
            f"{len(changes)} change room(s) in sequence, never through a material airlock.",
            "Waste: room egress to the effluent-treatment element of the utility row, kept "
            "segregated from both material and personnel routes.",
        ),
    )


def _environmental_basis(plan: PlanningModel, doc: Document) -> None:
    heading(doc, "6  Environmental basis")
    note(doc, "Concept design values by grade. The input states none of them.")
    built = table(
        doc,
        (
            "Grade",
            "Airflow",
            "Design ACH",
            "Recovery",
            "Temperature",
            "Humidity",
            "Terminal filtration",
        ),
    )
    for zone_class in plan.zone_classes:
        rooms = [r for r in plan.rooms if r.zone_class is zone_class]
        first = rooms[0]
        row(
            built,
            (
                zone_class.label,
                first.air.airflow,
                first.air.ach_basis,
                f"{first.air.recovery_minutes} min" if first.air.recovery_minutes else "n/a",
                first.environment.stated_temperature,
                first.environment.stated_humidity,
                first.filtration.terminal,
            ),
        )


def _utility_basis(plan: PlanningModel, doc: Document) -> None:
    heading(doc, "7  Utility basis")
    paragraph(
        doc,
        "The utility set to be provided, each sized in the Utility Requirement & Load Matrix "
        "and confirmed against vendor datasheets before procurement:",
    )
    bullets(doc, (column.heading for column in plan.tables.utility_columns))
    named = sorted({utility for room in plan.rooms for utility in room.utilities})
    if named:
        paragraph(doc, "Utilities the input names against its own operations:")
        bullets(doc, named)


def _margins(plan: PlanningModel, doc: Document) -> None:
    heading(doc, "8  Design margins & expansion")
    programme = plan.programme
    paragraph(
        doc,
        f"The programme carries a partition allowance and a technical-space allowance above "
        f"the net room area, and the plot derivation leaves the site development area of "
        f"{programme.site_development.value} m2 around the building block. No further growth "
        f"margin is applied: the concept sizes the plant for the volumes stated, and a "
        f"capacity margin is a commercial decision the customer takes, not one this package "
        f"can derive.",
    )


def _round(value: Decimal) -> str:
    return str(value.quantize(Decimal("0.01")))
