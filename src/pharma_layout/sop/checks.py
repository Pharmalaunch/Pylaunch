"""Step 4 §2.5 -- source-data reconciliation, and the open items it raises.

Nine checks that count rather than inspect, and an Open Items register with a
severity on every entry. §2.5 gives the register teeth: *"The SOP may not be made
effective until BLOCKING items are closed."* So a BLOCKING item is not a warning
with strong wording -- it is a statement that this manual is not yet a
controlled document, and the checks that raise one are the checks where
proceeding would mean operating without something the operation needs.

**A check that cannot run says so rather than passing.** The matrix carries no
per-ingredient mass column, so the mass-balance check has nothing to balance;
§2.5 anticipates exactly that and asks for "an explicit note that the Matrix
lacks per-ingredient mass data". A check reported as passed because it had
nothing to test is the most expensive kind of green.

**The severities are not decoration.** A capacity shortfall is BLOCKING because
the plant cannot make the stated volumes; a missing PDE on shared equipment is
BLOCKING because a shared facility without a cleaning limit has no basis for
releasing the second product. An unpriced line is a WARNING: the estimate is
understated and the document says by which lines, but nothing about the
operation is unsafe.
"""

from __future__ import annotations

from dataclasses import dataclass
from decimal import Decimal
from typing import Final

from pharma_layout.tiers.model import OptionPlan, TierModel

__all__ = ["BLOCKING", "WARNING", "Check", "OpenItem", "Reconciliation", "reconcile"]

BLOCKING: Final = "BLOCKING"
WARNING: Final = "WARNING"

PASS: Final = "Pass"
FAIL: Final = "Fail"
NOT_TESTABLE: Final = "Not testable"

#: How far a derived volume may sit from the stated one before the check fails.
#: A tenth of a percent: the figures are divisions of an annual volume, so they
#: differ only by the rounding the source applied when it wrote them down.
_TOLERANCE: Final = Decimal("0.001")
_FULL: Final = Decimal(100)


@dataclass(frozen=True, slots=True)
class Check:
    """One reconciliation check and what it found."""

    name: str
    result: str
    detail: str

    @property
    def passed(self) -> bool:
        return self.result == PASS


@dataclass(frozen=True, slots=True)
class OpenItem:
    """One thing QA has to dispose of before this manual is effective."""

    number: int
    severity: str
    finding: str
    effect: str
    action: str

    @property
    def blocks_release(self) -> bool:
        return self.severity == BLOCKING


@dataclass(frozen=True, slots=True)
class Reconciliation:
    """§2.5 -- every check, and every item they raised."""

    checks: tuple[Check, ...]
    open_items: tuple[OpenItem, ...]

    @property
    def blocking(self) -> tuple[OpenItem, ...]:
        return tuple(item for item in self.open_items if item.blocks_release)

    @property
    def may_be_effective(self) -> bool:
        """§2.5 -- whether this manual may be made effective at all."""
        return not self.blocking


def reconcile(model: TierModel, plan: OptionPlan) -> Reconciliation:
    """Run the §2.5 checks against one option tier."""
    findings: list[OpenItem] = []
    checks = (
        _drug_cross_reference(model, plan),
        _volume_reconciliation(model, findings),
        _strength_consistency(model, findings),
        _mass_balance(),
        _single_model_per_step(model, plan, findings),
        _material_of_construction(plan, findings),
        _cleaning_flag(plan, findings),
        _capacity_within_the_day(plan, findings),
        _sharing_graph(plan),
    )
    _toxicology(plan, findings)
    _pricing(model, plan, findings)
    return Reconciliation(
        checks=checks,
        open_items=tuple(
            OpenItem(number=n, severity=i.severity, finding=i.finding, effect=i.effect,
                     action=i.action)
            for n, i in enumerate(
                sorted(findings, key=lambda i: (i.severity != BLOCKING, i.finding)), start=1
            )
        ),
    )


def _raise(
    findings: list[OpenItem], severity: str, finding: str, effect: str, action: str
) -> None:
    findings.append(OpenItem(number=0, severity=severity, finding=finding, effect=effect,
                             action=action))


# ------------------------------------------------------------------ the checks


def _drug_cross_reference(model: TierModel, plan: OptionPlan) -> Check:
    covered = {row.drug for row in plan.rows}
    missing = sorted({p.name for p in model.products} - covered)
    return Check(
        "Drug list to Equipment Matrix cross-reference",
        FAIL if missing else PASS,
        f"{len(covered)} of {len(model.products)} product(s) have operations at this option"
        + (f"; missing: {', '.join(missing)}" if missing else ""),
    )


