"""Part II -- one standalone Section per drug (Step 4 §0.1, §0.4).

§0.4 is the section that shapes this file, and it is an instruction about how to
write code rather than about what to say: *"All step-level content ... must be
produced by ONE parameterized function/template applied to every (Drug, Step)
row, never re-authored per drug. Author/maintain the template once; let it run
2,000+ times."*

So there is one :func:`_step` and it runs once per operation. Two drugs at
twenty-five steps each is fifty calls; two hundred drugs at ten steps each is two
thousand, and the code is the same size. Nothing here is authored for a product,
and a search of this module for a drug name finds nothing.

**Each file stands alone.** §0.8: a reader must never need another file to
understand the one in front of them. So every Section carries its own contents,
its own Source Data Basis with this product's volumes and batch size, its own
glossary scanned from its own text, and its own copy of the changeover
obligations for the equipment it shares -- while citing Volume 0 by Part for the
protocols that are common to the whole facility rather than repeating them.

**Citations come from a rules table.** §0.4 again: *"never a static copy-pasted
citation block repeated on every step"*. The step's stage and equipment category
choose its anchors from ``sop.regulatory_rules``, first match wins, and the last
rule has no keywords and is the fallback.
"""

from __future__ import annotations

from collections.abc import Sequence
from decimal import Decimal
from pathlib import Path
from typing import Final

from docx.document import Document
from docx.text.paragraph import Paragraph

from pharma_layout.report.contents import insert_contents
from pharma_layout.report.docx import (
    bullets,
    heading,
    new_document,
    note,
    page_break,
    paragraph,
    row,
    table,
    write_document,
)
from pharma_layout.sop.files import booklet_name
from pharma_layout.sop.volume0 import glossary_terms
from pharma_layout.tiers.model import Line, OptionPlan, Product, TierModel
from pharma_layout.tiers.source import Row

__all__ = [
    "build_booklet",
    "build_booklets",
    "citations_for",
    "is_pupsit_step",
    "step_text",
]

_2DP: Final = Decimal("0.01")
#: §0.4 -- PUPSIT applies to a *sterilising-grade* filter protecting an aseptic
#: process, and to nothing else. Both halves are needed, and the discriminating
#: case is real on this very matrix: "Prefiltration (Bioburden Reduction)" is a
#: filter and is not a sterilising one, so it must not carry the block, while
#: "Sterilizing Filtration" must. Keyed on words because no column states it and
#: the operation's own name does.
_FILTER_WORDS: Final = ("filtration", "filter")
_STERILISING_WORDS: Final = ("sterilis", "steriliz")
#: And the line it protects has to be an aseptic one. A sterilising filter on a
#: terminally sterilised product is not the case §0.4 means.
_ASEPTIC_WORDS: Final = ("aseptic", "sterile fill")


def build_booklets(
    model: TierModel, plan: OptionPlan, out_dir: Path
) -> tuple[tuple[Path, str], ...]:
    """Every Section file, and the text of each for Volume 0's glossary scan."""
    return tuple(
        build_booklet(model, plan, product, out_dir) for product in model.products
    )


def build_booklet(
    model: TierModel, plan: OptionPlan, product: Product, out_dir: Path
) -> tuple[Path, str]:
    """One drug's Section: its own complete, independently printable SOP."""
    config = model.config
    steps = tuple(r for r in plan.rows if r.drug == product.name)

    doc, _available = new_document(config.text("project.name"))
    _cover(model, plan, product, doc, steps)
    contents_anchor = doc.add_paragraph("")
    glossary_anchor = _front_matter(model, product, doc, steps)

    for ordinal, step in enumerate(steps, start=1):
        _step(model, plan, product, doc, step, ordinal=ordinal, siblings=steps)

    _shared_equipment(plan, product, doc)

    _insert_glossary(model, doc, glossary_anchor)
    # §0.5 -- a Section carries a step-level index. Listing every Purpose and
    # Scope heading beneath each step turns a 23-step index into 257 entries
    # and stops being an index.
    insert_contents(doc, contents_anchor, config, title="", depth=1)
    path = write_document(
        doc, config, out_dir / booklet_name(config, product.section, product.name)
    )
    return (path, _text_of(doc))


# ------------------------------------------------------------------ the cover


