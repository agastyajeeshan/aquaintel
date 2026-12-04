"""
AquaIntel — Integrated Computer Vision & Combined Disease Intelligence Service
Loads the finalized, checksum-verified Phase 4D.5.2 ResNet-18 safetensors model
and provides transparent rule-based Mode A + Mode B -> Mode C combined advisory
without fabricating unified disease probabilities or issuing actuator commands.
"""

from __future__ import annotations

import base64
import io
import json
import threading
import time
from pathlib import Path
from typing import Any, Dict, List, Optional, Tuple

import pandas as pd
from PIL import Image, ImageOps

from .artifact_manager import VisionArtifactIntegrityError, VisionResearchInferenceLoader
from .config import (
    CANONICAL_CLASSES,
    DEFAULT_ARTIFACTS_ROOT,
    DEFAULT_DATASET_DIR,
    GOVERNANCE_CLASSIFICATIONS,
    RESEARCH_DISCLAIMER,
)
from .gradcam import compute_gradcam_overlay
from .transforms import LetterboxPadResize

MAX_UPLOAD_IMAGE_BYTES = 10 * 1024 * 1024  # 10 MB safety ceiling

# Curated validation specimen shortlist criteria (NEVER frozen test split!)
_CLASS_PICK_ORDER = list(CANONICAL_CLASSES)

_RESEARCH_LIMITATIONS = [
    "Training datasets contain 0 verified Litopenaeus vannamei images (sourced from Penaeus monodon / Macrobrachium rosenbergii studies) and 0 RT-qPCR laboratory-confirmed labels.",
    "Strong dataset-source and background confounding measured on validation split (Cramer's V = 0.4304; empty-border diagnostic accuracy = 0.7723; source predictor ROI accuracy = 0.9631).",
    "Cross-source transfer degrades sharply (Macro F1 0.3907-0.4193 vs within-distribution 0.7712 validation / 0.7655 test), proving domain shift sensitivity under new pond lighting or trays.",
    "Outputs represent uncalibrated experimental visual class scores only and must never replace veterinarian pathology or RT-qPCR diagnosis.",
]


def _encode_pil_jpeg_data_uri(img: Image.Image, quality: int = 86) -> str:
    buf = io.BytesIO()
    img.convert("RGB").save(buf, format="JPEG", quality=quality)
    b64 = base64.b64encode(buf.getvalue()).decode("ascii")
    return f"data:image/jpeg;base64,{b64}"


