"""The `pharmalayout instructions` subcommands, as lines rather than output.

`cli.py` prints what this returns. Keeping the wording here rather than there is
what makes the terminal and the local page describe one specification the same
way, and it keeps the library printable-from but not printing -- the rule
`tests/test_static_guards.py` enforces on everything that is not a front end.
"""

from __future__ import annotations

import argparse
import datetime as dt
from pathlib import Path

from pharma_layout.errors import InstructionError
from pharma_layout.instructions.extract import to_markdown
from pharma_layout.instructions.registry import slot
from pharma_layout.instructions.report import report_lines, slot_lines
from pharma_layout.instructions.store import InstructionStore

__all__ = ["add_instruction_parser", "run", "store_root"]

#: Where the local page keeps its output, and therefore where a revision bound
#: through the page is found by the terminal. Duplicated from `launch.py` rather
#: than imported: that module opens a browser, which has no business in the
#: import graph of a command that prints a table.
_DEFAULT_DIRS = ("Documents/PharmaLayout", "PharmaLayout")


def _add_store_flag(parser: argparse.ArgumentParser) -> None:
    """Where bound revisions live: the same directory the local page uses."""
    parser.add_argument(
        "--store",
        type=Path,
        default=None,
        metavar="DIR",
        help="the output directory holding the bound revisions "
        "(default: the same folder the local page uses)",
    )


def add_instruction_parser(sub: argparse._SubParsersAction[argparse.ArgumentParser]) -> None:
    """Build the `instructions` command onto an existing subparser set.

    Built here rather than in `cli.py` because `build_parser` is already at its
    statement budget, and because a command's shape belongs with the code that
    answers it.
    """
    instructions = sub.add_parser(
        "instructions", help="the governing scripts: what is bound, and what it costs"
    )
    instructions_sub = instructions.add_subparsers(
        dest="instructions_command", metavar="SUBCOMMAND"
    )

    ins_list = instructions_sub.add_parser("list", help="what is bound to each of the six slots")
    _add_store_flag(ins_list)

    ins_report = instructions_sub.add_parser(
        "report", help="what one slot's script covers, contradicts and leaves uncited"
    )
    ins_report.add_argument("--slot", required=True, metavar="SLOT", help="e.g. step-5")
    _add_store_flag(ins_report)

    ins_bind = instructions_sub.add_parser("bind", help="make a .docx this slot's revision")
    ins_bind.add_argument("--slot", required=True, metavar="SLOT")
    ins_bind.add_argument("source", type=Path, metavar="PATH", help="the .docx or .md to bind")
    _add_store_flag(ins_bind)

    ins_extract = instructions_sub.add_parser(
        "extract", help="a .docx to the Markdown that is read"
    )
    ins_extract.add_argument("source", type=Path, metavar="SOURCE")
    ins_extract.add_argument("destination", type=Path, metavar="DEST")

    ins_revert = instructions_sub.add_parser(
        "revert", help="bind a revision this slot already holds"
    )
    ins_revert.add_argument("--slot", required=True, metavar="SLOT")
    ins_revert.add_argument(
        "--revision", required=True, metavar="REV", help="from `instructions list`"
    )
    _add_store_flag(ins_revert)

    ins_export = instructions_sub.add_parser(
        "export", help="promote a bound revision into the repository"
    )
    ins_export.add_argument("--slot", required=True, metavar="SLOT")
    ins_export.add_argument(
        "--to",
        type=Path,
        default=Path(),
        metavar="REPO",
        help="the repository root; defaults to the working directory",
    )
    _add_store_flag(ins_export)


def store_root(explicit: Path | None) -> Path:
    """The directory holding bound revisions.

    Resolved the way the launcher resolves it, so `instructions list` in a
    terminal reports what the page in a browser has bound. An explicit
    `--store` wins, because a person naming a directory means it.
    """
    if explicit is not None:
        return explicit.resolve()
    home = Path.home()
    for candidate in _DEFAULT_DIRS:
        path = home / candidate
        if path.is_dir():
            return path
    return home / _DEFAULT_DIRS[0]


def _src_root() -> Path:
    """The package this build is running from, whose citations are read."""
    return Path(__file__).resolve().parent.parent


