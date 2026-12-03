"""
AquaIntel — Phase 4D.5.2 Validation Evaluation, Grad-CAM Explainability, Error Analysis,
CPU Latency Benchmarking, and Plot Generation.
Strictly operates on training/validation splits (frozen test split is NEVER loaded here).
"""

from __future__ import annotations

import json
import time
from collections import Counter
from pathlib import Path
from typing import Any, Dict, List, Optional, Sequence, Tuple

import cv2
import matplotlib
matplotlib.use("Agg")
import matplotlib.pyplot as plt
import numpy as np
import pandas as pd
from PIL import Image, ImageOps
from sklearn.linear_model import LogisticRegression
from sklearn.preprocessing import StandardScaler
import torch
import torch.nn.functional as F

from .architectures import get_gradcam_target_layer
from .calibration import compute_calibration_diagnostics
from .config import CANONICAL_CLASSES, DEFAULT_DATASET_DIR, IDX_TO_CLASS
from .metrics import (
    compute_classification_metrics,
    compute_group_level_metrics,
    compute_stratified_subevaluations,
)
from .transforms import IMAGENET_MEAN, IMAGENET_STD, LetterboxPadResize, build_eval_transform
from .uncertainty import classify_prediction_uncertainty, evaluate_risk_coverage


def evaluate_non_neural_baselines(
    train_df: pd.DataFrame,
    val_df: pd.DataFrame,
    dataset_dir: Path,
    *,
    seed: int = 42,
) -> List[Dict[str, Any]]:
    """
    Fits non-neural baselines strictly on train_df and evaluates on val_df:
    1. Majority-class predictor (predicts mode class HEALTHY)
    2. Stratified random predictor matching training priors (fixed seed)
    3. Simple RGB+HSV color/luminance histogram LogisticRegression baseline
    """
    class_to_idx = {c: i for i, c in enumerate(CANONICAL_CLASSES)}
    y_train = np.array([class_to_idx[c] for c in train_df["canonical_label"]], dtype=np.int64)
    y_val = np.array([class_to_idx[c] for c in val_df["canonical_label"]], dtype=np.int64)
    n_classes = len(CANONICAL_CLASSES)
    results: List[Dict[str, Any]] = []

    # 1. Majority-class baseline
    priors = np.bincount(y_train, minlength=n_classes).astype(np.float64) / max(1, len(y_train))
    maj_cls = int(np.argmax(priors))
    probs_maj = np.zeros((len(y_val), n_classes), dtype=np.float64)
    probs_maj[:, maj_cls] = 1.0
    m_maj = compute_classification_metrics(y_val, probs_maj)
    g_maj = compute_group_level_metrics(val_df, y_val, probs_maj, seed=seed)
    results.append({
        "experiment_id": "BASE_MAJORITY_CLASS",
        "architecture": "majority_class_baseline",
        "metrics": m_maj,
        "group_metrics": g_maj,
    })

    # 2. Stratified random baseline (fixed seed)
    rng = np.random.default_rng(seed)
    probs_rand = np.zeros((len(y_val), n_classes), dtype=np.float64)
    sampled_cls = rng.choice(n_classes, size=len(y_val), p=priors)
    for i, c in enumerate(sampled_cls):
        probs_rand[i] = priors * 0.1
        probs_rand[i, c] += 1.0  # deterministically argmaxes sampled_cls while keeping non-zero prior scores
    probs_rand = probs_rand / probs_rand.sum(axis=1, keepdims=True)
    m_rand = compute_classification_metrics(y_val, probs_rand)
    g_rand = compute_group_level_metrics(val_df, y_val, probs_rand, seed=seed)
    results.append({
        "experiment_id": "BASE_STRATIFIED_RANDOM",
        "architecture": "stratified_random_baseline",
        "metrics": m_rand,
        "group_metrics": g_rand,
    })

    # 3. Color + border-contrast histogram feature classifier (train-fitted scaler + LogReg)
    def _extract_hist_features(df: pd.DataFrame) -> np.ndarray:
        feats = []
        for rel in df["canonical_relpath"]:
            p = (dataset_dir / str(rel)).resolve()
            with Image.open(p) as im:
                rgb = ImageOps.exif_transpose(im).convert("RGB").resize((128, 128), Image.Resampling.BILINEAR)
            arr = np.asarray(rgb, dtype=np.uint8)
            hsv = cv2.cvtColor(arr, cv2.COLOR_RGB2HSV)
            # 8 bins per channel for RGB + HSV = 48 features
            hist_parts = []
            for ch in range(3):
                h_rgb, _ = np.histogram(arr[:, :, ch], bins=8, range=(0, 256), density=True)
                h_hsv, _ = np.histogram(hsv[:, :, ch], bins=8, range=(0, 256 if ch > 0 else 180), density=True)
                hist_parts.extend([h_rgb, h_hsv])
            feats.append(np.concatenate(hist_parts))
        return np.asarray(feats, dtype=np.float64)

    X_tr = _extract_hist_features(train_df)
    X_va = _extract_hist_features(val_df)
    scaler = StandardScaler()
    X_tr_s = scaler.fit_transform(X_tr)
    X_va_s = scaler.transform(X_va)
    clf = LogisticRegression(max_iter=600, random_state=seed, class_weight="balanced")
    clf.fit(X_tr_s, y_train)
    probs_lr = clf.predict_proba(X_va_s)
    m_lr = compute_classification_metrics(y_val, probs_lr)
    g_lr = compute_group_level_metrics(val_df, y_val, probs_lr, seed=seed)
    results.append({
        "experiment_id": "BASE_COLOR_HIST_LOGREG",
        "architecture": "color_histogram_logreg",
        "metrics": m_lr,
        "group_metrics": g_lr,
    })
    return results


