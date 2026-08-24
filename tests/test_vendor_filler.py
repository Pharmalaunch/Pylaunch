"""Filling the vendor cache (Step 3 §7).

The filler is the only thing in the package that reaches outside it, so what
matters is what it refuses. A reply that is nearly right must not be patched up
into a model record: a fabricated model name with a plausible price is
indistinguishable from a real one in the workbook, and every room sized from it
is wrong by an amount nobody can measure.

No test here touches the network. The transport is a function, so a reply is
whatever the test says it is.
"""

from __future__ import annotations

import json
import re
import subprocess
from decimal import Decimal
from pathlib import Path

import pytest

from pharma_layout.errors import MatrixError
from pharma_layout.vendor import filler
from pharma_layout.vendor.clusters import Cluster
from pharma_layout.vendor.filler import (
    MAX_ATTEMPTS,
    SEARCH_MARK,
    anthropic_transport,
    claude_cli_transport,
    fill_cache,
    prompt_for,
    recommend_search,
    require_key,
    verify,
)
from pharma_layout.vendor.vendors import VendorCache

_CLUSTER = Cluster(
    category="Powder Filling Line",
    sterile="No",
    contact="stainless steel; yes",
    cleaning="CIP",
    containment="room-neutral",
    utilities="electrical power, compressed air",
    cleanroom="Grade C",
    automation="Fully Automated",
)


#: §9's nine capability verdicts, required of every reply since Stage C3.
_SUPPORT_FIELDS = (
    "supports_moc",
    "supports_cleaning",
    "supports_sterilisation",
    "supports_barrier",
    "supports_containment",
    "supports_automation",
    "supports_utilities",
    "supports_environment",
    "supports_qualification",
    # `supports_oem_capability` is deliberately absent -- see the same list on
    # `reply.py` for why. Its `VendorModel` default and its zero contribution
    # to the Option 3 ranking mean the fixtures here can omit it and still
    # exercise the same behaviour a fill sees on a real reply.
)


def _record(rank: int, **over: object) -> dict[str, object]:
    base: dict[str, object] = {
        "rank": rank,
        "equipment_model_name": f"Model-{rank}",
        "manufacturer": f"Maker-{rank}",
        "approx_cost_inr": 12_000_000,
        "cost_basis": "professional estimate",
        "cost_low_inr": 10_000_000,
        "cost_high_inr": 15_000_000,
        "market_rating": 4.4,
        "rated_capacity_display": "6,600 units/hr",
        "source_url": None,
        "source_title": "",
        # E2 rather than E1: the default record's source_url is None, and E1
        # with no source is exactly what the evidence gate refuses.
        "evidence_level": "E2",
        "model_availability": "current",
        "rated_throughput_per_hour": 6600,
        "throughput_unit": "vials",
        "production_units_per_hour": 6600,
        "throughput_limited": True,
        "length_m": 2.5,
        "width_m": 1.2,
        "height_m": 1.8,
        "dimension_source": "manufacturer datasheet",
        "source_model_reference": f"Model-{rank}",
        "service_clearance": "1.0 m all sides",
        # §9's capability side, required since Stage C3. `unknown` rather than
        # `supported`: this fixture exists to exercise the *reply* gates, and a
        # record claiming nine supports it never established would quietly make
        # every §9 gate in a downstream test pass.
        **dict.fromkeys(_SUPPORT_FIELDS, "unknown"),
    }
    return base | over


def _reply(*records: dict[str, object]) -> str:
    return json.dumps(list(records))


def _always(text: str) -> filler.Transport:
    return lambda _prompt: text


@pytest.fixture(autouse=True)
def _no_waiting(monkeypatch: pytest.MonkeyPatch) -> None:
    """Retries back off in production and must not in a test."""
    monkeypatch.setattr(filler, "BACKOFF_SECONDS", 0.0)


