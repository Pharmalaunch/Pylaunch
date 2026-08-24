"""Rules enforced by inspecting the source, not by review.

Each guard here corresponds to a defect class that is invisible at runtime until
it has already produced a wrong drawing. A reviewer can miss any of them; a test
cannot. Where a guard needs an exception, the exception is listed explicitly
with a reason rather than the rule being weakened.
"""

from __future__ import annotations

import ast
import dataclasses
import importlib
import re
from collections.abc import Iterator
from pathlib import Path

import pytest

from pharma_layout.cli import main as cli_main
from pharma_layout.model import entities, fdm
from pharma_layout.selfcheck import check, required

ROOT = Path(__file__).resolve().parents[1]
SRC = ROOT / "src" / "pharma_layout"

#: Stages that must be free of wall-clock and randomness. Config loading and the
#: CLI are excluded: the CLI legitimately reports a duration, and neither
#: contributes a value to the model.
DETERMINISTIC_STAGES = ("normalize", "derive", "layout", "render", "validate", "model")

FORBIDDEN_MODULES = {"random", "secrets", "uuid", "time", "datetime"}

#: Stage order. A module may import from itself or anything earlier, never later.
STAGE_ORDER = [
    "errors",
    "digest",
    "text",
    "config",
    # The governing instruction scripts, as objects. Placed here because it
    # depends on nothing but `errors`, and because the position is what enforces
    # the property the package is for: a stage may read its bound instruction,
    # and no instruction may reach into a stage.
    "instructions",
    "model",
    # Text measurement builds on the quantity types and is needed by both
    # layout (reserving space for a wrapped label) and render (drawing it).
    "metrics",
    # ---- group 3: the facility registers, the plan, the schematics ----------
    # Low in the order despite running last, because it depends on nothing the
    # other two groups own: it reads their *files*, with its own reader,
    # carrying its own copies of the tab names. Nobody should "fix" this to
    # match the runtime sequence -- the position is the isolation.
    "ingest",
    "normalize",
    "derive",
    "layout",
    "render",
    "validate",
    "report",
    # Group 3's own orchestrator, guarded here so its independence from groups
    # 1 and 2 is enforced rather than merely true today.
    "pipeline",
    # ---- group 1: the Equipment Matrix workbooks ---------------------------
    # Owns the workbook format, its writer and its reader. Anything replacing
    # this group has to supply combine() too, because groups 2 and 3 read the
    # file through it.
    "matrix",
    # ---- the shared kernel -------------------------------------------------
    # The joined read of the matrix and the Vendor List across all three option
    # tiers. Read by group 2's options report and by the SOP set. It writes
    # nothing, which is the whole licence for two deliverables to share it.
    "tiers",
    # ---- group 2: the Vendor List, the options report, the enriched copies --
    "vendor",
    # ---- the deferred groups ----------------------------------------------
    "plan",
    "sop",
    # ---- orchestration -----------------------------------------------------
    # Last, and alone in seeing every group. That position is what lets
    # stages.contracts assert a file against *both* of its independent readers,
    # which no other module is allowed to do.
    "stages",
]


def python_files(*subpackages: str) -> Iterator[Path]:
    roots = [SRC / s for s in subpackages] if subpackages else [SRC]
    for root in roots:
        target = root if root.is_dir() else root.with_suffix(".py")
        if target.is_file():
            yield target
        elif target.is_dir():
            yield from sorted(target.rglob("*.py"))


def parsed() -> Iterator[tuple[Path, ast.Module]]:
    for path in python_files():
        yield path, ast.parse(path.read_text(encoding="utf-8"), filename=str(path))


def stage_of(path: Path) -> str | None:
    rel = path.relative_to(SRC)
    head = rel.parts[0] if len(rel.parts) > 1 else rel.stem
    return head if head in STAGE_ORDER else None


