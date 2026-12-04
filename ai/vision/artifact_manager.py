"""
AquaIntel — Phase 4D.5.2 Immutable Vision Artifact Publisher & Research Inference Loader
Stores weights atomically via safetensors + full SHA-256 verification, refusing overwrite
of existing immutable versions and enforcing RESEARCH_PROTOTYPE / NON_CLINICAL disclaimers.
"""

from __future__ import annotations

import hashlib
import json
import os
import platform
import uuid
from datetime import datetime, timezone
from pathlib import Path
from typing import Any, Dict, Optional, Tuple

import numpy as np
from PIL import Image, ImageOps
from safetensors.torch import load_file as safetensors_load_file
from safetensors.torch import save_file as safetensors_save_file
import torch

from ai.data_ops.image_loader import compute_file_sha256, verify_checksums_file
from .architectures import build_classifier
from .config import (
    CANONICAL_CLASSES,
    DEFAULT_ARTIFACTS_ROOT,
    GOVERNANCE_CLASSIFICATIONS,
    RESEARCH_DISCLAIMER,
)
from .transforms import build_eval_transform
from .uncertainty import check_image_quality_for_inference, classify_prediction_uncertainty


class VisionArtifactIntegrityError(RuntimeError):
    """Raised when vision artifact checksum verification or schema checks fail."""


def publish_immutable_vision_artifact(
    *,
    artifact_dir: Path,
    model: torch.nn.Module,
    model_id: str,
    model_version: str,
    architecture: str,
    training_config: Dict[str, Any],
    preprocessing_config: Dict[str, Any],
    dataset_integrity: Dict[str, Any],
    validation_metrics: Dict[str, Any],
    dependency_versions: Dict[str, str],
    pretrained_provenance: Dict[str, Any],
    force_new_version_error: bool = True,
) -> Dict[str, Any]:
    """
    Atomically serializes model.safetensors + configs + SHA-256 manifest to artifact_dir.
    Refuses to overwrite an already-published immutable version directory.
    """
    out_dir = Path(artifact_dir).resolve()
    weights_path = out_dir / "model.safetensors"
    if force_new_version_error and weights_path.exists():
        raise VisionArtifactIntegrityError(
            f"Immutability violation: Immutable artifact already exists at '{weights_path}'."
        )
    out_dir.mkdir(parents=True, exist_ok=True)

    # Atomic safetensors write (tensors only; zero pickle execution!)
    state = {k: v.detach().cpu().contiguous() for k, v in model.state_dict().items()}
    tmp_weights = out_dir / f".tmp_{uuid.uuid4().hex}.safetensors"
    try:
        safetensors_save_file(state, str(tmp_weights))
        os.replace(tmp_weights, weights_path)
    except Exception:
        if tmp_weights.exists():
            tmp_weights.unlink(missing_ok=True)
        raise

    weights_sha256 = compute_file_sha256(weights_path)
    total_params = int(sum(p.numel() for p in model.parameters()))
    trainable_params = int(sum(p.numel() for p in model.parameters() if p.requires_grad))

    model_cfg = {
        "model_id": model_id,
        "model_version": model_version,
        "architecture": architecture,
        "num_classes": len(CANONICAL_CLASSES),
        "weights_format": "safetensors",
        "weights_filename": "model.safetensors",
        "weights_sha256": weights_sha256,
        "weights_size_bytes": int(weights_path.stat().st_size),
        "total_params": total_params,
        "trainable_params_at_save": trainable_params,
        "pretrained_provenance": pretrained_provenance,
    }
    cls_map = {str(i): c for i, c in enumerate(CANONICAL_CLASSES)}
    gov_status = {
        "model_id": model_id,
        "model_version": model_version,
        "lifecycle_status": "EXPERIMENTAL",
        "deployment_status": "OFFLINE",
        "can_deploy_production": False,
        "governance_classifications": GOVERNANCE_CLASSIFICATIONS,
        "verified_vannamei_count": 0,
        "lab_confirmed_count": 0,
        "disclaimer": RESEARCH_DISCLAIMER,
    }

    (out_dir / "model_config.json").write_text(json.dumps(model_cfg, indent=2), encoding="utf-8")
    (out_dir / "preprocessing_config.json").write_text(json.dumps(preprocessing_config, indent=2), encoding="utf-8")
    (out_dir / "class_mapping.json").write_text(json.dumps(cls_map, indent=2), encoding="utf-8")
    (out_dir / "validation_metrics.json").write_text(json.dumps(validation_metrics, indent=2), encoding="utf-8")
    (out_dir / "environment_manifest.json").write_text(
        json.dumps({"os": platform.platform(), "python": platform.python_version(), "dependencies": dependency_versions}, indent=2),
        encoding="utf-8",
    )
    (out_dir / "governance_status.json").write_text(json.dumps(gov_status, indent=2), encoding="utf-8")
    (out_dir / "dataset_integrity_report.json").write_text(json.dumps(dataset_integrity, indent=2), encoding="utf-8")

    # Write per-artifact manifest + SHA-256 manifest
    manifest_obj = {
        "model_id": model_id,
        "model_version": model_version,
        "architecture": architecture,
        "dataset_version_id": dataset_integrity.get("dataset_version_id"),
        "dataset_checksum": dataset_integrity.get("checksums_sha256_digest"),
        "weights_sha256": weights_sha256,
        "created_at_utc": datetime.now(timezone.utc).isoformat(),
        "governance": gov_status,
        "training_config": training_config,
    }
    (out_dir / "artifact_manifest.json").write_text(json.dumps(manifest_obj, indent=2), encoding="utf-8")

    ck_lines = []
    for fpath in sorted(out_dir.rglob("*")):
        if fpath.is_file() and fpath.name != "checksums.sha256":
            rel = fpath.relative_to(out_dir).as_posix()
            ck_lines.append(f"{compute_file_sha256(fpath)}  {rel}")
    ck_path = out_dir / "checksums.sha256"
    ck_path.write_text("\n".join(ck_lines) + "\n", encoding="utf-8")

    return {
        "artifact_dir": str(out_dir),
        "weights_path": str(weights_path),
        "weights_sha256": weights_sha256,
        "checksums_sha256": compute_file_sha256(ck_path),
        "weights_size_bytes": int(weights_path.stat().st_size),
    }


