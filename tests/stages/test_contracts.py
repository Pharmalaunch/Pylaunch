"""What each group promises the next, and what happens when it does not.

These are the tests that make a group *replaceable* rather than merely runnable.
A rewrite of group 2 is acceptable exactly when its output still satisfies
``assert_vendor_list`` -- so what that function requires has to be right, and it
has to be at least as strict as what both downstream readers actually read.
"""

from __future__ import annotations

import shlex
import shutil
from dataclasses import dataclass, fields
from decimal import Decimal
from pathlib import Path

import pytest
from openpyxl import load_workbook

from pharma_layout.errors import StageContractError
from pharma_layout.ingest.sources import COMBINED_SHEET, MASTER_SHEET
from pharma_layout.matrix.combine import COMBINED_TAB, FULL_TAB, SUMMARY_TAB
from pharma_layout.model.lineid import LINE_ID_HEADER
from pharma_layout.model.vendorjoin import BY_LINE_ID, BY_POSITION
from pharma_layout.stages import contracts
from pharma_layout.stages.contracts import (
    COMBINED_COLUMNS,
    EM2_TABS,
    MAKE_VENDOR_LIST,
    MASTER_COLUMNS,
    REMEDIATION_COMMANDS,
    VENDOR_JOIN_COLUMNS,
    VENDOR_PAYLOAD_COLUMNS,
    assert_em2,
    assert_source_workbook,
    assert_vendor_list,
)


def _invented(row: object) -> set[str]:
    """Which fields of a record built from an empty row hold a value anyway.

    A blank is `None` or the empty string, and nothing that merely *equals*
    one. This was written `value not in ("", 0, None)`, which exempts every
    zero-equivalent Python has -- `Decimal("0") == 0`, `0.0 == 0` and
    `False == 0` are all true -- so a cost field defaulting to `Decimal("0")`
    read as an empty cell and the probe saw nothing. A cost of zero reaching a
    schedule with nothing marking it as invented is the precise
    plausible-wrong-number this probe was added to catch, and it was the one
    shape the probe could not see.

    Zero *is* invented here, deliberately. Nothing in the file said zero, and
    every field this flags has only to be a column the contract requires --
    which is the safe direction for a probe about made-up numbers to err.
    """
    return {
        field.name
        for field in fields(row)
        if not (
            getattr(row, field.name) is None
            or (isinstance(getattr(row, field.name), str) and not getattr(row, field.name))
        )
    }


def _copy(src: Path, tmp_path: Path) -> Path:
    target = tmp_path / src.name
    shutil.copy(src, target)
    return target


def _rename_header(target: Path, was: str, now: str) -> None:
    """Rename one column of the first sheet, the way a hand edit would."""
    book = load_workbook(target)
    sheet = book.worksheets[0]
    for cell in sheet[1]:
        if str(cell.value).strip().casefold() == was.strip().casefold():
            cell.value = now
    book.save(target)


def _without_the_first_row(src: Path, tmp_path: Path) -> Path:
    """A Vendor List one row short of the pair §4.1 writes for every line."""
    target = _copy(src, tmp_path)
    book = load_workbook(target)
    book.worksheets[0].delete_rows(2)
    book.save(target)
    return target


class TestTheRealArtifactsSatisfyTheirOwnContracts:
    def test_a_freshly_written_em2_passes(self, canned: dict[str, Path]) -> None:
        """The load-bearing sanity check. A contract no real output satisfies is
        a contract that will be deleted the first time it fires."""
        assert_em2(canned["em2"])

    def test_a_freshly_written_vendor_list_passes(self, canned: dict[str, Path]) -> None:
        assert_vendor_list(canned["vendor_list"])

    def test_the_drugs_list_passes_the_entry_contract(self, canned: dict[str, Path]) -> None:
        assert_source_workbook(canned["drugs"])


