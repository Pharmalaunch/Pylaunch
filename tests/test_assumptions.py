"""The assumption ledger and the generated configuration reference.

These are the two mechanisms that keep the project honest about what it made up
and what it read.  Both are enforced here rather than by intention.
"""

from __future__ import annotations

from pathlib import Path
from typing import ClassVar

import pytest

from pharma_layout.config.assumptions import (
    as_appendix_rows,
    load_ledger,
    summary,
    unregistered_builtin_values,
)
from pharma_layout.config.controls import is_exposed
from pharma_layout.config.docgen import (
    missing_descriptions,
    render_assumption_markdown,
    render_markdown,
)
from pharma_layout.config.loader import load_config
from pharma_layout.errors import ConfigError

VALID_TAGS = {"ASSUMED", "DERIVED", "CONFIRMED", "CONFLICT"}


class TestLedgerIntegrity:
    def test_ids_are_unique_and_sorted(self) -> None:
        ids = [a.id for a in load_ledger()]
        assert len(ids) == len(set(ids))
        assert ids == sorted(ids)

    def test_every_entry_is_fully_populated(self) -> None:
        for a in load_ledger():
            assert a.tag in VALID_TAGS, a.id
            assert a.spec_ref.strip(), a.id
            assert len(a.rationale) > 40, f"{a.id} rationale is too thin to be useful"
            assert a.key.strip(), a.id

    def test_conflicts_cite_more_than_one_clause(self) -> None:
        """A CONFLICT is by definition two clauses disagreeing."""
        for a in load_ledger():
            if a.tag == "CONFLICT":
                assert "," in a.spec_ref, f"{a.id} claims a conflict but names one clause"

    def test_confirmed_entries_are_not_awaiting_review(self) -> None:
        """A value the spec states outright needs recording, not judgement."""
        for a in load_ledger():
            if a.tag == "CONFIRMED":
                assert a.review_status == "spec_stated", a.id


class TestCoverage:
    def test_no_unregistered_builtin_value(self) -> None:
        """The load-bearing check.

        Any behavioural value that comes from the built-in pack, and is not a
        structural key, must be justified in the ledger. Adding a number to the
        config without explaining where it came from fails here.
        """
        unregistered = unregistered_builtin_values(load_config())
        assert unregistered == (), (
            f"{len(unregistered)} config value(s) have no assumption-ledger entry:\n  "
            + "\n  ".join(unregistered)
        )

    def test_every_ledger_key_still_exists(self) -> None:
        """The reverse direction: a ledger entry for a deleted key is stale."""
        cfg = load_config()
        stale = [a.id for a in load_ledger() if not cfg.has(a.key)]
        assert stale == [], f"ledger entries reference keys that no longer exist: {stale}"

    def test_summary_totals_agree(self) -> None:
        stats = summary()
        assert stats["total"] == len(load_ledger())
        assert sum(stats["by_tag"].values()) == stats["total"]


class TestAppendixRendering:
    def test_rows_are_sorted_by_id(self) -> None:
        rows = as_appendix_rows()
        assert [r[0] for r in rows] == sorted(r[0] for r in rows)

    def test_rows_carry_every_column(self) -> None:
        assert all(len(r) == 6 for r in as_appendix_rows())

    def test_appendix_is_deterministic(self) -> None:
        assert render_assumption_markdown(as_appendix_rows()) == render_assumption_markdown(
            as_appendix_rows()
        )

    def test_the_committed_appendix_is_current(self) -> None:
        """The same guard `docs/CONFIG.md` has, for the file that lacked it.

        `docs/ASSUMPTIONS.md` is generated from the same ledger by the same
        command, and nothing checked it. So it drifted -- about ninety lines
        stale before anyone looked, while the reference beside it was held
        exact by a test. Which of two generated documents stays honest should
        not depend on which one somebody remembered to pin.
        """
        committed = (Path(__file__).parents[1] / "docs" / "ASSUMPTIONS.md").read_text("utf-8")
        assert committed == render_assumption_markdown(as_appendix_rows()), (
            "docs/ASSUMPTIONS.md is stale; regenerate it with\n"
            "  pharmalayout config docs --assumptions --out docs/ASSUMPTIONS.md"
        )


