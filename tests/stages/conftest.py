"""Canned inter-group files, built once for the whole stage suite.

Each group's test is handed the *file* its predecessor would have produced, and
never calls that predecessor itself -- which is the property the whole refactor
exists to establish. Building them here once rather than committing three more
binaries follows the convention the rest of the suite already uses for generated
inputs, and costs one run of groups 1 and 2 per session.

The tradeoff is honest and worth naming: if group 1 breaks, these fixtures break
and every stage test fails with it. What the split still buys is that a group's
*test body* exercises one group's code path, so a failure inside
``test_vendor_stage`` is a vendor defect rather than a matrix one.
"""

from __future__ import annotations

from pathlib import Path

import pytest

from pharma_layout.config.loader import load_config
from pharma_layout.config.resolved import ResolvedConfig
from pharma_layout.stages.runner import StageId, StageRequest, run_selected


@pytest.fixture(scope="session")
def config() -> ResolvedConfig:
    return load_config()


@pytest.fixture(scope="session")
def canned(
    drugs_list: Path, config: ResolvedConfig, tmp_path_factory: pytest.TempPathFactory
) -> dict[str, Path]:
    """A Step 2 workbook and a Vendor List, as inputs for the later groups."""
    out = tmp_path_factory.mktemp("canned")
    run_selected(
        {StageId.MATRIX, StageId.VENDOR}, StageRequest(source=drugs_list), out, config
    )
    return {
        "drugs": drugs_list,
        "em1": out / "Equipment_Matrix_1.xlsx",
        "em2": out / "Equipment_Matrix_2.xlsx",
        "vendor_list": out / "Vendor_List.xlsx",
    }