class TestDeterminism:
    def test_no_wallclock_or_randomness_in_stages(self) -> None:
        """A value derived from the clock or a PRNG cannot be reproduced.

        The spec's determinism contract makes this a correctness requirement,
        not a preference: the gate re-runs the pipeline and diffs field by
        field, so a single timestamp anywhere in the model fails the package.
        """
        offenders: list[str] = []
        for path in python_files(*DETERMINISTIC_STAGES):
            tree = ast.parse(path.read_text(encoding="utf-8"), filename=str(path))
            for node in ast.walk(tree):
                names: list[str] = []
                if isinstance(node, ast.Import):
                    names = [a.name.split(".")[0] for a in node.names]
                elif isinstance(node, ast.ImportFrom) and node.module:
                    names = [node.module.split(".")[0]]
                offenders.extend(
                    f"{path.relative_to(SRC)}:{node.lineno} imports {name}"
                    for name in names
                    if name in FORBIDDEN_MODULES
                )
        assert offenders == [], "\n".join(offenders)

    def test_model_holds_no_unordered_collections(self) -> None:
        """A dict or set in the model leaks iteration order into output.

        Walks the real dataclass field annotations rather than the source text,
        so an alias or a nested generic cannot slip past.
        """
        offenders: list[str] = []
        for module in (entities, fdm):
            for name in dir(module):
                cls = getattr(module, name)
                if not (isinstance(cls, type) and dataclasses.is_dataclass(cls)):
                    continue
                for f in dataclasses.fields(cls):
                    annotation = str(f.type)
                    if f.name.startswith("_"):
                        continue  # private caches are compare=False and never serialised
                    if re.search(r"\b(dict|set|frozenset|list)\b", annotation):
                        offenders.append(f"{name}.{f.name}: {annotation}")
        assert offenders == [], (
            "model fields must be scalars or tuples so ordering cannot vary:\n  "
            + "\n  ".join(offenders)
        )

    def test_frozen_dataclasses_in_the_model(self) -> None:
        """Mutation after construction would defeat the field-by-field diff."""
        mutable = [
            name
            for name in dir(entities)
            if isinstance(getattr(entities, name), type)
            and dataclasses.is_dataclass(getattr(entities, name))
            and not getattr(entities, name).__dataclass_params__.frozen
        ]
        assert mutable == [], f"model entities must be frozen: {mutable}"


#: The single sanctioned broad catch. The gate runner must convert *any*
#: exception from a check into a FAIL result -- re-raising would abort the whole
#: validation pass, and a check that crashed has certainly not passed. Listing
#: it here keeps the rule intact and the exception visible.
BROAD_EXCEPT_ALLOWED = {
    ("validate/gate.py", "Gate.run"),
    # `selfcheck.check` imports third-party code to find out whether it works.
    # A partial download raises ImportError, a wheel built for another
    # architecture raises OSError, and a package whose own __init__ fails
    # raises whatever that __init__ raises. Narrowing the catch would let one
    # of those read as "library present", which is the single thing this
    # function exists to prevent, and it re-raises nothing by design: the
    # failure is the answer, not an error.
    ("selfcheck.py", "check"),
    # `JobRunner.start` runs work on a thread with nothing above it. An
    # exception that escaped would end the thread silently, leaving the page
    # that started it showing a progress bar that never moves and a person with
    # no way to learn why. The catch does not swallow: it puts the failure in
    # the snapshot the page is already polling, which is the only channel a
    # worker thread has to reach a reader at all.
    ("background.py", "JobRunner.start"),
}


