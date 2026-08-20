"""Step 3 §6 -- Research Clusters.

§6 permits one candidate pool per cluster and lists seven things that must be
technically compatible before two requirements may share one. The failure this
guards is a cluster that is too coarse: a pool researched for a non-sterile
transfer skid reused for a sterile one, which is a GMP downgrade arriving as a
cache hit.
"""

from __future__ import annotations

from dataclasses import replace
from pathlib import Path

import pytest

from pharma_layout.matrix.combine import combine
from pharma_layout.matrix.plantsource import read_plant
from pharma_layout.matrix.release import write_release
from pharma_layout.vendor.clusters import cluster_of, clusters_in

_RULES = {"sip": {"cycle_equipment": []}, "em": {"grade_a_prefixes": []}}


@pytest.fixture
def source(tracked_matrix: Path, tmp_path: Path):
    em2 = write_release(combine(tracked_matrix), tmp_path / "em2.xlsx", rules=_RULES).path
    return read_plant(em2)


class TestTheClusterSignature:
    def test_it_reads_every_axis_section_six_names(self, source) -> None:
        """Exactly §6's seven -- no more, no less. A signature short of one of
        them merges two requirements §6 says to keep apart; an extra one (the
        per-operation Equipment Function sentence, or Option) splits two
        requirements §6 says may share a pool."""
        first = cluster_of(source.requirements[0])
        for axis in (
            "category",  # §6's "function class" -- Equipment Category, not
            # Equipment Function: Step 1 writes a per-operation sentence into
            # Function, so keying on it made every requirement its own cluster.
            "sterile",
            "contact",  # §6's "product-contact/MOC" -- material and contact both
            "cleaning",
            "containment",
            "utilities",
            "cleanroom",
        ):
            assert hasattr(first, axis), axis
        assert not hasattr(first, "function")
        assert not hasattr(first, "option")

    def test_two_requirements_differing_only_in_sterility_do_not_share(
        self, source
    ) -> None:
        """The GMP downgrade §6 exists to prevent, as an equality."""
        first = source.requirements[0]
        other = replace(first, sip="Yes" if first.sip != "Yes" else "No")
        assert cluster_of(first).key != cluster_of(other).key

    def test_two_requirements_differing_only_in_name_do_share(self, source) -> None:
        """The reuse §6 exists to permit. Equipment Name is not one of §6's
        seven, and two requirements alike on all of them are one question."""
        first = source.requirements[0]
        other = replace(first, name=f"{first.name} (renamed)", rid="ER-9999")
        assert cluster_of(first).key == cluster_of(other).key


class TestTheClusterMap:
    def test_every_requirement_lands_in_exactly_one_cluster(self, source) -> None:
        found = clusters_in(source)
        placed = [r.rid for group in found.values() for r in group]
        assert sorted(placed) == sorted(r.rid for r in source.requirements)

    def test_there_are_fewer_clusters_than_requirements(self, source) -> None:
        """The whole point: §6 researches one pool per cluster, so a clustering
        that saved nothing would be a rename of the old per-requirement key.

        A bare `<` would pass on a clustering that saved one requirement in
        ninety -- real, but not worth the concept. This asserts a *material*
        saving: fewer than two-thirds of the requirement count."""
        found = clusters_in(source)
        assert len(found) < len(source.requirements) * 2 / 3

    def test_the_order_is_the_registers_own(self, source) -> None:
        """A research queue is walked in order and its cost is real. Sorting it
        would make the queue a function of the strings rather than of the
        plant."""
        found = clusters_in(source)
        first = next(iter(found.values()))[0]
        assert first.rid == source.requirements[0].rid
