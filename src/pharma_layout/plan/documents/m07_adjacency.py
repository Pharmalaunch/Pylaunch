"""Module 7 -- the Room Adjacency Matrix (Step 6 §15).

The N x N table, its legend, and a summary of what the codes add up to. The
computation is :mod:`pharma_layout.plan.adjacency`'s; this module chooses the
worksheets.

The summary sheet exists because an N x N grid of forty-three rooms is 1,849
cells and the four that say ``SEG`` are the four a reviewer needs to find. It
lists them explicitly, so the finding does not depend on somebody scanning.
"""

from __future__ import annotations

from pathlib import Path

from pharma_layout.naming import artifact_name
from pharma_layout.plan.adjacency import SEG, AdjacencyMatrix, build_adjacency
from pharma_layout.plan.model import PlanningModel
from pharma_layout.plan.writers import write_planning_workbook
from pharma_layout.report.xlsx import Sheet

__all__ = ["build"]

TITLE = "Room Adjacency Matrix"


def build(plan: PlanningModel, out_dir: Path) -> Path:
    matrix = build_adjacency(plan)
    sheets = (
        _matrix_sheet(matrix),
        _legend_sheet(plan, matrix),
        _segregation_sheet(plan, matrix),
    )
    return write_planning_workbook(
        plan, sheets, out_dir / artifact_name(plan.config, "plan07", ".xlsx")
    )


def _matrix_sheet(matrix: AdjacencyMatrix) -> Sheet:
    """The grid itself, rows and columns in physical reading order."""
    return Sheet(
        "Adjacency Matrix",
        ("Room_ID", *matrix.room_ids),
        [[room_id, *codes] for room_id, codes in zip(matrix.room_ids, matrix.codes, strict=True)],
    )


def _legend_sheet(plan: PlanningModel, matrix: AdjacencyMatrix) -> Sheet:
    """What each code means, and how many cells carry it."""
    rows = [
        [code, meaning, str(matrix.count(code))]
        for code, meaning in plan.tables.adjacency_codes
        if code != "NONE"
    ]
    rows.append(
        [
            plan.tables.adjacency_none,
            dict(plan.tables.adjacency_codes)["NONE"],
            str(matrix.count(plan.tables.adjacency_none)),
        ]
    )
    rows.append(
        [
            "RULE",
            "Any adjacency across a grade boundary is an airlock, never a bare adjacency. "
            "A grade-crossing pair with no change room bridging that boundary is reported "
            "as segregated.",
            "",
        ]
    )
    return Sheet("Legend", ("Code", "Meaning", "Cells"), rows)


def _segregation_sheet(plan: PlanningModel, matrix: AdjacencyMatrix) -> Sheet:
    """Every pair the matrix says must be segregated, once each.

    Upper triangle only: the relation is symmetric, and listing both halves
    would double every finding and make the count read as twice the problem.
    """
    rows: list[list[object]] = []
    for i, first in enumerate(matrix.room_ids):
        for second in matrix.room_ids[i + 1 :]:
            if matrix.code(first, second) != SEG:
                continue
            a, b = plan.plan_for(first), plan.plan_for(second)
            rows.append(
                [
                    first,
                    a.room.name,
                    a.zone_class.label,
                    second,
                    b.room.name,
                    b.zone_class.label,
                    _why(a.zone_class.label, b.zone_class.label, a.containment or b.containment),
                ]
            )
    return Sheet(
        "Segregation required",
        (
            "Room_ID A",
            "Name A",
            "Grade A",
            "Room_ID B",
            "Name B",
            "Grade B",
            "Why",
        ),
        rows,
    )


def _why(first: str, second: str, contained: bool) -> str:
    if contained:
        return "One of the two carries a containment signal and must not be openly connected."
    return f"{first} and {second} adjoin with no change room bridging that boundary."