class TestTheEmTwoContract:
    @pytest.mark.parametrize("tab", EM2_TABS)
    def test_dropping_any_tab_is_refused(
        self, tab: str, canned: dict[str, Path], tmp_path: Path
    ) -> None:
        target = _copy(canned["em2"], tmp_path)
        book = load_workbook(target)
        del book[tab]
        book.save(target)
        with pytest.raises(StageContractError) as caught:
            assert_em2(target)
        assert caught.value.code in {"E-STG-001", "E-STG-002"}
        assert tab in caught.value.message or tab.casefold()[:12] in caught.value.message

    def test_renaming_a_tab_for_one_reader_is_still_refused(
        self, canned: dict[str, Path], tmp_path: Path
    ) -> None:
        """Group 3 matches its sheets by lowercase prefix rather than by exact
        name, so a rename can leave group 2's reader working and group 3's
        finding nothing. That asymmetry is the reason this contract asserts a
        union rather than one reader's needs."""
        target = _copy(canned["em2"], tmp_path)
        book = load_workbook(target)
        book[FULL_TAB].title = "Renamed by hand"
        book.save(target)
        with pytest.raises(StageContractError) as caught:
            assert_em2(target)
        assert caught.value.code in {"E-STG-001", "E-STG-002"}

    @pytest.mark.parametrize("column", COMBINED_COLUMNS)
    def test_a_missing_tab_one_column_is_refused(
        self, column: str, canned: dict[str, Path], tmp_path: Path
    ) -> None:
        """Tab 1 is the plant equipment register (§7): a row is a requirement at
        an Option, and these four are what name it. A tab missing one states
        rows nothing downstream can identify, and Step 3's join key loses its
        left-hand side -- silently, because a reader that cannot find a column
        yields no rows rather than an error."""
        target = _copy(canned["em2"], tmp_path)
        book = load_workbook(target)
        sheet = book[COMBINED_TAB]
        for cell in sheet[1]:
            if str(cell.value).strip().casefold() == column.strip().casefold():
                cell.value = f"Renamed {column}"
        book.save(target)
        with pytest.raises(StageContractError) as caught:
            assert_em2(target)
        assert caught.value.code == "E-STG-003"
        assert column in caught.value.message

    @pytest.mark.parametrize("column", MASTER_COLUMNS)
    def test_a_missing_tab_two_column_is_refused(
        self, column: str, canned: dict[str, Path], tmp_path: Path
    ) -> None:
        """Grouping is defined by five of these; without them no two records can
        be judged the same machine, and the workbook groups everything or
        nothing without complaining. The sixth is what a Vendor List carrying no
        Line ID is matched against, and a tab without it refuses every such file
        put beside it.

        Asked of Tab 2 since §7 took two of these names off Tab 1 and the join
        followed them here. Checking only Tab 1 would have left this whole set
        unguarded: a workbook could drop `Equipment Name` from the tab the join
        reads and pass every contract in this module."""
        target = _copy(canned["em2"], tmp_path)
        book = load_workbook(target)
        sheet = book[FULL_TAB]
        for cell in sheet[1]:
            if str(cell.value).strip().casefold() == column.strip().casefold():
                cell.value = f"Renamed {column}"
        book.save(target)
        with pytest.raises(StageContractError) as caught:
            assert_em2(target)
        assert caught.value.code == "E-STG-011"
        assert column in caught.value.message

    def test_a_drugs_list_offered_as_a_step_two_workbook_is_refused(
        self, canned: dict[str, Path]
    ) -> None:
        with pytest.raises(StageContractError):
            assert_em2(canned["drugs"])

    def test_a_file_that_is_not_there_says_so(self, tmp_path: Path) -> None:
        with pytest.raises(StageContractError) as caught:
            assert_em2(tmp_path / "absent.xlsx")
        assert caught.value.code == "E-STG-006"

    def test_a_file_that_is_not_a_workbook_says_so(self, tmp_path: Path) -> None:
        target = tmp_path / "not-a-workbook.xlsx"
        target.write_text("this is plain text", encoding="utf-8")
        with pytest.raises(StageContractError) as caught:
            assert_em2(target)
        assert caught.value.code == "E-STG-007"


