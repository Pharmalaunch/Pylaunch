"""A long job run off the request thread, so a page can watch it.

The vendor fill is the only thing in this package that takes minutes: ninety-odd
questions, each waiting on a remote model. Everything else is arithmetic and
answers inside a request. So this exists for exactly one caller and is written
for that one shape rather than as a general job runner.

**Why not just do it in the request.** A browser gives up on a request that
takes minutes, and a page that shows nothing until it finishes has no way to say
"forty of ninety-four" -- which, for the one step that is genuinely slow, is the
difference between waiting and wondering whether it is broken. So the work moves
to a thread and the page polls a snapshot.

**Progress is reported, never trusted.** The snapshot is what the job said about
itself. Nothing downstream reads it: the cache on disk is the record, and a fill
that crashed after eighty answers left eighty answers in it whatever this says.
The page is being told what happened, not asked to decide anything.

**One job at a time, per session.** A second fill against the same cache would
have two writers on one file. Starting one while another runs is refused, and
the refusal names the job already running rather than silently queueing behind
it -- a queue would let somebody press the button twice and wait twice as long
for no extra answers.
"""

from __future__ import annotations

import threading
from collections.abc import Callable
from dataclasses import dataclass, replace
from typing import Final

__all__ = ["Job", "JobRunner", "Progress"]

#: What a job that has never run looks like. Named rather than constructed at
#: each call site so "not started" is one value everywhere, and a page comparing
#: against it cannot be comparing against a subtly different blank.
_IDLE_LABEL: Final = "not started"


@dataclass(frozen=True, slots=True)
class Progress:
    """A snapshot of one job, safe to serialise and send.

    Frozen because it crosses a thread boundary: the worker replaces the whole
    value under the lock and a reader takes a reference, so a page can never see
    a half-updated count. A mutable object would let the two interleave.
    """

    running: bool = False
    done: int = 0
    total: int = 0
    #: What the job is doing, in words, for a page to show above the bar.
    label: str = _IDLE_LABEL
    #: Set once the job has ended, whether it ended well or not.
    finished: bool = False
    #: The rendered failure, where there was one. A page shows this instead of
    #: a completion; nothing parses it.
    error: str = ""
    #: Whatever the job returned, for a caller that wants more than a count.
    #: Untyped because this module does not know what any job produces.
    outcome: object = None

    @property
    def fraction(self) -> float:
        """How far along, between zero and one. Zero total reads as zero."""
        return self.done / self.total if self.total > 0 else 0.0


@dataclass
class Job:
    """One unit of slow work, and the last thing it said about itself."""

    name: str
    progress: Progress = Progress()
    thread: threading.Thread | None = None


class JobRunner:
    """Starts jobs, and hands out the latest snapshot of each.

    The lock covers the job table and every progress replacement. It is held
    only for the assignment, never across the work itself -- a runner that held
    a lock for the length of a ninety-four question fill would make the status
    route wait exactly as long as the thing it was reporting on.
    """

    def __init__(self) -> None:
        self._jobs: dict[str, Job] = {}
        self._lock = threading.Lock()

    def start(
        self,
        key: str,
        name: str,
        work: Callable[[Callable[[int, int], None]], object],
        *,
        total: int = 0,
    ) -> tuple[bool, str]:
        """Begin ``work`` on its own thread, unless this key is already busy.

        ``work`` is handed a reporter to call as it advances; it is the same
        two-argument shape :func:`~pharma_layout.vendor.filler.fill_cache`
        already takes, so a caller passes it straight through rather than
        adapting it.

        Returns whether it started, and why not when it did not. A boolean alone
        would leave the page to guess between "already running" and "refused",
        which are different things to tell somebody.
        """
        with self._lock:
            existing = self._jobs.get(key)
            if existing is not None and existing.progress.running:
                return False, f"{existing.name} is already running."
            self._jobs[key] = Job(
                name=name,
                progress=Progress(running=True, total=total, label=name),
            )

        def report(done: int, count: int) -> None:
            self._replace(key, done=done, total=count)

        def run() -> None:
            try:
                outcome = work(report)
            except Exception as exc:  # noqa: BLE001 - a thread that raises dies silently
                # Caught broadly and on purpose. This runs with nobody above it:
                # an exception here would end the thread with the page still
                # showing a spinner, and the person watching would have no way
                # to learn what happened. The message is shown, never parsed.
                self._finish(key, error=f"{type(exc).__name__}: {exc}")
                return
            self._finish(key, outcome=outcome)

        thread = threading.Thread(target=run, name=f"pharmalayout-{key}", daemon=True)
        with self._lock:
            self._jobs[key].thread = thread
        thread.start()
        return True, ""

    def progress(self, key: str) -> Progress:
        """The latest snapshot, or the idle one for a key that never ran."""
        with self._lock:
            job = self._jobs.get(key)
            return job.progress if job is not None else Progress()

    def _replace(self, key: str, **changes: object) -> None:
        with self._lock:
            job = self._jobs.get(key)
            if job is not None:
                job.progress = replace(job.progress, **changes)  # type: ignore[arg-type]

    def relabel(self, key: str, label: str) -> None:
        """Change what a running job says it is doing.

        The label was fixed at :meth:`start` for the whole run, which is right
        for a job that does one thing. A fill that escalates through a ladder
        of models does several -- "Filling with Haiku" then "Escalating three
        clusters to Sonnet" -- and a page polling ``/fill-status`` needs the
        current step to appear in the label it already reads. Atomic under the
        same lock the counter update takes, so a reader never sees an old
        count against a new label.
        """
        self._replace(key, label=label)

    def _finish(self, key: str, *, outcome: object = None, error: str = "") -> None:
        with self._lock:
            job = self._jobs.get(key)
            if job is None:
                return
            job.progress = replace(
                job.progress,
                running=False,
                finished=True,
                error=error,
                outcome=outcome,
                label="failed" if error else "done",
            )
