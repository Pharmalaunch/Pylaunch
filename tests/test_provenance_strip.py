"""What produced this sheet, printed on the sheet.

§1f makes this a release condition rather than a courtesy: a controlled
engineering record must be attributable on its face, without reference to the
session that produced it. A drawing that cannot name the specification it
followed cannot be checked against that specification afterwards, and the check
is the only reason to keep the specification.
"""

from __future__ import annotations

from pathlib import Path

import pytest

from pharma_layout.config.loader import load_config
from pharma_layout.model.enums import Confidence
from pharma_layout.pipeline import RunContext, generate


def run(matrix: Path, out: Path, **over: str):
    config = load_config(set_overrides=[f"{k}={v}" for k, v in over.items()])
    return generate(matrix, RunContext.build(config, out, option="1"))


def lines(result) -> list[str]:
    return [
        str(e.text)
        for sheet in result.sheets
        for e in sheet.ledger
        if e.role == "PROVENANCE" and e.text
    ]


@pytest.fixture(scope="module")
def plain(tracked_matrix: Path, tmp_path_factory: pytest.TempPathFactory):
    return run(tracked_matrix, tmp_path_factory.mktemp("prov"), **{'project.client': '"T"'})


@pytest.fixture(scope="module")
def bound(tracked_matrix: Path, tmp_path_factory: pytest.TempPathFactory):
    return run(
        tracked_matrix,
        tmp_path_factory.mktemp("prov-bound"),
        **{"project.client": '"T"', "meta.instruction_revision": '"f3b6e1f25e71"'},
    )


class TestItIsOnEverySheet:
    def test_two_lines_per_sheet(self, plain) -> None:
        """§20 puts the furniture on every sheet, including every split sheet."""
        for sheet in plain.sheets:
            found = [e for e in sheet.ledger if e.role == "PROVENANCE"]
            assert len(found) == 2, sheet.sheet_id


class TestTheDimensionBasis:
    def test_it_counts_the_rooms_resting_on_an_assumption(self, plain) -> None:
        assumed = sum(
            1 for r in plain.model.rooms if r.dims_confidence is Confidence.ASSUMED
        )
        basis = next(line for line in lines(plain) if line.startswith("DIMENSION BASIS"))
        assert f"{assumed} of {len(plain.model.rooms)}" in basis

    def test_the_count_is_real_on_the_tracked_fixture(self, plain) -> None:
        """A line that always read zero would be decoration."""
        assumed = sum(
            1 for r in plain.model.rooms if r.dims_confidence is Confidence.ASSUMED
        )
        assert assumed > 0


class TestTheIdentityLine:
    def test_it_names_the_option_the_scale_and_the_specification(self, plain) -> None:
        identity = lines(plain)[1]
        assert "Option 1" in identity
        assert "units/m" in identity
        assert load_config().text("meta.spec_version") in identity

    def test_an_unbound_run_says_so_rather_than_going_silent(self, plain) -> None:
        """Silence would read as 'no specification', which is not what is true."""
        assert "as committed with this build" in lines(plain)[1]

    def test_a_bound_revision_is_named(self, bound) -> None:
        assert "instruction f3b6e1f25e71" in lines(bound)[1]

    def test_the_two_runs_differ_only_in_that(self, plain, bound) -> None:
        assert lines(plain)[0] == lines(bound)[0]
        assert lines(plain)[1] != lines(bound)[1]


class TestWhatIsDeliberatelyAbsent:
    def test_no_conflated_gate_status_is_printed(self, plain) -> None:
        """§22g makes an unqualified "all gates passed" a publication defect.

        Gates run after rendering here, so a sheet cannot know its own result
        without a second pass, and §22f wants two non-interchangeable status
        channels this build models as one. Printing a single figure would be
        worse than printing none, so this asserts the absence on purpose.
        """
        joined = " ".join(lines(plain))
        for claim in ("PASS", "all gates", "compliant", "verified design"):
            assert claim not in joined