class TestTheVendorListContract:
    @pytest.mark.parametrize("column", VENDOR_JOIN_COLUMNS + VENDOR_PAYLOAD_COLUMNS)
    def test_dropping_any_required_column_is_refused(
        self, column: str, canned: dict[str, Path], tmp_path: Path
    ) -> None:
        """Both vendor readers are tolerant -- an unrecognised header is skipped
        and a missing one yields no rows rather than an error. So the failure
        this converts into a sentence is a facility built with every vendor
        field blank and no complaint anywhere."""
        target = _copy(canned["vendor_list"], tmp_path)
        book = load_workbook(target)
        sheet = book.worksheets[0]
        for cell in sheet[1]:
            if str(cell.value).strip().casefold() == column:
                cell.value = f"Renamed {column}"
        book.save(target)
        with pytest.raises(StageContractError) as caught:
            assert_vendor_list(target)
        assert caught.value.code in {"E-STG-004", "E-STG-005"}
        assert column in caught.value.message

    def test_an_empty_workbook_says_it_has_no_header(self, tmp_path: Path) -> None:
        from openpyxl import Workbook  # noqa: PLC0415

        target = tmp_path / "empty.xlsx"
        Workbook().save(target)
        with pytest.raises(StageContractError) as caught:
            assert_vendor_list(target)
        assert caught.value.code == "E-STG-009"


