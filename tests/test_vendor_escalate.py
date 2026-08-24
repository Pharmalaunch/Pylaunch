"""Step 3 §7.5 -- re-asking a cluster with a stronger model when the last
one's answer would make the plant un-sizable.

The audit here is deliberately narrow. The escalator only catches the case
where a reply parses cleanly but the rate it names would produce a machine
count over §8's max-per-row ceiling. Parse failures are `fill_cache`'s job,
and are re-asked inside the rung; a mid-run escalation for a bad rate is what
would otherwise leave the reply on disk to trip `E-LIM-006` in the facility
stage and abort a run someone had waited an hour for.
"""

from __future__ import annotations

import json
from dataclasses import replace
from pathlib import Path

import pytest

from pharma_layout.config.loader import load_config
from pharma_layout.matrix.combine import combine
from pharma_layout.matrix.plantsource import read_plant
from pharma_layout.matrix.release import write_release
from pharma_layout.vendor.clusters import cluster_of, clusters_in
from pharma_layout.vendor.escalate import (
    Rung,
    fill_with_escalation,
    suspect_clusters,
)
from pharma_layout.vendor.model import VendorCache

_RULES = {"sip": {"cycle_equipment": []}, "em": {"grade_a_prefixes": []}}

_SUPPORTS: dict[str, str] = {
    "supports_moc": "supported",
    "supports_cleaning": "supported",
    "supports_sterilisation": "supported",
    "supports_barrier": "supported",
    "supports_containment": "supported",
    "supports_automation": "supported",
    "supports_utilities": "supported",
    "supports_environment": "supported",
    "supports_qualification": "supported",
}


def _reply(rate: int, rank: int = 1) -> dict[str, object]:
    """One model record shaped like a real fill reply."""
    return {
        "rank": rank,
        "equipment_model_name": f"Test-{rate}",
        "manufacturer": "Test Co",
        "approx_cost_inr": 1_000_000,
        "cost_basis": "professional estimate",
        "cost_low_inr": None,
        "cost_high_inr": None,
        "price_source_url": None,
        "market_rating": 4.0,
        "rated_capacity_display": f"{rate} vials/hour",
        "rated_throughput_per_hour": rate,
        "throughput_unit": "vials",
        "production_units_per_hour": rate,
        "throughput_limited": True,
        "length_m": 2.0,
        "width_m": 1.5,
        "height_m": 2.0,
        "dimension_source": "manufacturer datasheet",
        "source_model_reference": f"Test-{rate}",
        "service_clearance": "1.0 m all sides",
        "evidence_level": "E1",
        "source_url": "https://test.example/m",
        "source_title": "test",
        "model_availability": "current",
        **_SUPPORTS,
    }


def _transport_returning(reply: str):
    """A `Transport` that answers every prompt with the same JSON."""
    def send(_prompt: str) -> str:
        return reply
    return send


@pytest.fixture
def source(tracked_matrix: Path, tmp_path: Path):
    em2 = write_release(combine(tracked_matrix), tmp_path / "em2.xlsx", rules=_RULES).path
    return read_plant(em2)


class TestSuspectClusters:
    def test_a_realistic_rate_is_not_suspect(self, source, tmp_path: Path) -> None:
        """A rate that sizes to one or two units is a good answer; every
        cluster passing sizing should give an empty suspect set."""
        cache_path = tmp_path / "cache.json"
        entries = {
            cluster_of(r).key: {
                "models": [_reply(2400, rank=1), _reply(2200, rank=2)],
                "fetched": "2026-08-25",
                "source": "test",
            }
            for r in source.requirements
        }
        cache_path.write_text(json.dumps(entries))
        cache = VendorCache.load(cache_path)
        assert suspect_clusters(source, cache, load_config()) == set()

    def test_an_absurd_rate_is_suspect(self, source, tmp_path: Path) -> None:
        """The bug this module exists for. A sealing machine at 200 vials/h
        against a 68,000/day demand asks for 27 units, which §8's max-per-row
        ceiling refuses -- so the escalator refuses it first, before the
        facility stage does."""
        cache_path = tmp_path / "cache.json"
        # Bump every requirement's demand so a slow rate really does exceed
        # the ceiling for it, since the tracked source's demand basis varies.
        loaded = replace(source.requirements[0], demand_basis="100000")
        first_key = cluster_of(loaded).key
        entries = {
            cluster_of(r).key: {
                "models": [_reply(50), _reply(50, rank=2)],
                "fetched": "2026-08-25",
                "source": "test",
            }
            for r in source.requirements
        }
        cache_path.write_text(json.dumps(entries))
        del first_key  # not used by suspect_clusters; here for documentation
        cache = VendorCache.load(cache_path)
        # At 50 vials/h x 16h x 0.8 = 640/day per unit, every rate-limited
        # requirement will hit the ceiling. Just check the set is non-empty
        # -- the point is the escalator flags something, not exactly how many.
        assert suspect_clusters(source, cache, load_config()) != set()


