"""Command-line interface.

The CLI owns every byte of human-facing output; the library never prints.  That
split is what lets the same code run under a progress-reporting terminal, in CI
with ``--non-interactive``, and inside another program that wants the model
rather than a console dump.

Exit codes are the contract with scripts: 0 clean, 1 usage, 2 ingest rejection,
3 blocking gate failure, 4 internal invariant, 5 declared limit exceeded.  They
come from the error classes themselves, so a new error type cannot accidentally
exit 0.
"""

from __future__ import annotations

import argparse
import os
import sys
from collections.abc import Callable, Sequence
from decimal import Decimal
from importlib import metadata
from pathlib import Path
from typing import TYPE_CHECKING, Final

from pharma_layout import __version__
from pharma_layout.config.assumptions import as_appendix_rows, load_ledger, summary
from pharma_layout.config.docgen import render_assumption_markdown, render_markdown
from pharma_layout.config.loader import (
    PROJECT_CONFIG_NAME,
    load_config,
    parse_set_override,
    write_project_config,
)
from pharma_layout.config.resolved import ResolvedConfig
from pharma_layout.digest import canonical_json
from pharma_layout.errors import (
    EXIT_CLEAN,
    EXIT_GATE_FAILURE,
    EXIT_USAGE,
    ConfigError,
    IngestError,
    PharmaLayoutError,
)
from pharma_layout.instructions.console import add_instruction_parser
from pharma_layout.matrix.build import build, read_drugs
from pharma_layout.matrix.combine import combine, group_sizes
from pharma_layout.matrix.plantsource import read_plant
from pharma_layout.matrix.release import write_release
from pharma_layout.matrix.tiers import TIERS
from pharma_layout.matrix.workbook import write_matrix
from pharma_layout.model.enums import GateStatus
from pharma_layout.model.vendorjoin import BY_POSITION
from pharma_layout.selfcheck import check, required
from pharma_layout.stages.contracts import assert_vendor_list
from pharma_layout.stages.runner import FACILITY_DIR, ORDER, VENDOR_LIST_NAME, StageId
from pharma_layout.vendor.clusters import cluster_of, clusters_in
from pharma_layout.vendor.filler import (
    SEARCH_MARK,
    TRANSPORTS,
    Transport,
    anthropic_transport,
    claude_cli_transport,
    fill_cache,
    require_key,
)
from pharma_layout.vendor.migrate import migrate
from pharma_layout.vendor.probe import KEY_ENV, probe_api, probe_cli
from pharma_layout.vendor.release import write_vendor_release
from pharma_layout.vendor.vendors import (
    DEFAULT_OEE,
    DEFAULT_OPERATING_HOURS,
    DEFAULT_WORKING_DAYS,
    VendorCache,
    cache_template,
    demands_for,
    missing_contexts,
    scales_for,
)

if TYPE_CHECKING:  # pragma: no cover - imported for annotations only
    from pharma_layout.pipeline import RunResult

__all__ = ["main"]

# `pipeline` is imported inside the commands that run one, not here. It reaches
# pandas, numpy and scipy, and importing it at module load makes every command
# depend on all three -- including `selfcheck`, whose whole job is to report
# that one of them is missing. It could not: it died in the import that was
# meant to be its finding, and handed a non-technical reader the traceback
# this command exists to replace.


def _add_config_flags(parser: argparse.ArgumentParser) -> None:
    """Flags every config-consuming subcommand shares."""
    group = parser.add_argument_group("configuration")
    group.add_argument("--config", type=Path, metavar="PATH", help="explicit config file")
    group.add_argument(
        "--skin", metavar="NAME", help="visual skin: a packaged name or a .json path"
    )
    group.add_argument("--sharing-policy", metavar="NAME", help="room-sharing policy")
    group.add_argument("--conformance", metavar="NAME", help="spec-conflict resolution set")
    group.add_argument(
        "--set",
        dest="set_overrides",
        action="append",
        default=[],
        metavar="KEY=VALUE",
        help="override one dotted key; repeatable",
    )


def _resolve(args: argparse.Namespace, project_dir: Path | None = None) -> ResolvedConfig:
    """The configuration a command line resolves to.

    The bound instruction revision joins the explicit overrides rather than
    being stamped later, so a run started from a terminal records the same
    document a run started from the page does. An explicit
    `--set meta.instruction_revision=` still wins, because a person who types a
    value means it.
    """
    overrides = list(args.set_overrides)
    if not any(o.startswith("meta.instruction_revision") for o in overrides):
        revision = _bound_instruction()
        if revision:
            overrides.append(f'meta.instruction_revision="{revision}"')
    return load_config(
        config_path=args.config,
        project_dir=project_dir,
        skin=args.skin,
        sharing_policy=args.sharing_policy,
        conformance=args.conformance,
        set_overrides=overrides,
    )


def _bound_instruction() -> str:
    """The Step 5 revision this machine has bound, if any.

    Imported inside the call: `instructions.console` reaches for the home
    directory, and a `pharmalayout config show` has no business touching a
    filesystem it was not pointed at.
    """
    from pharma_layout.instructions.console import store_root  # noqa: PLC0415
    from pharma_layout.instructions.store import InstructionStore  # noqa: PLC0415

    return InstructionStore(store_root(None)).stamp("step-5")


def _add_stage_parsers(sub: argparse._SubParsersAction[argparse.ArgumentParser]) -> None:
    """The two stages that had library code but no way to reach it.

    Every other stage of the chain was already a subcommand, so building an
    Equipment Matrix meant writing a throwaway script that imported the package
    -- which is exactly the ad-hoc step the determinism contract exists to
    remove: a script nobody keeps is a run nobody can reproduce.
    """
    matrix = sub.add_parser("matrix", help="Step 1: expand a drugs list into an Equipment Matrix")
    matrix.add_argument("drugs", type=Path, help="the drugs list workbook")
    matrix.add_argument(
        "--out", type=Path, required=True, metavar="FILE", help="write the matrix here"
    )
    matrix.add_argument(
        "--operating-hours",
        type=int,
        default=DEFAULT_OPERATING_HOURS,
        metavar="N",
        help=f"hours worked per day, which sets daily demand (default: {DEFAULT_OPERATING_HOURS})",
    )

    combined = sub.add_parser(
        "combine", help="Step 2: collapse an Equipment Matrix into the three-tab workbook"
    )
    combined.add_argument("matrix", type=Path, help="an Equipment Matrix from `matrix`")
    combined.add_argument(
        "--out", type=Path, required=True, metavar="FILE", help="write the workbook here"
    )
    # Step 2 reads configuration now: §6's normalisation pack decides what Tab 1
    # says about SIP, environmental monitoring, HVAC and pressure where the
    # source's wording was wrong. Without these flags the stage would read the
    # built-in pack and quietly ignore the project's, which is the one an
    # engineer edits when a GMP judgement here needs correcting.
    _add_config_flags(combined)