class VisionDiseaseInferenceService:
    """Thread-safe lazy singleton for verified Phase 4D.5.2 ResNet-18 inference."""

    _lock = threading.Lock()
    _loader: Optional[VisionResearchInferenceLoader] = None
    _load_error: Optional[str] = None
    _curated_samples_cache: Optional[List[Dict[str, Any]]] = None

    @classmethod
    def bundle_dir(cls) -> Path:
        return (DEFAULT_ARTIFACTS_ROOT / "models" / "aquaintel_cv_resnet18_v1").resolve()

    @classmethod
    def get_loader(cls) -> VisionResearchInferenceLoader:
        if cls._loader is not None:
            return cls._loader
        with cls._lock:
            if cls._loader is not None:
                return cls._loader
            bdir = cls.bundle_dir()
            try:
                cls._loader = VisionResearchInferenceLoader(bdir, verify_integrity=True, device="cpu")
                cls._load_error = None
            except Exception as exc:
                cls._load_error = f"{type(exc).__name__}: {exc}"
                raise
            return cls._loader

    @classmethod
    def get_model_status(cls) -> Dict[str, Any]:
        val_summary: Dict[str, Any] = {}
        test_summary: Dict[str, Any] = {}
        val_path = DEFAULT_ARTIFACTS_ROOT / "validation_metrics.json"
        test_path = DEFAULT_ARTIFACTS_ROOT / "reports" / "independent_test_evaluation.json"
        if val_path.exists():
            try:
                val_summary = json.loads(val_path.read_text(encoding="utf-8"))
            except Exception:
                val_summary = {}
        if test_path.exists():
            try:
                test_summary = json.loads(test_path.read_text(encoding="utf-8"))
            except Exception:
                test_summary = {}

        loaded = False
        try:
            loader = cls.get_loader()
            loaded = True
            mc = loader.model_config
            prep = loader.prep_config
            gov = loader.gov_status
        except Exception as exc:
            mc = {}
            prep = {}
            gov = {
                "lifecycle_status": "UNAVAILABLE",
                "deployment_status": "OFFLINE",
                "can_deploy_production": False,
                "governance_classifications": GOVERNANCE_CLASSIFICATIONS,
            }
            cls._load_error = str(exc)

        tm = test_summary.get("test_metrics", {})
        gm = test_summary.get("group_level_metrics", {}).get("metrics", {})
        return {
            "available": loaded,
            "load_error": cls._load_error if not loaded else None,
            "model_id": mc.get("model_id", "AQUAINTEL-CV-DISEASE-RESEARCH-V1"),
            "model_version": mc.get("model_version", "0.1.0-research"),
            "architecture": mc.get("architecture", "resnet18"),
            "weight_identifier": mc.get("weight_identifier", "ResNet18_Weights.IMAGENET1K_V1"),
            "weights_sha256": mc.get("weights_sha256"),
            "classes": CANONICAL_CLASSES,
            "input_size": prep.get("target_size", 224),
            "resize_policy": prep.get("resize_policy", "aspect_preserving_letterbox_pad"),
            "lifecycle_status": gov.get("lifecycle_status", "EXPERIMENTAL"),
            "deployment_status": gov.get("deployment_status", "OFFLINE"),
            "can_deploy_production": False,
            "governance_classifications": gov.get("governance_classifications", GOVERNANCE_CLASSIFICATIONS),
            "validation_metrics": {
                "sample_count": val_summary.get("sample_count"),
                "accuracy": val_summary.get("accuracy"),
                "macro_f1": val_summary.get("macro_f1"),
                "balanced_accuracy": val_summary.get("balanced_accuracy"),
            },
            "independent_test_metrics": {
                "evaluated_once": bool(test_summary),
                "sample_count": tm.get("sample_count"),
                "accuracy": tm.get("accuracy"),
                "macro_f1": tm.get("macro_f1"),
                "balanced_accuracy": tm.get("balanced_accuracy"),
                "group_macro_f1": gm.get("macro_f1"),
                "cpu_median_ms_b1": test_summary.get("latency_cpu", {}).get("batches", {}).get("batch_1", {}).get("median_ms"),
            },
            "research_limitations": _RESEARCH_LIMITATIONS,
            "disclaimer": RESEARCH_DISCLAIMER,
        }

    @classmethod
    def list_curated_validation_samples(cls) -> List[Dict[str, Any]]:
        """
        Returns 5 representative genuine validation-split specimens (one per class).
        Strictly excludes frozen test split images.
        """
        if cls._curated_samples_cache is not None:
            return [dict(item) for item in cls._curated_samples_cache]

        val_pred_path = DEFAULT_ARTIFACTS_ROOT / "predictions" / "validation_predictions.csv"
        if not val_pred_path.exists():
            return []

        df = pd.read_csv(val_pred_path)
        picks: List[Dict[str, Any]] = []
        ds_root = DEFAULT_DATASET_DIR.resolve()
        for label in _CLASS_PICK_ORDER:
            sub = df[(df["true_label"] == label) & (df["predicted_label"] == label)].sort_values(
                "max_confidence", ascending=False
            )
            if sub.empty:
                sub = df[df["true_label"] == label]
            chosen = None
            for _, row in sub.iterrows():
                rel = str(row["canonical_relpath"])
                img_path = (ds_root / rel).resolve()
                try:
                    img_path.relative_to(ds_root)
                except ValueError:
                    continue
                if img_path.exists() and img_path.is_file():
                    chosen = {
                        "sample_id": str(row["sample_id"]),
                        "source_dataset_id": str(row["source_dataset_id"]),
                        "species_normalized": str(row["species_normalized"]),
                        "true_source_label": str(row["true_label"]),
                        "split_partition": "validation",
                        "canonical_relpath": rel,
                        "title": f"{str(row['sample_id'])} — {label.replace('_', ' ')}",
                        "caption": (
                            f"Validation specimen ({str(row['source_dataset_id'])}, species={str(row['species_normalized'])}). "
                            "Provided strictly for experimental prototype demonstration."
                        ),
                    }
                    break
            if chosen is not None:
                picks.append(chosen)

        cls._curated_samples_cache = picks
        return [dict(item) for item in picks]

    @classmethod
    def get_curated_sample_image_path(cls, sample_id: str) -> Optional[Path]:
        for item in cls.list_curated_validation_samples():
            if item["sample_id"] == sample_id:
                p = (DEFAULT_DATASET_DIR.resolve() / item["canonical_relpath"]).resolve()
                p.relative_to(DEFAULT_DATASET_DIR.resolve())
                if p.exists() and p.is_file():
                    return p
        return None

    @classmethod
    def classify_image_bytes(
        cls,
        image_bytes: bytes,
        *,
        filename: str = "uploaded_shrimp.jpg",
        confidence_threshold: float = 0.60,
        include_gradcam: bool = True,
        source_sample_meta: Optional[Dict[str, Any]] = None,
    ) -> Dict[str, Any]:
        if not image_bytes:
            return cls._abstain_response(
                filename=filename,
                uncertainty_status="UNSUPPORTED_INPUT",
                reason="Empty image payload received.",
            )
        if len(image_bytes) > MAX_UPLOAD_IMAGE_BYTES:
            return cls._abstain_response(
                filename=filename,
                uncertainty_status="UNSUPPORTED_INPUT",
                reason="Uploaded file exceeds 10 MB limit.",
            )

        try:
            with Image.open(io.BytesIO(image_bytes)) as raw_im:
                if raw_im.format not in {"JPEG", "PNG", "WEBP"} or raw_im.width * raw_im.height > 12_000_000:
                    return cls._abstain_response(
                        filename=filename,
                        uncertainty_status="UNSUPPORTED_INPUT",
                        reason="Use a JPEG, PNG or WebP image of at most 12 megapixels.",
                    )
                pil_img = ImageOps.exif_transpose(raw_im).convert("RGB")
                orig_w, orig_h = pil_img.size
        except Exception as exc:
            return cls._abstain_response(
                filename=filename,
                uncertainty_status="UNSUPPORTED_INPUT",
                reason=f"Could not decode uploaded file as a valid RGB image ({type(exc).__name__}).",
            )

        try:
            loader = cls.get_loader()
        except Exception as exc:
            return cls._abstain_response(
                filename=filename,
                uncertainty_status="MODEL_UNAVAILABLE",
                reason=f"Verified ResNet-18 bundle could not be loaded: {exc}",
            )

        t0 = time.perf_counter()
        pred = loader.predict_image(pil_img, confidence_threshold=confidence_threshold)
        latency_ms = round((time.perf_counter() - t0) * 1000.0, 2)

        target_size = int(loader.prep_config.get("target_size", 224))
        padded_preview = LetterboxPadResize(target_size=target_size)(pil_img)
        input_preview_uri = _encode_pil_jpeg_data_uri(padded_preview, quality=85)

        class_scores = pred.get("experimental_class_scores") or pred.get("class_scores") or {}
        raw_cls = pred.get("top_raw_class") or pred.get("raw_top_class")
        unc_status = str(pred.get("uncertainty_status") or "UNKNOWN_OR_UNCERTAIN")
        vis_cls = pred.get("research_visual_class")
        abstained = (
            unc_status != "RESEARCH_PREDICTION_AVAILABLE"
            or vis_cls is None
            or str(vis_cls).startswith("ABSTAINED")
        )
        predicted_cls = None if abstained else vis_cls

        gradcam_uri: Optional[str] = None
        border_attention_fraction: Optional[float] = None
        if include_gradcam and raw_cls in CANONICAL_CLASSES:
            try:
                cls_idx = CANONICAL_CLASSES.index(raw_cls)
                overlay_img, cam_meta = compute_gradcam_overlay(
                    loader.model,
                    loader.model_config.get("architecture", "resnet18"),
                    pil_img,
                    cls_idx,
                    input_size=target_size,
                    device=loader.device,
                )
                gradcam_uri = _encode_pil_jpeg_data_uri(overlay_img, quality=85)
                border_attention_fraction = cam_meta.get("border_attention_fraction")
            except Exception:
                gradcam_uri = None

        sorted_scores = sorted(
            (
                {"class_name": k, "probability": float(v)}
                for k, v in class_scores.items()
            ),
            key=lambda x: x["probability"],
            reverse=True,
        )

        border_warning = None
        if border_attention_fraction is not None and border_attention_fraction >= 0.40:
            border_warning = (
                f"High outer-border Grad-CAM attention detected ({border_attention_fraction:.2f} >= 0.40). "
                "Prediction may be influenced by tray/background texture rather than shrimp tissue."
            )

        return {
            "mode": "MODE_A_IMAGE_COMPUTER_VISION",
            "model_id": pred.get("model_id", "AQUAINTEL-CV-DISEASE-RESEARCH-V1"),
            "model_version": pred.get("model_version", "0.1.0-research"),
            "architecture": loader.model_config.get("architecture", "resnet18"),
            "weights_sha256": loader.model_config.get("weights_sha256"),
            "filename": filename,
            "image_dimensions": {"width": orig_w, "height": orig_h},
            "inference_latency_ms": latency_ms,
            "is_ai_model_inference": True,
            "abstained": abstained,
            "predicted_class": predicted_cls,
            "raw_top_class": raw_cls,
            "max_confidence": pred.get("max_confidence"),
            "normalized_entropy": pred.get("normalized_entropy"),
            "confidence_threshold": confidence_threshold,
            "uncertainty_status": unc_status,
            "quality_details": pred.get("quality_details"),
            "class_probabilities": class_scores,
            "ranked_predictions": sorted_scores,
            "input_preview_data_uri": input_preview_uri,
            "gradcam_overlay_data_uri": gradcam_uri,
            "border_attention_fraction": border_attention_fraction,
            "border_attention_warning": border_warning,
            "source_sample_meta": source_sample_meta,
            "calibration_status": "UNCALIBRATED_EXPERIMENTAL_SOFTMAX",
            "governance_classifications": pred.get("governance_classifications", GOVERNANCE_CLASSIFICATIONS),
            "can_deploy_production": False,
            "research_limitations": _RESEARCH_LIMITATIONS,
            "disclaimer": pred.get("research_disclaimer") or RESEARCH_DISCLAIMER,
        }

    @classmethod
    def _abstain_response(
        cls,
        *,
        filename: str,
        uncertainty_status: str,
        reason: str,
    ) -> Dict[str, Any]:
        return {
            "mode": "MODE_A_IMAGE_COMPUTER_VISION",
            "model_id": "AQUAINTEL-CV-DISEASE-RESEARCH-V1",
            "model_version": "0.1.0-research",
            "architecture": "resnet18",
            "filename": filename,
            "is_ai_model_inference": False,
            "abstained": True,
            "predicted_class": None,
            "raw_top_class": None,
            "max_confidence": None,
            "normalized_entropy": None,
            "uncertainty_status": uncertainty_status,
            "quality_details": {"reason": reason},
            "class_probabilities": {},
            "ranked_predictions": [],
            "input_preview_data_uri": None,
            "gradcam_overlay_data_uri": None,
            "border_attention_fraction": None,
            "border_attention_warning": reason,
            "calibration_status": "UNCALIBRATED_EXPERIMENTAL_SOFTMAX",
            "governance_classifications": GOVERNANCE_CLASSIFICATIONS,
            "can_deploy_production": False,
            "research_limitations": _RESEARCH_LIMITATIONS,
            "disclaimer": RESEARCH_DISCLAIMER,
        }


