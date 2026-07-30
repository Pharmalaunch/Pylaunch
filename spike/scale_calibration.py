#!/usr/bin/env python3
"""THROWAWAY. Pins the three scale constants the spec names but never supplies.

The spec derives a room card's size from the room's real L x W through a fixed
units-per-metre constant, then requires the card to hold a four-line header plus
one line per equipment item with no cap.  It gives no value for the constant,
the usable row width, or the minimum card floor.  Those three numbers decide
whether the whole drawing is legible, and roughly twenty-six days of later work
sits on top of them -- so they get measured against the real matrix now rather
than guessed and discovered wrong in P4.

Method: compute room dimensions for every derived room, sweep units-per-metre,
and for each candidate scale check the binding constraint -- the *narrowest*
card must still fit its topline, and the *tallest* equipment block must not need
more height than a sheet can carry.

Not production code.  It reimplements ingest crudely on purpose; P1 replaces it.
Run:  .venv/bin/python spike/scale_calibration.py <matrix.xlsx>
"""

from __future__ import annotations

import math
import re
import sys
from collections import defaultdict
from decimal import Decimal
from pathlib import Path

import pandas as pd

sys.path.insert(0, str(Path(__file__).resolve().parents[1] / "src"))

from pharma_layout.config.loader import load_config  # noqa: E402

# Rough advance width as a fraction of font size, for a Helvetica-like stack.
# Good to about 5% for mixed-case Latin text, which is all a sweep needs.
AVG_CHAR = 0.52
BOLD_CHAR = 0.56


def text_w(s: str, size: float, bold: bool = False) -> float:
    return len(s) * size * (BOLD_CHAR if bold else AVG_CHAR)


def norm(v: object) -> str:
    return re.sub(r"\s+", " ", "" if v is None else str(v)).strip()


