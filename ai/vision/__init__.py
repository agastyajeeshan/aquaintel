"""
AquaIntel — Phase 4D.5.2 Computer Vision Research Training Package
Strictly for experimental research prototype development on verified Phase 4D.5.1
prawn disease image manifests (RESEARCH_PROTOTYPE / NON_CLINICAL /
TARGET_SPECIES_UNVALIDATED / PRODUCTION_DEPLOYMENT_BLOCKED).
"""

from .config import (
    CANONICAL_CLASSES,
    CLASS_TO_IDX,
    DEFAULT_ARTIFACTS_ROOT,
    DEFAULT_DATASET_DIR,
    GOVERNANCE_CLASSIFICATIONS,
    IDX_TO_CLASS,
    Phase4D51ExpectedBaseline,
    TrainingConfig,
    select_compute_device,
)

__all__ = [
    "CANONICAL_CLASSES",
    "CLASS_TO_IDX",
    "IDX_TO_CLASS",
    "DEFAULT_ARTIFACTS_ROOT",
    "DEFAULT_DATASET_DIR",
    "GOVERNANCE_CLASSIFICATIONS",
    "Phase4D51ExpectedBaseline",
    "TrainingConfig",
    "select_compute_device",
]
