"""
AquaIntel — Prawn Disease Image Manifest Loader & Integrity Validator (Phase 4D.5.1)
Provides reusable, leakage-aware, checksum-verified dataset loading and filtering
for downstream Phase 4D.5.2 computer vision training without silently mixing
augmented derivatives, quarantined samples, or unverified species domains.
"""

from __future__ import annotations

import hashlib
import json
from pathlib import Path
from typing import Any, Dict, Iterable, List, Optional, Sequence, Tuple

import pandas as pd


REPO_ROOT = Path(__file__).resolve().parent.parent.parent
DEFAULT_PROCESSED_DIR = REPO_ROOT / "ai" / "data" / "disease_images" / "processed" / "v1"

CONDITION_COLUMNS = [
    "cond_healthy",
    "cond_wssv",
    "cond_black_gill",
    "cond_yellow_head_disease",
]

EVAL_FORBIDDEN_AUG_STATES = {"AUGMENTED"}
EVAL_FORBIDDEN_ELIGIBILITY = {
    "QUARANTINED_CORRUPT",
    "QUARANTINED_LABEL_CONFLICT",
    "QUARANTINED_LOW_QUALITY",
    "QUARANTINED_NON_IMAGE",
    "DUPLICATE_EXCLUDED",
    "ANNOTATED_DERIVATIVE_EXCLUDED",
    "ELIGIBLE_TRAIN_AUGMENTED_ONLY",
}


def compute_file_sha256(path: Path) -> str:
    """Computes SHA-256 hex digest of a file in streaming chunks."""
    digest = hashlib.sha256()
    with open(path, "rb") as handle:
        for chunk in iter(lambda: handle.read(65536), b""):
            digest.update(chunk)
    return digest.hexdigest()


def verify_checksums_file(
    base_dir: Path,
    checksum_file: Optional[Path] = None,
    *,
    strict: bool = True,
) -> Dict[str, Any]:
    """
    Verifies recorded SHA-256 digests in checksums.sha256 against files under base_dir.
    Returns verification details and raises ValueError on mismatch when strict=True.
    """
    manifest_path = checksum_file or (base_dir / "checksums.sha256")
    if not manifest_path.exists():
        msg = f"Checksum manifest not found: {manifest_path}"
        if strict:
            raise ValueError(msg)
        return {"verified": False, "checked": 0, "mismatches": [msg], "missing": [str(manifest_path)]}

    checked = 0
    mismatches: List[str] = []
    missing: List[str] = []
    resolved_base = base_dir.resolve()

    for raw_line in manifest_path.read_text(encoding="utf-8").splitlines():
        line = raw_line.strip()
        if not line or line.startswith("#"):
            continue
        parts = line.split(None, 1)
        if len(parts) != 2:
            mismatches.append(f"Malformed checksum line: {line}")
            continue
        expected_hash, rel_path = parts[0].strip(), parts[1].strip()
        target = (resolved_base / rel_path).resolve()
        try:
            target.relative_to(resolved_base)
        except ValueError:
            mismatches.append(f"Path traversal blocked in checksum file: {rel_path}")
            continue

        if not target.exists():
            missing.append(rel_path)
            continue

        actual_hash = compute_file_sha256(target)
        checked += 1
        if actual_hash != expected_hash:
            mismatches.append(f"{rel_path}: expected {expected_hash}, got {actual_hash}")

    ok = len(mismatches) == 0 and len(missing) == 0 and checked > 0
    if strict and not ok:
        raise ValueError(
            f"Checksum verification failed for {base_dir}: missing={missing[:5]}, mismatches={mismatches[:5]}"
        )
    return {
        "verified": ok,
        "checked": checked,
        "missing": missing,
        "mismatches": mismatches,
    }


