"""Step 4's Task -- the Consolidated Equipment Options Report.

One customer-facing Word report comparing all three equipment tiers, with a
section per option carrying its layout, its equipment, its regulatory position
and its cost at both ranked vendor choices.

**Self-contained, in the strong sense §0.8 means it.** *"A reader must never
need the source Drugs file, the source Equipment Matrix file, any other Section
file, or any external attachment."* So the Source Data Basis subsection near the
front reproduces every figure the body relies on -- the products and their
strengths, the production volumes and the working-days basis they rest on, the
batch sizes, the automation-tier and cost bases -- rather than citing a filename.
A figure used in the body appears in that subsection too.

**Nothing is hardcoded to this matrix.** §0.10: no drug name, no drug count, no
equipment-line count, no table row count may be written into the output in a
form that would break or mislead against a different matrix. Every table here is
generated from whatever the run actually holds, every count is a ``len``, and
the one place a drug list would grow unbounded -- the Products Served column --
switches to a count and a pointer at the threshold §0.10 sets.

**The report ends with the last option's section.** No closing, no endmatter, no
document-notes section: the Output Requirements say so explicitly, and the
provenance note lives on the first page where a reader meets it before the
numbers rather than after them.
"""

from __future__ import annotations

from collections.abc import Callable
from decimal import Decimal
from pathlib import Path
from typing import Final

from docx.document import Document
from docx.shared import Cm, Length

from pharma_layout.config.resolved import ResolvedConfig
from pharma_layout.errors import ReportError
from pharma_layout.naming import artifact_name
from pharma_layout.report.contents import insert_contents
from pharma_layout.report.docx import (
    bullets,
    diagram_of,
    heading,
    new_document,
    note,
    page_break,
    paragraph,
    place_diagram,
    row,
    table,
    write_document,
)
from pharma_layout.tiers.model import OptionPlan, TierModel
from pharma_layout.vendor.layout import layout_svg

__all__ = ["TITLE", "build_options_report", "comparison_rows"]

TITLE: Final = "Consolidated Equipment Options Report"

#: §2 -- the Equipment Selection table's columns, in the published left-to-right
#: order. No cost column: §2 puts every cost figure in the Cost Estimate section
#: and nowhere else, so a reader comparing equipment is not also comparing price.
#: Built with ``chr`` rather than as a literal, following File 4's
#: multiplication sign: an en dash and a hyphen are indistinguishable in source,
#: and a column heading that silently used the wrong one would read as a typo
#: forever. §2 writes these two with an en dash.
_DASH: Final = chr(0x2013)
_SELECTION_COLUMNS: Final = (
    "Process / Operation",
    "Equipment Category",
    "Products Served",
    "Qty",
    "Model (Choice 1)",
    f"Rating {_DASH} CH1",
    "Model (Choice 2)",
    f"Rating {_DASH} CH2",
)
#: §4 -- the cost table's columns, in the published order.
_COST_COLUMNS: Final = (
    "Major Equipment Item",
    "Model (Choice {choice})",
    "Qty",
    "Market Rating",
    "Unit Cost (INR)",
    "Line Total (INR)",
)
_2DP: Final = Decimal("0.01")
#: Space a diagram's title and caption take, for the §0.9 fit.
_TITLE_RESERVE: Final = Cm(1.8)
_CAPTION_RESERVE: Final = Cm(2.2)


def build_options_report(model: TierModel, out_dir: Path) -> Path:
    """Assemble and write the report."""
    config = model.config
    doc, available = new_document(config.text("project.name"))
    _title_page(model, doc)
    anchor = doc.add_paragraph("")

    _executive_overview(model, doc)
    _source_data_basis(model, doc)
    for index, plan in enumerate(model.plans, start=2):
        _option_section(model, doc, plan, index=index, available=available)

    insert_contents(doc, anchor, config)
    return write_document(doc, config, out_dir / artifact_name(config, "options", ".docx"))


# ---------------------------------------------------------------- the cover


