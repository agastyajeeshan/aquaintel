"""
AquaIntel — Phase 4D.5.2 Experiment Configuration, Device Discovery & Governance Constants
"""

from __future__ import annotations

import json
import os
import platform
import random
from dataclasses import asdict, dataclass, field
from pathlib import Path
from typing import Any, Dict, List, Optional, Tuple

import numpy as np
import torch


REPO_ROOT = Path(__file__).resolve().parent.parent.parent
DEFAULT_DATASET_DIR = REPO_ROOT / "ai" / "data" / "disease_images" / "processed" / "v1"
DEFAULT_INTERIM_ANNOTATION_DIR = (
    REPO_ROOT
    / "ai"
    / "data"
    / "disease_images"
    / "interim"
    / "extracted_shrimpdiseaseimagebd"
    / "_nested_Annotated_Diseased_Shrimp_Images"
    / "Annotated Diseased Shrimp Images"
)
DEFAULT_ARTIFACTS_ROOT = REPO_ROOT / "ai" / "artifacts" / "vision" / "phase4d5_2"
DEFAULT_PRETRAINED_CACHE = DEFAULT_ARTIFACTS_ROOT / "pretrained_cache"

CANONICAL_CLASSES: List[str] = [
    "HEALTHY",
    "WSSV",
    "BLACK_GILL",
    "YELLOW_HEAD_DISEASE",
    "BLACK_GILL_AND_WSSV",
]
CLASS_TO_IDX: Dict[str, int] = {cls_name: idx for idx, cls_name in enumerate(CANONICAL_CLASSES)}
IDX_TO_CLASS: Dict[int, str] = {idx: cls_name for idx, cls_name in enumerate(CANONICAL_CLASSES)}

GOVERNANCE_CLASSIFICATIONS: List[str] = [
    "RESEARCH_PROTOTYPE",
    "NON_CLINICAL",
    "TARGET_SPECIES_UNVALIDATED",
    "PRODUCTION_DEPLOYMENT_BLOCKED",
]

RESEARCH_DISCLAIMER = (
    "EXPERIMENTAL RESEARCH PROTOTYPE ONLY (NON_CLINICAL / TARGET_SPECIES_UNVALIDATED / "
    "PRODUCTION_DEPLOYMENT_BLOCKED). Trained on Bangladesh Penaeus monodon and UNKNOWN_SPECIES "
    "visual-only datasets with 0 verified Litopenaeus vannamei and 0 PCR-confirmed images. "
    "Must NOT be used for pathogen diagnosis, veterinary treatment, or actuator automation."
)


@dataclass(frozen=True)
class Phase4D51ExpectedBaseline:
    dataset_version_id: str = "dsimg_v1_4e23027060c2"
    checksum_file_sha256: str = "4e23027060c29e09ff3cf4ddf02d5bec7231915cbba97c38bbd435325686b5ab"
    expected_checksum_entries: int = 2177
    expected_genuine_total: int = 2148
    expected_groups_total: int = 1326
    expected_source_counts: Tuple[Tuple[str, int], ...] = (
        ("TigerShrimpBD_v1", 1001),
        ("ShrimpDiseaseImageBD_v3", 1147),
    )
    expected_splits: Tuple[Tuple[str, Dict[str, int]], ...] = (
        ("train", {"HEALTHY": 577, "WSSV": 572, "BLACK_GILL": 163, "YELLOW_HEAD_DISEASE": 34, "BLACK_GILL_AND_WSSV": 152}),
        ("validation", {"HEALTHY": 124, "WSSV": 123, "BLACK_GILL": 37, "YELLOW_HEAD_DISEASE": 8, "BLACK_GILL_AND_WSSV": 33}),
        ("test", {"HEALTHY": 124, "WSSV": 122, "BLACK_GILL": 36, "YELLOW_HEAD_DISEASE": 8, "BLACK_GILL_AND_WSSV": 35}),
    )