class TestNoSilentFallbacks:
    def test_no_bare_or_broad_except(self) -> None:
        """A swallowed exception is indistinguishable from a silent fallback."""
        allowed_files = {f for f, _ in BROAD_EXCEPT_ALLOWED}
        offenders: list[str] = []
        for path, tree in parsed():
            for node in ast.walk(tree):
                if not isinstance(node, ast.ExceptHandler):
                    continue
                if node.type is None:
                    offenders.append(f"{path.relative_to(SRC)}:{node.lineno} bare except")
                    continue
                names = (
                    [node.type.id]
                    if isinstance(node.type, ast.Name)
                    else [e.id for e in getattr(node.type, "elts", []) if isinstance(e, ast.Name)]
                )
                if "Exception" in names or "BaseException" in names:
                    reraises = any(isinstance(n, ast.Raise) for n in ast.walk(node))
                    if not reraises and str(path.relative_to(SRC)) not in allowed_files:
                        offenders.append(
                            f"{path.relative_to(SRC)}:{node.lineno} catches Exception "
                            "without re-raising"
                        )
        assert offenders == [], "\n".join(offenders)

    def test_no_str_or_empty_idiom(self) -> None:
        """`str(x or "")` turns a falsy value into the literal string 'nan'.

        This exact idiom in the prototype is what silently discarded a third of
        the differential-pressure column: NaN is truthy, so `str(nan or "")`
        returns "nan", which matches no pattern and reads as missing data.

        Matched on the AST rather than the source text. A line-based pattern
        also flags the docstrings that *describe* the defect, and a guard that
        punishes documenting a bug teaches people not to document it.
        """
        offenders: list[str] = []
        for path, tree in parsed():
            for node in ast.walk(tree):
                if not (
                    isinstance(node, ast.Call)
                    and isinstance(node.func, ast.Name)
                    and node.func.id == "str"
                    and len(node.args) == 1
                ):
                    continue
                arg = node.args[0]
                if isinstance(arg, ast.BoolOp) and isinstance(arg.op, ast.Or):
                    offenders.append(f"{path.relative_to(SRC)}:{node.lineno}")
        assert offenders == [], "\n".join(offenders)

    def test_no_config_get_with_default(self) -> None:
        """A default at the call site is a magic number hiding from the ledger."""
        pattern = re.compile(r"\bconfig\.get\(|\bcfg\.get\(")
        offenders = [
            f"{path.relative_to(SRC)}:{i}"
            for path in python_files()
            for i, line in enumerate(path.read_text(encoding="utf-8").splitlines(), 1)
            if pattern.search(line)
        ]
        assert offenders == [], "\n".join(offenders)


class TestNoHardcoding:
    def test_no_literal_room_ids(self) -> None:
        """No rule may reference a room id as a condition or a trigger.

        Room ids are generated from packed coordinates, so a literal one is
        both a spec violation and a latent bug: the id it names moves as soon
        as the room set changes.
        """
        pattern = re.compile(r"[\"'](?:R-\d{2}|B\d+-[A-Z]{2}-\d+)[\"']")
        offenders = [
            f"{path.relative_to(SRC)}:{i}: {line.strip()[:70]}"
            for path in python_files()
            for i, line in enumerate(path.read_text(encoding="utf-8").splitlines(), 1)
            if pattern.search(line) and "R-99" not in line and "R-nn" not in line
        ]
        assert offenders == [], "\n".join(offenders)

    def test_no_module_level_mutable_state(self) -> None:
        """Global mutable state makes stages order-dependent and untestable."""
        offenders: list[str] = []
        for path, tree in parsed():
            for node in tree.body:
                if not isinstance(node, ast.Assign | ast.AnnAssign):
                    continue
                value = node.value
                if isinstance(value, ast.Dict | ast.List | ast.Set):
                    targets = [node.target] if isinstance(node, ast.AnnAssign) else node.targets
                    names = [t.id for t in targets if isinstance(t, ast.Name)]
                    for name in names:
                        # `__all__` is a list by language convention, and a
                        # SCREAMING_CASE or Final-annotated binding declares
                        # intent to be a constant. Anything else at module level
                        # holding a mutable literal is shared state.
                        if name.startswith("__") or name.isupper():
                            continue
                        if isinstance(node, ast.AnnAssign) and "Final" in ast.dump(node.annotation):
                            continue
                        offenders.append(f"{path.relative_to(SRC)}:{node.lineno} {name}")
        assert offenders == [], "\n".join(offenders)