def _title_page(model: TierModel, doc: Document) -> None:
    config = model.config
    heading(doc, TITLE, level=1)

    limit = config.integer("sop.inline_drug_list_limit")
    if len(model.products) <= limit:
        paragraph(doc, "Products in scope:")
        bullets(
            doc,
            (
                f"{product.name}"
                + (f" {_DASH} {product.strength}" if product.strength else "")
                + f" (Section {product.section})"
                for product in model.products
            ),
        )
    else:
        paragraph(
            doc,
            f"{len(model.products)} products in scope; each is listed with its strength and "
            f"Section letter in the Section Index of the Source Data Basis below.",
        )

    built = table(doc, ("Item", "Value"))
    row(built, ("Effective date", _effective_date(config)))
    row(
        built,
        (
            "Equipment basis",
            f"Every option tier the Equipment Matrix carries -- "
            f"{', '.join(plan.option for plan in model.plans)} -- reconciled against the source "
            f"drug list; {len(model.products)} product(s), {len(model.source.rows)} matrix row(s).",
        ),
    )
    row(built, ("Vendor choices priced", ", ".join(model.source.choices()) or "none"))
    row(built, ("Revision", config.text("project.revision")))
    row(built, ("Status", config.text("project.status")))
    note(doc, config.text("sop.provenance_note"))
    page_break(doc)


def _effective_date(config: ResolvedConfig) -> str:
    """The date the project set, or a statement that approval sets it.

    Never generated. A date from the clock would change the bytes on every run
    and make two identical packages look like two revisions of one.
    """
    stated = config.raw("project.effective_date")
    return str(stated) if stated else "On approval by the signatories named in the approval block"


# ------------------------------------------------------------------- §1


def _executive_overview(model: TierModel, doc: Document) -> None:
    heading(doc, "1  Executive Overview")

    heading(doc, "1.1  What Is Included", level=2)
    bullets(
        doc,
        (
            f"A consolidated equipment list for each of the {len(model.plans)} architectural "
            f"options the Equipment Matrix carries, combined across products wherever the "
            f"regulation permits sharing.",
            "A functional zone layout for each option, showing how material and personnel move.",
            f"An indicative equipment CAPEX for each option at each of the "
            f"{len(model.source.choices())} ranked vendor choices, in Indian Rupees.",
            "The regulatory position each option starts from, and what carries the burden.",
            "Every source figure the report relies on, reproduced in full in section 1.4.",
        ),
    )

    heading(doc, "1.2  Brief Description", level=2)
    products = ", ".join(product.name for product in model.products)
    paragraph(
        doc,
        f"This report plans the equipment for a plant manufacturing {len(model.products)} "
        f"product(s) -- {products} -- working a {model.operating_hours}-hour day over "
        f"{model.working_days} working days a year at an overall equipment effectiveness of "
        f"{model.oee}. Equipment is consolidated across products wherever one machine can serve "
        f"more than one: a line is shared when the same equipment at the same capacity appears "
        f"against more than one product, and each shared line then carries a changeover and "
        f"cleaning obligation that the Standard Operating Procedure set governs.",
    )
    paragraph(
        doc,
        "The three options differ in automation, not in what they make. A more automated option "
        "buys fewer machines and fewer operators at a higher capital cost, and moves the burden "
        "of reproducibility and data integrity from the quality system onto the equipment.",
    )

    heading(doc, "1.3  Comparison of Options", level=2)
    _comparison_table(model, doc)
    note(doc, model.config.text("sop.bottleneck_note"))


def comparison_rows(model: TierModel) -> tuple[tuple[str, ...], ...]:
    """§1.3 -- the criterion rows, in the order the pack declares them."""
    return tuple(
        (str(criterion["label"]), *(_criterion(model, plan, str(criterion["id"]))
                                    for plan in model.plans))
        for criterion in model.config.seq("sop.comparison_criteria")
    )


def _comparison_table(model: TierModel, doc: Document) -> None:
    built = table(doc, ("Criterion", *(plan.option for plan in model.plans)))
    for values in comparison_rows(model):
        row(built, values, bold=values[0].startswith("Overall"))


