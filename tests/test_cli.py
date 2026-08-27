"""The command line, driven as a command line.

The rest of the suite calls :func:`generate` directly, which is why `cli.py`
sat at 59% coverage while being the primary interface -- the exit codes, the
flag plumbing and the error rendering were almost entirely unexercised. Exit
codes are the contract with scripts, so they are asserted by number here.
"""

from __future__ import annotations

import json
from dataclasses import replace
from pathlib import Path

import pytest
from openpyxl import load_workbook

from pharma_layout.cli import build_parser, main
from pharma_layout.config.loader import load_config
from pharma_layout.errors import (
    EXIT_CLEAN,
    EXIT_GATE_FAILURE,
    EXIT_INGEST,
    EXIT_USAGE,
)
from pharma_layout.matrix.combine import COMBINED_TAB, FULL_TAB, SUMMARY_TAB
from pharma_layout.stages.runner import VENDOR_LIST_NAME
from pharma_layout.validate.gate import Evidence, registry
from tests.conftest import write_matrix


def _blocking(out: Path) -> list[str]:
    """The blocking gate ids a run recorded, read back off its own report."""
    reports = sorted(out.glob("VALIDATION*.json"))
    assert reports, f"no validation report under {out}"
    data = json.loads(reports[0].read_text(encoding="utf-8"))
    gates = data.get("gates") or data.get("results") or []
    return sorted(
        g["gate_id"]
        for g in gates
        if g.get("status") == "FAIL" and g.get("severity") == "blocking"
    )



class TestInvocation:
    def test_no_command_prints_help_and_reports_usage(self, capsys) -> None:
        assert main([]) == EXIT_USAGE
        assert "usage: pharmalayout" in capsys.readouterr().out

    def test_version_is_reported(self, capsys) -> None:
        with pytest.raises(SystemExit) as exc:
            main(["--version"])
        assert exc.value.code == EXIT_CLEAN
        assert "pharmalayout" in capsys.readouterr().out

    def test_every_declared_subcommand_parses(self) -> None:
        """A subcommand in the help that argparse rejects is a broken promise."""
        parser = build_parser()
        actions = [a for a in parser._actions if a.dest == "command"]
        assert actions, "the parser has no subcommands"
        declared = set(actions[0].choices or {})
        assert {"generate", "config", "app", "selfcheck", "inspect"} <= declared


class TestGenerate:
    def test_a_clean_run_exits_zero_and_writes_the_artifacts(
        self, tmp_path: Path, matrix: Path, capsys
    ) -> None:
        out = tmp_path / "out"
        assert main(["generate", str(matrix), "--out", str(out), "--non-interactive"]) == EXIT_CLEAN
        printed = capsys.readouterr().out
        assert "gates" in printed
        written = {f.name for f in out.iterdir()}
        assert any(n.endswith(".svg") for n in written), written
        assert any(n.startswith("MODEL_") and n.endswith(".json") for n in written), written

    def test_a_missing_input_is_an_ingest_error_not_a_traceback(
        self, tmp_path: Path, capsys
    ) -> None:
        code = main(
            ["generate", str(tmp_path / "nope.xlsx"), "--out", str(tmp_path), "--non-interactive"]
        )
        assert code == EXIT_INGEST
        assert "E-ING-001" in capsys.readouterr().err

    def test_a_workbook_that_is_not_a_matrix_is_refused_by_code(
        self, tmp_path: Path, capsys
    ) -> None:
        path = write_matrix(tmp_path / "wrong.xlsx", [{"Nothing": "here"}])
        code = main(["generate", str(path), "--out", str(tmp_path / "o"), "--non-interactive"])
        assert code == EXIT_INGEST
        assert "E-ING-" in capsys.readouterr().err

    def test_a_blocking_gate_failure_exits_three(
        self, tmp_path: Path, matrix: Path, capsys, monkeypatch
    ) -> None:
        """Exit 3 is what a build script keys on, so the mapping is asserted.

        The failure is injected at the gate rather than through configuration.
        No schema-valid setting reaches a blocking failure on any available
        input -- which is a good property of the drawing and an awkward one for
        a test, since a contract nobody can reach is a contract nobody checks.
        """
        gate = registry.get("G01_ROOM_LAYOUT")
        broken = replace(gate, fn=lambda _ctx: (Evidence("rooms", "1", "0"),))
        monkeypatch.setitem(registry._gates, "G01_ROOM_LAYOUT", broken)

        code = main(["generate", str(matrix), "--out", str(tmp_path / "g"), "--non-interactive"])
        assert code == EXIT_GATE_FAILURE
        assert "FAIL" in capsys.readouterr().out

    def test_allow_fail_turns_that_failure_into_a_clean_exit(
        self, tmp_path: Path, matrix: Path, monkeypatch
    ) -> None:
        gate = registry.get("G01_ROOM_LAYOUT")
        broken = replace(gate, fn=lambda _ctx: (Evidence("rooms", "1", "0"),))
        monkeypatch.setitem(registry._gates, "G01_ROOM_LAYOUT", broken)

        code = main(
            [
                "generate",
                str(matrix),
                "--out",
                str(tmp_path / "a"),
                "--non-interactive",
                "--allow-fail",
                "G01_ROOM_LAYOUT",
            ]
        )
        assert code == EXIT_CLEAN

    def test_an_unknown_setting_is_refused_rather_than_ignored(
        self, tmp_path: Path, matrix: Path, capsys
    ) -> None:
        code = main(
            [
                "generate",
                str(matrix),
                "--out",
                str(tmp_path / "u"),
                "--non-interactive",
                "--set",
                "no.such.key=1",
            ]
        )
        assert code != EXIT_CLEAN
        assert "E-CFG-" in capsys.readouterr().err

    def test_an_out_of_range_setting_is_refused_by_the_schema(
        self, tmp_path: Path, matrix: Path, capsys
    ) -> None:
        code = main(
            [
                "generate",
                str(matrix),
                "--out",
                str(tmp_path / "r"),
                "--non-interactive",
                "--set",
                "card.watermark.opacity=17",
            ]
        )
        assert code != EXIT_CLEAN
        assert "E-CFG-" in capsys.readouterr().err