def compute_gradcam_overlay(
    model: torch.nn.Module,
    arch_name: str,
    pil_img: Image.Image,
    target_class_idx: int,
    *,
    input_size: int = 224,
    device: torch.device = torch.device("cpu"),
) -> Tuple[Image.Image, Dict[str, Any]]:
    """
    Computes validation Grad-CAM heatmap overlay and border-energy fraction
    (fraction of high activation sitting in the outer 15% border vs central 70%).
    """
    model.eval()
    target_layer = get_gradcam_target_layer(model, arch_name)
    activations: List[torch.Tensor] = []
    gradients: List[torch.Tensor] = []

    def fwd_hook(_mod, _inp, out):
        activations.append(out.detach())

    def bwd_hook(_mod, _grad_in, grad_out):
        gradients.append(grad_out[0].detach())

    h1 = target_layer.register_forward_hook(fwd_hook)
    h2 = target_layer.register_full_backward_hook(bwd_hook)
    try:
        padded = LetterboxPadResize(target_size=input_size)(pil_img)
        eval_t = build_eval_transform(target_size=input_size)(pil_img).unsqueeze(0).to(device)
        eval_t.requires_grad_(True)
        logits = model(eval_t)
        score = logits[0, target_class_idx]
        model.zero_grad()
        score.backward()

        act = activations[0][0]      # C x H x W
        grad = gradients[0][0]       # C x H x W
        weights = grad.mean(dim=(1, 2), keepdim=True)
        cam = F.relu((weights * act).sum(dim=0)).cpu().numpy()
        if cam.max() > 1e-8:
            cam = cam / cam.max()
        cam_resized = cv2.resize(cam, (input_size, input_size), interpolation=cv2.INTER_LINEAR)

        # Measure whether focus lands primarily on outer background border vs central body region
        b = int(round(0.15 * input_size))
        total_e = float(cam_resized.sum()) + 1e-8
        center_e = float(cam_resized[b : input_size - b, b : input_size - b].sum())
        border_frac = round(1.0 - (center_e / total_e), 4)

        heat_bgr = cv2.applyColorMap(np.uint8(255 * cam_resized), cv2.COLORMAP_JET)
        heat_rgb = cv2.cvtColor(heat_bgr, cv2.COLOR_BGR2RGB)
        base_rgb = np.asarray(padded, dtype=np.uint8)
        blended = np.clip(0.58 * base_rgb + 0.42 * heat_rgb, 0, 255).astype(np.uint8)
        return Image.fromarray(blended, mode="RGB"), {"border_attention_fraction": border_frac}
    finally:
        h1.remove()
        h2.remove()


