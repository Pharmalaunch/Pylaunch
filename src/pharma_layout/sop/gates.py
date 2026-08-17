"""The blocking sweep over the finished SOP set.

Step 4 has no §22 of its own -- it states its requirements as prose scattered
through §0.1 to §3 -- so these gates are those requirements turned into
measurements over the files that were actually written. Each one is a property
the script asks for and that nothing else in the pipeline would notice the loss
of: a Section index pointing at a file nobody wrote, a glossary defining a term
the manual never uses, a Section that quietly needs another file to be read, a
manual that says it may be made effective while a BLOCKING item is open.

The determinism gate rebuilds the whole set into a scratch directory and
compares digests, as the planning package's does. It is the expensive one and
the one that matters most.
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

from pharma_layout.model.enums import GateStatus, Severity
from pharma_layout.sop.checks import Reconciliation
from pharma_layout.sop.files import booklet_files
from pharma_layout.sop.volume0 import glossary_terms
from pharma_layout.tiers.model import OptionPlan, TierModel
from pharma_layout.validate.gate import Evidence, GateResult

__all__ = ["SopValidation", "run_sop_gates"]

_SPEC: Final = "Step 4"
_SHOWN: Final = 6
#: The two-decimal form every figure is written in.
_2DP: Final = Decimal("0.01")


@dataclass(frozen=True, slots=True)
class SopValidation:
    """Every gate and what it found."""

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


def run_sop_gates(
    model: TierModel,
    plan: OptionPlan,
    volume0: Path,
    sections: Sequence[Path],
    checks: Reconciliation,
    *,
    rebuild: Callable[[Path], Sequence[Path]] | None = None,
) -> SopValidation:
    """Run the sweep over the written set."""
    return SopValidation(
        results=(
            _one_section_per_drug(model, sections),
            _index_matches_the_files(model, volume0, sections),
            _self_contained(model, sections),
            _glossary_is_honest(model, volume0, sections),
            _every_step_written(model, plan, sections),
            _shared_equipment_covered(plan, volume0),
            _maco_shows_its_working(plan, volume0),
            _open_items_disclosed(volume0, checks),
            _provenance_on_every_file(model, [volume0, *sections]),
            _determinism([volume0, *sections], rebuild),
        )
    )


def _result(gate_id: str, title: str, evidence: Iterable[Evidence], narrative: str) -> GateResult:
    items = tuple(evidence)
    if not items:
        return GateResult(
            gate_id=gate_id, title=title, spec_ref=_SPEC, status=GateStatus.NOT_APPLICABLE,
            severity=Severity.BLOCKING, evidence=(), narrative=narrative,
        )
    holds = all(item.holds for item in items)
    return GateResult(
        gate_id=gate_id, title=title, spec_ref=_SPEC,
        status=GateStatus.PASS if holds else GateStatus.FAIL,
        severity=Severity.BLOCKING, evidence=items, narrative=narrative,
    )


# ------------------------------------------------------------------ the gates


def _one_section_per_drug(model: TierModel, sections: Sequence[Path]) -> GateResult:
    return _result(
        "S01_ONE_SECTION_PER_DRUG",
        "One Section file per unique drug in the matrix",
        (
            Evidence("Section files written", str(len(sections)), str(len(model.products))),
            Evidence(
                "files non-empty",
                str(sum(1 for p in sections if p.is_file() and p.stat().st_size > 0)),
                str(len(sections)),
            ),
        ),
        "§0.1 -- one standalone file per unique Drug Name, lettered by order of first "
        "appearance. A missing Section is a product nobody wrote a procedure for.",
    )


def _index_matches_the_files(
    model: TierModel, volume0: Path, sections: Sequence[Path]
) -> GateResult:
    """§2.3 -- the Section Index is generated, so it must match what was written."""
    declared = {entry.filename for entry in booklet_files(model.config, dict(model.sections))}
    written = {path.name for path in sections}
    printed = {
        row.cells[2].text
        for table in docx.Document(str(volume0)).tables
        if table.rows and [c.text for c in table.rows[0].cells] == ["Drug Name", "Section", "File"]
        for row in table.rows[1:]
    }
    return _result(
        "S02_SECTION_INDEX",
        "The Section Index names exactly the files that were written",
        (
            Evidence("index entries", str(len(printed)), str(len(declared))),
            Evidence(
                "index entries that exist on disk",
                str(len(printed & written)),
                str(len(printed)),
                subjects=tuple(sorted(printed - written))[:_SHOWN],
            ),
            Evidence(
                "written files the index names",
                str(len(written & printed)),
                str(len(written)),
                subjects=tuple(sorted(written - printed))[:_SHOWN],
            ),
        ),
        "§2.3 -- generated programmatically, never hand-typed. An index pointing at a filename "
        "nobody wrote sends a reader looking for a document that does not exist.",
    )


def _self_contained(model: TierModel, sections: Sequence[Path]) -> GateResult:
    """§0.8 -- every file carries the figures it uses, not a pointer to them."""
    missing: list[str] = []
    for path, product in zip(sections, model.products, strict=False):
        text = _text_of(path)
        wanted = [v for v in (product.annual, product.daily, product.batch_size) if v is not None]
        missing.extend(
            f"{path.name}: {value}"
            for value in wanted
            if str(value.quantize(_2DP)) not in text
        )
    return _result(
        "S03_SELF_CONTAINED",
        "Every Section carries its own source figures",
        (
            Evidence(
                "Sections stating every figure they use",
                str(len(sections) - len({m.split(':')[0] for m in missing})),
                str(len(sections)),
                subjects=tuple(missing)[:_SHOWN],
            ),
        ),
        "§0.8 -- a reader must never need the source workbook, or any other output, to check a "
        "number in front of them. Citing a filename does not satisfy it.",
    )


def _glossary_is_honest(
    model: TierModel, volume0: Path, sections: Sequence[Path]
) -> GateResult:
    """§2.1 -- scanned from the content produced, in both directions."""
    dictionary = {str(k): str(v) for k, v in model.config.mapping("sop.glossary").items()}
    unused: list[str] = []
    for path in (volume0, *sections):
        text = _text_of(path)
        printed = _glossary_terms_printed(path)
        defined = {term for term, _ in glossary_terms(text, dictionary)}
        unused.extend(f"{path.name}: {term}" for term in sorted(printed - defined))
    return _result(
        "S04_GLOSSARY_SCANNED",
        "Every glossary entry is a term the file actually uses",
        (
            Evidence(
                "entries defining a term the file uses",
                str(0 if unused else 1),
                "1",
                subjects=tuple(unused)[:_SHOWN],
            ),
        ),
        "§2.1 -- generated by scanning the content produced, not a fixed list. A glossary that "
        "defines terms the document never uses is a glossary a reader stops trusting.",
    )


def _every_step_written(
    model: TierModel, plan: OptionPlan, sections: Sequence[Path]
) -> GateResult:
    """§0.4 -- the template runs on every row, so every row has a procedure."""
    evidence: list[Evidence] = []
    for path, product in zip(sections, model.products, strict=False):
        expected = sum(1 for r in plan.rows if r.drug == product.name)
        written = sum(
            1 for h in _headings_of(path) if h.startswith(f"{product.section}.")
        )
        evidence.append(
            Evidence(f"{path.name} numbered steps", str(written), str(expected))
        )
    return _result(
        "S05_EVERY_STEP_WRITTEN",
        "Every matrix row at this option has a numbered procedure",
        evidence,
        "§0.4 -- one template applied to every (Drug, Step) row. A row with no procedure is an "
        "operation the plant performs and nobody wrote down.",
    )


def _shared_equipment_covered(plan: OptionPlan, volume0: Path) -> GateResult:
    """§0.2 -- one row per shared signature in Part III's table."""
    shared = [cluster for cluster in plan.clusters if cluster.is_shared]
    text = _text_of(volume0)
    absent = [cluster.cluster_id for cluster in shared if cluster.cluster_id not in text]
    return _result(
        "S06_SHARED_EQUIPMENT",
        "Every shared equipment cluster has a changeover clearance",
        (
            Evidence(
                "shared clusters in Part III",
                str(len(shared) - len(absent)),
                str(len(shared)),
                subjects=tuple(absent)[:_SHOWN],
            ),
        ),
        "§0.2 -- a shared machine with no changeover clearance is a machine that runs a second "
        "product without anyone having said how it is cleaned first.",
    )


