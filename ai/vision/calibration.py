"""
AquaIntel — Phase 4D.5.2 Experimental Calibration Diagnostics
Computes ECE, bin-wise reliability curve statistics, and confidence summaries.
Leaves probabilities explicitly uncalibrated unless sufficient independent calibration
groups exist (never calibrates on frozen test data).
"""

from __future__ import annotations

from typing import Any, Dict, List

import numpy as np


def compute_calibration_diagnostics(
    y_true: np.ndarray,
    probs: np.ndarray,
    *,
    n_bins: int = 10,
) -> Dict[str, Any]:
    y_true = np.asarray(y_true, dtype=np.int64)
    probs = np.asarray(probs, dtype=np.float64)
    confidences = np.max(probs, axis=1)
    preds = np.argmax(probs, axis=1)
    correct = (preds == y_true).astype(np.float64)

    bin_edges = np.linspace(0.0, 1.0, n_bins + 1)
    bins_out: List[Dict[str, Any]] = []
    ece = 0.0
    n = max(1, len(y_true))

    for i in range(n_bins):
        lo, hi = float(bin_edges[i]), float(bin_edges[i + 1])
        mask = (confidences > lo) & (confidences <= hi) if i > 0 else (confidences >= lo) & (confidences <= hi)
        cnt = int(mask.sum())
        if cnt == 0:
            bins_out.append({
                "bin_low": round(lo, 2),
                "bin_high": round(hi, 2),
                "count": 0,
                "mean_confidence": None,
                "empirical_accuracy": None,
                "gap": None,
            })
            continue
        mean_c = float(confidences[mask].mean())
        emp_a = float(correct[mask].mean())
        gap = abs(emp_a - mean_c)
        ece += (cnt / n) * gap
        bins_out.append({
            "bin_low": round(lo, 2),
            "bin_high": round(hi, 2),
            "count": cnt,
            "mean_confidence": round(mean_c, 4),
            "empirical_accuracy": round(emp_a, 4),
            "gap": round(gap, 4),
        })

    return {
        "calibration_status": "UNCALIBRATED_EXPERIMENTAL_PROBABILITIES",
        "calibration_note": (
            "Model logits reflect uncalibrated softmax outputs; validation split cannot be "
            "reused to claim independent temperature-scaled clinical calibration (minority YHD n=8)."
        ),
        "n_bins": int(n_bins),
        "expected_calibration_error": round(float(ece), 4),
        "mean_confidence_correct": round(float(confidences[correct == 1].mean()), 4) if (correct == 1).any() else None,
        "mean_confidence_incorrect": round(float(confidences[correct == 0].mean()), 4) if (correct == 0).any() else None,
        "reliability_bins": bins_out,
    }