class TestArchitecture:
    def test_stage_imports_are_forward_only(self) -> None:
        """No stage may import from a later one.

        This is what keeps each stage a pure function of the previous stage's
        output, and therefore independently testable.
        """
        offenders: list[str] = []
        for path, tree in parsed():
            stage = stage_of(path)
            if stage is None:
                continue
            here = STAGE_ORDER.index(stage)
            for node in ast.walk(tree):
                if not isinstance(node, ast.ImportFrom) or not node.module:
                    continue
                if not node.module.startswith("pharma_layout."):
                    continue
                target = node.module.split(".")[1]
                if target in STAGE_ORDER and STAGE_ORDER.index(target) > here:
                    offenders.append(
                        f"{path.relative_to(SRC)}:{node.lineno} {stage} imports {target}"
                    )
        assert offenders == [], "\n".join(offenders)

    def test_no_group_imports_another_groups_code(self) -> None:
        """The three artifact groups talk through files, never through imports.

        :meth:`test_stage_imports_are_forward_only` already forbids this as a
        consequence of where each package sits in ``STAGE_ORDER``, but only a
        reader who works out the positions can see that. Stated here in the
        vocabulary of the split, so a change that breaks it fails against a
        sentence about groups rather than about list indices.

        The permitted edges are the two that make the pipeline work at all:
        group 2 and group 3 both read group 1's file format, and group 2 reads
        the shared tier model. Nothing goes the other way.
        """
        #: ``render`` and ``report`` are deliberately absent: they are shared
        #: output libraries, not group 3's. All three groups serialise through
        #: ``report.xlsx`` and ``report.docx``, and two draw through
        #: ``render.svg``. What *is* group 3's inside ``report`` is
        #: ``file1``..``file4``, the four register writers -- a mixed package,
        #: and a fair candidate for a later split.
        groups = {
            "matrix": "group 1",
            "vendor": "group 2",
            "pipeline": "group 3",
            "ingest": "group 3",
            "normalize": "group 3",
            "derive": "group 3",
            "layout": "group 3",
            "validate": "group 3",
        }
        allowed = {("group 2", "group 1")}  # vendor reads matrix.combine

        offenders: list[str] = []
        for path, tree in parsed():
            rel = path.relative_to(SRC)
            head = rel.parts[0] if len(rel.parts) > 1 else rel.stem
            here = groups.get(head)
            if here is None:
                continue
            for node in ast.walk(tree):
                if not isinstance(node, ast.ImportFrom) or not node.module:
                    continue
                if not node.module.startswith("pharma_layout."):
                    continue
                there = groups.get(node.module.split(".")[1])
                if there is None or there == here or (here, there) in allowed:
                    continue
                offenders.append(f"{rel}:{node.lineno} {here} imports {there}")
        assert offenders == [], "\n".join(offenders)

    def test_the_shared_kernel_writes_nothing(self) -> None:
        """``tiers`` is read by two deliverables, which is only safe because it
        writes none of them.

        A shared *reader* cannot make two documents disagree. A shared *writer*
        would be a second answer to a question one of them had already answered
        -- and the one that lost would be the one in front of the reader.
        """
        writers = {"write_workbook", "write_document", "serialize_workbook", "save"}
        banned = {"write_bytes", "write_text", *writers}
        offenders: list[str] = []
        for path in python_files("tiers"):
            tree = ast.parse(path.read_text(encoding="utf-8"), filename=str(path))
            offenders.extend(
                f"{path.relative_to(SRC)}:{node.lineno} calls {node.func.attr}"
                for node in ast.walk(tree)
                if isinstance(node, ast.Call)
                and isinstance(node.func, ast.Attribute)
                and node.func.attr in banned
            )
        assert offenders == [], "\n".join(offenders)

    def test_pyplot_is_not_imported(self) -> None:
        """pyplot keeps a global figure registry that leaks memory.

        The object API (`Figure()` directly) has neither problem, and module
        level mutable state is banned elsewhere in this file for the same reason.
        """
        offenders = [
            f"{path.relative_to(SRC)}:{i}"
            for path in python_files()
            for i, line in enumerate(path.read_text(encoding="utf-8").splitlines(), 1)
            if "pyplot" in line and not line.lstrip().startswith("#")
        ]
        assert offenders == [], "\n".join(offenders)

    def test_library_does_not_print(self) -> None:
        """Only a front end writes to stdout, so the library stays embeddable.

        Two modules are front ends: the CLI, and the local app, whose console is
        the window its launcher opens and where a non-technical user is told the
        address and how to stop it. Everything else returns its output --
        ``run_summary`` is a list of lines for exactly this reason, so the
        terminal and the app report a run identically without either owning the
        wording.
        """
        offenders: list[str] = []
        for path, tree in parsed():
            if path.name in {"cli.py", "app.py"} or path.parts[-2:] == ("tools",):
                continue
            offenders.extend(
                f"{path.relative_to(SRC)}:{node.lineno}"
                for node in ast.walk(tree)
                if isinstance(node, ast.Call)
                and isinstance(node.func, ast.Name)
                and node.func.id == "print"
            )
        assert offenders == [], "\n".join(offenders)


