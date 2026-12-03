"""
AquaIntel — Phase 4D.5.2 Scientific Metrics, Group Aggregation & Bootstrap Uncertainty
Computes full multiclass, per-class, group-level, source-level, species-level, ROC/PR-AUC,
multiclass NLL/Brier score, Wilson minority CI, and group-aware bootstrap CIs without
ever substituting undefined metrics with fabricated values.
"""

from __future__ import annotations

import math
from typing import Any, Dict, List, Optional, Sequence, Tuple

import numpy as np
import pandas as pd
from sklearn.metrics import (
    accuracy_score,
    average_precision_score,
    balanced_accuracy_score,
    confusion_matrix,
    f1_score,
    log_loss,
    precision_recall_fscore_support,
    roc_auc_score,
)
from sklearn.preprocessing import label_binarize

from .config import CANONICAL_CLASSES


def wilson_ci(successes: int, n: int, z: float = 1.96) -> Optional[Tuple[float, float]]:
    """Exact Wilson 95% binomial confidence interval for small-sample minority recall."""
    if n <= 0:
        return None
    p = float(successes) / float(n)
    denom = 1.0 + (z * z) / n
    center = (p + (z * z) / (2.0 * n)) / denom
    half = (z * math.sqrt((p * (1.0 - p) + (z * z) / (4.0 * n)) / n)) / denom
    return (round(max(0.0, center - half), 4), round(min(1.0, center + half), 4))


def multiclass_brier_score(y_true: np.ndarray, probs: np.ndarray, num_classes: int) -> float:
    """Computes standard multiclass Brier score: mean_i sum_c (p_{i,c} - y_{i,c})^2."""
    onehot = np.eye(num_classes, dtype=np.float64)[y_true]
    return float(np.mean(np.sum((probs - onehot) ** 2, axis=1)))


def compute_classification_metrics(
    y_true: np.ndarray,
    probs: np.ndarray,
    class_names: Sequence[str] = CANONICAL_CLASSES,
) -> Dict[str, Any]:
    """
    Computes image-level metrics. Preserves mathematically undefined metrics as None
    with an explicit reason rather than raising or returning fake perfect scores.
    """
    n_classes = len(class_names)
    labels_idx = list(range(n_classes))
    y_true = np.asarray(y_true, dtype=np.int64)
    probs = np.asarray(probs, dtype=np.float64)
    y_pred = np.argmax(probs, axis=1)

    present_classes = sorted(set(y_true.tolist()))
    acc = float(accuracy_score(y_true, y_pred))
    bal_acc = float(balanced_accuracy_score(y_true, y_pred)) if len(present_classes) >= 1 else None

    prec_arr, rec_arr, f1_arr, sup_arr = precision_recall_fscore_support(
        y_true, y_pred, labels=labels_idx, zero_division=0
    )

    # Macro metrics computed across classes actually present in evaluation subset
    macro_p = float(np.mean([prec_arr[i] for i in present_classes])) if present_classes else None
    macro_r = float(np.mean([rec_arr[i] for i in present_classes])) if present_classes else None
    macro_f1 = float(f1_score(y_true, y_pred, labels=present_classes, average="macro", zero_division=0)) if present_classes else None
    weighted_f1 = float(f1_score(y_true, y_pred, labels=present_classes, average="weighted", zero_division=0)) if present_classes else None

    cm = confusion_matrix(y_true, y_pred, labels=labels_idx).tolist()

    per_class: Dict[str, Dict[str, Any]] = {}
    roc_ovr: Dict[str, Optional[float]] = {}
    pr_ovr: Dict[str, Optional[float]] = {}
    y_bin = label_binarize(y_true, classes=labels_idx) if n_classes > 2 else None

    for idx, cls_name in enumerate(class_names):
        sup = int(sup_arr[idx])
        tp = int(((y_true == idx) & (y_pred == idx)).sum())
        w_ci = wilson_ci(tp, sup) if sup > 0 else None
        per_class[cls_name] = {
            "precision": round(float(prec_arr[idx]), 4) if sup > 0 or (y_pred == idx).sum() > 0 else None,
            "recall": round(float(rec_arr[idx]), 4) if sup > 0 else None,
            "f1": round(float(f1_arr[idx]), 4) if sup > 0 else None,
            "support": sup,
            "tp": tp,
            "recall_wilson_95ci": list(w_ci) if w_ci else None,
        }

        y_cls_bin = (y_true == idx).astype(int)
        if 0 < y_cls_bin.sum() < len(y_true):
            roc_ovr[cls_name] = round(float(roc_auc_score(y_cls_bin, probs[:, idx])), 4)
            pr_ovr[cls_name] = round(float(average_precision_score(y_cls_bin, probs[:, idx])), 4)
        else:
            roc_ovr[cls_name] = None
            pr_ovr[cls_name] = None

    valid_roc = [v for v in roc_ovr.values() if v is not None]
    valid_pr = [v for v in pr_ovr.values() if v is not None]
    macro_roc_auc = round(float(np.mean(valid_roc)), 4) if valid_roc else None
    macro_pr_auc = round(float(np.mean(valid_pr)), 4) if valid_pr else None

    try:
        probs_norm = np.clip(probs, 1e-7, 1.0 - 1e-7)
        probs_norm = probs_norm / probs_norm.sum(axis=1, keepdims=True)
        nll = float(log_loss(y_true, probs_norm, labels=labels_idx))
    except Exception:
        nll = None

    brier = multiclass_brier_score(y_true, probs, n_classes)

    return {
        "sample_count": int(len(y_true)),
        "present_class_count": int(len(present_classes)),
        "accuracy": round(acc, 4),
        "balanced_accuracy": round(bal_acc, 4) if bal_acc is not None else None,
        "macro_precision": round(macro_p, 4) if macro_p is not None else None,
        "macro_recall": round(macro_r, 4) if macro_r is not None else None,
        "macro_f1": round(macro_f1, 4) if macro_f1 is not None else None,
        "weighted_f1": round(weighted_f1, 4) if weighted_f1 is not None else None,
        "macro_ovr_roc_auc": macro_roc_auc,
        "macro_ovr_pr_auc": macro_pr_auc,
        "nll": round(nll, 4) if nll is not None else None,
        "brier_score": round(brier, 4),
        "confusion_matrix": cm,
        "class_names": list(class_names),
        "per_class": per_class,
        "roc_auc_ovr": roc_ovr,
        "pr_auc_ovr": pr_ovr,
    }