def generate_gradcam_and_error_gallery(
    model: torch.nn.Module,
    arch_name: str,
    val_pred_df: pd.DataFrame,
    dataset_dir: Path,
    out_dir: Path,
    *,
    input_size: int = 224,
    device: torch.device = torch.device("cpu"),
) -> Dict[str, Any]:
    """
    Selects representative validation images (correct, incorrect, minority YHD, low confidence,
    and potential background-sensitive predictions), saves Grad-CAM gallery JPGs, and
    categorizes every validation error cleanly without modifying labels.
    """
    out_dir.mkdir(parents=True, exist_ok=True)
    df = val_pred_df.copy()
    picks: List[Tuple[str, pd.Series]] = []

    correct_rows = df[df["predicted_label"] == df["true_label"]]
    incorrect_rows = df[df["predicted_label"] != df["true_label"]]
    yhd_rows = df[df["true_label"] == "YELLOW_HEAD_DISEASE"]
    lowconf_rows = df.sort_values("max_confidence", ascending=True)

    for tag, sub, lim in (
        ("CORRECT", correct_rows, 2),
        ("MISCLASSIFIED", incorrect_rows, 4),
        ("MINORITY_YHD", yhd_rows, 2),
        ("LOW_CONFIDENCE", lowconf_rows, 2),
    ):
        for _, row in sub.head(lim).iterrows():
            picks.append((tag, row))

    gallery_records = []
    if picks:
        fig, axes = plt.subplots(len(picks), 2, figsize=(8, 3.2 * len(picks)))
        if len(picks) == 1:
            axes = np.array([axes])
        for row_idx, (tag, row) in enumerate(picks):
            img_path = (dataset_dir / str(row["canonical_relpath"])).resolve()
            with Image.open(img_path) as im:
                rgb = ImageOps.exif_transpose(im).convert("RGB")
            padded = LetterboxPadResize(target_size=input_size)(rgb)
            pred_idx = CANONICAL_CLASSES.index(str(row["predicted_label"]))
            overlay, cam_meta = compute_gradcam_overlay(
                model, arch_name, rgb, pred_idx, input_size=input_size, device=device
            )
            axes[row_idx, 0].imshow(padded)
            axes[row_idx, 0].set_title(
                f"{tag}: {row['sample_id']}\nTrue={row['true_label']} | Src={row['source_dataset_id'][:6]}",
                fontsize=8,
            )
            axes[row_idx, 0].axis("off")
            axes[row_idx, 1].imshow(overlay)
            axes[row_idx, 1].set_title(
                f"Pred={row['predicted_label']} ({row['max_confidence']:.2f})\nBorderAttn={cam_meta['border_attention_fraction']:.2f}",
                fontsize=8,
            )
            axes[row_idx, 1].axis("off")
            gallery_records.append({
                "category": tag,
                "sample_id": str(row["sample_id"]),
                "true_label": str(row["true_label"]),
                "predicted_label": str(row["predicted_label"]),
                "max_confidence": float(row["max_confidence"]),
                "source_dataset": str(row["source_dataset_id"]),
                "border_attention_fraction": cam_meta["border_attention_fraction"],
            })

        plt.tight_layout()
        gallery_path = out_dir / "gradcam_validation_examples.png"
        plt.savefig(gallery_path, dpi=140)
        plt.close(fig)

    # Categorize ALL validation errors systematically
    err_rows = []
    for _, row in incorrect_rows.iterrows():
        t_lbl = str(row["true_label"])
        p_lbl = str(row["predicted_label"])
        src = str(row["source_dataset_id"])
        likely_causes: List[str] = []
        if t_lbl in {"BLACK_GILL", "WSSV"} and p_lbl == "BLACK_GILL_AND_WSSV":
            likely_causes.append("MULTIPLE_CONDITIONS_OR_BLUE_TRAY_SHORTCUT")
        elif t_lbl == "BLACK_GILL_AND_WSSV" and p_lbl in {"BLACK_GILL", "WSSV"}:
            likely_causes.append("COOCCURRENCE_SINGLE_CONDITION_CONFUSION")
        elif t_lbl == "YELLOW_HEAD_DISEASE" or p_lbl == "YELLOW_HEAD_DISEASE":
            likely_causes.append("SEVERE_MINORITY_IMBALANCE_AND_SOURCE_CONFOUNDING")
        if src == "ShrimpDiseaseImageBD_v3" and p_lbl == "YELLOW_HEAD_DISEASE":
            likely_causes.append("CROSS_SOURCE_SPECIES_DOMAIN_MISMATCH")
        if not likely_causes:
            likely_causes.append("AMBIGUOUS_VISUAL_SYMPTOMS_OR_BACKGROUND_CUE")
        err_rows.append({
            "sample_id": str(row["sample_id"]),
            "source_dataset": src,
            "true_label": t_lbl,
            "predicted_label": p_lbl,
            "max_confidence": float(row["max_confidence"]),
            "assigned_causes": "|".join(likely_causes),
        })
    pd.DataFrame(err_rows).to_csv(out_dir / "validation_error_analysis.csv", index=False)

    return {
        "total_validation_errors": int(len(err_rows)),
        "gallery_samples": gallery_records,
        "cause_counts": dict(Counter(c for r in err_rows for c in r["assigned_causes"].split("|"))),
    }


