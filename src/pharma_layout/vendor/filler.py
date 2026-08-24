"""Filling the vendor cache (Step 3 §7).

This is the only thing in the package that talks to the outside world, and it is
deliberately a *separate tool* from the generator. `pylaunch generate` reads the
cache and never writes it; this writes the cache and never draws anything. Two
programs, one file between them, and the boundary is what lets the same drugs
list produce the same factory tomorrow.

**What it asks, and what it accepts.** §7.4's prompt, filled from one §6
cluster's seven axes. The reply must be strict JSON: an array of exactly two
objects, ranked, each carrying §7.3's nine fields. Anything else is retried and
then recorded as a failure -- never patched up, never half-read. A model name
invented to fill a gap is worse than a gap, because a gap is visible.

**Temperature zero, and asked once.** §7.4 asks for a deterministic call and
§7.2 for a cache; together they mean a cluster is answered once, ever, and
every later run reads the answer rather than re-asking. The cache file is the
record: plain sorted JSON, one entry per cluster, stamped with where it came
from and when, so a reviewer can see what was quoted and correct it by hand.

**The transport is injected**, and there are two of them. One speaks the
Anthropic Messages API over the standard library and needs an API key; the other
shells out to the Claude Code CLI, which is already authenticated by whatever
subscription installed it and needs no key at all. They answer the same prompt
and produce the same cache, so which one a site can afford is not a question the
rest of the package has to know about. A test passes a function that returns a
fixed string, and a future filler could pass one that reads a vendor's price
list.
"""

from __future__ import annotations

import json
import subprocess
import threading
import time
import urllib.error
import urllib.request
from collections.abc import Callable, Iterable
from concurrent.futures import ThreadPoolExecutor
from dataclasses import dataclass, field
from datetime import UTC, datetime
from decimal import Decimal
from pathlib import Path
from typing import Any, Final

from pharma_layout.errors import MatrixError
from pharma_layout.vendor.capability import as_json, capability_of
from pharma_layout.vendor.clusters import Cluster
from pharma_layout.vendor.model import answered
from pharma_layout.vendor.prompt import PROMPT

# Re-exported, not used here: `REQUIRED_FIELDS` is part of this module's
# published surface -- the schema a reply must satisfy is what callers and tests
# ask this module about -- and moving it to `reply.py` for the line budget must
# not move it out of `filler`'s namespace.
from pharma_layout.vendor.reply import REQUIRED_FIELDS
from pharma_layout.vendor.reply import parse as _parse
from pharma_layout.vendor.reply import scale_refusal as _scale_refusal
from pharma_layout.vendor.vendors import VendorCache

__all__ = [
    "REQUIRED_FIELDS",
    "SEARCHING_TRANSPORTS",
    "SEARCH_MARK",
    "TRANSPORTS",
    "FillReport",
    "SearchAdvice",
    "Transport",
    "anthropic_transport",
    "claude_cli_transport",
    "fill_cache",
    "prompt_for",
    "recommend_search",
    "require_key",
    "verify",
]

#: A transport takes one prompt and returns the model's reply, as text.
Transport = Callable[[str], str]

#: §7.5 -- how many times a malformed or failed call is retried before the
#: context is recorded as unanswered.
MAX_ATTEMPTS: Final = 3
#: How many contexts to ask at once. Each call waits on a remote model rather
#: than working, so concurrency is nearly free; the ceiling is politeness to
#: whatever is answering, not any limit here.
DEFAULT_WORKERS: Final = 6
#: Seconds between attempts, doubling. Short: this is a slow batch job already
#: and a stuck context should surface rather than stall the run.
BACKOFF_SECONDS: Final = 2.0