class TestThePrompt:
    def test_it_carries_every_cluster_axis(self) -> None:
        """§6 keys on these seven, so a prompt omitting one would answer a
        different question from the one the cache files the answer under."""
        text = prompt_for(_CLUSTER, "Primary Process Step")
        for value in (
            _CLUSTER.category,
            _CLUSTER.sterile,
            _CLUSTER.contact,
            _CLUSTER.cleaning,
            _CLUSTER.containment,
            _CLUSTER.utilities,
            _CLUSTER.cleanroom,
            "Primary Process Step",
        ):
            assert value in text

    def test_it_states_the_production_scale(self) -> None:
        """An addition to §7.4's published template, and the reason for it: as
        published the prompt says what the operation is but never how much of it
        there is. On the tracked chain that returned benchtop QC instruments for
        inline inspection -- correctly rated at twenty vials an hour, and
        correctly sized by §8 at a hundred and thirty-one machines."""
        text = prompt_for(_CLUSTER, "Primary Process Step", "commercial line, about 50,000/day")
        assert "50,000/day" in text
        assert "Production scale" in text
        assert "benchtop" in text

    def test_it_says_a_sampled_instrument_is_not_rate_limited(self) -> None:
        """§8 divides a day's output by the rated hour, so `throughput_limited`
        decides whether production volume sizes the row at all. As published the
        prompt exempts booths and racks but says nothing about instruments that
        test a sample -- and a CCIT tester has a real hourly rate, so the lookup
        read it as rate-limited and §8 correctly divided 33,000 vials a day by
        eighteen an hour. The arithmetic was right; the basis was not shared."""
        text = prompt_for(_CLUSTER)
        assert "statistical sample" in text
        assert "AQL" in text
        assert "throughput_limited" in text

    def test_an_unstated_scale_says_so_rather_than_implying_a_small_one(self) -> None:
        assert "not stated" in prompt_for(_CLUSTER)

    def test_it_asks_for_several_genuinely_different_products(self) -> None:
        """Two until Stage C5, three or four since: every candidate is tested
        against §9's gates, and one that fails leaves its Choice empty unless a
        spare exists. §7 caps the shortlist at four."""
        text = prompt_for(_CLUSTER)
        assert "THREE OR FOUR" in text
        assert "genuinely different" in text
        assert "STRICT JSON" in text


    def test_the_wording_before_the_cluster_is_long_enough_to_cache(self) -> None:
        """A cache hit on the API route is a prefix match, and the prefix ends at
        the first byte that changes between two clusters. With the axes stated
        at the top, that prefix would be the opening sentence -- shorter than
        the minimum the cache will store, so ninety-four lookups would pay full
        price for the same two thousand words of schema. Stating them last makes
        the schema the prefix. Nothing about the question changes; only where the
        answerable part sits."""
        text = prompt_for(_CLUSTER, "Primary Process Step", "about 50,000/day")
        first_varying = min(
            text.index(value)
            for value in (
                _CLUSTER.category,
                _CLUSTER.sterile,
                _CLUSTER.contact,
                _CLUSTER.cleaning,
                _CLUSTER.containment,
                _CLUSTER.utilities,
                _CLUSTER.cleanroom,
                "Primary Process Step",
                "about 50,000/day",
            )
        )
        # ~1024 tokens is the shortest prefix the cache will store, and prose
        # runs about four characters to the token.
        assert first_varying >= 4096
        assert text.index("STRICT JSON") < first_varying