def _criterion(model: TierModel, plan: OptionPlan, name: str) -> str:
    """One cell of the comparison table.

    A dispatch table rather than an if-chain, for the reason the CLI's is one:
    the criteria are a declared list in the pack, and a criterion declared there
    with no renderer here should fail loudly rather than fall off the end of a
    chain into a default nobody notices.
    """
    render = _CRITERIA.get(name)
    if render is None:
        raise ReportError(
            "E-RPT-031",
            f"`sop.comparison_criteria` declares {name!r}, which has no renderer.",
            remediation="Add a renderer to `_CRITERIA` in vendor/options_report.py, or remove the "
            "criterion from the pack. A declared criterion with no renderer would print an "
            "empty column in a customer-facing comparison.",
            context={"criterion": name},
        )
    return render(model, plan)


def _capex_cell(choice: str) -> Callable[[TierModel, OptionPlan], str]:
    def render(_model: TierModel, plan: OptionPlan) -> str:
        unpriced = len(plan.unpriced(choice))
        figure = _n(plan.capex(choice))
        return figure if not unpriced else f"{figure} ({unpriced} line(s) unpriced)"

    return render


def _verdict_cell(model: TierModel, plan: OptionPlan) -> str:
    choices = model.source.choices()
    return model.verdict_for(plan, choices[0] if choices else "1")


_CRITERIA: Final[dict[str, Callable[[TierModel, OptionPlan], str]]] = {
    "vendor_tier": lambda _m, plan: plan.tier_label,
    "automation": lambda _m, plan: "; ".join(plan.automation_levels) or "not stated",
    "compliance_floor": lambda _m, plan: plan.compliance_floor,
    "units": lambda _m, plan: f"{plan.units} across {len(plan.lines)} consolidated line(s)",
    "lyophilizer_bays": lambda _m, plan: str(plan.lyophilizer_bays),
    "bottleneck": lambda _m, plan: _bottleneck(plan),
    "footprint": lambda _m, plan: (
        f"{_n(plan.footprint_m2)} m2 (equipment plus partition and technical allowance)"
    ),
    "headcount": lambda _m, plan: f"{plan.headcount} operator-equivalents at the concept ratios",
    "capex_1": _capex_cell("1"),
    "capex_2": _capex_cell("2"),
    "verdict": _verdict_cell,
}


def _bottleneck(plan: OptionPlan) -> str:
    line, percent = plan.bottleneck
    if line is None or percent is None:
        return (
            "not derivable — no line states a throughput in a unit the daily demand is "
            "also counted in"
        )
    return f"{_n(percent)}% on {line.category or line.name}"


# ------------------------------------------------------------------- §0.8


def _source_data_basis(model: TierModel, doc: Document) -> None:
    """§0.8 -- every figure the body uses, reproduced here rather than cited."""
    heading(doc, "1.4  Source Data Basis", level=2)
    note(
        doc,
        "Reproduced in full so this report stands alone. No figure below is taken on trust from "
        "a file the reader does not have; each is stated here and used unchanged in the body.",
    )

    heading(doc, "Products, volumes and batch basis", level=3)
    built = table(
        doc,
        ("Section", "Product", "Ingredient", "Strength", "Dosage form",
         "Annual", "Monthly", "Daily", "Batch size", "Batches/year"),
    )
    for product in model.products:
        row(
            built,
            (
                product.section,
                product.name,
                product.ingredient or "not stated",
                product.strength or "not stated",
                product.dosage_form or "not stated",
                _stated(product.annual),
                _stated(product.monthly),
                _stated(product.daily),
                _stated(product.batch_size),
                _stated(product.batches_per_year),
            ),
        )

    heading(doc, "Operating basis", level=3)
    basis = table(doc, ("Item", "Value", "How it is used"))
    row(basis, ("Working days per year", model.working_days,
                "divides annual volume into the daily demand every line is sized against"))
    row(basis, ("Operating hours per day", model.operating_hours,
                "turns a machine's rated hour into what it makes in a day"))
    row(basis, ("Overall equipment effectiveness", model.oee,
                "derates the nameplate rate to what a line sustains"))
    row(basis, ("Automation tiers", "; ".join(
        sorted({level for plan in model.plans for level in plan.automation_levels})
    ) or "not stated", "the cost-index basis the three options differ on"))
    row(basis, ("Currency", model.config.text("sop.cost_basis").split(".")[0] + ".",
                "every monetary figure in this report"))

    heading(doc, "Classification basis", level=3)
    grades = table(doc, ("Cleanroom grade", "Operations at this grade"))
    counts: dict[str, int] = {}
    for source_row in model.source.rows:
        key = source_row.grade.strip() or "not stated"
        counts[key] = counts.get(key, 0) + 1
    for grade in sorted(counts):
        row(grades, (grade, counts[grade]))
    page_break(doc)