def _cmd_matrix(args: argparse.Namespace) -> int:
    plan = build(read_drugs(args.drugs), operating_hours=args.operating_hours)
    write_matrix(plan, args.out, operating_hours=args.operating_hours)
    print(
        f"wrote {args.out} -- {len(plan.rows)} row(s) from {len(plan.drugs)} drug(s), "
        f"{len(plan.rows) // len(TIERS)} operation(s) at each of {len(TIERS)} option tier(s)."
    )
    return EXIT_CLEAN


def _cmd_combine(args: argparse.Namespace) -> int:
    result = combine(args.matrix)
    rules = _resolve(args, project_dir=args.matrix.parent).mapping("gmp_normalisation")
    released = write_release(result, args.out, rules=rules)
    sizes = group_sizes(result)
    shared = sum(count for size, count in sizes.items() if size > 1)
    print(
        f"wrote {args.out} -- {result.processed} record(s) collapsed to {result.groups} group(s); "
        f"{result.combined} combined, {result.not_combined} standalone, "
        f"{shared} shared machine(s)."
    )
    # §12's release sentence. Printed from the release rather than composed
    # here, so a run that was refused cannot report it: the text exists only on
    # a `Release`, and there is no `Release` without the gate having passed.
    print(released.text)
    for warning in released.warnings:
        print(f"  {warning.aid} {warning.title}: {warning.detail}")
    return EXIT_CLEAN


def _add_vendor_parser(sub: argparse._SubParsersAction[argparse.ArgumentParser]) -> None:
    """The `vendors` command: build the list, and fill its cache."""
    vendors = sub.add_parser(
        "vendors", help="build the vendor list, and fill its lookup cache"
    )
    vendors.add_argument("matrix", type=Path, help="an Equipment Matrix or a Step 2 workbook")
    vendors.add_argument(
        "--out",
        type=Path,
        metavar="DIR",
        help=f"write {VENDOR_LIST_NAME} into this directory (a path ending .xlsx is the file)",
    )
    vendors.add_argument(
        "--cache", type=Path, required=True, metavar="FILE", help="the vendor lookup cache"
    )
    vendors.add_argument(
        "--fill", action="store_true", help="answer any context the cache does not hold"
    )
    vendors.add_argument(
        "--refresh", action="store_true", help="re-ask every context, replacing cached answers"
    )
    vendors.add_argument(
        "--via",
        choices=TRANSPORTS,
        default="cli",
        help="how to answer a context: 'cli' shells out to Claude Code and needs no "
        "key, 'api' calls the Anthropic API and needs one",
    )
    vendors.add_argument(
        "--model", metavar="NAME", help="model to ask; the route default otherwise"
    )
    vendors.add_argument(
        "--search",
        action="store_true",
        help="let the lookup read the web for a specific model and a source url; "
        "slower, and only the `cli` route can",
    )

    vendors.add_argument(
        "--api-key-env",
        default=KEY_ENV,
        metavar="VAR",
        help="environment variable holding the API key, for --via api; the key is never a flag",
    )
    # Defaulted here, the way `generate`, `sop` and `run` always have been.
    # Left unset these were None, and every use inside the command carried its
    # own `or DEFAULT_...` fallback -- which holds only until a new use forgets
    # one. One did, and None reached a Decimal division while deriving the
    # plant scale: after the workbook was read, before any context was asked.
    vendors.add_argument("--oee", type=Decimal, default=DEFAULT_OEE, metavar="FRACTION")
    vendors.add_argument(
        "--working-days", type=int, default=DEFAULT_WORKING_DAYS, metavar="N"
    )
    vendors.add_argument(
        "--operating-hours", type=int, default=DEFAULT_OPERATING_HOURS, metavar="N"
    )
    migrate_group = vendors.add_argument_group("cache migration")
    migrate_group.add_argument(
        "--migrate-cache",
        type=Path,
        metavar="FILE",
        help="re-file an existing cache onto §6's cluster key and write it here",
    )
    _add_config_flags(vendors)


def _add_plan_parser(sub: argparse._SubParsersAction[argparse.ArgumentParser]) -> None:
    """The `plan` command: Step 6's twelve conceptual planning documents.

    Its own function for the same reason the vendor parser is: `build_parser`
    is a list of commands, and a command that spends thirty lines declaring
    flags buries the eleven around it.
    """
    plan = sub.add_parser(
        "plan",
        help="Step 6: the twelve conceptual and basic-engineering planning documents",
    )
    plan.add_argument("matrix", type=Path, help="an Equipment Matrix or a Step 2 workbook")
    plan.add_argument("--out", type=Path, required=True, metavar="DIR")
    plan.add_argument("--sheet", metavar="NAME")
    plan.add_argument("--option", metavar="VALUE")
    plan.add_argument(
        "--vendor-list",
        type=Path,
        metavar="FILE",
        help="the Vendor List workbook; without it the concept CAPEX carries no equipment cost",
    )
    plan.add_argument("--vendor-choice", metavar="VALUE")
    plan.add_argument(
        "--oee",
        type=Decimal,
        default=DEFAULT_OEE,
        metavar="FRACTION",
        help=f"overall equipment effectiveness, for the capacity basis (default: {DEFAULT_OEE})",
    )
    plan.add_argument(
        "--working-days", type=int, default=DEFAULT_WORKING_DAYS, metavar="N"
    )
    plan.add_argument(
        "--operating-hours", type=int, default=DEFAULT_OPERATING_HOURS, metavar="N"
    )
    plan.add_argument(
        "--no-gates",
        action="store_true",
        help="skip the §22 sweep, whose determinism check rebuilds the whole package",
    )
    _add_config_flags(plan)