class TestTheApiPayload:
    """What the API route puts on the wire.

    The CLI route hands the prompt to Claude Code and lets that tool settle the
    request; the API route builds the request itself, so every field it sends is
    this package's choice and has to stay legal on the model being asked.
    """

    def _sent(self, monkeypatch: pytest.MonkeyPatch) -> dict[str, object]:
        """The JSON body one send would put on the wire, without a network."""
        captured: dict[str, object] = {}

        class _Reply:
            def __enter__(self) -> _Reply:
                return self

            def __exit__(self, *_exc: object) -> None:
                return None

            def read(self) -> bytes:
                return json.dumps({"content": [{"type": "text", "text": "[]"}]}).encode()

        def _urlopen(request: object, timeout: float = 0.0) -> _Reply:  # noqa: ARG001
            captured.update(json.loads(request.data.decode()))  # type: ignore[attr-defined]
            return _Reply()

        monkeypatch.setattr(filler.urllib.request, "urlopen", _urlopen)
        anthropic_transport("claude-opus-5", "key-for-the-test")("a prompt")
        return captured

    def test_it_sends_no_sampling_parameters(self, monkeypatch: pytest.MonkeyPatch) -> None:
        """`temperature`, `top_p` and `top_k` were removed from the current
        models and are rejected outright: a request carrying one comes back 400,
        so a route that pinned temperature for repeatability answers no context
        at all. Repeatability is the cache's job here anyway -- a context is
        asked exactly once, and the answer is the file."""
        payload = self._sent(monkeypatch)
        assert "temperature" not in payload
        assert "top_p" not in payload
        assert "top_k" not in payload

    def test_it_leaves_room_for_the_model_to_think(
        self, monkeypatch: pytest.MonkeyPatch
    ) -> None:
        """Thinking is on by default on the current models and it is spent from
        the same budget as the reply. A ceiling sized for the JSON alone is spent
        before the JSON starts, so the reply arrives truncated, fails to parse
        and is retried -- paid for twice and still not filed."""
        payload = self._sent(monkeypatch)
        assert isinstance(payload["max_tokens"], int)
        assert payload["max_tokens"] >= 8000

class TestWhatItAccepts:
    def test_a_clean_reply_fills_the_context(self, tmp_path: Path) -> None:
        cache = tmp_path / "cache.json"
        report = fill_cache([_CLUSTER], cache, _always(_reply(_record(1), _record(2))))
        assert (report.filled, report.failed) == (1, [])
        model = VendorCache.load(cache).ranked(_CLUSTER.key, 1)
        assert model is not None
        assert model.model == "Model-1"

    def test_a_fenced_reply_is_unwrapped(self, tmp_path: Path) -> None:
        """Models fence JSON by habit; §7.4 asks for defensive parsing."""
        fenced = f"```json\n{_reply(_record(1), _record(2))}\n```"
        report = fill_cache([_CLUSTER], tmp_path / "c.json", _always(fenced))
        assert report.filled == 1

    def test_leading_prose_is_trimmed_to_the_array(self, tmp_path: Path) -> None:
        chatty = f"Here are the two models you asked for:\n{_reply(_record(1), _record(2))}"
        report = fill_cache([_CLUSTER], tmp_path / "c.json", _always(chatty))
        assert report.filled == 1

    def test_the_entry_records_where_it_came_from(self, tmp_path: Path) -> None:
        """§7.5 -- these are estimates for review. An entry that does not say
        what produced it cannot be reviewed, only trusted."""
        cache = tmp_path / "cache.json"
        fill_cache(
            [_CLUSTER], cache, _always(_reply(_record(1), _record(2))), model_name="some-model"
        )
        entry = json.loads(cache.read_text())[_CLUSTER.key]
        assert entry["source"] == "some-model"
        assert entry["fetched"]
        assert entry["asked"]["equipment_category"] == _CLUSTER.category


class TestTheScaleReachesTheQuestion:
    """`scales_for` was written, exported, documented -- and called by nothing.

    Every lookup this package has ever run therefore asked its question with
    "Production scale: not stated", one paragraph above the sentence telling the
    model to "name equipment appropriate to the production scale stated above".
    The scale line was added to §7.4's template deliberately, to stop benchtop
    instruments being chosen for a commercial line. It could not do that from a
    function nobody called.
    """

    def test_the_prompt_states_the_scale_when_one_is_supplied(self, tmp_path: Path) -> None:
        cache = tmp_path / "cache.json"
        seen: list[str] = []

        def _watch(prompt: str) -> str:
            seen.append(prompt)
            return _reply(_record(1), _record(2))

        fill_cache([_CLUSTER], cache, _watch,
                   scales={_CLUSTER.key: "commercial line, about 33,000 units per day"})
        assert "33,000 units per day" in seen[0]
        assert "not stated" not in seen[0].split("Production scale:")[1][:60]

    def test_every_fill_path_supplies_it(self) -> None:
        """A gate wired into one of three callers is a gate two runs bypass."""
        for name in ("chain.py", "cli.py", "app.py"):
            text = (Path("src/pharma_layout") / name).read_text(encoding="utf-8")
            for call in re.findall(r"fill_cache\((?:[^()]|\([^()]*\))*\)", text, re.S):
                assert "scales=" in call, f"{name}: a fill_cache call states no scale"
                assert "demands=" in call, f"{name}: a fill_cache call states no demand"


