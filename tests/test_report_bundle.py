"""Several artifacts as one archive, held to the same contract as one artifact.

A zip is an artifact. Every ``.docx`` and ``.xlsx`` this package writes is one
already, and each is repacked so its bytes follow from its content alone. A
bundle that skipped that would be the single output whose bytes moved between
two identical runs -- and it would move for the least interesting reason, the
minute somebody pressed the button.
"""

from __future__ import annotations

import zipfile
from pathlib import Path

import pytest

from pharma_layout.errors import ReportError
from pharma_layout.report.bundle import bundle
from pharma_layout.report.ooxml import EPOCH_ZIP, MEMBER_ATTR


@pytest.fixture
def three(tmp_path: Path) -> list[Path]:
    for name, body in (("b.txt", b"beta"), ("a.txt", b"alpha"), ("c.txt", b"gamma")):
        (tmp_path / name).write_bytes(body)
    return [tmp_path / "b.txt", tmp_path / "a.txt", tmp_path / "c.txt"]


class TestTheBytesFollowFromTheContent:
    def test_the_same_files_produce_the_same_bytes(self, three: list[Path]) -> None:
        assert bundle(three) == bundle(three)

    def test_the_order_asked_for_does_not_matter(self, three: list[Path]) -> None:
        """An archive is a set of members, not a sequence. Two callers listing
        the same files differently must not produce two different files."""
        assert bundle(three) == bundle(sorted(three, reverse=True))

    def test_no_timestamp_from_this_machine_reaches_the_archive(
        self, three: list[Path]
    ) -> None:
        """The one thing that would otherwise move between two identical runs:
        the minute the button was pressed."""
        with zipfile.ZipFile(_written(three)) as archive:
            stamps = {info.date_time for info in archive.infolist()}
        assert stamps == {EPOCH_ZIP}

    def test_no_permission_or_platform_from_this_machine_either(
        self, three: list[Path]
    ) -> None:
        """Both are facts about the writer, not about the content. An archive
        carrying them differs between two machines running the same input.

        The mode is pinned rather than zeroed: `ZipFile.writestr` substitutes
        its own default for a member whose attributes are zero, so zeroing it
        would put a library internal in the bytes instead of a stated value.
        """
        with zipfile.ZipFile(_written(three)) as archive:
            assert {i.external_attr for i in archive.infolist()} == {MEMBER_ATTR}
            assert {i.create_system for i in archive.infolist()} == {0}

    def test_a_changed_member_changes_the_archive(self, three: list[Path]) -> None:
        """The other half of the contract: identical bytes must mean identical
        content, so a determinism check comparing digests actually checks."""
        before = bundle(three)
        three[0].write_bytes(b"beta, revised")
        assert bundle(three) != before


class TestWhatComesOut:
    def test_the_members_are_the_files_under_their_own_names(
        self, three: list[Path]
    ) -> None:
        with zipfile.ZipFile(_written(three)) as archive:
            assert archive.namelist() == ["a.txt", "b.txt", "c.txt"]
            assert archive.read("a.txt") == b"alpha"

    def test_no_directory_component_reaches_the_archive(self, tmp_path: Path) -> None:
        """A member named with the path it came from would unpack into a tree
        of somebody else's folder names -- and an absolute one is a well-known
        way to write outside where the reader thought they were extracting."""
        nested = tmp_path / "deep" / "deeper"
        nested.mkdir(parents=True)
        (nested / "one.txt").write_bytes(b"x")
        with zipfile.ZipFile(_written([nested / "one.txt"])) as archive:
            assert archive.namelist() == ["one.txt"]


class TestWhatIsRefused:
    def test_an_empty_bundle_is_refused_rather_than_written(self) -> None:
        """A zip of nothing is a valid file and a useless one. Downloading it
        would read as success."""
        with pytest.raises(ReportError) as caught:
            bundle([])
        assert caught.value.code == "E-RPT-040"

    def test_two_files_with_one_name_are_refused_not_silently_merged(
        self, tmp_path: Path
    ) -> None:
        """Stored by base name, the second would overwrite the first and a
        reader would find eleven documents where twelve were promised. Renaming
        one would be this module inventing a name for somebody else's file."""
        (tmp_path / "left").mkdir()
        (tmp_path / "right").mkdir()
        (tmp_path / "left" / "report.docx").write_bytes(b"one")
        (tmp_path / "right" / "report.docx").write_bytes(b"two")
        with pytest.raises(ReportError) as caught:
            bundle([tmp_path / "left" / "report.docx", tmp_path / "right" / "report.docx"])
        assert caught.value.code == "E-RPT-041"

    def test_the_same_file_listed_twice_is_not_a_collision(self, three: list[Path]) -> None:
        """One path repeated is one member, not a conflict. A caller that
        concatenated two overlapping groups should get an archive, not a
        refusal."""
        assert bundle([three[0], three[0]]) == bundle([three[0]])


def _written(files: list[Path]) -> Path:
    out = files[0].parent / "bundle.zip"
    out.write_bytes(bundle(files))
    return out
