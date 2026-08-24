"""The six slots, and which stage each one governs.

The registry is the README's stage-to-script table made executable. Its value
is that a wrong answer is now a failing test rather than a paragraph somebody
has to remember to re-read.
"""

from __future__ import annotations

from pathlib import Path

import pytest

from pharma_layout.chain import Stage
from pharma_layout.instructions.extract import committed_pairs
from pharma_layout.instructions.registry import SLOTS, identify, slot

REPO = Path(__file__).resolve().parents[2]


class TestTheSixSlots:
    def test_there_are_six(self) -> None:
        assert len(SLOTS) == 6

    def test_every_slot_names_a_stage_the_chain_has(self) -> None:
        known = {s.value for s in Stage}
        for record in SLOTS:
            assert set(record.stages) <= known, record.slot_id

    def test_every_chain_stage_is_governed_by_exactly_one_slot(self) -> None:
        """No stage runs unsupervised, and none answers to two scripts."""
        owners: dict[str, list[str]] = {}
        for record in SLOTS:
            for stage in record.stages:
                owners.setdefault(stage, []).append(record.slot_id)
        assert sorted(owners) == sorted(s.value for s in Stage)
        assert all(len(v) == 1 for v in owners.values()), owners

    def test_step_four_has_no_committed_script(self) -> None:
        """The one gap the README records, stated here so it cannot be forgotten."""
        assert slot("step-4").packaged() is None

    def test_slot_ids_are_unique(self) -> None:
        assert len({r.slot_id for r in SLOTS}) == len(SLOTS)


class TestTheNumberingTrap:
    """The author's numbers are not the pipeline's, and the registry says so."""

    def test_step_five_governs_the_generate_stage(self) -> None:
        assert slot("step-5").stages == (Stage.FACILITY.value,)

    def test_step_four_governs_the_stage_that_runs_last(self) -> None:
        assert slot("step-4").stages == (Stage.SOP.value,)


class TestIdentifyingAnUploadedDocument:
    """A document dropped into the wrong slot should be noticed, not bound."""

    @pytest.mark.parametrize(
        "stem,expected",
        [
            ("step-1-equipment-matrix", "step-1"),
            ("step-2-plant-level-combined-matrix", "step-2"),
            ("step-3-vendor-listing", "step-3"),
            ("step-6-planning-package", "step-6"),
        ],
    )
    def test_each_committed_script_identifies_as_its_own_slot(
        self, stem: str, expected: str
    ) -> None:
        path = REPO / "src" / "pharma_layout" / "instructions" / "scripts" / f"{stem}.md"
        assert identify(path.read_text(encoding="utf-8")) == expected

    def test_an_unrecognisable_document_identifies_as_nothing(self) -> None:
        """Silence, not a guess: an unknown document is bound wherever it is put."""
        minutes = "# Minutes of the parish council meeting\n\nApologies were received."
        assert identify(minutes) is None


class TestTheCitationMap:
    def test_every_slot_names_the_code_that_cites_it(self) -> None:
        for record in SLOTS:
            assert record.cited_by, record.slot_id

    def test_every_cited_package_exists(self) -> None:
        src = REPO / "src" / "pharma_layout"
        for record in SLOTS:
            for module in record.cited_by:
                target = src.joinpath(*module.split("."))
                assert target.is_dir() or target.with_suffix(".py").is_file(), module

    def test_no_package_is_claimed_by_two_slots(self) -> None:
        """The inference in `coverage` reads this map, so an overlap is ambiguity."""
        seen: dict[str, str] = {}
        for record in SLOTS:
            for module in record.cited_by:
                clash = f"{module} claimed by {seen.get(module)} and {record.slot_id}"
                assert module not in seen, clash
                seen[module] = record.slot_id


class TestThePackagedFallback:
    def test_a_fresh_install_resolves_the_four_committed_scripts(self) -> None:
        for _, md_path in committed_pairs(REPO):
            stem = md_path.stem
            found = next(r for r in SLOTS if r.script_stem == stem)
            assert found.packaged() is not None, stem