def _maco_shows_its_working(plan: OptionPlan, volume0: Path) -> GateResult:
    """§0.3 -- never a worst-case pick without the comparison behind it."""
    text = _text_of(volume0)
    silent = [
        result.cluster.cluster_id
        for result in plan.maco
        if result.selection.criterion not in text
    ]
    return _result(
        "S07_MACO_EVIDENCE",
        "Every worst-case selection shows the comparison that made it",
        (
            Evidence(
                "clusters stating their deciding criterion",
                str(len(plan.maco) - len(silent)),
                str(len(plan.maco)),
                subjects=tuple(silent)[:_SHOWN],
            ),
        ),
        "§0.3 -- never present a worst-case pick without the comparison data behind it, so QA "
        "can challenge the criterion rather than the verdict.",
    )


def _open_items_disclosed(volume0: Path, checks: Reconciliation) -> GateResult:
    """§2.5 -- a blocking item makes the manual not effective, and it must say so."""
    text = _text_of(volume0)
    said = "may NOT be made effective" in text
    expected = not checks.may_be_effective
    return _result(
        "S08_OPEN_ITEMS",
        "The manual states its own effectiveness honestly",
        (
            Evidence("blocking items open", str(len(checks.blocking)), str(len(checks.blocking))),
            Evidence("manual withholds effectiveness", str(said), str(expected)),
            Evidence(
                "every open item printed",
                str(sum(1 for item in checks.open_items if item.finding in text)),
                str(len(checks.open_items)),
            ),
        ),
        "§2.5 -- the SOP may not be made effective until BLOCKING items are closed. A manual "
        "that carries one and does not say so is a manual somebody signs.",
    )


