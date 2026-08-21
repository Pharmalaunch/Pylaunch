"""Reading a record from three sources in priority order (Step 5 §5).

Every failure this module can have is silent. A priority order applied the
wrong way round reads a stale value and still produces a facility; a matching
key that misses returns the master's own value and still produces a facility;
a combined ``a ; b`` cell taken whole hands a quantity of "10 ; 15" to a stage
expecting a number. None of it raises, so all of it is tested.
"""

from __future__ import annotations

from dataclasses import dataclass
from pathlib import Path

import pytest
from openpyxl import Workbook, load_workbook

from pharma_layout.config.loader import load_config
from pharma_layout.errors import IngestError
from pharma_layout.ingest.sources import has_source_tabs, read_sources
from pharma_layout.ingest.workbook import read_matrix
from pharma_layout.matrix.build import build, read_drugs
from pharma_layout.matrix.combine import DELIMITER, combine
from pharma_layout.matrix.plantsource import read_plant
from pharma_layout.matrix.release import write_release
from pharma_layout.matrix.workbook import write_matrix
from pharma_layout.model.enums import Confidence
from pharma_layout.model.lineid import line_id
from pharma_layout.model.vendorjoin import JoinAmbiguous
from pharma_layout.normalize.rows import normalize_rows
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
    return write_release(combine(flat), tmp_path / "em2.xlsx").path