def build_combined_disease_intelligence_advisory(
    *,
    cv_result: Optional[Dict[str, Any]],
    env_result: Dict[str, Any],
    do_mg_l: Optional[float] = None,
    unionized_nh3_mg_l: Optional[float] = None,
    mortality_count_24h: Optional[float] = None,
) -> Dict[str, Any]:
    """
    Mode C: Transparent rule-based combined intelligence reconciling Mode A (image CV)
    and Mode B (tabular/environmental risk) side-by-side WITHOUT training a multimodal
    model or fabricating a fused probability score.
    """
    triggered_rules: List[str] = []
    recommendations: List[str] = []

    # 1. Safety & Feeding Lockouts (authoritative deterministic thresholds)
    actuator_lockout_active = bool(do_mg_l is not None and do_mg_l < 4.5)
    ai_feeding_stop_advisory = bool(do_mg_l is not None and do_mg_l < 3.2)

    if ai_feeding_stop_advisory:
        triggered_rules.append(
            f"RULE_DO_CRITICAL_STOP: Dissolved oxygen ({do_mg_l:.2f} mg/L) is below 3.2 mg/L AI advisory feeding stop threshold."
        )
        triggered_rules.append(
            f"RULE_DO_ACTUATOR_LOCKOUT: Dissolved oxygen ({do_mg_l:.2f} mg/L) is below 4.5 mg/L authoritative actuator lockout."
        )
        recommendations.append("Suspend scheduled feeding immediately (DO < 3.2 mg/L advisory) until DO recovers cleanly.")
    elif actuator_lockout_active:
        triggered_rules.append(
            f"RULE_DO_ACTUATOR_LOCKOUT: Dissolved oxygen ({do_mg_l:.2f} mg/L) is below 4.5 mg/L authoritative actuator lockout."
        )
        recommendations.append("Maintain supplemental aeration monitoring; automated feeder/actuator dispatch remains locked out (DO < 4.5 mg/L).")

    if unionized_nh3_mg_l is not None and unionized_nh3_mg_l > 0.03:
        triggered_rules.append(
            f"RULE_NH3_TOXICITY_STRESS: Unionized NH3 ({unionized_nh3_mg_l:.4f} mg/L) exceeds 0.030 mg/L chronic stress bound."
        )

    if mortality_count_24h is not None and mortality_count_24h >= 15:
        triggered_rules.append(
            f"RULE_MORTALITY_SPIKE: Observed 24h mortality ({int(mortality_count_24h)}) >= 15 specimens."
        )

    # 2. Environmental assessment tier
    env_assessed = bool(env_result.get("is_assessed", True)) and env_result.get("risk_category") not in {None, "UNKNOWN"}
    env_risk = str(env_result.get("risk_category") or "UNKNOWN")
    env_elevated = env_assessed and (env_risk in {"MEDIUM", "HIGH", "CRITICAL"} or actuator_lockout_active)

    if not env_assessed:
        triggered_rules.append("RULE_ENV_UNASSESSED: Environmental risk is unassessed due to insufficient or invalid sensor telemetry.")

    # 3. Computer vision visual assessment tier
    cv_provided = cv_result is not None
    cv_abstained = bool(cv_result is None or cv_result.get("abstained") or cv_result.get("predicted_class") is None)
    cv_pred = cv_result.get("predicted_class") if cv_result else None
    cv_disease_flag = bool(not cv_abstained and cv_pred != "HEALTHY")

    if cv_provided and cv_abstained:
        triggered_rules.append(
            f"RULE_CV_ABSTAINED: Visual model abstained ({cv_result.get('uncertainty_status')}); image evidence cannot support positive classification."
        )
    elif cv_disease_flag:
        triggered_rules.append(
            f"RULE_CV_VISUAL_LESION_SIGNAL: ResNet-18 detected experimental visual pattern '{cv_pred}' "
            f"(uncalibrated score={cv_result.get('max_confidence')})."
        )
    elif cv_provided and not cv_abstained:
        triggered_rules.append(
            f"RULE_CV_HEALTHY_VISUAL: ResNet-18 visual check classified image as '{cv_pred}' (uncalibrated research score)."
        )

    if cv_result and cv_result.get("border_attention_warning"):
        triggered_rules.append("RULE_CV_SHORTCUT_CAUTION: Elevated border Grad-CAM attention detected; verify shrimp specimen framing.")

    # 4. Joint Rule-Based State Classification
    if not env_assessed and (not cv_provided or cv_abstained):
        combined_state = "INCOMPLETE_OR_ABSTAINED_EVIDENCE"
        priority = "HOLD_FOR_DATA"
        headline = "Insufficient Telemetry & Visual Evidence — Manual Verification Required"
        recommendations.append("Restore sensor telemetry feeds and recapture clear centered shrimp specimen photography.")
    elif cv_disease_flag and env_elevated:
        combined_state = "COMPOUND_VISUAL_AND_ENVIRONMENTAL_ALERT"
        priority = "PRIORITY_ESCALATION"
        headline = f"Compound Alert: Visual '{cv_pred}' Pattern Co-Occurs With {env_risk} Environmental Stress"
        recommendations.extend([
            "Collect pleopod, gill, and hepatopancreas samples immediately for laboratory RT-qPCR and wet-mount microscopy.",
            "Log specialist escalation on farm audit trail and stabilize dissolved oxygen / water chemistry.",
            "Do NOT administer antibiotics, disinfectants, or chemical treatments without qualified veterinary prescription.",
        ])
    elif cv_disease_flag and not env_elevated:
        combined_state = "VISUAL_ANOMALY_NORMAL_ENVIRONMENT"
        priority = "INSPECT_AND_CONFIRM"
        headline = f"Visual Anomaly ('{cv_pred}') Observed Despite Stable Environmental Parameters"
        recommendations.extend([
            "Perform check-tray inspection across multiple pond corners to separate localized visual lesions from background artifacts.",
            "Submit suspect specimens for RT-qPCR confirmation before altering feeding or pond biosecurity protocols.",
        ])
    elif env_elevated and (not cv_provided or cv_abstained or not cv_disease_flag):
        combined_state = "ENVIRONMENTAL_RISK_ELEVATED"
        priority = "MITIGATE_STRESS_AND_SCOUT"
        headline = f"{env_risk} Environmental Vulnerability Detected ({'Visual Normal' if cv_pred == 'HEALTHY' else 'Visual Unconfirmed'})"
        recommendations.extend([
            "Prioritize pond aeration stabilization and water quality checks to relieve environmental stress.",
            "Collect fresh check-tray shrimp photographs under diffused lighting for follow-up visual screening.",
        ])
    else:
        combined_state = "CONCORDANT_LOW_SIGNAL"
        priority = "ROUTINE_MONITORING"
        headline = "No Acute Visual Disease Signature or Elevated Environmental Stress Detected"
        recommendations.append("Continue routine water telemetry and scheduled check-tray observations.")

    return {
        "mode": "MODE_C_COMBINED_DISEASE_INTELLIGENCE",
        "combined_advisory_state": combined_state,
        "advisory_priority": priority,
        "headline": headline,
        "fusion_policy": "NO_PROBABILITY_FUSION_SIDE_BY_SIDE_RULE_ADVISORY",
        "combined_disease_probability": None,
        "safety_controls": {
            "actuator_lockout_active": actuator_lockout_active,
            "actuator_lockout_threshold_do_mg_l": 4.5,
            "ai_feeding_stop_advisory": ai_feeding_stop_advisory,
            "ai_feeding_stop_threshold_do_mg_l": 3.2,
            "automatic_actuator_dispatch_permitted": False,
            "automatic_chemical_dosing_permitted": False,
        },
        "triggered_rules": triggered_rules,
        "recommendations": list(dict.fromkeys(recommendations)),
        "governance_classifications": GOVERNANCE_CLASSIFICATIONS,
        "clinical_confirmation_required": True,
        "clinical_disclaimer": RESEARCH_DISCLAIMER,
    }