def _volume_reconciliation(model: TierModel, findings: list[OpenItem]) -> Check:
    """Annual to monthly to daily, checked rather than assumed consistent."""
    off: list[str] = []
    unstated: list[str] = []
    for product in model.products:
        if product.annual is None:
            unstated.append(product.name)
            continue
        for label, stated, divisor in (
            ("daily", product.daily, Decimal(model.working_days)),
            ("monthly", product.monthly, Decimal(12)),
        ):
            if stated is None or divisor <= 0:
                continue
            expected = product.annual / divisor
            if expected == 0 or abs(stated - expected) / expected > _TOLERANCE:
                off.append(f"{product.name} {label}: states {stated}, annual implies {expected}")

    for name in unstated:
        _raise(
            findings,
            BLOCKING,
            f"{name} states no annual production volume.",
            "Every line serving it is sized against an unknown demand, so no equipment count "
            "in this manual can be justified for that product.",
            "Supply the annual volume in the drugs list and regenerate.",
        )
    for problem in off:
        _raise(
            findings,
            WARNING,
            f"Volume figures disagree: {problem}.",
            "The daily demand the sizing used may not be the demand the source intended.",
            "Reconcile the production columns at source; the annual figure governs here.",
        )
    return Check(
        "Annual to monthly to daily volume reconciliation",
        FAIL if off or unstated else PASS,
        f"{len(model.products) - len(unstated) - len(off)} of {len(model.products)} "
        f"product(s) reconcile within {_TOLERANCE * _FULL}%",
    )


def _strength_consistency(model: TierModel, findings: list[OpenItem]) -> Check:
    inconsistent: list[str] = []
    for product in model.products:
        stated = {r.strength.strip() for r in model.source.rows
                  if r.drug == product.name and r.strength.strip()}
        if len(stated) > 1:
            inconsistent.append(f"{product.name}: {', '.join(sorted(stated))}")
    for problem in inconsistent:
        _raise(
            findings,
            BLOCKING,
            f"One product carries more than one strength: {problem}.",
            "A Section written for a product of ambiguous strength states a batch size and a "
            "dose that may belong to a different presentation.",
            "Split the presentations into separate products, or correct the source.",
        )
    return Check(
        "Strength consistency per product",
        FAIL if inconsistent else PASS,
        f"{len(model.products) - len(inconsistent)} of {len(model.products)} product(s) state "
        f"one strength throughout",
    )


def _mass_balance() -> Check:
    """§2.5 permits the explicit note where the data is simply not there."""
    return Check(
        "Mass balance per material / ingredient",
        NOT_TESTABLE,
        "The Equipment Matrix carries no per-ingredient mass column, so there is nothing to "
        "balance. This is a gap in the source rather than a failed check, and no mass balance "
        "in this manual should be read as verified.",
    )


def _single_model_per_step(
    model: TierModel, plan: OptionPlan, findings: list[OpenItem]
) -> Check:
    """§2.5 -- one model per process step per option, per ranked choice."""
    duplicated: list[str] = []
    for choice in model.source.choices() or ("1",):
        seen: dict[tuple[str, str, str], str] = {}
        for line in plan.lines:
            vendor = line.vendor(choice)
            if vendor is None or not vendor.model:
                continue
            for source_row in line.rows:
                key = (source_row.drug, source_row.operation, choice)
                if key in seen and seen[key] != vendor.model:
                    duplicated.append(
                        f"{source_row.drug} / {source_row.operation} at choice {choice}: "
                        f"{seen[key]} and {vendor.model}"
                    )
                seen[key] = vendor.model
    for problem in duplicated:
        _raise(
            findings,
            BLOCKING,
            f"Two models are selected for one process step: {problem}.",
            "The Section for that step cannot say which machine it is written for.",
            "Resolve the duplicate in the Vendor List before this manual is issued.",
        )
    return Check(
        "One model per process step per option and choice",
        FAIL if duplicated else PASS,
        f"{len(duplicated)} conflict(s) across {len(plan.lines)} consolidated line(s)",
    )