#: §15's columns, so far as these tests need them. Not the whole forty-two:
#: what is asserted here is the *join*, and §18's key plus the payload the
#: facility reads off a matched row is the whole of what the join touches.
_VENDOR_COLUMNS = [
    "Sequence Number",
    "Equipment Requirement ID",
    "Option",
    "Configuration Variant",
    "Choice",
    "Manufacturing Process(es) Served",
    "Equipment Model Name",
    "Equipment Category",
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


@dataclass(frozen=True)
class _Line:
    """One machine of the matrix, as the Vendor List is written per line.

    A *line* used to be a row of Tab 1, which held exactly one per machine.
    Tab 1 is the plant equipment register now (§7): it names no drug, spells two
    of the five identity columns differently and strips the automation tier out
    of a third, so a line cannot be read off it at all. The line list comes from
    Tab 2 instead -- §8's faithful record, one row per product record --
    collapsed by the same five columns under `canonical` that defined a group in
    the first place. That is what `model.vendorjoin` does with the tab it is
    handed, so these fixtures and the code under test derive the list alike.
    """

    identity: str
    sequence: str
    option: str
    operation: str
    category: str
    drugs: tuple[str, ...]


def _lines(path: Path) -> tuple[_Line, ...]:
    """Every distinct line of the workbook, in first-seen order.

    Headers resolved by name and never by position, which is what §3.3 requires
    of every reader -- and what these tests were not doing. They read Drug Name
    at index 0 and the operation at index 6, so the day the sequence moved to
    the front they started asserting about whichever columns had slid in.
    """
    book = load_workbook(path)
    rows = list(book["Matrix all options & processes"].iter_rows(values_only=True))
    book.close()
    at = {str(name).strip(): position for position, name in enumerate(rows[0])}

    def cell(row: tuple[object, ...], column: str) -> str:
        value = row[at[column]]
        return "" if value is None else str(value).strip()

    found: dict[str, _Line] = {}
    for row in (r for r in rows[1:] if r and any(r)):
        identity = line_id(
            cell(row, "Option (1/2/3)"),
            cell(row, "Manufacturing Stage"),
            cell(row, "Manufacturing Operation"),
            cell(row, "Equipment Category"),
            cell(row, "Equipment Name"),
        )
        line = found.get(identity)
        drugs = (*(line.drugs if line else ()), cell(row, "Drug Name"))
        found[identity] = _Line(
            identity=identity,
            sequence=line.sequence if line else cell(row, "Process Sequence Number"),
            option=cell(row, "Option (1/2/3)"),
            operation=cell(row, "Manufacturing Operation"),
            category=cell(row, "Equipment Category"),
            drugs=drugs,
        )
    return tuple(found.values())


def _stamp_tab_one(path: Path, column: str, value: str, *, option: str = _OPTION) -> set[str]:
    """Write ``value`` into one shared requirement's cell, in place.

    The requirement of ``option`` that cites the most source records, so a
    fixture whose sharing changes still exercises sharing. Within the option
    because the run filters to one: a requirement of another option cites
    records the reader never enumerates, and the stamp would be read back by
    nothing at all -- which reads as a broken key rather than as a test asking
    about rows that are not there.

    Answers the ids it cites, folded the way :func:`ingest.sources._key` folds
    them, which is the set of records that must read the stamp back.

    Editing the file rather than asserting over what Step 2 happened to write
    is the only way to see the enrichment at all: Tab 1 is derived from Tab 2,
    so every value it states truthfully is a value the record already had.
    """
    book = load_workbook(path)
    sheet = book["Equipment and process combined"]
    rows = list(sheet.iter_rows(values_only=True))
    at = {str(name).strip(): position for position, name in enumerate(rows[0])}

    def ids(row: tuple[object, ...]) -> set[str]:
        text = "" if row[at["Source Record IDs"]] is None else str(row[at["Source Record IDs"]])
        return {part.strip().casefold() for part in text.split(DELIMITER) if part.strip()}

    within = [
        n
        for n in range(1, len(rows))
        if str(rows[n][at["Option (1/2/3)"]]).strip() == option
    ]
    assert within, f"the fixture states no requirement for option {option!r}"
    widest = max(within, key=lambda n: len(ids(rows[n])))
    sheet.cell(row=widest + 1, column=at[column] + 1, value=value)
    book.save(path)
    book.close()
    return ids(rows[widest])


def _priced_rows(two_tab: Path) -> list[dict[str, str]]:
    """One complete Vendor Options sheet's worth of rows for this matrix.

    §15 writes one row per Equipment Requirement ID x Option x Configuration
    Variant x Choice, and §16's A1 wants every one of them present -- so a test
    that wants one requirement priced differently starts from every row and
    edits the ones it means, rather than writing a file the contract refuses for
    a reason it did not mean to test.
    """
    return [
        {
            "Sequence Number": requirement.sequence,
            "Equipment Requirement ID": requirement.rid,
            "Option": requirement.option,
            "Configuration Variant": requirement.variant,
            "Choice": str(choice),
            "Manufacturing Process(es) Served": requirement.processes,
            "Equipment Category": requirement.category,
        }
        for requirement in read_plant(two_tab).requirements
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

    def test_an_unresolved_vendor_qty_is_not_read_as_a_stated_value(
        self, two_tab: Path, tmp_path: Path, config
    ) -> None:
        """Stage C4's `UNRESOLVED` states that a fact could not be established,
        not the fact itself. §5c takes "the first source that has each" --
        letting `UNRESOLVED` count as having one would hand `qty` a string
        that fails the typed parse downstream, in place of a field that
        should instead read as not-stated (see the two tests below for what
        "not stated" resolves to).
        """
        rows = _priced_rows(two_tab)
        for row in rows:
            row["Number of Equipment Required"] = "UNRESOLVED"
        vendor = _vendor_list(
            tmp_path / "vendors.xlsx", rows, extra=["Number of Equipment Required"]
        )
        merged = read_sources(
            two_tab, config, vendor_list=vendor, option=_OPTION, vendor_choice="1"
        )
        assert merged.rows[0].get("qty") is None

    def test_an_unresolved_vendor_qty_defaults_through_normalize_as_assumed(
        self, two_tab: Path, tmp_path: Path, config
    ) -> None:
        """The crash this guards (`E-ING-006`) is real, but restoring Step 1's
        placeholder `1` and calling it `CONFIRMED` would be a second, quieter
        defect: a row the vendor stage explicitly refused to size would report
        a *confirmed* quantity to the facility generator with nothing marking
        it, erasing exactly the unpriced-row signal §10 exists to raise.
        `qty` reading as not-stated is what routes it through
        `normalize_rows`'s existing absent-field default instead -- `1`,
        tagged `ASSUMED`, and named in `defaulted` -- the same treatment a
        genuinely blank cell already gets.
        """
        rows = _priced_rows(two_tab)
        for row in rows:
            row["Number of Equipment Required"] = "UNRESOLVED"
        vendor = _vendor_list(
            tmp_path / "vendors.xlsx", rows, extra=["Number of Equipment Required"]
        )
        merged = read_sources(
            two_tab, config, vendor_list=vendor, option=_OPTION, vendor_choice="1"
        )
        result = normalize_rows(merged, config)
        record = result.records[0]
        assert record.qty == 1
        assert record.qty_confidence is Confidence.ASSUMED
        assert ("qty", merged.rows[0].index) in result.defaulted

    def test_the_guard_is_scoped_to_qty_alone(
        self, two_tab: Path, tmp_path: Path, config
    ) -> None:
        """`equipment_manufacturer`, `equipment_model` and `equipment_capacity`
        can carry `UNRESOLVED` too (`options._sourced` writes it on purpose),
        but they are free text a reader interprets, not a typed parse that
        crashes on it -- so an `UNRESOLVED` vendor cell for one of them
        enriches the record exactly as any other stated text would, same as
        before this guard existed.
        """
        rows = _priced_rows(two_tab)
        for row in rows:
            row["Equipment Model Name"] = "UNRESOLVED"
        vendor = _vendor_list(tmp_path / "vendors.xlsx", rows)
        merged = read_sources(
            two_tab, config, vendor_list=vendor, option=_OPTION, vendor_choice="1"
        )
        assert merged.rows[0].get("equipment_model") == "UNRESOLVED"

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
    def test_every_record_a_shared_requirement_cites_reads_it(
        self, two_tab: Path, config
    ) -> None:
        """A requirement is reached by the ids it cites, and it cites every
        record it was built from -- so all of them read it, not just the first.

        This is the invariant the drug-name key held before §7 took the drug
        names off Tab 1. Getting it wrong is silent in exactly the same way it
        was then: a machine shared between two products enriches one record and
        leaves the other bare, which is the same room, the same machine, a model
        on one line and a blank on the next.
        """
        cited = _stamp_tab_one(two_tab, "Equipment Function", "SHARED-REQUIREMENT")
        assert len(cited) > 1, "the fixture must hold a requirement citing more than one record"

        merged = read_sources(two_tab, config, option=_OPTION)
        reached = [
            row for row in merged.rows if row.get("equipment_function") == "SHARED-REQUIREMENT"
        ]
        assert len(reached) == len(cited), (len(reached), len(cited))

    def test_a_requirement_its_members_disagree_on_states_nothing(
        self, two_tab: Path, config
    ) -> None:
        """§7 joins an Option's members with unique values in source order, not
        one token per member -- so a cell holding two values describes a spread
        rather than any one record's value, and the record keeps the master's.

        Reading such a cell by member position is what the drug-level tab wanted
        and what this one must not do: the positions no longer line up, so a
        record would take another member's answer and overwrite a correct value
        with a wrong one. Measured on the tracked matrix that is every row for
        `Regulatory References` and about half for two more columns, which is
        why this is a test rather than a comment.
        """
        before = {
            (row.get("source_record_id") or "").casefold(): row.get("equipment_function")
            for row in read_sources(two_tab, config, option=_OPTION).rows
        }
        cited = _stamp_tab_one(two_tab, "Equipment Function", f"FIRST {DELIMITER} SECOND")
        merged = read_sources(two_tab, config, option=_OPTION)

        touched = [
            row for row in merged.rows if (row.get("source_record_id") or "").casefold() in cited
        ]
        assert touched, "no record of the stamped requirement was read back"
        for row in touched:
            sid = (row.get("source_record_id") or "").casefold()
            assert row.get("equipment_function") == before[sid], sid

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

    def test_every_record_of_a_shared_requirement_reads_the_same_vendor_row(
        self, two_tab: Path, tmp_path: Path, config
    ) -> None:
        """A shared machine has one vendor row and several matrix records. All
        of them must read that one row -- one enriched and one bare is the same
        room, the same machine, a model on one line and a blank on the next.

        §18 is what makes it so: every record of a requirement cites the same
        Equipment Requirement ID, so all of them reach the row that prices it.
        A sequence number could not do this, and neither could a drug name.
        """
        shared = next(
            requirement
            for requirement in read_plant(two_tab).requirements
            if requirement.option == _OPTION and len(requirement.source_record_ids) > 1
        )
        priced = _priced_rows(two_tab)
        for row in priced:
            row["Equipment Model Name"] = (
                "SHARED-MACHINE-MODEL"
                if row["Equipment Requirement ID"] == shared.rid
                and row["Option"] == shared.option
                else "ANOTHER-MACHINE"
            )
        vendor = _vendor_list(tmp_path / "vendors.xlsx", priced)
        base = read_sources(two_tab, config, option=_OPTION)
        merged = read_sources(
            two_tab, config, vendor_list=vendor, option=_OPTION, vendor_choice="1"
        )
        cited = {sid.strip().casefold() for sid in shared.source_record_ids}
        reached = [
            row
            for row in merged.rows
            if (row.get("source_record_id") or "").strip().casefold() in cited
        ]
        assert len(reached) == len(cited), (len(reached), len(cited))
        for row in reached:
            assert row.get("equipment_model") == "SHARED-MACHINE-MODEL"

        assert len(base.rows) == len(merged.rows), "matching every record must not add rows"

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
        """The quiet failure this exists for: a file that indexes cleanly and
        then misses every lookup, which a caller reads as a matrix whose
        machines are simply unpriced. That is the one thing an unmatched row may
        not mean.

        §18 changes the key, not the guarantee: where the superseded revision
        refused a stated `Line ID` naming no line here, this refuses a stated
        Equipment Requirement ID naming no requirement here.
        """
        rows = _priced_rows(two_tab)
        for row in rows:
            row["Equipment Requirement ID"] = "ER-9999"
        vendor = _vendor_list(tmp_path / "v.xlsx", rows)
        with pytest.raises(JoinAmbiguous) as caught:
            read_sources(
                two_tab, config, option=_OPTION, vendor_list=vendor, vendor_choice="1"
            )
        assert caught.value.code == "E-JOIN-014"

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
            row["Equipment Model Name#8"] = "SECOND-COLUMN"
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
            row["Equipment Model Name#8"] = "ONE-ANSWER"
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
            row["Equipment Requirement ID"] = "ER-9999"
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
