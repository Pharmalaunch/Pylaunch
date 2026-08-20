"""Step 3 §16 -- the twenty-one assertions, and §19's release text.

An assertion that cannot yet be evaluated fails and says what it is waiting for.
The alternative -- passing, or being absent from the table -- is a release that
claims a control it does not have, which is the single thing §21's regression
lock exists to stop.
"""

from __future__ import annotations

from pathlib import Path

import pytest

from pharma_layout.matrix.combine import combine
from pharma_layout.matrix.plantsource import read_plant
from pharma_layout.matrix.release import write_release
from pharma_layout.vendor.assertions import (
    FAIL_TEXT,
    PARTIAL_TEXT,
    PASS_TEXT,
    check_all,
    release_text,
)
from pharma_layout.vendor.options import OPTION_COLUMNS, option_rows
from pharma_layout.vendor.vendors import VendorCache

_RULES = {"sip": {"cycle_equipment": []}, "em": {"grade_a_prefixes": []}}


def _spec_texts() -> dict[str, str]:
    """§19's three sentences, read out of the committed script."""
    body = Path("docs/scripts/step-3-vendor-listing.md").read_text()
    section = body.split("## 19. Success / Partial / Fail Text")[1]
    found = {}
    for name in ("PASS", "PARTIAL", "FAIL"):
        line = next(ln for ln in section.splitlines() if ln.startswith(f"{name}:"))
        found[name] = line.split('"', 1)[1].rsplit('"', 1)[0]
    return found


@pytest.fixture
def built(tracked_matrix: Path, tmp_path: Path):
    em2 = write_release(combine(tracked_matrix), tmp_path / "em2.xlsx", rules=_RULES).path
    source = read_plant(em2)
    return source, option_rows(source, VendorCache(), config=None)


class TestTheTable:
    def test_it_holds_all_twenty_one_in_order(self, built) -> None:
        found = check_all(*built)
        assert [a.aid for a in found] == [f"A{n}" for n in range(1, 22)]

    def test_the_shape_assertions_pass(self, built) -> None:
        """A1, A2, A3, A11, A13-A16 and A21 are decided by the output's own
        shape, which this stage produces in full."""
        found = {a.aid: a for a in check_all(*built)}
        for aid in ("A1", "A2", "A3", "A11", "A13", "A14", "A15", "A16", "A21"):
            assert found[aid].passed, (aid, found[aid].detail)

    def test_the_evidence_assertions_fail_and_name_what_they_need(self, built) -> None:
        """A4-A10, A12, A17-A20 need evidence Stage 2 gathers and judgements
        Stages 3 and 4 make. Passing them now would be the release claiming a
        control it does not have."""
        found = {a.aid: a for a in check_all(*built)}
        for aid in ("A4", "A6", "A7", "A9", "A12", "A17"):
            assert not found[aid].passed, aid
            assert "§" in found[aid].detail, (aid, found[aid].detail)


class TestTheReleaseText:
    def test_the_three_are_the_scripts_sentences_verbatim(self) -> None:
        spec = _spec_texts()
        assert spec["PASS"] == PASS_TEXT
        assert spec["PARTIAL"] == PARTIAL_TEXT
        assert spec["FAIL"] == FAIL_TEXT

    def test_this_stage_releases_partial(self, built) -> None:
        """§19: PARTIAL is "permitted when all unresolved/provisional items are
        visible". They are -- every unfilled column states UNRESOLVED and every
        deferred assertion names its section."""
        assert release_text(check_all(*built)) == PARTIAL_TEXT

    def test_a_zero_row_output_is_a_fail(self, built) -> None:
        """§19: FAIL applies to "a successful zero-row output". A14 is where
        that is caught and it is blocking."""
        source, _rows = built
        assert release_text(check_all(source, [])) == FAIL_TEXT

    def test_a_broken_stable_identity_is_a_fail(self, built) -> None:
        """§19: FAIL applies to broken traceability. A2 is blocking."""
        source, rows = built
        at = OPTION_COLUMNS.index("Equipment Requirement ID")
        damaged = [list(row) for row in rows]
        damaged[0][at] = "ER-NOT-A-REQUIREMENT"
        assert release_text(check_all(source, damaged)) == FAIL_TEXT