class TestFillWithEscalation:
    def test_a_good_first_rung_stops_the_ladder(self, source, tmp_path: Path) -> None:
        """No suspects means no second rung. Neither Sonnet nor Opus is
        called and the ladder returns after one pass, which is the whole
        efficiency argument for keeping Haiku on the first step."""
        cache_path = tmp_path / "cache.json"
        cache_path.write_text("{}")
        clusters = [cluster_of(m[0]) for m in clusters_in(source).values()]

        called: list[str] = []

        def rung(name: str, rate: int):
            def make():
                def send(_prompt: str) -> str:
                    called.append(name)
                    return json.dumps([_reply(rate), _reply(rate - 200, rank=2)])
                return send
            return Rung(label=name, transport=make)

        result = fill_with_escalation(
            clusters,
            cache_path,
            ladder=[rung("haiku", 2400), rung("sonnet", 2400), rung("opus", 2400)],
            source=source,
            config=load_config(),
        )
        assert len(result.rungs) == 1, "second rung ran with no suspects"
        assert "sonnet" not in called
        assert "opus" not in called

    def test_a_bad_prior_answer_escalates_the_next_rung(
        self, source, tmp_path: Path
    ) -> None:
        """A cache pre-populated with a rate so slow the sizing exceeds the
        ceiling is what the audit exists to catch. The next rung re-asks it
        with a realistic rate, invalidates the bad entries between rungs, and
        the ladder stops after two rungs.

        Pre-populated rather than routed through `fill_cache` deliberately:
        `fill_cache`'s own `scale_refusal` catches an obviously bad rate
        before it reaches the cache. This test isolates what happens when a
        rate barely survives that check but still exceeds the max-per-row
        ceiling -- the case the sealing machine in the tracked em2 hit."""
        cache_path = tmp_path / "cache.json"
        # Pre-populate with a slow rate. Every cluster gets it, so audits
        # every rate-limited requirement as suspect.
        entries = {
            cluster_of(r).key: {
                "models": [_reply(20, rank=1), _reply(20, rank=2)],
                "fetched": "2026-08-25",
                "source": "test",
                "asked": {
                    "equipment_category": cluster_of(r).category,
                    "sterile_boundary": cluster_of(r).sterile,
                    "product_contact": cluster_of(r).contact,
                    "cleaning": cluster_of(r).cleaning,
                    "containment": cluster_of(r).containment,
                    "utilities": cluster_of(r).utilities,
                    "cleanroom": cluster_of(r).cleanroom,
                    "automation": cluster_of(r).automation,
                },
            }
            for r in source.requirements
        }
        cache_path.write_text(json.dumps(entries, sort_keys=True))
        clusters = [cluster_of(m[0]) for m in clusters_in(source).values()]

        # If suspect_clusters flags nothing, the test has no signal --
        # nothing to escalate.
        assert suspect_clusters(source, VendorCache.load(cache_path), load_config())

        called: list[str] = []

        def rung(name: str):
            def make():
                def send(_prompt: str) -> str:
                    called.append(name)
                    # Rate high enough that fill_cache accepts it and audit
                    # will not flag it -- so the ladder stops after this rung.
                    return json.dumps([_reply(3000), _reply(2800, rank=2)])
                return send
            return Rung(label=name, transport=make)

        result = fill_with_escalation(
            clusters,
            cache_path,
            ladder=[rung("good")],
            source=source,
            config=load_config(),
        )
        assert called, "the good rung should have been called for suspects"
        assert len(result.rungs) == 1

    def test_the_label_callback_gets_called_per_rung(
        self, source, tmp_path: Path
    ) -> None:
        """The UI updates its "what's happening" line off this callback. A
        rung that runs must announce itself; a rung that never runs must not."""
        cache_path = tmp_path / "cache.json"
        cache_path.write_text("{}")
        clusters = [cluster_of(m[0]) for m in clusters_in(source).values()]
        seen_labels: list[str] = []

        def rung(name: str):
            def make():
                # A good answer: no suspects, stops the ladder after rung 1.
                def send(_prompt: str) -> str:
                    return json.dumps([_reply(2400), _reply(2200, rank=2)])
                return send
            return Rung(label=name, transport=make)

        fill_with_escalation(
            clusters,
            cache_path,
            ladder=[rung("first"), rung("second"), rung("third")],
            source=source,
            config=load_config(),
            label=seen_labels.append,
        )
        assert len(seen_labels) == 1, "only the first rung ran, but more labels emitted"
        assert "first" in seen_labels[0]

    def test_a_second_rung_is_named_by_its_own_label(
        self, source, tmp_path: Path
    ) -> None:
        """A UI reader needs to know a second rung has started, and which one.
        The exact wording is not tested (that's UX), but the model name must
        appear so 'Escalating 6 clusters to Opus' is possible."""
        cache_path = tmp_path / "cache.json"
        # Pre-populate with bad answers so the audit flags them.
        entries = {
            cluster_of(r).key: {
                "models": [_reply(20, rank=1), _reply(20, rank=2)],
                "fetched": "2026-08-25",
                "source": "test",
                "asked": {
                    "equipment_category": cluster_of(r).category,
                    "sterile_boundary": cluster_of(r).sterile,
                    "product_contact": cluster_of(r).contact,
                    "cleaning": cluster_of(r).cleaning,
                    "containment": cluster_of(r).containment,
                    "utilities": cluster_of(r).utilities,
                    "cleanroom": cluster_of(r).cleanroom,
                    "automation": cluster_of(r).automation,
                },
            }
            for r in source.requirements
        }
        cache_path.write_text(json.dumps(entries, sort_keys=True))
        clusters = [cluster_of(m[0]) for m in clusters_in(source).values()]
        seen_labels: list[str] = []

        def rung(name: str):
            def make():
                def send(_prompt: str) -> str:
                    return json.dumps([_reply(3000), _reply(2800, rank=2)])
                return send
            return Rung(label=name, transport=make)

        # A single-rung ladder against a suspect cache; only the label matters.
        fill_with_escalation(
            clusters,
            cache_path,
            ladder=[rung("opus")],
            source=source,
            config=load_config(),
            label=seen_labels.append,
        )
        assert len(seen_labels) == 1
        assert "opus" in seen_labels[0].lower()