def audit_split_leakage(
    train_df: pd.DataFrame,
    val_df: pd.DataFrame,
    test_df: pd.DataFrame,
) -> Dict[str, Any]:
    """
    Independently verifies zero group, file hash, or pixel hash overlap across splits
    and ensures no augmented, derivative, or quarantined rows exist in validation/test.
    """
    splits = {"train": train_df, "validation": val_df, "test": test_df}
    group_sets = {name: set(df["group_id"].astype(str)) if len(df) else set() for name, df in splits.items()}
    file_hash_sets = {name: set(df["file_sha256"].astype(str)) if len(df) else set() for name, df in splits.items()}
    pixel_hash_sets = {name: set(df["pixel_sha256"].astype(str)) if len(df) else set() for name, df in splits.items()}

    def _pair_overlaps(sets_map: Dict[str, set]) -> Dict[str, int]:
        return {
            "train_validation": len(sets_map["train"] & sets_map["validation"]),
            "train_test": len(sets_map["train"] & sets_map["test"]),
            "validation_test": len(sets_map["validation"] & sets_map["test"]),
        }

    group_overlaps = _pair_overlaps(group_sets)
    file_overlaps = _pair_overlaps(file_hash_sets)
    pixel_overlaps = _pair_overlaps(pixel_hash_sets)

    eval_violations: Dict[str, Dict[str, int]] = {}
    for eval_name in ("validation", "test"):
        df = splits[eval_name]
        if len(df) == 0:
            eval_violations[eval_name] = {"augmented_rows": 0, "ineligible_rows": 0, "duplicate_rows": 0}
            continue
        aug_cnt = int(df["augmentation_status"].astype(str).isin(EVAL_FORBIDDEN_AUG_STATES).sum())
        elig_cnt = int(df["eligibility_status"].astype(str).isin(EVAL_FORBIDDEN_ELIGIBILITY).sum())
        dup_cnt = int((~df["is_genuine_canonical"].astype(bool)).sum())
        eval_violations[eval_name] = {
            "augmented_rows": aug_cnt,
            "ineligible_rows": elig_cnt,
            "duplicate_rows": dup_cnt,
        }

    zero_overlap = (
        all(v == 0 for v in group_overlaps.values())
        and all(v == 0 for v in file_overlaps.values())
        and all(v == 0 for v in pixel_overlaps.values())
    )
    clean_eval = all(sum(v.values()) == 0 for v in eval_violations.values())

    return {
        "leakage_free": bool(zero_overlap and clean_eval),
        "zero_cross_split_overlap": bool(zero_overlap),
        "clean_evaluation_splits": bool(clean_eval),
        "group_overlaps": group_overlaps,
        "file_sha256_overlaps": file_overlaps,
        "pixel_sha256_overlaps": pixel_overlaps,
        "evaluation_split_violations": eval_violations,
        "split_sizes": {k: int(len(v)) for k, v in splits.items()},
    }


def _to_bool_series(series: pd.Series) -> pd.Series:
    if series.dtype == bool:
        return series
    return series.astype(str).str.strip().str.lower().isin({"true", "1", "yes"})