class TestTheContractsDoNotDriftBelowTheirReaders:
    def test_the_em2_tabs_cover_both_readers(self) -> None:
        """Group 2 resolves tabs by exact name and group 3 by lowercase prefix.
        If either reader's constants move, this fails rather than the contract
        silently accepting a file one of them cannot read."""
        folded = {tab.casefold() for tab in EM2_TABS}
        assert {COMBINED_TAB.casefold(), FULL_TAB.casefold(), SUMMARY_TAB.casefold()} <= folded
        assert any(tab.startswith(MASTER_SHEET) for tab in folded)
        assert any(tab.startswith(COMBINED_SHEET) for tab in folded)

    def test_the_join_and_payload_columns_are_columns_the_writer_emits(self) -> None:
        """A contract that demanded a column nobody writes would reject every
        file the tool itself produces; one that demanded less than the readers
        need would pass a file that joins to nothing. Checking both required
        groups against what §4.3's writer actually emits is what keeps this
        contract on the narrow path between the two."""
        from pharma_layout.vendor.vendors import COLUMNS  # noqa: PLC0415

        written = {name.strip().casefold() for name in COLUMNS}
        required = set(VENDOR_JOIN_COLUMNS) | set(VENDOR_PAYLOAD_COLUMNS)
        assert required <= written, sorted(required - written)

    def test_the_payload_columns_are_what_the_downstream_reads(self) -> None:
        from pharma_layout.tiers.vendorlist import _COLUMNS  # noqa: PLC0415

        assert set(VENDOR_PAYLOAD_COLUMNS) <= set(_COLUMNS)

    def test_every_vendor_column_the_join_reads_is_required(self) -> None:
        """The invariant, derived rather than pinned.

        A test naming today's strings would have passed while the contract was
        a column short of its own reader -- which is exactly what it was: the
        join read 'Equipment Category' off a vendor row and the contract did not
        ask for it, so a replacement Step 3 could omit it, be certified here, and
        fail in the join. `VENDOR_JOIN_COLUMNS` is now `VENDOR_KEY_COLUMNS`
        itself, folded, so that half can no longer drift at all; what this still
        has teeth on is `CHOICE_COLUMN`, which the join reads and which the
        *payload* list is what covers.
        """
        from pharma_layout.model.vendorjoin import (  # noqa: PLC0415
            CHOICE_COLUMN,
            VENDOR_KEY_COLUMNS,
        )

        reads = {name.strip().casefold() for name in (*VENDOR_KEY_COLUMNS, CHOICE_COLUMN)}
        required = set(VENDOR_JOIN_COLUMNS) | set(VENDOR_PAYLOAD_COLUMNS)
        assert reads <= required, sorted(reads - required)

    def test_the_line_id_is_the_one_column_deliberately_not_required(self) -> None:
        """The exemption, stated on both sides so it cannot be mistaken for the
        same oversight.

        The join prefers the identity and does not need it: a file carrying none
        takes the position route. Requiring it would refuse every Vendor List
        written before it existed, and every matrix that predates the column --
        which is why neither contract asks for it.
        """
        required = set(VENDOR_JOIN_COLUMNS) | set(VENDOR_PAYLOAD_COLUMNS)
        assert LINE_ID_HEADER.strip().casefold() not in required
        assert LINE_ID_HEADER.strip().casefold() not in {
            name.strip().casefold() for name in COMBINED_COLUMNS
        }

    def test_no_column_the_tier_reader_invents_a_value_for_is_optional(self) -> None:
        """Asked of the reader rather than assumed of the list.

        A column this contract does not demand usually reads downstream as a
        blank, which is visible. One does not: `tiers.vendorlist.record`
        substitutes 1 for a missing quantity and `tiers.model` prefers any
        non-zero vendor quantity over the matrix's own count, so a file omitting
        it prices every line at one machine and nothing marks the figure as
        invented -- a plausible wrong number in a cost schedule, which is worse
        than a blank.

        So this builds a record from an empty row and asks which fields came
        back holding something nobody supplied. A second field growing a default
        fails here rather than in a report.
        """
        from pharma_layout.tiers.vendorlist import _COLUMNS, record  # noqa: PLC0415

        invented = _invented(record({}))
        assert invented, "the probe found no substituted field; has record() changed shape?"

        columns = {header for header, field in _COLUMNS.items() if field in invented}
        required = set(VENDOR_JOIN_COLUMNS) | set(VENDOR_PAYLOAD_COLUMNS)
        assert columns <= required, sorted(columns - required)

    def test_the_probe_can_see_a_field_that_defaults_to_a_zero(self) -> None:
        """The probe, probed -- because it could not see the worst case.

        Written as `value not in ("", 0, None)` it exempted every
        zero-equivalent: `Decimal("0")`, `0.0` and `False` all compare equal to
        `0`. So the reader could grow a cost defaulting to zero, the contract
        could stop requiring the cost column, and the test above would still
        pass while a schedule priced a machine at nothing. Ordinary defaults
        were caught -- a rating of "unrated" was -- which is what made the hole
        hard to notice.
        """

        @dataclass(frozen=True)
        class _Reader:
            cost: Decimal | None
            qty: int
            rate_limited: bool
            model: str
            rating: str | None

        seen = _invented(_Reader(Decimal("0"), 0, False, "", None))
        assert seen == {"cost", "qty", "rate_limited"}, seen

    def test_every_matrix_column_the_join_reads_is_required(self) -> None:
        """The same invariant on the matrix side of the join.

        The identity is derived from §4's five grouping columns, and the
        fallback route reads a sixth off the same tab by name. A tab without it
        refuses a Vendor List that carries no Line ID -- so the contract has to
        demand it rather than let group 1 be replaced by something that drops it.

        Asked of **Tab 2**, following the reader. §7 made Tab 1 the plant
        register, which renames two of these and rewrites a third, so the join
        moved to the tab §8 keeps unedited and this moved with it. Left pointing
        at Tab 1 it would have demanded columns §7 forbids there, and every
        conformant workbook would have been refused.
        """
        from pharma_layout.model.vendorjoin import (  # noqa: PLC0415
            _IDENTITY_COLUMNS,
            _MATRIX_KEY_COLUMNS,
        )

        reads = {
            name.strip().casefold() for name in (*_IDENTITY_COLUMNS, *_MATRIX_KEY_COLUMNS)
        }
        required = {name.strip().casefold() for name in MASTER_COLUMNS}
        assert reads <= required, sorted(reads - required)


