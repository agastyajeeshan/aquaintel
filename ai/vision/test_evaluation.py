"""
AquaIntel — One-Shot Accelerated Independent Evaluation on Frozen Test Partition
Evaluates the finalized frozen ResNet-18 model ONCE against splits/test.csv (n=325)
with strict SHA-256 verification and zero tuning, retraining, or calibration updates.
"""

from __future__ import annotations

import json
import time
from datetime import datetime, timezone
from pathlib import Path
from typing import Any, Dict

import matplotlib
matplotlib.use("Agg")
import matplotlib.pyplot as plt
import numpy as np
import pandas as pd
import torch
from torch.utils.data import DataLoader

from .artifact_manager import VisionResearchInferenceLoader
from .calibration import compute_calibration_diagnostics
from .config import CANONICAL_CLASSES, DEFAULT_ARTIFACTS_ROOT, DEFAULT_DATASET_DIR, GOVERNANCE_CLASSIFICATIONS
from .dataset import PrawnDiseaseDataset, load_partition_manifest, verify_phase4d51_dataset_integrity
from .evaluate import benchmark_model_inference_latency
from .metrics import (
    compute_classification_metrics,
    compute_group_level_metrics,
    compute_stratified_subevaluations,
)
from .transforms import build_eval_transform
from .uncertainty import classify_prediction_uncertainty, evaluate_risk_coverage


def _plot_test_confusion_matrix(cm: np.ndarray, classes: list[str], out_path: Path) -> None:
    out_path.parent.mkdir(parents=True, exist_ok=True)
    fig, ax = plt.subplots(figsize=(7, 6))
    im = ax.imshow(cm, cmap="Blues")
    short = [
        c.replace("YELLOW_HEAD_DISEASE", "YHD").replace("BLACK_GILL_AND_WSSV", "BG+WSSV")
        for c in classes
    ]
    ax.set_xticks(range(len(classes)))
    ax.set_yticks(range(len(classes)))
    ax.set_xticklabels(short, rotation=25, ha="right", fontsize=8)
    ax.set_yticklabels(short, fontsize=8)
    thresh = cm.max() / 2.0 if cm.max() > 0 else 0.5
    for i in range(cm.shape[0]):
        for j in range(cm.shape[1]):
            ax.text(
                j,
                i,
                str(int(cm[i, j])),
                ha="center",
                va="center",
                color="white" if cm[i, j] > thresh else "black",
                fontsize=9,
            )
    ax.set_xlabel("Predicted Class")
    ax.set_ylabel("True Source Label")
    ax.set_title("Frozen Independent Test Set Confusion Matrix (n=325)")
    fig.colorbar(im, ax=ax)
    fig.tight_layout()
    fig.savefig(out_path, dpi=140)
    plt.close(fig)


