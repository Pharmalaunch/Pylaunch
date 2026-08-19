"""Step 2 §7 -- Tab 1, the plant equipment purchasing driver.

Tab 1 is a *plant equipment register*, not a drug register: §0 says so, and
A3 makes it testable -- no product identity anywhere, not as a column name and
not folded into a cell's text. What replaces product identity as the audit
trail is `Source Record IDs`, which cites the rows in Tab 2 a requirement was
built from.

**Controller ruling R1.** `normalise_sip` (§6.1) must run *before* grouping,
and its result must reach `assign_identity` through `sip_by_position` --
otherwise an autoclave whose source said "Yes" gets corrected to "No" for
display while its identical twin, whose source already said "No", is grouped
by the *un*normalised value. The two would land in different families with
different Equipment Requirement IDs even though nothing about the plant
requirement differs between them. So `plant_rows` normalises every row's SIP
value first, keeping only the positions where the value actually changed, and
that same mapping is what `assign_identity` groups on. The row-building step
then reuses that identical normalisation (rather than a second, possibly
divergent one) to fill the `SIP Required` cell, so the cell a reader sees and
the key the requirement was grouped by can never disagree.
"""

from __future__ import annotations

from collections.abc import Mapping, Sequence
from typing import Any, Final

from pharma_layout.matrix.gmp_rules import normalise_em, normalise_hvac, normalise_sip
from pharma_layout.matrix.identity import Requirement, assign_identity, equipment_base

__all__ = ["PLANT_COLUMNS", "plant_rows"]

#: §7's 32 columns, in §7's order. No product identity among them -- that is
#: what A3 checks, and what `Source Record IDs` (below) exists to replace.
PLANT_COLUMNS: Final = (
    "Sequence Number",
    "Equipment Requirement ID",
    "Option (1/2/3)",
    "Configuration Variant",
    "Manufacturing Stage(s)",
    "Manufacturing Process(es) Served",
    "Equipment Category",
    "Equipment Name / Plant Requirement",
    "Equipment Function",
    "Plant Capacity Requirement / Demand Basis",
    "Conceptual Number of Equipment Required",
    "Material of Construction",
    "Contact Product? (Yes/No)",
    "CIP Required",
    "SIP Required",
    "Cleaning Method",
    "Automation Level",
    "PLC Required",
    "SCADA Compatible",
    "Utility Requirements",
    "HVAC Classification / Design Basis",
    "Cleanroom Grade",
    "Differential Pressure / Containment Requirement",
    "Environmental Monitoring Requirement",
    "Validation Requirement",
    "IQ/OQ/PQ Required",
    "Calibration Requirement",
    "Regulatory References",
    "Source Record IDs",
    "Sharing / Scheduling Basis",
    "Capacity Calculation Status",
    "Engineering Notes",
)

#: §9's join delimiter, shared with `combine.py`'s convention for the same
#: "unique values, source order" join.
_DELIMITER: Final = " ; "

#: Splits are out of scope for this plan (§7); every row is the one variant.
_CONFIGURATION_VARIANT: Final = "MAIN"


def _text(cell: object) -> str:
    """A cell as trimmed text. `None` is empty, never the string 'None'."""
    return "" if cell is None else str(cell).strip()


def _is_numeric(text: str) -> bool:
    try:
        float(text)
    except ValueError:
        return False
    return True


def _sip(
    row: tuple[object, ...], index: Mapping[str, int], rules: Mapping[str, Any]
) -> tuple[str, str]:
    """§6.1 applied to one row, over the plant-requirement name.

    `equipment_base` rather than the raw `Equipment Name`: the tier wording
    (Automation Level) is already its own column, and is not part of what
    decides whether a unit is cycle equipment.
    """
    category = _text(row[index["Equipment Category"]])
    name = equipment_base(row, index)
    source = _text(row[index["SIP Required"]])
    return normalise_sip(category, name, source, rules)


def _by_option(
    positions: tuple[int, ...],
    rows: Sequence[tuple[object, ...]],
    index: Mapping[str, int],
) -> dict[str, list[int]]:
    """One requirement's member positions, split by Option.

    A `dict` preserves first-seen order, so the rows built from it come out in
    the source's own Option order rather than a re-sorted one.
    """
    groups: dict[str, list[int]] = {}
    for position in positions:
        option = _text(rows[position][index["Option (1/2/3)"]])
        groups.setdefault(option, []).append(position)
    return groups


def _unique_join(
    members: Sequence[int],
    rows: Sequence[tuple[object, ...]],
    index: Mapping[str, int],
    column: str,
) -> str:
    """§7 -- unique values across an Option's members, joined in source order."""
    seen = dict.fromkeys(_text(rows[position][index[column]]) for position in members)
    return _DELIMITER.join(seen)


def _demand_basis(
    members: Sequence[int], rows: Sequence[tuple[object, ...]], index: Mapping[str, int]
) -> str:
    """§7 -- Daily Production summed across an Option's members.

    A member whose Daily Production does not parse as a number leaves the sum
    unresolvable; rather than silently dropping it from the total, every
    member's raw text is joined instead, so the gap is visible on the sheet.
    """
    texts = [_text(rows[position][index["Daily Production"]]) for position in members]
    numbers: list[float] = []
    for text in texts:
        cleaned = text.replace(",", "")
        if not _is_numeric(cleaned):
            return _DELIMITER.join(texts)
        numbers.append(float(cleaned))
    total = sum(numbers)
    return str(int(total)) if total.is_integer() else str(total)