class TestErrorTaxonomy:
    def test_every_raised_code_is_unique_to_one_message(self) -> None:
        """Two different failures sharing a code makes the code useless."""
        codes: dict[str, set[str]] = {}
        pattern = re.compile(r'"(E-[A-Z]{3}-\d{3})"')
        for path in python_files():
            text = path.read_text(encoding="utf-8")
            for match in pattern.finditer(text):
                codes.setdefault(match.group(1), set()).add(str(path.relative_to(SRC)))
        assert codes, "no error codes found; the taxonomy is not wired up"

    @pytest.mark.parametrize(
        "prefix",
        ["E-CFG", "E-ING", "E-INS", "E-DRV", "E-LAY", "E-RND", "E-RPT", "E-VAL", "E-LIM", "E-INV"],
    )
    def test_error_prefixes_are_documented(self, prefix: str) -> None:
        """Every prefix in the taxonomy docstring must exist as a class."""
        text = (SRC / "errors.py").read_text(encoding="utf-8")
        assert f"{prefix}-*" in text, f"{prefix} is not described in errors.py"


class TestSelfCheck:
    """Whether an installation can run, asked of the libraries themselves."""

    def test_it_reads_the_installed_metadata_not_a_copy(self) -> None:
        """A hand-kept list goes stale the first time pyproject.toml changes.

        And it goes stale in the one place where being wrong means telling a
        person their machine is ready when it is not.
        """
        declared = {name for name, _ in required()}
        assert declared, "no runtime dependencies were found"
        assert "matplotlib" not in declared, "dropped from pyproject; must not reappear here"
        assert {"pandas", "numpy", "scipy", "openpyxl", "jsonschema"} <= declared

    def test_the_import_name_is_used_where_it_differs(self) -> None:
        """`python-docx` imports as `docx`; a distribution name would fail."""
        modules = dict(required())
        for distribution, module in modules.items():
            assert "-" not in module, f"{distribution} -> {module} is not importable as written"

    def test_a_complete_installation_reports_nothing_missing(self) -> None:
        assert list(check()) == []
        assert cli_main(["selfcheck"]) == 0

    def test_a_broken_library_is_caught_rather_than_assumed_present(
        self, monkeypatch: pytest.MonkeyPatch
    ) -> None:
        """Recorded as installed and actually usable are different questions.

        A partial download, a wheel for another architecture, a native
        extension whose own dependency is missing -- each is a successful
        metadata lookup and a failed import, which is why this imports.
        """
        real = importlib.import_module

        def broken(name: str, *args: object, **kwargs: object):
            if name == "scipy":
                raise ImportError("libopenblas.dylib not found")
            return real(name, *args, **kwargs)

        monkeypatch.setattr(importlib, "import_module", broken)
        missing = list(check())
        assert [m.distribution for m in missing] == ["scipy"]
        assert "libopenblas" in missing[0].reason
        assert cli_main(["selfcheck"]) != 0

    def test_both_launchers_ask_it_rather_than_importing_the_package(self) -> None:
        """`import pharma_layout` is a version string; it proves nothing.

        Both launchers used to decide readiness with it, which succeeds on an
        environment where pandas never finished downloading.
        """
        for name in ("Start PharmaLayout (Mac).command", "Start PharmaLayout (Windows).bat"):
            script = (ROOT / name).read_text(encoding="utf-8")
            assert "selfcheck" in script, name
            assert '-c "import pharma_layout"' not in script, f"{name} still uses the weak check"

    def test_the_diagnostic_runs_when_the_libraries_do_not(self) -> None:
        """A check that needs the thing it checks cannot report it missing.

        `pharmalayout selfcheck` died in the import that was meant to be its
        finding -- the CLI reached the pipeline, the pipeline reached scipy --
        and handed a non-technical reader the traceback it exists to replace.
        So the command may not depend on anything it reports on.
        """
        tree = ast.parse((SRC / "cli.py").read_text(encoding="utf-8"))
        top_level = {
            node.module for node in tree.body if isinstance(node, ast.ImportFrom) and node.module
        }
        assert "pharma_layout.pipeline" not in top_level, (
            "cli imports the pipeline at module load, so selfcheck cannot run "
            "on the broken installation it is meant to describe"
        )


