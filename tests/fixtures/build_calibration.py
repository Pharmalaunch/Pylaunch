"""Builds `calibration.xlsx`, the tracked workbook the geometry sweep runs on.

Run it to regenerate:

    python tests/fixtures/build_calibration.py

**Why this exists.** The sweep and the scale tests used to run against a file in
a developer's Downloads folder. It was untracked, so on any other machine 65 of
713 tests skipped silently -- including every test that would have checked the
measured numbers quoted throughout the source. Nothing failed and nothing
warned; the suite simply got quieter.

**Why it is synthetic.** A real Equipment Matrix is a client's process. This
carries the *shape* that matters -- enough distinct operations to wrap rows,
two products so the sharing engine has pairs to judge, a cleanliness cascade so
change rooms are inserted, and the three pinned roles -- with invented names
and equipment. Nothing here is anybody's data.

**Why it is committed rather than generated at test time.** A fixture built on
the fly is a fixture that can drift with the code that builds it. The bytes are
fixed, so a number pinned against them stays pinned.
"""

from __future__ import annotations

import pathlib

import pandas as pd

HERE = pathlib.Path(__file__).parent
TARGET = HERE / "calibration.xlsx"

#: Deliberately invented names that match **no** §12c segregation stem, so the
#: sharing engine has a genuine pair to judge and the rooms deduplicate. The
#: first draft used "Alfacillin", which carries `cillin`; every room came back
#: dedicated and the fixture silently stopped exercising sharing at all.
PRODUCTS = (
    "Alfaxetine Sodium for Injection 500 mg/vial",
    "Betaxamide Solution for Infusion 40 mg/10 mL",
)

#: A conventional small-volume parenteral route, warehouse through dispatch.
#: The grade cascade is what makes the change-room engine insert airlocks, and
#: the sequence numbers are what the material flow follows.
PROCESS: tuple[tuple[str, str, str, str], ...] = (
    (
        "Raw Material Receipt",
        "Goods Receipt & Verification",
        "Unclassified / Controlled-Not-Classified (CNC)",
        "Goods Receipt Station",
    ),
    (
        "Raw Material Receipt",
        "Quarantine Storage",
        "Unclassified / Controlled-Not-Classified (CNC)",
        "Pallet Racking",
    ),
    ("Sampling", "Raw Material Sampling", "Grade C", "Sampling Booth"),
    ("Dispensing", "Raw Material Dispensing", "Grade C", "Dispensing Booth"),
    ("Dispensing", "Excipient Weighing", "Grade C", "Weighing Station"),
    ("Compounding", "Solution Compounding", "Grade C", "Compounding Vessel"),
    ("Compounding", "Bulk Solution Hold", "Grade C", "Jacketed Hold Tank"),
    ("Filtration", "Prefiltration", "Grade C", "Filtration Skid"),
    ("Filtration", "Sterilising Filtration", "Grade A", "Sterilising Filter Housing"),
    ("Component Preparation", "Vial Washing", "Grade C", "Vial Washer"),
    ("Component Preparation", "Depyrogenation", "Grade A", "Depyrogenation Tunnel"),
    ("Component Preparation", "Stopper Processing", "Grade B", "Stopper Processor"),
    ("Filling", "Aseptic Filling", "Grade A", "Filling Line"),
    ("Filling", "Stoppering", "Grade A", "Stoppering Unit"),
    ("Lyophilisation", "Freeze Drying", "Grade A", "Lyophiliser"),
    ("Capping", "Vial Capping", "Grade C", "Capping Machine"),
    ("Inspection", "Visual Inspection", "Grade D", "Inspection Machine"),
    ("Inspection", "Container Closure Integrity Testing", "Grade D", "CCIT Tester"),
    (
        "Primary Packaging",
        "Labelling",
        "Unclassified / Controlled-Not-Classified (CNC)",
        "Labelling Machine",
    ),
    (
        "Secondary Packaging",
        "Cartoning",
        "Unclassified / Controlled-Not-Classified (CNC)",
        "Cartoning Machine",
    ),
    (
        "Secondary Packaging",
        "Case Packing",
        "Unclassified / Controlled-Not-Classified (CNC)",
        "Case Packer",
    ),
    (
        "Secondary Packaging",
        "Palletisation",
        "Unclassified / Controlled-Not-Classified (CNC)",
        "Palletiser",
    ),
    (
        "Finished Goods",
        "Finished Goods Quarantine",
        "Unclassified / Controlled-Not-Classified (CNC)",
        "Pallet Racking",
    ),
    (
        "Finished Goods",
        "Finished Goods Storage",
        "Unclassified / Controlled-Not-Classified (CNC)",
        "Pallet Racking",
    ),
    (
        "Dispatch",
        "Controlled Storage Post-Release",
        "Unclassified / Controlled-Not-Classified (CNC)",
        "Pallet Racking",
    ),
)

HVAC = {
    "Grade A": "ISO 5 (Grade A) within ISO 7 (Grade B) background",
    "Grade B": "ISO 7 (Grade B) at rest",
    "Grade C": "ISO 8 (Grade C) at rest",
    "Grade D": "ISO 9 (Grade D) at rest",
    "Unclassified / Controlled-Not-Classified (CNC)": (
        "CNC - Ventilated, no particulate classification"
    ),
}
PRESSURE = {
    "Grade A": "+15 Pa cascade to adjacent room",
    "Grade B": "+12 Pa cascade to adjacent room",
    "Grade C": "+10 Pa cascade to adjacent room",
    "Grade D": "+8 Pa cascade to adjacent room",
    "Unclassified / Controlled-Not-Classified (CNC)": "Room-neutral / not classified",
}


def rows() -> list[dict[str, str]]:
    out: list[dict[str, str]] = []
    for product in PRODUCTS:
        for index, (stage, operation, grade, category) in enumerate(PROCESS, start=1):
            out.append(
                {
                    "Drug Name": product,
                    "Ingredient": product.split()[0],
                    "Manufacturing Stage": stage,
                    "Manufacturing Operation": operation,
                    "Process Sequence Number": str(index * 10),
                    "Equipment Category": category,
                    "Equipment Name": category,
                    "Equipment Model Name": f"CAL-{index:03d} {category}",
                    "Number of Equipment Required": "1",
                    "Utility Requirements": (
                        "Electrical Power, Compressed Air (utility grade), HVAC"
                    ),
                    "HVAC Classification": HVAC[grade],
                    "Cleanroom Grade": grade,
                    "Differential Pressure Requirement": PRESSURE[grade],
                }
            )
    return out


def main() -> int:
    pd.DataFrame(rows()).to_excel(TARGET, sheet_name="Equipment Matrix", index=False)
    print(f"  wrote {TARGET.name}: {len(rows())} rows, {len(PRODUCTS)} products")
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
