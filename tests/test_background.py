"""Slow work run off the request thread, and what a page is told about it.

One property matters above the rest: a job that dies must say so. A worker
thread that raises ends silently, and a page still polling would show a
progress bar that never moves and a person no way to learn why -- so the
failure has to reach the snapshot, which is the only channel a thread has back
to a reader.
"""

from __future__ import annotations

import threading

from pharma_layout.background import JobRunner, Progress


def _wait(runner: JobRunner, key: str, *, timeout: float = 5.0) -> Progress:
    """Block until the job ends, so the assertions read a settled snapshot."""
    done = threading.Event()

    def watch() -> None:
        while not runner.progress(key).finished:
            done.wait(0.01)
        done.set()

    watcher = threading.Thread(target=watch, daemon=True)
    watcher.start()
    watcher.join(timeout)
    return runner.progress(key)


class TestReporting:
    def test_a_job_that_never_ran_is_idle_rather_than_missing(self) -> None:
        """A page polling a key nothing was started under gets a blank, not an
        error. It is the state before the button was pressed."""
        progress = JobRunner().progress("nothing")
        assert not progress.running
        assert not progress.finished
        assert progress.fraction == 0.0

    def test_progress_reaches_the_snapshot(self) -> None:
        runner = JobRunner()
        seen: list[float] = []

        def work(report):
            for done in (1, 2, 3, 4):
                report(done, 4)
                seen.append(runner.progress("k").fraction)
            return "finished"

        started, why = runner.start("k", "counting", work, total=4)
        assert started and not why
        final = _wait(runner, "k")
        assert final.finished and not final.running
        assert final.done == 4 and final.total == 4
        assert final.outcome == "finished"
        assert seen == [0.25, 0.5, 0.75, 1.0]

    def test_the_fraction_of_nothing_is_zero_not_an_error(self) -> None:
        """A fill with no pending contexts has a total of zero. Dividing by it
        is the obvious way to turn an already-complete job into a crash."""
        assert Progress(total=0, done=0).fraction == 0.0


class TestFailure:
    def test_a_raising_job_reports_instead_of_dying_silently(self) -> None:
        """The reason the catch is broad. Without it the thread ends, the
        snapshot says `running` forever, and the page waits on nothing."""
        runner = JobRunner()

        def explode(_report):
            msg = "the transport refused"
            raise RuntimeError(msg)

        assert runner.start("k", "asking", explode)[0]
        final = _wait(runner, "k")
        assert final.finished and not final.running
        assert "RuntimeError" in final.error
        assert "the transport refused" in final.error

    def test_the_failure_is_shown_rather_than_swallowed(self) -> None:
        runner = JobRunner()
        runner.start("k", "asking", lambda _r: 1 // 0)
        assert "ZeroDivisionError" in _wait(runner, "k").error


class TestOneAtATime:
    def test_a_second_start_is_refused_and_says_why(self) -> None:
        """Two fills against one cache would be two writers on one file. The
        refusal names the job already running rather than queueing behind it --
        a queue lets somebody press twice and wait twice for no extra answers.
        """
        runner = JobRunner()
        release = threading.Event()
        runner.start("k", "the first one", lambda _r: release.wait(5))
        started, why = runner.start("k", "the second one", lambda _r: None)
        assert not started
        assert "the first one" in why
        release.set()
        _wait(runner, "k")

    def test_a_finished_job_can_be_started_again(self) -> None:
        """Resuming after an interruption is the normal case: answers already
        received are in the cache, and starting again asks only for the rest."""
        runner = JobRunner()
        runner.start("k", "first", lambda _r: "a")
        _wait(runner, "k")
        started, why = runner.start("k", "second", lambda _r: "b")
        assert started and not why
        assert _wait(runner, "k").outcome == "b"

    def test_two_keys_do_not_block_one_another(self) -> None:
        runner = JobRunner()
        release = threading.Event()
        runner.start("a", "slow", lambda _r: release.wait(5))
        assert runner.start("b", "quick", lambda _r: "done")[0]
        assert _wait(runner, "b").outcome == "done"
        release.set()
        _wait(runner, "a")
