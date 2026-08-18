"""Matching a Vendor List row to the matrix line it prices.

Step 3's output names no drug, so the drug-and-ingredient key both readers used
is gone. What replaces it is the line identity Step 2 stamps and Step 3 copies:
a record computes the id from its own five key fields and looks the vendor row
up by it. Every member of a shared machine computes the same id, which is the
property that makes a shared machine's second drug reach its own price -- a
sequence-number join reaches only the first, because §6.3 gives a combined row
its first member's sequence.

**The fallback is not a courtesy.** Files written before the identity existed,
and any produced by another tool, carry no such column -- which today includes
the supplied ones. Those join by position, which §4.1 fixes as exactly two
vendor rows per combined row in order, cross-checked against the four fields
§4.3 copies. Where position and content disagree the file is refused: a
re-sorted Vendor List matched anyway prices one machine as another, silently,
and a facility built from it looks finished.
"""

from __future__ import annotations

from collections.abc import Mapping, Sequence
from dataclasses import dataclass
from typing import Final

from pharma_layout.errors import PharmaLayoutError
from pharma_layout.model.lineid import LINE_ID_HEADER, fallback_key, line_id

__all__ = ["BY_LINE_ID", "BY_POSITION", "JoinAmbiguous", "VendorIndex", "build_vendor_index"]

BY_LINE_ID: Final = "line id"
BY_POSITION: Final = "position"

#: §5 -- exactly two records per combined row, ranked best first.
_CHOICES_PER_LINE: Final = 2


class JoinAmbiguous(PharmaLayoutError):
    """E-JOIN-*: a Vendor List cannot be matched to the matrix beside it."""

    exit_code = 2


@dataclass(frozen=True, slots=True)
class VendorIndex:
    """Vendor rows by line identity, and which route resolved them.

    ``route`` is reported rather than kept private: "it matched positionally"
    is a fact a reader should be told, not one they have to assume.
    """

    by_line: Mapping[str, dict[int, dict[str, str]]]
    route: str

    def for_record(
        self,
        option: str | None,
        stage: str | None,
        operation: str | None,
        category: str | None,
        equipment_name: str | None,
        *,
        choice: int,
    ) -> dict[str, str] | None:
        """The vendor row pricing this record's machine at this choice.

        ``None`` where the Vendor List holds no such line, which is ordinary:
        an option the file was not built for, or a machine added to the matrix
        since. Never a guess.
        """
        wanted = line_id(option, stage, operation, category, equipment_name)
        return self.by_line.get(wanted, {}).get(choice)


def build_vendor_index(
    vendor_rows: Sequence[Mapping[str, str]],
    combined_rows: Sequence[Sequence[object]],
    *,
    combined_at: Mapping[str, int],
) -> VendorIndex:
    """Index the Vendor List by line identity, by whichever route is available."""
    if all(LINE_ID_HEADER in row and row[LINE_ID_HEADER] for row in vendor_rows):
        return VendorIndex(by_line=_by_stated_id(vendor_rows), route=BY_LINE_ID)
    return VendorIndex(
        by_line=_by_position(vendor_rows, combined_rows, combined_at=combined_at),
        route=BY_POSITION,
    )


def _by_stated_id(
    vendor_rows: Sequence[Mapping[str, str]],
) -> dict[str, dict[int, dict[str, str]]]:
    table: dict[str, dict[int, dict[str, str]]] = {}
    for row in vendor_rows:
        try:
            choice = int(str(row.get("Choice", "")).strip() or 0)
        except ValueError:
            continue
        table.setdefault(str(row[LINE_ID_HEADER]).strip(), {}).setdefault(choice, dict(row))
    return table


def _by_position(
    vendor_rows: Sequence[Mapping[str, str]],
    combined_rows: Sequence[Sequence[object]],
    *,
    combined_at: Mapping[str, int],
) -> dict[str, dict[int, dict[str, str]]]:
    """§4.1's relationship, checked rather than trusted."""
    expected = _CHOICES_PER_LINE * len(combined_rows)
    if len(vendor_rows) != expected:
        raise JoinAmbiguous(
            "E-JOIN-001",
            f"The Vendor List holds {len(vendor_rows)} row(s); the matrix beside it "
            f"has {len(combined_rows)} combined line(s), which is {expected}.",
            remediation="§4.1 writes exactly two vendor rows per combined line. A "
            "different count means these two files are not of each other. Re-run the "
            "vendor stage against this matrix.",
            context={"vendor_rows": len(vendor_rows), "combined_rows": len(combined_rows)},
        )

    table: dict[str, dict[int, dict[str, str]]] = {}
    for position, source in enumerate(combined_rows):
        stated = fallback_key(
            _at(source, combined_at, "Process Sequence Number"),
            _at(source, combined_at, "Option (1/2/3)"),
            _at(source, combined_at, "Manufacturing Operation"),
            _at(source, combined_at, "Equipment Category"),
        )
        identity = line_id(
            _at(source, combined_at, "Option (1/2/3)"),
            _at(source, combined_at, "Manufacturing Stage"),
            _at(source, combined_at, "Manufacturing Operation"),
            _at(source, combined_at, "Equipment Category"),
            _at(source, combined_at, "Equipment Name"),
        )
        for offset in range(_CHOICES_PER_LINE):
            row = vendor_rows[_CHOICES_PER_LINE * position + offset]
            found = fallback_key(
                row.get("Sequence Number"), row.get("Option"),
                row.get("Manufacturing Process Name"), row.get("Equipment Category"),
            )
            if found != stated:
                raise JoinAmbiguous(
                    "E-JOIN-002",
                    f"Vendor row {_CHOICES_PER_LINE * position + offset + 2} does not "
                    f"describe the matrix line it sits against: the matrix says "
                    f"{stated}, the vendor list says {found}.",
                    remediation="Without a Line ID column these two files are matched "
                    "by row order, so a sorted or edited Vendor List cannot be matched "
                    "at all. Re-run the vendor stage against this matrix rather than "
                    "letting one machine be priced as another.",
                    context={"row": _CHOICES_PER_LINE * position + offset + 2},
                )
            choice = offset + 1
            if str(row.get("Choice", "")).strip() != str(choice):
                raise JoinAmbiguous(
                    "E-JOIN-003",
                    f"Vendor row {_CHOICES_PER_LINE * position + offset + 2} states "
                    f"choice {row.get('Choice')!r} where {choice} was expected.",
                    remediation="§5 writes the two ranked choices in order, so they "
                    "alternate 1, 2 down the file. They do not here.",
                    context={"row": _CHOICES_PER_LINE * position + offset + 2},
                )
            table.setdefault(identity, {})[choice] = dict(row)
    return table


def _at(row: Sequence[object], index: Mapping[str, int], name: str) -> str:
    position = index.get(name)
    if position is None or position >= len(row):
        return ""
    value = row[position]
    return "" if value is None else str(value).strip()
