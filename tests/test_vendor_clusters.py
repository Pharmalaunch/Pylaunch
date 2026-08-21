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

    def test_a_cluster_never_exceeds_its_requirements(self, source) -> None:
        """Until Stage C5 this asserted a *material* saving -- fewer than
        two-thirds of the requirement count -- and that premise no longer holds.

        On this register the seven-axis saving was **entirely** the collapse of
        the three Options: 30 clusters for 90 requirements, because each of its
        30 equipment categories appeared once per Option. Stage C5 established
        that collapse was wrong -- the Options demand different automation and
        so different machines -- and un-doing it returns 90 clusters for 90
        requirements. The saving here is now zero, and that is the correct
        answer rather than a regression.

        Clustering still earns its place on a register carrying two equipment
        classes that share all eight axes; this reference register carries
        none. What survives as an invariant is the ceiling: a pool is per
        cluster, so clusters can never outnumber the requirements that produced
        them."""
        found = clusters_in(source)
        assert len(found) <= len(source.requirements)

    def test_requirements_sharing_all_eight_axes_still_merge(self, source) -> None:
        """The concept, tested directly rather than through a count this
        register cannot demonstrate: two requirements alike on all eight axes
        are one research question."""
        first = source.requirements[0]
        twin = replace(first, rid="ER-9999", sequence="999")
        assert cluster_of(first).key == cluster_of(twin).key

    def test_the_order_is_the_registers_own(self, source) -> None:
        """A research queue is walked in order and its cost is real. Sorting it
        would make the queue a function of the strings rather than of the
        plant."""
        found = clusters_in(source)
        first = next(iter(found.values()))[0]
        assert first.rid == source.requirements[0].rid


class TestTheEighthAxis:
    """§6's seven axes decide GMP compatibility; automation decides which
    machine. Option stays out -- it is a commercial label, and §6 says not to
    re-search for one -- and this does not, because Tab 1 states it as a
    technical requirement on every row.

    The failure this guards is the one the sheet actually had: all three
    Options of a requirement sharing one pool, one model and one price, so a
    Premium plant and a Lowest-cost plant totalled the same rupee figure.
    """

    def test_the_signature_carries_automation(self, source) -> None:
        assert hasattr(cluster_of(source.requirements[0]), "automation")

    def test_two_requirements_differing_only_in_automation_do_not_share(
        self, source
    ) -> None:
        """The whole point of the stage, as an inequality."""
        first = source.requirements[0]
        other = replace(first, automation="Manual (Operator-Controlled)")
        assert cluster_of(first).key != cluster_of(other).key

    def test_option_still_does_not_split_a_cluster(self, source) -> None:
        """§6: "Do not perform a new discovery search merely because Option
        changes." Two requirements alike but for the Option label share a pool,
        and this stage must not quietly change that."""
        first = source.requirements[0]
        other = replace(first, option="3 - Lowest-cost")
        assert cluster_of(first).key == cluster_of(other).key

    def test_the_axis_multiplies_the_pool_by_the_automation_levels(
        self, source
    ) -> None:
        """Asserted as a relationship, not a count: the reference fixture and
        the production register carry different numbers of equipment classes
        (30 against 29) and a hardcoded total would pin this test to whichever
        one it was written against.

        The register states three automation levels evenly, so every
        seven-axis cluster splits into exactly three."""
        eight = clusters_in(source)
        seven = {key.rsplit("|", 1)[0] for key in eight}
        levels = {" ".join(r.automation.split()).casefold() for r in source.requirements}
        assert len(levels) == 3
        assert len(eight) == len(seven) * len(levels)

    def test_the_automation_axis_is_folded_like_the_others(self, source) -> None:
        """Spacing and case are not a technical difference, and a register that
        picked up a double space would otherwise research the same machine
        twice."""
        first = source.requirements[0]
        other = replace(first, automation=f"  {first.automation.upper()}  ")
        assert cluster_of(first).key == cluster_of(other).key
