"""Running any subset of the three groups, and finding each one's inputs.

The point of the refactor: a group is a thing you can run on its own. These
tests are the statement of what that means -- every subset runs, each stage
finds its inputs wherever they honestly are, and a stage with nowhere to look
says which command produces what it wants rather than failing inside a reader.
"""

from __future__ import annotations

import itertools
from pathlib import Path

import pytest
from openpyxl import load_workbook

from pharma_layout.config.resolved import ResolvedConfig
from pharma_layout.errors import StageInputMissing
from pharma_layout.stages.runner import (
    MANIFEST_NAME,
    StageId,
    StageRequest,
    run_selected,
)

_OPTION = "1 - Premium"


def _subsets() -> list[frozenset[StageId]]:
    stages = list(StageId)
    return [
        frozenset(combination)
        for size in range(len(stages) + 1)
        for combination in itertools.combinations(stages, size)
    ]


class TestEverySubsetRuns:
    @pytest.mark.parametrize("selected", _subsets(), ids=lambda s: "+".join(sorted(s)) or "none")
    def test_a_subset_runs_exactly_the_groups_it_names(
        self, selected: frozenset[StageId], canned: dict[str, Path],
        config: ResolvedConfig, tmp_path: Path,
    ) -> None:
        """All eight combinations, including the empty one. A caller filtering
        stages by a flag will pass an empty set the day every flag is off, and
        that should do nothing rather than raise."""
        outcome = run_selected(
            selected,
            StageRequest(
                source=canned["drugs"], em2=canned["em2"],
                vendor_list=canned["vendor_list"], option=_OPTION,
            ),
            tmp_path,
            config,
        )
        assert set(outcome.ran) == set(selected)

    def test_the_order_is_canonical_however_the_set_was_built(
        self, canned: dict[str, Path], config: ResolvedConfig, tmp_path: Path
    ) -> None:
        """A set has no order, so naming facility first must not run it first --
        the groups have a dependency direction whatever a caller types."""
        outcome = run_selected(
            [StageId.FACILITY, StageId.MATRIX, StageId.VENDOR],
            StageRequest(source=canned["drugs"], option=_OPTION),
            tmp_path,
            config,
        )
        assert outcome.ran == (StageId.MATRIX, StageId.VENDOR, StageId.FACILITY)

    def test_naming_a_stage_twice_runs_it_once(
        self, canned: dict[str, Path], config: ResolvedConfig, tmp_path: Path
    ) -> None:
        outcome = run_selected(
            [StageId.MATRIX, StageId.MATRIX],
            StageRequest(source=canned["drugs"]),
            tmp_path,
            config,
        )
        assert outcome.ran == (StageId.MATRIX,)


class TestTheResolutionLadder:
    def test_an_explicit_path_is_used_even_when_the_out_dir_holds_one(
        self, canned: dict[str, Path], config: ResolvedConfig, tmp_path: Path
    ) -> None:
        """Rung 1 beats rung 3. A person naming a file means that file."""
        run_selected({StageId.MATRIX}, StageRequest(source=canned["drugs"]), tmp_path, config)
        elsewhere = tmp_path / "elsewhere"
        elsewhere.mkdir()
        other = elsewhere / "Equipment_Matrix_2.xlsx"
        other.write_bytes(canned["em2"].read_bytes())

        outcome = run_selected(
            {StageId.VENDOR}, StageRequest(em2=other), tmp_path, config
        )
        assert outcome.vendor is not None
        manifest = (tmp_path / MANIFEST_NAME).read_text(encoding="utf-8")
        assert "Equipment_Matrix_2.xlsx" in manifest

    def test_a_previous_run_in_the_out_dir_is_found(
        self, canned: dict[str, Path], config: ResolvedConfig, tmp_path: Path
    ) -> None:
        """Rung 3 -- the one that makes iterating on a single group practical.
        Group 1 on Monday, group 2 on Tuesday, same --out, no arguments."""
        run_selected({StageId.MATRIX}, StageRequest(source=canned["drugs"]), tmp_path, config)
        outcome = run_selected({StageId.VENDOR}, StageRequest(), tmp_path, config)
        assert outcome.vendor is not None
        assert outcome.vendor.vendor_list.is_file()

    def test_a_stage_with_nowhere_to_look_names_its_producer(
        self, config: ResolvedConfig, tmp_path: Path
    ) -> None:
        """The failure a bare stage call used to produce was a FileNotFoundError
        twenty frames inside a reader. This is what it says instead."""
        with pytest.raises(StageInputMissing) as caught:
            run_selected({StageId.FACILITY}, StageRequest(), tmp_path, config)
        assert caught.value.code == "E-STG-102"
        assert "--only matrix" in (caught.value.remediation or "")

    def test_an_explicit_path_that_is_not_there_is_a_typo_not_a_search(
        self, config: ResolvedConfig, tmp_path: Path
    ) -> None:
        """Naming a file that does not exist must not silently fall through to
        whatever happens to be in the output directory."""
        with pytest.raises(StageInputMissing) as caught:
            run_selected(
                {StageId.VENDOR}, StageRequest(em2=tmp_path / "nope.xlsx"), tmp_path, config
            )
        assert caught.value.code == "E-STG-101"


