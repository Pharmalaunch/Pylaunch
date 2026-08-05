"""The canonical operation library (Step 1 §5).

Every drug's process is assembled from three pieces, none of which mentions a
drug: an envelope shared by all archetypes (§5.1), a process core chosen by one
lookup on the archetype (§5.2), and a checksum that says how many operations the
result must contain (§5.3).

**The checksum is the point.** A generator that quietly drops an operation --
because a name looked redundant, or because a list felt long -- produces a
facility missing a room, and nothing downstream would notice. §5.3 makes the
count a number to match rather than a judgement to trust, and §10(h) turns the
comparison into a gate. So the tables below are written once and the count is
derived from them; the two can never drift, because there is only one of them.

The two archetype-dependent slots in the closing block -- the quality check
(§5.4 Rule 6) and the primary pack -- resolve through the same lookup as the
core, so a new archetype is one entry in three tables and nothing else.
"""

from __future__ import annotations

from dataclasses import dataclass
from typing import Final

__all__ = [
    "Archetype",
    "Operation",
    "checksum",
    "operations_for",
]


@dataclass(frozen=True, slots=True)
class Operation:
    """One manufacturing operation: where it sits and what it is called."""

    stage: str
    name: str


class Archetype:
    """The archetype keys. Strings rather than an enum: they are also the
    lookup keys in three tables and the text logged in the appendix, and a
    single spelling for all three uses is one fewer thing to keep in step."""

    POWDER_FILL: Final = "Sterile parenteral -- powder-fill sub-path (no lyophilization)"
    LYOPHILISE: Final = "Sterile parenteral -- liquid-fill-and-lyophilize sub-path"
    TERMINAL: Final = "Sterile parenteral -- liquid, terminally sterilized sub-path"
    ORAL_SOLID: Final = "Oral solid (tablet / capsule)"
    ORAL_LIQUID: Final = "Oral liquid"
    TOPICAL: Final = "Topical (cream / ointment / gel)"
    OPHTHALMIC: Final = "Ophthalmic"
    NASAL: Final = "Nasal / Inhalation"
    BIOLOGIC: Final = "Biologic / Vaccine"
    API: Final = "API / Drug Substance"
    MEDICAL_GAS: Final = "Medical Gas"


#: §5.1 -- the five opening operations, at fixed sequence numbers 10 to 50.
ENVELOPE_UP: Final = (
    Operation("Raw Material Receipt", "Goods Receipt & Verification"),
    Operation("Quarantine", "Quarantine Storage"),
    Operation("Sampling", "Raw Material / API Sampling"),
    Operation("Dispensing", "Dispensing"),
    Operation("Dispensing", "Verification Weighing"),
)

