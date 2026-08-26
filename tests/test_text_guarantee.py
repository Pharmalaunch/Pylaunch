"""§16g: no mandatory information may depend on a glyph that might be absent.

    Regardless of the bound face, every rendered string is first folded to the
    ASCII repertoire under §5e so that an accented letter, a typographic dash, a
    micro sign, a degree sign or a comparison glyph can never silently
    disappear.                                                          -- §16g

"Silently" is the whole of it. A missing glyph does not announce itself -- it
renders as a blank, a box, or nothing -- and the sentence around it still reads
as though it says what it says.

Measured before this landed: 211 non-ASCII characters on one tracked sheet. The
middle dot separating every banner field (190), the section sign in legend
labels and banner notes (14), a horizontal ellipsis (1), and six occurrences of
U+2B1A -- a dotted square used as the room-footprint mark, which is a pictogram
drawn as a font glyph and something §16g forbids in as many words: "symbols,
arrowheads, pressure icons, pictogram marks, door swings, shutters, vehicles,
utility marks and site marks are drawn geometry, never font glyphs".

§5e permits keeping an unfolded original "where the render path can prove the
glyph is available", and this build embeds its own face, so it could. §16g does
not permit it: it folds first and asks afterwards, and the register workbooks
are where §5e says the unfolded original lives.
"""

from __future__ import annotations

from pathlib import Path

import pytest

from pharma_layout.config.loader import load_config
from pharma_layout.pipeline import RunContext, generate
from pharma_layout.render.ascii import fold

FIXTURE = Path(__file__).parent / "fixtures" / "supplied_matrix_reference.xlsx"


@pytest.fixture(scope="module")
def run(tmp_path_factory: pytest.TempPathFactory):
    if not FIXTURE.is_file():
        pytest.skip(f"{FIXTURE.name} is not tracked here")
    out = tmp_path_factory.mktemp("ascii")
    return generate(FIXTURE, RunContext.build(load_config(), out, option="1"))


class TestNothingDrawnLeavesTheRepertoire:
    def test_no_ledger_text_carries_a_non_ascii_character(self, run) -> None:
        offenders = [
            f"{e.role}: {ch!r} (U+{ord(ch):04X}) in {str(e.text)[:48]!r}"
            for sheet in run.sheets
            for e in sheet.ledger
            if e.text
            for ch in str(e.text)
            if ord(ch) > 127
        ]
        assert offenders == []

    def test_and_the_emitted_file_agrees_with_the_ledger(self, run) -> None:
        """The ledger records the folded string, so a gate reading it sees what
        a plotter receives. That is only true if the file was folded too."""
        for path in (p for p in run.artifacts if p.suffix == ".svg"):
            body = path.read_text(encoding="utf-8")
            assert body.isascii(), path.name

    def test_the_sheet_is_not_empty_of_text(self, run) -> None:
        """A drawing with no strings would satisfy both of those trivially."""
        runs = [e for s in run.sheets for e in s.ledger if e.text]
        assert len(runs) > 200


class TestTheRoomMarkIsGeometry:
    """§16g: a pictogram mark is "drawn geometry, never font glyphs"."""

    def test_the_footprint_mark_is_drawn_not_typed(self, run) -> None:
        marks = [e for s in run.sheets for e in s.ledger if e.role == "ROOM_DIM_MARK"]
        assert all(not e.text for e in marks)

    def test_the_legend_keys_it_the_same_way(self, run) -> None:
        keys = [e for s in run.sheets for e in s.ledger if e.role == "LEGEND_FOOTPRINT"]
        assert keys, "the convention is drawn but not keyed"
        assert all(not e.text for e in keys)


class TestTheFoldItself:
    def test_it_leaves_ascii_alone(self) -> None:
        """Byte-identical, not merely equal: the common path must not rebuild."""
        text = "R-01 CHANGE ROOM 4.5 x 3.0 m"
        assert fold(text) is text

    def test_it_keeps_a_name_matchable(self) -> None:
        """An accent lost to a blank makes a name that matches no register row;
        folded to its base letter it still matches by eye."""
        assert fold("M\u00fcller-Wei\u00df") == "Muller-Weiss"

    def test_it_spells_out_what_has_no_letter(self) -> None:
        assert fold("\u00a716e") == "SEC 16e"
        assert fold("2.5 \u00d7 1.5 m") == "2.5 x 1.5 m"
        assert fold("\u2264 5 \u00b0C") == "<= 5  degC"

    def test_it_drops_only_what_it_cannot_render(self) -> None:
        """A symbol has no letter form, and turning one into a letter would be
        worse than losing it. Dropping is last, never first."""
        assert fold("a\u2b1ab") == "ab"

    def test_it_is_idempotent(self) -> None:
        once = fold("caf\u00e9 \u2014 \u00a75 \u2026")
        assert fold(once) == once
