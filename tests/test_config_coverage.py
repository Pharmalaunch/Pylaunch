"""Every declared setting is either read or declared dormant, with a reason.

A configuration key that nothing reads is worse than a missing feature: it
tells a reviewer the knob exists, and the run ignores it in silence.  The audit
found 30 such keys.  Four were removed, three were wired up, and the rest are
genuinely dormant for one stated reason -- they configure File 1, the governing
document this build does not write.

The measurement is runtime, not static.  Keys reach the getters as parameters
(``f"vocab.utility_tokens.{token}"``), so a source scan reports live keys as
dead; three separate static passes during the audit gave three different wrong
answers.  ``tests/conftest.py`` records every path the code asks for, and this
module -- ordered last -- compares that against the pack.
"""

from __future__ import annotations

import json
from collections.abc import Mapping
from decimal import Decimal
from importlib.resources import files
from typing import Any

import pytest

from pharma_layout.config.merge import leaf_paths

# Imported for the side effect: a gate registers when its module is imported,
# so `registry.ids()` is only complete once the package has been. Without this
# the gate check below passed under `pytest` and failed under
# `pytest tests/test_config_coverage.py`, reporting G13_SCALE_PERFORMANCE as
# configured-but-unregistered when it is registered and passing in every run.
# A test whose verdict depends on what else the session happened to import is
# the same defect as a suite with a random seed.
from pharma_layout.validate import gates as _gates  # noqa: F401
from pharma_layout.validate.gate import registry
from tests import conftest

#: Settings that no code path reads, each with the reason it is still declared.
#: Every entry here configures File 1 -- the governing document carrying the
#: Room, Equipment and Zone registers.  This build produces File 2 only, and
#: `output.emit` already reports File 1 as undelivered on every run, so the
#: block is disclosed rather than hidden.  Anything that is *not* File 1 does
#: not belong in this list: wire it up or delete it.
RESERVED: Mapping[str, str] = {
    "format.area_places": "File 1: decimal places on register area columns",
    "format.locale": "File 1 and File 2: pinned invariant, declared so the choice is visible",
    "format.thousands_separator": "read by DimFormatter; empty here, so no run shows it",
    "operation_synonyms.report_to": "File 1: which appendix discloses a synonym merge",
    "output.docx_normalize_zip_timestamps": "File 1: .docx archive timestamp normalisation",
    "output.file1_name": "File 1: filename",
    **{
        f"registers.{register}.{field}": f"File 1: the {register.replace('_', ' ')} register"
        for register in ("appendix_e", "corridor_details", "equipment", "exterior_access", "room")
        for field in ("columns", "extra_columns", "sort")
    },
}


def _pack() -> Any:
    text = files("pharma_layout.config.packs").joinpath("lut-v2.0.json").read_text("utf-8")
    return json.loads(text, parse_float=Decimal)


def _declared() -> set[str]:
    return set(leaf_paths(_pack()))


def test_every_configured_gate_is_registered() -> None:
    """A-2 -- the pack configured three gates that do not exist.

    `gates.G10_DIAGRAM_READABILITY`, `gates.G14_PRESSURE_COMPLETENESS` and
    `gates.G24_CORRIDOR_REACHABILITY` each carried a `severity`, and none was
    registered -- while eighteen of the nineteen real gates had no entry at
    all. An operator opening the pack to downgrade a gate found three phantoms
    and none of the gates they actually had.
    """
    configured = set(_pack().get("gates", {}))
    missing = sorted(configured - set(registry.ids()))
    assert not missing, f"configured but never registered: {missing}"


def test_every_reserved_key_is_actually_declared() -> None:
    """A reservation for a key that no longer exists is stale documentation."""
    missing = sorted(set(RESERVED) - _declared())
    assert not missing, f"reserved but absent from the pack: {missing}"


def test_no_setting_is_declared_and_never_read() -> None:
    if not conftest.SESSION["full_run"]:
        pytest.skip("needs the whole suite; a filtered run is not a complete sample of reads")
    unread = sorted(_declared() - conftest.CONFIG_READS - set(RESERVED))
    assert not unread, (
        "declared, never read, and not reserved:\n  "
        + "\n  ".join(unread)
        + "\n\nWire the key up, delete it, or add it to RESERVED with the reason."
    )


def test_reserved_keys_stay_unread() -> None:
    """The other direction: a reservation that is wrong the moment it is read."""
    if not conftest.SESSION["full_run"]:
        pytest.skip("needs the whole suite; a filtered run is not a complete sample of reads")
    # `format.thousands_separator` is read -- it is listed for the opposite
    # reason, that its configured value is empty, so no output demonstrates it.
    live = sorted((set(RESERVED) & conftest.CONFIG_READS) - {"format.thousands_separator"})
    assert not live, f"reserved as dormant but read at runtime: {live}"
