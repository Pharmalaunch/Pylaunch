"""Properties of text measurement, over generated strings.

Every card width, column boundary and wrap decision on the sheet resolves to
:meth:`FontMetrics.advance`, :meth:`wrap` or :meth:`truncate`. A defect here is
not local: it is every containment gate reporting overruns, or -- worse -- not
reporting them. The zone-header collision fixed earlier this session came from
one caller misreading `wrap`'s contract, so the contract is asserted here
rather than described in a docstring.
"""

from __future__ import annotations

from decimal import Decimal

from hypothesis import assume, given
from hypothesis import strategies as st

from pharma_layout.metrics import HELVETICA, JETBRAINS_MONO, FontMetrics

# Printable Latin text of the kind a matrix carries: names, models, units.
words = st.text(
    alphabet=st.characters(min_codepoint=33, max_codepoint=126), min_size=1, max_size=18
)
phrases = st.lists(words, min_size=1, max_size=12).map(" ".join)
sizes = st.integers(min_value=5, max_value=40).map(Decimal)
limits = st.integers(min_value=1, max_value=2000).map(Decimal)
faces = st.sampled_from([JETBRAINS_MONO, HELVETICA])


class TestAdvance:
    @given(text=phrases, size=sizes)
    def test_monospace_advance_is_exactly_proportional(self, text: str, size: Decimal) -> None:
        """Every glyph is 600/1000 em, so the width is the character count.

        This is what makes setting the sheet in capitals safe, and what the
        `text_case` guard depends on being true.
        """
        expected = Decimal(len(text)) * size * Decimal(6) / Decimal(10)
        assert JETBRAINS_MONO.advance(text, size) == expected

    @given(a=phrases, b=phrases, size=sizes, face=faces)
    def test_advance_is_additive_over_concatenation(
        self, a: str, b: str, size: Decimal, face: FontMetrics
    ) -> None:
        """No kerning, so measuring the halves and the whole must agree.

        Layout measures a label and the renderer measures the same label after
        a prefix has been added; if these two ever disagreed the reserve and
        the drawing would differ by the difference.
        """
        assert face.advance(a + b, size) == face.advance(a, size) + face.advance(b, size)

    @given(text=phrases, size=sizes, face=faces)
    def test_advance_is_never_negative(self, text: str, size: Decimal, face: FontMetrics) -> None:
        assert face.advance(text, size) >= 0

    @given(text=phrases, size=sizes, spacing=st.integers(0, 5).map(Decimal), face=faces)
    def test_letter_spacing_is_applied_per_gap_not_per_glyph(
        self, text: str, size: Decimal, spacing: Decimal, face: FontMetrics
    ) -> None:
        """An n-character run has n-1 gaps.

        Charging per glyph overstates a tracked label by a full character,
        which on a corridor band is the difference between fitting and not.
        """
        plain = face.advance(text, size)
        tracked = face.advance(text, size, letter_spacing=spacing)
        gaps = max(0, len(text) - 1)
        assert tracked == plain + spacing * Decimal(gaps)


class TestWrap:
    @given(text=phrases, limit=limits, size=sizes, face=faces)
    def test_no_word_is_lost_or_reordered(
        self, text: str, limit: Decimal, size: Decimal, face: FontMetrics
    ) -> None:
        """The room name is reproduced verbatim and never abbreviated.

        Two change rooms differing only in their closing words must not render
        identically, which is the whole reason wrapping exists rather than
        truncation.
        """
        lines = face.wrap(text, size, limit)
        assert " ".join(lines).split() == text.split()

    @given(text=phrases, limit=limits, size=sizes, face=faces)
    def test_every_line_fits_unless_it_is_one_unsplittable_word(
        self, text: str, limit: Decimal, size: Decimal, face: FontMetrics
    ) -> None:
        """`wrap`'s real contract, stated as an assertion.

        A single word wider than the limit is emitted whole on its own line --
        splitting it would reintroduce the ambiguity wrapping exists to avoid.
        Every *other* line must fit. Reading "one line" as "it fits" is what
        overprinted `Capping` with its own stage note.
        """
        for line in face.wrap(text, size, limit):
            if len(line.split()) > 1:
                assert face.advance(line, size) <= limit, line

    @given(text=phrases, limit=limits, size=sizes, face=faces)
    def test_wrapping_is_idempotent_on_a_single_line(
        self, text: str, limit: Decimal, size: Decimal, face: FontMetrics
    ) -> None:
        lines = face.wrap(text, size, limit)
        if len(lines) == 1:
            assert face.wrap(lines[0], size, limit) == lines

    @given(text=phrases, size=sizes, face=faces)
    def test_a_generous_limit_yields_one_line(
        self, text: str, size: Decimal, face: FontMetrics
    ) -> None:
        wide = face.advance(text, size) + Decimal(1)
        assert len(face.wrap(text, size, wide)) == 1


class TestTruncate:
    @given(text=phrases, limit=limits, size=sizes, face=faces)
    def test_the_result_never_exceeds_the_limit(
        self, text: str, limit: Decimal, size: Decimal, face: FontMetrics
    ) -> None:
        """No exceptions. This assertion used to carry one -- output equal to
        the bare ellipsis was excused as "stated behaviour: there is nothing
        shorter to return" -- which was the test being written around the code.
        There is something shorter: nothing."""
        out = face.truncate(text, size, limit)
        assert face.advance(out, size) <= limit, repr(out)

    def test_a_box_narrower_than_the_ellipsis_gets_nothing(self) -> None:
        """The counterexample that removed the carve-out above, pinned.

        At size 5 the mark advances 2.92 units, so a 1-unit limit fits neither
        the text nor the mark. Returning the mark drew 5 units into a 1-unit
        box -- wider than the 2.78-unit text it was replacing.
        """
        assert HELVETICA.truncate("0", Decimal(5), Decimal(1)) == ""
        assert HELVETICA.advance("…", Decimal(5)) > Decimal(1)
        #: A limit the mark exactly fills still gets the mark.
        assert HELVETICA.truncate("00", Decimal(5), HELVETICA.advance("…", Decimal(5))) == "…"

    @given(text=phrases, size=sizes, face=faces)
    def test_text_that_fits_is_returned_untouched(
        self, text: str, size: Decimal, face: FontMetrics
    ) -> None:
        wide = face.advance(text, size)
        assert face.truncate(text, size, wide) == text

    @given(text=phrases, limit=limits, size=sizes, face=faces)
    def test_truncation_never_lengthens(
        self, text: str, limit: Decimal, size: Decimal, face: FontMetrics
    ) -> None:
        assume(face.advance(text, size) > limit)
        assert face.advance(face.truncate(text, size, limit), size) <= face.advance(text, size)


class TestFits:
    @given(text=phrases, limit=limits, size=sizes, face=faces)
    def test_fits_agrees_with_advance(
        self, text: str, limit: Decimal, size: Decimal, face: FontMetrics
    ) -> None:
        assert face.fits(text, size, limit) == (face.advance(text, size) <= limit)
