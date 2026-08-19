"""Whether a lookup route is available, asked before it is needed.

The filler has two transports and neither of them can say, in advance, whether
it will work. The API route needs a key in the environment. The Claude Code
route needs the executable installed *and* signed in -- and those are two
different failures with two different remedies, which a single "it did not
work" would collapse into one.

**Asked before the run, not discovered during it.** A page that offers a button
and then fails on the ninety-fourth context has wasted somebody's afternoon; one
that reports up front what it can and cannot do lets them fix it or choose the
other route. That is the whole reason this module exists separately from the
transports it probes.

**Presence is cheap; readiness is not.** ``claude --version`` costs a process
spawn and answers "is it installed". Whether it is *authenticated* can only be
learned by asking it something, which costs a real round trip against somebody's
subscription -- so :func:`probe_cli` does that only when asked to, and callers
that just want to know whether to show the option do not pay for it.

Nothing here decides anything. It reports, and the caller chooses.
"""

from __future__ import annotations

import os
import shutil
import subprocess
from dataclasses import dataclass
from enum import Enum
from typing import Final

__all__ = [
    "KEY_ENV",
    "Availability",
    "RouteStatus",
    "probe_api",
    "probe_cli",
]

#: Where the API route looks for its key. Here rather than in either caller,
#: because a second spelling would be a flag that reads a variable nobody sets
#: -- and the two front ends must agree about which one to tell somebody to
#: export.
KEY_ENV: Final = "ANTHROPIC_API_KEY"

#: What the probe says to Claude when it is checking authentication rather than
#: asking a real question. Short on purpose: the answer is discarded, only the
#: exit status matters, and a longer prompt would spend somebody's tokens to
#: learn the same bit.
_PING: Final = "Reply with exactly: ok"

#: How long the probe waits. Far shorter than the filler's own timeout -- a
#: route that cannot answer a two-word prompt in this long is not a route worth
#: starting ninety-four questions over.
_VERSION_TIMEOUT: Final = 15.0
_PING_TIMEOUT: Final = 90.0

#: How each place a key can come from is worded for somebody reading the panel.
#: A route that works still says which one, because "ready" over a key the
#: person forgot they stored is a surprise waiting for the invoice.
_SOURCE_DETAIL: Final = {
    "typed": "A key was entered on this page. It is held for this run only.",
    "remembered": "A key is stored in this machine's keychain.",
    "environment": f"{KEY_ENV} is set.",
}


class Availability(Enum):
    """What a route can do right now.

    ``PRESENT`` is deliberately distinct from ``READY``: an installed but
    signed-out Claude Code is a five-second fix, and telling somebody it is
    "not available" would send them installing software they already have.
    """

    READY = "ready"
    PRESENT = "present"
    ABSENT = "absent"


@dataclass(frozen=True, slots=True)
class RouteStatus:
    """One route, and what a person should be told about it."""

    route: str
    availability: Availability
    #: One sentence stating what was found. Shown, never parsed.
    detail: str
    #: What to do about it, where there is something to do. Empty when the
    #: route is ready, because a remedy for a working thing is noise.
    remedy: str = ""
    #: The version string, where the route could be made to state one.
    version: str = ""

    @property
    def usable(self) -> bool:
        return self.availability is Availability.READY


def probe_cli(*, executable: str = "claude", verify: bool = False) -> RouteStatus:
    """Whether the Claude Code route can answer a lookup.

    Two questions, and the second is optional because it is not free. Is the
    executable on PATH -- a lookup on the filesystem. Will it answer -- a real
    round trip, which costs tokens against whatever subscription installed it,
    so it happens only when ``verify`` asks for it.

    Without ``verify`` a present executable is reported ``PRESENT`` rather than
    ``READY``. That is the honest answer: installed is not signed in, and a
    caller that claimed otherwise would be guessing on somebody else's behalf.
    """
    found = shutil.which(executable)
    if found is None:
        return RouteStatus(
            route="cli",
            availability=Availability.ABSENT,
            detail=f"{executable} is not on PATH.",
            remedy="Install Claude Code, or fill the vendor cache another way: "
            "supply an existing cache file, or use the API route.",
        )

    version = _version(found)
    if not verify:
        return RouteStatus(
            route="cli",
            availability=Availability.PRESENT,
            detail=f"{executable} found at {found}.",
            remedy="Whether it is signed in has not been checked.",
            version=version,
        )

    answered, problem = _ping(found)
    if answered:
        return RouteStatus(
            route="cli",
            availability=Availability.READY,
            detail=f"{executable} answered; no API key needed.",
            version=version,
        )
    return RouteStatus(
        route="cli",
        availability=Availability.PRESENT,
        detail=f"{executable} is installed but did not answer: {problem}",
        remedy=f"Run `{executable}` once in a terminal and sign in, then try again.",
        version=version,
    )