# ------------------------------------------------------------- §2 through §4


def _option_section(
    model: TierModel,
    doc: Document,
    plan: OptionPlan,
    *,
    index: int,
    available: tuple[Length, Length],
) -> None:
    heading(doc, f"{index}  Option {plan.option}")
    paragraph(
        doc,
        f"{plan.units} equipment unit(s) across {len(plan.lines)} consolidated line(s), of which "
        f"{len(plan.maco)} line(s) are shared between products and therefore carry a changeover "
        f"and cleaning obligation.",
    )

    _plant_layout(doc, plan, index=index, available=available)
    _equipment_selection(model, doc, plan, index=index)
    _regulatory_compliance(doc, plan, index=index)
    _cost_estimate(model, doc, plan, index=index)
    _assumptions(model, doc, plan, index=index)


def _plant_layout(
    doc: Document,
    plan: OptionPlan,
    *,
    index: int,
    available: tuple[Length, Length],
) -> None:
    place_diagram(
        doc,
        f"{index}.1  Plant Layout",
        diagram_of(f"{plan.option} layout", layout_svg(plan)),
        available=available,
        reserve=Length(_TITLE_RESERVE + _CAPTION_RESERVE),
        caption=(
            "Functional zones in process order, each carrying the equipment categories placed in "
            "it and their unit counts. Material moves down the right; personnel enter each zone "
            "from the corridor on the left through the change rooms that serve it."
        ),
        level=2,
    )


def _equipment_selection(model: TierModel, doc: Document, plan: OptionPlan, *, index: int) -> None:
    heading(doc, f"{index}.2  Equipment Selection", level=2)
    note(
        doc,
        "One row per consolidated equipment line. A machine serving more than one product "
        "appears once, with every product it serves named. Costs are in the Cost Estimate "
        "section and nowhere else.",
    )
    limit = model.config.integer("sop.inline_drug_list_limit")
    choices = model.source.choices() or ("1",)
    built = table(doc, _SELECTION_COLUMNS)
    for line in plan.lines:
        first, second = (line.vendor(c) for c in (choices[0], choices[-1]))
        row(
            built,
            (
                line.operation,
                line.category,
                line.products_served(limit),
                line.qty,
                first.model if first else "not looked up",
                first.rating if first else "",
                second.model if second and second is not first else "",
                second.rating if second and second is not first else "",
            ),
        )
    if any(len(line.drugs) > limit for line in plan.lines):
        _drug_utilization_index(model, doc, plan, index=index)


def _drug_utilization_index(
    model: TierModel, doc: Document, plan: OptionPlan, *, index: int
) -> None:
    """§0.10 -- where a line's product list is too long to print inline.

    Generated in full and kept inside this same file, never split into a
    separate one: §0.8 forbids an output that needs another output to be read.
    """
    heading(doc, f"{index}.2.1  Drug Utilization Index", level=3)
    built = table(doc, ("Product", "Equipment lines used", "Zones"))
    for product in model.products:
        lines = [line for line in plan.lines if product.name in line.drugs]
        stages = sorted({line.rows[0].stage for line in lines if line.rows[0].stage})
        row(built, (product.name, "; ".join(line.category for line in lines), "; ".join(stages)))