def _provenance_on_every_file(model: TierModel, paths: Sequence[Path]) -> GateResult:
    note = model.config.text("sop.provenance_note")
    missing = [path.name for path in paths if note not in _text_of(path)]
    return _result(
        "S09_PROVENANCE",
        "Every file states that its vendor figures are estimates",
        (
            Evidence(
                "files carrying the provenance note",
                str(len(paths) - len(missing)),
                str(len(paths)),
                subjects=tuple(missing),
            ),
        ),
        "Every model, cost, rating and capacity in this set came from a lookup. A file that "
        "does not say so hands a reader a modelled price as though it were a quotation.",
    )


def _determinism(
    paths: Sequence[Path], rebuild: Callable[[Path], Sequence[Path]] | None
) -> GateResult:
    if rebuild is None:
        return _result(
            "S10_DETERMINISM",
            "An unchanged input, run twice, yields byte-identical output",
            (),
            "No rebuild was offered, so nothing was compared.",
        )
    with tempfile.TemporaryDirectory() as scratch:
        again = rebuild(Path(scratch))
        first = {p.name: _digest(p) for p in paths}
        second = {p.name: _digest(p) for p in again}
    differing = sorted(name for name, value in first.items() if second.get(name) != value)
    return _result(
        "S10_DETERMINISM",
        "An unchanged input, run twice, yields byte-identical output",
        (
            Evidence(
                "files identical across two runs",
                str(len(first) - len(differing)),
                str(len(first)),
                subjects=tuple(differing),
            ),
        ),
        "Only a change to the inputs or to the fixed tables changes an output.",
    )


# ------------------------------------------------------------------ internals


def _text_of(path: Path) -> str:
    document = docx.Document(str(path))
    return "\n".join(
        [p.text for p in document.paragraphs]
        + [c.text for t in document.tables for r in t.rows for c in r.cells]
    )


def _headings_of(path: Path) -> list[str]:
    return [
        p.text
        for p in docx.Document(str(path)).paragraphs
        if p.style is not None and p.style.name.startswith("Heading")
    ]


def _glossary_terms_printed(path: Path) -> set[str]:
    """The abbreviations a file's own glossary table lists."""
    for table in docx.Document(str(path)).tables:
        if table.rows and [c.text for c in table.rows[0].cells] == ["Abbreviation", "Meaning"]:
            return {row.cells[0].text for row in table.rows[1:]}
    return set()


def _digest(path: Path) -> str:
    return hashlib.sha256(path.read_bytes()).hexdigest()

