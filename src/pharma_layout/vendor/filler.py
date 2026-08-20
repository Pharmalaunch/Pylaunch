"""Filling the vendor cache (Step 3 §7).

This is the only thing in the package that talks to the outside world, and it is
deliberately a *separate tool* from the generator. `pylaunch generate` reads the
cache and never writes it; this writes the cache and never draws anything. Two
programs, one file between them, and the boundary is what lets the same drugs
list produce the same factory tomorrow.

**What it asks, and what it accepts.** §7.4's prompt, filled from the five
fields of the context. The reply must be strict JSON: an array of exactly two
objects, ranked, each carrying §7.3's nine fields. Anything else is retried and
then recorded as a failure -- never patched up, never half-read. A model name
invented to fill a gap is worse than a gap, because a gap is visible.

**Temperature zero, and asked once.** §7.4 asks for a deterministic call and
§7.2 for a cache; together they mean a context is answered once, ever, and every
later run reads the answer rather than re-asking. The cache file is the record:
plain sorted JSON, one entry per context, each stamped with where it came from
and when, so a reviewer can see what was quoted and correct it by hand.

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
from pharma_layout.vendor.evidence import LEVELS, may_state_exact_model
from pharma_layout.vendor.prompt import PROMPT
from pharma_layout.vendor.vendors import CHOICES, Context, VendorCache

__all__ = [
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

#: §7.3 -- every field a model record must carry. A reply missing one is
#: malformed, not partially usable.
REQUIRED_FIELDS: Final = (
    "rank",
    "equipment_model_name",
    "manufacturer",
    "approx_cost_inr",
    "cost_basis",
    "cost_low_inr",
    "cost_high_inr",
    "market_rating",
    "rated_capacity_display",
    # Where the figures came from, or null. Not used by any calculation: it is
    # what lets a reviewer months later tell a quoted price from a remembered
    # one, which is the difference between a number that can be checked and a
    # number that has to be trusted.
    "source_url",
    "rated_throughput_per_hour",
    "throughput_unit",
    # The rate in the unit the demand is counted in, which is the only one §8
    # can divide by. Required rather than optional: a reply that omits it is a
    # reply that leaves the sizing unresolved, and finding that out at fill time
    # -- when the answer can be asked for again -- beats finding it out in a
    # room register three stages later. `null` is a legitimate value and means
    # "no honest conversion exists"; absent means the schema was not followed.
    "production_units_per_hour",
    # §7.3 -- the physical footprint of the named model. Required rather than
    # optional for the same reason the conversion is: the rooms are sized from
    # these, and a reply that omits them leaves a room sized from an estimate
    # of a machine nobody measured. `null` is legitimate and means no
    # comparable model's figures exist; absent means the schema was not
    # followed.
    "length_m",
    "width_m",
    "height_m",
    "dimension_source",
    "source_model_reference",
    "service_clearance",
    "throughput_limited",
    # §7's ladder. Required rather than optional because an answer that omits
    # it is an answer whose evidence nobody can audit -- and finding that out at
    # fill time, when the question can be asked again, beats finding it out in a
    # purchase decision.
    "evidence_level",
    "source_title",
    # §15 column 13. A model a manufacturer has discontinued is a model the
    # plant cannot buy, whatever its datasheet says.
    "model_availability",
)

#: §7's levels that state a fact about something other than the model named.
#: E4 is "Comparable model in same manufacturer/product family" and must say
#: which; E5 is an engineering bound and says so in `dimension_source`, so it is
#: not here -- demanding a reference of an estimate would make the honest answer
#: the unspeakable one.
_DERIVED_LEVELS: Final = ("E4",)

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
_RATING_CEILING: Final = 5.0

#: How many of one model a plant may need before the model is the wrong answer.
#:
#: §7.4 already asks for this in words -- "if meeting the stated daily volume
#: would take more than two or three of a model, name the inline or automated
#: system a plant of that size would actually install". Measured against a real
#: refill, the sentence did not hold: the lookup returned a 2.5 m2 pilot
#: lyophilizer for a commercial line and a 600 L tote for a plant's annual
#: volume, and §8 correctly divided the demand and asked for 977 of it. The
#: arithmetic was right and the equipment was wrong -- the same defect this
#: package fixed once before, re-introduced the moment the lookup began reading
#: the web, because pilot equipment is what manufacturers publish specifications
#: for.
#:
#: A sentence in a prompt is a request. This is the gate.
MAX_UNITS: Final = 3

#: Hours a day the bound assumes. Deliberately the whole day, and deliberately
#: not §8's operating hours or its OEE derating.
#:
#: This is not a second sizing calculation and must never become one. It asks
#: only whether the named machine *could* meet the demand under the most
#: favourable assumptions available -- so it fires on a machine of the wrong
#: size and stays silent on one that is merely tight. §8 remains the only place
#: a machine count is decided.
_BOUND_HOURS: Final = Decimal(24)

@dataclass(slots=True)
class FillReport:
    """What one fill run did, in enough detail to re-run only what failed."""

    asked: int = 0
    filled: int = 0
    reused: int = 0
    failed: list[tuple[str, str]] = field(default_factory=list)


def prompt_for(context: Context, stage: str = "", scale: str = "") -> str:
    """§7.4's prompt, filled from one context.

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
        dosage_form=context.dosage_form or "not stated",
        manufacturing_stage=stage or "not stated",
        manufacturing_operation=context.operation,
        equipment_category=context.category,
        equipment_function=context.function or "not stated",
        option_tier=context.option,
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


