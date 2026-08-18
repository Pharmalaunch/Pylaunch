"""Reading a record from three sources in priority order (Step 5 §5).

Every failure this module can have is silent. A priority order applied the
wrong way round reads a stale value and still produces a facility; a matching
key that misses returns the master's own value and still produces a facility;
a combined ``a ; b`` cell taken whole hands a quantity of "10 ; 15" to a stage
expecting a number. None of it raises, so all of it is tested.
"""

from __future__ import annotations

from pathlib import Path

import pytest
from openpyxl import Workbook, load_workbook

from pharma_layout.config.loader import load_config
from pharma_layout.errors import IngestError
from pharma_layout.ingest.sources import has_source_tabs, read_sources
from pharma_layout.ingest.workbook import read_matrix
from pharma_layout.matrix.build import build, read_drugs
from pharma_layout.matrix.combine import DELIMITER, combine, write_combined
from pharma_layout.matrix.workbook import write_matrix
from pharma_layout.model.lineid import LINE_ID_HEADER
from pharma_layout.model.vendorjoin import JoinAmbiguous
from pharma_layout.pipeline import RunContext, generate

_OPTION = "1 - Premium"


@pytest.fixture
def config():
    return load_config()


@pytest.fixture
def flat(drugs_list: Path, tmp_path: Path) -> Path:
    """A flat Equipment Matrix, straight out of Step 1."""
    return write_matrix(build(read_drugs(drugs_list)), tmp_path / "em1.xlsx")


@pytest.fixture
def two_tab(flat: Path, tmp_path: Path) -> Path:
    """The Step 2 workbook, carrying the master and combined tabs."""
    return write_combined(combine(flat), tmp_path / "em2.xlsx")


_VENDOR_COLUMNS = [
    "Sequence Number",
    "Option",
    "Choice",
    "Manufacturing Process Name",
    "Equipment Model Name",
    "Equipment Category",
    LINE_ID_HEADER,
]


def _vendor_list(
    path: Path, rows: list[dict[str, str]], *, extra: list[str] | None = None
) -> Path:
    """A Vendor List in Step 3's column shape.

    No drug column: §4.3 puts none on a Vendor List row, because a row there is
    a machine and the same machine serving three products carries none of their
    names. What identifies it is the line identity Step 2 stamps and Step 3
    copies, which every member of a shared machine recomputes alike.

    ``extra`` appends further columns by name, so a test can give the file a
    second column of a name it already carries.
    """
    book = Workbook()
    sheet = book.active
    columns = _VENDOR_COLUMNS + (extra or [])
    sheet.append(columns)
    for row in rows:
        sheet.append([row.get(f"{column}#{position}", row.get(column, ""))
                      for position, column in enumerate(columns)])
    book.save(path)
    return path


def _combined(path: Path) -> tuple[dict[str, int], list[tuple[object, ...]]]:
    """The combined tab's rows, with its headers resolved by name.

    By name and never by position, which is what §3.3 requires of every reader
    -- and what these tests were not doing. They read Drug Name at index 0 and
    the operation at index 6, so the day the sequence moved to the front they
    started asserting about whichever columns had slid into those slots.
    """
    book = load_workbook(path)
    rows = list(book["Equipment and process combined"].iter_rows(values_only=True))
    book.close()
    index = {str(name).strip(): position for position, name in enumerate(rows[0])}
    return index, [row for row in rows[1:] if row and any(row)]


def _priced_rows(two_tab: Path) -> list[dict[str, str]]:
    """One complete Vendor List's worth of rows for this matrix.

    §4.1 writes exactly two per combined line, ranked in order, and the join
    refuses a file that does not -- a Vendor List holding some other number of
    rows is not of the matrix beside it. So a test that wants one line priced
    differently starts from every line and edits the rows it means.
    """
    at, rows = _combined(two_tab)
    return [
        {
            "Sequence Number": str(row[at["Process Sequence Number"]]),
            "Option": str(row[at["Option (1/2/3)"]]),
            "Choice": str(choice),
            "Manufacturing Process Name": str(row[at["Manufacturing Operation"]]),
            "Equipment Category": str(row[at["Equipment Category"]]),
            LINE_ID_HEADER: str(row[at[LINE_ID_HEADER]]),
        }
        for row in rows
        for choice in (1, 2)
    ]