_ENDPOINT: Final = "https://api.anthropic.com/v1/messages"
_API_VERSION: Final = "2023-06-01"
#: The reply ceiling for the API route. Two records need a few hundred
#: tokens; the rest is headroom for the model to think before it writes
#: them, because thinking is on by default on the current models and is
#: spent from this same budget. Sized for the JSON alone, the budget is
#: gone before the JSON starts and the reply arrives truncated -- which
#: `_parse` correctly refuses and `fill_cache` correctly retries, so a
#: ceiling too low is paid for twice and still files nothing.
_MAX_TOKENS: Final = 8000


@dataclass(slots=True)
class FillReport:
    """What one fill run did, in enough detail to re-run only what failed."""

    asked: int = 0
    filled: int = 0
    reused: int = 0
    failed: list[tuple[str, str]] = field(default_factory=list)


def prompt_for(cluster: Cluster, stage: str = "", scale: str = "") -> str:
    """§7.4's prompt, filled from one §6 cluster.

    **The scale line is an addition to §7.4's template, and a deliberate one.**
    As published, the prompt says what the operation is but never how much of it
    there is, so a lookup cannot tell a 33,000-vial-a-day commercial line from a
    pilot plant. Measured on the tracked chain, that produced benchtop QC
    instruments for inline inspection steps -- correctly rated at twenty vials an
    hour, and correctly sized by §8 at a hundred and thirty-one machines. The
    arithmetic was right and the equipment was wrong. §7.4 introduces its
    wording as "a suitable template" rather than a fixed string, so the scale is
    stated and the deviation recorded here.
    """
    return PROMPT.format(
        manufacturing_stage=stage or "not stated",
        equipment_category=cluster.category,
        sterile_boundary=cluster.sterile or "not stated",
        product_contact=cluster.contact or "not stated",
        cleaning=cluster.cleaning or "not stated",
        containment=cluster.containment or "not stated",
        utilities=cluster.utilities or "not stated",
        cleanroom=cluster.cleanroom or "not stated",
        automation=cluster.automation or "not stated",
        scale=scale or "not stated",
    )


def anthropic_transport(model: str, api_key: str, *, timeout: float = 120.0) -> Transport:
    """A transport speaking the Anthropic Messages API over the stdlib.

    No SDK, so the package gains no dependency for a tool most runs never
    invoke.

    **Nothing here pins the sampler, because nothing can.** §7.4 asks for a
    repeatable call and this route used to answer that with ``temperature: 0``,
    but the sampling parameters were removed from the current models and a
    request still carrying one is refused outright -- so the pin that bought
    repeatability now buys no answer at all. The repeatability §7.4 is after
    survives the loss: a context is asked exactly once and the reply is filed,
    so what a re-run reads is the cache, not the model. That is the same
    guarantee the CLI route has always had, and it is the one the digest
    records.
    """

    def send(prompt: str) -> str:
        payload = json.dumps({
            "model": model,
            "max_tokens": _MAX_TOKENS,
            "messages": [{"role": "user", "content": prompt}],
        }).encode("utf-8")
        request = urllib.request.Request(
            _ENDPOINT,
            data=payload,
            headers={
                "content-type": "application/json",
                "x-api-key": api_key,
                "anthropic-version": _API_VERSION,
            },
        )
        with urllib.request.urlopen(request, timeout=timeout) as response:
            body = json.loads(response.read().decode("utf-8"))
        blocks = body.get("content", [])
        return "".join(block.get("text", "") for block in blocks if block.get("type") == "text")

    return send


