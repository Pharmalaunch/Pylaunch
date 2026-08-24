"""Reading the code's own citations against the document they point into."""

from __future__ import annotations

from pathlib import Path

from pharma_layout.instructions.coverage import Citation, citations, coverage
from pharma_layout.instructions.registry import SLOTS

SRC = Path(__file__).resolve().parents[2] / "src" / "pharma_layout"

DOC = """<!-- header -->

## 1. Execution Directive

Body.

### 1a. Standards

Body.

## 16. Floor Plan

Sized under §8e.

### 16e. Room-Card Contents

Body.
"""


def cite(ref: str, slot_id: str | None = "step-5", **over: object) -> Citation:
    base = {"ref": ref, "slot_id": slot_id, "origin": "x.py:1", "explicit": False}
    base.update(over)
    return Citation(**base)  # type: ignore[arg-type]


class TestTheThreeLists:
    def test_a_cited_clause_is_covered(self) -> None:
        result = coverage("step-5", DOC, found=[cite("16e")])
        assert "16e" in result.covered

    def test_a_clause_nothing_cites_is_the_work_list(self) -> None:
        result = coverage("step-5", DOC, found=[cite("16e")])
        assert "1a" in result.uncited
        assert "16e" not in result.uncited

    def test_a_citation_the_document_has_lost_is_stale(self) -> None:
        """The §15 trap: a reference that has silently changed meaning."""
        result = coverage("step-5", DOC, found=[cite("20.20")])
        assert [c.ref for c in result.stale] == ["20.20"]

    def test_a_citation_for_another_slot_is_neither(self) -> None:
        result = coverage("step-5", DOC, found=[cite("16e", slot_id="step-3")])
        assert not result.covered
        assert not result.stale

    def test_clauses_sort_in_document_order(self) -> None:
        """9 before 10, not after it."""
        doc = "## 9. Nine\n\nb\n\n## 10. Ten\n\nb\n\n## 2. Two\n\nb\n"
        assert coverage("step-5", doc, found=[]).uncited == ("2", "9", "10")


class TestPlacingACitation:
    def test_an_explicit_prefix_wins(self) -> None:
        """Seven ledger entries already write `Step 6 §21g`. That form governs."""
        found = [c for c in citations(SRC) if c.explicit]
        assert found, "no explicit citation found in the tree"
        assert all(c.slot_id is not None for c in found)

    def test_a_prefix_governs_the_clauses_after_it(self) -> None:
        from pharma_layout.instructions.coverage import _clauses  # noqa: PLC0415

        assert list(_clauses("Step 6 §21g, §22")) == [("21g", "step-6"), ("22", "step-6")]

    def test_a_clause_before_any_prefix_is_unplaced(self) -> None:
        from pharma_layout.instructions.coverage import _clauses  # noqa: PLC0415

        assert list(_clauses("§7, Step 4 §1.3")) == [("7", None), ("1.3", "step-4")]

    def test_an_unplaceable_citation_is_reported_not_guessed(self) -> None:
        """A guess files a clause under the wrong document and hides the error."""
        result = coverage("step-5", DOC, found=[cite("16e", slot_id=None)])
        assert [c.ref for c in result.unattributed] == ["16e"]
        assert not result.covered


class TestReadingTheRealTree:
    """The harvest against this repository, as a claim about the harvest itself."""

    def test_prose_references_are_collected_not_only_gate_fields(self) -> None:
        """They outnumber the registered fields four to one and carry Steps 1-3."""
        found = citations(SRC)
        kinds = {c.kind for c in found}
        assert {"prose", "gate", "ledger"} <= kinds
        prose = [c for c in found if c.kind == "prose"]
        gates = [c for c in found if c.kind == "gate"]
        assert len(prose) > len(gates)

    def test_this_package_does_not_cite_itself(self) -> None:
        """Counting our own prose as coverage would be marking our own homework."""
        found = citations(SRC)
        assert not [c for c in found if c.origin.startswith("instructions/")]

    def test_the_implemented_scripts_read_as_implemented(self) -> None:
        """Steps 1-3 are built; a harvest that says otherwise is measuring wrong."""
        found = citations(SRC)
        for slot_id in ("step-1", "step-2", "step-3"):
            record = next(s for s in SLOTS if s.slot_id == slot_id)
            body = record.packaged()
            assert body is not None
            result = coverage(slot_id, body, found=found)
            assert len(result.covered) > len(result.uncited), result.summary()

    def test_the_new_step_five_reads_as_a_migration(self) -> None:
        """Most of it is uncited and the old citations are stale. That is the point.

        The numbers move as the migration lands. The direction is the claim: a
        specification the code has not been written against yet must not report
        as covered.
        """
        record = next(s for s in SLOTS if s.slot_id == "step-5")
        body = record.packaged()
        assert body is not None
        result = coverage("step-5", body, found=citations(SRC))
        assert len(result.uncited) > len(result.covered)
        assert result.stale, "citations written against SPEC-v2 must show as stale"