def benchmark_model_inference_latency(
    model: torch.nn.Module,
    *,
    input_size: int = 224,
    batch_sizes: Sequence[int] = (1, 16),
    warmup_iters: int = 10,
    measure_iters: int = 60,
    device_str: str = "cpu",
) -> Dict[str, Any]:
    """Benchmarks median/p95 inference latency & throughput on verified compute device."""
    model.eval()
    dev = torch.device(device_str)
    model_on_dev = model.to(dev)
    stats: Dict[str, Any] = {"device": device_str, "input_size": int(input_size), "batches": {}}

    for bs in batch_sizes:
        x = torch.randn(bs, 3, input_size, input_size, device=dev)
        with torch.no_grad():
            for _ in range(warmup_iters):
                _ = model_on_dev(x)
            lat_ms: List[float] = []
            for _ in range(measure_iters):
                t0 = time.perf_counter()
                _ = model_on_dev(x)
                t1 = time.perf_counter()
                lat_ms.append((t1 - t0) * 1000.0)
        med = float(np.median(lat_ms))
        p95 = float(np.percentile(lat_ms, 95))
        throughput = float((bs * 1000.0) / max(1e-6, med))
        stats["batches"][f"batch_{bs}"] = {
            "median_ms": round(med, 3),
            "p95_ms": round(p95, 3),
            "mean_ms": round(float(np.mean(lat_ms)), 3),
            "throughput_imgs_per_sec": round(throughput, 2),
        }
    return stats