def claude_cli_transport(
    model: str | None = None,
    *,
    timeout: float = 300.0,
    executable: str = "claude",
    search: bool = False,
) -> Transport:
    """A transport that shells out to the Claude Code CLI.

    The CLI carries its own credentials, so a site with a subscription and no
    API budget can still fill a cache. Headless mode (`-p`) prints the reply and
    exits; nothing interactive, nothing left running.

    No temperature knob is exposed here, so this route cannot promise the
    bit-for-bit repeatability the API route does. It does not need to: the cache
    is what makes a run repeatable, and a context is asked exactly once.

    **``search`` decides whether the answer is recalled or looked up.** Without
    it the CLI has no web access, so a model name is whatever the model
    remembers -- which is why 109 of the tracked cache's 188 names carry no
    digit at all, and a model number usually has one. With it, the same prompt
    can reach a manufacturer's own page and quote an orderable model and a
    source. It costs a search and a read per context, so it is a decision rather
    than a default, and it is stamped into the entry either way: a reviewer
    reading a price months later needs to know whether it was recalled or found.

    Both flags are passed. ``--tools`` puts WebSearch in the session's tool set
    and ``--allowedTools`` permits it without a prompt; either alone leaves the
    CLI reporting that it has no web access, which is how this was first
    measured to be off.
    """

    def send(prompt: str) -> str:
        command = [executable, "-p", prompt]
        if search:
            command += ["--tools", "WebSearch", "--allowedTools", "WebSearch"]
        if model:
            command[1:1] = ["--model", model]
        finished = subprocess.run(
            command,
            capture_output=True,
            text=True,
            # `-p` takes its prompt in argv, not on stdin, so the child needs
            # none. Left inherited, a nested run -- a fill launched from inside
            # a `claude` session, which is a common shape here -- had its child
            # wait three seconds for input that never came and exit 1 with
            # "Warning: no stdin data received in 3s, proceeding without it".
            # The warning itself named the fix.
            stdin=subprocess.DEVNULL,
            timeout=timeout,
            check=False,
        )
        if finished.returncode != 0:
            msg = f"claude exited {finished.returncode}: {finished.stderr.strip()[:200]}"
            raise OSError(msg)
        return finished.stdout

    return send


#: The two ways to answer a context, by name. The CLI route is first because it
#: needs no key, which is the more common situation.
TRANSPORTS: Final = ("cli", "api")

#: The transports that can be asked to read the web, as opposed to recall.
#: Claude Code carries a browsing tool and can be given ``WebSearch``; the API
#: route as this package calls it declares no tool at all, so a search asked for
#: over it is dropped rather than honoured. Stated once because two places need
#: it -- the page, which shows the checkbox, and the handler, which decides the
#: flag -- and the two disagreeing shows a ticked box whose answer comes back
#: recalled, which is the one outcome the stamp exists to make visible.
SEARCHING_TRANSPORTS: Final = ("cli",)


def _ask(
    cluster: Cluster,
    transport: Transport,
    stage: str,
    scale: str = "",
    demand_per_day: Decimal | None = None,
) -> tuple[list[dict[str, Any]], str]:
    """One cluster, retried per §7.5. Returns the models, or the last error.

    A reply that parses can still be refused. §7.4 asks for equipment matched to
    the production scale, and an answer naming a machine that would take dozens
    of units has not answered the question -- so it is retried the same way a
    malformed reply is, with the reason appended. What the retry adds is the
    arithmetic: the first ask states the scale in words, and the second states
    how many machines the last answer implied.
    """
    prompt = prompt_for(cluster, stage, scale)
    problem = ""
    for attempt in range(MAX_ATTEMPTS):
        try:
            records = _parse(transport(prompt))
            refusal = _scale_refusal(records, demand_per_day)
            if not refusal:
                return records, ""
            problem = f"scale: {refusal}"
            prompt = (
                f"{prompt_for(cluster, stage, scale)}\n\n"
                f"The previous answer was refused. {refusal}"
            )
        except (
            ValueError,
            KeyError,
            TypeError,
            urllib.error.URLError,
            OSError,
            subprocess.SubprocessError,
        ) as exc:
            problem = f"{type(exc).__name__}: {exc}"
            if attempt + 1 < MAX_ATTEMPTS:
                time.sleep(BACKOFF_SECONDS * (attempt + 1))
    return [], problem


