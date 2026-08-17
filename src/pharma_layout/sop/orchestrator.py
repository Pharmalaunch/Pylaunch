"""Building the SOP set in the order its own dependencies require.

The Sections are written first and Volume 0 second, which is the reverse of how
they are read. §2.1 is why: the master glossary covers *"every acronym used
anywhere in the manual"*, and the manual includes the Sections, so Volume 0
cannot be written until their text exists. Nothing else in the set depends on
anything else -- each Section is independent by §0.8 -- so this is the only
ordering constraint there is, and it is enforced by the call order rather than
trusted.

The Consolidated Options Report is built alongside but is not part of the manual:
it compares three tiers, and the SOP set is written against one.
"""

from __future__ import annotations

from dataclasses import dataclass
from decimal import Decimal
from pathlib import Path

from pharma_layout.config.resolved import ResolvedConfig
from pharma_layout.sop.booklet import build_booklets
from pharma_layout.sop.checks import Reconciliation, reconcile
from pharma_layout.sop.gates import SopValidation, run_sop_gates
from pharma_layout.sop.volume0 import build_volume0
from pharma_layout.tiers.model import TierModel, build_tier_model
from pharma_layout.tiers.source import read_source
from pharma_layout.vendor.options_report import build_options_report

__all__ = ["SopPackage", "build_sop_package"]


@dataclass(frozen=True, slots=True)
class SopPackage:
    """What one run of Step 4 produced."""

    model: TierModel
    option: str
    volume0: Path
    sections: tuple[Path, ...]
    #: The Consolidated Options Report, where this run was asked to write one.
    #: It is group 2's artifact and group 2 writes it; the parameter survives
    #: only for a caller that has both a tier model and no vendor stage to
    #: hand, and defaults off so the SOP set does not quietly produce somebody
    #: else's deliverable.
    options_report: Path | None
    reconciliation: Reconciliation
    validation: SopValidation

    @property
    def artifacts(self) -> tuple[Path, ...]:
        report = (self.options_report,) if self.options_report is not None else ()
        return (*report, self.volume0, *self.sections)

    @property
    def passed(self) -> bool:
        return self.validation.passed


def build_sop_package(
    matrix: Path,
    config: ResolvedConfig,
    out_dir: Path,
    *,
    vendor_list: Path | None = None,
    option: str | None = None,
    working_days: int,
    operating_hours: int,
    oee: Decimal,
    with_options_report: bool = False,
    gate: bool = True,
) -> SopPackage:
    """Read both inputs, build the set, and run the gate sweep."""
    source = read_source(matrix, vendor_list)
    model = build_tier_model(
        source,
        config,
        working_days=working_days,
        operating_hours=operating_hours,
        oee=oee,
    )
    chosen = _option(model, option)
    plan = model.plan_for(chosen)
    out_dir.mkdir(parents=True, exist_ok=True)

    report = build_options_report(model, out_dir) if with_options_report else None

    # Sections first: §2.1's glossary covers the whole manual, and the manual is
    # not complete until they exist.
    built = build_booklets(model, plan, out_dir)
    sections = tuple(path for path, _ in built)
    volume0 = build_volume0(
        model, plan, out_dir, manual_text="\n".join(text for _, text in built)
    )

    checks = reconcile(model, plan)

    def rebuild(scratch: Path) -> tuple[Path, ...]:
        """The whole set again, into a scratch directory, for the digest compare.

        Built from the same model rather than re-read from disk: the gate is
        asking whether the writers are deterministic, and re-reading would fold
        the readers' determinism into the same answer and tell us less.
        """
        again = build_booklets(model, plan, scratch)
        master = build_volume0(
            model, plan, scratch, manual_text="\n".join(text for _, text in again)
        )
        return (master, *(path for path, _ in again))

    validation = (
        run_sop_gates(model, plan, volume0, sections, checks, rebuild=rebuild)
        if gate
        else SopValidation(())
    )
    return SopPackage(
        model=model,
        option=chosen,
        volume0=volume0,
        sections=sections,
        options_report=report,
        reconciliation=checks,
        validation=validation,
    )


def _option(model: TierModel, requested: str | None) -> str:
    """Which tier the SOP set is written against.

    Never guessed where the matrix stacks more than one: the tier decides every
    machine the procedures are written for, and a manual naming the wrong one is
    a manual describing equipment the plant does not have. A single-option matrix
    needs no choice, so none is asked for.
    """
    available = model.source.options
    if requested is None:
        if len(available) == 1:
            return available[0]
        raise _refuse(available)
    match = next(
        (o for o in available if o == requested or o.startswith(f"{requested} ")), None
    )
    if match is None:
        raise _refuse(available, requested)
    return match


def _refuse(available: tuple[str, ...], requested: str | None = None) -> Exception:
    from pharma_layout.errors import MatrixError  # noqa: PLC0415 - avoids a cycle at import

    listing = "\n".join(f"    {option}" for option in available)
    if requested is None:
        return MatrixError(
            "E-MTX-032",
            f"The matrix stacks {len(available)} equipment options and none was chosen.",
            remediation=f"Choose one with --option:\n{listing}\n"
            "  The tier decides every machine these procedures are written for.",
            context={"options": ", ".join(available)},
        )
    return MatrixError(
        "E-MTX-032",
        f"No option {requested!r} in the matrix.",
        remediation=f"Available:\n{listing}",
        context={"requested": requested, "options": ", ".join(available)},
    )