def _add_sop_parser(sub: argparse._SubParsersAction[argparse.ArgumentParser]) -> None:
    """The `sop` command: Step 4's options report and multi-volume SOP set."""
    sop = sub.add_parser(
        "sop",
        help="Step 4: the consolidated options report and the SOP set",
    )
    sop.add_argument("matrix", type=Path, help="an Equipment Matrix or a Step 2 workbook")
    sop.add_argument("--out", type=Path, required=True, metavar="DIR")
    sop.add_argument(
        "--vendor-list",
        type=Path,
        metavar="FILE",
        help="the Vendor List; without it no model, rating or cost is stated",
    )
    sop.add_argument(
        "--option",
        metavar="VALUE",
        help="which tier the SOP set is written against; the options report covers all three",
    )
    sop.add_argument("--oee", type=Decimal, default=DEFAULT_OEE, metavar="FRACTION")
    sop.add_argument("--working-days", type=int, default=DEFAULT_WORKING_DAYS, metavar="N")
    sop.add_argument(
        "--operating-hours", type=int, default=DEFAULT_OPERATING_HOURS, metavar="N"
    )
    sop.add_argument(
        "--with-options-report",
        action="store_true",
        help="also write the Consolidated Options Report here; it is normally the "
        "vendor stage's artifact and `run --only vendor` writes it",
    )
    sop.add_argument(
        "--no-gates",
        action="store_true",
        help="skip the sweep, whose determinism check rebuilds the whole set",
    )
    _add_config_flags(sop)


def _add_generate_parser(sub: argparse._SubParsersAction[argparse.ArgumentParser]) -> None:
    """The `generate` command: the facility's four files."""
    generate = sub.add_parser("generate", help="produce the layout package")
    generate.add_argument("matrix", type=Path)
    generate.add_argument("--out", type=Path, required=True, metavar="DIR")
    generate.add_argument("--sheet", metavar="NAME")
    generate.add_argument("--option", metavar="VALUE")
    generate.add_argument(
        "--vendor-list",
        type=Path,
        metavar="FILE",
        help="the Vendor List workbook, where Step 3 has produced one",
    )
    generate.add_argument(
        "--vendor-choice",
        metavar="VALUE",
        help="which ranked vendor choice to read from the vendor list (default 1)",
    )
    generate.add_argument("--decisions", type=Path, metavar="FILE", help="replay recorded answers")
    generate.add_argument(
        "--non-interactive",
        action="store_true",
        help="never prompt; an unresolved choice becomes an error naming the config key",
    )
    generate.add_argument(
        "--strict",
        action="store_true",
        help="write only machine artifacts if any blocking gate fails",
    )
    generate.add_argument(
        "--allow-fail",
        action="append",
        default=[],
        metavar="GATE_ID",
        help="downgrade a gate to advisory; the downgrade is recorded in Appendix A",
    )
    _add_config_flags(generate)


def _add_run_parser(sub: argparse._SubParsersAction[argparse.ArgumentParser]) -> None:
    """The `run` command: every stage, from whichever one the input needs.

    The six commands were always meant to be run in sequence, and a sequence
    typed by hand is a sequence somebody eventually types wrong -- a stale
    Vendor List against a fresh matrix produces a package that is internally
    consistent and wrong. This runs them from one definition.
    """
    run = sub.add_parser(
        "run",
        help="the whole chain: drugs list or matrix in, the finished set out",
    )
    run.add_argument("source", type=Path, nargs="?", help="a drugs list, an Equipment Matrix, "
                     "or a Step 2 workbook; which one is read from the file. Optional when the "
                     "selected stages can resolve their inputs from --out")
    run.add_argument("--out", type=Path, required=True, metavar="DIR")
    run.add_argument(
        "--option",
        metavar="VALUE",
        help="the equipment tier every document is written against; required unless the "
        "selected stages stop short of the facility",
    )

    # Selecting stages: the three groups are independent, so a run is a set of
    # them. Mutually exclusive because two ways of naming the same set would
    # eventually be given at once and have to mean something.
    choosing = run.add_mutually_exclusive_group()
    choosing.add_argument(
        "--only",
        metavar="STAGES",
        help=f"run only these, comma-separated: {', '.join(s.value for s in StageId)}",
    )
    choosing.add_argument(
        "--from",
        dest="from_stage",
        metavar="STAGE",
        choices=[s.value for s in StageId],
        help="run this stage and every one after it, resolving earlier inputs from --out",
    )
    choosing.add_argument(
        "--skip",
        metavar="STAGES",
        help="run every stage except these, comma-separated",
    )
    run.add_argument("--vendor-choice", default="1", metavar="VALUE")
    run.add_argument(
        "--cache",
        type=Path,
        metavar="FILE",
        help="the vendor lookup cache (default: vendor_cache.json under --out)",
    )
    run.add_argument(
        "--fill",
        action="store_true",
        help="answer any context the cache does not hold; without it the run is offline",
    )
    run.add_argument(
        "--refresh",
        action="store_true",
        help="re-ask every context, replacing cached answers and every figure downstream",
    )
    run.add_argument("--via", choices=TRANSPORTS, default="cli", help="how to answer a context")
    run.add_argument("--model", metavar="NAME")
    run.add_argument(
        "--search",
        action="store_true",
        help="let the lookup read the web for a specific model and a source url; "
        "slower, and only the `cli` route can",
    )

    run.add_argument("--api-key-env", default=KEY_ENV, metavar="VAR")
    run.add_argument("--oee", type=Decimal, default=DEFAULT_OEE, metavar="FRACTION")
    run.add_argument("--working-days", type=int, default=DEFAULT_WORKING_DAYS, metavar="N")
    run.add_argument(
        "--operating-hours", type=int, default=DEFAULT_OPERATING_HOURS, metavar="N"
    )
    run.add_argument(
        "--no-options-report",
        action="store_true",
        help="skip the Consolidated Options Report, which the vendor stage writes",
    )
    run.add_argument("--no-gates", action="store_true", help="skip every gate sweep")
    _add_config_flags(run)