def fill_cache(
    clusters: Iterable[Cluster],
    cache_path: Path,
    transport: Transport,
    *,
    model_name: str = "unknown",
    stages: dict[str, str] | None = None,
    scales: dict[str, str] | None = None,
    demands: dict[str, Decimal] | None = None,
    refresh: bool = False,
    workers: int = DEFAULT_WORKERS,
    progress: Callable[[int, int], None] | None = None,
) -> FillReport:
    """Answer every §6 cluster the cache does not already hold.

    Reuse is the default and refresh is explicit, because a re-quote changes
    prices, which changes machine counts, which changes room sizes, which
    changes every coordinate on the drawing. That should be something a person
    decided, not something a rerun did.

    ``demands`` is the daily volume each cluster has to carry, and is what makes
    the scale gate possible: ``scales`` states the production scale in words for
    the prompt to read, and this states it as a number for the answer to be
    checked against. A cluster absent from it is answered ungated, because the
    gate needs a figure to compare with rather than one to assume.

    **Asked concurrently.** The clusters are independent questions -- nothing
    one answer says changes another -- and each call spends its twenty seconds
    waiting on a remote model rather than working. Asking them one at a time
    made a ninety-four cluster fill a half-hour job for no reason. Threads
    rather than processes because the work is entirely I/O.
    """
    existing = json.loads(cache_path.read_text("utf-8")) if cache_path.is_file() else {}
    report = FillReport()
    stages = stages or {}
    scales = scales or {}
    demands = demands or {}
    lock = threading.Lock()

    pending = []
    for cluster in clusters:
        # The same question `vendors.missing_contexts` asks, and it has to be:
        # the two disagreeing is a fill that reports a cluster missing and then
        # reuses it, which is how a migrated cache stayed unrepairable through
        # a `--fill` that said it had work to do.
        if answered(existing.get(cluster.key)) and not refresh:
            report.reused += 1
        else:
            pending.append(cluster)

    def answer(cluster: Cluster) -> tuple[Cluster, list[dict[str, Any]], str]:
        models, problem = _ask(
            cluster,
            transport,
            stages.get(cluster.key, ""),
            scales.get(cluster.key, ""),
            demands.get(cluster.key),
        )
        return cluster, models, problem

    with ThreadPoolExecutor(max_workers=max(1, workers)) as pool:
        for cluster, models, problem in pool.map(answer, pending):
            with lock:
                report.asked += 1
                if not models:
                    report.failed.append((cluster.key, problem))
                else:
                    existing[cluster.key] = _entry(cluster, models, model_name)
                    report.filled += 1
                # Written after every answer, not at the end: a batch of
                # ninety-four calls that dies on the ninetieth should not
                # throw away eighty-nine.
                _write(cache_path, existing)
                if progress:
                    progress(report.asked, len(pending))

    _write(cache_path, existing)
    return report



#: What a stamp says when the answer was looked up rather than recalled. Written
#: into the entry's ``source`` so a reviewer months later can tell the two
#: apart, and read back by :func:`recommend_search` so a top-up matches the
#: cache it is topping up.
SEARCH_MARK: Final = "web search"


@dataclass(frozen=True, slots=True)
class SearchAdvice:
    """Whether to look answers up, and the reason to show for it."""

    use: bool
    reason: str