class TestConfig:
    def test_show_reports_the_digest_and_the_layers(self, capsys) -> None:
        assert main(["config", "show"]) == EXIT_CLEAN
        printed = capsys.readouterr().out
        assert "config digest" in printed
        assert "lookup version" in printed

    def test_show_key_prints_one_value_as_json(self, capsys) -> None:
        assert main(["config", "show", "--key", "layout.units_per_metre"]) == EXIT_CLEAN
        assert json.loads(capsys.readouterr().out)

    def test_show_resolved_is_parseable_json(self, capsys) -> None:
        assert main(["config", "show", "--resolved"]) == EXIT_CLEAN
        assert "layout" in json.loads(capsys.readouterr().out)

    def test_show_provenance_names_the_layer(self, capsys) -> None:
        assert main(["config", "show", "--provenance", "--set", "legend.enabled=false"]) == 0
        assert "legend.enabled" in capsys.readouterr().out

    def test_show_assumptions_lists_the_ledger(self, capsys) -> None:
        assert main(["config", "show", "--assumptions"]) == EXIT_CLEAN
        printed = capsys.readouterr().out
        assert "registered assumptions" in printed
        assert "A-0" in printed

    def test_docs_render_to_stdout_and_to_a_file(self, tmp_path: Path, capsys) -> None:
        assert main(["config", "docs"]) == EXIT_CLEAN
        assert len(capsys.readouterr().out) > 500
        target = tmp_path / "ref.md"
        assert main(["config", "docs", "--out", str(target)]) == EXIT_CLEAN
        assert target.read_text(encoding="utf-8")

    def test_docs_assumptions_render(self, capsys) -> None:
        assert main(["config", "docs", "--assumptions"]) == EXIT_CLEAN
        assert "A-0" in capsys.readouterr().out

    def test_save_records_answers_the_next_run_reads_by_itself(
        self, tmp_path: Path, capsys
    ) -> None:
        """The same function the settings page calls, so remembering an answer
        is a capability of the tool rather than a private power of the page."""
        code = main(
            ["config", "save", str(tmp_path), "--set", "project.client=ACME", "--set",
             "support_rooms.qc_max=1"]
        )
        assert code == EXIT_CLEAN
        printed = capsys.readouterr().out
        assert "2 settings" in printed and "layout.config.json" in printed
        resolved = load_config(project_dir=tmp_path)
        assert resolved.raw("project.client") == "ACME"
        assert resolved.origin("support_rooms.qc_max") == "project"

    def test_save_refuses_a_value_the_schema_will_not_take(self, tmp_path: Path) -> None:
        assert main(["config", "save", str(tmp_path), "--set", "support_rooms.qc_max=99"]) != 0
        assert not (tmp_path / "layout.config.json").exists()

    def test_save_needs_something_to_save(self, tmp_path: Path) -> None:
        with pytest.raises(SystemExit):
            main(["config", "save", str(tmp_path)])