def build_parser() -> argparse.ArgumentParser:
    parser = argparse.ArgumentParser(
        prog="pharmalayout",
        description="Deterministic conceptual pharmaceutical facility layout generator.",
    )
    parser.add_argument("--version", action="version", version=f"pharmalayout {__version__}")
    sub = parser.add_subparsers(dest="command", metavar="COMMAND")

    inspect = sub.add_parser(
        "inspect",
        help="report what would be read from an Equipment Matrix; writes nothing",
    )
    inspect.add_argument("matrix", type=Path)
    inspect.add_argument(
        "--sheet", metavar="NAME", help="worksheet to read, if auto-detection is wrong"
    )
    inspect.add_argument("--option", metavar="VALUE", help="which equipment option to use")
    _add_config_flags(inspect)

    _add_stage_parsers(sub)
    _add_vendor_parser(sub)

    _add_generate_parser(sub)
    _add_plan_parser(sub)
    _add_sop_parser(sub)
    _add_run_parser(sub)

    for name, help_text in (
        ("render", "re-render from a saved model and geometry, without re-reading the input"),
        ("validate", "re-run the quality gates against a saved model and geometry"),
        ("replay", "re-run the whole pipeline from a recorded decisions file"),
    ):
        cmd = sub.add_parser(name, help=help_text)
        cmd.add_argument("directory", type=Path, metavar="DIR")
        _add_config_flags(cmd)

    selfcheck = sub.add_parser(
        "selfcheck",
        help="report whether every required library is present and importable",
    )
    selfcheck.add_argument(
        "--verify-lookup",
        action="store_true",
        help="ask Claude Code whether it is signed in; costs one small round trip",
    )

    app = sub.add_parser("app", help="open the local page, for running without a terminal")
    app.add_argument(
        "--out",
        type=Path,
        default=Path("pharmalayout-output"),
        metavar="DIR",
        help="where drawings are saved (default: ./pharmalayout-output)",
    )
    app.add_argument(
        "--port", type=int, default=0, metavar="N", help="fixed port; 0 asks for a free one"
    )
    app.add_argument("--no-browser", action="store_true", help="do not open a browser window")

    explain = sub.add_parser("explain", help="print the full derivation chain for one room")
    explain.add_argument("directory", type=Path, metavar="DIR")
    explain.add_argument("room_id", metavar="ROOM_ID")

    add_instruction_parser(sub)

    config = sub.add_parser("config", help="inspect the configuration")
    config_sub = config.add_subparsers(dest="config_command", metavar="SUBCOMMAND")

    show = config_sub.add_parser("show", help="print the merged configuration")
    show.add_argument("--resolved", action="store_true", help="print the whole merged tree")
    show.add_argument("--provenance", action="store_true", help="print which layer set each key")
    show.add_argument("--assumptions", action="store_true", help="print the assumption ledger")
    show.add_argument("--digest", action="store_true", help="print the content digest")
    show.add_argument("--key", metavar="PATH", help="print one dotted key")
    _add_config_flags(show)

    save = config_sub.add_parser(
        "save", help=f"record settings in a {PROJECT_CONFIG_NAME} beside a workbook"
    )
    save.add_argument(
        "directory",
        type=Path,
        metavar="DIR",
        help=f"where the {PROJECT_CONFIG_NAME} goes: the input workbook's own folder",
    )
    save.add_argument(
        "--set",
        dest="set_overrides",
        action="append",
        default=[],
        required=True,
        metavar="KEY=VALUE",
        help="the setting to record; repeatable",
    )

    docs = config_sub.add_parser("docs", help="generate the configuration reference")
    docs.add_argument("--out", type=Path, metavar="PATH", help="write here instead of stdout")
    docs.add_argument(
        "--assumptions", action="store_true", help="render the assumption ledger instead"
    )

    return parser


def _cmd_selfcheck(args: argparse.Namespace) -> int:
    """Say whether this installation can run, one library at a time.

    Here rather than in :mod:`~pharma_layout.selfcheck` because the library
    never prints -- the module answers the question and this says the answer
    out loud, which is the same split every other command follows.

    The launchers call it to decide whether there is anything to install. They
    used to decide by importing the package, which is a version string and
    nothing else: it succeeds on an environment where pandas never finished
    downloading, and the failure then surfaces minutes later as a traceback in
    front of somebody who was told everything was ready.
    """
    try:
        expected = required()
    except metadata.PackageNotFoundError:
        print("    PharmaLayout itself is not installed in this environment.")
        return EXIT_USAGE

    missing = list(check())
    if missing:
        print(f"    {len(missing)} of {len(expected)} required libraries are missing or broken:")
        for item in missing:
            print(f"      - {item.distribution} ({item.reason})")
        print("    Delete the .venv folder beside the launcher and run it again.")
        return EXIT_USAGE

    print(f"    All {len(expected)} required libraries are present.")
    _report_routes(verify=args.verify_lookup)
    return EXIT_CLEAN


def _report_routes(*, verify: bool) -> None:
    """What the vendor lookup could use, if it were asked to fill a cache.

    Reported here rather than only when a fill fails, because the two failures
    have two different remedies and finding that out on the ninety-fourth
    context has already wasted the afternoon. Advisory throughout: every stage
    but the fill runs offline, so a machine with neither route still generates
    the whole package from a cache somebody else filled.
    """
    print("\n    Vendor lookup routes (only `--fill` uses these):")
    for status in (probe_cli(verify=verify), probe_api(key_env=KEY_ENV)):
        mark = "ready" if status.usable else status.availability.value
        print(f"      {status.route:<4} {mark:<8} {status.detail}")
        if status.remedy:
            print(f"               {status.remedy}")
    if not verify:
        print("      (pass --verify-lookup to ask Claude Code whether it is signed in)")


def _cmd_config_show(args: argparse.Namespace) -> int:
    cfg = _resolve(args)
    nothing_requested = not any(
        (args.resolved, args.provenance, args.assumptions, args.digest, args.key)
    )

    if args.key:
        print(canonical_json(cfg.raw(args.key), indent=2))
        return EXIT_CLEAN

    if nothing_requested or args.digest:
        print(f"lookup version : {cfg.text('meta.lookup_version')}")
        print(f"spec version   : {cfg.text('meta.spec_version')}")
        revision = cfg.text("meta.instruction_revision")
        print(f"instruction    : {revision or 'the extraction committed with this build'}")
        print(f"config digest  : {cfg.digest()}")
        print("layers         :")
        for layer in cfg.layers:
            print(f"  {layer.name:<20} {layer.source}")

    if args.resolved:
        print(canonical_json(cfg.data, indent=2))

    if args.provenance:
        non_builtin = [(p, s) for p, s in sorted(cfg.provenance.items()) if s != "builtin"]
        print(f"\n{len(cfg.provenance)} keys resolved; {len(non_builtin)} overridden:")
        width = max((len(p) for p, _ in non_builtin), default=0)
        for path, source in non_builtin:
            print(f"  {path.ljust(width)}  <- {source}")
        if not non_builtin:
            print("  (every value comes from the built-in pack)")

    if args.assumptions:
        ledger = load_ledger()
        stats = summary(ledger)
        print(f"\n{stats['total']} registered assumptions: ", end="")
        print(", ".join(f"{n} {tag}" for tag, n in stats["by_tag"].items()))
        pending = [a for a in ledger if a.review_status == "pending_reviewer"]
        print(f"{len(pending)} awaiting reviewer sign-off\n")
        for a in ledger:
            print(f"  {a.id}  {a.tag:<9} §{a.spec_ref:<14} {a.key}")

    return EXIT_CLEAN


def _cmd_config_docs(args: argparse.Namespace) -> int:
    text = render_assumption_markdown(as_appendix_rows()) if args.assumptions else render_markdown()
    if args.out:
        args.out.parent.mkdir(parents=True, exist_ok=True)
        args.out.write_text(text, encoding="utf-8")
        print(f"wrote {args.out} ({len(text.splitlines())} lines)")
    else:
        print(text, end="")
    return EXIT_CLEAN