def recommend_search(cache_path: Path, *, refresh: bool) -> SearchAdvice:
    """Whether this fill should reach the web, decided from the file.

    Not a preference and not a guess -- three readings of what is actually
    being asked for:

    **A re-quote wants fresher data**, and recall is not fresher. Somebody who
    presses re-fetch is asking for what the market says now; answering from
    memory would replace the cache with the same class of answer it already
    held, at the cost of every downstream figure moving.

    **A first fill is the one chance at a real model number.** There is nothing
    to be consistent with yet, and the specificity gap is measurable: without
    search, 109 of the tracked cache's 188 model names carry no digit, and a
    model number usually has one.

    **A top-up matches what it is topping up.** A cache half looked-up and half
    recalled is a cache nobody can reason about -- two rows would carry the same
    kind of stamp and mean different things. So the existing entries decide, and
    the answer is readable from their own provenance rather than remembered by
    whoever ran the first fill.

    Every case is overridable. This is what the page should offer, not what it
    should enforce.
    """
    if refresh:
        return SearchAdvice(
            use=True,
            reason="Re-fetching asks what the market says now, and an answer from "
            "memory is not fresher than the one already held.",
        )
    if not cache_path.is_file():
        return SearchAdvice(
            use=True,
            reason="Nothing is cached yet, so this is the one pass that decides "
            "whether the models are named specifically enough to price.",
        )
    try:
        entries = json.loads(cache_path.read_text("utf-8"))
    except (OSError, ValueError):
        return SearchAdvice(
            use=True,
            reason="The cache could not be read, so it is being filled as if new.",
        )
    stamps = [str(e.get("source", "")) for e in entries.values() if isinstance(e, dict)]
    if not stamps:
        return SearchAdvice(use=True, reason="The cache holds no answers yet.")
    looked_up = sum(1 for stamp in stamps if SEARCH_MARK in stamp)
    if looked_up * 2 >= len(stamps):
        return SearchAdvice(
            use=True,
            reason=f"{looked_up} of {len(stamps)} cached answers were looked up, "
            "so the new ones are too -- a cache half found and half recalled is "
            "one nobody can reason about.",
        )
    return SearchAdvice(
        use=False,
        reason=f"{len(stamps) - looked_up} of {len(stamps)} cached answers were "
        "recalled rather than looked up, so these match them. Re-fetch everything "
        "to move the whole file to looked-up answers.",
    )


def _entry(cluster: Cluster, models: list[dict[str, Any]], model_name: str) -> dict[str, Any]:
    return {
        "source": model_name,
        "fetched": datetime.now(UTC).date().isoformat(),
        # §1A -- the capability map of the fill that produced this answer.
        # Recorded rather than derived at read time: A20 asks what the run that
        # produced these answers did, and that run is over by the time anything
        # reads them.
        "capability": as_json(capability_of(model_name)),
        "asked": {
            "equipment_category": cluster.category,
            "sterile_boundary": cluster.sterile,
            "product_contact": cluster.contact,
            "cleaning": cluster.cleaning,
            "containment": cluster.containment,
            "utilities": cluster.utilities,
            "cleanroom": cluster.cleanroom,
            # §6's eighth axis. `asked` is what the entry says the question was,
            # and it listed seven while `prompt_for` had stated eight since
            # Stage C5 -- so a reader comparing the two could not see which
            # automation tier the answer belongs to.
            "automation": cluster.automation,
        },
        # `automation_stated` is what tells a later run this answer was judged
        # against a stated automation architecture. `migrate` stamps it `False`
        # on an entry it carries forward as a candidate, and `missing_contexts`
        # reads it -- so a fill has to set it, or a migrated cache is missing
        # for ever and can only be replaced wholesale.
        "models": [{**model, "automation_stated": True} for model in models],
    }


def _write(path: Path, entries: dict[str, Any]) -> None:
    """Sorted, indented, newline-terminated -- a file meant to be read and edited."""
    path.parent.mkdir(parents=True, exist_ok=True)
    path.write_text(
        json.dumps(entries, indent=2, sort_keys=True, ensure_ascii=False) + "\n",
        encoding="utf-8",
    )


def verify(cache_path: Path, clusters: Iterable[Cluster]) -> list[str]:
    """Keys the cache holds that no cluster asks for -- stale after a rename."""
    cache = VendorCache.load(cache_path)
    wanted = {cluster.key for cluster in clusters}
    return sorted(key for key in cache.entries if key not in wanted)


def require_key(value: str | None, variable: str) -> str:
    """The API key, read from the environment and never from an argument.

    A key passed on a command line reaches the shell history, the process
    table and any log that records the invocation.
    """
    if not value:
        raise MatrixError(
            "E-MTX-040",
            f"{variable} is not set.",
            remediation=f"Export the API key as {variable}. It is read from the "
            "environment and never accepted as a command-line argument.",
        )
    return value