class TestDetection:
    def test_a_step_two_workbook_is_recognised(self, two_tab: Path) -> None:
        assert has_source_tabs(two_tab)

    def test_a_flat_matrix_is_not(self, flat: Path) -> None:
        """The shape is read off the file rather than declared by a flag,
        because the file already says which it is."""
        assert not has_source_tabs(flat)

    def test_a_workbook_without_the_master_tab_is_refused(self, tmp_path: Path) -> None:
        book = Workbook()
        book.active.title = "Equipment and process combined"
        path = tmp_path / "half.xlsx"
        book.save(path)
        with pytest.raises(IngestError) as caught:
            read_sources(path, load_config())
        assert caught.value.code == "E-ING-020"


class TestRecordsComeFromTheMaster:
    def test_the_same_records_as_the_flat_matrix(
        self, flat: Path, two_tab: Path, config
    ) -> None:
        """§5b enumerates from the master tab, which is a copy of the matrix, so
        the two readings must name the same records."""
        direct = read_matrix(flat, config, option=_OPTION)
        merged = read_sources(two_tab, config, option=_OPTION)
        assert len(merged.rows) == len(direct.rows)
        assert [row.get("operation") for row in merged.rows] == [
            row.get("operation") for row in direct.rows
        ]

    def test_the_vendor_rows_for_the_other_options_add_nothing(
        self, two_tab: Path, tmp_path: Path, config
    ) -> None:
        """The other two sources enrich what the master names; they cannot
        conjure a record, or a vendor row would become a room. A Vendor List
        prices every line of every option, so a run of one option is handed
        rows for two options' worth of machines it must not build."""
        rows = _priced_rows(two_tab)
        for row in rows:
            row["Equipment Model Name"] = "PRICED"
        vendor = _vendor_list(tmp_path / "vendors.xlsx", rows)
        plain = read_sources(two_tab, config, option=_OPTION)
        with_vendor = read_sources(
            two_tab, config, vendor_list=vendor, option=_OPTION, vendor_choice="1"
        )
        assert len(rows) > 2 * len(plain.rows), "the file must price more than this option"
        assert len(with_vendor.rows) == len(plain.rows)


class TestThePriorityOrder:
    def test_a_vendor_value_beats_the_master(
        self, two_tab: Path, tmp_path: Path, config
    ) -> None:
        rows = _priced_rows(two_tab)
        for row in rows:
            row["Equipment Model Name"] = "VENDOR-SUPPLIED-MODEL"
        vendor = _vendor_list(tmp_path / "vendors.xlsx", rows)
        merged = read_sources(
            two_tab, config, vendor_list=vendor, option=_OPTION, vendor_choice="1"
        )
        assert merged.rows[0].get("equipment_model") == "VENDOR-SUPPLIED-MODEL"

    def test_a_blank_vendor_cell_does_not_erase_the_master(
        self, two_tab: Path, tmp_path: Path, config
    ) -> None:
        """§5c takes the first *non-blank* value. A vendor list carrying six
        columns must enrich six and leave the rest of the record alone -- both
        the fields it has no column for and the ones whose column it left
        empty."""
        base = read_sources(two_tab, config, option=_OPTION)
        first = base.rows[0]
        assert first.get("equipment_category"), "the master must state what a blank could erase"
        rows = _priced_rows(two_tab)
        for row in rows:
            row["Equipment Model Name"] = ""
            row["Equipment Category"] = ""
        vendor = _vendor_list(tmp_path / "vendors.xlsx", rows)
        merged = read_sources(
            two_tab, config, vendor_list=vendor, option=_OPTION, vendor_choice="1"
        )
        for field in ("equipment_model", "equipment_category", "cleanroom_grade", "utilities"):
            assert merged.rows[0].get(field) == first.get(field), field

    def test_a_vendor_row_at_another_choice_is_not_read(
        self, two_tab: Path, tmp_path: Path, config
    ) -> None:
        """Vendor Choice is a run parameter beside the option (§5a). Reading
        choice 2's model while claiming choice 1 would misprice the facility."""
        rows = _priced_rows(two_tab)
        for row in rows:
            row["Equipment Model Name"] = (
                "THE-FIRST-CHOICE" if row["Choice"] == "1" else "THE-SECOND-CHOICE"
            )
        vendor = _vendor_list(tmp_path / "vendors.xlsx", rows)
        merged = read_sources(
            two_tab, config, vendor_list=vendor, option=_OPTION, vendor_choice="1"
        )
        assert merged.rows[0].get("equipment_model") == "THE-FIRST-CHOICE"

    def test_a_vendor_choice_that_names_no_rank_is_refused(
        self, two_tab: Path, tmp_path: Path, config
    ) -> None:
        """The flag is free text and §5 ranks exactly two records. A choice that
        will not read selects no price, and running on with none would report
        every machine as one the Vendor List never held."""
        vendor = _vendor_list(tmp_path / "vendors.xlsx", _priced_rows(two_tab))
        with pytest.raises(IngestError) as caught:
            read_sources(
                two_tab, config, vendor_list=vendor, option=_OPTION, vendor_choice="best"
            )
        assert caught.value.code == "E-ING-021"