# Subcommands whose stage is still under construction, and the phase that
# implements each. Reporting the phase is deliberate: a command that silently
# does nothing is worse than one that says when it will work.
_PENDING: dict[str, str] = {
    "inspect": "P1 - ingest",
    "render": "P4 - render",
    "validate": "P5 - gates",
    "replay": "P1 through P6",
    "explain": "P2 - derive",
}


def _assert_vendor_list_if_given(args: argparse.Namespace) -> None:
    """The Vendor List contract, on the two commands that take one directly.

    ``run`` and the local app reach the facility through
    :mod:`pharma_layout.stages`, which puts every input through its contract
    first. ``generate`` and ``sop`` take a ``--vendor-list`` and go straight to
    their readers, so a file the contract would have named and explained
    instead surfaced as the join's own refusal -- accurate, and silent about
    what produces a Vendor List or what rewrites one. Pointing ``generate`` at
    the Vendor List this repository shipped before §4.3 dropped the drug from a
    row printed ``E-JOIN-012 ... carries no 'Sequence Number' column`` and left
    the reader to work out the rest; through ``run`` the same file is refused
    naming Step 3 and the command that regenerates it.

    The matrix is deliberately not passed. What this adds is the column check,
    which is what the legacy file fails and which needs no second workbook;
    ``generate`` also accepts a flat single-sheet matrix that
    :func:`assert_em2` would refuse, so asking for the join here would refuse a
    pair the command legitimately runs on.
    """
    vendor_list: Path | None = getattr(args, "vendor_list", None)
    if vendor_list is not None:
        assert_vendor_list(vendor_list)


def _cmd_generate(args: argparse.Namespace) -> int:
    """Run the pipeline and print a run summary.

    Artifacts are reported even on failure: a reviewer investigating a failed
    gate should not have to re-run with a different flag to see the drawing
    that failed.
    """
    # Deferred deliberately; see the note beside the import block.
    from pharma_layout.pipeline import RunContext, generate  # noqa: PLC0415

    matrix: Path = args.matrix
    if not matrix.is_file():
        raise IngestError(
            "E-ING-001",
            f"No such input file: {matrix}",
            remediation="Check the path to the Equipment Matrix workbook.",
            context={"path": str(matrix)},
        )

    _assert_vendor_list_if_given(args)
    cfg = _resolve(args, project_dir=matrix.parent)
    ctx = RunContext.build(
        cfg,
        args.out,
        sheet=args.sheet,
        option=args.option,
        vendor_choice=getattr(args, "vendor_choice", None),
        vendor_list=getattr(args, "vendor_list", None),
        strict=args.strict,
        allow_fail=args.allow_fail,
    )

    result = generate(matrix, ctx)
    _print_run_summary(result, cfg)

    blocking = result.validation.blocking
    if blocking:
        failed = ", ".join(r.gate_id for r in blocking)
        print(
            f"\n{len(blocking)} blocking gate(s) failed: {failed}",
            file=sys.stderr,
        )
        return EXIT_GATE_FAILURE
    return EXIT_CLEAN


def run_summary(result: RunResult, cfg: ResolvedConfig) -> list[str]:
    """The run report, as lines.

    Returned rather than printed so the same text reaches a terminal and the
    local app without either growing its own version of it. A second summary
    would be a second answer about what the run did.
    """
    model = result.model
    validation = result.validation
    counts = model.counts

    lines = [
        f"lookup version : {cfg.text('meta.lookup_version')}  ({cfg.digest()})",
        f"input digest   : {model.input_digest}",
        f"model digest   : {model.content_digest()}",
        # §25b asks for D, R and the sheet count to be reported per run "so
        # scalability is a verified fact per run rather than an assumed property
        # of the script". The sharing policy is named beside them because it is
        # what decides whether R moves with D at all.
        f"scale          : {len(model.drugs)} product(s), {counts.source_rows} row(s) -> "
        f"{counts.rooms} room(s), {counts.buildings} building(s), {counts.sheets} sheet(s)",
        f"sharing policy : {cfg.text('sharing.policy_id')}",
        "",
    ]
    for r in validation.results:
        lines.append(f"  {r.render()}")
        if r.status is GateStatus.FAIL:
            lines.extend(f"        {e.render()}" for e in r.evidence if not e.holds)
    tally = ", ".join(f"{n} {k}" for k, n in validation.counts().items() if n)
    lines.append("")
    lines.append(f"gates          : {tally}")
    lines.append("artifacts      :")
    lines.extend(f"  {path}" for path in result.artifacts)
    if model.open_items:
        lines.append("")
        lines.append("open items:")
        lines.extend(f"  [{note.tag.value}] {note.text}" for note in model.open_items)
    return lines


def _print_run_summary(result: RunResult, cfg: ResolvedConfig) -> None:
    for line in run_summary(result, cfg):
        print(line)


def _cmd_config_save(args: argparse.Namespace) -> int:
    """Record settings as the project layer beside a workbook.

    The same function the settings page calls, exposed here so that remembering
    an answer is a capability of the tool rather than a private power of the
    page -- and so a site can pre-fill its client and site names for a folder
    without opening a browser at all.
    """
    overrides = dict(parse_set_override(expr) for expr in args.set_overrides)
    path = write_project_config(args.directory, overrides)
    print(f"Recorded {len(overrides)} setting{'' if len(overrides) == 1 else 's'} in {path}")
    for key in sorted(overrides):
        print(f"  {key} = {canonical_json(overrides[key])}")
    print("Runs reading a workbook in that folder now start from these values.")
    return EXIT_CLEAN


def _cmd_config(args: argparse.Namespace, parser: argparse.ArgumentParser) -> int:
    handlers = {"show": _cmd_config_show, "docs": _cmd_config_docs, "save": _cmd_config_save}
    handler = handlers.get(args.config_command)
    if handler is None:
        parser.error("`config` needs a subcommand: show, docs, save")
    return handler(args)


def _cmd_app(args: argparse.Namespace) -> int:
    # Imported here rather than at module scope: `app` pulls in the HTTP server
    # and the browser launcher, and neither belongs in the import graph of a
    # `pharmalayout generate` running in CI.
    from pharma_layout.app import serve  # noqa: PLC0415

    serve(args.out.resolve(), port=args.port, open_browser=not args.no_browser)
    return EXIT_CLEAN


#: How many per-row flags the vendor command prints before summarising. A
#: hundred identical 'no cached model' lines bury the one that differs.
_FLAGS_SHOWN = 10
#: The model the API route asks when none is named. The CLI route names none by
#: default and lets Claude Code resolve its own alias, so this is the API's
#: business only.
_DEFAULT_MODEL = "claude-sonnet-5"