class TestTheScaleGate:
    """A machine of the wrong size is a wrong answer, not a small answer.

    §7.4's prompt already says it: "if meeting the stated daily volume would
    take more than two or three of a model, name the inline or automated system
    a plant of that size would actually install." Measured against a real
    refill, that sentence did not hold -- the lookup returned a 2.5 m2 pilot
    lyophilizer for a commercial line and a 600 L tote for a plant's annual
    volume, and §8 correctly divided the demand and asked for 977 of it.

    The arithmetic was right and the equipment was wrong, which is the failure
    this package has fixed once before and re-introduced the moment the lookup
    started reading the web -- pilot equipment being what manufacturers publish
    specifications for. A sentence in a prompt is a request; this is the gate.
    """

    def _reply(self, rate: float) -> str:
        return _reply(_record(1, production_units_per_hour=rate, throughput_limited=True),
                      _record(2, production_units_per_hour=rate, throughput_limited=True))

    def test_a_model_needing_hundreds_of_units_is_refused(self, tmp_path: Path) -> None:
        """33,000 units a day against 2 an hour is 687 machines on a 24-hour day
        with no derating. Nothing about that is a sizing question."""
        cache = tmp_path / "cache.json"
        report = fill_cache([_CLUSTER], cache, _always(self._reply(2.0)),
                            demands={_CLUSTER.key: Decimal(33_000)})
        assert report.filled == 0
        assert report.failed and "scale" in report.failed[0][1].lower()

    def test_a_model_of_the_right_size_passes(self, tmp_path: Path) -> None:
        """6,600 an hour over a 24-hour day covers 33,000 twice over. One
        machine, and the gate has nothing to say about it."""
        cache = tmp_path / "cache.json"
        report = fill_cache([_CLUSTER], cache, _always(self._reply(6_600.0)),
                            demands={_CLUSTER.key: Decimal(33_000)})
        assert (report.filled, report.failed) == (1, [])

    def test_the_bound_is_generous_rather_than_a_second_sizing(self, tmp_path: Path) -> None:
        """§8 derates by OEE and a 16-hour day. This gate deliberately does
        neither: it asks whether the machine could meet the demand under the
        most favourable assumptions available, so it fires on the wrong machine
        and never on a merely tight one. 500/hr x 24h = 12,000/day, which is
        three machines for 33,000 -- tight, not wrong."""
        cache = tmp_path / "cache.json"
        report = fill_cache([_CLUSTER], cache, _always(self._reply(500.0)),
                            demands={_CLUSTER.key: Decimal(33_000)})
        assert (report.filled, report.failed) == (1, [])

    def test_equipment_with_no_rate_is_not_gated(self, tmp_path: Path) -> None:
        """Storage, a sampling booth, a QC workflow. It takes one unit whatever
        the volume, so there is no count for the gate to reason about."""
        cache = tmp_path / "cache.json"
        reply = _reply(_record(1, throughput_limited=False, production_units_per_hour=None),
                       _record(2, throughput_limited=False, production_units_per_hour=None))
        report = fill_cache([_CLUSTER], cache, _always(reply),
                            demands={_CLUSTER.key: Decimal(33_000)})
        assert (report.filled, report.failed) == (1, [])

    def test_a_context_with_no_stated_demand_is_not_gated(self, tmp_path: Path) -> None:
        """The gate needs a number to compare against. Without one it must let
        the answer through rather than invent a demand to reject it by."""
        cache = tmp_path / "cache.json"
        report = fill_cache([_CLUSTER], cache, _always(self._reply(2.0)))
        assert (report.filled, report.failed) == (1, [])

    def test_the_refusal_names_the_size_it_wanted(self, tmp_path: Path) -> None:
        """A retry is only useful if it says what was wrong. §7.5 retries the
        same prompt; this appends why the last answer was refused."""
        cache = tmp_path / "cache.json"
        seen: list[str] = []

        def _watch(prompt: str) -> str:
            seen.append(prompt)
            return self._reply(2.0)

        fill_cache([_CLUSTER], cache, _watch, demands={_CLUSTER.key: Decimal(33_000)})
        assert len(seen) > 1, "a refused answer is asked again"
        assert "33,000" in seen[-1] or "33000" in seen[-1]