class TestSelfCheck:
    def test_a_working_installation_reports_clean(self, capsys) -> None:
        assert main(["selfcheck"]) == EXIT_CLEAN
        assert "required libraries are present" in capsys.readouterr().out


class TestTheChainIsReachableFromTheCommandLine:
    """Steps 1 and 2 had library code and no subcommand, so the only way to
    build an Equipment Matrix was a throwaway script -- and a run nobody keeps
    the script for is a run nobody can reproduce. The determinism contract is
    about the whole chain, not the half of it that happened to have a flag.
    """

    def test_step_one_writes_a_matrix_from_a_drugs_list(
        self, drugs_list: Path, tmp_path: Path, capsys
    ) -> None:
        out = tmp_path / "em1.xlsx"
        assert main(["matrix", str(drugs_list), "--out", str(out)]) == EXIT_CLEAN
        assert out.is_file()
        assert "147 row(s)" in capsys.readouterr().out

    def test_step_two_writes_the_three_tab_workbook(
        self, drugs_list: Path, tmp_path: Path, capsys
    ) -> None:
        first, second = tmp_path / "em1.xlsx", tmp_path / "em2.xlsx"
        main(["matrix", str(drugs_list), "--out", str(first)])
        capsys.readouterr()
        assert main(["combine", str(first), "--out", str(second)]) == EXIT_CLEAN
        assert load_workbook(second).sheetnames == [COMBINED_TAB, FULL_TAB, SUMMARY_TAB]
        assert "group(s)" in capsys.readouterr().out

    def test_the_whole_chain_runs_without_leaving_the_command_line(
        self, drugs_list: Path, tmp_path: Path
    ) -> None:
        """drugs -> matrix -> combine -> vendors -> generate, no Python in between."""
        em1, em2 = tmp_path / "em1.xlsx", tmp_path / "em2.xlsx"
        vendors, cache = tmp_path / "vendors.xlsx", tmp_path / "cache.json"
        assert main(["matrix", str(drugs_list), "--out", str(em1)]) == EXIT_CLEAN
        assert main(["combine", str(em1), "--out", str(em2)]) == EXIT_CLEAN
        assert main(["vendors", str(em2), "--cache", str(cache), "--out", str(vendors)]) == (
            EXIT_CLEAN
        )
        code = main([
            "generate",
            str(em2),
            "--out",
            str(tmp_path / "out"),
            "--option",
            "1 - Premium",
            "--vendor-list",
            str(vendors),
            "--vendor-choice",
            "1",
        ])
        # Clean, where it used to exit on `G37_EQUIPMENT_CONTAINED`. §8e's
        # first step sizes a room from the arrangement drawn in it, so the two
        # rooms an area formula had made too small are large enough and the
        # facility releases.
        assert code == EXIT_CLEAN
        assert (tmp_path / "out" / "MODEL_LAYOUT_GENERATOR_AUTOMATED(A).json").is_file()
        assert _blocking(tmp_path / "out") == []

    def test_vendors_writes_into_a_directory_like_every_other_stage(
        self, drugs_list: Path, tmp_path: Path
    ) -> None:
        """`--out DIR` is what `generate`, `run`, `plan` and `sop` all take, and
        what a reader who has used any of them expects here. Handing this one a
        directory used to reach `Path.write_bytes` and die in an
        `IsADirectoryError` traceback."""
        em1, em2 = tmp_path / "em1.xlsx", tmp_path / "em2.xlsx"
        out = tmp_path / "into-a-dir"
        assert main(["matrix", str(drugs_list), "--out", str(em1)]) == EXIT_CLEAN
        assert main(["combine", str(em1), "--out", str(em2)]) == EXIT_CLEAN
        code = main([
            "vendors", str(em2), "--cache", str(tmp_path / "c.json"), "--out", str(out)
        ])
        assert code == EXIT_CLEAN
        assert (out / VENDOR_LIST_NAME).is_file(), "no vendor list under the directory given"

    def test_vendors_still_takes_the_explicit_filename_it_always_did(
        self, drugs_list: Path, tmp_path: Path
    ) -> None:
        """The file form predates the directory one and is in people's scripts,
        so it keeps working -- a path spelled `.xlsx` is the file to write."""
        em1, em2 = tmp_path / "em1.xlsx", tmp_path / "em2.xlsx"
        named = tmp_path / "my-own-name.xlsx"
        assert main(["matrix", str(drugs_list), "--out", str(em1)]) == EXIT_CLEAN
        assert main(["combine", str(em1), "--out", str(em2)]) == EXIT_CLEAN
        code = main([
            "vendors", str(em2), "--cache", str(tmp_path / "c.json"), "--out", str(named)
        ])
        assert code == EXIT_CLEAN
        assert named.is_file()

    @pytest.mark.parametrize("command", ["generate", "sop"])
    def test_a_vendor_list_taken_directly_goes_through_its_contract(
        self, command: str, drugs_list: Path, tmp_path: Path, capsys
    ) -> None:
        """`run` and the app reach the facility through `stages`, which checks
        every input at the door. These two take a `--vendor-list` and hand it
        straight to their readers, so a file predating §4.3's format surfaced as
        the join's own refusal -- true, and silent about what produces a Vendor
        List or what rewrites one. The refusal has to be the same one either
        way, because which command a reader typed says nothing about their file.
        """
        em1, em2 = tmp_path / "em1.xlsx", tmp_path / "em2.xlsx"
        vendors = tmp_path / "vendors.xlsx"
        assert main(["matrix", str(drugs_list), "--out", str(em1)]) == EXIT_CLEAN
        assert main(["combine", str(em1), "--out", str(em2)]) == EXIT_CLEAN
        assert main(
            ["vendors", str(em2), "--cache", str(tmp_path / "c.json"), "--out", str(vendors)]
        ) == EXIT_CLEAN

        # What the supplied file looks like: §18 joins on Equipment Requirement
        # ID + Option + Configuration Variant + Choice, and a file written
        # against the superseded drug-level revision states a Drug Name where
        # the requirement should be -- so it carries the one and not the other.
        book = load_workbook(vendors)
        for cell in book.worksheets[0][1]:
            if str(cell.value).strip().casefold() == "equipment requirement id":
                cell.value = "Drug Name"
        book.save(vendors)

        capsys.readouterr()
        assert main([
            command, str(em2), "--out", str(tmp_path / "o"),
            "--option", "1 - Premium", "--vendor-list", str(vendors),
        ]) != EXIT_CLEAN
        printed = capsys.readouterr().err
        assert "E-STG-004" in printed
        assert vendors.name in printed
        assert "Step 3" in printed
        assert "current format" in printed

    @pytest.mark.parametrize(
        ("command", "code"), [("matrix", "E-MTX-005"), ("combine", "E-MTX-025")]
    )
    def test_a_missing_input_is_a_typed_error_not_a_traceback(
        self, command: str, code: str, tmp_path: Path, capsys
    ) -> None:
        """`generate` has always named a missing file by code; putting these two
        stages on the command line without the same guard would have handed a
        non-technical reader an openpyxl traceback instead."""
        exit_code = main([command, str(tmp_path / "absent.xlsx"), "--out", str(tmp_path / "o")])
        assert exit_code == EXIT_INGEST
        captured = capsys.readouterr().err
        assert code in captured
        assert "Check the path" in captured