def _transport(args: argparse.Namespace) -> tuple[Transport, str]:
    """The route this run answers contexts over, and what to stamp it with.

    Both commands that can fill a cache choose the same way, so they choose in
    one place: a second copy would be a second default, and the stamp a
    reviewer reads to tell a model estimate from a quote would depend on which
    command happened to write the entry.
    """
    if args.via == "api":
        named = args.model or _DEFAULT_MODEL
        key = require_key(os.environ.get(args.api_key_env), args.api_key_env)
        # The API route has no browsing tool to enable, so `--search` is not
        # silently honoured there: it says so rather than appearing to work.
        return anthropic_transport(named, key), named
    search = bool(getattr(args, "search", False))
    parts = [p for p in (args.model, SEARCH_MARK if search else "") if p]
    return (
        claude_cli_transport(args.model, search=search),
        f"claude-code-cli{f' ({", ".join(parts)})' if parts else ''}",
    )


def _vendor_list_path(out: Path) -> Path:
    """Where ``vendors --out`` writes, given either a directory or a filename.

    Every other stage takes a directory, so this one taking a file had two ways
    to punish a reader who had used `generate` first: a directory that existed
    reached ``Path.write_bytes`` and raised ``IsADirectoryError`` at them, and
    one that did not exist was quietly written as a suffixless file with the
    directory's name -- output that looks like nothing and opens in nothing.

    A path spelled ``.xlsx`` is still the file to write. That form predates the
    directory one and is in people's scripts, and the two cannot be confused:
    a directory is not named for the workbook it holds.
    """
    if out.suffix.lower() == ".xlsx":
        return out
    return out / VENDOR_LIST_NAME


def _cmd_vendors(args: argparse.Namespace) -> int:
    """Build the vendor list, and fill its cache where asked.

    Filling and building are one command because they answer one question --
    "what machines does this facility buy" -- but they stay two operations: a
    build never fills, so a run that forgets `--fill` reports the gap rather
    than quietly reaching for the network.

    ``--migrate-cache`` is a third, exclusive operation: it re-files
    ``--cache`` onto §6's cluster key and stops, rather than also trying to
    build or fill against a cache that is not clustered yet.
    """
    if args.migrate_cache:
        migrated = migrate(args.cache, args.matrix, args.migrate_cache)
        print(
            f"migrated -- {migrated.carried} cluster(s) carried, {migrated.models} model(s), "
            f"{len(migrated.stranded)} stranded, {len(migrated.unreachable)} unreachable."
        )
        return EXIT_CLEAN

    source = read_plant(args.matrix)
    clusters = [cluster_of(members[0]) for members in clusters_in(source).values()]
    print(f"{len(clusters)} distinct research cluster(s) across {len(source.requirements)} "
          "requirement(s).")

    if args.fill or args.refresh:
        transport, named = _transport(args)
        print(f"answering {len(clusters)} cluster(s) via {args.via}...")
        report = fill_cache(
            clusters,
            args.cache,
            transport,
            model_name=named,
            scales=scales_for(source, working_days=args.working_days),
            demands=demands_for(source, working_days=args.working_days),
            refresh=args.refresh,
        )
        print(
            f"cache: {report.reused} reused, {report.asked} asked, {report.filled} filled, "
            f"{len(report.failed)} failed."
        )
        for cluster_key, problem in report.failed:
            print(f"  unanswered  {cluster_key}\n              {problem}", file=sys.stderr)
    elif not args.cache.is_file():
        args.cache.with_suffix(".template.json").write_text(
            cache_template(clusters), encoding="utf-8"
        )
        print(
            f"no cache at {args.cache}; wrote a fillable template beside it. "
            f"Re-run with --fill to answer every cluster."
        )

    cache = VendorCache.load(args.cache)
    outstanding = missing_contexts(source, cache)
    if outstanding:
        print(f"{len(outstanding)} cluster(s) unanswered; their rows will be flagged.")

    if args.out:
        target = _vendor_list_path(args.out)
        target.parent.mkdir(parents=True, exist_ok=True)
        released = write_vendor_release(
            args.matrix,
            cache,
            target,
            config=_resolve(args, project_dir=args.matrix.parent),
        )
        print(f"wrote {target} -- {len(released.rows)} row(s).")
        # §19's status, carried out of the release rather than composed here: it
        # is a consequence of §16's twenty-five, and there is no `VendorRelease`
        # without them having run.
        print(released.text)
        for found in released.assertions:
            if not found.passed:
                print(f"  {found.aid} {found.title}: {found.detail}", file=sys.stderr)
    return EXIT_CLEAN


def _cmd_plan(args: argparse.Namespace) -> int:
    """Build the twelve planning documents, and report the §22 sweep.

    The facility is rebuilt from the same workbooks Step 5 read rather than
    parsed back out of the registers it wrote. The two are the same facility --
    the registers are a projection of the model, and the determinism suite
    proves the projection is stable -- and a round trip through a spreadsheet
    would add a lossy step and a second place the two could drift.
    """
    # Deferred deliberately; see the note beside the import block.
    from pharma_layout.pipeline import RunContext, generate  # noqa: PLC0415
    from pharma_layout.plan.model import RunParameters  # noqa: PLC0415
    from pharma_layout.plan.orchestrator import build_package, build_plan  # noqa: PLC0415

    matrix: Path = args.matrix
    if not matrix.is_file():
        raise IngestError(
            "E-ING-001",
            f"No such input file: {matrix}",
            remediation="Check the path to the Equipment Matrix workbook.",
            context={"path": str(matrix)},
        )

    cfg = _resolve(args, project_dir=matrix.parent)
    # The Step-5 package lands in its own folder beneath the output directory.
    # It is genuinely produced -- the twelve documents are built from the model
    # it was written from -- but it is the *input* set, and a reader opening a
    # planning package should find twelve documents there, not sixteen.
    facility_dir = args.out / FACILITY_DIR
    ctx = RunContext.build(
        cfg,
        facility_dir,
        sheet=args.sheet,
        option=args.option,
        vendor_choice=args.vendor_choice,
        vendor_list=args.vendor_list,
    )
    facility = generate(matrix, ctx).model

    plan = build_plan(
        facility,
        cfg,
        ctx.formatter,
        ctx.scale,
        RunParameters(
            option=args.option,
            vendor_choice=args.vendor_choice,
            oee=args.oee,
            working_days=args.working_days,
            operating_hours=args.operating_hours,
        ),
    )
    package = build_package(plan, args.out, gate=not args.no_gates)

    print(f"{len(package.artifacts)} planning document(s) in {args.out}:")
    for path in package.artifacts:
        print(f"  {path.name}")
    print(f"\nthe Step 5 package they were built from is in {facility_dir}")
    print(f"assumptions & gaps : {len(plan.notes)} entr(y/ies) across the package")

    if not package.validation.results:
        print("quality gates      : not run (--no-gates)")
        return EXIT_CLEAN

    print("")
    for result in package.validation.results:
        print(f"  {result.render()}")
        if result.status is GateStatus.FAIL:
            for item in result.evidence:
                if not item.holds:
                    print(f"        {item.render()}")
    tally = ", ".join(f"{n} {k}" for k, n in package.validation.counts().items() if n)
    print(f"\nquality gates      : {tally}")

    if package.validation.blocking:
        failed = ", ".join(r.gate_id for r in package.validation.blocking)
        print(f"\n{len(package.validation.blocking)} blocking gate(s) failed: {failed}",
              file=sys.stderr)
        return EXIT_GATE_FAILURE
    return EXIT_CLEAN