class TestWhatItRefuses:
    @pytest.mark.parametrize(
        ("reply", "why"),
        [
            ("not json at all", "no array"),
            ("[]", "no models"),
            (json.dumps([_record(1)]), "only one model"),
            (json.dumps([_record(1), _record(1)]), "both ranked 1"),
            (json.dumps([_record(1, market_rating=9.9), _record(2)]), "rating out of range"),
            (
                json.dumps([_record(1, rated_throughput_per_hour=None), _record(2)]),
                "rate-limited with no rate",
            ),
        ],
    )
    def test_a_malformed_reply_is_recorded_as_unanswered(
        self, reply: str, why: str, tmp_path: Path
    ) -> None:
        """Never patched up. A gap is visible in the workbook; an invented
        model is not."""
        cache = tmp_path / "cache.json"
        report = fill_cache([_CLUSTER], cache, _always(reply))
        assert report.filled == 0, why
        assert len(report.failed) == 1, why
        assert VendorCache.load(cache).ranked(_CLUSTER.key, 1) is None

    def test_a_missing_required_field_is_refused(self, tmp_path: Path) -> None:
        short = _record(1)
        del short["manufacturer"]
        reply = json.dumps([short, _record(2)])
        report = fill_cache([_CLUSTER], tmp_path / "c.json", _always(reply))
        assert report.filled == 0
        assert "manufacturer" in report.failed[0][1]

    def test_it_retries_before_giving_up(self, tmp_path: Path) -> None:
        """§7.5 -- a small number of retries, then a recorded failure."""
        calls = {"n": 0}

        def flaky(_prompt: str) -> str:
            calls["n"] += 1
            return "rubbish"

        fill_cache([_CLUSTER], tmp_path / "c.json", flaky)
        assert calls["n"] == MAX_ATTEMPTS

    def test_a_later_attempt_can_succeed(self, tmp_path: Path) -> None:
        replies = iter(["rubbish", _reply(_record(1), _record(2))])

        def recovering(_prompt: str) -> str:
            return next(replies)

        report = fill_cache([_CLUSTER], tmp_path / "c.json", recovering)
        assert report.filled == 1


