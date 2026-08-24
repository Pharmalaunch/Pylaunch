"""The six slots: one per governing instruction script.

This is `docs/scripts/README.md`'s stage-to-script table, made executable. It
exists because that table is load-bearing -- `coverage` infers which document a
`§`-reference points into from the module that carries it -- and a table only
a reader can apply is a table that goes stale.

**The author's numbering is not the pipeline's.** Step 6 §2 calls the facility
generator "the Step-5 Facility Generator", and `sop/volume0.py` cites its own
script as "Step 4" while running last. So the `generate` stage implements what
the documents call Step 5, and the `sop` stage implements a Step 4 that runs
last. Read the `stages` field, never the slot number.

**Stage names are strings here, deliberately.** Importing
:class:`~pharma_layout.chain.Stage` would drag the whole chain -- and with it
all three artifact groups -- into a package whose entire licence is that it
imports none of them. The test suite asserts the strings against the real enum,
which is the same guarantee without the coupling.
"""

from __future__ import annotations

from dataclasses import dataclass
from importlib import resources

__all__ = ["SLOTS", "Slot", "identify", "slot", "slot_for_module"]


@dataclass(frozen=True, slots=True)
class Slot:
    """One instruction script, and everything that answers to it."""

    slot_id: str
    #: What the pane calls it. Short enough for a row label.
    title: str
    #: The committed filename, without extension, of both the `.docx` and `.md`.
    script_stem: str
    #: `chain.Stage` values this script governs. Asserted against the real enum
    #: in the tests rather than imported, so this package stays stage-free.
    stages: tuple[str, ...]
    #: The re-runnable `StageId` group, where one covers it. Planning and the
    #: SOP set have no checkbox of their own, so they carry ``None``.
    group: str | None
    #: Packages or dotted modules under `src/pharma_layout` whose
    #: `§`-references point into this script. `coverage` uses this to place a
    #: citation that does not name its document, most-specific match first.
    #:
    #: Module granularity is not pedantry: `matrix/` implements two scripts.
    #: `build.py` follows Step 1 and `combine.py` follows Step 2, so a package
    #: named as a whole would put half its clauses under the wrong document.
    cited_by: tuple[str, ...]
    #: Distinctive phrases from the document's own opening. Used only to notice
    #: an upload dropped into the wrong slot -- never to refuse one, because an
    #: author is entitled to retitle their own specification.
    marks: tuple[str, ...]

    def packaged(self) -> str | None:
        """The committed extraction that ships in the wheel, if there is one.

        This is what a fresh install reports before anybody has bound anything,
        so the answer to "which revision is this running?" is never "unknown".
        """
        try:
            return (
                resources.files("pharma_layout.instructions.scripts")
                .joinpath(f"{self.script_stem}.md")
                .read_text(encoding="utf-8")
            )
        except (FileNotFoundError, ModuleNotFoundError):
            return None


SLOTS: tuple[Slot, ...] = (
    Slot(
        slot_id="step-1",
        title="Step 1 — Equipment Matrix",
        script_stem="step-1-equipment-matrix",
        stages=("matrix",),
        group="matrix",
        cited_by=(
            "matrix.build",
            "matrix.archetype",
            "matrix.attributes",
            "matrix.operations",
            "matrix.workbook",
            "matrix.gate",
        ),
        marks=("equipment matrix generator", "pharmaceutical equipment matrix"),
    ),
    Slot(
        slot_id="step-2",
        title="Step 2 — Plant-Level Combined Matrix",
        script_stem="step-2-plant-level-combined-matrix",
        stages=("combine",),
        group="matrix",
        cited_by=(
            "matrix.combine",
            "matrix.identity",
            "matrix.plant",
            "matrix.plantsource",
            "matrix.gmp_rules",
            "matrix.summary",
            "matrix.tabs",
            "matrix.checks",
            "matrix.assertions",
            "matrix.release",
        ),
        marks=("step 2", "plant-level combined"),
    ),
    Slot(
        slot_id="step-3",
        title="Step 3 — Vendor Listing",
        script_stem="step-3-vendor-listing",
        stages=("vendors",),
        group="vendor",
        cited_by=("vendor", "tiers"),
        marks=("step 3", "vendor / model choice", "vendor/model choice"),
    ),
    Slot(
        slot_id="step-4",
        title="Step 4 — SOP Set",
        script_stem="step-4-sop-set",
        stages=("sop",),
        group=None,
        # The one gap `docs/scripts/README.md` records: the candidate document
        # on the author's machine has no §0.8, which `sop/volume0.py` cites, so
        # it is probably an earlier revision. Committing the wrong revision of a
        # specification is worse than committing none.
        cited_by=("sop",),
        marks=("standard operating procedure", "sop instructions"),
    ),
    Slot(
        slot_id="step-5",
        title="Step 5 — Facility Generator",
        script_stem="step-5-facility-generator",
        stages=("generate",),
        group="facility",
        cited_by=("ingest", "normalize", "derive", "layout", "render", "validate", "report"),
        marks=(
            "facility equipment register, room register",
            "floor-plan and plot-schematic generator",
            "facility generator",
        ),
    ),
    Slot(
        slot_id="step-6",
        title="Step 6 — Planning Package",
        script_stem="step-6-planning-package",
        stages=("plan",),
        group=None,
        cited_by=("plan",),
        marks=("step 6", "planning-package generator"),
    ),
)

_BY_ID = {record.slot_id: record for record in SLOTS}
#: Longest key first, so `matrix.combine` beats a bare `matrix` if one is ever
#: added, and a package entry still catches every module beneath it.
_BY_MODULE = dict(
    sorted(
        ((module, record.slot_id) for record in SLOTS for module in record.cited_by),
        key=lambda pair: -len(pair[0]),
    )
)


def slot(slot_id: str) -> Slot:
    """The slot with this id, or a `KeyError` naming the six that exist."""
    try:
        return _BY_ID[slot_id]
    except KeyError:
        raise KeyError(f"{slot_id!r} is not a slot; the six are {sorted(_BY_ID)}") from None


def slot_for_module(module: str) -> str | None:
    """Which script a package's `§`-references point into, or `None`.

    `None` is a real answer and not a failure: `coverage` reports a citation it
    cannot place as unattributed rather than guessing, because a guess here puts
    a clause under the wrong document and quietly makes the report wrong.
    """
    for candidate, slot_id in _BY_MODULE.items():
        if module == candidate or module.startswith(f"{candidate}."):
            return slot_id
    return None


def identify(markdown: str) -> str | None:
    """Which slot an uploaded document looks like it belongs to.

    Matched against the opening of the document, where every one of these
    scripts states what it is. Returns `None` when nothing matches, which is
    what happens for a document that is not one of these specifications at all.

    Advisory only. The caller warns; it never refuses. An author who retitles
    their own script should not have to argue with a filename heuristic.
    """
    opening = "\n".join(
        line for line in markdown.splitlines() if not line.startswith(("<!--", "  ", "-->"))
    )[:4000].casefold()
    scored = [
        (sum(mark in opening for mark in record.marks), record.slot_id) for record in SLOTS
    ]
    best, best_id = max(scored)
    if best == 0:
        return None
    # A tie is an ambiguous document, and an ambiguous answer is worse than none.
    if sum(1 for score, _ in scored if score == best) > 1:
        return None
    return best_id