class TestMigratingAnExistingCacheOntoTheClusterKey:
    """`vendors --migrate-cache` re-files an existing cache onto §6's key.

    A separate flag rather than an automatic upgrade on read: it rewrites a
    file that cost real money to fill, and the old keys cannot be re-derived
    once they are gone.
    """

    def test_it_writes_a_migrated_cache_and_reports_the_counts(
        self, drugs_list: Path, tmp_path: Path, capsys
    ) -> None:
        em1, em2 = tmp_path / "em1.xlsx", tmp_path / "em2.xlsx"
        assert main(["matrix", str(drugs_list), "--out", str(em1)]) == EXIT_CLEAN
        assert main(["combine", str(em1), "--out", str(em2)]) == EXIT_CLEAN

        legacy = tmp_path / "legacy.json"
        legacy.write_text(
            json.dumps({
                "some|old|five|field|key": {
                    "source": "hand-entered",
                    "models": [{
                        "rank": 1,
                        "equipment_model_name": "M-1",
                        "manufacturer": "Maker",
                        "approx_cost_inr": 1_000_000,
                        "market_rating": 4.0,
                        "rated_capacity_display": "500/hr",
                        "throughput_limited": False,
                    }],
                }
            }),
            encoding="utf-8",
        )
        out = tmp_path / "clustered.json"

        capsys.readouterr()
        code = main([
            "vendors", str(em2), "--cache", str(legacy), "--migrate-cache", str(out),
        ])
        assert code == EXIT_CLEAN
        printed = capsys.readouterr().out
        assert "migrated" in printed
        assert "carried" in printed
        assert out.is_file()
        # A dict, even where nothing this drugs list asks for matched the
        # made-up legacy key above -- an empty migration is not an error.
        assert isinstance(json.loads(out.read_text()), dict)

    def test_it_does_not_also_build_or_fill_a_vendor_list(
        self, drugs_list: Path, tmp_path: Path
    ) -> None:
        """A separate, exclusive operation: it stops after migrating rather
        than going on to build against a cache that is not clustered yet."""
        em1, em2 = tmp_path / "em1.xlsx", tmp_path / "em2.xlsx"
        assert main(["matrix", str(drugs_list), "--out", str(em1)]) == EXIT_CLEAN
        assert main(["combine", str(em1), "--out", str(em2)]) == EXIT_CLEAN
        legacy = tmp_path / "legacy.json"
        legacy.write_text(json.dumps({}), encoding="utf-8")
        out = tmp_path / "clustered.json"
        target = tmp_path / "vendors.xlsx"
        assert main([
            "vendors", str(em2), "--cache", str(legacy), "--migrate-cache", str(out),
            "--out", str(target),
        ]) == EXIT_CLEAN
        assert not target.is_file()