def _cmd_sop(args: argparse.Namespace) -> int:
    """Build the SOP set and the options report, and report the sweep."""
    from pharma_layout.sop.orchestrator import build_sop_package  # noqa: PLC0415

    matrix: Path = args.matrix
    if not matrix.is_file():
        raise IngestError(
            "E-ING-001",
            f"No such input file: {matrix}",
            remediation="Check the path to the Equipment Matrix workbook.",
            context={"path": str(matrix)},
        )

    _assert_vendor_list_if_given(args)
    cfg = _resolve(args, project_dir=matrix.parent)
    package = build_sop_package(
        matrix,
        cfg,
        args.out,
        vendor_list=args.vendor_list,
        option=args.option,
        working_days=args.working_days,
        operating_hours=args.operating_hours,
        oee=args.oee,
        with_options_report=args.with_options_report,
        gate=not args.no_gates,
    )

    print(f"{len(package.artifacts)} file(s) in {args.out}, on option {package.option}:")
    for path in package.artifacts:
        print(f"  {path.name}")

    checks = package.reconciliation
    failed = [c for c in checks.checks if not c.passed and c.result != "Not testable"]
    print(
        f"\nsource data     : {len(checks.checks) - len(failed)} of {len(checks.checks)} "
        f"check(s) passed, {len(checks.open_items)} open item(s) "
        f"({len(checks.blocking)} blocking)"
    )
    for item in checks.open_items:
        print(f"  [{item.severity}] {item.finding}", file=sys.stderr)
    if not checks.may_be_effective:
        print(
            "  the manual states that it may NOT be made effective until these are closed",
            file=sys.stderr,
        )

    if not package.validation.results:
        print("quality gates   : not run (--no-gates)")
        return EXIT_CLEAN

    print("")
    for result in package.validation.results:
        print(f"  {result.render()}")
        if result.status is GateStatus.FAIL:
            for evidence in result.evidence:
                if not evidence.holds:
                    print(f"        {evidence.render()}")
    tally = ", ".join(f"{n} {k}" for k, n in package.validation.counts().items() if n)
    print(f"\nquality gates   : {tally}")

    if package.validation.blocking:
        names = ", ".join(r.gate_id for r in package.validation.blocking)
        print(f"\n{len(package.validation.blocking)} blocking gate(s) failed: {names}",
              file=sys.stderr)
        return EXIT_GATE_FAILURE
    return EXIT_CLEAN


def _selection(args: argparse.Namespace) -> frozenset[StageId] | None:
    """Which of the three groups this invocation asked for, or None for all six.

    ``None`` and "all three" are deliberately different answers. A bare `run` is
    the whole chain including the planning and SOP sets; naming every group
    explicitly is the three groups and nothing after them, which is what
    somebody rebuilding the inputs without regenerating twenty documents means.
    """
    if args.only:
        return frozenset(_stages(args.only, "--only"))
    if args.skip:
        return frozenset(StageId) - frozenset(_stages(args.skip, "--skip"))
    if args.from_stage:
        start = ORDER.index(StageId(args.from_stage))
        return frozenset(ORDER[start:])
    return None


def _stages(text: str, flag: str) -> list[StageId]:
    known = {stage.value: stage for stage in StageId}
    chosen: list[StageId] = []
    for raw in text.split(","):
        name = raw.strip().casefold()
        if not name:
            continue
        if name not in known:
            raise ConfigError(
                "E-CFG-060",
                f"{flag} does not know the stage {raw.strip()!r}.",
                remediation=f"Choose from {', '.join(sorted(known))}.",
                context={"given": text, "known": ", ".join(sorted(known))},
            )
        chosen.append(known[name])
    return chosen


def _cmd_run_subset(args: argparse.Namespace, selected: frozenset[StageId]) -> int:
    """Run only the groups asked for, resolving each one's inputs from disk."""
    from pharma_layout.stages.runner import StageRequest, run_selected  # noqa: PLC0415

    source: Path | None = args.source
    if StageId.FACILITY in selected and not args.option:
        raise ConfigError(
            "E-CFG-061",
            "The facility stage needs --option: the equipment tier decides the "
            "equipment set and therefore every coordinate on the drawing.",
            remediation="Pass --option, or select stages that stop short of the facility.",
            context={"selected": ", ".join(sorted(s.value for s in selected))},
        )
    cfg = _resolve(args, project_dir=source.parent if source else args.out)
    transport, named = _transport(args) if args.fill or args.refresh else (None, "unfilled")

    print(f"running {', '.join(s.value for s in ORDER if s in selected) or 'nothing'}.")

    outcome = run_selected(
        selected,
        StageRequest(
            source=source,
            cache=args.cache,
            option=args.option,
            vendor_choice=args.vendor_choice,
            transport=transport,
            transport_name=named,
            refresh=args.refresh,
            with_options_report=not args.no_options_report,
            oee=args.oee,
            working_days=args.working_days,
            operating_hours=args.operating_hours,
        ),
        args.out,
        cfg,
        on_stage=lambda stage: print(f"  {stage.value} ..."),
    )

    print(f"\n{len(outcome.artifacts)} artifact(s) in {args.out}:")
    for path in outcome.artifacts:
        print(f"  {path.relative_to(args.out) if args.out in path.parents else path.name}")

    # Which route matched the Vendor List to the matrix is a fact about the
    # prices in the package, not an implementation detail: the position route
    # is matched on row order, so it is the one that refuses a re-sorted file
    # rather than pricing one machine as another. A reader deciding whether to
    # trust a figure should be told which one answered rather than assume.
    if outcome.facility is not None and outcome.facility.join_route:
        route = outcome.facility.join_route
        how = " (row order, cross-checked against the four fields Step 3 copies)"
        note = how if route == BY_POSITION else ""
        print(f"\nthe Vendor List matched the matrix by {route}{note}.")

    for entry in outcome.stale:
        print(f"\nstale: {entry.message}", file=sys.stderr)
    if outcome.facility is not None and outcome.facility.blocking:
        names = ", ".join(sorted(set(outcome.facility.blocking)))
        print(f"\n{len(outcome.facility.blocking)} blocking gate(s) failed: {names}",
              file=sys.stderr)
        return EXIT_GATE_FAILURE
    return EXIT_CLEAN


