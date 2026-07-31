"""Byte-identity across processes, hash seeds, locales, time zones and cwd.

The determinism contract is about the *file*, and the suite tested the model
digest -- an in-memory structure that a rendering bug cannot reach. A digest
that matches while the SVG differs is exactly the failure this is supposed to
catch, so what is compared here is the bytes on disk.

Every dimension varied has a real mechanism behind it:

``PYTHONHASHSEED``
    Set iteration order, which reaches output anywhere a set is iterated
    without sorting.
``TZ``
    A timestamp leaking into the drawing would move with it.
``LC_ALL`` / ``LANG``
    ``str.format`` on a number, ``locale``-aware casing, and any sort that
    falls through to the C library.
working directory
    A path written relative to cwd, or a resource resolved by walking up
    from it.

Each runs in a fresh interpreter, because an in-process re-run shares the hash
seed and the import order and so cannot see any of it.
"""

from __future__ import annotations

import hashlib
import subprocess
import sys
from pathlib import Path

import pytest

pytestmark = pytest.mark.determinism

#: Enough of a run to exercise ingest, derivation, layout and render, driven
#: through the CLI so the comparison covers what a user actually gets.
_ARGV = ("-m", "pharma_layout.cli", "generate")

_ENVIRONMENTS: tuple[tuple[str, dict[str, str]], ...] = (
    ("baseline", {"PYTHONHASHSEED": "0", "TZ": "UTC", "LC_ALL": "C"}),
    ("hash seed", {"PYTHONHASHSEED": "12345", "TZ": "UTC", "LC_ALL": "C"}),
    ("random hash seed", {"PYTHONHASHSEED": "random", "TZ": "UTC", "LC_ALL": "C"}),
    ("time zone", {"PYTHONHASHSEED": "0", "TZ": "Pacific/Kiritimati", "LC_ALL": "C"}),
    (
        "locale",
        {"PYTHONHASHSEED": "0", "TZ": "UTC", "LC_ALL": "en_US.UTF-8", "LANG": "en_US.UTF-8"},
    ),
)


def _digests(out: Path) -> dict[str, str]:
    """Every artifact the run wrote, by filename, as a content hash."""
    return {
        p.name: hashlib.sha256(p.read_bytes()).hexdigest()
        for p in sorted(out.iterdir())
        if p.is_file()
    }


def _run(matrix: Path, out: Path, env: dict[str, str], cwd: Path) -> dict[str, str]:
    proc = subprocess.run(
        [sys.executable, *_ARGV, str(matrix), "--out", str(out), "--non-interactive"],
        capture_output=True,
        text=True,
        cwd=cwd,
        env={"PATH": "/usr/bin:/bin", "HOME": str(out.parent), **env},
        check=False,
    )
    assert proc.returncode == 0, f"run failed under {env}:\n{proc.stdout}\n{proc.stderr}"
    return _digests(out)


class TestCrossProcess:
    def test_the_artifacts_are_identical_under_every_environment(
        self, tmp_path: Path, matrix: Path
    ) -> None:
        baseline: dict[str, str] | None = None
        for i, (label, env) in enumerate(_ENVIRONMENTS):
            got = _run(matrix, tmp_path / f"e{i}", env, cwd=tmp_path)
            assert got, f"{label} produced no artifacts"
            if baseline is None:
                baseline = got
                continue
            differing = sorted(k for k in baseline if baseline[k] != got.get(k))
            assert not differing, f"{label} changed {differing}"
            assert set(got) == set(baseline), f"{label} wrote a different artifact set"

    def test_the_working_directory_does_not_reach_the_output(
        self, tmp_path: Path, matrix: Path
    ) -> None:
        """Run the same job from two unrelated directories."""
        env = dict(_ENVIRONMENTS[0][1])
        here = _run(matrix, tmp_path / "a", env, cwd=Path(__file__).parents[1])
        elsewhere = _run(matrix, tmp_path / "b", env, cwd=tmp_path)
        assert here == elsewhere

    def test_a_second_run_into_a_fresh_directory_matches_the_first(
        self, tmp_path: Path, matrix: Path
    ) -> None:
        """The plain repeatability claim, stated over bytes rather than a digest."""
        env = dict(_ENVIRONMENTS[0][1])
        first = _run(matrix, tmp_path / "one", env, cwd=tmp_path)
        second = _run(matrix, tmp_path / "two", env, cwd=tmp_path)
        assert first == second
