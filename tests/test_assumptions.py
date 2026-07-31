"""The assumption ledger and the generated configuration reference.

These are the two mechanisms that keep the project honest about what it made up
and what it read.  Both are enforced here rather than by intention.
"""

from __future__ import annotations

from pathlib import Path

from pharma_layout.config.assumptions import (
    as_appendix_rows,
    load_ledger,
    summary,
    unregistered_builtin_values,
)
from pharma_layout.config.docgen import missing_descriptions, render_markdown
from pharma_layout.config.loader import load_config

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
