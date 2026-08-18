"""Group 2 -- the Vendor List, and the copies of the matrix it enriches.

Reads the Step 2 workbook, sizes each machine against the demand its rows carry,
and writes the ranked vendor picks. Where the cache holds answers it also writes
vendor-overlaid copies of both matrices, beside the originals rather than in
place of them.

**Filling is not a side effect.** Pass no transport and the run is offline: the
cache is read, anything missing is flagged, and the rows say so. Pass one and
the contexts the cache lacks are answered, once. A re-quote changes prices,
which changes machine counts, which changes room sizes, which changes every
coordinate on the drawing -- that should be something a person decided.
"""

from __future__ import annotations

from pathlib import Path

from pharma_layout.config.resolved import ResolvedConfig
from pharma_layout.stages.contracts import (
    VendorInputs,
    VendorResult,
    assert_em2,
)

__all__ = ["run"]


def run(inputs: VendorInputs, out_dir: Path, config: ResolvedConfig) -> VendorResult:
    """Size the matrix, write the list, and overlay what the cache can answer."""
    from pharma_layout.chain import CACHE_NAME, StageReport, _vendors  # noqa: PLC0415

    assert_em2(inputs.em2)
    out_dir.mkdir(parents=True, exist_ok=True)
    cache_path = inputs.cache if inputs.cache is not None else out_dir / CACHE_NAME

    reports: list[StageReport] = []
    vendor_list, fill, unanswered, enriched, report, rows, answered = _vendors(
        inputs.em2,
        out_dir,
        reports,
        config=config,
        cache_path=cache_path,
        transport=inputs.transport,
        transport_name=inputs.transport_name,
        refresh=inputs.refresh,
        with_options_report=inputs.with_options_report,
        oee=inputs.oee,
        working_days=inputs.working_days,
        operating_hours=inputs.operating_hours,
        on_stage=None,
        on_lookup=None,
    )
    return VendorResult(
        vendor_list=vendor_list,
        cache=cache_path,
        rows=rows,
        answered=answered,
        enriched=enriched,
        options_report=report,
        fill=fill,
        unanswered=unanswered,
    )

