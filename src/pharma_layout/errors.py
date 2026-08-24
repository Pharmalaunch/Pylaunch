"""Error taxonomy.

Every failure in this package is a typed error carrying a stable machine-readable
code, the offending value, and -- where one exists -- the config key that would
resolve it.  Two rules follow from that and are enforced by
``tests/test_static_guards.py``:

* No bare ``except:`` and no ``except Exception:`` without re-raising or wrapping
  into one of these types.  A swallowed exception is indistinguishable from a
  silent fallback, which this codebase does not permit.
* No error is raised with a message alone.  ``remediation`` is not optional
  prose -- it is how a user turns a failure into a config edit without reading
  the source.

Exit codes are the CLI's contract with scripts and CI:

===  ==========================================================
  0  clean run
  1  usage error (argparse)
  2  ingest rejection -- the input cannot be used
  3  blocking quality-gate failure
  4  internal invariant violation (always a bug in this package)
  5  a declared limit in ``config.limits`` was exceeded
===  ==========================================================
"""

from __future__ import annotations

from typing import Final

__all__ = [
    "EXIT_CLEAN",
    "EXIT_GATE_FAILURE",
    "EXIT_INGEST",
    "EXIT_INTERNAL",
    "EXIT_LIMIT",
    "EXIT_USAGE",
    "ConfigError",
    "DeriveError",
    "IngestError",
    "InstructionError",
    "InvariantError",
    "LayoutError",
    "LimitExceeded",
    "MatrixError",
    "NormalizeError",
    "PharmaLayoutError",
    "RenderError",
    "ReportError",
    "StageContractError",
    "StageInputMissing",
    "ValidationFailure",
]

EXIT_CLEAN: Final = 0
EXIT_USAGE: Final = 1
EXIT_INGEST: Final = 2
EXIT_GATE_FAILURE: Final = 3
EXIT_INTERNAL: Final = 4
EXIT_LIMIT: Final = 5


class PharmaLayoutError(Exception):
    """Base for every error this package raises deliberately.

    Parameters
    ----------
    code:
        Stable identifier, e.g. ``E-ING-003``.  Codes are never reused or
        renumbered -- downstream scripts and the test suite match on them.
    message:
        What went wrong, stated as a fact.
    remediation:
        What the caller can do about it.  Name the config key, the CLI flag or
        the input cell.  ``None`` only when the error is an internal bug, where
        there is nothing the caller can change.
    context:
        Structured detail for machine consumers -- offending values, row
        numbers, candidate matches.  Rendered under the message by the CLI.
    """

    exit_code: int = EXIT_INTERNAL

    def __init__(
        self,
        code: str,
        message: str,
        *,
        remediation: str | None = None,
        context: dict[str, object] | None = None,
    ) -> None:
        self.code = code
        self.message = message
        self.remediation = remediation
        self.context: dict[str, object] = dict(context or {})
        super().__init__(f"{code}  {message}")

    def render(self) -> str:
        """Format for the console: code, message, context block, remediation."""
        lines = [f"{self.severity_word} {self.code}  {self.message}"]
        if self.context:
            width = max(len(k) for k in self.context)
            lines.extend(f"  {k.ljust(width)} : {v}" for k, v in sorted(self.context.items()))
        if self.remediation:
            lines.append(f"  -> {self.remediation}")
        return "\n".join(lines)

    @property
    def severity_word(self) -> str:
        return "ERROR"


class ConfigError(PharmaLayoutError):
    """E-CFG-*: the lookup pack, a skin, a policy or an override is unusable.

    Raised at load time, never mid-pipeline, so a malformed config cannot
    produce a half-written package.
    """

    exit_code = EXIT_USAGE


class InstructionError(PharmaLayoutError):
    """E-INS-*: a governing instruction script cannot be read or bound.

    Raised when a `.docx` uploaded for a stage slot is not a readable document,
    when its structure is hostile, or when a template it offers does not fit the
    contract the code renders it through.  Never raised mid-pipeline: an
    instruction is bound before a run, or it is refused and the previously bound
    revision stands.
    """

    exit_code = EXIT_USAGE


class MatrixError(PharmaLayoutError):
    """E-MTX-*: an Equipment Matrix cannot be generated from the drugs list.

    Raised by the Step 1 reconciliation gate, which counts what was built and
    compares it against what the floor-size checksum said there should be. The
    gate halts rather than writing a short workbook, because an operation
    missing here is a room missing from the facility and every later stage
    would accept the shorter list without complaint.
    """

    exit_code = EXIT_INGEST


class IngestError(PharmaLayoutError):
    """E-ING-*: the input workbook cannot be read as an Equipment Matrix."""

    exit_code = EXIT_INGEST


class NormalizeError(PharmaLayoutError):
    """E-NRM-*: a value cannot be resolved to the canonical vocabulary.

    Only raised in strict mode or on an unresolvable conflict; the ordinary path
    for an unmatched value is an :class:`~pharma_layout.normalize.vocabulary.UnmatchedValue`
    report entry plus an Appendix B open item, never an exception.
    """

    exit_code = EXIT_INGEST


