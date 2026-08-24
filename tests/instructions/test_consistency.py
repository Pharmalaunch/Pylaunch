"""§23a: the document read against itself, before anything reads it against code."""

from __future__ import annotations

from pharma_layout.instructions.consistency import check
from pharma_layout.instructions.registry import SLOTS, slot


class TestFindingAContradiction:
    def test_a_reference_to_a_clause_the_document_lacks_is_dangling(self) -> None:
        """Inside the document's own numbering range, an absent clause is a defect."""
        doc = "## 1. One\n\nResolved under §9.\n\n## 12. Twelve\n\nb\n"
        result = check(doc)
        assert [(d.cited_in, d.ref) for d in result.dangling] == [("1", "9")]
        assert not result.is_clean

    def test_a_reference_the_document_has_is_not(self) -> None:
        doc = "## 1. One\n\nResolved under §9.\n\n## 9. Nine\n\nBody.\n"
        assert check(doc).is_clean

    def test_a_reference_above_the_documents_range_is_read_as_external(self) -> None:
        """The heuristic, stated as a test so its cost is visible.

        `§211.42` is 21 CFR and `§9` in a nine-clause document is a defect, and
        nothing in the notation separates them -- both are a section sign and a
        number. The numbering does: a leading number above every top-level
        clause the document has cannot be one of its own. The trade is a rare
        false negative -- a genuinely missing high-numbered clause reads as
        external -- against flagging every regulatory citation in every
        document, which would bury the real findings.
        """
        doc = "## 1. One\n\nPer §211.42.\n"
        assert check(doc).external == ("211.42",)
        assert check(doc).dangling == ()

    def test_a_repeated_clause_number_is_reported(self) -> None:
        doc = "## 4. Four\n\nb\n\n## 4. Four again\n\nb\n"
        assert check(doc).duplicated == ("4",)

    def test_a_heading_that_skips_a_level_is_reported(self) -> None:
        """A hole in the outline is how a clause acquires the wrong parent."""
        doc = "## 1. One\n\nb\n\n#### 1a. Deep\n\nb\n"
        assert check(doc).level_jumps == ("1a",)

    def test_an_unnumbered_heading_is_not_a_contradiction(self) -> None:
        doc = "# A Title\n\nb\n\n## 1. One\n\nb\n"
        result = check(doc)
        assert result.unnumbered == ("A Title",)
        assert result.dangling == ()


class TestWhatIsNotADefect:
    """Two shapes that look like a missing clause and are not."""

    def test_a_range_over_existing_clauses_resolves(self) -> None:
        """Step 5 writes `§§8p-8t`, which is a span and not a hyphenated id."""
        doc = "## 8p. P\n\nb\n\n## 8t. T\n\nb\n\n## 9. Nine\n\nCovered by §§8p-8t.\n"
        assert check(doc).is_clean

    def test_a_range_whose_endpoints_are_missing_is_still_dangling(self) -> None:
        doc = "## 9. Nine\n\nCovered by §§8p-8t.\n"
        assert [d.ref for d in check(doc).dangling] == ["8p-8t"]

    def test_a_hyphenated_clause_id_is_matched_exactly_not_as_a_range(self) -> None:
        doc = "## 16e-1. Sub\n\nb\n\n## 17. S\n\nUnder §16e-1.\n"
        assert check(doc).is_clean

    def test_a_citation_of_another_body_of_rules_is_separated(self) -> None:
        """Step 6 cites 21 CFR §211.42 with the same sign it uses for itself."""
        doc = "## 1. One\n\nPer 21 CFR §211.42 and §211.46.\n\n## 2. Two\n\nb\n"
        result = check(doc)
        assert result.external == ("211.42", "211.46")
        assert result.dangling == ()
        assert result.is_clean

    def test_an_external_number_is_judged_against_this_document_not_a_constant(self) -> None:
        """A document that really does have a §211 keeps its own reference."""
        doc = "## 211. Two-eleven\n\nb\n\n## 212. Next\n\nSee §211.\n"
        assert check(doc).is_clean
        assert check(doc).external == ()


class TestTheCommittedScripts:
    """Run against every script we ship. The result is a finding, not a pass.

    These assertions record what is true today so a change to any document, or
    to the checker, has to be looked at. They are deliberately specific: a test
    that only asserted "no crash" would let a real contradiction appear silently.
    """

    def test_step_five_is_internally_consistent(self) -> None:
        """The specification we are migrating to holds together. It passes §23a."""
        body = slot("step-5").packaged()
        assert body is not None
        result = check(body)
        assert result.clauses == 140
        assert result.is_clean, result.summary()

    def test_step_six_cites_two_clauses_it_never_defines(self) -> None:
        """A real defect in the document, found by reading it against itself.

        §1.1 and §7.1 are cited seven times between them and neither has a
        heading. Recorded here so that fixing the document is a decision
        somebody takes, rather than something this test starts failing over.
        """
        body = slot("step-6").packaged()
        assert body is not None
        result = check(body)
        assert sorted({d.ref for d in result.dangling}) == ["1.1", "7.1"]

    def test_no_committed_script_repeats_a_clause_number(self) -> None:
        for record in SLOTS:
            body = record.packaged()
            if body is None:
                continue
            assert check(body).duplicated == (), record.slot_id