def _material_of_construction(plan: OptionPlan, findings: list[OpenItem]) -> Check:
    contact = [r for r in plan.rows if r.is_contact_product]
    silent = [r for r in contact if not r.material_of_construction.strip()]
    if silent:
        _raise(
            findings,
            WARNING,
            f"{len(silent)} product-contact operation(s) state no material of construction.",
            "The cleaning method and the swab-recovery surface cannot be qualified for those "
            "operations from this manual alone.",
            "Confirm the contact material against the vendor datasheet for each.",
        )
    return Check(
        "Material of construction on product-contact equipment",
        FAIL if silent else PASS,
        f"{len(contact) - len(silent)} of {len(contact)} product-contact operation(s) state one",
    )


def _cleaning_flag(plan: OptionPlan, findings: list[OpenItem]) -> Check:
    contact = [r for r in plan.rows if r.is_contact_product]
    silent = [r for r in contact if not r.cleaning_method.strip()]
    if silent:
        _raise(
            findings,
            BLOCKING,
            f"{len(silent)} product-contact operation(s) state no cleaning method.",
            "A product-contact surface with no cleaning method has no changeover procedure, "
            "and the equipment cannot be released to a second product.",
            "State the cleaning method for each in the Equipment Matrix.",
        )
    return Check(
        "Cleaning-validation requirement flagged on contact equipment",
        FAIL if silent else PASS,
        f"{len(contact) - len(silent)} of {len(contact)} product-contact operation(s) state a "
        f"cleaning method",
    )


def _capacity_within_the_day(plan: OptionPlan, findings: list[OpenItem]) -> Check:
    """§2.5 -- equipment capacity against daily demand inside the shift window."""
    assessed = [line for line in plan.lines if line.utilisation_percent is not None]
    over = [line for line in assessed if (line.utilisation_percent or Decimal(0)) > _FULL]
    for line in over:
        percent = line.utilisation_percent or Decimal(0)
        _raise(
            findings,
            BLOCKING,
            f"{line.category or line.name} is required at "
            f"{percent.quantize(Decimal('0.01'))}% of what it can make in the operating day.",
            "The plant cannot meet the stated volumes on this equipment in the stated shift "
            "pattern, so every downstream schedule in this manual is unachievable.",
            "Add a unit, lengthen the operating day, or select a faster model.",
        )
    return Check(
        "Equipment capacity against daily demand in the shift window",
        FAIL if over else PASS,
        f"{len(assessed) - len(over)} of {len(assessed)} rate-comparable line(s) are within "
        f"capacity; {len(plan.lines) - len(assessed)} line(s) state no comparable rate",
    )


def _sharing_graph(plan: OptionPlan) -> Check:
    """§2.5 -- the graph's size, so QA can gauge Part III's scope at a glance."""
    shared = [cluster for cluster in plan.clusters if cluster.is_shared]
    largest = max((len(cluster.drugs) for cluster in shared), default=0)
    return Check(
        "Equipment-sharing graph size and complexity",
        PASS,
        f"{len(shared)} shared cluster(s) of {len(plan.clusters)} signature(s); largest cluster "
        f"serves {largest} product(s). Part III writes one changeover clearance per shared "
        f"cluster.",
    )


# ------------------------------------------------- items with no check of their own


def _toxicology(plan: OptionPlan, findings: list[OpenItem]) -> None:
    """§2.5 -- required toxicology data missing, where sharing makes it required."""
    without = [result for result in plan.maco if not result.is_derivable]
    if not without:
        return
    _raise(
        findings,
        BLOCKING,
        f"No health-based exposure limit is stated for any product, so none of the "
        f"{len(without)} shared equipment cluster(s) has a computed acceptance limit.",
        "A shared facility with no cleaning limit has no basis on which to release the second "
        "product onto the equipment. Every MACO in Part III is a placeholder.",
        "Supply a PDE per API from the toxicological assessment and regenerate; the worst-case "
        "selection and the governing limit follow from it automatically.",
    )


def _pricing(model: TierModel, plan: OptionPlan, findings: list[OpenItem]) -> None:
    for choice in model.source.choices() or ("1",):
        unpriced = plan.unpriced(choice)
        if not unpriced:
            continue
        _raise(
            findings,
            WARNING,
            f"{len(unpriced)} equipment line(s) carry no price at vendor choice {choice}.",
            "The indicative CAPEX for that choice is understated by whatever those machines "
            "cost, and the comparison between options is not like for like.",
            "Fill the vendor cache for those contexts, or enter a quotation against each.",
        )