class DeriveError(PharmaLayoutError):
    """E-DRV-*: the canonical model cannot be built from the normalized records.

    These are structural impossibilities -- no rooms derivable, no Material
    Reception role detectable -- not data-quality complaints.
    """

    exit_code = EXIT_INGEST


class LayoutError(PharmaLayoutError):
    """E-LAY-*: the model cannot be placed on a sheet under the current config.

    Typically a room wider than the usable row width, or a pinned pair that
    cannot be positioned.  Always names the two config keys that resolve it.
    """

    exit_code = EXIT_INGEST


class RenderError(PharmaLayoutError):
    """E-RND-*: a sheet cannot be drawn.

    Recipe below ``min_primitives``, an unresolvable card slot path, or a canvas
    overflow that the layout stage did not catch.
    """

    exit_code = EXIT_INGEST


class ReportError(PharmaLayoutError):
    """E-RPT-*: a governing-document artifact cannot be written.

    The report stage turns the finished model into the register workbooks and
    the schematic document. A failure here is a writer that was handed a model
    it cannot serialise -- a register column with no value builder, a File 1
    format the build has no writer for -- not a data-quality complaint, which
    was caught upstream. Named its own type so the exit code and the appendix
    both say *which* stage stopped, the way every other stage already does.
    """

    exit_code = EXIT_INGEST


class StageContractError(PharmaLayoutError):
    """E-STG-0*: a stage was handed a file that does not meet its input contract.

    Each of the three artifact groups reads the previous group's *file*, never
    its memory, which is what lets any of them run alone against a workbook from
    a previous run, a hand edit or another tool entirely. The price of that
    freedom is that the file has to be checked: without this, a matrix missing a
    tab fails somewhere deep inside the reader that needed it, with a message
    about a column rather than about the file.

    Raised at the door of a stage, before it does any work, naming the file and
    what it lacks.
    """

    exit_code = EXIT_INGEST


class StageInputMissing(PharmaLayoutError):
    """E-STG-1*: a stage's input is nowhere the resolver knows to look.

    Distinct from :class:`StageContractError`, which is a file that exists and
    is wrong. This is a file that is not there at all -- so the remediation is
    not "fix the workbook" but "run the stage that produces it", and the error
    says which one and with what command.
    """

    exit_code = EXIT_USAGE


class ValidationFailure(PharmaLayoutError):
    """E-VAL-*: one or more blocking quality gates failed.

    Carries the full gate result set so a caller can print the matrix rather
    than just the first failure.

    **Nothing in this build raises it, deliberately.** A failed gate is reported,
    not raised: the artifacts are still written so a reviewer can see *why*
    something failed, and whether that should stop a build is the caller's
    policy (``pipeline.generate``'s docstring states the rule). The CLI reads
    ``result.validation.blocking`` and returns :data:`EXIT_GATE_FAILURE`
    directly. This class stays as the typed form of that outcome for an embedder
    who wants an exception instead of a return code, and it carries the same
    exit code so the two paths cannot disagree about what a gate failure means.
    """

    exit_code = EXIT_GATE_FAILURE

    def __init__(
        self,
        code: str,
        message: str,
        *,
        failed: tuple[str, ...],
        remediation: str | None = None,
        context: dict[str, object] | None = None,
    ) -> None:
        self.failed = failed
        super().__init__(code, message, remediation=remediation, context=context)


class LimitExceeded(PharmaLayoutError):
    """E-LIM-*: a ceiling declared in ``config.limits`` was reached.

    Deliberately distinct from an internal error: hitting a limit means the
    input is larger than this configuration is set up to handle, which is a
    bounded, reportable outcome rather than an out-of-memory kill.
    """

    exit_code = EXIT_LIMIT

    def __init__(
        self,
        code: str,
        message: str,
        *,
        limit_key: str,
        limit: object,
        observed: object,
        context: dict[str, object] | None = None,
        remediation: str = "",
    ) -> None:
        ctx: dict[str, object] = {"limit_key": limit_key, "limit": limit, "observed": observed}
        ctx.update(context or {})
        super().__init__(
            code,
            message,
            # The generic advice is right for a limit that means what it says --
            # a run larger than this configuration is set up for. It is wrong
            # for a limit that fires because an upstream calculation reported a
            # real problem, where raising the ceiling only lets the problem
            # through. A raiser that knows which of the two it is says so.
            remediation=(
                remediation or f"Raise `{limit_key}` in the config, or reduce the input."
            ),
            context=ctx,
        )


class InvariantError(PharmaLayoutError):
    """E-INV-*: an internal contract was broken.

    Never the user's fault and never recoverable -- if one of these escapes, the
    package has a defect.  Carries no remediation because there is nothing the
    caller can change.
    """

    exit_code = EXIT_INTERNAL

    def __init__(
        self, code: str, message: str, *, context: dict[str, object] | None = None
    ) -> None:
        super().__init__(
            code,
            message,
            remediation="This is a defect in pharma-layout. Please report it with the run's "
            "model.json and config digest.",
            context=context,
        )