def compute_group_level_metrics(
    df: pd.DataFrame,
    y_true: np.ndarray,
    probs: np.ndarray,
    class_names: Sequence[str] = CANONICAL_CLASSES,
    *,
    n_bootstrap: int = 300,
    seed: int = 42,
) -> Dict[str, Any]:
    """
    Aggregates predicted class probability vectors by mean within each `group_id`.
    Refuses to collapse any group carrying multiple distinct ground-truth labels
    (quarantines/excludes contradictory groups explicitly if encountered).
    Includes deterministic group-level bootstrap 95% confidence intervals.
    """
    work = df[["group_id", "source_dataset_id"]].copy().reset_index(drop=True)
    work["y_true"] = y_true
    for c_i in range(len(class_names)):
        work[f"p_{c_i}"] = probs[:, c_i]

    prob_cols = [f"p_{c_i}" for c_i in range(len(class_names))]
    grp_rows = []
    contradictory_groups = 0
    for gid, sub in work.groupby("group_id", sort=True):
        uniq_y = sub["y_true"].unique()
        if len(uniq_y) != 1:
            contradictory_groups += 1
            continue
        mean_p = sub[prob_cols].mean(axis=0).to_numpy(dtype=np.float64)
        grp_rows.append((gid, int(uniq_y[0]), mean_p, str(sub["source_dataset_id"].iloc[0])))

    if not grp_rows:
        return {"group_count": 0, "contradictory_groups_excluded": contradictory_groups}

    gy = np.array([r[1] for r in grp_rows], dtype=np.int64)
    gp = np.stack([r[2] for r in grp_rows], axis=0)
    base_metrics = compute_classification_metrics(gy, gp, class_names=class_names)

    rng = np.random.default_rng(seed)
    boot_f1 = []
    boot_acc = []
    n_g = len(gy)
    if n_g >= 5:
        for _ in range(n_bootstrap):
            idxs = rng.integers(0, n_g, size=n_g)
            by = gy[idxs]
            bp = np.argmax(gp[idxs], axis=1)
            pres = sorted(set(by.tolist()))
            boot_acc.append(float(accuracy_score(by, bp)))
            boot_f1.append(float(f1_score(by, bp, labels=pres, average="macro", zero_division=0)))

    return {
        "group_count": int(n_g),
        "contradictory_groups_excluded": int(contradictory_groups),
        "aggregation_rule": "mean_predicted_probability_per_group",
        "metrics": base_metrics,
        "bootstrap_95ci": {
            "n_bootstrap": n_bootstrap,
            "accuracy_ci": [round(float(np.percentile(boot_acc, 2.5)), 4), round(float(np.percentile(boot_acc, 97.5)), 4)] if boot_acc else None,
            "macro_f1_ci": [round(float(np.percentile(boot_f1, 2.5)), 4), round(float(np.percentile(boot_f1, 97.5)), 4)] if boot_f1 else None,
        },
    }


def compute_stratified_subevaluations(
    df: pd.DataFrame,
    y_true: np.ndarray,
    probs: np.ndarray,
    class_names: Sequence[str] = CANONICAL_CLASSES,
) -> Dict[str, Any]:
    """Computes source-aware, species-aware, and shared-class validation breakdowns."""
    out: Dict[str, Any] = {"by_source": {}, "by_species": {}, "target_species_status": {}}

    for ds_name, idxs in df.groupby("source_dataset_id").groups.items():
        pos = sorted(idxs)
        out["by_source"][str(ds_name)] = compute_classification_metrics(y_true[pos], probs[pos], class_names=class_names)

    for sp_name, idxs in df.groupby("species_normalized").groups.items():
        pos = sorted(idxs)
        out["by_species"][str(sp_name)] = compute_classification_metrics(y_true[pos], probs[pos], class_names=class_names)

    # Compatible shared classes across both sources: HEALTHY, WSSV, BLACK_GILL
    shared_set = {"HEALTHY", "WSSV", "BLACK_GILL"}
    shared_mask = df["canonical_label"].isin(shared_set).to_numpy()
    if shared_mask.any():
        out["compatible_shared_classes"] = compute_classification_metrics(
            y_true[shared_mask], probs[shared_mask], class_names=class_names
        )

    out["target_species_status"] = {
        "Litopenaeus vannamei": "INSUFFICIENT_TARGET_SPECIES_EVIDENCE (0 verified validation/training images)"
    }
    return out