class TestTheCacheIsTheWholePoint:
    def test_an_answered_context_is_not_asked_again(self, tmp_path: Path) -> None:
        """The reason the output is stable: a context is answered once, ever."""
        cache = tmp_path / "cache.json"
        fill_cache([_CLUSTER], cache, _always(_reply(_record(1), _record(2))))

        def refuse(_prompt: str) -> str:
            raise AssertionError("a cached context must not be asked again")

        report = fill_cache([_CLUSTER], cache, refuse)
        assert (report.reused, report.asked) == (1, 0)

    def test_refresh_asks_again_and_replaces(self, tmp_path: Path) -> None:
        """Re-quoting changes prices, which changes counts, which changes the
        drawing -- so it is explicit, never a side effect of rerunning."""
        cache = tmp_path / "cache.json"
        fill_cache([_CLUSTER], cache, _always(_reply(_record(1), _record(2))))
        fresh = _reply(
            _record(1, equipment_model_name="Newer-1"), _record(2, equipment_model_name="Newer-2")
        )
        report = fill_cache([_CLUSTER], cache, _always(fresh), refresh=True)
        assert report.asked == 1
        model = VendorCache.load(cache).ranked(_CLUSTER.key, 1)
        assert model is not None
        assert model.model == "Newer-1"

    def test_progress_survives_a_failure_partway_through(self, tmp_path: Path) -> None:
        """Ninety-four calls that die on the ninetieth must not discard
        eighty-nine answers."""
        second = Cluster(
            "Other Line", "No", "steel; yes", "CIP",
            "positive", "power", "Grade B", "Fully Automated",
        )
        replies = {_CLUSTER.key: _reply(_record(1), _record(2)), second.key: "rubbish"}

        def by_context(prompt: str) -> str:
            return replies[_CLUSTER.key] if _CLUSTER.category in prompt else replies[second.key]

        cache = tmp_path / "cache.json"
        report = fill_cache([_CLUSTER, second], cache, by_context)
        assert report.filled == 1
        assert len(report.failed) == 1
        assert VendorCache.load(cache).ranked(_CLUSTER.key, 1) is not None

    def test_a_stale_key_is_reported(self, tmp_path: Path) -> None:
        cache = tmp_path / "cache.json"
        fill_cache([_CLUSTER], cache, _always(_reply(_record(1), _record(2))))
        other = Cluster(
            "Renamed", "No", "steel; yes", "CIP",
            "positive", "power", "Grade B", "Fully Automated",
        )
        assert verify(cache, [other]) == [_CLUSTER.key]


class TestTheKeyNeverBecomesAnArgument:
    def test_a_missing_key_is_refused_by_name(self) -> None:
        with pytest.raises(MatrixError) as caught:
            require_key(None, "SOME_API_KEY")
        assert caught.value.code == "E-MTX-040"
        assert "SOME_API_KEY" in str(caught.value)

    def test_the_remediation_says_where_the_key_belongs(self) -> None:
        """A key passed on a command line reaches the shell history, the
        process table, and any log that records the invocation."""
        with pytest.raises(MatrixError) as caught:
            require_key("", "ANTHROPIC_API_KEY")
        assert "environment" in (caught.value.remediation or "")

    def test_a_present_key_passes_through(self) -> None:
        assert require_key("sk-test", "ANTHROPIC_API_KEY") == "sk-test"