class DiseaseImageManifestLoader:
    """
    Reusable dataset manifest loader enforcing integrity verification, provenance
    isolation, species filtering, and evaluation leakage safeguards.
    """

    def __init__(
        self,
        dataset_dir: Optional[Path] = None,
        *,
        verify_integrity: bool = True,
    ) -> None:
        self.dataset_dir = Path(dataset_dir or DEFAULT_PROCESSED_DIR).resolve()
        self.manifest_path = self.dataset_dir / "master_manifest.csv"
        self.splits_dir = self.dataset_dir / "splits"
        self.reports_dir = self.dataset_dir / "reports"
        if not self.manifest_path.exists():
            raise FileNotFoundError(f"Master manifest not found: {self.manifest_path}")

        self.checksum_verification: Optional[Dict[str, Any]] = None
        if verify_integrity:
            self.checksum_verification = verify_checksums_file(self.dataset_dir, strict=True)

    def _normalize_types(self, df: pd.DataFrame) -> pd.DataFrame:
        out = df.copy()
        for col in ("is_genuine_canonical", "is_multilabel", "lab_confirmed", *CONDITION_COLUMNS):
            if col in out.columns:
                out[col] = _to_bool_series(out[col])
        return out

    def load_split(
        self,
        split: str = "train",
        *,
        genuine_only: bool = True,
        include_augmented: bool = False,
        exclude_quarantined: bool = True,
        target_species: Optional[Sequence[str]] = None,
        source_datasets: Optional[Sequence[str]] = None,
        exclude_multilabel_cooccurrence: bool = False,
        verify_image_files: bool = False,
    ) -> pd.DataFrame:
        """
        Loads a manifest or split DataFrame with strict safety and provenance filters.
        """
        normalized_split = split.strip().lower()
        if include_augmented and normalized_split in {"validation", "val", "test"}:
            raise ValueError(f"Leakage guard: include_augmented=True is forbidden for split '{normalized_split}'.")

        if normalized_split == "master":
            df = pd.read_csv(self.manifest_path)
        else:
            split_file = self.splits_dir / ("validation.csv" if normalized_split == "val" else f"{normalized_split}.csv")
            if not split_file.exists():
                raise FileNotFoundError(f"Split file not found: {split_file}")
            df = pd.read_csv(split_file)

        df = self._normalize_types(df)

        if exclude_quarantined:
            df = df[~df["eligibility_status"].astype(str).str.startswith("QUARANTINED_")]

        if genuine_only:
            if include_augmented and normalized_split in {"train", "master"}:
                df = df[df["eligibility_status"].isin({"ELIGIBLE_GENUINE", "ELIGIBLE_TRAIN_AUGMENTED_ONLY"})]
            else:
                df = df[df["is_genuine_canonical"] & (df["eligibility_status"] == "ELIGIBLE_GENUINE")]
        elif not include_augmented:
            df = df[df["augmentation_status"] != "AUGMENTED"]

        if target_species is not None:
            allowed = {s.upper() for s in target_species}
            df = df[df["species_normalized"].astype(str).str.upper().isin(allowed)]

        if source_datasets is not None:
            allowed_ds = set(source_datasets)
            df = df[df["source_dataset_id"].astype(str).isin(allowed_ds)]

        if exclude_multilabel_cooccurrence:
            df = df[~df["is_multilabel"]]

        df = df.reset_index(drop=True)

        if verify_image_files:
            for row in df.itertuples(index=False):
                img_path = self.dataset_dir / str(row.canonical_relpath)
                if not img_path.exists():
                    raise FileNotFoundError(f"Manifest references missing image file: {img_path}")
                actual_sha = compute_file_sha256(img_path)
                if actual_sha != str(row.file_sha256):
                    raise ValueError(
                        f"Image SHA-256 mismatch for {row.sample_id} ({row.canonical_relpath}): "
                        f"expected {row.file_sha256}, got {actual_sha}"
                    )

        return df

    def load_splits_and_audit(self) -> Tuple[pd.DataFrame, pd.DataFrame, pd.DataFrame, Dict[str, Any]]:
        """Loads train/validation/test splits with genuine-only safeguards and runs leakage audit."""
        train_df = self.load_split("train", genuine_only=True, include_augmented=False)
        val_df = self.load_split("validation", genuine_only=True, include_augmented=False)
        test_df = self.load_split("test", genuine_only=True, include_augmented=False)
        audit = audit_split_leakage(train_df, val_df, test_df)
        if not audit["leakage_free"]:
            raise ValueError(f"Split leakage audit failed: {json.dumps(audit)}")
        return train_df, val_df, test_df, audit

    def summary(self) -> Dict[str, Any]:
        """Returns summary metrics for the loaded dataset directory."""
        master_df = self.load_split("master", genuine_only=False, include_augmented=True, exclude_quarantined=False)
        genuine_df = master_df[master_df["is_genuine_canonical"] & (master_df["eligibility_status"] == "ELIGIBLE_GENUINE")]
        return {
            "dataset_dir": str(self.dataset_dir),
            "total_manifest_records": int(len(master_df)),
            "eligible_genuine_records": int(len(genuine_df)),
            "eligibility_breakdown": {str(k): int(v) for k, v in master_df["eligibility_status"].value_counts().items()},
            "genuine_class_counts": {str(k): int(v) for k, v in genuine_df["canonical_label"].value_counts().items()},
            "genuine_species_counts": {str(k): int(v) for k, v in genuine_df["species_normalized"].value_counts().items()},
            "checksum_verification": self.checksum_verification,
        }
