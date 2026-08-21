"""The one-time move of an existing cache onto §6's cluster key.

The tracked cache holds 94 answers that cost real API calls. Re-keying without
carrying them over would throw that away and make this stage cost money to
adopt, which is the kind of cost that stops a correct change from landing.
"""

from __future__ import annotations

import json
from pathlib import Path

import pytest

from pharma_layout.matrix.combine import combine
from pharma_layout.matrix.release import write_release
from pharma_layout.vendor.migrate import migrate

_RULES = {"sip": {"cycle_equipment": []}, "em": {"grade_a_prefixes": []}}


@pytest.fixture
def em2(tmp_path: Path) -> Path:
    """Built from the file the tracked cache was actually filled from.

    Not `tracked_matrix`: that fixture is a separately-generated reference used
    by the `matrix` group's own tests, and its wording drifts from
    `04_PHASE3_vendor_cache.json`'s -- every context key it produces misses the
    cache entirely, which reads as "the migration lost everything" when the
    real cause is a fixture mismatch, not a `migrate()` defect.
    `01_PHASE0_Equipment_Matrix_1.xlsx` is the matrix the cache corresponds to.
    Do not "simplify" this back to `tracked_matrix`.
    """
    return write_release(
        combine(Path("artifacts_phase0_3/01_PHASE0_Equipment_Matrix_1.xlsx")),
        tmp_path / "em2.xlsx",
        rules=_RULES,
    ).path


class TestItCarriesWhatItCan:
    def test_the_tracked_cache_survives(self, em2: Path, tmp_path: Path) -> None:
        """Measured, not asserted at a number: what matters is that the answers
        arrive, and the report says how many did."""
        out = tmp_path / "clustered.json"
        report = migrate(Path("artifacts_phase0_3/04_PHASE3_vendor_cache.json"), em2, out)
        assert report.carried > 0
        assert out.is_file()
        assert json.loads(out.read_text())

    def test_a_carried_entry_states_no_evidence_level(
        self, em2: Path, tmp_path: Path
    ) -> None:
        """The answering model was never asked. Stamping a level onto it would
        let it pass A4, which is the assertion that exists to catch exactly the
        fact that nobody knows where these figures came from."""
        from pharma_layout.vendor.evidence import UNSTATED  # noqa: PLC0415
        from pharma_layout.vendor.model import VendorCache  # noqa: PLC0415

        out = tmp_path / "clustered.json"
        migrate(Path("artifacts_phase0_3/04_PHASE3_vendor_cache.json"), em2, out)
        cache = VendorCache.load(out)
        models = [model for entry in cache.entries.values() for model in entry]
        assert models
        assert all(model.evidence_level == UNSTATED for model in models)

    def test_it_names_what_it_could_not_place(self, em2: Path, tmp_path: Path) -> None:
        """An entry whose old key matches no requirement of this matrix is not
        an error and is not silence either -- it is an answer for a plant this
        workbook does not describe, and the report says so."""
        out = tmp_path / "clustered.json"
        report = migrate(Path("artifacts_phase0_3/04_PHASE3_vendor_cache.json"), em2, out)
        assert isinstance(report.stranded, tuple)

    def test_it_does_not_overwrite_its_input(self, em2: Path, tmp_path: Path) -> None:
        """A migration that edits the file it reads has no undo, and this one
        cannot be re-derived: the old keys are gone once they are gone."""
        legacy = tmp_path / "legacy.json"
        legacy.write_text(
            Path("artifacts_phase0_3/04_PHASE3_vendor_cache.json").read_text()
        )
        before = legacy.read_bytes()
        migrate(legacy, em2, tmp_path / "clustered.json")
        assert legacy.read_bytes() == before


class TestItMergesRatherThanPicks:
    """Option collapsing out of the cluster key (Ruling 1) means several old
    per-Option entries now reach the same cluster. §7's four-candidate
    shortlist is a research budget for Stage C2's discovery, not a ceiling on
    what a migration may carry across -- so a shared cluster's migrated entry
    must hold every contributor's models, not one contributor's chosen over
    the rest."""

    def test_a_shared_cluster_gains_more_than_any_one_old_entry_had(
        self, em2: Path, tmp_path: Path
    ) -> None:
        from pharma_layout.matrix.plantsource import read_plant  # noqa: PLC0415
        from pharma_layout.vendor.clusters import cluster_of  # noqa: PLC0415
        from pharma_layout.vendor.migrate import legacy_key_for  # noqa: PLC0415

        legacy_path = Path("artifacts_phase0_3/04_PHASE3_vendor_cache.json")
        legacy = json.loads(legacy_path.read_text())
        source = read_plant(em2)

        per_cluster: dict[str, set[str]] = {}
        for requirement in source.requirements:
            key = legacy_key_for(source, requirement)
            if key is not None and key in legacy:
                per_cluster.setdefault(cluster_of(requirement).key, set()).add(key)
        shared = {key: keys for key, keys in per_cluster.items() if len(keys) > 1}
        assert shared, "the tracked matrix no longer has a cluster more than one old key reaches"
        cluster_key, old_keys = next(iter(shared.items()))
        largest_single = max(len(legacy[key].get("models", [])) for key in old_keys)

        out = tmp_path / "clustered.json"
        migrate(legacy_path, em2, out)
        merged = json.loads(out.read_text())[cluster_key]
        assert len(merged["models"]) > largest_single

    def test_the_ranks_are_contiguous_from_one(self, em2: Path, tmp_path: Path) -> None:
        """`VendorCache.ranked` finds a model by scanning for its rank; a gap
        or a restart mid-cluster would make Choice 2 or 3 resolve to nothing."""
        out = tmp_path / "clustered.json"
        migrate(Path("artifacts_phase0_3/04_PHASE3_vendor_cache.json"), em2, out)
        for entry in json.loads(out.read_text()).values():
            ranks = [model["rank"] for model in entry["models"]]
            assert ranks == list(range(1, len(ranks) + 1))


