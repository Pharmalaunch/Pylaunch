"""Step 3 §1A -- the capability map, as a record rather than a runtime probe.

§1A asks a run to classify its tools before invoking any of them. Ours has one
tool -- the transport that answers a fill -- and the classification is therefore
a fact about that fill, not about the run that later reads its cache. Recording
it is what makes §16's A18-A20 checkable: a claim about what a run did not do is
only verifiable if the run wrote down what it did.
"""

from __future__ import annotations

import pytest

from pharma_layout.vendor.capability import (
    Capability,
    as_json,
    capability_of,
    from_json,
)


class TestTheMap:
    def test_workbook_work_is_always_safe_local(self) -> None:
        """§1A: "SAFE_LOCAL = attached-file reading, deterministic calculations
        and workbook writing available without confirmation"."""
        found = capability_of("cli")
        assert any("workbook" in item for item in found.safe_local)

    @pytest.mark.parametrize("transport", ["cli", "api"])
    def test_the_transport_that_answered_is_the_only_indexed_search(
        self, transport: str
    ) -> None:
        assert capability_of(transport).safe_indexed_search == (transport,)

    def test_nothing_is_a_prohibited_direct_site_action(self) -> None:
        """Not an omission. §1A's PROHIBITED_DIRECT_SITE is direct URL
        open/fetch/download, browser control, vendor-site navigation,
        connectors, networked code, external scripts and installs -- none of
        which this package has, and A20 asserts the bucket is empty rather than
        trusting that it would be."""
        assert capability_of("cli").prohibited_direct_site == ()

    def test_an_offline_fill_claims_no_search_capability(self) -> None:
        """A cache filled with no transport was not researched, and a map
        claiming otherwise would let A18 pass over answers nobody looked up."""
        assert capability_of("").safe_indexed_search == ()


class TestItSurvivesTheCache:
    def test_a_map_round_trips_through_json(self) -> None:
        """It is written into a JSON file a person edits, so the shape has to
        be one JSON has."""
        found = capability_of("api")
        assert from_json(as_json(found)) == found

    def test_a_missing_map_reads_as_no_capability_at_all(self) -> None:
        """Every entry written before this stage has none. Reading that as
        "fully permission-safe" would be the assertion grading its own
        absence."""
        assert from_json({}) == Capability((), (), ())

    def test_a_map_written_under_the_old_names_still_reads(self) -> None:
        """§1A renamed the research bucket and merged CONDITIONAL into the
        prohibited one on 24 Aug. The tracked cache was written before that, and
        reading its map as empty would let A20 pass over a fill whose
        capabilities *were* recorded."""
        found = from_json(
            {
                "SAFE_LOCAL": ["attached-file reading"],
                "SAFE_RESEARCH": ["cli"],
                "CONDITIONAL": [],
                "PROHIBITED_INTERACTIVE": [],
            }
        )
        assert found.safe_indexed_search == ("cli",)
        assert found.prohibited_direct_site == ()
