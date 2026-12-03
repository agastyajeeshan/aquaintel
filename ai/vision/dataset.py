"""
AquaIntel — Phase 4D.5.2 Verified Manifest Dataset Loader & Frozen Test Guard
Enforces SHA-256 dataset integrity, prevents unauthorized access to the frozen test
partition, blocks path traversal, and preserves full specimen/source provenance.
"""

from __future__ import annotations

import json
from pathlib import Path
from typing import Any, Callable, Dict, List, Optional, Sequence, Tuple

import pandas as pd
from PIL import Image, ImageOps
import torch
from torch.utils.data import Dataset

from ai.data_ops.image_loader import (
    DiseaseImageManifestLoader,
    compute_file_sha256,
    verify_checksums_file,
)
from .config import (
    CANONICAL_CLASSES,
    CLASS_TO_IDX,
    DEFAULT_DATASET_DIR,
    DEFAULT_INTERIM_ANNOTATION_DIR,
    Phase4D51ExpectedBaseline,
)


class FrozenTestPartitionViolationError(PermissionError):
    """Raised when Phase 4D.5.2 code attempts to load frozen test data for training/eval."""


def verify_phase4d51_dataset_integrity(
    dataset_dir: Optional[Path] = None,
    *,
    expected: Phase4D51ExpectedBaseline = Phase4D51ExpectedBaseline(),
    verify_checksums: bool = True,
) -> Dict[str, Any]:
    """
    Verifies that processed/v1 matches the immutable Phase 4D.5.1 contract:
    checksums.sha256 digest, 2,177 checksum entries, 2,148 genuine images across 1,326 groups,
    source counts (1,001 TigerShrimpBD / 1,147 ShrimpDiseaseImageBD), and exact frozen splits
    WITHOUT exposing frozen test images/labels for tuning or evaluation.
    """
    pdir = Path(dataset_dir or DEFAULT_DATASET_DIR).resolve()
    checksum_path = pdir / "checksums.sha256"
    if not checksum_path.exists():
        raise FileNotFoundError(f"Checksum inventory missing: {checksum_path}")

    checksum_file_sha = compute_file_sha256(checksum_path)
    if checksum_file_sha != expected.checksum_file_sha256:
        raise ValueError(
            f"Dataset immutability violation: checksums.sha256 digest {checksum_file_sha} "
            f"!= expected {expected.checksum_file_sha256}"
        )

    ck_result = None
    if verify_checksums:
        ck_result = verify_checksums_file(pdir, checksum_path, strict=True)
        if ck_result["checked"] != expected.expected_checksum_entries:
            raise ValueError(
                f"Expected {expected.expected_checksum_entries} checksum entries, verified {ck_result['checked']}"
            )

    loader = DiseaseImageManifestLoader(pdir, verify_integrity=False)
    master_df = loader.load_split("master", genuine_only=False, include_augmented=True, exclude_quarantined=False)
    genuine_df = master_df[master_df["is_genuine_canonical"] & (master_df["eligibility_status"] == "ELIGIBLE_GENUINE")]
    if len(genuine_df) != expected.expected_genuine_total:
        raise ValueError(f"Expected {expected.expected_genuine_total} genuine images, found {len(genuine_df)}")

    groups_total = int(genuine_df["group_id"].nunique())
    if groups_total != expected.expected_groups_total:
        raise ValueError(f"Expected {expected.expected_groups_total} groups, found {groups_total}")

    source_counts = {str(k): int(v) for k, v in genuine_df["source_dataset_id"].value_counts().items()}
    for ds_name, exp_cnt in expected.expected_source_counts:
        if source_counts.get(ds_name, 0) != exp_cnt:
            raise ValueError(f"Source count mismatch for {ds_name}: got {source_counts.get(ds_name)}, expected {exp_cnt}")

    split_counts: Dict[str, Dict[str, int]] = {}
    for split_name, exp_cls_counts in expected.expected_splits:
        sdf = pd.read_csv(pdir / "splits" / f"{split_name}.csv")
        obs = {str(k): int(v) for k, v in sdf["canonical_label"].value_counts().items()}
        split_counts[split_name] = obs
        for cls_name, exp_n in exp_cls_counts.items():
            if obs.get(cls_name, 0) != exp_n:
                raise ValueError(f"Frozen partition '{split_name}' mismatch for {cls_name}: {obs.get(cls_name)} != {exp_n}")

    return {
        "verified": True,
        "dataset_version_id": expected.dataset_version_id,
        "dataset_dir": str(pdir),
        "checksums_sha256_digest": checksum_file_sha,
        "checksum_entries_checked": ck_result["checked"] if ck_result else expected.expected_checksum_entries,
        "genuine_total": int(len(genuine_df)),
        "groups_total": groups_total,
        "source_counts": source_counts,
        "split_counts": split_counts,
        "verified_vannamei_count": int((genuine_df["species_normalized"] == "LITOPENAEUS_VANNAMEI").sum()),
        "lab_confirmed_count": int(genuine_df["lab_confirmed"].sum()),
    }


