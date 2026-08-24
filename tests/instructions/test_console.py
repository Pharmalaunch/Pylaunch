"""The `pharmalayout instructions` commands, and the wording both front ends share."""

from __future__ import annotations

import datetime as dt
from pathlib import Path

import pytest

from pharma_layout.cli import build_parser, main
from pharma_layout.errors import InstructionError
from pharma_layout.instructions.console import run, store_root
from pharma_layout.instructions.report import report_lines, report_payload, slot_lines
from pharma_layout.instructions.store import InstructionStore

REPO = Path(__file__).resolve().parents[2]
SRC = REPO / "src" / "pharma_layout"
STEP5 = REPO / "docs" / "scripts" / "step-5-facility-generator.docx"
STEP3 = REPO / "docs" / "scripts" / "step-3-vendor-listing.docx"
AT = dt.datetime(2026, 8, 25, 9, 30, tzinfo=dt.UTC)


def parse(*argv: str):
    return build_parser().parse_args(["instructions", *argv])


@pytest.fixture
def store(tmp_path: Path) -> InstructionStore:
    return InstructionStore(tmp_path)


class TestListing:
    def test_it_names_all_six_slots(self, store: InstructionStore) -> None:
        text = "\n".join(slot_lines(store))
        for slot_id in ("step-1", "step-2", "step-3", "step-4", "step-5", "step-6"):
            assert slot_id in text

    def test_an_unbound_slot_says_so_rather_than_going_quiet(
        self, store: InstructionStore
    ) -> None:
        assert "not bound" in "\n".join(slot_lines(store))

    def test_it_says_a_bind_is_local_until_exported(self, store: InstructionStore) -> None:
        """Two places hold a script and they mean different things."""
        assert "local to this" in "\n".join(slot_lines(store))


class TestReporting:
    def test_it_carries_the_self_check_and_the_coverage(self, store: InstructionStore) -> None:
        text = "\n".join(report_lines(store, "step-5", SRC))
        assert "Self-check (§23a)" in text
        assert "Coverage:" in text

    def test_the_new_step_five_reports_as_a_migration(self, store: InstructionStore) -> None:
        report = report_payload(store, "step-5", SRC)
        assert report.consistency.is_clean
        assert len(report.coverage.uncited) > len(report.coverage.covered)
        assert report.coverage.stale

    def test_stale_citations_are_ranked_by_where_they_are(
        self, store: InstructionStore
    ) -> None:
        """Densest file first: the order somebody works through them in."""
        report = report_payload(store, "step-5", SRC)
        counts = [count for _, count in report.stale_by_file]
        assert counts == sorted(counts, reverse=True)

    def test_a_second_revision_is_reported_against_the_first(
        self, store: InstructionStore
    ) -> None:
        store.bind("step-5", STEP5.read_bytes(), filename="a.docx", at=AT)
        store.bind("step-5", STEP3.read_bytes(), filename="b.docx", at=AT)
        report = report_payload(store, "step-5", SRC)
        assert report.difference is not None
        assert report.previous
        assert "removed" in report.difference.summary()

    def test_a_misfiled_document_is_warned_about_in_the_report(
        self, store: InstructionStore
    ) -> None:
        store.bind("step-5", STEP3.read_bytes(), filename="oops.docx", at=AT)
        assert "reads like step-3" in "\n".join(report_lines(store, "step-5", SRC))


class TestTheCommands:
    def test_bind_then_revert_returns_to_the_first(self, store: InstructionStore) -> None:
        first = store.bind("step-5", STEP5.read_bytes(), filename="a.docx", at=AT)
        store.bind("step-5", STEP3.read_bytes(), filename="b.docx", at=AT)
        lines = run(parse("revert", "--slot", "step-5", "--revision", first.revision,
                          "--store", str(store.root)))
        assert first.revision in "\n".join(lines)
        assert store.bound("step-5").revision == first.revision

    def test_bind_warns_when_the_document_belongs_elsewhere(
        self, store: InstructionStore
    ) -> None:
        lines = run(parse("bind", "--slot", "step-5", str(STEP3), "--store", str(store.root)))
        assert any("reads like step-3" in line for line in lines)

    def test_extract_writes_the_markdown(self, tmp_path: Path) -> None:
        out = tmp_path / "x.md"
        run(parse("extract", str(STEP5), str(out)))
        assert out.read_text(encoding="utf-8").startswith("<!--")

    def test_export_refuses_when_nothing_is_bound(self, store: InstructionStore) -> None:
        with pytest.raises(InstructionError) as caught:
            run(parse("export", "--slot", "step-5", "--to", str(REPO),
                      "--store", str(store.root)))
        assert "nothing bound" in str(caught.value)

    def test_export_refuses_a_directory_that_is_not_the_repository(
        self, store: InstructionStore, tmp_path: Path
    ) -> None:
        store.bind("step-5", STEP5.read_bytes(), filename="a.docx", at=AT)
        with pytest.raises(InstructionError) as caught:
            run(parse("export", "--slot", "step-5", "--to", str(tmp_path / "nowhere"),
                      "--store", str(store.root)))
        assert "does not look like this repository" in str(caught.value)

    def test_an_unknown_slot_is_refused_with_the_six_names(
        self, store: InstructionStore
    ) -> None:
        with pytest.raises(KeyError) as caught:
            run(parse("report", "--slot", "step-9", "--store", str(store.root)))
        assert "step-5" in str(caught.value)


class TestTheStoreRoot:
    def test_an_explicit_directory_wins(self, tmp_path: Path) -> None:
        assert store_root(tmp_path) == tmp_path.resolve()

    def test_otherwise_it_is_where_the_page_puts_its_output(self) -> None:
        """So `instructions list` in a terminal sees what a browser bound."""
        assert store_root(None).name == "PharmaLayout"


class TestTheCommandIsWiredIn:
    def test_the_parser_builds_it(self) -> None:
        assert parse("list").instructions_command == "list"

    def test_a_bare_instructions_names_its_subcommands(
        self, capsys: pytest.CaptureFixture[str]
    ) -> None:
        """argparse exits rather than returning, so the exit is what is asserted."""
        with pytest.raises(SystemExit):
            main(["instructions"])
        assert "list, report, bind, revert" in capsys.readouterr().err