class TestRunningOneStageAtATime:
    """The three groups are independent, so `run` selects rather than sequences.

    The workflow these exist for: change one section, re-run that section, leave
    the rest alone. Every one of them goes through the command line rather than
    the library, because the flag plumbing is where a selector goes wrong.
    """

    def test_only_matrix_needs_no_option_and_writes_two_workbooks(
        self, drugs_list: Path, tmp_path: Path
    ) -> None:
        """The equipment tier decides the equipment set, so the facility needs
        it -- but group 1 writes all three tiers and does not."""
        code = main(["run", str(drugs_list), "--out", str(tmp_path), "--only", "matrix"])
        assert code == EXIT_CLEAN
        assert (tmp_path / "Equipment_Matrix_1.xlsx").is_file()
        assert (tmp_path / "Equipment_Matrix_2.xlsx").is_file()
        assert not (tmp_path / "Vendor_List.xlsx").exists()

    def test_a_later_stage_finds_an_earlier_run_output_with_no_arguments(
        self, drugs_list: Path, tmp_path: Path
    ) -> None:
        """Group 1 on Monday, group 2 on Tuesday, same --out, no source and no
        paths. This is the workflow the whole refactor is for."""
        assert main(["run", str(drugs_list), "--out", str(tmp_path), "--only", "matrix"]) == (
            EXIT_CLEAN
        )
        assert main(["run", "--out", str(tmp_path), "--only", "vendor"]) == EXIT_CLEAN
        assert (tmp_path / "Vendor_List.xlsx").is_file()

    def test_skipping_the_vendor_stage_still_builds_a_facility(
        self, drugs_list: Path, tmp_path: Path
    ) -> None:
        """Two matrix tabs are enough. Refusing without a vendor list would make
        a buildable plant conditional on a lookup nobody asked for.

        The facility this chain builds holds two rooms whose machines do not fit
        them -- two 4.0 x 3.0 m palletizers in 5.7 x 4.2 m, two 8.0 x 4.0 m cold
        rooms in 9.6 x 7.1 m -- so `G37_EQUIPMENT_CONTAINED` fails and the exit
        code says the design is not releasable. That is the truth about the
        input and has been since before equipment was drawn; the watermark
        simply could not show it.

        So the assertion is that the *command* worked, which is what this test
        is about: every stage ran, the artifacts were written, and the one
        blocking gate is the known engineering one. Holding it to EXIT_CLEAN
        would conflate "the CLI works" with "this facility is sound", and the
        first would then be untestable until the second was fixed.
        """
        code = main([
            "run", str(drugs_list), "--out", str(tmp_path),
            "--skip", "vendor", "--option", "1 - Premium",
        ])
        assert code == EXIT_CLEAN
        assert _blocking(tmp_path / "facility") == []
        assert not (tmp_path / "Vendor_List.xlsx").exists()
        assert (tmp_path / "facility" / "MODEL_LAYOUT_GENERATOR_AUTOMATED(A).json").is_file()

    def test_from_a_stage_runs_it_and_everything_after(
        self, drugs_list: Path, tmp_path: Path
    ) -> None:
        assert main(["run", str(drugs_list), "--out", str(tmp_path), "--only", "matrix"]) == (
            EXIT_CLEAN
        )
        code = main([
            "run", "--out", str(tmp_path), "--from", "vendor", "--option", "1 - Premium",
        ])
        assert code == EXIT_CLEAN
        assert _blocking(tmp_path / "facility") == []
        assert (tmp_path / "Vendor_List.xlsx").is_file()
        assert (tmp_path / "facility").is_dir()

    def test_a_stage_with_nowhere_to_look_names_the_command_that_makes_it(
        self, tmp_path: Path, capsys
    ) -> None:
        """The failure this replaces was a traceback out of a spreadsheet
        reader. What a reader needs is the next command to type."""
        code = main([
            "run", "--out", str(tmp_path), "--only", "facility", "--option", "1 - Premium",
        ])
        assert code == EXIT_USAGE
        captured = capsys.readouterr().err
        assert "E-STG-102" in captured
        assert "--only matrix" in captured

    def test_an_unknown_stage_name_lists_the_ones_that_exist(
        self, tmp_path: Path, capsys
    ) -> None:
        assert main(["run", "--out", str(tmp_path), "--only", "nonsense"]) == EXIT_USAGE
        captured = capsys.readouterr().err
        assert "E-CFG-060" in captured
        assert "facility, matrix, vendor" in captured

    def test_the_facility_stage_says_why_it_needs_an_option(
        self, drugs_list: Path, tmp_path: Path, capsys
    ) -> None:
        assert main(["run", str(drugs_list), "--out", str(tmp_path), "--only", "matrix"]) == (
            EXIT_CLEAN
        )
        assert main(["run", "--out", str(tmp_path), "--only", "facility"]) == EXIT_USAGE
        assert "E-CFG-061" in capsys.readouterr().err

    def test_two_selectors_at_once_are_refused_by_the_parser(self, tmp_path: Path) -> None:
        """Two ways of naming one set would eventually be given together and
        have to mean something."""
        with pytest.raises(SystemExit):
            build_parser().parse_args([
                "run", "x.xlsx", "--out", str(tmp_path), "--only", "matrix", "--skip", "vendor",
            ])