def run_independent_frozen_test_evaluation(
    *,
    dataset_dir: Path = DEFAULT_DATASET_DIR,
    artifacts_root: Path = DEFAULT_ARTIFACTS_ROOT,
    model_bundle_dir: Path | None = None,
    force: bool = False,
) -> Dict[str, Any]:
    root = Path(artifacts_root).resolve()
    report_path = root / "reports" / "independent_test_evaluation.json"
    if report_path.exists() and not force:
        return json.loads(report_path.read_text(encoding="utf-8"))

    bundle_dir = Path(model_bundle_dir or (root / "models" / "aquaintel_cv_resnet18_v1")).resolve()
    loader = VisionResearchInferenceLoader(bundle_dir, verify_integrity=True, device="cpu")
    model = loader.model
    model.eval()
    target_size = int(loader.prep_config.get("target_size", 224))
    classes = list(loader.class_mapping.get("classes", CANONICAL_CLASSES))

    # Verify dataset integrity & load frozen test partition ONCE
    integrity = verify_phase4d51_dataset_integrity(dataset_dir, verify_checksums=True)
    test_df = load_partition_manifest(
        "test",
        dataset_dir=dataset_dir,
        verify_integrity=False,
        verify_image_files=True,
        allow_frozen_test_eval=True,
    )
    if len(test_df) != 325:
        raise RuntimeError(f"Expected 325 frozen test images, got {len(test_df)}")

    eval_tf = build_eval_transform(target_size=target_size)
    test_ds = PrawnDiseaseDataset(
        test_df,
        dataset_dir,
        plain_transform=eval_tf,
        target_task="disease_5class",
        class_names=classes,
        cache_max_dim=None,
    )
    test_loader = DataLoader(test_ds, batch_size=32, shuffle=False, num_workers=0)

    probs_list = []
    targets_list = []
    t_eval_start = time.perf_counter()
    with torch.no_grad():
        for inputs, targets, _ in test_loader:
            logits = model(inputs)
            probs = torch.softmax(logits, dim=1).cpu().numpy()
            probs_list.append(probs)
            targets_list.append(targets.cpu().numpy())
    eval_wall_seconds = round(time.perf_counter() - t_eval_start, 3)

    test_probs = np.concatenate(probs_list, axis=0)
    test_y_true = np.concatenate(targets_list, axis=0)
    test_metrics = compute_classification_metrics(test_y_true, test_probs, class_names=classes)
    group_metrics = compute_group_level_metrics(test_df, test_y_true, test_probs, class_names=classes)
    stratified = compute_stratified_subevaluations(test_df, test_y_true, test_probs, class_names=classes)
    calibration = compute_calibration_diagnostics(test_y_true, test_probs)
    risk_cov = evaluate_risk_coverage(test_y_true, test_probs)
    latency_stats = benchmark_model_inference_latency(
        model, input_size=target_size, batch_sizes=(1, 16), warmup_iters=5, measure_iters=30, device_str="cpu"
    )

    pred_idxs = np.argmax(test_probs, axis=1)
    pred_rows = []
    unc_counts: Dict[str, int] = {}
    for i in range(len(test_df)):
        row = test_df.iloc[i]
        p_vec = test_probs[i]
        unc_st, max_c, norm_e = classify_prediction_uncertainty(p_vec)
        unc_counts[unc_st] = unc_counts.get(unc_st, 0) + 1
        rec_out: Dict[str, Any] = {
            "sample_id": str(row["sample_id"]),
            "group_id": str(row["group_id"]),
            "source_dataset_id": str(row["source_dataset_id"]),
            "species_normalized": str(row["species_normalized"]),
            "canonical_relpath": str(row["canonical_relpath"]),
            "true_label": classes[int(test_y_true[i])],
            "predicted_label": classes[int(pred_idxs[i])],
            "correct": bool(pred_idxs[i] == test_y_true[i]),
            "max_confidence": max_c,
            "normalized_entropy": norm_e,
            "uncertainty_status": unc_st,
        }
        for c_i, c_name in enumerate(classes):
            rec_out[f"prob_{c_name.lower()}"] = round(float(p_vec[c_i]), 5)
        pred_rows.append(rec_out)

    pred_csv = root / "predictions" / "test_predictions.csv"
    pred_csv.parent.mkdir(parents=True, exist_ok=True)
    pd.DataFrame(pred_rows).to_csv(pred_csv, index=False)

    cm_plot_path = root / "plots" / "test_confusion_matrix.png"
    _plot_test_confusion_matrix(
        np.array(test_metrics["confusion_matrix"], dtype=np.int64),
        classes,
        cm_plot_path,
    )

    val_summary_path = root / "validation_metrics.json"
    val_metrics = json.loads(val_summary_path.read_text(encoding="utf-8")) if val_summary_path.exists() else {}

    out = {
        "evaluation_protocol": "ONE_SHOT_FROZEN_TEST_EVALUATION",
        "evaluated_at_utc": datetime.now(timezone.utc).isoformat(),
        "model_bundle_dir": str(bundle_dir),
        "model_id": loader.model_config.get("model_id"),
        "model_version": loader.model_config.get("model_version"),
        "architecture": loader.model_config.get("architecture"),
        "weights_sha256": loader.model_config.get("weights_sha256"),
        "preprocessing_config": loader.prep_config,
        "dataset_integrity": {
            "dataset_version_id": integrity["dataset_version_id"],
            "checksums_sha256_digest": integrity["checksums_sha256_digest"],
            "test_samples_evaluated": int(len(test_df)),
            "test_groups_evaluated": int(test_df["group_id"].nunique()),
        },
        "zero_tuning_after_test_guarantee": True,
        "eval_batch_wall_clock_seconds": eval_wall_seconds,
        "test_metrics": test_metrics,
        "group_level_metrics": group_metrics,
        "stratified_subevaluations": stratified,
        "calibration_diagnostics": calibration,
        "risk_coverage": risk_cov,
        "uncertainty_status_counts": unc_counts,
        "latency_cpu": latency_stats,
        "validation_vs_test_comparison": {
            "validation_accuracy": val_metrics.get("accuracy"),
            "test_accuracy": test_metrics.get("accuracy"),
            "validation_macro_f1": val_metrics.get("macro_f1"),
            "test_macro_f1": test_metrics.get("macro_f1"),
            "validation_balanced_accuracy": val_metrics.get("balanced_accuracy"),
            "test_balanced_accuracy": test_metrics.get("balanced_accuracy"),
        },
        "artifacts_written": {
            "report_json": str(report_path),
            "predictions_csv": str(pred_csv),
            "confusion_matrix_png": str(cm_plot_path),
        },
        "governance_classifications": GOVERNANCE_CLASSIFICATIONS,
    }
    report_path.parent.mkdir(parents=True, exist_ok=True)
    report_path.write_text(json.dumps(out, indent=2), encoding="utf-8")
    return out


if __name__ == "__main__":
    res = run_independent_frozen_test_evaluation()
    print(json.dumps({
        "test_samples": res["dataset_integrity"]["test_samples_evaluated"],
        "test_accuracy": res["test_metrics"]["accuracy"],
        "test_macro_f1": res["test_metrics"]["macro_f1"],
        "test_balanced_accuracy": res["test_metrics"]["balanced_accuracy"],
        "group_macro_f1": res["group_level_metrics"]["metrics"]["macro_f1"],
        "cpu_median_ms_b1": res["latency_cpu"]["batches"]["batch_1"]["median_ms"],
        "validation_vs_test": res["validation_vs_test_comparison"],
    }, indent=2))
