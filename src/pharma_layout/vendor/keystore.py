"""Where the API key lives while the page is open, and where it does not.

The page exists because a command line is a wall, and telling somebody to
export a variable before they may use it puts the same wall one step further
back. So the key can be typed into the page. What that must not turn into is a
key on disk in a file this program can open by itself.

**Two places, and there is no useful third.** The key is held in memory for as
long as the process runs, and -- only if asked -- in the operating system's own
credential store. A key encrypted into a file the program can decrypt unaided is
a key stored beside its own lock: whatever can read the file can read the
material that opens it, so the encryption buys nothing and spends the word. The
OS store differs in the one way that matters -- the material that opens it is
held by the system, tied to the login, and never written by this program.

**Three sources, in the order a person would expect.** A key typed into the page
this run is what the person in front of the machine decided a moment ago, so it
wins. A remembered one is what they decided on an earlier run. The environment
variable is what the machine was started with, and it is consulted last but
never removed: the terminal route and every CI machine set it, and this module
appearing must not stop those working.

**Nothing here returns the key into a message.** :class:`KeyStatus` says whether
one is held and where it came from, and that is all it can say, because a status
is shown, logged, and serialised into the page. The same reasoning governs the
one place this shells out with a secret in hand: ``security`` accepts the value
on stdin as well as in ``argv``, and only one of those is invisible to ``ps``.
"""

from __future__ import annotations

import os
import platform
import shutil
import subprocess
from dataclasses import dataclass
from typing import Final

# ``KEY_ENV`` is imported rather than spelled again: the two front ends and this
# module must not disagree about which variable a person is told to export.
from pharma_layout.vendor.probe import KEY_ENV

__all__ = [
    "KEY_ENV",
    "KeyStatus",
    "KeyStore",
]

#: How the login keychain names this program's entry. A service name rather than
#: a file path, because the store is the OS's and its layout is not ours.
_SERVICE: Final = "pharmalayout"
_ACCOUNT: Final = "anthropic-api-key"

#: Long enough for a keychain that is unlocked, short enough that a locked one
#: reports "no" rather than hanging the page behind a dialog nobody asked for.
_TIMEOUT: Final = 10.0

#: Where the key was found, for a status that must not carry the key itself.
TYPED: Final = "typed"
REMEMBERED: Final = "remembered"
ENVIRONMENT: Final = "environment"


@dataclass(frozen=True, slots=True)
class KeyStatus:
    """Whether a key is available, and from where. Never what it is."""

    held: bool
    #: One of the three source constants, or empty where nothing was found.
    source: str = ""
    #: Whether this machine has a credential store to remember one in.
    can_remember: bool = False
    #: Whether one is currently remembered, so the page can offer to forget it.
    remembered: bool = False


def _store_available() -> bool:
    """Whether this machine has a credential store this module can drive.

    macOS only for now, and stated as a fact rather than a stub: a Windows path
    written here could not be run on the machine that wrote it, and unverified
    code that handles a credential is worse than an honest absence. Where this
    is false the key is held for the run and asked for again on the next one,
    which is the safe half of the behaviour rather than a broken version of it.
    """
    return platform.system() == "Darwin" and shutil.which("security") is not None


def _store_read() -> str | None:
    """The remembered key, or ``None`` where there is not one.

    A non-zero exit is the ordinary way this says "nothing stored", so it is not
    an error here. A locked keychain also lands here, and reporting no key is
    the right answer for it: the page then asks, which works, where a raised
    error would only say that something went wrong somewhere.
    """
    if not _store_available():
        return None
    finished = subprocess.run(
        ["security", "find-generic-password", "-s", _SERVICE, "-a", _ACCOUNT, "-w"],
        capture_output=True,
        text=True,
        timeout=_TIMEOUT,
        check=False,
    )
    if finished.returncode != 0:
        return None
    return finished.stdout.strip() or None


def _store_write(value: str) -> None:
    """Remember the key on this machine, without it passing through ``argv``.

    ``security`` takes the value after ``-w`` or, with ``-w`` left bare, from
    stdin -- and it asks twice, so the value is sent twice. The command line
    carries the service and account names and nothing else, which is the whole
    point: ``ps`` shows the invocation to every process on the machine.
    """
    if not _store_available():
        return
    subprocess.run(
        ["security", "add-generic-password", "-U", "-s", _SERVICE, "-a", _ACCOUNT, "-w"],
        input=f"{value}\n{value}\n",
        capture_output=True,
        text=True,
        timeout=_TIMEOUT,
        check=False,
    )


def _store_delete() -> None:
    """Forget the key on this machine. Absent is the wanted state, not an error."""
    if not _store_available():
        return
    subprocess.run(
        ["security", "delete-generic-password", "-s", _SERVICE, "-a", _ACCOUNT],
        capture_output=True,
        text=True,
        timeout=_TIMEOUT,
        check=False,
    )


class KeyStore:
    """The API key for this run, and whether the machine remembers it.

    Held on the instance rather than in a module global so a test -- and a
    second server in the same process -- cannot inherit a key from the last one.
    """

    __slots__ = ("_typed",)

    def __init__(self) -> None:
        self._typed: str | None = None

    def __repr__(self) -> str:
        """Deliberately says whether, never what: a repr reaches tracebacks."""
        return f"KeyStore(held={self.resolve() is not None})"

    def accept(self, key: str, *, remember: bool) -> None:
        """Take a key typed into the page, and optionally hand it to the OS.

        An empty or blank value is a clearing rather than a key: a field
        submitted empty is somebody wanting the one they had gone, and storing
        it would leave a key that is present, useless, and reported as ready.
        """
        value = key.strip()
        if not value:
            self.forget()
            return
        self._typed = value
        if remember:
            _store_write(value)

    def forget(self) -> None:
        """Drop the key from this run and from the machine."""
        self._typed = None
        _store_delete()

    def resolve(self) -> str | None:
        """The key to use, or ``None`` where no source has one."""
        return self._typed or _store_read() or os.environ.get(KEY_ENV, "").strip() or None

    def status(self) -> KeyStatus:
        """What the page may be told: whether, from where, and what it may offer."""
        remembered = _store_read()
        if self._typed:
            source = TYPED
        elif remembered:
            source = REMEMBERED
        elif os.environ.get(KEY_ENV, "").strip():
            source = ENVIRONMENT
        else:
            source = ""
        return KeyStatus(
            held=bool(source),
            source=source,
            can_remember=_store_available(),
            remembered=remembered is not None,
        )