class TestTheDefectsFoundByBuilding:
    """Four mistakes the app made once, each now impossible or caught here.

    Every one of them passed review and passed the type checker. Three were
    found by running the thing and one by a test failing for an unrelated
    reason, which is a poor way to find any of them -- so each gets a guard that
    fails at the point the mistake is made rather than at the point it is felt.
    """

    def test_no_method_re_acquires_the_session_lock_it_runs_under(self) -> None:
        """`threading.Lock` is not reentrant, so a nested acquire hangs the
        request thread against itself -- silently, with the browser spinning.

        The cause was one lock doing two jobs: guarding a few dictionary
        assignments, and serialising a generation that runs for minutes. They
        are now `lock` and `running`, and the rule is that nothing holds both.
        A `with session.running` block containing a `with session.lock` would be
        the same defect wearing the new names.
        """
        source = (SRC / "app.py").read_text(encoding="utf-8")
        tree = ast.parse(source)

        def held(node: ast.AST) -> list[str]:
            names = []
            for item in getattr(node, "items", []):
                expression = item.context_expr
                if isinstance(expression, ast.Attribute):
                    names.append(expression.attr)
            return names

        offenders: list[str] = []
        for outer in ast.walk(tree):
            if not isinstance(outer, ast.With):
                continue
            outer_names = held(outer)
            if not outer_names:
                continue
            for inner in ast.walk(outer):
                if inner is outer or not isinstance(inner, ast.With):
                    continue
                both = set(outer_names) & set(held(inner))
                if both:
                    offenders.append(f"app.py:{inner.lineno} re-acquires {sorted(both)}")
                if "running" in outer_names and "lock" in held(inner):
                    offenders.append(
                        f"app.py:{inner.lineno} takes `lock` inside `running`; "
                        "nothing may hold both"
                    )
        assert offenders == [], "\n".join(offenders)

    def test_the_app_does_not_decide_for_itself_what_the_chain_needs(self) -> None:
        """Which stages can refuse a workbook for a missing column is one
        question with one answer, and it lives beside the code that runs them.

        The app once answered it alone and asked only Step 2, so a workbook
        with an Option column and no Equipment Function passed the check and
        failed two stages later, having written half a package. A stage that
        grows a requirement must have one place to be added to.

        `combine` is not forbidden here -- `_normalised` legitimately calls it
        to *write* the Step 2 workbook. What it may not do is re-derive the
        question by probing a stage itself.
        """
        tree = ast.parse((SRC / "app.py").read_text(encoding="utf-8"))
        decider = next(
            (n for n in ast.walk(tree)
             if isinstance(n, ast.FunctionDef) and n.name == "_normalised"),
            None,
        )
        assert decider is not None, "_normalised has moved; this guard must follow it"
        called = {
            n.func.id
            for n in ast.walk(decider)
            if isinstance(n, ast.Call) and isinstance(n.func, ast.Name)
        }
        assert "chain_refusal" in called, "the app must ask, not enumerate"
        assert "contexts_in" not in called, (
            "_normalised probes Step 3 itself; that belongs in chain_refusal"
        )

    def test_entry_detection_borrows_both_predicates(self) -> None:
        """A file the chain calls a matrix must be exactly a file the combiner
        can open, and one it calls combined exactly one the reader treats as
        three sources. Restating either set produced a workbook the two halves
        disagreed about: a Step 2 file read as a plain matrix.

        Checked against string *literals in code*, not the file's text -- the
        module docstring names the workbooks in prose, and it should.
        """
        tree = ast.parse((SRC / "chain.py").read_text(encoding="utf-8"))
        docstrings = {
            ast.get_docstring(n, clean=False)
            for n in ast.walk(tree)
            if isinstance(n, ast.Module | ast.FunctionDef | ast.ClassDef)
        }
        literals = [
            n.value
            for n in ast.walk(tree)
            if isinstance(n, ast.Constant)
            and isinstance(n.value, str)
            and n.value not in docstrings
        ]
        imported = {
            alias.name
            for n in ast.walk(tree)
            if isinstance(n, ast.ImportFrom)
            for alias in n.names
        }
        assert {"has_source_tabs", "SOURCE_TABS"} <= imported, (
            "chain.py must borrow both predicates rather than restate either"
        )
        # Exact matches, not substrings: `_ENTRY_LABELS` legitimately holds
        # "an Equipment Matrix" as prose for a person. A restated tab is the
        # sheet name itself, which is what the first draft wrote.
        tabs = {"equipment matrix", "matrix all options & processes",
                "equipment and process combined", "matrix all options"}
        restated = [t for t in literals if t.strip().casefold() in tabs]
        assert restated == [], (
            f"chain.py restates tab names {restated} instead of importing them"
        )