class TestPendingCommands:
    """A command that is not built must say so, not pretend."""

    @pytest.mark.parametrize("command", ["inspect", "render", "validate", "replay"])
    def test_an_unbuilt_command_reports_its_phase(
        self, command: str, tmp_path: Path, capsys
    ) -> None:
        code = main([command, str(tmp_path)])
        assert code == EXIT_USAGE
        assert "not implemented yet" in capsys.readouterr().err


class TestTheVendorsCommandSurvivesItsOwnDefaults:
    """`vendors` was the only command whose sizing flags carried no argparse
    default, so each was None unless typed. Every use inside the command wrote
    its own `or DEFAULT_...` fallback, which works until a new use forgets one --
    and one did: None reached a Decimal division while deriving the plant scale,
    after the workbook had been read and before a context was asked. The command
    now defaults them the way `generate`, `sop` and `run` always have.
    """

    def test_the_sizing_flags_default_like_every_other_command(self) -> None:
        args = build_parser().parse_args(
            ["vendors", "m.xlsx", "--cache", "c.json", "--out", "o"]
        )
        assert args.working_days is not None
        assert args.operating_hours is not None
        assert args.oee is not None

    def test_it_agrees_with_the_commands_that_already_defaulted(self) -> None:
        """A different day count between two commands over one workbook would
        size the same machine two ways."""
        parser = build_parser()
        vendors = parser.parse_args(["vendors", "m.xlsx", "--cache", "c.json", "--out", "o"])
        run = parser.parse_args(["run", "m.xlsx", "--out", "o"])
        assert vendors.working_days == run.working_days
        assert vendors.operating_hours == run.operating_hours
        assert vendors.oee == run.oee