#: §5.2 -- the process core, one entry per archetype, inserted between the
#: envelope's dispensing block and its inspection block.
CORES: Final[dict[str, tuple[Operation, ...]]] = {
    Archetype.POWDER_FILL: (
        Operation("Preparation", "Sterile Powder Blending / Sizing"),
        Operation("Filtration", "Sterile Powder Transfer / Bioburden Control"),
        Operation("Intermediate Holding", "Bulk Hold"),
        Operation("Transfer", "Bulk Transfer to Filling Suite"),
        Operation("Primary Container Preparation", "Vial Washing"),
        Operation("Primary Container Preparation", "Depyrogenation"),
        Operation("Primary Process Step", "Aseptic Powder Filling"),
        Operation("Closure", "Full Stoppering (single-stage)"),
        Operation("Closure", "Capping / Crimping"),
        Operation("Inspection/Testing", "Container Closure Integrity Testing (CCIT)"),
    ),
    Archetype.LYOPHILISE: (
        Operation("Preparation", "Compounding / Solution Preparation"),
        Operation("Filtration", "Prefiltration (Bioburden Reduction)"),
        Operation("Filtration", "Sterilizing Filtration"),
        Operation("Intermediate Holding", "Bulk Hold"),
        Operation("Transfer", "Bulk Transfer to Filling Suite"),
        Operation("Primary Container Preparation", "Vial Washing"),
        Operation("Primary Container Preparation", "Depyrogenation"),
        Operation("Primary Process Step", "Aseptic Liquid Filling"),
        Operation("Closure", "Partial Stoppering (Pre-Lyophilization)"),
        Operation("Primary Process Step", "Lyophilization"),
        Operation("Closure", "Full Stoppering (Post-Lyophilization)"),
        Operation("Closure", "Capping / Crimping"),
        Operation("Inspection/Testing", "Container Closure Integrity Testing (CCIT)"),
    ),
    Archetype.TERMINAL: (
        Operation("Preparation", "Compounding / Solution Preparation"),
        Operation("Filtration", "Prefiltration (Clarification)"),
        Operation("Intermediate Holding", "Bulk Hold"),
        Operation("Transfer", "Bulk Transfer to Filling Suite"),
        Operation("Primary Container Preparation", "Container Washing"),
        Operation("Primary Process Step", "Liquid Filling (non-aseptic, pre-sterilization)"),
        Operation("Closure", "Stoppering / Sealing"),
        Operation("Primary Process Step", "Terminal Sterilization (Autoclave)"),
        Operation("Inspection/Testing", "Container Closure Integrity Testing (CCIT)"),
    ),
    Archetype.ORAL_SOLID: (
        Operation("Preparation", "Granulation (Wet or Dry)"),
        Operation("Preparation", "Drying (Fluid Bed / Tray)"),
        Operation("Preparation", "Blending / Lubrication"),
        Operation("Primary Process Step", "Compression (tablet) or Encapsulation (capsule)"),
        Operation("Primary Process Step", "Film Coating (if applicable)"),
        Operation("Inspection/Testing", "Metal Detection"),
        Operation("Inspection/Testing", "De-dusting / Weight Sorting"),
    ),
    Archetype.ORAL_LIQUID: (
        Operation("Preparation", "Compounding / Mixing"),
        Operation("Preparation", "Homogenization"),
        Operation("Filtration", "Clarifying Filtration"),
        Operation("Intermediate Holding", "Bulk Hold"),
        Operation("Primary Process Step", "Liquid Filling"),
        Operation("Closure", "Capping / Induction Sealing"),
    ),
    Archetype.TOPICAL: (
        Operation("Preparation", "Compounding (Phase A / Phase B)"),
        Operation("Preparation", "Homogenization / Emulsification"),
        Operation("Preparation", "Cooling / Hold"),
        Operation("Primary Process Step", "Tube or Jar Filling"),
        Operation("Closure", "Sealing / Crimping"),
    ),
    Archetype.OPHTHALMIC: (
        Operation("Preparation", "Compounding / Solution Preparation"),
        Operation("Filtration", "Sterilizing Filtration"),
        Operation("Primary Container Preparation", "Container Washing / Depyrogenation"),
        Operation("Primary Process Step", "Aseptic Dropper-Bottle Filling"),
        Operation("Closure", "Capping"),
        Operation("Inspection/Testing", "Container Closure Integrity Testing (CCIT)"),
    ),
    Archetype.NASAL: (
        Operation("Preparation", "Compounding / Suspension Preparation"),
        Operation("Filtration", "Filtration (as applicable to formulation)"),
        Operation(
            "Primary Process Step", "Canister/Bottle Filling (clean or aseptic per formulation)"
        ),
        Operation("Closure", "Valve Crimping (MDI) or Actuator Assembly (nasal spray)"),
        Operation("Inspection/Testing", "Leak / Dose-Content Uniformity Testing"),
    ),
    Archetype.BIOLOGIC: (
        Operation("Preparation", "Cell Culture / Fermentation"),
        Operation("Preparation", "Harvest / Clarification"),
        Operation("Preparation", "Purification (Chromatography / Filtration Train)"),
        Operation("Preparation", "Formulation / Compounding"),
        Operation("Filtration", "Sterilizing Filtration"),
        Operation("Primary Process Step", "Aseptic Fill/Finish"),
        Operation("Closure", "Stoppering"),
        Operation("Inspection/Testing", "Container Closure Integrity Testing (CCIT)"),
    ),
    Archetype.API: (
        Operation("Preparation", "Reaction / Synthesis"),
        Operation("Preparation", "Workup / Extraction"),
        Operation("Preparation", "Crystallization"),
        Operation("Preparation", "Centrifugation / Filtration"),
        Operation("Primary Process Step", "Drying"),
        Operation("Primary Process Step", "Milling / Micronization"),
    ),
    Archetype.MEDICAL_GAS: (
        Operation("Preparation", "Gas Receipt / Generation"),
        Operation("Preparation", "Purification"),
        Operation("Primary Process Step", "Compression"),
        Operation("Primary Process Step", "Cylinder Filling"),
        Operation("Inspection/Testing", "Leak / Pressure Testing"),
    ),
}

