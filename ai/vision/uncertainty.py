"""
AquaIntel — Phase 4D.5.2 Research Uncertainty & Abstention Policy
Evaluates input quality checks, confidence/entropy thresholds, risk-coverage curves, and
safe abstention outputs (never forcing uncertain images into a disease label).
"""

from __future__ import annotations

import math
from typing import Any, Dict, List, Optional, Sequence, Tuple

import cv2
import numpy as np
from PIL import Image


ABSTENTION_OUTCOMES = {
    "LOW_CONFIDENCE",
    "IMAGE_QUALITY_INSUFFICIENT",
    "UNSUPPORTED_INPUT",
    "UNKNOWN_OR_UNCERTAIN",
    "RESEARCH_PREDICTION_AVAILABLE",
}


def check_image_quality_for_inference(img: Optional[Image.Image]) -> Tuple[bool, str, Dict[str, Any]]:
    """Checks basic visual quality bounds cleanly without fabricating labels."""
    if img is None or not isinstance(img, Image.Image):
        return False, "UNSUPPORTED_INPUT", {"reason": "Input must be a valid PIL.Image.Image"}
    try:
        rgb = img.convert("RGB")
        w, h = rgb.size
        if min(w, h) < 48:
            return False, "IMAGE_QUALITY_INSUFFICIENT", {"reason": f"Resolution {w}x{h} below minimum 48px"}
        arr = np.asarray(rgb.convert("L"), dtype=np.uint8)
        std_b = float(arr.std())
        mean_b = float(arr.mean())
        blur_var = float(cv2.Laplacian(arr, cv2.CV_64F).var())
        if std_b < 5.0 or mean_b < 6.0 or mean_b > 250.0:
            return False, "IMAGE_QUALITY_INSUFFICIENT", {"reason": "Extreme exposure / blank frame", "std": round(std_b, 2), "mean": round(mean_b, 2)}
        if blur_var < 6.0:
            return False, "IMAGE_QUALITY_INSUFFICIENT", {"reason": "Severe blur", "laplacian_var": round(blur_var, 2)}
        return True, "OK", {"width": w, "height": h, "laplacian_var": round(blur_var, 2)}
    except Exception as exc:
        return False, "UNSUPPORTED_INPUT", {"reason": f"{type(exc).__name__}: {exc}"}


def classify_prediction_uncertainty(
    probs: np.ndarray,
    *,
    confidence_threshold: float = 0.60,
    max_normalized_entropy: float = 0.72,
    quality_status: str = "OK",
) -> Tuple[str, float, float]:
    """
    Determines research abstention status for a single probability vector.
    Returns (abstention_status, max_confidence, normalized_entropy).
    """
    if quality_status != "OK":
        return quality_status, 0.0, 1.0

    p = np.asarray(probs, dtype=np.float64)
    p = np.clip(p, 1e-8, 1.0)
    p = p / p.sum()
    max_conf = float(np.max(p))
    ent = float(-np.sum(p * np.log(p)))
    norm_ent = float(ent / max(1e-8, math.log(len(p))))

    if max_conf < confidence_threshold and norm_ent > max_normalized_entropy:
        return "UNKNOWN_OR_UNCERTAIN", round(max_conf, 4), round(norm_ent, 4)
    if max_conf < confidence_threshold:
        return "LOW_CONFIDENCE", round(max_conf, 4), round(norm_ent, 4)
    return "RESEARCH_PREDICTION_AVAILABLE", round(max_conf, 4), round(norm_ent, 4)


def evaluate_risk_coverage(
    y_true: np.ndarray,
    probs: np.ndarray,
    *,
    thresholds: Sequence[float] = (0.0, 0.40, 0.50, 0.60, 0.70, 0.80, 0.90),
) -> List[Dict[str, Any]]:
    """Evaluates coverage vs selective error/accuracy across validation confidence thresholds."""
    y_true = np.asarray(y_true, dtype=np.int64)
    probs = np.asarray(probs, dtype=np.float64)
    confidences = np.max(probs, axis=1)
    preds = np.argmax(probs, axis=1)
    n = max(1, len(y_true))

    curve: List[Dict[str, Any]] = []
    for thr in thresholds:
        mask = confidences >= float(thr)
        accepted = int(mask.sum())
        coverage = float(accepted) / float(n)
        if accepted == 0:
            curve.append({
                "confidence_threshold": float(thr),
                "accepted_count": 0,
                "coverage": 0.0,
                "selective_accuracy": None,
                "selective_risk_error": None,
            })
        else:
            sel_acc = float((preds[mask] == y_true[mask]).mean())
            curve.append({
                "confidence_threshold": float(thr),
                "accepted_count": accepted,
                "coverage": round(coverage, 4),
                "selective_accuracy": round(sel_acc, 4),
                "selective_risk_error": round(1.0 - sel_acc, 4),
            })
    return curve