def run(args: argparse.Namespace) -> tuple[str, ...]:
    """One subcommand, as the lines the caller prints."""
    command = args.instructions_command
    if command == "extract":
        return _extract(args)
    store = InstructionStore(store_root(getattr(args, "store", None)))
    if command == "list":
        return slot_lines(store)
    if command == "report":
        return report_lines(store, _slot_id(args), _src_root())
    if command == "bind":
        return _bind(store, args)
    if command == "revert":
        return _revert(store, args)
    if command == "export":
        return _export(store, args)
    raise InstructionError(
        "E-INS-030",
        f"`instructions {command}` is not a subcommand.",
        remediation="The subcommands are list, report, bind, revert, extract, export.",
    )


def _slot_id(args: argparse.Namespace) -> str:
    slot(args.slot)  # raises with the six names if it is not one of them
    return str(args.slot)


def _stamp(source: Path) -> dt.datetime:
    """The source's own timestamp, read here rather than inside the store.

    The store takes the moment as an argument precisely so it holds no clock;
    the front end is where a filesystem may be consulted.
    """
    return dt.datetime.fromtimestamp(source.stat().st_mtime, tz=dt.UTC)


def _extract(args: argparse.Namespace) -> tuple[str, ...]:
    source: Path = args.source
    args.destination.write_text(
        to_markdown(
            source.read_bytes(), source_name=source.name, modified=_stamp(source)
        ),
        encoding="utf-8",
    )
    return (f"{source.name} -> {args.destination}",)


def _bind(store: InstructionStore, args: argparse.Namespace) -> tuple[str, ...]:
    slot_id = _slot_id(args)
    source: Path = args.source
    record = store.bind(
        slot_id, source.read_bytes(), filename=source.name, at=_stamp(source)
    )
    lines = [
        f"{slot_id} is now revision {record.revision} ({record.sections} clauses, "
        f"{record.bytes:,} bytes) from {record.filename}.",
    ]
    if record.misfiled:
        lines.append(
            f"  WARNING  this document reads like {record.looks_like}. Bound anyway: "
            "an author may retitle their own script."
        )
    lines.extend(
        [
            "",
            "This binding is local to this machine. `pharmalayout instructions export` "
            "puts it in the repository,",
            f"and `pharmalayout instructions report --slot {slot_id}` says what it changed.",
        ]
    )
    return tuple(lines)


def _revert(store: InstructionStore, args: argparse.Namespace) -> tuple[str, ...]:
    """Go back to a revision the store already holds.

    A bad upload should cost one command, not a hunt for the file it replaced.
    """
    slot_id = _slot_id(args)
    record = store.rebind(slot_id, args.revision)
    return (
        f"{slot_id} is back on revision {record.revision} from {record.filename}.",
        f"`pharmalayout instructions report --slot {slot_id}` says what that is.",
    )


def _export(store: InstructionStore, args: argparse.Namespace) -> tuple[str, ...]:
    """Promote a bound revision into the repository layout.

    Two places hold a script and they mean different things: the store is what
    this machine is running under, and the repository is what the code's
    `§`-references point into. Moving between them is a decision, so it is a
    command rather than a side effect.
    """
    slot_id = _slot_id(args)
    record = store.bound(slot_id)
    if not record.is_bound:
        raise InstructionError(
            "E-INS-031",
            f"{slot_id} has nothing bound on this machine to export.",
            remediation=f"Bind one first: `pharmalayout instructions bind --slot {slot_id} PATH`.",
        )
    repo: Path = args.to.resolve()
    stem = slot(slot_id).script_stem
    docx_home = repo / "docs" / "scripts"
    md_home = repo / "src" / "pharma_layout" / "instructions" / "scripts"
    if not docx_home.is_dir() or not md_home.is_dir():
        raise InstructionError(
            "E-INS-032",
            f"{repo} does not look like this repository: it has no docs/scripts "
            "and src/pharma_layout/instructions/scripts.",
            remediation="Pass the repository root with --to.",
        )

    original = next(
        (p for p in (store.base / slot_id / record.revision).glob("original.*")), None
    )
    written: list[str] = []
    if original is not None:
        target = docx_home / f"{stem}{original.suffix}"
        target.write_bytes(original.read_bytes())
        written.append(str(target.relative_to(repo)))
    md_target = md_home / f"{stem}.md"
    md_target.write_text(record.markdown, encoding="utf-8")
    written.append(str(md_target.relative_to(repo)))

    return (
        f"{slot_id} revision {record.revision} written into the repository:",
        *(f"  {path}" for path in written),
        "",
        "Commit both. The .docx is authoritative; the .md is what is read and diffed.",
    )