def _regulatory_compliance(doc: Document, plan: OptionPlan, *, index: int) -> None:
    heading(doc, f"{index}.3  Regulatory Compliance", level=2)
    paragraph(doc, plan.compliance_floor)
    references = sorted({r.regulatory.strip() for r in plan.rows if r.regulatory.strip()})
    contact = sum(1 for r in plan.rows if r.is_contact_product)
    automated = sum(1 for r in plan.rows if r.is_automated)
    bullets(
        doc,
        (
            f"US FDA: {contact} of {len(plan.rows)} operations are product-contact and fall "
            f"under 21 CFR 211 Subpart D equipment requirements; "
            f"{automated} declare a PLC or SCADA connection and are therefore computerised "
            f"systems under 21 CFR Part 11.",
            "India's Revised Schedule M (2023): the classified-area, flow, water and HVAC "
            "provisions apply to the layout above; the design team confirms each against the "
            "current text before construction.",
            "Equipment shared between products carries a validated cleaning procedure and a "
            "verified line clearance at every changeover.",
        ),
    )
    if references:
        paragraph(doc, "Clauses the Equipment Matrix cites against its own operations:")
        bullets(doc, references)


def _cost_estimate(model: TierModel, doc: Document, plan: OptionPlan, *, index: int) -> None:
    heading(doc, f"{index}.4  Cost Estimate", level=2)
    for offset, choice in enumerate(model.source.choices() or ("1",), start=1):
        heading(doc, f"{index}.4.{offset}  Vendor choice {choice}", level=3)
        total = plan.capex(choice)
        paragraph(
            doc,
            f"Indicative total equipment CAPEX at vendor choice {choice}: INR {_n(total)}.",
        )
        columns = tuple(c.format(choice=choice) for c in _COST_COLUMNS)
        built = table(doc, columns)
        for line in plan.lines:
            vendor = line.vendor(choice)
            cost = line.cost(choice)
            row(
                built,
                (
                    line.category or line.name,
                    vendor.model if vendor else "not looked up",
                    line.qty_for(choice),
                    vendor.rating if vendor else "",
                    _n(vendor.cost) if vendor and vendor.cost is not None else "not priced",
                    _n(cost) if cost is not None else "not priced",
                ),
            )
        row(built, ("TOTAL EQUIPMENT CAPEX", "", "", "", "", _n(total)), bold=True)

        unpriced = plan.unpriced(choice)
        if unpriced:
            note(
                doc,
                f"{len(unpriced)} line(s) carry no price and contribute nothing to the total, "
                f"which is therefore understated by whatever they cost: "
                f"{'; '.join(line.category or line.name for line in unpriced)}.",
            )
        note(doc, model.config.text("sop.cost_basis"))


def _assumptions(model: TierModel, doc: Document, plan: OptionPlan, *, index: int) -> None:
    heading(doc, f"{index}.5  Assumptions and Notes", level=2)
    items = [
        f"Equipment is consolidated where the same machine at the same capacity serves more "
        f"than one product. {len(plan.maco)} of {len(plan.lines)} lines are shared on that "
        f"basis, and each carries a cleaning and changeover obligation.",
        f"Quantities are Stage 5's sizing: the combined daily demand of every product on a line, "
        f"divided by what the selected model makes in a "
        f"{model.operating_hours}-hour day at {model.oee} effectiveness.",
        "Floor space counts equipment footprints from the packaged category table plus the "
        "partition and technical-space allowances; it is not a building area, which the "
        "facility area programme computes from placed rooms.",
        "Operator headcount is a dependency comparison between the tiers at fixed per-machine "
        "ratios, not a staffing plan.",
    ]
    unrated = [line for line in plan.lines if line.utilisation_percent is None]
    if unrated:
        items.append(
            f"{len(unrated)} of {len(plan.lines)} lines state no throughput in a unit the daily "
            f"demand is also counted in -- a batch volume, a storage count, a rate in litres or "
            f"in cases -- so no utilisation is computed for them rather than a mismatched one."
        )
    bullets(doc, items)


def _stated(value: Decimal | None) -> str:
    return "not stated" if value is None else _n(value)


def _n(value: Decimal) -> str:
    return str(value.quantize(_2DP))