#: §5.4 Rule 6 -- the quality check at envelope position N-40, chosen by the
#: same lookup as the core so the two cannot disagree about the archetype.
_QUALITY_CHECK: Final[dict[str, str]] = {
    Archetype.POWDER_FILL: "Quality/Defect Inspection (Container Closure Integrity Check)",
    Archetype.LYOPHILISE: "Quality/Defect Inspection (Container Closure Integrity Check)",
    Archetype.TERMINAL: "Quality/Defect Inspection (Container Closure Integrity Check)",
    Archetype.OPHTHALMIC: "Quality/Defect Inspection (Container Closure Integrity Check)",
    Archetype.BIOLOGIC: "Quality/Defect Inspection (Container Closure Integrity Check)",
    Archetype.ORAL_SOLID: "Quality/Defect Inspection (Metal Detection & Weight Sorting)",
    Archetype.ORAL_LIQUID: "Quality/Defect Inspection (Fill Volume Check)",
    Archetype.TOPICAL: "Quality/Defect Inspection (Fill Weight Check)",
    Archetype.NASAL: "Quality/Defect Inspection (Leak & Dose-Uniformity Testing)",
    Archetype.MEDICAL_GAS: "Quality/Defect Inspection (Leak & Pressure Testing)",
    Archetype.API: "Quality/Defect Inspection (Fill Weight Check)",
}

#: The archetype-appropriate primary pack, the closing block's other variable slot.
_PRIMARY_PACK: Final[dict[str, str]] = {
    Archetype.POWDER_FILL: "Primary Pack (Cartoning)",
    Archetype.LYOPHILISE: "Primary Pack (Cartoning)",
    Archetype.TERMINAL: "Primary Pack (Cartoning)",
    Archetype.BIOLOGIC: "Primary Pack (Cartoning)",
    Archetype.OPHTHALMIC: "Primary Pack (Cartoning)",
    Archetype.ORAL_SOLID: "Primary Pack (Blistering)",
    Archetype.ORAL_LIQUID: "Primary Pack (Bottling)",
    Archetype.TOPICAL: "Primary Pack (Tube-and-Carton)",
    Archetype.NASAL: "Primary Pack (Cartoning)",
    Archetype.MEDICAL_GAS: "Primary Pack (Cylinder Labelling & Palletising)",
    Archetype.API: "Primary Pack (Drumming)",
}

#: How far the closing block's last operation sits past the core's last, in
#: sequence numbers. Palletization is N; the block runs N-40 to N+30, so the
#: first closing operation lands one step after the core ends.
_STEP: Final = 10

#: The number of operations in the envelope, both halves. Stated so §5.3's
#: arithmetic is visible rather than a constant nobody can check.
ENVELOPE_OPS: Final = 13


def operations_for(archetype: str) -> tuple[Operation, ...]:
    """Every operation for an archetype, in sequence order.

    Envelope, then core, then the closing block with its two archetype-chosen
    slots filled. Sequence numbers are assigned by the caller (§6 step 2) since
    they are positional, not a property of the operation.
    """
    core = CORES[archetype]
    closing = (
        Operation("Inspection/Testing", _QUALITY_CHECK[archetype]),
        Operation("Primary Packaging", "Labeling"),
        Operation("Primary Packaging", _PRIMARY_PACK[archetype]),
        Operation("Secondary Packaging", "Case Packing"),
        Operation("Secondary Packaging", "Palletization"),
        Operation("Finished Goods Quarantine/Release/Storage", "Finished Goods Quarantine"),
        Operation("Finished Goods Quarantine/Release/Storage", "QC Release"),
        Operation(
            "Finished Goods Quarantine/Release/Storage", "Controlled Storage (Post-Release)"
        ),
    )
    return (*ENVELOPE_UP, *core, *closing)


def checksum(archetype: str) -> int:
    """§5.3 -- how many operations this archetype must produce.

    Derived from the tables above rather than transcribed beside them. §10(h)
    compares the generated count against this number, and a checksum copied by
    hand would eventually disagree with the list it is meant to police, which
    would make the gate assert that two typos match.
    """
    return ENVELOPE_OPS + len(CORES[archetype])


def sequence_numbers(count: int) -> tuple[int, ...]:
    """Contiguous sequence numbers for an operation list, 10 apart from 10."""
    return tuple(_STEP * (index + 1) for index in range(count))