def _scale_refusal(records: list[dict[str, Any]], demand_per_day: Decimal | None) -> str:
    """Why this answer names equipment of the wrong size, or "" where it does not.

    Only rate-limited equipment can be judged this way. Storage, a sampling
    booth or a QC workflow takes one unit whatever the volume, so there is no
    count to reason about -- and a context with no stated demand is not judged
    at all, because the gate needs a number to compare against and inventing one
    to reject by would be worse than letting the answer through.
    """
    if demand_per_day is None or demand_per_day <= 0:
        return ""
    for record in records:
        if not record.get("throughput_limited"):
            continue
        rate = record.get("production_units_per_hour") or record.get(
            "rated_throughput_per_hour"
        )
        if rate is None:
            continue
        try:
            per_day = Decimal(str(rate)) * _BOUND_HOURS
        except (ArithmeticError, ValueError):
            continue
        if per_day <= 0:
            continue
        units = int(-(-demand_per_day // per_day))
        if units > MAX_UNITS:
            name = record.get("equipment_model_name", "the model named")
            return (
                f"{name!r} is rated at {rate} units an hour. Meeting the stated "
                f"{demand_per_day:,.0f} units a day would take {units} of them even "
                f"running {_BOUND_HOURS} hours with no derating, so it is equipment "
                f"of the wrong scale for this line rather than a sizing question."
            )
    return ""


def _parse(reply: str) -> list[dict[str, Any]]:
    """§7.3 -- read the reply as two ranked records, or refuse it.

    Parsed defensively per §7.4: a fenced block is unwrapped and leading prose
    is trimmed to the first bracket, because those are the two ways a model
    ordinarily decorates JSON. Anything past that is malformed and retried.
    """
    text = reply.strip()
    if text.startswith("```"):
        text = text.split("```")[1] if "```" in text[3:] else text[3:]
        text = text.removeprefix("json").strip()
    start, end = text.find("["), text.rfind("]")
    if start < 0 or end < start:
        msg = "no JSON array in the reply"
        raise ValueError(msg)
    models = json.loads(text[start : end + 1])

    if not isinstance(models, list) or len(models) != len(CHOICES):
        msg = f"expected {len(CHOICES)} ranked models, got {len(models)}"
        raise ValueError(msg)
    for record in models:
        missing = [field for field in REQUIRED_FIELDS if field not in record]
        if missing:
            msg = f"model record is missing {', '.join(missing)}"
            raise ValueError(msg)
        if not 0 <= float(record["market_rating"]) <= _RATING_CEILING:
            msg = f"market_rating {record['market_rating']} is outside 0.0-5.0"
            raise ValueError(msg)
        if record["throughput_limited"] and not record["rated_throughput_per_hour"]:
            msg = "throughput_limited is true but no rate was given"
            raise ValueError(msg)
        level = str(record["evidence_level"]).strip()
        if level not in LEVELS:
            msg = f"evidence level {level!r} is not one of §7's {', '.join(LEVELS)}"
            raise ValueError(msg)
        if may_state_exact_model(level) and not record.get("source_url"):
            msg = (
                "E1 states exact model evidence but names no source; §7 calls a "
                "result that only identifies a source discovery evidence, which "
                "cannot verify an exact specification"
            )
            raise ValueError(msg)
        if level in _DERIVED_LEVELS and not str(
            record.get("source_model_reference", "")
        ).strip():
            msg = (
                f"{level} is derived evidence and names nothing it was derived "
                "from; §7 forbids presenting family-level or comparable data as "
                "an exact manufacturer specification"
            )
            raise ValueError(msg)
    if sorted(int(record["rank"]) for record in models) != list(CHOICES):
        msg = "the two records are not ranked 1 and 2"
        raise ValueError(msg)
    return sorted(models, key=lambda record: int(record["rank"]))


def _ask(
    context: Context,
    transport: Transport,
    stage: str,
    scale: str = "",
    demand_per_day: Decimal | None = None,
) -> tuple[list[dict[str, Any]], str]:
    """One context, retried per §7.5. Returns the models, or the last error.

    A reply that parses can still be refused. §7.4 asks for equipment matched to
    the production scale, and an answer naming a machine that would take dozens
    of units has not answered the question -- so it is retried the same way a
    malformed reply is, with the reason appended. What the retry adds is the
    arithmetic: the first ask states the scale in words, and the second states
    how many machines the last answer implied.
    """
    prompt = prompt_for(context, stage, scale)
    problem = ""
    for attempt in range(MAX_ATTEMPTS):
        try:
            records = _parse(transport(prompt))
            refusal = _scale_refusal(records, demand_per_day)
            if not refusal:
                return records, ""
            problem = f"scale: {refusal}"
            prompt = (
                f"{prompt_for(context, stage, scale)}\n\n"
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
    contexts: Iterable[Context],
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
    """Answer every context the cache does not already hold.

    Reuse is the default and refresh is explicit, because a re-quote changes
    prices, which changes machine counts, which changes room sizes, which
    changes every coordinate on the drawing. That should be something a person
    decided, not something a rerun did.

    ``demands`` is the daily volume each context has to carry, and is what makes
    the scale gate possible: ``scales`` states the production scale in words for
    the prompt to read, and this states it as a number for the answer to be
    checked against. A context absent from it is answered ungated, because the
    gate needs a figure to compare with rather than one to assume.

    **Asked concurrently.** The contexts are independent questions -- nothing
    one answer says changes another -- and each call spends its twenty seconds
    waiting on a remote model rather than working. Asking them one at a time
    made a ninety-four context fill a half-hour job for no reason. Threads
    rather than processes because the work is entirely I/O.
    """
    existing = json.loads(cache_path.read_text("utf-8")) if cache_path.is_file() else {}
    report = FillReport()
    stages = stages or {}
    scales = scales or {}
    demands = demands or {}
    lock = threading.Lock()

    pending = []
    for context in contexts:
        entry = existing.get(context.key)
        if entry and entry.get("models") and not refresh:
            report.reused += 1
        else:
            pending.append(context)

    def answer(context: Context) -> tuple[Context, list[dict[str, Any]], str]:
        models, problem = _ask(
            context,
            transport,
            stages.get(context.key, ""),
            scales.get(context.key, ""),
            demands.get(context.key),
        )
        return context, models, problem

    with ThreadPoolExecutor(max_workers=max(1, workers)) as pool:
        for context, models, problem in pool.map(answer, pending):
            with lock:
                report.asked += 1
                if not models:
                    report.failed.append((context.key, problem))
                else:
                    existing[context.key] = _entry(context, models, model_name)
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


def _entry(context: Context, models: list[dict[str, Any]], model_name: str) -> dict[str, Any]:
    return {
        "source": model_name,
        "fetched": datetime.now(UTC).date().isoformat(),
        # §1A -- the capability map of the fill that produced this answer.
        # Recorded rather than derived at read time: A20 asks what the run that
        # produced these answers did, and that run is over by the time anything
        # reads them.
        "capability": as_json(capability_of(model_name)),
        "asked": {
            "equipment_category": context.category,
            "manufacturing_operation": context.operation,
            "equipment_function": context.function,
            "dosage_form": context.dosage_form,
            "option_tier": context.option,
        },
        "models": models,
    }


def _write(path: Path, entries: dict[str, Any]) -> None:
    """Sorted, indented, newline-terminated -- a file meant to be read and edited."""
    path.parent.mkdir(parents=True, exist_ok=True)
    path.write_text(
        json.dumps(entries, indent=2, sort_keys=True, ensure_ascii=False) + "\n",
        encoding="utf-8",
    )


def verify(cache_path: Path, contexts: Iterable[Context]) -> list[str]:
    """Keys the cache holds that no context asks for -- stale after a rename."""
    cache = VendorCache.load(cache_path)
    wanted = {context.key for context in contexts}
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