def _equipment_count(
    members: Sequence[int], rows: Sequence[tuple[object, ...]], index: Mapping[str, int]
) -> tuple[str, str]:
    """§7 -- the shared equipment count when every member agrees and it is
    numeric, else a vendor-sizing placeholder."""
    values = {_text(rows[position][index["Number of Equipment Required"]]) for position in members}
    if len(values) == 1:
        (value,) = values
        if _is_numeric(value):
            return value, "CALCULATED"
    return "TBD-VENDOR-SIZING", "VENDOR_SIZING_REQUIRED"


def _row(
    requirement: Requirement,
    option: str,
    members: list[int],
    *,
    rows: Sequence[tuple[object, ...]],
    index: Mapping[str, int],
    sids: Sequence[str],
    rules: Mapping[str, Any],
) -> tuple[object, ...]:
    """One Tab 1 row: one Requirement, one Option."""
    first = rows[members[0]]

    sip_value, sip_note = _sip(first, index, rules)
    em_value, em_note = normalise_em(
        _text(first[index["Cleanroom Grade"]]),
        _text(first[index["Environmental Monitoring Requirement"]]),
        rules,
    )
    hvac_value, hvac_note = normalise_hvac(_text(first[index["HVAC Classification"]]), rules)
    notes = _DELIMITER.join(note for note in (sip_note, em_note, hvac_note) if note)

    conceptual, status = _equipment_count(members, rows, index)

    values: dict[str, object] = {
        "Sequence Number": requirement.sequence,
        "Equipment Requirement ID": requirement.rid,
        "Option (1/2/3)": option,
        "Configuration Variant": _CONFIGURATION_VARIANT,
        "Manufacturing Stage(s)": _unique_join(members, rows, index, "Manufacturing Stage"),
        "Manufacturing Process(es) Served": _unique_join(
            members, rows, index, "Manufacturing Operation"
        ),
        "Equipment Category": _text(first[index["Equipment Category"]]),
        "Equipment Name / Plant Requirement": equipment_base(first, index),
        "Equipment Function": _text(first[index["Equipment Function"]]),
        "Plant Capacity Requirement / Demand Basis": _demand_basis(members, rows, index),
        "Conceptual Number of Equipment Required": conceptual,
        "Material of Construction": _text(first[index["Material of Construction"]]),
        "Contact Product? (Yes/No)": _text(first[index["Contact Product? (Yes/No)"]]),
        "CIP Required": _text(first[index["CIP Required"]]),
        "SIP Required": sip_value,
        "Cleaning Method": _text(first[index["Cleaning Method"]]),
        "Automation Level": _text(first[index["Automation Level"]]),
        "PLC Required": _text(first[index["PLC Required"]]),
        "SCADA Compatible": _text(first[index["SCADA Compatible"]]),
        "Utility Requirements": _text(first[index["Utility Requirements"]]),
        "HVAC Classification / Design Basis": hvac_value,
        "Cleanroom Grade": _text(first[index["Cleanroom Grade"]]),
        "Differential Pressure / Containment Requirement": _text(
            first[index["Differential Pressure Requirement"]]
        ),
        "Environmental Monitoring Requirement": em_value,
        "Validation Requirement": _text(first[index["Validation Requirement"]]),
        "IQ/OQ/PQ Required": _text(first[index["IQ/OQ/PQ Required"]]),
        "Calibration Requirement": _text(first[index["Calibration Requirement"]]),
        "Regulatory References": _text(first[index["Regulatory References"]]),
        "Source Record IDs": _DELIMITER.join(sids[position] for position in members),
        "Sharing / Scheduling Basis": (
            f"Shared across {len(members)} source records."
            if len(members) > 1
            else "Dedicated."
        ),
        "Capacity Calculation Status": status,
        "Engineering Notes": notes,
    }
    return tuple(values[column] for column in PLANT_COLUMNS)


def plant_rows(
    rows: Sequence[tuple[object, ...]],
    index: Mapping[str, int],
    sids: Sequence[str],
    rules: Mapping[str, Any],
) -> tuple[tuple[object, ...], ...]:
    """§7 -- one Tab 1 row per Requirement and Option.

    Controller ruling R1 is why this is a two-pass function rather than one:
    every row's SIP value is normalised first (§6.1), and only the positions
    where that changed anything are handed to `assign_identity` as
    `sip_by_position`. Grouping on the raw source value instead would split
    a corrected autoclave from an identical twin whose source already said
    "No" -- two rows that describe the same plant requirement getting two
    different Equipment Requirement IDs. Building each row's `SIP Required`
    cell then re-runs the same `_sip` computation on that row rather than
    trusting a second, separately-derived value, so the cell can never say
    something the key disagrees with.
    """
    sip_by_position: dict[int, str] = {}
    for position, row in enumerate(rows):
        value, note = _sip(row, index, rules)
        if note:
            sip_by_position[position] = value

    requirements = assign_identity(rows, index, sip_by_position=sip_by_position)

    built: list[tuple[object, ...]] = []
    for requirement in requirements:
        for option, members in _by_option(requirement.positions, rows, index).items():
            built.append(
                _row(requirement, option, members, rows=rows, index=index, sids=sids, rules=rules)
            )
    return tuple(built)