def main(path: Path) -> int:
    cfg = load_config()

    # ---- crude ingest -----------------------------------------------------
    book = pd.ExcelFile(path)
    sheet = next((s for s in book.sheet_names if "matrix" in s.lower()), book.sheet_names[0])
    df = pd.read_excel(path, sheet_name=sheet, dtype=str, keep_default_na=False, na_filter=False)
    df = df.dropna(how="all")
    df.columns = [norm(c) for c in df.columns]

    def col(*names: str) -> str:
        for n in names:
            if n in df.columns:
                return n
        raise SystemExit(f"none of {names} in {list(df.columns)[:8]}...")

    c_op = col("Manufacturing Operation")
    c_gr = col("Cleanroom Grade")
    c_cat = col("Equipment Category")
    c_name = col("Equipment Name")
    c_model = col("Equipment Model Name", "Equipment Model Number", "Model Name")
    c_drug = col("Drug Name")

    # ---- group into candidate rooms --------------------------------------
    rooms: dict[tuple[str, str], list[pd.Series]] = defaultdict(list)
    for _, row in df.iterrows():
        rooms[(norm(row[c_op]).lower(), norm(row[c_gr]).lower())].append(row)

    # ---- dimension formula ------------------------------------------------
    fp = {k.lower(): v for k, v in cfg.mapping("dimensions.equipment_footprint").items()}
    fb = cfg.seq("dimensions.equipment_footprint_fallback")
    circ = cfg.decimal("dimensions.personnel_circulation_buffer_m2")
    elong = cfg.decimal("dimensions.elongation_ratio")
    cap = cfg.decimal("dimensions.max_inflation_multiple")
    buffers = cfg.rules("dimensions.process_buffer_by_pattern")

    def room_area(recs: list[pd.Series]) -> tuple[Decimal, Decimal, Decimal, int]:
        cats: dict[str, tuple[Decimal, Decimal]] = {}
        for r in recs:
            cat = norm(r[c_cat]).lower()
            pair = fp.get(cat, fb)
            cats[cat] = (Decimal(str(pair[0])), Decimal(str(pair[1])))
        packed = sum((L * W for L, W in cats.values()), Decimal(0))
        extra = Decimal(0)
        op = norm(recs[0][c_op])
        for rule in buffers:
            if re.search(str(rule["pattern"]), op):
                extra = Decimal(str(rule["value"]))
                break
        optimum = packed + circ + extra
        # Express the area as a rectangle at the target elongation, then clamp
        # to the inflation cap with the packed footprint as an absolute floor.
        W = (optimum / elong).sqrt()
        L = W * elong
        if L * W > optimum * cap:
            k = ((optimum * cap) / (L * W)).sqrt()
            L, W = L * k, W * k
        return L, W, optimum, len(recs)

    measured = []
    for (op, _grade), recs in sorted(rooms.items()):
        L, W, area, n = room_area(recs)
        names = []
        for r in recs:
            model, nm = norm(r[c_model]), norm(r[c_name])
            names.append(f"{model} {nm}".strip() if model else nm)
        measured.append(
            {
                "op": norm(recs[0][c_op]),
                "L": L,
                "W": W,
                "area": area,
                "items": n,
                "drugs": len({norm(r[c_drug]) for r in recs}),
                "longest": max((len(s) for s in names), default=0),
            }
        )

    measured.sort(key=lambda m: m["L"] * m["W"])
    print(f"input          : {path.name}  sheet={sheet!r}  rows={len(df)}")
    print(f"candidate rooms: {len(measured)}\n")
    print("  smallest 3 by area:")
    for m in measured[:3]:
        print(
            f"    {float(m['L']):5.1f} x {float(m['W']):4.1f} m  {m['items']:2d} item(s)  {m['op'][:44]}"
        )
    print("  largest 3 by area:")
    for m in measured[-3:]:
        print(
            f"    {float(m['L']):5.1f} x {float(m['W']):4.1f} m  {m['items']:2d} item(s)  {m['op'][:44]}"
        )

    # ---- what the card must hold -----------------------------------------
    line_h = float(cfg.decimal("card.detail_block_line_height"))
    max_chars = cfg.integer("card.model_name_max_chars")
    pad = 8.0
    # Topline under the icon_and_label conformance choice: room tag, zone label,
    # grade badge, pressure icon, pressure label.
    zone_labels = list(cfg.mapping("zones.short_labels").values())
    topline_min = (
        text_w("R-99", 10, bold=True)
        + 6
        + text_w(min(zone_labels, key=len), 8.6)
        + 6
        + text_w("Grade B", 9, bold=True)
        + 6
        + 14
        + text_w("AMB/NA", 8, bold=True)
        + 2 * pad
    )
    header_h = 15 + 14 + 12 + 10  # topline, room name, dims row, separators

    # The topline is the binding constraint, so cost it three ways: the two
    # conformance readings of the pressure field, and the effect of the
    # degradation ladder that abbreviates an over-long zone label.
    fixed = text_w("R-99", 10, bold=True) + text_w("Grade B", 9, bold=True) + 3 * 6 + 2 * pad
    icon_w, label_w = 14.0, text_w("AMB/NA", 8, bold=True) + 6
    zone_short = text_w(min(zone_labels, key=len), 8.6)
    zone_long = text_w(max(zone_labels, key=len), 8.6)
    zone_abbrev = text_w("CORE", 8.6)  # what the priority ladder degrades to

    variants = {
        "icon_and_label, longest zone": fixed + icon_w + label_w + zone_long,
        "icon_and_label, shortest zone": fixed + icon_w + label_w + zone_short,
        "icon_and_label, zone abbreviated": fixed + icon_w + label_w + zone_abbrev,
        "icon_only, shortest zone": fixed + icon_w + zone_short,
        "icon_only, zone abbreviated": fixed + icon_w + zone_abbrev,
    }
    print("\n  topline width required:")
    for name, w in sorted(variants.items(), key=lambda kv: -kv[1]):
        print(f"    {w:6.0f} units   {name}")
    print(f"  header height  : {header_h:5.1f} units before any equipment line")

    narrowest = min(measured, key=lambda m: m["L"])
    tallest = max(measured, key=lambda m: m["items"])
    nl = float(narrowest["L"])
    print(f"  narrowest card : {nl:.1f} m wide  ({narrowest['op'][:40]})")
    print(f"  most items     : {tallest['items']} in {tallest['op'][:40]}")

    # ---- sweep -------------------------------------------------------------
    binding = variants["icon_and_label, zone abbreviated"]
    print(f"\n  sweep against the binding case: narrowest card must hold " f"{binding:.0f} units\n")
    print(
        f"{'u/m':>5} {'narrow card':>12} {'fits':>6} {'tallest card':>13} {'widest':>8} "
        f"{'6-row width':>12}"
    )
    print("-" * 62)
    chosen = None
    for upm in (14, 20, 26, 30, 34, 36, 38, 40, 44, 48):
        narrow_w = nl * upm
        ok = narrow_w >= binding
        card_h = max(float(tallest["W"]) * upm, header_h + tallest["items"] * line_h)
        widest = max(float(m["L"]) for m in measured) * upm
        med = sorted(float(m["L"]) * upm for m in measured)[len(measured) // 2]
        print(
            f"{upm:5d} {narrow_w:12.0f} {'yes' if ok else 'NO':>6} {card_h:13.0f} "
            f"{widest:8.0f} {med * 6 + 12 * 5:12.0f}"
        )
        if ok and chosen is None:
            chosen = upm

    if chosen is None:
        print("\n  NO viable scale in range -- the topline cannot fit the narrowest card.")
        return 1

    print(f"\n  minimum viable units_per_metre : {chosen}")
    rec = chosen + 4
    widths = sorted(float(m["L"]) * rec for m in measured)
    heights = sorted(float(m["W"]) * rec for m in measured)
    median = widths[len(widths) // 2]
    print(f"  recommended (headroom for a longer name)      : {rec}")
    print(f"\n  at {rec} u/m")
    print(f"    card width   min {widths[0]:.0f}  median {median:.0f}  max {widths[-1]:.0f}")
    print(
        f"    card height  min {heights[0]:.0f}  median "
        f"{heights[len(heights) // 2]:.0f}  max {heights[-1]:.0f}"
    )
    for target in (4, 6, 8, 10):
        print(
            f"    {target:2d}-card row of median width: "
            f"{median * target + 12 * (target - 1):.0f} units"
        )
    print(
        f"\n    suggested usable_row_width_units : "
        f"{math.ceil((median * 6 + 12 * 5) / 100) * 100}"
    )
    print(
        f"    suggested card.min_size_units    : "
        f"[{math.floor(widths[0] / 5) * 5:.0f}, {math.floor(heights[0] / 5) * 5:.0f}]"
        f"   (below the smallest real card, so it stays a rare safeguard)"
    )
    return 0


if __name__ == "__main__":
    if len(sys.argv) < 2:
        raise SystemExit(__doc__)
    raise SystemExit(main(Path(sys.argv[1]).expanduser()))
