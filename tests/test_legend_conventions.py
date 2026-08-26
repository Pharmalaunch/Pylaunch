"""Every convention the drawing uses is keyed, including the new ones.

§16f: the legend is produced by registration rather than by recollection, and
its failure mode is quiet -- a convention added to the plan and forgotten in the
key sends a reader looking for a meaning that is not there. Three conventions
landed on the drawing in this stream; all three had to reach the legend, and one
of them is a boundary a reader meets on a card with no other way to interpret it.
"""

from __future__ import annotations

from pathlib import Path

import pytest

from pharma_layout.config.loader import load_config
from pharma_layout.pipeline import RunContext, generate

FIXTURE = Path(__file__).parent / "fixtures" / "supplied_matrix_reference.xlsx"


@pytest.fixture(scope="module")
def drawn(tmp_path_factory: pytest.TempPathFactory):
    if not FIXTURE.is_file():
        pytest.skip(f"{FIXTURE.name} is not tracked here")
    out = tmp_path_factory.mktemp("legend")
    return generate(FIXTURE, RunContext.build(load_config(), out, option="1"))


def labels(result) -> list[str]:
    """Every legend label, reassembled from the rows it was drawn on.

    A label that does not fit its column wraps, so one key can be two runs in
    the ledger. They share the key's own id, which is what makes the join exact
    rather than a guess -- a continuation line and the next key in the section
    both sit one row down at the same left edge.
    """
    joined: dict[tuple[str, str], list[str]] = {}
    out: list[str] = []
    for sheet in result.sheets:
        for entry in sheet.ledger:
            if not entry.text:
                continue
            if entry.role == "LEGEND_HEADING":
                out.append(str(entry.text).casefold())
            elif entry.role == "LEGEND_LABEL":
                joined.setdefault((sheet.sheet_id, entry.owner_id or ""), []).append(
                    str(entry.text)
                )
    return out + [" ".join(lines).casefold() for lines in joined.values()]


def roles(result) -> set[str]:
    return {e.role for s in result.sheets for e in s.ledger}


class TestTheNewConventionsAreKeyed:
    def test_the_local_critical_zone_has_a_row(self, drawn) -> None:
        assert any("not the grade of the room" in text for text in labels(drawn))

    def test_its_sample_is_drawn_not_merely_described(self, drawn) -> None:
        """A row whose sample failed to build is a row keying nothing."""
        assert "LEGEND_CRITICAL" in roles(drawn)

    def test_the_clear_width_convention_has_a_row(self, drawn) -> None:
        assert any("printed beside every opening" in text for text in labels(drawn))

    def test_the_double_leaf_row_states_the_rule_not_just_the_symbol(self, drawn) -> None:
        """A reader seeing two leaves should learn the threshold, not that this
        door is merely different."""
        ceiling = load_config().decimal("doors.single_leaf_max_m")
        assert any(
            "single-leaf maximum" in text and str(ceiling) in text for text in labels(drawn)
        )


class TestTheGateWouldCatchTheOmission:
    def test_a_drawn_critical_zone_without_a_key_fails(self, drawn) -> None:
        """The check exists in the gate, not only here, so it is a release condition."""
        result = next(
            r for r in drawn.validation.results if r.gate_id == "G18_LEGEND_CORRESPONDENCE"
        )
        evidence = {e.metric: e for e in result.evidence}
        assert "critical_zones_drawn_without_a_key" in evidence
        assert evidence["critical_zones_drawn_without_a_key"].observed == "0"

    def test_the_gate_passes_on_this_facility(self, drawn) -> None:
        result = next(
            r for r in drawn.validation.results if r.gate_id == "G18_LEGEND_CORRESPONDENCE"
        )
        assert result.status.value in {"PASS", "NOT_APPLICABLE"}