def _cover(
    model: TierModel, plan: OptionPlan, product: Product, doc: Document, steps: Sequence[Row]
) -> None:
    config = model.config
    heading(doc, f"Section {product.section} — {product.name}", level=1)
    note(
        doc,
        "A complete manufacturing standard operating procedure for one product. Part I, "
        "Part III and Part IV of the Master Manual (Volume 0) govern this Section and are "
        "cited by Part rather than repeated here.",
    )
    built = table(doc, ("Item", "Value"))
    row(built, ("Section", product.section))
    row(built, ("Product", product.name))
    row(built, ("Ingredient", product.ingredient or "not stated"))
    row(built, ("Strength", product.strength or "not stated"))
    row(built, ("Dosage form", product.dosage_form or "not stated"))
    row(built, ("Equipment basis", f"Option {plan.option}"))
    row(built, ("Operations in this Section", len(steps)))
    row(built, ("Revision", config.text("project.revision")))
    row(built, ("Status", config.text("project.status")))
    note(doc, config.text("sop.provenance_note"))
    page_break(doc)


def _front_matter(
    model: TierModel, product: Product, doc: Document, steps: Sequence[Row]
) -> Paragraph:
    """§0.8 -- this product's own figures, so the file needs no other."""
    heading(doc, "Source Data Basis")
    note(
        doc,
        "Every figure this Section relies on, reproduced here. No number below is taken from a "
        "file the reader does not have in front of them.",
    )
    built = table(doc, ("Item", "Value", "Basis"))
    row(built, ("Annual production", _stated(product.annual), "as the Equipment Matrix states it"))
    row(built, ("Monthly production", _stated(product.monthly), "annual over twelve months"))
    row(
        built,
        (
            "Daily production",
            _stated(product.daily),
            f"annual over {model.working_days} working days",
        ),
    )
    row(built, ("Recommended batch size", _stated(product.batch_size), "as stated at source"))
    row(
        built,
        (
            "Batches per year",
            _stated(product.batches_per_year),
            "annual volume over the recommended batch size",
        ),
    )
    row(
        built,
        (
            "Operating day",
            f"{model.operating_hours} h at {model.oee} overall equipment effectiveness",
            "the basis every equipment count in this Section was sized against",
        ),
    )
    row(built, ("Operations", len(steps), "one numbered procedure below for each"))

    heading(doc, "Abbreviations & Glossary", level=2)
    note(doc, "Scanned from this Section's own text, so it stands alone.")
    return doc.add_paragraph("")


# --------------------------------------------------------------- §0.4 template


def _step(
    model: TierModel,
    plan: OptionPlan,
    product: Product,
    doc: Document,
    step: Row,
    *,
    ordinal: int,
    siblings: Sequence[Row],
) -> None:
    """The one template §0.4 asks for, applied to one (drug, step) row.

    Every block §0.4 names, in its order, filled from the row. Nothing in this
    function knows which product it is writing about.
    """
    page_break(doc)
    heading(doc, f"{product.section}.{ordinal}  {step.operation}", level=1)

    line = _line_for(plan, step)
    _purpose_and_scope(doc, product, step, ordinal=ordinal)
    _schematic(doc, step, ordinal=ordinal)
    _responsibilities(doc, step)
    _materials(doc, step, line)
    _parameters(doc, step)
    _procedure(doc, step)
    _cleaning(doc, step)
    _pupsit(doc, step, siblings)
    _data_integrity(doc, step)
    _references(model, doc, step)


def _purpose_and_scope(doc: Document, product: Product, step: Row, *, ordinal: int) -> None:
    heading(doc, "Purpose", level=2)
    paragraph(
        doc,
        f"To define how {step.operation.lower()} is carried out for {product.name} at process "
        f"sequence {step.sequence}, so the operation is performed the same way by every trained "
        f"operator and the result is recorded.",
    )
    heading(doc, "Scope", level=2)
    paragraph(
        doc,
        f"Step {ordinal} of this Section, in the {step.stage or 'unassigned'} stage, on "
        f"{step.equipment_name or 'the equipment named below'}. It applies to this product only; "
        f"the same equipment used for another product is governed by that product's Section and "
        f"by Part III of the Master Manual.",
    )


def _schematic(doc: Document, step: Row, *, ordinal: int) -> None:
    heading(doc, "Schematic", level=2)
    note(
        doc,
        f"Step {ordinal} of this Section, sequence {step.sequence} of the product's process. "
        f"Input arrives from the preceding operation; output passes to the next. The plant-wide "
        f"process flow is in the planning package's Process Flow Diagrams.",
    )
    built = table(doc, ("Position", "Stage", "Operation", "Equipment"))
    row(built, (f"{step.sequence}", step.stage, step.operation, step.equipment_name))


def _responsibilities(doc: Document, step: Row) -> None:
    heading(doc, "Responsibilities", level=2)
    verified = "a second trained operator" if step.is_contact_product else "the shift supervisor"
    bullets(
        doc,
        (
            "Operator: performs the operation to this procedure and records it contemporaneously.",
            f"Verification: {verified} verifies the critical steps and countersigns.",
            "Production supervisor: confirms the line is cleared and released before the step "
            "begins.",
            "Quality assurance: reviews the record and dispositions any deviation.",
        ),
    )