def _cmd_run(args: argparse.Namespace) -> int:
    """Run the whole chain, reporting each stage as it lands.

    Every figure printed here comes off the :class:`ChainResult`; nothing is
    recomputed for the report. A summary that derived its own numbers would be
    a second arithmetic over the same run, and the two would disagree exactly
    when it mattered.
    """
    from pharma_layout.chain import Stage, entry_of, run_chain  # noqa: PLC0415

    selected = _selection(args)
    if selected is not None:
        return _cmd_run_subset(args, selected)

    if args.source is None:
        raise ConfigError(
            "E-CFG-062",
            "`run` needs a source workbook when it is running the whole chain.",
            remediation="Pass a drugs list, an Equipment Matrix or a Step 2 workbook; or "
            "select stages with --only/--from/--skip, which can resolve inputs from --out.",
        )
    if not args.option:
        raise ConfigError(
            "E-CFG-061",
            "`run` needs --option: the equipment tier decides the equipment set and "
            "therefore every coordinate on the drawing.",
            remediation="Pass --option with the tier every document is written against.",
        )

    source: Path = args.source
    entry = entry_of(source)
    cfg = _resolve(args, project_dir=source.parent)
    transport, named = _transport(args) if args.fill or args.refresh else (None, "unfilled")

    print(f"{source.name} is {entry.label}; running from there.")
    if transport is None:
        print("vendor lookup   : offline (no --fill); unanswered contexts will be flagged.")

    def announce(stage: Stage) -> None:
        print(f"  {stage.value} ...")

    def counted(done: int, total: int) -> None:
        if done == total or done % _LOOKUP_TICK == 0:
            print(f"      {done}/{total} context(s) answered")

    result = run_chain(
        source,
        cfg,
        args.out,
        option=args.option,
        vendor_choice=args.vendor_choice,
        cache=args.cache,
        transport=transport,
        transport_name=named,
        refresh=args.refresh,
        oee=args.oee,
        working_days=args.working_days,
        operating_hours=args.operating_hours,
        gate=not args.no_gates,
        on_stage=announce,
        on_lookup=counted if transport is not None else None,
    )

    print(f"\n{len(result.artifacts)} artifact(s) in {args.out}, on option {result.option}:")
    for report in result.reports:
        state = "skipped" if report.skipped else f"{len(report.artifacts)} file(s)"
        print(f"  {report.stage.value:<9} {state:<13} {report.headline}")

    if result.fill is not None:
        fill = result.fill
        print(
            f"\ncache           : {fill.reused} reused, {fill.asked} asked, "
            f"{fill.filled} filled, {len(fill.failed)} failed"
        )
        for context_key, problem in fill.failed:
            print(f"  unanswered  {context_key}\n              {problem}", file=sys.stderr)
    if result.unanswered:
        print(
            f"{len(result.unanswered)} context(s) unanswered; their rows carry the marker.",
            file=sys.stderr,
        )

    if result.blocking:
        names = ", ".join(sorted(set(result.blocking)))
        print(f"\n{len(result.blocking)} blocking gate(s) failed: {names}", file=sys.stderr)
        return EXIT_GATE_FAILURE
    print("\nevery gate passed.")
    # Step 2 §12's release sentence, carried out of the run rather than composed
    # here. It exists only on a `Release`, and there is no `Release` without the
    # gate having passed -- so this line cannot appear over a refused workbook.
    if result.release:
        print(result.release)
    for warning in result.release_warnings:
        print(f"  {warning}", file=sys.stderr)
    return EXIT_CLEAN


#: How often the chain's lookup progress prints a line. Ninety-four one-per-line
#: updates is a wall of text; one in ten is a pulse.
_LOOKUP_TICK: Final = 10


#: Every built command, in chain order. A table rather than an if-chain because
#: the chain is what grows: each stage that lands adds one entry, and a stage
#: with a parser but no entry here would parse cleanly and then report itself
#: unimplemented.
_COMMANDS: Final[dict[str, Callable[[argparse.Namespace], int]]] = {
    "matrix": _cmd_matrix,
    "combine": _cmd_combine,
    "vendors": _cmd_vendors,
    "generate": _cmd_generate,
    "plan": _cmd_plan,
    "sop": _cmd_sop,
    "run": _cmd_run,
    "app": _cmd_app,
    "selfcheck": _cmd_selfcheck,
}


def _cmd_instructions(args: argparse.Namespace, parser: argparse.ArgumentParser) -> int:
    """The instruction library, printed. Every sentence comes from the library.

    `instructions.report` returns the lines and this prints them, so the
    terminal and the local page cannot drift into describing one specification
    two ways.
    """
    from pharma_layout.instructions.console import run  # noqa: PLC0415

    if args.instructions_command is None:
        parser.error(
            "`instructions` needs a subcommand: list, report, bind, revert, extract, export"
        )
    for line in run(args):
        print(line)
    return EXIT_CLEAN


def _dispatch(args: argparse.Namespace, parser: argparse.ArgumentParser) -> int:
    if args.command == "config":
        return _cmd_config(args, parser)
    if args.command == "instructions":
        return _cmd_instructions(args, parser)
    handler = _COMMANDS.get(args.command)
    if handler is not None:
        return handler(args)
    print(
        f"`pharmalayout {args.command}` is not implemented yet ({_PENDING[args.command]}).",
        file=sys.stderr,
    )
    return EXIT_USAGE


def main(argv: Sequence[str] | None = None) -> int:
    parser = build_parser()
    args = parser.parse_args(argv)

    if args.command is None:
        parser.print_help()
        return EXIT_USAGE

    try:
        return _dispatch(args, parser)
    except PharmaLayoutError as exc:
        print(exc.render(), file=sys.stderr)
        return exc.exit_code
    except KeyboardInterrupt:
        print("\ninterrupted", file=sys.stderr)
        return EXIT_USAGE


if __name__ == "__main__":  # pragma: no cover
    raise SystemExit(main())