class TestTheVendorListCanBeJoined:
    """The columns are a floor; being matchable to the matrix is the thing.

    A file can carry every column named above and still be unjoinable to the
    workbook beside it -- priced against a different matrix, re-sorted, half
    written. Both readers answer that with no rows rather than with an error, so
    the facility is built with every vendor field blank and nothing says so.
    """

    def test_a_freshly_written_pair_joins(self, canned: dict[str, Path]) -> None:
        """And says how. Which route matched is reported rather than assumed:
        the two differ in what they can catch, so a reader deciding whether to
        trust a price should be told which one answered."""
        assert assert_vendor_list(canned["vendor_list"], em2=canned["em2"]) == BY_LINE_ID

    def test_a_pair_carrying_no_line_id_says_it_joined_by_position(
        self, canned: dict[str, Path], tmp_path: Path
    ) -> None:
        """The fallback is not a courtesy -- it is what a file written by
        another tool takes -- and the route it took is the fact a reader needs
        in order to know row order was load-bearing."""
        target = _copy(canned["vendor_list"], tmp_path)
        _rename_header(target, LINE_ID_HEADER, "Was the line id")
        assert assert_vendor_list(target, em2=canned["em2"]) == BY_POSITION

    def test_a_vendor_list_of_the_wrong_length_is_refused(
        self, canned: dict[str, Path], tmp_path: Path
    ) -> None:
        """A row short of the pair §4.1 writes leaves one line priced at one
        rank and not the other, which `for_record` would otherwise answer
        `None` to -- the one thing `None` may not mean.

        The assertion was `"E-JOIN" in message or code.startswith("E-STG")`,
        which is true of every `StageContractError` this function raises and so
        held whatever the refusal turned out to be. It names both codes now:
        the stage's, and the join's underneath it.
        """
        target = _without_the_first_row(canned["vendor_list"], tmp_path)
        with pytest.raises(StageContractError) as caught:
            assert_vendor_list(target, em2=canned["em2"])
        assert caught.value.code == "E-STG-010"
        assert caught.value.context["join refusal"] == "E-JOIN-010"
        assert target.name in caught.value.message

    def test_a_vendor_list_priced_against_another_matrix_is_refused(
        self, canned: dict[str, Path], tmp_path: Path
    ) -> None:
        """The quiet failure this exists for: well-formed ids naming lines of
        some other file. It indexes cleanly and then misses every lookup, which
        reads downstream as a matrix nobody priced."""
        em2 = _copy(canned["em2"], tmp_path)
        book = load_workbook(em2)
        sheet = book[FULL_TAB]
        at = next(
            cell.column
            for cell in sheet[1]
            if str(cell.value).strip().casefold() == "equipment name"
        )
        # Tab 2 holds one row per *record*, so renaming a single row leaves the
        # line it belonged to standing wherever another record shares it, and
        # the Vendor List's ids all still resolve. Renaming every record that
        # states this name is what makes one line of the matrix a machine the
        # Vendor List was never priced against.
        was = sheet.cell(row=2, column=at).value
        for row in range(2, sheet.max_row + 1):
            if sheet.cell(row=row, column=at).value == was:
                sheet.cell(row=row, column=at).value = "A machine by another name"
        book.save(em2)
        with pytest.raises(StageContractError) as caught:
            assert_vendor_list(canned["vendor_list"], em2=em2)
        assert caught.value.code == "E-STG-010"
        assert canned["vendor_list"].name in caught.value.message
        assert em2.name in caught.value.message

    def test_the_column_check_still_runs_without_a_matrix(
        self, canned: dict[str, Path]
    ) -> None:
        """A caller with only the one file gets the columns checked and says so
        by passing no matrix -- rather than the check silently doing less. And
        gets no route back, because nothing was matched: naming one would state
        a fact this run does not have."""
        assert assert_vendor_list(canned["vendor_list"]) == ""