class TestConfigReference:
    def test_every_schema_key_is_documented(self) -> None:
        """The generated reference cannot have holes.

        An undocumented key is invisible in the rendered document, so it would
        be a silent gap rather than an obvious one.
        """
        missing = missing_descriptions()
        assert missing == (), (
            f"{len(missing)} schema key(s) have no `description`:\n  " + "\n  ".join(missing)
        )

    def test_reference_renders_and_covers_the_sections(self) -> None:
        text = render_markdown()
        for section in ("layout", "vocab", "dimensions", "card", "conformance", "limits"):
            assert f"## {section}" in text

    def test_reference_is_deterministic(self) -> None:
        assert render_markdown() == render_markdown()

    def test_the_committed_reference_is_current(self) -> None:
        """`docs/CONFIG.md` says it is generated, so it has to actually be.

        It was not: seven whole sections added after it was last written --
        `schedule`, `legend`, `zone_runs`, `numbering`, `palette`, `dispatch`,
        `change_rooms` -- were missing from it, and it still documented three
        keys that had been deleted. A document that claims to be derived and
        is not is worse than one that admits it was written by hand.
        """
        committed = (Path(__file__).parents[1] / "docs" / "CONFIG.md").read_text("utf-8")
        assert committed == render_markdown(), (
            "docs/CONFIG.md is stale; regenerate it with\n"
            "  pharmalayout config docs > docs/CONFIG.md"
        )

    def test_table_cells_escape_pipes(self) -> None:
        """A description containing a pipe would otherwise break the table."""
        for line in render_markdown().splitlines():
            if line.startswith("| `"):
                assert line.count("|") - line.count("\\|") >= 6


class TestResolvedConflictsAreLocked:
    """Four §-conflicts were decided permanently but still offered as choices.

    `C1`, `C4`, `C6`, `C7` appeared on the settings page as two-option decisions
    with full rationale, but the pipeline never read the value: flipping one
    changed the config digest and left the drawing identical, so a run's record
    could disagree with its sheet. Each is a conflict the tool closed because the
    alternative fails a gate, pixelates, breaks doors, or is not implemented.

    They are now single-valued in the schema -- the discarded reading is a config
    error, not a silent no-op -- off the Decisions tier, and marked `resolved`
    (invalid alternative) or `deferred` (unimplemented) in the ledger.
    """

    _LOCKED: ClassVar[dict[str, tuple[str, str]]] = {
        "conformance.C1_pressure_on_card": ("icon_only", "deferred"),
        "conformance.C4_shutter_render": ("picture_asset", "resolved"),
        "conformance.C6_corridor_role": ("dual", "deferred"),
        "conformance.C7_corridor_count": ("ceil_formula", "resolved"),
    }

    def test_the_discarded_reading_is_a_config_error(self) -> None:
        for key, (phantom, _) in self._LOCKED.items():
            with pytest.raises(ConfigError) as exc:
                load_config(set_overrides=[f"{key}={phantom}"])
            assert exc.value.code == "E-CFG-020", f"{key}={phantom} was not refused"

    def test_the_ledger_marks_them_decided_not_pending(self) -> None:
        by_key = {a.key: a for a in load_ledger()}
        for key, (_, status) in self._LOCKED.items():
            entry = by_key[key]
            assert entry.tag == "CONFLICT", f"{key} was a real conflict"
            assert entry.review_status == status, f"{key} should be {status}"

    def test_they_are_no_longer_offered_as_choices(self) -> None:
        for key in self._LOCKED:
            assert not is_exposed(key), f"{key} is still an editable control"

    def test_the_conflicts_that_stay_open_are_still_offered(self) -> None:
        """The two conformance conflicts that stay open remain on the page."""
        assert is_exposed("conformance.C2_detail_block_ellipsis")
        assert is_exposed("conformance.C8_zone_label_placement")