def _materials(doc: Document, step: Row, line: Line | None) -> None:
    heading(doc, "Materials & Equipment", level=2)
    built = table(doc, ("Item", "Detail"))
    row(built, ("Equipment", step.equipment_name or "not stated"))
    row(built, ("Category", step.equipment_category or "not stated"))
    row(built, ("Function", step.equipment_function or "not stated"))
    row(built, ("Capacity", step.equipment_capacity or "not stated"))
    row(built, ("Material of construction", step.material_of_construction or "not stated"))
    row(built, ("Product contact", "Yes" if step.is_contact_product else "No"))
    row(built, ("Utilities", step.utilities or "none stated"))
    row(built, ("Cleanroom grade", step.grade or "not stated"))
    row(built, ("Differential pressure", step.differential_pressure or "not stated"))
    if line is not None:
        for choice, vendor in line.choices:
            if vendor is not None and vendor.model:
                row(built, (f"Selected model, choice {choice}", vendor.model))
        row(built, ("Units installed", line.qty))


def _parameters(doc: Document, step: Row) -> None:
    heading(doc, "Critical Process Parameters", level=2)
    built = table(doc, ("Attribute", "Statement"))
    row(built, ("Critical process parameters", step.cpp or "not stated by the input"))
    row(built, ("Critical quality attributes", step.cqa or "not stated by the input"))
    row(built, ("In-process controls", step.in_process_controls or "not stated by the input"))
    row(built, ("Sampling", step.sampling or "not stated by the input"))
    row(built, ("Environmental monitoring", step.monitoring or "not stated by the input"))


def _procedure(doc: Document, step: Row) -> None:
    heading(doc, "Procedure", level=2)
    if step.description.strip():
        paragraph(doc, step.description)
    bullets(
        doc,
        (
            "Confirm the line clearance record for this equipment is signed and current.",
            f"Confirm the equipment is within calibration: "
            f"{step.calibration or 'per the site calibration schedule'}.",
            f"Set and verify the critical parameters: "
            f"{step.cpp or 'as the batch record specifies'}.",
            "Perform the operation, recording each critical parameter as it is set.",
            f"Carry out the in-process controls: "
            f"{step.in_process_controls or 'as the batch record specifies'}.",
            "Reconcile the quantities in and out, and record them.",
            "Hand over to the next operation only on a signed record.",
        ),
    )


def _cleaning(doc: Document, step: Row) -> None:
    heading(doc, "Cleaning & Sanitization", level=2)
    method = step.cleaning_method or "not stated by the input"
    paragraph(doc, f"Cleaning method: {method}.")
    bullets(
        doc,
        (
            f"Clean-in-place: {step.cip or 'not stated'}. "
            f"Steam-in-place: {step.sip or 'not stated'}.",
            "The dirty-equipment and clean-equipment hold times apply from the end of the "
            "operation and from the end of cleaning respectively.",
            "Where this equipment is shared with another product, the acceptance limit and the "
            "changeover sequence are those of Part III of the Master Manual, and the limit is "
            "the governing one for the cluster rather than one set here.",
        ),
    )


def is_pupsit_step(step: Row, siblings: Sequence[Row]) -> bool:
    """§0.4 -- whether this step is the sterilising filter PUPSIT applies to.

    Three conditions, and the middle one is what makes the rule useful. The step
    has to be a filter; the filter has to be a *sterilising* one, which excludes
    the bioburden-reduction prefilter sitting two steps upstream of it on this
    very matrix; and the product has to have an aseptic operation for the filter
    to be protecting. Printing the block on a weighing station would be the
    copy-pasted boilerplate §0.4 forbids, and would tell an operator to
    integrity-test equipment that has no filter in it.
    """
    subject = f"{step.operation} {step.equipment_category} {step.equipment_name}".casefold()
    if not any(word in subject for word in _FILTER_WORDS):
        return False
    if not any(word in subject for word in _STERILISING_WORDS):
        return False
    downstream = " ".join(f"{r.operation} {r.equipment_category}" for r in siblings).casefold()
    return any(word in downstream for word in _ASEPTIC_WORDS)


def _pupsit(doc: Document, step: Row, siblings: Sequence[Row]) -> None:
    if not is_pupsit_step(step, siblings):
        return
    heading(doc, "PUPSIT", level=2)
    paragraph(
        doc,
        "This step uses a sterilising-grade filter upstream of an aseptic operation, so the "
        "filter is integrity-tested after sterilisation and before use, as well as after use. "
        "The pre-use test is performed without compromising the sterility of the downstream "
        "line; a failed pre-use test stops the batch before any product is filtered.",
    )