@pytest.fixture
def plant(em2: Path):
    """The register the seven-axis cache was keyed against."""
    from pharma_layout.matrix.plantsource import read_plant  # noqa: PLC0415

    return read_plant(em2)


class TestTheSevenAxisMigration:
    """Stage C5 added automation as §6's eighth axis, so a cache keyed on the
    seven no longer matches anything.

    The failure this guards is the pretend migration: copying an answer into
    the three automation keys it now spans and calling it answered. The
    question that produced it never mentioned automation, so it is a candidate
    for all three and an answer to none -- and §9's gate has to see that.
    """

    def _seven_axis_cache(self, plant, tmp_path: Path) -> Path:
        """A cache keyed the way Stage C4 left it: cluster key minus automation."""
        from pharma_layout.vendor.clusters import cluster_of  # noqa: PLC0415

        entries = {}
        for requirement in plant.requirements:
            seven = cluster_of(requirement).key.rsplit("|", 1)[0]
            entries[seven] = {
                "models": [
                    {
                        "rank": rank,
                        "equipment_model_name": f"M-{rank}",
                        "manufacturer": "Maker",
                        "approx_cost_inr": 1_000_000,
                        "market_rating": 4.0,
                        "rated_capacity_display": "x",
                        "throughput_limited": False,
                        "length_m": 2.0,
                        "width_m": 1.0,
                        "height_m": 2.0,
                        "service_clearance": "1.0 m all sides",
                        "supports_automation": "supported",
                    }
                    for rank in (1, 2)
                ]
            }
        path = tmp_path / "seven.json"
        path.write_text(json.dumps(entries, indent=2), encoding="utf-8")
        return path

    def test_every_seven_axis_entry_reaches_its_automation_keys(
        self, plant, em2: Path, tmp_path: Path
    ) -> None:
        cache = self._seven_axis_cache(plant, tmp_path)
        report = migrate(cache, em2, tmp_path / "eight.json")
        seven = len(json.loads(cache.read_text()))
        assert report.carried == seven * 3

    def test_a_carried_model_states_no_automation_verdict(
        self, plant, em2: Path, tmp_path: Path
    ) -> None:
        """The heart of it. The cached record said `supported`; the question it
        answered never named an automation architecture, so the carried copy
        must not repeat the claim."""
        cache = self._seven_axis_cache(plant, tmp_path)
        migrate(cache, em2, tmp_path / "eight.json")
        moved = json.loads((tmp_path / "eight.json").read_text())
        for entry in moved.values():
            for model in entry["models"]:
                assert model["supports_automation"] == "unknown"
                assert model["automation_stated"] is False

    def test_the_physical_facts_survive(self, plant, em2: Path, tmp_path: Path) -> None:
        """Dimensions and clearances are the least automation-dependent facts in
        the entry and were paid for. Discarding them would make the migration a
        deletion with extra steps."""
        cache = self._seven_axis_cache(plant, tmp_path)
        migrate(cache, em2, tmp_path / "eight.json")
        moved = json.loads((tmp_path / "eight.json").read_text())
        model = next(iter(moved.values()))["models"][0]
        assert model["length_m"] == 2.0
        assert model["service_clearance"] == "1.0 m all sides"

    def test_a_carried_entry_is_withheld_by_section_nine(
        self, plant, em2: Path, tmp_path: Path
    ) -> None:
        """The consequence that makes the flag worth having."""
        from pharma_layout.vendor.gates import gate_report  # noqa: PLC0415
        from pharma_layout.vendor.vendors import VendorCache  # noqa: PLC0415

        cache = self._seven_axis_cache(plant, tmp_path)
        migrate(cache, em2, tmp_path / "eight.json")
        loaded = VendorCache.load(tmp_path / "eight.json")
        model = next(iter(loaded.entries.values()))[0]
        report = gate_report(
            plant.requirements[0], model, structure="SINGLE", sizing=None
        )
        assert report.of("automation / data integrity").outcome == "UNRESOLVED"