class TestGroupThreeWithoutGroupTwo:
    def test_the_facility_builds_with_no_vendor_list_at_all(
        self, canned: dict[str, Path], config: ResolvedConfig, tmp_path: Path
    ) -> None:
        """Two matrix tabs are enough to build a facility. Refusing without a
        vendor list would make a buildable plant conditional on a lookup."""
        outcome = run_selected(
            {StageId.FACILITY},
            StageRequest(em2=canned["em2"], option=_OPTION),
            tmp_path,
            config,
        )
        assert outcome.facility is not None
        assert outcome.facility.rooms > 0
        assert not (tmp_path / "Vendor_List.xlsx").exists()


class TestTheManifest:
    def test_two_identical_runs_write_identical_bytes(
        self, canned: dict[str, Path], config: ResolvedConfig, tmp_path: Path
    ) -> None:
        """Digests only, sorted, no timestamps -- so the record describing a
        deterministic run is itself deterministic."""
        request = StageRequest(em2=canned["em2"])
        run_selected({StageId.VENDOR}, request, tmp_path, config)
        first = (tmp_path / MANIFEST_NAME).read_bytes()
        run_selected({StageId.VENDOR}, request, tmp_path, config)
        assert (tmp_path / MANIFEST_NAME).read_bytes() == first

    def test_a_changed_input_is_reported_against_the_stage_that_read_it(
        self, canned: dict[str, Path], config: ResolvedConfig, tmp_path: Path
    ) -> None:
        """The hazard of running one group at a time: edit the drugs list,
        re-run group 1, and the vendor list beside the new matrix was built from
        the old one. Nothing about the two files says so."""
        run_selected({StageId.MATRIX}, StageRequest(source=canned["drugs"]), tmp_path, config)
        run_selected({StageId.VENDOR}, StageRequest(), tmp_path, config)

        em2 = tmp_path / "Equipment_Matrix_2.xlsx"
        book = load_workbook(em2)
        book["Summary Tab"]["Z99"] = "nudged"
        book.save(em2)

        outcome = run_selected({StageId.VENDOR}, StageRequest(), tmp_path, config)
        assert outcome.stale, "a changed input went unreported"
        entry = outcome.stale[0]
        assert entry.stage is StageId.VENDOR
        assert entry.input_name == "Equipment_Matrix_2.xlsx"
        assert entry.built_from != entry.found

    def test_a_corrupt_manifest_costs_a_warning_and_not_the_run(
        self, canned: dict[str, Path], config: ResolvedConfig, tmp_path: Path
    ) -> None:
        """It describes the run rather than contributing to it, so a bad one
        must never be the reason a package cannot be built."""
        (tmp_path / MANIFEST_NAME).write_text("{not json", encoding="utf-8")
        outcome = run_selected(
            {StageId.VENDOR}, StageRequest(em2=canned["em2"]), tmp_path, config
        )
        assert outcome.vendor is not None
        assert outcome.stale == ()


class TestASuppliedStepTwoWorkbookIsTheOneTheLaterGroupsWant:
    """A caller who hands over a Step 2 workbook has named the file the vendor
    and facility groups read. Taking it only as ``source`` -- the thing Step 1
    expands -- made ``--only facility`` refuse the very workbook it was asked
    to draw, and tell the reader to go and produce it.
    """

    def test_facility_alone_draws_the_workbook_it_was_given(
        self, canned: dict[str, Path], config: ResolvedConfig, tmp_path: Path
    ) -> None:
        out = tmp_path / "facility-only"
        outcome = run_selected(
            {StageId.FACILITY},
            StageRequest(source=canned["em2"], option=_OPTION),
            out,
            config,
        )
        assert outcome.facility is not None, "the facility group did not run"
        assert outcome.facility.artifacts, "the facility group wrote nothing"

    def test_vendors_alone_price_the_workbook_they_were_given(
        self, canned: dict[str, Path], config: ResolvedConfig, tmp_path: Path
    ) -> None:
        out = tmp_path / "vendor-only"
        outcome = run_selected(
            {StageId.VENDOR}, StageRequest(source=canned["em2"]), out, config
        )
        assert outcome.vendor is not None, "the vendor group did not run"
        assert outcome.vendor.vendor_list.is_file()

    def test_an_explicit_em2_still_outranks_the_source(
        self, canned: dict[str, Path], config: ResolvedConfig, tmp_path: Path
    ) -> None:
        """The ladder's first rung stays the first rung: a path named outright
        wins over one inferred from the source's shape."""
        out = tmp_path / "explicit-wins"
        outcome = run_selected(
            {StageId.FACILITY},
            StageRequest(source=canned["drugs"], em2=canned["em2"], option=_OPTION),
            out,
            config,
        )
        assert outcome.facility is not None

    def test_a_drugs_list_is_still_not_a_step_two_workbook(
        self, canned: dict[str, Path], config: ResolvedConfig, tmp_path: Path
    ) -> None:
        """The inference reads the file's shape, not the caller's hope: a drugs
        list named as the source must still send the reader to Step 1."""
        out = tmp_path / "drugs-only"
        with pytest.raises(StageInputMissing) as caught:
            run_selected(
                {StageId.FACILITY},
                StageRequest(source=canned["drugs"], option=_OPTION),
                out,
                config,
            )
        assert caught.value.code == "E-STG-102"
