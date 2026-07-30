"""Shared fixtures.

The matrix fixture is written in-process rather than committed: the suite then
runs anywhere, and each test can state the shape it needs without a reader
having to open a binary file to understand the case.
"""

from __future__ import annotations

from pathlib import Path

import pandas as pd
import pytest

#: A minimal row satisfying every required field, with values drawn from the
#: real workbooks so the vocabulary rules are exercised rather than bypassed.
MATRIX_ROW: dict[str, str] = {
    "Drug Name": "Artesunate Powder for Injection 110 mg/vial",
    "Ingredient": "Artesunate",
    "Manufacturing Stage": "Raw Material Receipt",
    "Manufacturing Operation": "Goods Receipt & Verification",
    "Process Sequence Number": "10",
    "Equipment Category": "Goods Receipt Station",
    "Equipment Name": "Receiving Station",
    "Equipment Model Name": "ZT230 RFID/Barcode Receiving Station",
    "Number of Equipment Required": "1",
    "Utility Requirements": "Electrical Power, Compressed Air (utility grade), HVAC",
    "HVAC Classification": "CNC - Ventilated, no particulate classification",
    "Cleanroom Grade": "Unclassified / Controlled-Not-Classified (CNC)",
    "Differential Pressure Requirement": "Room-neutral / not classified",
}

#: A second row in a classified zone, so grade resolution and the HVAC oracle
#: both have something real to do.
ASEPTIC_ROW: dict[str, str] = {
    **MATRIX_ROW,
    "Manufacturing Stage": "Filling",
    "Manufacturing Operation": "Aseptic Liquid Filling",
    "Process Sequence Number": "120",
    "Equipment Category": "Liquid Filling Line",
    "Equipment Name": "Aseptic Filling Line",
    "Equipment Model Name": "Bausch+Strobel AFB 3000",
    "Utility Requirements": (
        "Purified Water/WFI (as applicable), Nitrogen (inerting, as applicable)"
    ),
    "HVAC Classification": "ISO 5 (Grade A) within ISO 7 (Grade B) background",
    "Cleanroom Grade": "Grade A (local zone) with Grade B background",
    "Differential Pressure Requirement": "Positive, cascading: +45-60 Pa to adjacent corridor",
}

#: The §10 terminus. Derivation refuses to build a facility with no
#: finished-goods storage node, because the outbound truck route and the
#: Internal Dispatch pinning both attach to it -- so every fixture that runs the
#: whole pipeline needs one, exactly as a real matrix does.
STORAGE_ROW: dict[str, str] = {
    **MATRIX_ROW,
    "Manufacturing Stage": "Finished Goods",
    "Manufacturing Operation": "Controlled Storage (Post-Release)",
    "Process Sequence Number": "300",
    "Equipment Category": "Storage Rack",
    "Equipment Name": "Pallet Racking",
    "Equipment Model Name": "Selective Pallet Rack, 6 m",
    "Utility Requirements": "Electrical Power, HVAC",
    "Differential Pressure Requirement": "Ambient / not applicable",
}

#: The rows every whole-pipeline fixture uses: reception, an aseptic step, and
#: the finished-goods terminus. Small enough to reason about, complete enough
#: that role detection, grade resolution and the change-room walk all fire.
DEFAULT_ROWS: tuple[dict[str, str], ...] = (MATRIX_ROW, ASEPTIC_ROW, STORAGE_ROW)


def write_matrix(path: Path, rows: list[dict[str, str]] | None = None) -> Path:
    """Write a single-sheet Equipment Matrix workbook."""
    frame = pd.DataFrame(rows if rows is not None else list(DEFAULT_ROWS))
    frame.to_excel(path, sheet_name="Equipment Matrix", index=False)
    return path


@pytest.fixture(scope="session")
def real() -> Path:
    """The supplied Equipment Matrix, skipped where it is not on this machine.

    The fixture workbook is three rows and cannot exercise row wrapping, pinning
    or inter-row flow transit. Those need a facility with real proportions, so
    the geometry sweep runs against the real file and skips without it.
    """
    path = Path.home() / "Downloads" / "_Equipment_Matrix.xlsx"
    if not path.is_file():
        pytest.skip(f"the supplied Equipment Matrix is not at {path}")
    return path


@pytest.fixture
def matrix(tmp_path: Path) -> Path:
    """A three-row Equipment Matrix: reception, aseptic filling, FG storage."""
    return write_matrix(tmp_path / "matrix.xlsx")
