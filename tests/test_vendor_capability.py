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
    def test_the_transport_that_answered_is_the_only_safe_research(
        self, transport: str
    ) -> None:
        assert capability_of(transport).safe_research == (transport,)

    def test_nothing_is_conditional_or_prohibited(self) -> None:
        """Not an omission. §1A's CONDITIONAL and PROHIBITED_INTERACTIVE are
        direct URL fetch, browser control, connectors and networked code --
        none of which this package has, and A20 asserts they are empty rather
        than trusting that they would be."""
        found = capability_of("cli")
        assert found.conditional == ()
        assert found.prohibited == ()

    def test_an_offline_fill_claims_no_research_capability(self) -> None:
        """A cache filled with no transport was not researched, and a map
        claiming otherwise would let A18 pass over answers nobody looked up."""
        assert capability_of("").safe_research == ()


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
        assert from_json({}) == Capability((), (), (), ())
