"""Shared fixtures.

The matrix fixture is written in-process rather than committed: the suite then
runs anywhere, and each test can state the shape it needs without a reader
having to open a binary file to understand the case.
"""

from __future__ import annotations

from collections.abc import Mapping
from pathlib import Path

import pandas as pd
import pytest
from hypothesis import settings

from pharma_layout.config.merge import leaf_paths
from pharma_layout.config.resolved import ResolvedConfig

# Hypothesis draws a different set of examples on every run unless told not to,
# and this project's whole contract is that a run is reproducible. A suite that
# passes today and fails tomorrow on the same commit cannot be the evidence a
# byte-identical build rests on, and for anyone who receives this repository a
# random red is indistinguishable from a broken checkout.
#
# Two real defects were found exactly that way -- `truncate` returning an
# ellipsis wider than its own limit, and a cell of 1.8e308 escaping the reader
# as a bare OverflowError. Both are fixed, and both are pinned as ordinary
# example-based tests so they are checked on every run regardless of what
# hypothesis chooses to explore.
#
# To go looking for new ones: pytest --hypothesis-seed=random, or the deeper
# profile below. Six random seeds were run clean before the seed was fixed.
settings.register_profile("pharmalayout", derandomize=True)

#: For hunting rather than checking: ``pytest --hypothesis-profile=hunt``. The
#: fuzz cases set their own ``max_examples`` because each one writes a workbook
#: to disk, and an explicit setting wins over a profile -- so this deepens the
#: pure-function properties and leaves the workbook fuzzing where it is.
settings.register_profile("hunt", derandomize=False, max_examples=2000, deadline=None)

settings.load_profile("pharmalayout")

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
    """A facility with real proportions, tracked in the repository.

    The three-row `matrix` fixture cannot exercise row wrapping, pinning or
    inter-row flow transit; the sweep and the scale tests need a building with
    several rows and a sharing decision to make.

    This used to point at `~/Downloads/_Equipment_Matrix.xlsx` and *skip* when
    it was absent, which meant 65 of 713 tests -- the whole geometry sweep --
    ran on exactly one machine and silently vanished everywhere else, including
    CI. It is now `tests/fixtures/calibration.xlsx`, committed, synthetic, and
    regenerated by `tests/fixtures/build_calibration.py`. A missing fixture is
    now a failure, because it is supposed to be there.
    """
    path = Path(__file__).parent / "fixtures" / "calibration.xlsx"
    assert path.is_file(), (
        f"{path} is missing; regenerate it with tests/fixtures/build_calibration.py"
    )
    return path


@pytest.fixture(scope="session")
def drugs_list() -> Path:
    """The drugs list the SPEC-v4 chain starts from, tracked in the repository.

    Committed for the same reason `real` is: a fixture that lives in somebody's
    Downloads folder means the tests reading it quietly stop running everywhere
    else, and nobody finds out.
    """
    path = Path(__file__).parent / "fixtures" / "drugs.xlsx"
    assert path.is_file(), f"{path} is missing"
    return path


@pytest.fixture(scope="session")
def tracked_matrix() -> Path:
    """An Equipment Matrix produced by the Step 1 script itself.

    The one independent reference this chain has. Its two drugs carry 23 and 26
    operations -- exactly the powder-fill and lyophilise checksums -- so a test
    comparing against it is checking our reading of the script against somebody
    else's, which is how the Rule 1 contact-stage error was caught.
    """
    path = Path(__file__).parent / "fixtures" / "equipment_matrix_reference.xlsx"
    assert path.is_file(), f"{path} is missing"
    return path


@pytest.fixture
def matrix(tmp_path: Path) -> Path:
    """A three-row Equipment Matrix: reception, aseptic filling, FG storage."""
    return write_matrix(tmp_path / "matrix.xlsx")


# --------------------------------------------------------------- config reads
#
# Which settings the code actually asks for cannot be answered by reading the
# source: keys reach the getters as parameters -- `f"vocab.utility_tokens.{t}"`
# -- so a static pass calls live keys dead. The suite is the only complete
# sample of real behaviour available, so it is what the coverage guard in
# `test_config_coverage.py` measures against.

CONFIG_READS: set[str] = set()
_EXPANDED: set[str] = set()
_RAW = ResolvedConfig.raw


def _recording_raw(self: ResolvedConfig, path: str) -> object:
    if path not in _EXPANDED:
        _EXPANDED.add(path)
        node: object = self.data
        for part in path.split("."):
            if not isinstance(node, Mapping) or part not in node:
                node = None
                break
            node = node[part]
        else:
            # A caller fetching a subtree has read every leaf under it.
            CONFIG_READS.update(leaf_paths(node, prefix=path))  # type: ignore[arg-type]
        CONFIG_READS.add(path)
    return _RAW(self, path)


ResolvedConfig.raw = _recording_raw  # type: ignore[method-assign]

#: Set when this session collected the whole suite, so `CONFIG_READS` is the
#: complete sample. A filtered run makes the coverage guard skip rather than
#: fail for keys the selected tests never had a reason to read. A dict rather
#: than a module-level flag so the guard reads the value at assertion time
#: instead of importing whatever it happened to be at collection.
SESSION: dict[str, bool] = {"full_run": False}


def pytest_collection_modifyitems(config, items) -> None:
    SESSION["full_run"] = (
        list(config.args) == list(config.getini("testpaths"))
        and not config.option.keyword
        and not config.option.markexpr
        and not getattr(config.option, "deselect", None)
        and not getattr(config.option, "last_failed", False)
    )
    # The coverage guard reads what every other test asked for, so it runs last.
    items.sort(key=lambda item: item.nodeid.startswith("tests/test_config_coverage.py"))