def _data_integrity(doc: Document, step: Row) -> None:
    heading(doc, "Data Integrity", level=2)
    if step.is_automated:
        paragraph(
            doc,
            f"This equipment is a GxP computerised system (PLC: {step.plc or 'not stated'}; "
            f"SCADA: {step.scada or 'not stated'}). Access is by individual account, the audit "
            f"trail is enabled and reviewed on the stated cycle, and any electronic record it "
            f"produces is assessed against 21 CFR Part 11 and EU Annex 11.",
        )
    else:
        paragraph(
            doc,
            "This equipment produces no electronic record. Every entry is made on the batch "
            "record at the time the action is performed, in indelible ink, by the person who "
            "performed it.",
        )
    paragraph(
        doc,
        "Records are attributable, legible, contemporaneous, original and accurate, and remain "
        "complete, consistent, enduring and available for the retention period.",
    )


def citations_for(step: Row, rules: Sequence[object]) -> tuple[str, ...]:
    """§0.4 -- the step's clauses, from the rules table. First match wins.

    Keyed on the step's own stage, operation and equipment category rather than
    repeated verbatim on every step, which is what §0.4 forbids. The last rule
    carries no keywords and is the fallback, so every step gets citations.
    """
    subject = f"{step.stage} {step.operation} {step.equipment_category}".casefold()
    for rule in rules:
        entry = dict(rule)  # type: ignore[call-overload]
        keywords = [str(word).casefold() for word in entry.get("keywords", ())]
        if not keywords or any(word in subject for word in keywords):
            return tuple(str(citation) for citation in entry.get("citations", ()))
    return ()


def _references(model: TierModel, doc: Document, step: Row) -> None:
    heading(doc, "References", level=2)
    citations = list(citations_for(step, model.config.seq("sop.regulatory_rules")))
    if step.regulatory.strip():
        citations.append(step.regulatory.strip())
    citations.extend(
        (
            "Master Manual (Volume 0), Part I — common protocols.",
            "Master Manual (Volume 0), Part III — changeover and line clearance.",
        )
    )
    bullets(doc, citations)


# ------------------------------------------------------------------ Part III


def _shared_equipment(plan: OptionPlan, product: Product, doc: Document) -> None:
    """§0.8 -- this product's own share of Part III, in its own file."""
    page_break(doc)
    heading(doc, "Shared equipment and changeover")
    mine = [result for result in plan.maco if product.name in result.cluster.drugs]
    if not mine:
        paragraph(
            doc,
            "No equipment in this Section is shared with another product, so no product-to-"
            "product changeover applies. Batch-to-batch cleaning is still performed to the "
            "method each step states.",
        )
        return

    paragraph(
        doc,
        f"{len(mine)} piece(s) of equipment in this Section are shared with another product. "
        f"Each changeover follows the checklist in Part III of the Master Manual and is "
        f"verified against the governing acceptance limit below.",
    )
    built = table(
        doc,
        ("Cluster", "Equipment", "Shared with", "Worst-case product", "Selected on",
         "Governing limit"),
    )
    for result in mine:
        others = [drug for drug in result.cluster.drugs if drug != product.name]
        worst = result.selection.worst_case
        row(
            built,
            (
                result.cluster.cluster_id,
                result.cluster.equipment_name,
                "; ".join(others),
                worst.drug if worst else "not selectable",
                result.selection.criterion,
                result.governing_limit,
            ),
        )
    note(doc, mine[0].basis)


# ------------------------------------------------------------------ internals


def _line_for(plan: OptionPlan, step: Row) -> Line | None:
    return next((line for line in plan.lines if step in line.rows), None)


def _insert_glossary(model: TierModel, doc: Document, anchor: Paragraph) -> None:
    dictionary = {str(k): str(v) for k, v in model.config.mapping("sop.glossary").items()}
    built = table(doc, ("Abbreviation", "Meaning"))
    for term, meaning in glossary_terms(_text_of(doc), dictionary):
        row(built, (term, meaning))
    element = built._tbl
    element.getparent().remove(element)
    anchor._p.addnext(element)


def _text_of(doc: Document) -> str:
    return "\n".join(
        [p.text for p in doc.paragraphs]
        + [cell.text for t in doc.tables for r in t.rows for cell in r.cells]
    )


def step_text(step: Row) -> str:
    """Everything a step states, for a caller scanning content it did not write."""
    return " ".join(
        value
        for value in (
            step.operation, step.stage, step.description, step.equipment_name,
            step.cpp, step.cqa, step.in_process_controls, step.cleaning_method,
        )
        if value
    )


def _stated(value: Decimal | None) -> str:
    return "not stated" if value is None else str(value.quantize(_2DP))