def probe_api(*, key_env: str, source: str = "", can_ask: bool = False) -> RouteStatus:
    """Whether the API route has a key to use.

    Presence is the whole check. Calling the endpoint to find out whether the
    key is valid would spend money to learn something the first real context
    learns anyway, and the failure it would catch -- a wrong key -- reads
    identically to the one reported here.

    ``source`` is what a key store already resolved, where one is in play: the
    page can hold a key that was typed into it or remembered by the machine, and
    neither is in this process's environment. Named rather than passed as a
    boolean because the answer is shown -- somebody looking at a route that
    works wants to know which of the three the machine is about to use, and
    somebody looking at one that does not needs the remedy for their own case.

    ``can_ask`` says whether the caller has somewhere to put the answer. The
    page does and the terminal does not, and the difference decides whether a
    missing key is PRESENT or ABSENT -- see the branch below for why that is
    not a cosmetic distinction.

    The value is never read into the status, logged or returned, whichever
    source it came from. A key that reaches a log is a key that has to be
    rotated.
    """
    if source:
        return RouteStatus(
            route="api",
            availability=Availability.READY,
            detail=_SOURCE_DETAIL.get(source, f"A key is set ({source})."),
        )
    value = os.environ.get(key_env, "").strip()
    if value:
        return RouteStatus(
            route="api",
            availability=Availability.READY,
            detail=f"{key_env} is set.",
        )
    if can_ask:
        # PRESENT rather than ABSENT, for the reason the two are distinguished
        # at all: a caller that can ask for a key is one keystroke from ready,
        # and telling it the route is unavailable sends somebody to a terminal
        # to export a variable they could have typed where they are standing.
        # The caller that cannot ask still gets ABSENT below, because for it
        # the difference is not one keystroke but a restart.
        return RouteStatus(
            route="api",
            availability=Availability.PRESENT,
            detail="No API key yet.",
            remedy="Enter one on this page, or export "
            f"{key_env} before starting it.",
        )
    return RouteStatus(
        route="api",
        availability=Availability.ABSENT,
        detail=f"{key_env} is not set.",
        remedy=f"Export {key_env} in the environment this runs in. "
        "The key is never passed as a flag -- a flag reaches the shell history, "
        "the process table and any log that records the invocation.",
    )


def _version(executable: str) -> str:
    """What the executable calls itself, or empty if it will not say."""
    try:
        finished = subprocess.run(
            [executable, "--version"],
            capture_output=True,
            text=True,
            timeout=_VERSION_TIMEOUT,
            check=False,
        )
    except (OSError, subprocess.SubprocessError):
        return ""
    return finished.stdout.strip().splitlines()[0] if finished.returncode == 0 else ""


def _ping(executable: str) -> tuple[bool, str]:
    """Ask the smallest real question there is, and report whether it landed."""
    try:
        finished = subprocess.run(
            [executable, "-p", _PING],
            capture_output=True,
            text=True,
            timeout=_PING_TIMEOUT,
            check=False,
        )
    except subprocess.TimeoutExpired:
        return False, f"no reply within {_PING_TIMEOUT:.0f}s"
    except (OSError, subprocess.SubprocessError) as exc:
        return False, str(exc)[:120]
    if finished.returncode != 0:
        return False, (finished.stderr.strip() or f"exit {finished.returncode}")[:120]
    return bool(finished.stdout.strip()), "it replied with nothing"
