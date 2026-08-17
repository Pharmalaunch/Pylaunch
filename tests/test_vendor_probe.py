"""Asking, before the fill starts, whether a lookup route can answer.

The probe's whole value is that it distinguishes failures a person can fix from
failures they cannot, and it earns that by never guessing. Two properties are
defended here above the rest: an installed-but-signed-out Claude Code is
reported as installed, because telling somebody to install software they have is
worse than saying nothing; and the API key never appears in anything the probe
returns, because a key that reaches a log is a key that has to be rotated.
"""

from __future__ import annotations

import subprocess

import pytest

from pharma_layout.vendor.probe import Availability, probe_api, probe_cli

_KEY = "PHARMALAYOUT_TEST_KEY"


class TestTheApiRoute:
    def test_a_set_variable_is_ready(self, monkeypatch: pytest.MonkeyPatch) -> None:
        monkeypatch.setenv(_KEY, "sk-not-a-real-key")
        status = probe_api(key_env=_KEY)
        assert status.availability is Availability.READY
        assert status.usable

    def test_an_unset_variable_names_itself_and_the_remedy(
        self, monkeypatch: pytest.MonkeyPatch
    ) -> None:
        monkeypatch.delenv(_KEY, raising=False)
        status = probe_api(key_env=_KEY)
        assert status.availability is Availability.ABSENT
        assert _KEY in status.detail
        assert _KEY in status.remedy

    def test_a_blank_variable_is_not_a_key(self, monkeypatch: pytest.MonkeyPatch) -> None:
        """An exported-but-empty variable is the shape a half-finished shell
        profile leaves behind. Treating it as set would send the run at the
        endpoint with nothing to authenticate with."""
        monkeypatch.setenv(_KEY, "   ")
        assert probe_api(key_env=_KEY).availability is Availability.ABSENT

    def test_the_key_never_reaches_the_status(self, monkeypatch: pytest.MonkeyPatch) -> None:
        """The status is shown on a page and may be logged. Nothing it carries
        may be the secret it is reporting the presence of."""
        secret = "sk-ant-this-must-not-appear-anywhere"
        monkeypatch.setenv(_KEY, secret)
        status = probe_api(key_env=_KEY)
        assert secret not in f"{status.detail} {status.remedy} {status.version} {status!r}"


class TestTheClaudeCodeRoute:
    def test_an_absent_executable_says_so_and_offers_the_alternatives(
        self, monkeypatch: pytest.MonkeyPatch
    ) -> None:
        monkeypatch.setattr("shutil.which", lambda _name: None)
        status = probe_cli(verify=True)
        assert status.availability is Availability.ABSENT
        assert not status.usable
        assert "cache" in status.remedy

    def test_present_is_not_ready_until_it_has_been_asked(
        self, monkeypatch: pytest.MonkeyPatch
    ) -> None:
        """Without `verify` the probe has learned only that a file exists. It
        says that, and says it has not checked further, rather than reporting a
        readiness nobody established."""
        monkeypatch.setattr("shutil.which", lambda _name: "/somewhere/claude")
        monkeypatch.setattr(
            "subprocess.run", lambda *_a, **_k: _finished(0, "1.2.3 (Claude Code)")
        )
        status = probe_cli()
        assert status.availability is Availability.PRESENT
        assert not status.usable
        assert status.version == "1.2.3 (Claude Code)"

    def test_installed_but_signed_out_stays_present_not_absent(
        self, monkeypatch: pytest.MonkeyPatch
    ) -> None:
        """The distinction the whole enum exists for. A five-second sign-in and
        a software install are different asks, and collapsing them sends
        somebody to the wrong one."""
        monkeypatch.setattr("shutil.which", lambda _name: "/somewhere/claude")
        monkeypatch.setattr(
            "subprocess.run",
            lambda *args, **_k: (
                _finished(0, "1.2.3")
                if "--version" in args[0]
                else _finished(1, "", "not logged in")
            ),
        )
        status = probe_cli(verify=True)
        assert status.availability is Availability.PRESENT
        assert not status.usable
        assert "sign in" in status.remedy

    def test_an_answer_is_ready(self, monkeypatch: pytest.MonkeyPatch) -> None:
        monkeypatch.setattr("shutil.which", lambda _name: "/somewhere/claude")
        monkeypatch.setattr(
            "subprocess.run",
            lambda *args, **_k: _finished(0, "1.2.3" if "--version" in args[0] else "ok"),
        )
        status = probe_cli(verify=True)
        assert status.availability is Availability.READY
        assert status.usable
        assert not status.remedy

    def test_a_hang_is_reported_rather_than_inherited(
        self, monkeypatch: pytest.MonkeyPatch
    ) -> None:
        """A probe that hung would hang the page that called it. The timeout is
        the point of probing separately from filling."""
        monkeypatch.setattr("shutil.which", lambda _name: "/somewhere/claude")

        def timeout(*args, **_kwargs):
            if "--version" in args[0]:
                return _finished(0, "1.2.3")
            raise subprocess.TimeoutExpired(args[0], 90.0)

        monkeypatch.setattr("subprocess.run", timeout)
        status = probe_cli(verify=True)
        assert status.availability is Availability.PRESENT
        assert "no reply" in status.detail

    def test_an_empty_reply_is_not_an_answer(self, monkeypatch: pytest.MonkeyPatch) -> None:
        """Exit zero with nothing on stdout is what a wrapper that swallowed the
        call looks like. Counting it as ready would start ninety-four questions
        against something that answers none of them."""
        monkeypatch.setattr("shutil.which", lambda _name: "/somewhere/claude")
        monkeypatch.setattr(
            "subprocess.run",
            lambda *args, **_k: _finished(0, "1.2.3" if "--version" in args[0] else "  "),
        )
        assert probe_cli(verify=True).availability is Availability.PRESENT

    def test_a_version_that_will_not_answer_is_simply_unstated(
        self, monkeypatch: pytest.MonkeyPatch
    ) -> None:
        monkeypatch.setattr("shutil.which", lambda _name: "/somewhere/claude")
        monkeypatch.setattr("subprocess.run", lambda *_a, **_k: _finished(127, ""))
        assert probe_cli().version == ""


def _finished(code: int, out: str, err: str = "") -> subprocess.CompletedProcess[str]:
    return subprocess.CompletedProcess(args=[], returncode=code, stdout=out, stderr=err)