class TestWhenToLookItUp:
    """Whether a fill should reach the web, decided from the cache on disk.

    Not a preference and not a guess: three readings of what is actually being
    asked for. Every one is overridable -- this is what the page offers, not
    what it enforces.
    """

    def test_a_first_fill_is_looked_up(self, tmp_path: Path) -> None:
        """Nothing to be consistent with, and the one chance at a real model
        number. Without search, 109 of the tracked cache's 188 names carry no
        digit at all."""
        advice = recommend_search(tmp_path / "absent.json", refresh=False)
        assert advice.use
        assert "Nothing is cached" in advice.reason

    def test_a_re_quote_is_looked_up_whatever_the_cache_holds(
        self, tmp_path: Path
    ) -> None:
        """Somebody pressing re-fetch is asking what the market says now, and
        an answer from memory is not fresher than the one already held."""
        cache = _cache_with(tmp_path, "claude-code-cli")
        assert recommend_search(cache, refresh=False).use is False, "the control"
        assert recommend_search(cache, refresh=True).use is True

    def test_a_top_up_matches_a_recalled_cache(self, tmp_path: Path) -> None:
        """A cache half looked-up and half recalled is one nobody can reason
        about: two rows carry the same kind of stamp and mean different
        things."""
        advice = recommend_search(_cache_with(tmp_path, "claude-code-cli"), refresh=False)
        assert not advice.use
        assert "recalled rather than looked up" in advice.reason

    def test_a_top_up_matches_a_looked_up_cache(self, tmp_path: Path) -> None:
        advice = recommend_search(
            _cache_with(tmp_path, f"claude-code-cli ({SEARCH_MARK})"), refresh=False
        )
        assert advice.use
        assert "looked up" in advice.reason

    def test_a_mixed_cache_follows_its_majority(self, tmp_path: Path) -> None:
        """Whichever way it goes, it converges rather than alternating."""
        path = tmp_path / "mixed.json"
        path.write_text(
            json.dumps({
                f"k{i}": {"source": f"claude-code-cli ({SEARCH_MARK})" if i < 3 else "cli",
                          "models": []}
                for i in range(5)
            }),
            encoding="utf-8",
        )
        assert recommend_search(path, refresh=False).use is True

    def test_an_unreadable_cache_is_filled_as_if_new(self, tmp_path: Path) -> None:
        """Refusing here would strand somebody behind a corrupt file they can
        just overwrite."""
        path = tmp_path / "broken.json"
        path.write_text("{ not json", encoding="utf-8")
        advice = recommend_search(path, refresh=False)
        assert advice.use
        assert "could not be read" in advice.reason

    def test_the_stamp_is_what_makes_the_reading_possible(self) -> None:
        """The whole rule reads back a provenance the fill wrote. If the mark
        stopped being written, every top-up would silently look recalled."""
        assert SEARCH_MARK in f"claude-code-cli ({SEARCH_MARK})"
        assert SEARCH_MARK not in "claude-code-cli"


class TestTheCLIChildGetsNoStdin:
    """`-p` takes its prompt in argv, so the child has nothing to read from
    stdin -- and the default of inheriting the parent's stdin turned that into
    a deadlock. Launched from inside a `claude` session (a common shape here:
    a fill is usually run alongside the code that wrote it), the child inherits
    the parent's TTY, waits three seconds for input that never arrives, and
    exits 1 with "Warning: no stdin data received in 3s". Measured in the
    session that first tried to fill this cache.

    The transport therefore closes stdin. Checked here rather than trusted to
    a comment, because a later refactor that drops the kwarg would silently put
    the deadlock back.
    """

    def test_it_is_devnull(self, monkeypatch) -> None:
        seen: list[object] = []

        def fake(cmd, **kw):
            seen.append(kw.get("stdin"))
            return subprocess.CompletedProcess(cmd, 0, "[]", "")

        monkeypatch.setattr(subprocess, "run", fake)
        claude_cli_transport()("ask")
        assert seen == [subprocess.DEVNULL]


class TestTheSearchFlagReachesTheCommand:
    def test_both_flags_are_passed_or_neither(self, monkeypatch) -> None:
        """`--tools` puts WebSearch in the tool set and `--allowedTools` permits
        it without prompting. Either alone leaves the CLI reporting no web
        access, which is how this was first measured to be off."""
        seen: list[list[str]] = []

        def fake(cmd, **_kw):
            seen.append(cmd)
            return subprocess.CompletedProcess(cmd, 0, "[]", "")

        monkeypatch.setattr(subprocess, "run", fake)
        claude_cli_transport(search=True)("ask")
        claude_cli_transport(search=False)("ask")
        with_search, without = seen
        assert with_search.count("WebSearch") == 2
        assert "--tools" in with_search and "--allowedTools" in with_search
        assert "WebSearch" not in without