class TestTheRefusalIsActionable:
    """A refusal only pays for itself if the reader can act on it.

    The Vendor List that prompted this plan predates §4.3 dropping the drug
    from a vendor row: it carries Drug Name where the current format carries
    Sequence Number, so nothing in it can be matched to a matrix line. Before
    this it was passed over and the facility ran vendorless, which looks
    finished. Refusing is only an improvement if the sentence names the file,
    names the step that produces it, and says that re-running that step writes
    one in the current format.
    """

    def test_a_vendor_list_predating_the_format_is_told_what_rewrites_it(
        self, canned: dict[str, Path], tmp_path: Path
    ) -> None:
        target = _copy(canned["vendor_list"], tmp_path)
        _rename_header(target, "Sequence Number", "Drug Name")
        with pytest.raises(StageContractError) as caught:
            assert_vendor_list(target, em2=canned["em2"])
        rendered = caught.value.render()
        assert target.name in rendered
        assert "Step 3" in rendered
        assert "current format" in rendered

    def test_a_join_refusal_carries_the_reason_the_join_gave(
        self, canned: dict[str, Path], tmp_path: Path
    ) -> None:
        """The contract translates the refusal rather than replacing it: the
        row at fault and what to do about it are the join's to say, and a
        wrapper that dropped them would name a file and nothing in it."""
        target = _without_the_first_row(canned["vendor_list"], tmp_path)
        with pytest.raises(StageContractError) as caught:
            assert_vendor_list(target, em2=canned["em2"])
        assert caught.value.context["join refusal"] == "E-JOIN-010"
        assert "vendor stage" in caught.value.render()


class TestTheAdviceARefusalGivesCanBeRun:
    """A command spelled in prose drifts away from the parser in silence.

    This module told readers to run `vendors <matrix> --out <dir>` for a while.
    The parser answers "the following arguments are required: --cache", so the
    one sentence that was supposed to turn a refusal into a fix cost the reader
    the time to try it and the confidence to trust the next one. Nothing failed
    but their afternoon, which is why it survived review twice.
    """

    @pytest.mark.parametrize("command", REMEDIATION_COMMANDS)
    def test_it_parses_under_the_real_parser(self, command: str) -> None:
        """Not a hand-kept list of flags: the parser itself is asked."""
        from pharma_layout.cli import build_parser  # noqa: PLC0415

        build_parser().parse_args(shlex.split(command)[1:])

    def test_the_placeholder_survives_being_filled_in(self) -> None:
        """`_cannot_join` substitutes the real matrix path for the placeholder,
        so what a reader is handed is the template with one word replaced --
        which has to parse too."""
        from pharma_layout.cli import build_parser  # noqa: PLC0415

        filled = MAKE_VENDOR_LIST.replace("<matrix>", "/tmp/Equipment_Matrix_2.xlsx")
        assert "<matrix>" not in filled
        build_parser().parse_args(shlex.split(filled)[1:])

    def test_no_command_is_spelled_outside_that_list(self) -> None:
        """The part that stops this recurring.

        Parsing the constants proves the constants are right; it says nothing
        about a sentence that spells its own command. Counting every mention in
        the module against the list is what makes a new one impossible to add
        without this test seeing it.

        **What this cannot see, stated rather than implied.** It reads the
        module's bytes, so a command assembled at runtime is invisible to it: a
        literal broken across a line boundary between `pharmalayout` and its
        subcommand forms a real, argparse-valid string while never putting the
        name and a following word together in the file. The count holds and the
        command goes unparsed. Counting the bare name rather than the name plus
        a space closes that particular split -- the one a formatter or a line
        length would produce by accident -- and a maintainer determined to break
        the name itself in two can still do it. The alternative is scanning the
        AST for string concatenations that might be commands, which breaks on
        refactors that are nothing to do with commands, and a guard that cries
        wolf gets deleted. A weaker guard that says where it stops is worth more
        than a cleverer one nobody trusts.
        """
        source = Path(contracts.__file__).read_text(encoding="utf-8")
        assert source.count("pharmalayout") == len(REMEDIATION_COMMANDS), (
            "a command is spelled somewhere other than REMEDIATION_COMMANDS, "
            "so nothing checks that it runs"
        )
