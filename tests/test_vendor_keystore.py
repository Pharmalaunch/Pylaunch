"""Where the API key lives while the page is open (Step 3 §7).

Nothing here writes a key to a file, and nothing here reads one back into a
message. The two things worth testing are the order the sources are consulted
and the shape of what is reported, because a status that carried the value
would put it in every log that recorded the status.
"""

from __future__ import annotations

import pytest

from pharma_layout.vendor import keystore
from pharma_layout.vendor.keystore import KeyStore

#: Captured before the fixture below swaps it for a dictionary. The one test
#: that cares how the value reaches `security` has to call the real thing.
_REAL_STORE_WRITE = keystore._store_write


@pytest.fixture(autouse=True)
def _no_real_keychain(monkeypatch: pytest.MonkeyPatch) -> dict[str, str]:
    """A store in a dict rather than the login keychain.

    A test that wrote to the developer's own keychain would leave something
    behind that no other test could see and no CI machine would have.
    """
    held: dict[str, str] = {}
    monkeypatch.setattr(keystore, "_store_available", lambda: True)
    monkeypatch.setattr(keystore, "_store_read", lambda: held.get("key"))
    monkeypatch.setattr(keystore, "_store_write", lambda v: held.update(key=v))
    monkeypatch.setattr(keystore, "_store_delete", held.clear)
    return held


class TestWhereTheKeyComesFrom:
    def test_an_environment_key_is_used_when_nothing_was_typed(
        self, monkeypatch: pytest.MonkeyPatch
    ) -> None:
        """The terminal route and every CI machine set the variable, and this
        page must not stop working for them."""
        monkeypatch.setenv("ANTHROPIC_API_KEY", "from-the-environment")
        assert KeyStore().resolve() == "from-the-environment"

    def test_a_typed_key_wins_over_the_environment(
        self, monkeypatch: pytest.MonkeyPatch
    ) -> None:
        """Somebody who has just typed one into the page means that one. The
        variable is what the machine was started with; the field is what the
        person in front of it decided a moment ago."""
        monkeypatch.setenv("ANTHROPIC_API_KEY", "from-the-environment")
        store = KeyStore()
        store.accept("just-typed", remember=False)
        assert store.resolve() == "just-typed"

    def test_a_remembered_key_outlives_the_object_that_accepted_it(self) -> None:
        KeyStore().accept("worth-keeping", remember=True)
        assert KeyStore().resolve() == "worth-keeping"

    def test_not_remembering_leaves_nothing_for_the_next_run(
        self, _no_real_keychain: dict[str, str]
    ) -> None:
        KeyStore().accept("this-run-only", remember=False)
        assert _no_real_keychain == {}
        assert KeyStore().resolve() is None

    def test_forgetting_clears_the_session_and_the_machine(self) -> None:
        store = KeyStore()
        store.accept("regrettable", remember=True)
        store.forget()
        assert store.resolve() is None
        assert KeyStore().resolve() is None


class TestWhatItReportsAboutItself:
    def test_the_status_never_carries_the_key(
        self, monkeypatch: pytest.MonkeyPatch
    ) -> None:
        """A status is shown, logged and serialised into the page. A key that
        reached any of those is a key that has to be rotated."""
        monkeypatch.setenv("ANTHROPIC_API_KEY", "sk-secret-do-not-echo")
        store = KeyStore()
        store.accept("sk-also-secret", remember=True)
        rendered = repr(store.status()) + repr(store)
        assert "sk-secret-do-not-echo" not in rendered
        assert "sk-also-secret" not in rendered

    def test_the_status_says_a_key_is_held_without_saying_which(
        self, monkeypatch: pytest.MonkeyPatch
    ) -> None:
        monkeypatch.delenv("ANTHROPIC_API_KEY", raising=False)
        store = KeyStore()
        assert store.status().held is False
        store.accept("anything", remember=False)
        assert store.status().held is True

    def test_it_says_whether_the_machine_can_remember(self) -> None:
        assert KeyStore().status().can_remember is True


class TestTheKeyNeverReachesTheProcessTable:
    def test_the_written_value_is_not_passed_as_an_argument(
        self, monkeypatch: pytest.MonkeyPatch
    ) -> None:
        """`security` takes the password on stdin as well as on the command
        line, and only one of those is invisible to `ps`. This is the same rule
        `require_key` states for this package's own front ends, applied to the
        one place it shells out with a secret in hand."""
        seen: dict[str, object] = {}

        def _run(command, **kwargs):
            seen["command"] = command
            seen["input"] = kwargs.get("input")
            class _Done:
                returncode = 0
                stdout = ""
                stderr = ""
            return _Done()

        monkeypatch.setattr(keystore.subprocess, "run", _run)
        _REAL_STORE_WRITE("sk-must-not-appear-in-argv")
        assert "sk-must-not-appear-in-argv" not in " ".join(seen["command"])
        assert "sk-must-not-appear-in-argv" in str(seen["input"])
