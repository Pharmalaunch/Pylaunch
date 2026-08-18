"""The Equipment Matrix's engineering columns, carried as one block.

The facility stage needed twelve of the matrix's forty-two columns and read
twelve. Step 6 needs most of the rest: the Room Data Sheet states a material of
construction and a cleaning method, the Validation Master Plan reads IQ/OQ/PQ and
the automation signals, the Compliance Matrix rolls up the regulatory references,
and the Design Basis reconciles throughput against the production volumes. Every
one of those is already a column in the workbook, and none of them reached the
model.

They are one dataclass rather than twenty-seven more fields on
:class:`~pharma_layout.model.entities.SourceRecord` because they share a single
property: **each is descriptive text the input either states or does not**.
Nothing here is parsed, resolved or defaulted at ingest. A blank column is
``None`` and stays ``None`` all the way to the Assumptions & Gaps Register, where
Step 6 §23 requires it be named rather than filled in silently.

The production figures are text for the same reason. ``Annual Production`` on a
combined row can read ``"33,000,000 ; 12,000,000"``, and a reader that insisted on
a number would reject a workbook the facility generator builds from without
complaint. They are parsed where they are used -- by the module that knows what
to do when the parse fails -- not here, where the only available answer would be
to refuse the file.
"""

from __future__ import annotations

from dataclasses import dataclass
from typing import Final

__all__ = ["EMPTY_DETAIL", "EngineeringDetail"]


@dataclass(frozen=True, slots=True)
class EngineeringDetail:
    """One matrix row's engineering columns, verbatim.

    Every field is the input's own text, trimmed, or ``None`` where the column
    was absent or the cell blank. The two are deliberately indistinguishable:
    Step 6 §23 treats both as a gap against the record, and a reader deciding
    which of the two it was would be deciding it from the schema rather than
    from anything the source said.
    """

    # --- identity the record itself does not carry -------------------------
    strength: str | None = None
    dosage_form: str | None = None
    description: str | None = None

    # --- §9/§10: what the plant has to make --------------------------------
    batch_size: str | None = None
    annual_production: str | None = None
    monthly_production: str | None = None
    daily_production: str | None = None
    equipment_capacity: str | None = None
    equipment_manufacturer: str | None = None
    #: The two columns that exist only on the Vendor List. They reach a record
    #: through §5c's priority order like any other field, so a run with no
    #: vendor list simply has neither and the concept CAPEX says so.
    equipment_cost: str | None = None
    market_rating: str | None = None
    #: The rated hour and its unit as the vendor lookup recorded them -- typed
    #: fields, not the prose of ``equipment_capacity``. Carried so no consumer
    #: has to recover a throughput by reading a sentence, which three of them
    #: tried and none of them got right.
    rated_throughput: str | None = None
    throughput_unit: str | None = None

    # --- §14: what the machine is, and what touches product ----------------
    material_of_construction: str | None = None
    contact_product: str | None = None
    cip_required: str | None = None
    sip_required: str | None = None

    # --- §19: automation, and therefore computer-system validation ---------
    automation_level: str | None = None
    plc_required: str | None = None
    scada_compatible: str | None = None

    # --- §16/§18: what is monitored, and how it is cleaned -----------------
    environmental_monitoring: str | None = None
    cleaning_method: str | None = None

    # --- §12/§19: what makes the product right, and what proves it ---------
    critical_process_parameters: str | None = None
    critical_quality_attributes: str | None = None
    in_process_controls: str | None = None
    sampling_requirement: str | None = None
    validation_requirement: str | None = None
    iq_oq_pq: str | None = None
    calibration_requirement: str | None = None

    # --- §11: the clauses the row itself cites -----------------------------
    regulatory_references: str | None = None
    engineering_notes: str | None = None

    @property
    def is_contact_product(self) -> bool:
        """Whether product touches this machine.

        ``Yes`` is the matrix's own spelling; anything else -- ``No``, a blank,
        a column that was never there -- is false. A machine wrongly read as
        product-contact pulls a cleaning-validation row into the VMP that no
        one has to execute, which is a smaller error than the reverse but still
        an error, so the comparison is against the affirmative and not against
        the negative.
        """
        return (self.contact_product or "").strip().casefold().startswith("y")

    @property
    def requires_computer_validation(self) -> bool:
        """Whether §19's CSV scope reaches this record.

        A PLC or a SCADA connection is a GxP computerised system, so either one
        answering yes puts the record in scope. Read from the two columns rather
        than from the automation tier's name, because the tier is a commercial
        label and these two are the technical fact.
        """
        return any(
            (value or "").strip().casefold().startswith("y")
            for value in (self.plc_required, self.scada_compatible)
        )

    @property
    def cip_or_sip(self) -> bool:
        return any(
            (value or "").strip().casefold().startswith("y")
            for value in (self.cip_required, self.sip_required)
        )


#: The detail block of a record read before Step 6 existed, or by a reader that
#: was given none of these columns. Every field absent, which is what a document
#: reads as "the input did not say" -- so no caller needs a ``None`` check on the
#: container before asking about a field.
EMPTY_DETAIL: Final = EngineeringDetail()