def select_compute_device(prefer_mps: bool = True) -> Dict[str, Any]:
    """
    Selects optimal verified device (`mps` when operational on Apple Silicon, `cuda` if present,
    otherwise documented `cpu` fallback) and records OS/hardware diagnostics.
    """
    mps_built = bool(torch.backends.mps.is_built())
    mps_avail = bool(torch.backends.mps.is_available()) if mps_built else False
    cuda_avail = bool(torch.cuda.is_available())

    device_str = "cpu"
    fallback_reason: Optional[str] = None
    if cuda_avail:
        device_str = "cuda"
    elif prefer_mps and mps_avail:
        try:
            probe = torch.randn(2, 2, device="mps")
            _ = (probe @ probe.T).cpu()
            device_str = "mps"
        except Exception as exc:
            device_str = "cpu"
            fallback_reason = f"MPS probe failed ({type(exc).__name__}: {exc}); using CPU fallback."
    elif prefer_mps and mps_built and not mps_avail:
        fallback_reason = (
            "torch.backends.mps.is_built() is True, but is_available() returned False "
            "(likely macOS sandbox GPU/IOAccelerator restriction); using safe CPU execution."
        )

    return {
        "device": device_str,
        "mps_built": mps_built,
        "mps_available": mps_avail,
        "cuda_available": cuda_avail,
        "fallback_reason": fallback_reason,
        "os": platform.platform(),
        "machine": platform.machine(),
        "processor": platform.processor() or platform.machine(),
        "cpu_count": os.cpu_count(),
        "torch_version": torch.__version__,
    }


def set_deterministic_seed(seed: int) -> None:
    """Applies deterministic seeding across Python, NumPy, and PyTorch."""
    random.seed(seed)
    np.random.seed(seed)
    torch.manual_seed(seed)
    if torch.cuda.is_available():
        torch.cuda.manual_seed_all(seed)


@dataclass
class TrainingConfig:
    experiment_id: str
    architecture: str = "mobilenet_v3_small"
    input_size: int = 224
    batch_size: int = 32
    num_workers: int = 0
    stage1_epochs: int = 4
    stage2_epochs: int = 12
    stage3_epochs: int = 0
    stage1_lr: float = 1e-3
    stage2_lr: float = 1.5e-4
    stage3_lr: float = 5e-5
    weight_decay: float = 1e-4
    dropout: float = 0.25
    early_stopping_patience: int = 5
    max_wall_clock_seconds: float = 900.0
    loss_type: str = "cross_entropy"  # "cross_entropy" | "weighted_ce" | "focal"
    sampler_type: str = "standard"    # "standard" | "class_balanced" | "group_balanced"
    roi_mode: str = "full_image"      # "full_image" | "deployable_roi" | "oracle_union_roi" | "bg_only_border"
    augmentation_mode: str = "conservative"  # "none" | "conservative" | "bg_robust"
    pretrained: bool = True
    seed: int = 42
    target_task: str = "disease_5class"  # "disease_5class" | "source_2class"
    description: str = ""
    extra: Dict[str, Any] = field(default_factory=dict)

    @property
    def max_total_epochs(self) -> int:
        return int(self.stage1_epochs + self.stage2_epochs + self.stage3_epochs)

    def to_dict(self) -> Dict[str, Any]:
        return asdict(self)

    def to_yaml_text(self) -> str:
        lines = [
            f"experiment_id: {self.experiment_id}",
            f"architecture: {self.architecture}",
            f"input_size: {self.input_size}",
            f"batch_size: {self.batch_size}",
            f"num_workers: {self.num_workers}",
            f"stage1_epochs: {self.stage1_epochs}",
            f"stage2_epochs: {self.stage2_epochs}",
            f"stage3_epochs: {self.stage3_epochs}",
            f"stage1_lr: {self.stage1_lr}",
            f"stage2_lr: {self.stage2_lr}",
            f"stage3_lr: {self.stage3_lr}",
            f"weight_decay: {self.weight_decay}",
            f"dropout: {self.dropout}",
            f"early_stopping_patience: {self.early_stopping_patience}",
            f"max_wall_clock_seconds: {self.max_wall_clock_seconds}",
            f"loss_type: {self.loss_type}",
            f"sampler_type: {self.sampler_type}",
            f"roi_mode: {self.roi_mode}",
            f"augmentation_mode: {self.augmentation_mode}",
            f"pretrained: {str(self.pretrained).lower()}",
            f"seed: {self.seed}",
            f"target_task: {self.target_task}",
            f"governance_classifications: {json.dumps(GOVERNANCE_CLASSIFICATIONS)}",
            "",
        ]
        return "\n".join(lines)