def load_partition_manifest(
    split: str,
    *,
    dataset_dir: Optional[Path] = None,
    verify_integrity: bool = False,
    verify_image_files: bool = False,
    allow_frozen_test_eval: bool = False,
    compatible_classes: Optional[Sequence[str]] = None,
    source_datasets: Optional[Sequence[str]] = None,
) -> pd.DataFrame:
    """
    Loads train or validation manifests cleanly via Phase 4D.5.1 DiseaseImageManifestLoader.
    Strictly blocks frozen test partition loading during Phase 4D.5.2 research training.
    """
    norm = split.strip().lower()
    if norm == "test" and not allow_frozen_test_eval:
        raise FrozenTestPartitionViolationError(
            "Phase 4D.5.2 Governance Guard: Access to frozen 'test.csv' is prohibited during training, "
            "hyperparameter search, calibration, and benchmarking (reserved for Phase 4D.5.3)."
        )

    pdir = Path(dataset_dir or DEFAULT_DATASET_DIR).resolve()
    loader = DiseaseImageManifestLoader(pdir, verify_integrity=verify_integrity)
    df = loader.load_split(
        norm,
        genuine_only=True,
        include_augmented=False,
        exclude_quarantined=True,
        source_datasets=source_datasets,
        verify_image_files=verify_image_files,
    )
    if compatible_classes is not None:
        allowed = set(compatible_classes)
        df = df[df["canonical_label"].isin(allowed)].reset_index(drop=True)
    return df


def _resolve_safe_image_path(dataset_dir: Path, relpath: str) -> Path:
    root = dataset_dir.resolve()
    candidate = (root / relpath).resolve()
    candidate.relative_to(root)
    if not candidate.exists() or not candidate.is_file():
        raise FileNotFoundError(f"Image file missing at {candidate}")
    return candidate


class PrawnDiseaseDataset(Dataset):
    """
    PyTorch Dataset backed by Phase 4D.5.1 manifest DataFrame with deterministic
    path validation, optional in-memory predecoded RGB caching (at bounded max dim
    for fast multi-epoch iteration without altering pixels silently), and optional
    ROI/background preprocessing hook.
    """

    def __init__(
        self,
        df: pd.DataFrame,
        dataset_dir: Path,
        *,
        transform: Optional[Callable[[Image.Image, Dict[str, Any]], torch.Tensor]] = None,
        plain_transform: Optional[Callable[[Image.Image], torch.Tensor]] = None,
        target_task: str = "disease_5class",
        class_names: Optional[Sequence[str]] = None,
        roi_extractor: Optional[Callable[[Image.Image, Dict[str, Any]], Image.Image]] = None,
        cache_max_dim: Optional[int] = 384,
        verify_sha_on_load: bool = False,
        shared_pil_cache: Optional[Dict[str, Image.Image]] = None,
    ) -> None:
        self.df = df.reset_index(drop=True)
        self.dataset_dir = Path(dataset_dir).resolve()
        self.transform = transform
        self.plain_transform = plain_transform
        self.target_task = target_task
        self.class_names = list(class_names or CANONICAL_CLASSES)
        self.class_to_idx = {c: i for i, c in enumerate(self.class_names)}
        self.roi_extractor = roi_extractor
        self.cache_max_dim = cache_max_dim
        self.verify_sha_on_load = verify_sha_on_load
        self._cache: Dict[int, Image.Image] = {}
        self.shared_pil_cache = shared_pil_cache

        self.paths: List[Path] = []
        self.labels: List[int] = []
        self.records: List[Dict[str, Any]] = []
        for idx in range(len(self.df)):
            row = self.df.iloc[idx].to_dict()
            p = _resolve_safe_image_path(self.dataset_dir, str(row["canonical_relpath"]))
            self.paths.append(p)
            if self.target_task == "source_2class":
                lbl_val = 0 if str(row["source_dataset_id"]) == "TigerShrimpBD_v1" else 1
            else:
                lbl_val = self.class_to_idx[str(row["canonical_label"])]
            self.labels.append(lbl_val)
            self.records.append(row)

    def __len__(self) -> int:
        return len(self.df)

    def _load_pil(self, idx: int) -> Image.Image:
        if idx in self._cache:
            return self._cache[idx].copy()
        sid = str(self.records[idx]["sample_id"])
        if self.shared_pil_cache is not None and sid in self.shared_pil_cache:
            return self.shared_pil_cache[sid].copy()
        path = self.paths[idx]
        if self.verify_sha_on_load:
            expected_sha = str(self.records[idx]["file_sha256"])
            actual_sha = compute_file_sha256(path)
            if actual_sha != expected_sha:
                raise ValueError(f"Checksum mismatch loading {path}: expected {expected_sha}, got {actual_sha}")
        with Image.open(path) as img:
            rgb = ImageOps.exif_transpose(img).convert("RGB")
            if self.cache_max_dim is not None and max(rgb.size) > self.cache_max_dim:
                w, h = rgb.size
                scale = float(self.cache_max_dim) / float(max(w, h))
                rgb = rgb.resize((max(1, int(round(w * scale))), max(1, int(round(h * scale)))), Image.Resampling.BILINEAR)
        if self.shared_pil_cache is not None:
            self.shared_pil_cache[sid] = rgb.copy()
        elif self.cache_max_dim is not None:
            self._cache[idx] = rgb.copy()
        return rgb

    def __getitem__(self, idx: int) -> Tuple[torch.Tensor, int, str]:
        img = self._load_pil(idx)
        rec = self.records[idx]
        if self.roi_extractor is not None:
            img = self.roi_extractor(img, rec)
        if self.transform is not None:
            tensor = self.transform(img, rec)
        elif self.plain_transform is not None:
            tensor = self.plain_transform(img)
        else:
            raise ValueError("Either transform or plain_transform must be provided")
        return tensor, self.labels[idx], str(rec["sample_id"])