class VisionResearchInferenceLoader:
    """
    Read-only, checksum-verified research inference loader.
    Never creates production endpoints or enables actuator control.
    """

    def __init__(self, artifact_dir: Path, *, verify_integrity: bool = True, device: str = "cpu") -> None:
        self.artifact_dir = Path(artifact_dir).resolve()
        if not self.artifact_dir.exists():
            raise FileNotFoundError(f"Artifact directory not found: {self.artifact_dir}")

        if verify_integrity:
            try:
                verify_checksums_file(self.artifact_dir, strict=True)
            except ValueError as exc:
                raise VisionArtifactIntegrityError(str(exc)) from exc

        self.model_config = json.loads((self.artifact_dir / "model_config.json").read_text(encoding="utf-8"))
        self.prep_config = json.loads((self.artifact_dir / "preprocessing_config.json").read_text(encoding="utf-8"))
        self.class_mapping = json.loads((self.artifact_dir / "class_mapping.json").read_text(encoding="utf-8"))
        self.gov_status = json.loads((self.artifact_dir / "governance_status.json").read_text(encoding="utf-8"))
        self.dataset_info = json.loads((self.artifact_dir / "dataset_integrity_report.json").read_text(encoding="utf-8"))

        weights_path = self.artifact_dir / str(self.model_config["weights_filename"])
        actual_sha = compute_file_sha256(weights_path)
        expected_sha = str(self.model_config["weights_sha256"])
        if actual_sha != expected_sha:
            raise VisionArtifactIntegrityError(
                f"Weight SHA-256 mismatch: expected {expected_sha}, got {actual_sha}"
            )

        self.device = torch.device(device)
        architecture = self.model_config["architecture"]
        if architecture == "resnet18":
            # Bind verified checkpoint tensors directly without allocating a second set.
            with torch.device("meta"):
                self.model, _ = build_classifier(
                    architecture, num_classes=int(self.model_config["num_classes"]), pretrained=False,
                )
        else:
            self.model, _ = build_classifier(
                architecture, num_classes=int(self.model_config["num_classes"]), pretrained=False,
            )
        state = safetensors_load_file(str(weights_path), device="cpu")
        self.model.load_state_dict(state, strict=True, assign=architecture == "resnet18")
        self.model.to(self.device)
        self.model.eval()
        self.model.requires_grad_(False)
        self.eval_transform = build_eval_transform(target_size=int(self.prep_config["target_size"]))

    def predict_image(
        self,
        image_or_path: Any,
        *,
        confidence_threshold: float = 0.60,
        roi_crop: bool = False,
    ) -> Dict[str, Any]:
        """Runs safe research-only inference returning explicit uncertainty & governance disclaimers."""
        img: Optional[Image.Image] = None
        try:
            if isinstance(image_or_path, (str, Path)):
                p = Path(image_or_path).resolve()
                with Image.open(p) as opened:
                    img = ImageOps.exif_transpose(opened).convert("RGB")
            elif isinstance(image_or_path, Image.Image):
                img = ImageOps.exif_transpose(image_or_path).convert("RGB")
        except Exception as exc:
            return {
                "research_visual_class": None,
                "experimental_class_scores": {},
                "uncertainty_status": "UNSUPPORTED_INPUT",
                "error": f"{type(exc).__name__}: {exc}",
                "model_version": self.model_config["model_version"],
                "dataset_version": self.dataset_info.get("dataset_version_id"),
                "target_species_validation_status": "INSUFFICIENT_TARGET_SPECIES_EVIDENCE",
                "governance_classifications": GOVERNANCE_CLASSIFICATIONS,
                "research_disclaimer": RESEARCH_DISCLAIMER,
            }

        ok, q_status, q_meta = check_image_quality_for_inference(img)
        if not ok:
            return {
                "research_visual_class": None,
                "experimental_class_scores": {},
                "uncertainty_status": q_status,
                "quality_details": q_meta,
                "model_version": self.model_config["model_version"],
                "dataset_version": self.dataset_info.get("dataset_version_id"),
                "target_species_validation_status": "INSUFFICIENT_TARGET_SPECIES_EVIDENCE",
                "governance_classifications": GOVERNANCE_CLASSIFICATIONS,
                "research_disclaimer": RESEARCH_DISCLAIMER,
            }

        assert img is not None
        work_img = img
        if roi_crop:
            from .roi import crop_deployable_roi
            work_img = crop_deployable_roi(work_img)

        tensor = self.eval_transform(work_img).unsqueeze(0).to(self.device)
        with torch.no_grad():
            logits = self.model(tensor)
            probs = torch.softmax(logits, dim=1).squeeze(0).cpu().numpy()

        unc_status, max_conf, norm_ent = classify_prediction_uncertainty(
            probs, confidence_threshold=confidence_threshold, quality_status="OK"
        )
        pred_idx = int(np.argmax(probs))
        pred_cls = self.class_mapping[str(pred_idx)]
        scores = {self.class_mapping[str(i)]: round(float(probs[i]), 4) for i in range(len(probs))}

        return {
            "research_visual_class": pred_cls if unc_status == "RESEARCH_PREDICTION_AVAILABLE" else f"ABSTAINED ({pred_cls} tentative)",
            "top_raw_class": pred_cls,
            "experimental_class_scores": scores,
            "max_confidence": max_conf,
            "normalized_entropy": norm_ent,
            "uncertainty_status": unc_status,
            "calibration_status": "UNCALIBRATED_EXPERIMENTAL_PROBABILITIES",
            "model_id": self.model_config["model_id"],
            "model_version": self.model_config["model_version"],
            "dataset_version": self.dataset_info.get("dataset_version_id"),
            "target_species_validation_status": "INSUFFICIENT_TARGET_SPECIES_EVIDENCE",
            "governance_classifications": GOVERNANCE_CLASSIFICATIONS,
            "research_disclaimer": RESEARCH_DISCLAIMER,
        }