def generate_experiment_plots(
    *,
    plots_dir: Path,
    results_df: pd.DataFrame,
    best_history_df: pd.DataFrame,
    best_val_metrics: Dict[str, Any],
    best_calibration: Dict[str, Any],
    best_risk_coverage: List[Dict[str, Any]],
    best_probs: np.ndarray,
    best_y_true: np.ndarray,
    val_df: pd.DataFrame,
    train_df: pd.DataFrame,
) -> List[str]:
    """Generates actual measurement plots from Phase 4D.5.2 experiment outputs."""
    plots_dir.mkdir(parents=True, exist_ok=True)
    created: List[str] = []

    def _save(fig, name: str) -> None:
        out_p = plots_dir / name
        fig.tight_layout()
        fig.savefig(out_p, dpi=140)
        plt.close(fig)
        created.append(name)

    # 1. Training curves (loss, acc, macro_f1)
    if len(best_history_df) > 0:
        fig, axes = plt.subplots(1, 3, figsize=(14, 4))
        ep = best_history_df["global_epoch"]
        axes[0].plot(ep, best_history_df["train_loss"], label="Train Loss")
        axes[0].plot(ep, best_history_df["val_loss"], label="Val Loss")
        axes[0].set_title("Loss Curve")
        axes[0].set_xlabel("Epoch")
        axes[0].legend()

        axes[1].plot(ep, best_history_df["train_accuracy"], label="Train Acc")
        axes[1].plot(ep, best_history_df["val_accuracy"], label="Val Acc")
        axes[1].set_title("Accuracy Curve")
        axes[1].set_xlabel("Epoch")
        axes[1].legend()

        axes[2].plot(ep, best_history_df["val_macro_f1"], label="Val Macro F1", color="darkgreen")
        axes[2].plot(ep, best_history_df["val_balanced_accuracy"], label="Val Bal Acc", color="teal")
        axes[2].set_title("Validation Macro F1 & Balanced Acc")
        axes[2].set_xlabel("Epoch")
        axes[2].legend()
        _save(fig, "best_candidate_training_curves.png")

    # 2. Experiment Macro F1 Comparison Bar Chart
    dis_df = results_df[results_df["target_task"] == "disease_5class"].copy()
    if len(dis_df) > 0:
        fig, ax = plt.subplots(figsize=(10, max(4, 0.45 * len(dis_df))))
        y_pos = np.arange(len(dis_df))
        ax.barh(y_pos, dis_df["val_macro_f1"].fillna(0.0), color="#247653")
        ax.set_yticks(y_pos)
        ax.set_yticklabels(dis_df["experiment_id"], fontsize=8)
        ax.set_xlabel("Validation Macro F1")
        ax.set_xlim(0.0, 1.0)
        ax.set_title("Phase 4D.5.2 Experiment Comparison (Validation Macro F1)")
        ax.invert_yaxis()
        _save(fig, "architecture_and_experiment_comparison.png")

    # 3. Validation Confusion Matrix
    cm = np.asarray(best_val_metrics["confusion_matrix"], dtype=np.int64)
    fig, ax = plt.subplots(figsize=(7, 6))
    im = ax.imshow(cm, cmap="Blues")
    ax.set_xticks(range(len(CANONICAL_CLASSES)))
    ax.set_yticks(range(len(CANONICAL_CLASSES)))
    short_labels = ["HEALTHY", "WSSV", "BLACK_GILL", "YHD", "BG+WSSV"]
    ax.set_xticklabels(short_labels, rotation=25, ha="right", fontsize=9)
    ax.set_yticklabels(short_labels, fontsize=9)
    for r in range(cm.shape[0]):
        for c in range(cm.shape[1]):
            ax.text(c, r, str(cm[r, c]), ha="center", va="center", color="white" if cm[r, c] > cm.max() / 2 else "black")
    ax.set_xlabel("Predicted Class")
    ax.set_ylabel("True Source Label")
    ax.set_title("Best Candidate Validation Confusion Matrix (n=325)")
    fig.colorbar(im, ax=ax)
    _save(fig, "validation_confusion_matrix.png")

    # 4. Per-class P / R / F1 bar plot
    per_cls = best_val_metrics["per_class"]
    fig, ax = plt.subplots(figsize=(9, 4.5))
    x = np.arange(len(CANONICAL_CLASSES))
    w = 0.25
    precs = [per_cls[c]["precision"] or 0.0 for c in CANONICAL_CLASSES]
    recs = [per_cls[c]["recall"] or 0.0 for c in CANONICAL_CLASSES]
    f1s = [per_cls[c]["f1"] or 0.0 for c in CANONICAL_CLASSES]
    ax.bar(x - w, precs, w, label="Precision")
    ax.bar(x, recs, w, label="Recall")
    ax.bar(x + w, f1s, w, label="F1")
    ax.set_xticks(x)
    ax.set_xticklabels(short_labels)
    ax.set_ylim(0, 1.08)
    ax.set_title("Best Candidate Per-Class Validation Metrics")
    ax.legend()
    _save(fig, "per_class_metrics.png")

    # 5. Source-by-Class Train+Val Distribution
    comb = pd.concat([train_df, val_df], ignore_index=True)
    ct = pd.crosstab(comb["canonical_label"], comb["source_dataset_id"]).reindex(CANONICAL_CLASSES).fillna(0)
    fig, ax = plt.subplots(figsize=(8, 4.5))
    ct.plot(kind="bar", stacked=True, ax=ax, color=["#1f77b4", "#ff7f0e"])
    ax.set_xticklabels(short_labels, rotation=15)
    ax.set_ylabel("Genuine Images (Train + Val)")
    ax.set_title("Source-by-Class Distribution (Showing Single-Source Confounding)")
    _save(fig, "source_by_class_distribution.png")

    # 6. Calibration Reliability Diagram + Confidence Distribution + Risk Coverage
    fig, axes = plt.subplots(1, 3, figsize=(14, 4.2))
    bins = [b for b in best_calibration["reliability_bins"] if b["count"] > 0]
    if bins:
        axes[0].plot([0, 1], [0, 1], "k--", label="Perfect")
        axes[0].plot([b["mean_confidence"] for b in bins], [b["empirical_accuracy"] for b in bins], "o-", color="#247653", label=f"ECE={best_calibration['expected_calibration_error']:.3f}")
        axes[0].set_title("Reliability Diagram (Uncalibrated)")
        axes[0].set_xlabel("Confidence")
        axes[0].set_ylabel("Accuracy")
        axes[0].legend()

    confs = np.max(best_probs, axis=1)
    corr = (np.argmax(best_probs, axis=1) == best_y_true)
    axes[1].hist([confs[corr], confs[~corr]], bins=12, stacked=True, label=["Correct", "Incorrect"], color=["#2ca02c", "#d62728"])
    axes[1].set_title("Confidence Distribution")
    axes[1].set_xlabel("Max Softmax Probability")
    axes[1].legend()

    covs = [r["coverage"] for r in best_risk_coverage if r["selective_accuracy"] is not None]
    errs = [r["selective_risk_error"] for r in best_risk_coverage if r["selective_risk_error"] is not None]
    if covs:
        axes[2].plot(covs, errs, "s-", color="#b45309")
        axes[2].set_title("Risk-Coverage Curve")
        axes[2].set_xlabel("Coverage")
        axes[2].set_ylabel("Selective Error Rate")
    _save(fig, "calibration_confidence_and_risk_coverage.png")

    # 7. Latency & Model Size Comparison across neural models
    neural_df = results_df[results_df["cpu_median_ms_b1"].notna()].copy()
    if len(neural_df) > 0:
        fig, axes = plt.subplots(1, 2, figsize=(11, 4.2))
        y_pos = np.arange(len(neural_df))
        axes[0].barh(y_pos, neural_df["cpu_median_ms_b1"], color="#3b82f6")
        axes[0].set_yticks(y_pos)
        axes[0].set_yticklabels(neural_df["experiment_id"], fontsize=7)
        axes[0].set_xlabel("CPU Batch-1 Median Latency (ms)")
        axes[0].set_title("Inference Latency")
        axes[0].invert_yaxis()

        axes[1].barh(y_pos, neural_df["artifact_size_mb"].fillna(0.0), color="#6366f1")
        axes[1].set_yticks(y_pos)
        axes[1].set_yticklabels(neural_df["experiment_id"], fontsize=7)
        axes[1].set_xlabel("Model Weights Size (MB)")
        axes[1].set_title("Model Artifact Size")
        axes[1].invert_yaxis()
        _save(fig, "latency_and_model_size_comparison.png")

    return created