class TestTheMatchingKey:
    def test_a_combined_cell_matches_on_its_first_drug(
        self, two_tab: Path, config
    ) -> None:
        """§5b compares drug and ingredient on the text before the first ';',
        which is how a shared machine on the combined tab reaches the record it
        was collapsed from."""
        at, rows = _combined(two_tab)
        shared = [r for r in rows if DELIMITER in str(r[at["Drug Name"]])]
        assert shared, "the fixture must hold at least one shared machine"

        merged = read_sources(two_tab, config, option=_OPTION)
        first_drug = str(shared[0][at["Drug Name"]]).split(DELIMITER)[0].strip().casefold()
        operation = str(shared[0][at["Manufacturing Operation"]]).strip().casefold()
        assert any(
            (row.get("drug") or "").strip().casefold() == first_drug
            and (row.get("operation") or "").strip().casefold() == operation
            for row in merged.rows
        )

    def test_every_member_of_a_shared_machine_matches_not_just_the_first(
        self, two_tab: Path, config
    ) -> None:
        """A combined cell names every drug its machine serves. Comparing only
        the text before the first ';' reached the group from one member and
        missed the rest, so a machine shared between two drugs enriched one
        record and left the other bare -- same room, same machine, a vendor
        model on one line and a blank on the next."""
        at, rows = _combined(two_tab)
        shared = [r for r in rows if DELIMITER in str(r[at["Drug Name"]])]
        assert shared, "the fixture must hold at least one shared machine"

        merged = read_sources(two_tab, config, option=_OPTION)
        members = [
            part.strip().casefold()
            for part in str(shared[0][at["Drug Name"]]).split(DELIMITER)
        ]
        operation = str(shared[0][at["Manufacturing Operation"]]).strip().casefold()
        assert len(members) > 1, "the fixture's shared row must name more than one drug"

        reached = {
            (row.get("drug") or "").strip().casefold()
            for row in merged.rows
            if (row.get("operation") or "").strip().casefold() == operation
        }
        assert set(members) <= reached, "a member of the group did not reach its own record"

    def test_no_field_arrives_carrying_the_delimiter(
        self, two_tab: Path, config
    ) -> None:
        """A combined cell taken whole would hand "10 ; 15" to a stage that
        parses a quantity, and the failure would be a number silently wrong."""
        merged = read_sources(two_tab, config, option=_OPTION)
        for row in merged.rows:
            for field in ("qty", "process_seq", "equipment_category", "operation"):
                value = row.get(field) or ""
                assert " ; " not in value, f"{field} = {value!r}"


