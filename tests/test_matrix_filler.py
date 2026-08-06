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
from pathlib import Path

import pytest

from pharma_layout.errors import MatrixError
from pharma_layout.matrix import filler
from pharma_layout.matrix.filler import (
    MAX_ATTEMPTS,
    fill_cache,
    prompt_for,
    require_key,
    verify,
)
from pharma_layout.matrix.vendors import Context, VendorCache

_CONTEXT = Context(
    category="Powder Filling Line",
    operation="Aseptic Powder Filling",
    function="Fills sterile powder into washed vials",
    dosage_form="Powder for Injection",
    option="1 - Premium",
)


def _record(rank: int, **over: object) -> dict[str, object]:
    base: dict[str, object] = {
        "rank": rank,
        "equipment_model_name": f"Model-{rank}",
        "manufacturer": f"Maker-{rank}",
        "approx_cost_inr": 12_000_000,
        "market_rating": 4.4,
        "rated_capacity_display": "6,600 units/hr",
        "rated_throughput_per_hour": 6600,
        "throughput_unit": "vials",
        "production_units_per_hour": 6600,
        "throughput_limited": True,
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
    def test_it_carries_all_five_context_fields(self) -> None:
        """§7.2 keys on these five, so a prompt omitting one would answer a
        different question from the one the cache files the answer under."""
        text = prompt_for(_CONTEXT, "Primary Process Step")
        for value in (
            _CONTEXT.category,
            _CONTEXT.operation,
            _CONTEXT.function,
            _CONTEXT.dosage_form,
            _CONTEXT.option,
            "Primary Process Step",
        ):
            assert value in text

    def test_it_states_the_production_scale(self) -> None:
        """An addition to §7.4's published template, and the reason for it: as
        published the prompt says what the operation is but never how much of it
        there is. On the tracked chain that returned benchtop QC instruments for
        inline inspection -- correctly rated at twenty vials an hour, and
        correctly sized by §8 at a hundred and thirty-one machines."""
        text = prompt_for(_CONTEXT, "Primary Process Step", "commercial line, about 50,000/day")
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
        text = prompt_for(_CONTEXT)
        assert "statistical sample" in text
        assert "AQL" in text
        assert "throughput_limited" in text

    def test_an_unstated_scale_says_so_rather_than_implying_a_small_one(self) -> None:
        assert "not stated" in prompt_for(_CONTEXT)

    def test_it_asks_for_two_genuinely_different_products(self) -> None:
        text = prompt_for(_CONTEXT)
        assert "TWO" in text
        assert "genuinely different" in text
        assert "STRICT JSON" in text


class TestWhatItAccepts:
    def test_a_clean_reply_fills_the_context(self, tmp_path: Path) -> None:
        cache = tmp_path / "cache.json"
        report = fill_cache([_CONTEXT], cache, _always(_reply(_record(1), _record(2))))
        assert (report.filled, report.failed) == (1, [])
        model = VendorCache.load(cache).ranked(_CONTEXT, 1)
        assert model is not None
        assert model.model == "Model-1"

    def test_a_fenced_reply_is_unwrapped(self, tmp_path: Path) -> None:
        """Models fence JSON by habit; §7.4 asks for defensive parsing."""
        fenced = f"```json\n{_reply(_record(1), _record(2))}\n```"
        report = fill_cache([_CONTEXT], tmp_path / "c.json", _always(fenced))
        assert report.filled == 1

    def test_leading_prose_is_trimmed_to_the_array(self, tmp_path: Path) -> None:
        chatty = f"Here are the two models you asked for:\n{_reply(_record(1), _record(2))}"
        report = fill_cache([_CONTEXT], tmp_path / "c.json", _always(chatty))
        assert report.filled == 1

    def test_the_entry_records_where_it_came_from(self, tmp_path: Path) -> None:
        """§7.5 -- these are estimates for review. An entry that does not say
        what produced it cannot be reviewed, only trusted."""
        cache = tmp_path / "cache.json"
        fill_cache(
            [_CONTEXT], cache, _always(_reply(_record(1), _record(2))), model_name="some-model"
        )
        entry = json.loads(cache.read_text())[_CONTEXT.key]
        assert entry["source"] == "some-model"
        assert entry["fetched"]
        assert entry["asked"]["equipment_category"] == _CONTEXT.category


class TestWhatItRefuses:
    @pytest.mark.parametrize(
        ("reply", "why"),
        [
            ("not json at all", "no array"),
            ("[]", "no models"),
            (json.dumps([_record(1)]), "only one model"),
            (json.dumps([_record(1), _record(2), _record(3)]), "three models"),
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
        report = fill_cache([_CONTEXT], cache, _always(reply))
        assert report.filled == 0, why
        assert len(report.failed) == 1, why
        assert VendorCache.load(cache).ranked(_CONTEXT, 1) is None

    def test_a_missing_required_field_is_refused(self, tmp_path: Path) -> None:
        short = _record(1)
        del short["manufacturer"]
        reply = json.dumps([short, _record(2)])
        report = fill_cache([_CONTEXT], tmp_path / "c.json", _always(reply))
        assert report.filled == 0
        assert "manufacturer" in report.failed[0][1]

    def test_it_retries_before_giving_up(self, tmp_path: Path) -> None:
        """§7.5 -- a small number of retries, then a recorded failure."""
        calls = {"n": 0}

        def flaky(_prompt: str) -> str:
            calls["n"] += 1
            return "rubbish"

        fill_cache([_CONTEXT], tmp_path / "c.json", flaky)
        assert calls["n"] == MAX_ATTEMPTS

    def test_a_later_attempt_can_succeed(self, tmp_path: Path) -> None:
        replies = iter(["rubbish", _reply(_record(1), _record(2))])

        def recovering(_prompt: str) -> str:
            return next(replies)

        report = fill_cache([_CONTEXT], tmp_path / "c.json", recovering)
        assert report.filled == 1


class TestTheCacheIsTheWholePoint:
    def test_an_answered_context_is_not_asked_again(self, tmp_path: Path) -> None:
        """The reason the output is stable: a context is answered once, ever."""
        cache = tmp_path / "cache.json"
        fill_cache([_CONTEXT], cache, _always(_reply(_record(1), _record(2))))

        def refuse(_prompt: str) -> str:
            raise AssertionError("a cached context must not be asked again")

        report = fill_cache([_CONTEXT], cache, refuse)
        assert (report.reused, report.asked) == (1, 0)

    def test_refresh_asks_again_and_replaces(self, tmp_path: Path) -> None:
        """Re-quoting changes prices, which changes counts, which changes the
        drawing -- so it is explicit, never a side effect of rerunning."""
        cache = tmp_path / "cache.json"
        fill_cache([_CONTEXT], cache, _always(_reply(_record(1), _record(2))))
        fresh = _reply(
            _record(1, equipment_model_name="Newer-1"), _record(2, equipment_model_name="Newer-2")
        )
        report = fill_cache([_CONTEXT], cache, _always(fresh), refresh=True)
        assert report.asked == 1
        model = VendorCache.load(cache).ranked(_CONTEXT, 1)
        assert model is not None
        assert model.model == "Newer-1"

    def test_progress_survives_a_failure_partway_through(self, tmp_path: Path) -> None:
        """Ninety-four calls that die on the ninetieth must not discard
        eighty-nine answers."""
        second = Context("Other Line", "Other Op", "fn", "form", "1 - Premium")
        replies = {_CONTEXT.key: _reply(_record(1), _record(2)), second.key: "rubbish"}

        def by_context(prompt: str) -> str:
            return replies[_CONTEXT.key] if _CONTEXT.operation in prompt else replies[second.key]

        cache = tmp_path / "cache.json"
        report = fill_cache([_CONTEXT, second], cache, by_context)
        assert report.filled == 1
        assert len(report.failed) == 1
        assert VendorCache.load(cache).ranked(_CONTEXT, 1) is not None

    def test_a_stale_key_is_reported(self, tmp_path: Path) -> None:
        cache = tmp_path / "cache.json"
        fill_cache([_CONTEXT], cache, _always(_reply(_record(1), _record(2))))
        other = Context("Renamed", "Op", "fn", "form", "1 - Premium")
        assert verify(cache, [other]) == [_CONTEXT.key]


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