class TestTheEvidenceGate:
    """§7's rules, as refusals rather than as instructions in a prompt.

    A prompt is a request and a gate is a guarantee. The model is asked for its
    evidence level in Step 3 below; this is what happens when it answers with
    one §7 does not have, or with a combination §7 forbids.
    """

    def _record(self, **overrides: object) -> dict[str, object]:
        record = {
            "rank": 1,
            "equipment_model_name": "M-1",
            "manufacturer": "Maker",
            "approx_cost_inr": 1_000_000,
            "cost_basis": "professional estimate",
            "cost_low_inr": None,
            "cost_high_inr": None,
            "market_rating": 4.0,
            "rated_capacity_display": "500 vials/hour",
            "source_url": "https://maker.test/m-1",
            "source_title": "M-1 datasheet",
            "evidence_level": "E1",
            "model_availability": "current",
            "rated_throughput_per_hour": 500,
            "throughput_unit": "vials",
            "production_units_per_hour": 500,
            "length_m": 2.0,
            "width_m": 1.0,
            "height_m": 2.0,
            "dimension_source": "manufacturer datasheet",
            "source_model_reference": "M-1",
            "service_clearance": "1.0 m all sides",
            "throughput_limited": True,
            **dict.fromkeys(_SUPPORT_FIELDS, "unknown"),
        }
        record.update(overrides)
        return record

    def _reply(self, *records: dict[str, object]) -> str:
        import json  # noqa: PLC0415

        return json.dumps(list(records))

    def test_a_level_outside_section_sevens_five_is_refused(self) -> None:
        from pharma_layout.vendor.filler import _parse  # noqa: PLC0415

        reply = self._reply(
            self._record(evidence_level="E6"), self._record(rank=2)
        )
        with pytest.raises(ValueError, match="evidence level"):
            _parse(reply)

    def test_e1_without_a_source_is_refused(self) -> None:
        """§7: a result that names a source without exposing its content "is
        discovery evidence only and cannot verify an exact specification". An
        E1 with nothing to point at is that, mislabelled."""
        from pharma_layout.vendor.filler import _parse  # noqa: PLC0415

        reply = self._reply(
            self._record(source_url=None), self._record(rank=2)
        )
        with pytest.raises(ValueError, match="E1"):
            _parse(reply)

    def test_a_comparable_model_level_must_name_what_it_compared_to(self) -> None:
        """§7: "Never present inferred, scaled, estimated or family-level data
        as an exact manufacturer specification." E4 that names no reference is
        indistinguishable from an exact claim."""
        from pharma_layout.vendor.filler import _parse  # noqa: PLC0415

        reply = self._reply(
            self._record(evidence_level="E4", source_model_reference=""),
            self._record(rank=2),
        )
        with pytest.raises(ValueError, match="E4"):
            _parse(reply)

    def test_a_well_formed_answer_passes(self) -> None:
        from pharma_layout.vendor.filler import _parse  # noqa: PLC0415

        found = _parse(self._reply(self._record(), self._record(rank=2)))
        assert [record["evidence_level"] for record in found] == ["E1", "E1"]

    def test_an_estimate_needs_no_source(self) -> None:
        """E5 is "Conservative professional engineering estimate/bound" -- it
        has no source by definition, and demanding one would make the honest
        answer the unspeakable one."""
        from pharma_layout.vendor.filler import _parse  # noqa: PLC0415

        found = _parse(
            self._reply(
                self._record(evidence_level="E5", source_url=None, source_title=""),
                self._record(rank=2),
            )
        )
        assert found[0]["evidence_level"] == "E5"


class TestThePromptAsksForIt:
    def test_it_names_every_level_the_gate_accepts(self) -> None:
        """A gate that refuses what the prompt never asked for is a gate that
        fails every answer."""
        from pharma_layout.vendor.evidence import LEVELS  # noqa: PLC0415
        from pharma_layout.vendor.filler import PROMPT  # noqa: PLC0415

        for level in LEVELS:
            assert level in PROMPT, level

    def test_it_states_the_one_way_boundary(self) -> None:
        """§7's sentence, in the prompt, because the model doing the
        classifying is the one that has to honour it."""
        from pharma_layout.vendor.filler import PROMPT  # noqa: PLC0415

        assert "never elevate" in PROMPT.casefold()


def _cache_with(tmp_path: Path, stamp: str) -> Path:
    path = tmp_path / "cache.json"
    path.write_text(
        json.dumps({f"k{i}": {"source": stamp, "models": []} for i in range(4)}),
        encoding="utf-8",
    )
    return path