class TestJoiningWithoutADrugName:
    def test_a_vendor_list_with_no_drug_column_still_reaches_every_record(
        self, two_tab: Path, tmp_path: Path, config
    ) -> None:
        """The whole point. Step 3 stopped emitting Drug Name; a facility built
        from its output must still know what each machine is."""
        rows = _priced_rows(two_tab)
        for row in rows:
            row["Equipment Model Name"] = f"MODEL-{row['Choice']}"
        vendor = _vendor_list(tmp_path / "v.xlsx", rows)
        merged = read_sources(
            two_tab, config, option=_OPTION, vendor_list=vendor, vendor_choice="1"
        )
        assert merged.rows, "the master named no records"
        assert all(r.get("equipment_model") == "MODEL-1" for r in merged.rows)

    def test_every_member_of_a_shared_machine_reads_the_same_vendor_row(
        self, two_tab: Path, tmp_path: Path, config
    ) -> None:
        """A shared machine has one vendor row and several matrix records. All
        of them must read that one row -- one enriched and one bare is the same
        room, the same machine, a model on one line and a blank on the next.
        Every member recomputes the same identity, which is what makes it so;
        a sequence number would reach only the member the group was keyed
        from, because §6.3 gives a combined row its first member's."""
        at, rows = _combined(two_tab)
        shared = next(
            row
            for row in rows
            if DELIMITER in str(row[at["Drug Name"]])
            and str(row[at["Option (1/2/3)"]]).strip() == _OPTION
        )
        members = [part.strip() for part in str(shared[at["Drug Name"]]).split(DELIMITER)]
        operation = str(shared[at["Manufacturing Operation"]]).strip()
        identity = str(shared[at[LINE_ID_HEADER]]).strip()
        assert len(members) > 1, "the fixture's shared row must name more than one drug"

        priced = _priced_rows(two_tab)
        for row in priced:
            row["Equipment Model Name"] = (
                "SHARED-MACHINE-MODEL"
                if row[LINE_ID_HEADER] == identity
                else "ANOTHER-MACHINE"
            )
        vendor = _vendor_list(tmp_path / "vendors.xlsx", priced)
        base = read_sources(two_tab, config, option=_OPTION)
        merged = read_sources(
            two_tab, config, vendor_list=vendor, option=_OPTION, vendor_choice="1"
        )
        for member in members:
            row = next(
                r
                for r in merged.rows
                if (r.get("drug") or "").strip().casefold() == member.casefold()
                and (r.get("operation") or "").strip().casefold() == operation.casefold()
            )
            assert row.get("equipment_model") == "SHARED-MACHINE-MODEL", member

        assert len(base.rows) == len(merged.rows), "matching every member must not add records"

    def test_a_line_is_priced_although_its_sequence_number_moved(
        self, two_tab: Path, tmp_path: Path, config
    ) -> None:
        """Sequence numbers renumber; identities do not. A step inserted
        upstream moves every number below it, and §6.3 already gives a shared
        line its first member's -- so the number is not what says which line a
        vendor row prices. The Line ID is, and a file whose numbers have
        drifted must still price the lines it names."""
        rows = _priced_rows(two_tab)
        for row in rows:
            row["Sequence Number"] = "999"
            row["Equipment Model Name"] = "PRICED-BY-IDENTITY"
        vendor = _vendor_list(tmp_path / "v.xlsx", rows)
        merged = read_sources(
            two_tab, config, option=_OPTION, vendor_list=vendor, vendor_choice="1"
        )
        assert merged.rows, "the master named no records"
        assert all(r.get("equipment_model") == "PRICED-BY-IDENTITY" for r in merged.rows)

    def test_a_vendor_list_priced_against_another_matrix_is_refused(
        self, two_tab: Path, tmp_path: Path, config
    ) -> None:
        """A Line ID names a line of one particular matrix. One that names none
        of this matrix's lines means the two files are not of each other -- and
        passing over it would report every machine as merely unpriced, which is
        a facility that looks finished."""
        rows = _priced_rows(two_tab)
        for row in rows:
            row[LINE_ID_HEADER] = "0123456789ab"
        vendor = _vendor_list(tmp_path / "v.xlsx", rows)
        with pytest.raises(JoinAmbiguous) as caught:
            read_sources(
                two_tab, config, option=_OPTION, vendor_list=vendor, vendor_choice="1"
            )
        assert caught.value.code == "E-JOIN-008"

    @pytest.mark.parametrize("stamped", [0, 1, "half"])
    def test_a_file_not_stamped_throughout_falls_back_to_matching_by_position(
        self, two_tab: Path, tmp_path: Path, config, stamped: int | str
    ) -> None:
        """A Vendor List written before the identity existed states none, and
        pandas hands a blank cell over as the float NaN -- whose text is "nan",
        three characters long and true. Read that way every row states an
        identity, the file takes the line-id route and is refused as foreign.

        The half-stamped file is the shape that actually decides between the
        fallback and that refusal, and the one a half-migrated file has: the
        route is taken only for a file *every* row of which states an id, so
        one blank cell sends the whole file back to position."""
        rows = _priced_rows(two_tab)
        keep = len(rows) // 2 if stamped == "half" else int(stamped)
        for position, row in enumerate(rows):
            if position >= keep:
                row[LINE_ID_HEADER] = ""
            row["Equipment Model Name"] = "MATCHED-BY-POSITION"
        vendor = _vendor_list(tmp_path / "v.xlsx", rows)
        merged = read_sources(
            two_tab, config, option=_OPTION, vendor_list=vendor, vendor_choice="1"
        )
        assert merged.rows, "the master named no records"
        assert all(r.get("equipment_model") == "MATCHED-BY-POSITION" for r in merged.rows)

    def test_two_columns_of_one_name_that_disagree_are_refused(
        self, two_tab: Path, tmp_path: Path, config
    ) -> None:
        """A file spelling one column twice states two answers where the join
        reads one, and which is read would be decided by column order. §3.3's
        header matching sees the differently-spelled pair -- `Option` beside
        `Option ` -- and refuses those; a pair spelled byte for byte alike is
        one key in the mapping the join is handed, so it is refused where the
        two collapse into one instead."""
        rows = _priced_rows(two_tab)
        for row in rows:
            row["Equipment Model Name"] = "FIRST-COLUMN"
            row["Equipment Model Name#7"] = "SECOND-COLUMN"
        vendor = _vendor_list(tmp_path / "v.xlsx", rows, extra=["Equipment Model Name"])
        with pytest.raises(JoinAmbiguous) as caught:
            read_sources(
                two_tab, config, option=_OPTION, vendor_list=vendor, vendor_choice="1"
            )
        assert caught.value.code == "E-JOIN-013"
        assert caught.value.context["row"] == 2

    def test_two_columns_of_one_name_that_agree_are_read_once(
        self, two_tab: Path, tmp_path: Path, config
    ) -> None:
        """The other half of the same terms: where they agree either value is
        right, and refusing would refuse a file that works."""
        rows = _priced_rows(two_tab)
        for row in rows:
            row["Equipment Model Name"] = "ONE-ANSWER"
            row["Equipment Model Name#7"] = "ONE-ANSWER"
        vendor = _vendor_list(tmp_path / "v.xlsx", rows, extra=["Equipment Model Name"])
        merged = read_sources(
            two_tab, config, option=_OPTION, vendor_list=vendor, vendor_choice="1"
        )
        assert merged.rows, "the master named no records"
        assert all(r.get("equipment_model") == "ONE-ANSWER" for r in merged.rows)

    def test_a_refusal_names_the_vendor_list_it_is_about(
        self, two_tab: Path, tmp_path: Path, config
    ) -> None:
        """The join is handed rows and knows no filename. A user running
        several vendor files against one matrix needs to be told which row of
        which file is at fault."""
        rows = _priced_rows(two_tab)
        for row in rows:
            row[LINE_ID_HEADER] = "0123456789ab"
        vendor = _vendor_list(tmp_path / "v.xlsx", rows)
        with pytest.raises(JoinAmbiguous) as caught:
            read_sources(
                two_tab, config, option=_OPTION, vendor_list=vendor, vendor_choice="1"
            )
        assert caught.value.context["vendor list"] == str(vendor)


class TestNothingDownstreamNotices:
    def test_a_step_two_workbook_builds_the_same_facility(
        self, flat: Path, two_tab: Path, config, tmp_path: Path
    ) -> None:
        """Both files describe one facility. The reader is plumbing, so the
        model it produces must not depend on which of the two it read."""
        one = generate(flat, RunContext.build(config, tmp_path / "a", option=_OPTION))
        two = generate(two_tab, RunContext.build(config, tmp_path / "b", option=_OPTION))
        assert len(one.model.rooms) == len(two.model.rooms)
        assert [room.room_id for room in one.model.rooms] == [
            room.room_id for room in two.model.rooms
        ]
        assert [str(room.dims) for room in one.model.rooms] == [
            str(room.dims) for room in two.model.rooms
        ]
