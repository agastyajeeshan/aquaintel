"""
AquaIntel — Phase 4D.5.2 Staged Transfer Learning Trainer & Experiment Orchestrator
Reproducible CLI & library supporting staged freeze/unfreeze fine-tuning, resumable
checkpoints, NaN checks, early stopping, immutable safetensors artifact publishing,
isolated governance registry integration, and benchmark orchestration.
"""

from __future__ import annotations

import argparse
import fcntl
import hashlib
import json
import math
import os
import platform
import random
import signal
import sys
import time
import uuid
from datetime import datetime, timezone
from pathlib import Path
from typing import Any, Callable, Dict, List, Optional, Sequence, Tuple

import numpy as np
import pandas as pd
from PIL import Image
import torch
from torch.utils.data import DataLoader

REPO_ROOT = Path(__file__).resolve().parent.parent.parent
if str(REPO_ROOT) not in sys.path:
    sys.path.insert(0, str(REPO_ROOT))
if str(REPO_ROOT / "backend") not in sys.path:
    sys.path.insert(0, str(REPO_ROOT / "backend"))

from ai.data_ops.image_loader import compute_file_sha256
from .architectures import build_classifier, set_trainable_stage
from .artifact_manager import VisionResearchInferenceLoader, publish_immutable_vision_artifact
from .calibration import compute_calibration_diagnostics
from .config import (
    CANONICAL_CLASSES,
    DEFAULT_ARTIFACTS_ROOT,
    DEFAULT_DATASET_DIR,
    DEFAULT_PRETRAINED_CACHE,
    GOVERNANCE_CLASSIFICATIONS,
    RESEARCH_DISCLAIMER,
    TrainingConfig,
    select_compute_device,
    set_deterministic_seed,
)
from .dataset import (
    PrawnDiseaseDataset,
    load_partition_manifest,
    verify_phase4d51_dataset_integrity,
)
from .evaluate import (
    benchmark_model_inference_latency,
    evaluate_non_neural_baselines,
    generate_experiment_plots,
    generate_gradcam_and_error_gallery,
)
from .experiment_registry import register_cv_experiment_in_isolated_registry
from .losses import build_criterion, build_training_sampler
from .metrics import (
    compute_classification_metrics,
    compute_group_level_metrics,
    compute_stratified_subevaluations,
)
from .roi import (
    audit_deployable_roi_lesion_coverage,
    crop_deployable_roi,
    crop_oracle_union_roi,
)
from .shortcut_analysis import compute_confounding_analysis, make_background_only_image
from .transforms import (
    build_eval_transform,
    build_preprocessing_config_dict,
    build_train_transform,
)
from .uncertainty import classify_prediction_uncertainty, evaluate_risk_coverage


def _state_dict_sha256(model: torch.nn.Module) -> str:
    """Computes a deterministic SHA-256 digest over all parameter tensors in state_dict."""
    sha = hashlib.sha256()
    state = model.state_dict()
    for name in sorted(state.keys()):
        tensor = state[name].detach().cpu().contiguous()
        sha.update(name.encode("utf-8"))
        sha.update(tensor.numpy().tobytes())
    return sha.hexdigest()


def _atomic_torch_save(payload: Dict[str, Any], dest_path: Path) -> None:
    """Atomically writes a PyTorch checkpoint using a temp file and os.replace."""
    dest_path.parent.mkdir(parents=True, exist_ok=True)
    tmp_path = dest_path.parent / f".tmp_{uuid.uuid4().hex}_{dest_path.name}"
    try:
        torch.save(payload, tmp_path)
        os.replace(tmp_path, dest_path)
    finally:
        if tmp_path.exists():
            tmp_path.unlink(missing_ok=True)


def _atomic_text_write(content: str, dest_path: Path) -> None:
    """Atomically writes text/JSON/CSV files via temporary sibling + os.replace."""
    dest_path.parent.mkdir(parents=True, exist_ok=True)
    tmp_path = dest_path.parent / f".tmp_{uuid.uuid4().hex}_{dest_path.name}"
    try:
        tmp_path.write_text(content, encoding="utf-8")
        os.replace(tmp_path, dest_path)
    finally:
        if tmp_path.exists():
            tmp_path.unlink(missing_ok=True)


def _atomic_csv_write(df: pd.DataFrame, dest_path: Path) -> None:
    _atomic_text_write(df.to_csv(index=False), dest_path)


def _capture_rng_state() -> Dict[str, Any]:
    return {
        "python_rng": random.getstate(),
        "numpy_rng": np.random.get_state(),
        "torch_rng": torch.get_rng_state(),
    }


def _restore_rng_state(rng_payload: Optional[Dict[str, Any]]) -> bool:
    if not isinstance(rng_payload, dict):
        return False
    try:
        if "python_rng" in rng_payload:
            random.setstate(rng_payload["python_rng"])
        if "numpy_rng" in rng_payload:
            np.random.set_state(rng_payload["numpy_rng"])
        if "torch_rng" in rng_payload:
            torch.set_rng_state(rng_payload["torch_rng"])
        return True
    except Exception:
        return False


def _roi_hook_for_mode(roi_mode: str) -> Optional[Callable[[Image.Image, Dict[str, Any]], Image.Image]]:
    rm = roi_mode.lower().strip()
    if rm == "full_image":
        return None
    if rm == "deployable_roi":
        return crop_deployable_roi
    if rm == "oracle_union_roi":
        return crop_oracle_union_roi
    if rm == "bg_only_border":
        return lambda img, rec=None: make_background_only_image(img)
    raise ValueError(f"Unsupported roi_mode '{roi_mode}'")


def _evaluate_loader(
    model: torch.nn.Module,
    loader: DataLoader,
    criterion: torch.nn.Module,
    device: torch.device,
) -> Tuple[float, np.ndarray, np.ndarray, List[str]]:
    model.eval()
    total_loss = 0.0
    total_n = 0
    all_probs: List[np.ndarray] = []
    all_targets: List[np.ndarray] = []
    all_sids: List[str] = []

    with torch.no_grad():
        for inputs, targets, sids in loader:
            inputs = inputs.to(device)
            targets = targets.to(device)
            logits = model(inputs)
            loss = criterion(logits, targets)
            bs = int(targets.shape[0])
            total_loss += float(loss.item()) * bs
            total_n += bs
            probs = torch.softmax(logits, dim=1).cpu().numpy()
            all_probs.append(probs)
            all_targets.append(targets.cpu().numpy())
            all_sids.extend(list(sids))

    mean_loss = total_loss / max(1, total_n)
    return mean_loss, np.vstack(all_probs), np.concatenate(all_targets), all_sids


def run_single_experiment(
    config: TrainingConfig,
    *,
    train_df: pd.DataFrame,
    val_df: pd.DataFrame,
    dataset_dir: Path = DEFAULT_DATASET_DIR,
    experiment_dir: Optional[Path] = None,
    class_names: Optional[Sequence[str]] = None,
    resume_checkpoint: Optional[Path] = None,
    device_override: Optional[str] = None,
    cache_max_dim: Optional[int] = 320,
    save_model_artifacts: bool = True,
    shared_pil_cache: Optional[Dict[str, Image.Image]] = None,
    dataset_integrity_meta: Optional[Dict[str, Any]] = None,
) -> Dict[str, Any]:
    """
    Executes one reproducible, staged transfer-learning experiment with early stopping,
    NaN detection, initial/final weight checksum logging, checkpointing, and rich validation metrics.
    """
    set_deterministic_seed(config.seed)
    t_start = time.perf_counter()
    classes = list(class_names or (["TigerShrimpBD_v1", "ShrimpDiseaseImageBD_v3"] if config.target_task == "source_2class" else CANONICAL_CLASSES))
    num_classes = len(classes)

    dev_info = select_compute_device(prefer_mps=True)
    device_str = device_override or dev_info["device"]
    device = torch.device(device_str)
    if device_str == "cpu":
        torch.set_num_threads(min(4, os.cpu_count() or 4))

    exp_dir = Path(experiment_dir or (DEFAULT_ARTIFACTS_ROOT / "experiments" / config.experiment_id)).resolve()
    ckpt_dir = exp_dir / "checkpoints"
    ckpt_dir.mkdir(parents=True, exist_ok=True)
    (exp_dir / "training_config.yaml").write_text(config.to_yaml_text(), encoding="utf-8")

    roi_hook = _roi_hook_for_mode(config.roi_mode)
    train_transform = build_train_transform(target_size=config.input_size, augmentation_mode=config.augmentation_mode)
    eval_transform = build_eval_transform(target_size=config.input_size)

    train_ds = PrawnDiseaseDataset(
        train_df,
        dataset_dir,
        transform=train_transform,
        target_task=config.target_task,
        class_names=classes,
        roi_extractor=roi_hook,
        cache_max_dim=cache_max_dim,
        shared_pil_cache=shared_pil_cache,
    )
    val_ds = PrawnDiseaseDataset(
        val_df,
        dataset_dir,
        plain_transform=eval_transform,
        target_task=config.target_task,
        class_names=classes,
        roi_extractor=roi_hook,
        cache_max_dim=cache_max_dim,
        shared_pil_cache=shared_pil_cache,
    )

    sampler, sample_exposure = build_training_sampler(
        train_df, train_ds.labels, sampler_type=config.sampler_type, seed=config.seed
    )
    gen = torch.Generator()
    gen.manual_seed(config.seed)
    train_loader = DataLoader(
        train_ds,
        batch_size=config.batch_size,
        shuffle=(sampler is None),
        sampler=sampler,
        num_workers=config.num_workers,
        generator=gen if sampler is None else None,
    )
    val_loader = DataLoader(
        val_ds,
        batch_size=config.batch_size,
        shuffle=False,
        num_workers=config.num_workers,
    )

    model, model_info = build_classifier(
        config.architecture,
        num_classes=num_classes,
        pretrained=config.pretrained,
        dropout=config.dropout,
    )
    model = model.to(device)
    initial_weights_sha = _state_dict_sha256(model)

    criterion, loss_class_weights = build_criterion(
        config.loss_type, train_ds.labels, num_classes=num_classes, device=device
    )

    # Optionally resume checkpoint with full compatibility checks
    start_global_epoch = 0
    best_val_macro_f1 = -1.0
    best_val_bal_acc = -1.0
    best_epoch = 0
    best_state_dict: Optional[Dict[str, torch.Tensor]] = None
    history_rows: List[Dict[str, Any]] = []
    resume_payload: Optional[Dict[str, Any]] = None
    recovery_info: Dict[str, Any] = {"resumed": False}

    if resume_checkpoint is not None and Path(resume_checkpoint).exists():
        payload = torch.load(Path(resume_checkpoint), map_location=device, weights_only=False)
        saved_cfg = payload.get("config", {})
        for req_k in ("architecture", "target_task", "loss_type", "sampler_type", "roi_mode", "seed"):
            if str(saved_cfg.get(req_k)) != str(getattr(config, req_k)):
                raise RuntimeError(
                    f"Checkpoint mismatch on '{req_k}': checkpoint={saved_cfg.get(req_k)!r} != config={getattr(config, req_k)!r}"
                )
        if dataset_integrity_meta is not None and "dataset_version_id" in payload:
            if payload["dataset_version_id"] != dataset_integrity_meta.get("dataset_version_id") or (
                payload.get("dataset_checksum") and payload["dataset_checksum"] != dataset_integrity_meta.get("checksums_sha256_digest")
            ):
                raise RuntimeError("Checkpoint dataset version/checksum mismatch.")

        model.load_state_dict(payload["model_state_dict"], strict=True)
        start_global_epoch = int(payload.get("global_epoch", 0))
        best_val_macro_f1 = float(payload.get("best_val_macro_f1", -1.0))
        best_val_bal_acc = float(payload.get("best_val_bal_acc", -1.0))
        best_epoch = int(payload.get("best_epoch", 0))
        history_rows = list(payload.get("history_rows", []))

        best_ckpt_path = ckpt_dir / "best_checkpoint.pt"
        if "best_state_dict" in payload and payload["best_state_dict"] is not None:
            best_state_dict = payload["best_state_dict"]
        elif best_ckpt_path.exists():
            best_payload = torch.load(best_ckpt_path, map_location="cpu", weights_only=False)
            best_state_dict = best_payload.get("model_state_dict")

        rng_restored = _restore_rng_state(payload.get("rng_state"))
        resume_payload = payload
        recovery_info = {
            "resumed": True,
            "checkpoint_path": str(resume_checkpoint),
            "resumed_from_epoch": start_global_epoch,
            "best_epoch_prior": best_epoch,
            "best_val_macro_f1_prior": round(best_val_macro_f1, 4),
            "optimizer_state_available": "optimizer_state_dict" in payload,
            "scheduler_state_available": "scheduler_state_dict" in payload,
            "rng_state_restored": rng_restored,
            "dataset_checksum_in_ckpt": payload.get("dataset_checksum", "PRE_UPGRADE_CHECKPOINT_VALIDATED_ON_RELOAD"),
        }
        print(
            f"[RECOVERY] Resuming {config.experiment_id} ({config.architecture}) from epoch {start_global_epoch}, "
            f"prior_best_f1={best_val_macro_f1:.4f}, opt={recovery_info['optimizer_state_available']}, "
            f"sched={recovery_info['scheduler_state_available']}, rng={rng_restored}",
            flush=True,
        )

    # Graceful signal flag for interruption safety
    stop_flag = {"requested": False, "signal": None}
    prev_sigint = signal.getsignal(signal.SIGINT)
    prev_sigterm = signal.getsignal(signal.SIGTERM)

    def _on_signal(signum, _frame):
        stop_flag["requested"] = True
        stop_flag["signal"] = int(signum)

    try:
        signal.signal(signal.SIGINT, _on_signal)
        signal.signal(signal.SIGTERM, _on_signal)
    except Exception:
        pass

    # Build stage schedule
    stages: List[Tuple[str, int, float]] = []
    if config.stage1_epochs > 0:
        stages.append(("stage1_head", config.stage1_epochs, config.stage1_lr))
    if config.stage2_epochs > 0:
        stages.append(("stage2_upper", config.stage2_epochs, config.stage2_lr))
    if config.stage3_epochs > 0:
        stages.append(("stage3_full", config.stage3_epochs, config.stage3_lr))
    if not stages:
        stages.append(("stage1_head", 1, config.stage1_lr))

    global_epoch = 0
    stage_summaries: List[Dict[str, Any]] = []
    nan_detected = False
    early_stopped = False
    stopped_reason = "COMPLETED_SCHEDULE"

    try:
        for stage_name, stage_epochs, lr in stages:
            stage_info = set_trainable_stage(model, config.architecture, stage_name)
            stage_summaries.append({"stage": stage_name, "lr": lr, "epochs_planned": stage_epochs, **stage_info})
            trainable_params = [p for p in model.parameters() if p.requires_grad]
            optimizer = torch.optim.AdamW(trainable_params, lr=lr, weight_decay=config.weight_decay)
            scheduler = torch.optim.lr_scheduler.CosineAnnealingLR(optimizer, T_max=max(1, stage_epochs), eta_min=lr * 0.1)
            epochs_no_improve = 0

            if resume_payload is not None and resume_payload.get("stage_name") == stage_name:
                if "optimizer_state_dict" in resume_payload:
                    try:
                        optimizer.load_state_dict(resume_payload["optimizer_state_dict"])
                        recovery_info["optimizer_state_restored"] = True
                    except Exception:
                        recovery_info["optimizer_state_restored"] = False
                if "scheduler_state_dict" in resume_payload:
                    try:
                        scheduler.load_state_dict(resume_payload["scheduler_state_dict"])
                        recovery_info["scheduler_state_restored"] = True
                    except Exception:
                        recovery_info["scheduler_state_restored"] = False
                epochs_no_improve = int(resume_payload.get("epochs_no_improve", 0))

            for ep_idx in range(stage_epochs):
                global_epoch += 1
                if global_epoch <= start_global_epoch:
                    if "scheduler_state_dict" not in (resume_payload or {}):
                        scheduler.last_epoch = ep_idx + 1
                    continue
                if stop_flag["requested"]:
                    stopped_reason = f"INTERRUPTED_SIGNAL_{stop_flag['signal']}"
                    break
                if (time.perf_counter() - t_start) > config.max_wall_clock_seconds:
                    stopped_reason = "WALL_CLOCK_BUDGET_REACHED"
                    break

                ep_t0 = time.perf_counter()
                model.train()
                tr_loss_sum = 0.0
                tr_correct = 0
                tr_total = 0

                for inputs, targets, _ in train_loader:
                    if stop_flag["requested"]:
                        stopped_reason = f"INTERRUPTED_SIGNAL_{stop_flag['signal']}"
                        break
                    inputs = inputs.to(device)
                    targets = targets.to(device)
                    optimizer.zero_grad()
                    logits = model(inputs)
                    loss = criterion(logits, targets)
                    if not torch.isfinite(loss):
                        nan_detected = True
                        stopped_reason = "NAN_OR_INF_LOSS_DETECTED"
                        break
                    loss.backward()
                    torch.nn.utils.clip_grad_norm_(trainable_params, max_norm=5.0)
                    optimizer.step()

                    bs = int(targets.shape[0])
                    tr_loss_sum += float(loss.item()) * bs
                    preds = torch.argmax(logits.detach(), dim=1)
                    tr_correct += int((preds == targets).sum().item())
                    tr_total += bs

                if nan_detected or stop_flag["requested"]:
                    break

                scheduler.step()
                cur_lr = float(optimizer.param_groups[0]["lr"])
                train_loss = tr_loss_sum / max(1, tr_total)
                train_acc = tr_correct / max(1, tr_total)

                val_loss, val_probs, val_y_true, _ = _evaluate_loader(model, val_loader, criterion, device)
                val_m = compute_classification_metrics(val_y_true, val_probs, class_names=classes)
                val_macro_f1 = float(val_m["macro_f1"] or 0.0)
                val_bal_acc = float(val_m["balanced_accuracy"] or 0.0)
                ep_dur = time.perf_counter() - ep_t0

                per_cls_rec = {c: val_m["per_class"][c]["recall"] for c in classes}
                history_rows.append({
                    "global_epoch": global_epoch,
                    "stage": stage_name,
                    "lr": round(cur_lr, 7),
                    "train_loss": round(train_loss, 5),
                    "val_loss": round(val_loss, 5),
                    "train_accuracy": round(train_acc, 4),
                    "val_accuracy": val_m["accuracy"],
                    "val_macro_f1": round(val_macro_f1, 4),
                    "val_balanced_accuracy": round(val_bal_acc, 4),
                    "epoch_duration_s": round(ep_dur, 3),
                    "device": device_str,
                    **{f"recall_{c.lower()}": per_cls_rec[c] for c in classes},
                })
                _atomic_csv_write(pd.DataFrame(history_rows), exp_dir / "training_history.csv")

                improved = (val_macro_f1 > best_val_macro_f1 + 1e-4) or (
                    abs(val_macro_f1 - best_val_macro_f1) <= 1e-4 and val_bal_acc > best_val_bal_acc
                )
                if improved:
                    best_val_macro_f1 = val_macro_f1
                    best_val_bal_acc = val_bal_acc
                    best_epoch = global_epoch
                    best_state_dict = {k: v.detach().cpu().clone() for k, v in model.state_dict().items()}
                    epochs_no_improve = 0
                    _atomic_torch_save({
                        "global_epoch": global_epoch,
                        "best_epoch": best_epoch,
                        "best_val_macro_f1": best_val_macro_f1,
                        "best_val_bal_acc": best_val_bal_acc,
                        "model_state_dict": best_state_dict,
                        "config": config.to_dict(),
                        "dataset_version_id": dataset_integrity_meta.get("dataset_version_id") if dataset_integrity_meta else None,
                        "dataset_checksum": dataset_integrity_meta.get("checksums_sha256_digest") if dataset_integrity_meta else None,
                    }, ckpt_dir / "best_checkpoint.pt")
                else:
                    epochs_no_improve += 1

                _atomic_torch_save({
                    "global_epoch": global_epoch,
                    "stage_name": stage_name,
                    "epochs_no_improve": epochs_no_improve,
                    "best_epoch": best_epoch,
                    "best_val_macro_f1": best_val_macro_f1,
                    "best_val_bal_acc": best_val_bal_acc,
                    "model_state_dict": {k: v.detach().cpu() for k, v in model.state_dict().items()},
                    "optimizer_state_dict": optimizer.state_dict(),
                    "scheduler_state_dict": scheduler.state_dict(),
                    "rng_state": _capture_rng_state(),
                    "history_rows": history_rows,
                    "config": config.to_dict(),
                    "dataset_version_id": dataset_integrity_meta.get("dataset_version_id") if dataset_integrity_meta else None,
                    "dataset_checksum": dataset_integrity_meta.get("checksums_sha256_digest") if dataset_integrity_meta else None,
                }, ckpt_dir / "last_checkpoint.pt")

                if epochs_no_improve >= config.early_stopping_patience:
                    early_stopped = True
                    stopped_reason = f"EARLY_STOPPED_{stage_name.upper()}"
                    break

            if nan_detected or stop_flag["requested"] or stopped_reason == "WALL_CLOCK_BUDGET_REACHED":
                break
    finally:
        try:
            signal.signal(signal.SIGINT, prev_sigint)
            signal.signal(signal.SIGTERM, prev_sigterm)
        except Exception:
            pass

    if stop_flag["requested"]:
        raise InterruptedError(f"Experiment {config.experiment_id} interrupted cleanly by signal {stop_flag['signal']}")

    # Restore best validation checkpoint for final validation reporting
    if best_state_dict is not None:
        model.load_state_dict(best_state_dict)
    final_weights_sha = _state_dict_sha256(model)

    val_loss, val_probs, val_y_true, val_sids = _evaluate_loader(model, val_loader, criterion, device)
    val_metrics = compute_classification_metrics(val_y_true, val_probs, class_names=classes)
    group_metrics = compute_group_level_metrics(val_df, val_y_true, val_probs, class_names=classes, seed=config.seed)
    stratified_eval = (
        compute_stratified_subevaluations(val_df, val_y_true, val_probs, class_names=classes)
        if config.target_task == "disease_5class" and set(classes) == set(CANONICAL_CLASSES)
        else {}
    )
    calibration_diag = compute_calibration_diagnostics(val_y_true, val_probs)
    risk_coverage = evaluate_risk_coverage(val_y_true, val_probs)

    # Save training history & validation predictions
    history_df = pd.DataFrame(history_rows)
    history_df.to_csv(exp_dir / "training_history.csv", index=False)

    pred_idxs = np.argmax(val_probs, axis=1)
    pred_rows = []
    for i in range(len(val_df)):
        row = val_df.iloc[i]
        p_vec = val_probs[i]
        unc_st, max_c, norm_e = classify_prediction_uncertainty(p_vec)
        rec_out = {
            "sample_id": str(row["sample_id"]),
            "group_id": str(row["group_id"]),
            "source_dataset_id": str(row["source_dataset_id"]),
            "species_normalized": str(row["species_normalized"]),
            "canonical_relpath": str(row["canonical_relpath"]),
            "true_label": classes[int(val_y_true[i])],
            "predicted_label": classes[int(pred_idxs[i])],
            "correct": bool(pred_idxs[i] == val_y_true[i]),
            "max_confidence": max_c,
            "normalized_entropy": norm_e,
            "uncertainty_status": unc_st,
        }
        for c_i, c_name in enumerate(classes):
            rec_out[f"prob_{c_name.lower()}"] = round(float(p_vec[c_i]), 5)
        pred_rows.append(rec_out)
    val_pred_df = pd.DataFrame(pred_rows)
    val_pred_df.to_csv(exp_dir / "validation_predictions.csv", index=False)

    latency_stats = benchmark_model_inference_latency(
        model, input_size=config.input_size, batch_sizes=(1, 16), warmup_iters=5, measure_iters=30, device_str="cpu"
    )
    total_dur = time.perf_counter() - t_start

    weights_size_mb = None
    if save_model_artifacts:
        from safetensors.torch import save_file as st_save
        st_path = exp_dir / "best_model.safetensors"
        tmp_st = exp_dir / f".tmp_{uuid.uuid4().hex}_best_model.safetensors"
        try:
            st_save({k: v.detach().cpu().contiguous() for k, v in model.state_dict().items()}, str(tmp_st))
            os.replace(tmp_st, st_path)
        finally:
            if tmp_st.exists():
                tmp_st.unlink(missing_ok=True)
        weights_size_mb = round(st_path.stat().st_size / (1024.0 * 1024.0), 3)

    summary = {
        "experiment_id": config.experiment_id,
        "description": config.description,
        "architecture": config.architecture,
        "target_task": config.target_task,
        "pretrained": config.pretrained,
        "weight_identifier": model_info["weight_identifier"],
        "input_size": config.input_size,
        "loss_type": config.loss_type,
        "loss_class_weights": loss_class_weights,
        "sampler_type": config.sampler_type,
        "sample_exposure_per_class": sample_exposure,
        "roi_mode": config.roi_mode,
        "augmentation_mode": config.augmentation_mode,
        "seed": config.seed,
        "device_info": dev_info,
        "completed_epochs": int(len(history_rows)),
        "best_epoch": int(best_epoch),
        "early_stopped": bool(early_stopped),
        "stopped_reason": stopped_reason,
        "nan_detected": bool(nan_detected),
        "duration_seconds": round(total_dur, 2),
        "initial_weights_sha256": initial_weights_sha,
        "final_weights_sha256": final_weights_sha,
        "weights_changed": initial_weights_sha != final_weights_sha,
        "total_params": model_info["total_params"],
        "artifact_size_mb": weights_size_mb,
        "stages": stage_summaries,
        "recovery_info": recovery_info,
        "validation_metrics": val_metrics,
        "group_metrics": group_metrics,
        "stratified_eval": stratified_eval,
        "calibration": calibration_diag,
        "risk_coverage": risk_coverage,
        "latency_cpu": latency_stats,
        "governance_classifications": GOVERNANCE_CLASSIFICATIONS,
    }
    _atomic_text_write(json.dumps(summary, indent=2), exp_dir / "validation_metrics.json")

    return {
        "summary": summary,
        "model": model,
        "val_metrics": val_metrics,
        "group_metrics": group_metrics,
        "val_probs": val_probs,
        "val_y_true": val_y_true,
        "val_pred_df": val_pred_df,
        "history_df": history_df,
        "exp_dir": exp_dir,
    }


def _try_reload_completed_experiment(
    cfg: TrainingConfig,
    exp_dir: Path,
    class_names: Optional[Sequence[str]] = None,
) -> Optional[Dict[str, Any]]:
    """
    Reloads an already-completed, verified experiment cleanly from disk without retraining.
    """
    vm_path = exp_dir / "validation_metrics.json"
    hist_path = exp_dir / "training_history.csv"
    pred_path = exp_dir / "validation_predictions.csv"
    if not (vm_path.exists() and hist_path.exists() and pred_path.exists()):
        return None
    try:
        summary = json.loads(vm_path.read_text(encoding="utf-8"))
        if (
            summary.get("architecture") != cfg.architecture
            or summary.get("loss_type") != cfg.loss_type
            or summary.get("sampler_type") != cfg.sampler_type
            or summary.get("roi_mode") != cfg.roi_mode
            or int(summary.get("seed", -1)) != int(cfg.seed)
            or summary.get("nan_detected")
            or str(summary.get("stopped_reason", "")).startswith("INTERRUPTED")
        ):
            return None

        history_df = pd.read_csv(hist_path)
        val_pred_df = pd.read_csv(pred_path)
        classes = list(class_names or (["TigerShrimpBD_v1", "ShrimpDiseaseImageBD_v3"] if cfg.target_task == "source_2class" else CANONICAL_CLASSES))
        class_to_idx = {c: i for i, c in enumerate(classes)}
        val_y_true = np.array([class_to_idx[str(c)] for c in val_pred_df["true_label"]], dtype=np.int64)
        prob_cols = [f"prob_{c.lower()}" for c in classes]
        val_probs = val_pred_df[prob_cols].to_numpy(dtype=np.float64)

        model, _ = build_classifier(cfg.architecture, num_classes=len(classes), pretrained=False, dropout=cfg.dropout)
        st_path = exp_dir / "best_model.safetensors"
        best_ckpt = exp_dir / "checkpoints" / "best_checkpoint.pt"
        if st_path.exists():
            from safetensors.torch import load_file as st_load
            model.load_state_dict(st_load(str(st_path), device="cpu"), strict=True)
        elif best_ckpt.exists():
            pl = torch.load(best_ckpt, map_location="cpu", weights_only=False)
            model.load_state_dict(pl["model_state_dict"], strict=True)
        model.eval()

        return {
            "summary": summary,
            "model": model,
            "val_metrics": summary["validation_metrics"],
            "group_metrics": summary["group_metrics"],
            "val_probs": val_probs,
            "val_y_true": val_y_true,
            "val_pred_df": val_pred_df,
            "history_df": history_df,
            "exp_dir": exp_dir,
            "preserved_from_disk": True,
        }
    except Exception:
        return None


def run_phase4d5_2_benchmark_suite(
    *,
    dataset_dir: Path = DEFAULT_DATASET_DIR,
    artifacts_root: Path = DEFAULT_ARTIFACTS_ROOT,
    run_multiseed: bool = True,
    resume: bool = True,
) -> Dict[str, Any]:
    """
    Executes or safely resumes the prioritized Phase 4D.5.2 research experiment program (§31),
    preserving completed disk experiments, resuming interrupted checkpoints safely, holding an
    exclusive lockfile against duplicate runners, and leaving frozen test.csv untouched.
    """
    t0 = time.perf_counter()
    root = Path(artifacts_root).resolve()
    for sub in ("configs", "checkpoints", "models", "metrics", "plots", "predictions", "explainability", "reports"):
        (root / sub).mkdir(parents=True, exist_ok=True)

    lock_path = root / ".benchmark.lock"
    lock_file = open(lock_path, "a+", encoding="utf-8")
    try:
        fcntl.flock(lock_file.fileno(), fcntl.LOCK_EX | fcntl.LOCK_NB)
    except OSError as exc:
        lock_file.close()
        raise RuntimeError(f"Another Phase 4D.5.2 training process already holds '{lock_path}'.") from exc
    lock_file.seek(0)
    lock_file.truncate()
    lock_file.write(f"pid={os.getpid()} started_at={datetime.now(timezone.utc).isoformat()}\n")
    lock_file.flush()

    try:
        return _execute_benchmark_suite_locked(
            root=root,
            dataset_dir=dataset_dir,
            run_multiseed=run_multiseed,
            resume=resume,
            t0=t0,
        )
    finally:
        try:
            fcntl.flock(lock_file.fileno(), fcntl.LOCK_UN)
        finally:
            lock_file.close()


def _execute_benchmark_suite_locked(
    *,
    root: Path,
    dataset_dir: Path,
    run_multiseed: bool,
    resume: bool,
    t0: float,
) -> Dict[str, Any]:
    # 1. Verify immutable Phase 4D.5.1 dataset integrity & load train/validation ONLY
    integrity = verify_phase4d51_dataset_integrity(dataset_dir, verify_checksums=True)
    _atomic_text_write(json.dumps(integrity, indent=2), root / "reports" / "dataset_integrity_report.json")

    train_df = load_partition_manifest("train", dataset_dir=dataset_dir, verify_integrity=False)
    val_df = load_partition_manifest("validation", dataset_dir=dataset_dir, verify_integrity=False)

    # 2. Source confounding analysis & ROI coverage verification
    full_genuine_obs = pd.concat([train_df, val_df], ignore_index=True)
    confounding = compute_confounding_analysis(full_genuine_obs)
    _atomic_text_write(json.dumps(confounding, indent=2), root / "reports" / "source_confounding_analysis.json")

    roi_audit = audit_deployable_roi_lesion_coverage(val_df, dataset_dir)
    _atomic_text_write(json.dumps(roi_audit, indent=2), root / "reports" / "deployable_roi_lesion_audit.json")

    all_experiments: List[Dict[str, Any]] = []
    experiment_records: Dict[str, Dict[str, Any]] = {}
    shared_pil_cache: Dict[str, Image.Image] = {}
    status_registry: Dict[str, Dict[str, Any]] = {}

    def _update_status(exp_id: str, state: str, details: Optional[Dict[str, Any]] = None) -> None:
        status_registry[exp_id] = {
            "status": state,
            "updated_at_utc": datetime.now(timezone.utc).isoformat(),
            **(details or {}),
        }
        _atomic_text_write(
            json.dumps(status_registry, indent=2),
            root / "reports" / "experiment_status_registry.json",
        )

    skipped_experiments = [
        {
            "experiment_id": "EXP_OPT_EFFNET_B2",
            "architecture": "efficientnet_b2",
            "reason": (
                "Optional architecture skipped under CPU wall-clock resource budget: EfficientNet-B0 "
                "requires ~229s/epoch in Stage 2 under sandboxed CPU fallback (mps_available=False)."
            ),
        }
    ]
    _atomic_text_write(json.dumps(skipped_experiments, indent=2), root / "reports" / "skipped_experiments.json")
    _update_status("EXP_OPT_EFFNET_B2", "SKIPPED", skipped_experiments[0])

    def _run_or_recover(
        cfg: TrainingConfig,
        *,
        tr_sub: pd.DataFrame,
        va_sub: pd.DataFrame,
        class_names: Optional[Sequence[str]] = None,
        save_model_artifacts: bool = True,
    ) -> Dict[str, Any]:
        exp_dir = root / "experiments" / cfg.experiment_id
        if resume:
            reloaded = _try_reload_completed_experiment(cfg, exp_dir, class_names=class_names)
            if reloaded is not None:
                _update_status(cfg.experiment_id, "COMPLETED", {
                    "preserved_from_disk": True,
                    "completed_epochs": reloaded["summary"]["completed_epochs"],
                    "val_macro_f1": reloaded["val_metrics"]["macro_f1"],
                })
                print(
                    f"[PRESERVED] {cfg.experiment_id} ({cfg.architecture}) reloaded cleanly from disk "
                    f"(epochs={reloaded['summary']['completed_epochs']}, val_macro_f1={reloaded['val_metrics']['macro_f1']})",
                    flush=True,
                )
                return reloaded

        last_ckpt = exp_dir / "checkpoints" / "last_checkpoint.pt"
        ckpt_to_use = last_ckpt if (resume and last_ckpt.exists()) else None
        _update_status(cfg.experiment_id, "RUNNING", {"resuming": ckpt_to_use is not None})
        try:
            res = run_single_experiment(
                cfg,
                train_df=tr_sub,
                val_df=va_sub,
                dataset_dir=dataset_dir,
                experiment_dir=exp_dir,
                class_names=class_names,
                resume_checkpoint=ckpt_to_use,
                save_model_artifacts=save_model_artifacts,
                shared_pil_cache=shared_pil_cache,
                dataset_integrity_meta=integrity,
            )
            _update_status(cfg.experiment_id, "COMPLETED", {
                "preserved_from_disk": False,
                "resumed_from_checkpoint": ckpt_to_use is not None,
                "completed_epochs": res["summary"]["completed_epochs"],
                "val_macro_f1": res["val_metrics"]["macro_f1"],
            })
            return res
        except InterruptedError as exc:
            _update_status(cfg.experiment_id, "INTERRUPTED", {"reason": str(exc)})
            raise
        except Exception as exc:
            _update_status(cfg.experiment_id, "FAILED", {"error": f"{type(exc).__name__}: {exc}"})
            raise

    def _record_row(
        exp_id: str,
        arch: str,
        weight_id: str,
        res: int,
        strategy: str,
        loss_t: str,
        sampler_t: str,
        seed: int,
        epochs: int,
        vm: Dict[str, Any],
        gm: Dict[str, Any],
        bg_mit: str,
        art_mb: Optional[float],
        dur_s: float,
        lat_ms: Optional[float],
        target_task: str = "disease_5class",
        notes: str = "",
    ) -> None:
        per = vm.get("per_class", {})
        grp_m = gm.get("metrics", {})
        all_experiments.append({
            "experiment_id": exp_id,
            "target_task": target_task,
            "architecture": arch,
            "weight_identifier": weight_id,
            "input_resolution": res,
            "training_strategy": strategy,
            "loss_function": loss_t,
            "class_balancing": sampler_t,
            "seed": seed,
            "completed_epochs": epochs,
            "val_accuracy": vm.get("accuracy"),
            "val_macro_f1": vm.get("macro_f1"),
            "val_balanced_accuracy": vm.get("balanced_accuracy"),
            "recall_healthy": per.get("HEALTHY", {}).get("recall"),
            "recall_wssv": per.get("WSSV", {}).get("recall"),
            "recall_black_gill": per.get("BLACK_GILL", {}).get("recall"),
            "recall_yellow_head": per.get("YELLOW_HEAD_DISEASE", {}).get("recall"),
            "recall_bg_wssv": per.get("BLACK_GILL_AND_WSSV", {}).get("recall"),
            "group_macro_f1": grp_m.get("macro_f1"),
            "background_mitigation": bg_mit,
            "artifact_size_mb": art_mb,
            "duration_seconds": round(dur_s, 2),
            "cpu_median_ms_b1": lat_ms,
            "governance_status": "|".join(GOVERNANCE_CLASSIFICATIONS),
            "notes": notes,
        })
        pd.DataFrame(all_experiments).to_csv(root / "metrics" / "experiment_results_partial.csv", index=False)
        print(
            f"[BENCHMARK] {exp_id} ({arch}) | val_macro_f1={vm.get('macro_f1')} | acc={vm.get('accuracy')} | dur={dur_s:.1f}s",
            flush=True,
        )

    # --- STEP 1: Statistical & Feature Baselines (§26) ---
    baselines = evaluate_non_neural_baselines(train_df, val_df, dataset_dir, seed=42)
    for b in baselines:
        _record_row(
            exp_id=b["experiment_id"],
            arch=b["architecture"],
            weight_id="NONE_NON_NEURAL",
            res=128 if "HIST" in b["experiment_id"] else 0,
            strategy="non_neural_train_fit",
            loss_t="N/A",
            sampler_t="balanced" if "HIST" in b["experiment_id"] else "none",
            seed=42,
            epochs=0,
            vm=b["metrics"],
            gm=b["group_metrics"],
            bg_mit="none",
            art_mb=None,
            dur_s=0.5,
            lat_ms=None,
        )
        _update_status(b["experiment_id"], "COMPLETED", {
            "preserved_from_disk": False,
            "val_macro_f1": b["metrics"].get("macro_f1"),
        })

    # --- STEP 2: Required Core Architecture Screening (§27) ---
    # Epoch counts calibrated to measured Apple M5 4-core CPU throughput
    screening_specs = [
        ("EXP_A1_MNV3_SMALL", "mobilenet_v3_small", 32, 3, 5),
        ("EXP_A2_MNV3_LARGE", "mobilenet_v3_large", 32, 2, 3),
        ("EXP_A3_EFFNET_B0", "efficientnet_b0", 32, 2, 2),
        ("EXP_A4_RESNET18", "resnet18", 32, 3, 7),
    ]
    screen_results: List[Dict[str, Any]] = []
    for exp_id, arch, bs, s1_ep, s2_ep in screening_specs:
        cfg = TrainingConfig(
            experiment_id=exp_id,
            architecture=arch,
            batch_size=bs,
            stage1_epochs=s1_ep,
            stage2_epochs=s2_ep,
            loss_type="cross_entropy",
            sampler_type="standard",
            roi_mode="full_image",
            augmentation_mode="conservative",
            seed=42,
            description=f"Full-image Stage1+Stage2 baseline screening ({arch})",
        )
        res = _run_or_recover(cfg, tr_sub=train_df, va_sub=val_df)
        experiment_records[exp_id] = res
        screen_results.append(res)
        s = res["summary"]
        _record_row(
            exp_id, arch, s["weight_identifier"], s["input_size"],
            "stage1_head+stage2_upper", s["loss_type"], s["sampler_type"], s["seed"],
            s["completed_epochs"], res["val_metrics"], res["group_metrics"],
            "none", s["artifact_size_mb"], s["duration_seconds"],
            s["latency_cpu"]["batches"]["batch_1"]["median_ms"],
        )

    # Sort architectures by validation macro F1
    screen_sorted = sorted(screen_results, key=lambda r: (r["val_metrics"]["macro_f1"] or 0.0, r["val_metrics"]["balanced_accuracy"] or 0.0), reverse=True)
    # Prefer top architecture; for follow-ups cap heavy arches (EffNet-B0/MNV3-L) cleanly via epoch budget
    top1_arch = screen_sorted[0]["summary"]["architecture"]
    top2_arch = screen_sorted[1]["summary"]["architecture"]

    def _epochs_for(arch_name: str) -> Tuple[int, int]:
        if arch_name in {"efficientnet_b0"}:
            return (2, 2)
        if arch_name in {"mobilenet_v3_large"}:
            return (2, 3)
        return (3, 7)

    t1_s1, t1_s2 = _epochs_for(top1_arch)
    t2_s1, t2_s2 = _epochs_for(top2_arch)

    # --- STEP 3: Class Imbalance & Group-Aware Balancing (§18) ---
    imbalance_cfgs = [
        TrainingConfig(
            experiment_id="EXP_IMB1_WEIGHTED_CE",
            architecture=top1_arch,
            stage1_epochs=t1_s1,
            stage2_epochs=t1_s2,
            loss_type="weighted_ce",
            sampler_type="standard",
            roi_mode="full_image",
            augmentation_mode="conservative",
            seed=42,
            description=f"Inverse-sqrt class-weighted CrossEntropy on {top1_arch}",
        ),
        TrainingConfig(
            experiment_id="EXP_IMB2_GROUP_BALANCED",
            architecture=top1_arch,
            stage1_epochs=t1_s1,
            stage2_epochs=t1_s2,
            loss_type="cross_entropy",
            sampler_type="group_balanced",
            roi_mode="full_image",
            augmentation_mode="conservative",
            seed=42,
            description=f"Group-aware balanced sampling on {top1_arch}",
        ),
        TrainingConfig(
            experiment_id="EXP_IMB3_FOCAL_TOP2",
            architecture=top2_arch,
            stage1_epochs=t2_s1,
            stage2_epochs=t2_s2,
            loss_type="focal",
            sampler_type="standard",
            roi_mode="full_image",
            augmentation_mode="conservative",
            seed=42,
            description=f"Focal loss (gamma=1.5) with inverse-sqrt alpha on {top2_arch}",
        ),
    ]
    for cfg in imbalance_cfgs:
        res = _run_or_recover(cfg, tr_sub=train_df, va_sub=val_df)
        experiment_records[cfg.experiment_id] = res
        s = res["summary"]
        _record_row(
            cfg.experiment_id, cfg.architecture, s["weight_identifier"], s["input_size"],
            "stage1_head+stage2_upper", s["loss_type"], s["sampler_type"], s["seed"],
            s["completed_epochs"], res["val_metrics"], res["group_metrics"],
            "none", s["artifact_size_mb"], s["duration_seconds"],
            s["latency_cpu"]["batches"]["batch_1"]["median_ms"],
        )

    # Identify best full-image imbalance handling setting
    full_pool = [r for k, r in experiment_records.items() if k.startswith("EXP_A") or k.startswith("EXP_IMB")]
    best_full = sorted(full_pool, key=lambda r: (r["val_metrics"]["macro_f1"] or 0.0, r["val_metrics"]["balanced_accuracy"] or 0.0), reverse=True)[0]
    best_full_cfg = best_full["summary"]
    bf_s1, bf_s2 = _epochs_for(best_full_cfg["architecture"])

    # --- STEP 4: ROI Comparison (§21) + Background Robustness (§22) ---
    roi_cfg = TrainingConfig(
        experiment_id="EXP_B1_DEPLOYABLE_ROI",
        architecture=best_full_cfg["architecture"],
        stage1_epochs=bf_s1,
        stage2_epochs=bf_s2,
        loss_type=best_full_cfg["loss_type"],
        sampler_type=best_full_cfg["sampler_type"],
        roi_mode="deployable_roi",
        augmentation_mode="conservative",
        seed=42,
        description="Deployable label-independent shrimp body ROI across all classes",
    )
    res_b1 = _run_or_recover(roi_cfg, tr_sub=train_df, va_sub=val_df)
    experiment_records[roi_cfg.experiment_id] = res_b1
    sb1 = res_b1["summary"]
    _record_row(
        roi_cfg.experiment_id, roi_cfg.architecture, sb1["weight_identifier"], sb1["input_size"],
        "stage1_head+stage2_upper", sb1["loss_type"], sb1["sampler_type"], sb1["seed"],
        sb1["completed_epochs"], res_b1["val_metrics"], res_b1["group_metrics"],
        "deployable_body_roi", sb1["artifact_size_mb"], sb1["duration_seconds"],
        sb1["latency_cpu"]["batches"]["batch_1"]["median_ms"],
    )

    # Matched Annotated Subset (ShrimpDiseaseImageBD diseased classes ONLY: BLACK_GILL, WSSV, BLACK_GILL_AND_WSSV)
    matched_classes = ["BLACK_GILL", "WSSV", "BLACK_GILL_AND_WSSV"]
    m_tr = train_df[(train_df["source_dataset_id"] == "ShrimpDiseaseImageBD_v3") & (train_df["canonical_label"].isin(matched_classes))].reset_index(drop=True)
    m_va = val_df[(val_df["source_dataset_id"] == "ShrimpDiseaseImageBD_v3") & (val_df["canonical_label"].isin(matched_classes))].reset_index(drop=True)
    for sub_id, sub_roi in (("EXP_B2_MATCHED_FULL", "full_image"), ("EXP_B2_MATCHED_ORACLE_ROI", "oracle_union_roi")):
        mcfg = TrainingConfig(
            experiment_id=sub_id,
            architecture="mobilenet_v3_small",
            stage1_epochs=2,
            stage2_epochs=5,
            loss_type="weighted_ce",
            roi_mode=sub_roi,
            augmentation_mode="conservative",
            seed=42,
            target_task="matched_annotated_3class",
            description=f"Matched annotated ShrimpDiseaseImageBD 3-class comparison ({sub_roi})",
        )
        mres = _run_or_recover(
            mcfg, tr_sub=m_tr, va_sub=m_va, class_names=matched_classes, save_model_artifacts=False,
        )
        experiment_records[sub_id] = mres
        ms = mres["summary"]
        _record_row(
            sub_id, mcfg.architecture, ms["weight_identifier"], ms["input_size"],
            "matched_annotated_3class", ms["loss_type"], ms["sampler_type"], 42,
            ms["completed_epochs"], mres["val_metrics"], mres["group_metrics"],
            sub_roi, None, ms["duration_seconds"],
            ms["latency_cpu"]["batches"]["batch_1"]["median_ms"],
            target_task="matched_annotated_3class",
            notes="Non-deployable oracle lesion-union ROI evaluated strictly on annotated 3-class subset",
        )

    # Experiment C: Background-Robustness (train-only exterior border perturbation)
    bg_rob_cfg = TrainingConfig(
        experiment_id="EXP_C1_BG_ROBUST",
        architecture=best_full_cfg["architecture"],
        stage1_epochs=bf_s1,
        stage2_epochs=bf_s2,
        loss_type=best_full_cfg["loss_type"],
        sampler_type=best_full_cfg["sampler_type"],
        roi_mode="full_image",
        augmentation_mode="bg_robust",
        seed=42,
        description="Controlled training-only exterior background replacement/blur preserving interior tissue",
    )
    res_c1 = _run_or_recover(bg_rob_cfg, tr_sub=train_df, va_sub=val_df)
    experiment_records[bg_rob_cfg.experiment_id] = res_c1
    sc1 = res_c1["summary"]
    _record_row(
        bg_rob_cfg.experiment_id, bg_rob_cfg.architecture, sc1["weight_identifier"], sc1["input_size"],
        "stage1_head+stage2_upper", sc1["loss_type"], sc1["sampler_type"], sc1["seed"],
        sc1["completed_epochs"], res_c1["val_metrics"], res_c1["group_metrics"],
        "train_bg_robustness_blur_replace", sc1["artifact_size_mb"], sc1["duration_seconds"],
        sc1["latency_cpu"]["batches"]["batch_1"]["median_ms"],
    )

    # --- STEP 5: Shortcut Diagnostics (§23 Background-Only, §24 Source Predictor, §25 Source Holdout) ---
    bg_diag_cfg = TrainingConfig(
        experiment_id="DIAG_BG_ONLY_BORDER",
        architecture="mobilenet_v3_small",
        stage1_epochs=2,
        stage2_epochs=5,
        loss_type="cross_entropy",
        roi_mode="bg_only_border",
        augmentation_mode="none",
        seed=42,
        target_task="diagnostic_bg_only",
        description="Class-agnostic center-occluded border diagnostic quantifying background shortcut signal",
    )
    # Use disease_5class labels for prediction while isolating border pixels via roi_mode='bg_only_border'
    bg_diag_cfg_exec = TrainingConfig(**{**bg_diag_cfg.to_dict(), "target_task": "disease_5class"})
    res_bg = _run_or_recover(bg_diag_cfg_exec, tr_sub=train_df, va_sub=val_df, save_model_artifacts=False)
    experiment_records[bg_diag_cfg.experiment_id] = res_bg
    sbg = res_bg["summary"]
    _record_row(
        bg_diag_cfg.experiment_id, bg_diag_cfg.architecture, sbg["weight_identifier"], sbg["input_size"],
        "diagnostic_border_only", "cross_entropy", "standard", 42,
        sbg["completed_epochs"], res_bg["val_metrics"], res_bg["group_metrics"],
        "center_occluded_border_only", None, sbg["duration_seconds"],
        sbg["latency_cpu"]["batches"]["batch_1"]["median_ms"],
        target_task="diagnostic_bg_only",
        notes="Measures disease predictability from empty border tray/table pixels alone",
    )

    for src_id, src_roi in (("DIAG_SOURCE_PRED_FULL", "full_image"), ("DIAG_SOURCE_PRED_ROI", "deployable_roi")):
        scfg = TrainingConfig(
            experiment_id=src_id,
            architecture="tiny_cnn_diag",
            pretrained=False,
            stage1_epochs=0,
            stage2_epochs=0,
            stage3_epochs=6,
            stage3_lr=1e-3,
            roi_mode=src_roi,
            augmentation_mode="none",
            seed=42,
            target_task="source_2class",
            description=f"Predict dataset source ({src_roi}) to measure domain distinguishability",
        )
        sres = _run_or_recover(scfg, tr_sub=train_df, va_sub=val_df, save_model_artifacts=False)
        experiment_records[src_id] = sres
        ss = sres["summary"]
        _record_row(
            src_id, "tiny_cnn_diag", ss["weight_identifier"], ss["input_size"],
            "source_prediction_diag", "cross_entropy", "standard", 42,
            ss["completed_epochs"], sres["val_metrics"], sres["group_metrics"],
            src_roi, None, ss["duration_seconds"], None,
            target_task="source_2class",
        )

    # Cross-source compatible 3-class holdouts (HEALTHY, WSSV, BLACK_GILL) — val only!
    shared_3 = ["HEALTHY", "WSSV", "BLACK_GILL"]
    for h_id, tr_src, va_src in (
        ("DIAG_HOLDOUT_TS_TO_SD", "TigerShrimpBD_v1", "ShrimpDiseaseImageBD_v3"),
        ("DIAG_HOLDOUT_SD_TO_TS", "ShrimpDiseaseImageBD_v3", "TigerShrimpBD_v1"),
    ):
        h_tr = train_df[(train_df["source_dataset_id"] == tr_src) & (train_df["canonical_label"].isin(shared_3))].reset_index(drop=True)
        h_va = val_df[(val_df["source_dataset_id"] == va_src) & (val_df["canonical_label"].isin(shared_3))].reset_index(drop=True)
        hcfg = TrainingConfig(
            experiment_id=h_id,
            architecture="mobilenet_v3_small",
            stage1_epochs=2,
            stage2_epochs=5,
            loss_type="weighted_ce",
            roi_mode="deployable_roi",
            augmentation_mode="bg_robust",
            seed=42,
            target_task="cross_source_shared_3class",
            description=f"Cross-source transfer ({tr_src} -> {va_src}) on shared 3 classes",
        )
        hres = _run_or_recover(
            hcfg, tr_sub=h_tr, va_sub=h_va, class_names=shared_3, save_model_artifacts=False,
        )
        experiment_records[h_id] = hres
        hs = hres["summary"]
        _record_row(
            h_id, "mobilenet_v3_small", hs["weight_identifier"], hs["input_size"],
            "cross_source_shared_3class", "weighted_ce", "standard", 42,
            hs["completed_epochs"], hres["val_metrics"], hres["group_metrics"],
            "deployable_roi+bg_robust", None, hs["duration_seconds"], None,
            target_task="cross_source_shared_3class",
        )

    # --- STEP 6: Shortlist Selection & Multi-Seed Confirmation (§29 & §33) ---
    full_5cls_candidates = [
        res for exp_id, res in experiment_records.items()
        if res["summary"]["target_task"] == "disease_5class"
        and not exp_id.startswith("DIAG_")
        and not exp_id.startswith("EXP_B2_")
        and res["summary"]["roi_mode"] != "oracle_union_roi"
    ]
    shortlist_top = sorted(
        full_5cls_candidates,
        key=lambda r: (
            r["val_metrics"]["macro_f1"] or 0.0,
            r["val_metrics"]["balanced_accuracy"] or 0.0,
            r["group_metrics"].get("metrics", {}).get("macro_f1") or 0.0,
        ),
        reverse=True,
    )[0]
    sl_s = shortlist_top["summary"]
    sl_s1, sl_s2 = _epochs_for(sl_s["architecture"])

    multiseed_summaries = [shortlist_top["val_metrics"]["macro_f1"]]
    if run_multiseed:
        for alt_seed in (123, 2026):
            ms_id = f"SHORTLIST_{sl_s['architecture'].upper()}_SEED{alt_seed}"
            mcfg = TrainingConfig(
                experiment_id=ms_id,
                architecture=sl_s["architecture"],
                stage1_epochs=sl_s1,
                stage2_epochs=sl_s2,
                stage3_epochs=2 if sl_s["architecture"] in {"resnet18", "mobilenet_v3_small"} else 0,
                loss_type=sl_s["loss_type"],
                sampler_type=sl_s["sampler_type"],
                roi_mode=sl_s["roi_mode"],
                augmentation_mode=sl_s["augmentation_mode"],
                seed=alt_seed,
                description=f"Multi-seed confirmation (seed={alt_seed}) of shortlisted candidate",
            )
            mres = _run_or_recover(mcfg, tr_sub=train_df, va_sub=val_df)
            experiment_records[ms_id] = mres
            ms_s = mres["summary"]
            multiseed_summaries.append(mres["val_metrics"]["macro_f1"])
            _record_row(
                ms_id, mcfg.architecture, ms_s["weight_identifier"], ms_s["input_size"],
                "stage1+stage2+stage3_multiseed", ms_s["loss_type"], ms_s["sampler_type"], alt_seed,
                ms_s["completed_epochs"], mres["val_metrics"], mres["group_metrics"],
                ms_s["roi_mode"], ms_s["artifact_size_mb"], ms_s["duration_seconds"],
                ms_s["latency_cpu"]["batches"]["batch_1"]["median_ms"],
            )

    # Select overall best 5-class candidate strictly on validation macro_f1 (tie-break: balanced_acc, group macro_f1, efficiency)
    final_pool = [
        res for exp_id, res in experiment_records.items()
        if res["summary"]["target_task"] == "disease_5class"
        and not exp_id.startswith("DIAG_")
        and not exp_id.startswith("EXP_B2_")
        and res["summary"]["roi_mode"] != "oracle_union_roi"
    ]
    winner = sorted(
        final_pool,
        key=lambda r: (
            round(float(r["val_metrics"]["macro_f1"] or 0.0), 4),
            round(float(r["val_metrics"]["balanced_accuracy"] or 0.0), 4),
            round(float(r["group_metrics"].get("metrics", {}).get("macro_f1") or 0.0), 4),
            -int(r["summary"]["total_params"]),
        ),
        reverse=True,
    )[0]
    w_sum = winner["summary"]

    # Export canonical reports, candidate model bundle, plots, Grad-CAM, and isolated registry
    results_df = pd.DataFrame(all_experiments)
    results_df.to_csv(root / "metrics" / "experiment_results.csv", index=False)
    results_df[results_df["target_task"] == "disease_5class"].to_csv(root / "metrics" / "architecture_comparison.csv", index=False)

    # Save winner outputs to canonical phase4d5_2 locations
    winner["history_df"].to_csv(root / "metrics" / "training_history.csv", index=False)
    winner["val_pred_df"].to_csv(root / "predictions" / "validation_predictions.csv", index=False)

    per_cls_rows = [{"canonical_label": c, **winner["val_metrics"]["per_class"][c]} for c in CANONICAL_CLASSES]
    pd.DataFrame(per_cls_rows).to_csv(root / "metrics" / "per_class_metrics.csv", index=False)
    pd.DataFrame([{"scope": "group_level", **winner["group_metrics"]["metrics"]}]).to_csv(root / "metrics" / "group_level_metrics.csv", index=False)
    pd.DataFrame([{"source_dataset": k, **v} for k, v in winner["summary"]["stratified_eval"]["by_source"].items()]).to_csv(
        root / "metrics" / "source_level_metrics.csv", index=False
    )
    pd.DataFrame([{"species": k, **v} for k, v in winner["summary"]["stratified_eval"]["by_species"].items()]).to_csv(
        root / "metrics" / "species_level_metrics.csv", index=False
    )

    gradcam_report = generate_gradcam_and_error_gallery(
        winner["model"], w_sum["architecture"], winner["val_pred_df"], dataset_dir, root / "explainability", input_size=w_sum["input_size"]
    )
    (root / "explainability" / "explainability_summary.json").write_text(json.dumps(gradcam_report, indent=2), encoding="utf-8")

    plots_created = generate_experiment_plots(
        plots_dir=root / "plots",
        results_df=results_df,
        best_history_df=winner["history_df"],
        best_val_metrics=winner["val_metrics"],
        best_calibration=w_sum["calibration"],
        best_risk_coverage=w_sum["risk_coverage"],
        best_probs=winner["val_probs"],
        best_y_true=winner["val_y_true"],
        val_df=val_df,
        train_df=train_df,
    )

    # Publish immutable candidate model bundle cleanly under models/
    pretrained_manifest_path = DEFAULT_PRETRAINED_CACHE / "pretrained_weights_manifest.json"
    pretrained_prov = json.loads(pretrained_manifest_path.read_text()) if pretrained_manifest_path.exists() else []
    matched_prov = next((p for p in pretrained_prov if p["architecture"] == w_sum["architecture"]), {"weight_identifier": w_sum["weight_identifier"]})

    dep_versions = {
        "python": platform.python_version(),
        "torch": torch.__version__,
        "numpy": np.__version__,
        "pandas": pd.__version__,
    }
    prep_cfg = build_preprocessing_config_dict(
        target_size=w_sum["input_size"], roi_mode=w_sum["roi_mode"], augmentation_mode=w_sum["augmentation_mode"]
    )
    candidate_dir = root / "models" / f"aquaintel_cv_{w_sum['architecture']}_v1"
    pub_info = publish_immutable_vision_artifact(
        artifact_dir=candidate_dir,
        model=winner["model"],
        model_id="AQUAINTEL-CV-DISEASE-RESEARCH-V1",
        model_version="0.1.0-research",
        architecture=w_sum["architecture"],
        training_config=w_sum,
        preprocessing_config=prep_cfg,
        dataset_integrity=integrity,
        validation_metrics=winner["val_metrics"],
        dependency_versions=dep_versions,
        pretrained_provenance=matched_prov,
        force_new_version_error=False,
    )

    # Also copy standard top-level config/governance files for convenience (§54)
    for fname in ("class_mapping.json", "preprocessing_config.json", "model_config.json", "validation_metrics.json", "environment_manifest.json", "artifact_manifest.json", "governance_status.json"):
        (root / fname).write_text((candidate_dir / fname).read_text(encoding="utf-8"), encoding="utf-8")
    (root / "training_config.yaml").write_text(
        (winner["exp_dir"] / "training_config.yaml").read_text(encoding="utf-8"), encoding="utf-8"
    )

    # Register in isolated SQLite research DB
    reg_result = register_cv_experiment_in_isolated_registry(
        db_path=root / "vision_experiment_registry.db",
        model_id="AQUAINTEL-CV-DISEASE-RESEARCH-V1",
        model_version="0.1.0-research",
        architecture=w_sum["architecture"],
        artifact_path=str(candidate_dir),
        artifact_checksum=pub_info["weights_sha256"],
        dataset_version_id=integrity["dataset_version_id"],
        preprocessing_config=prep_cfg,
        training_config=w_sum,
        dependency_versions=dep_versions,
        validation_metrics=winner["val_metrics"],
    )

    # Smoke-verify ResearchInferenceLoader against published candidate
    inf_loader = VisionResearchInferenceLoader(candidate_dir, verify_integrity=True, device="cpu")
    sample_inf = inf_loader.predict_image(dataset_dir / str(val_df.iloc[0]["canonical_relpath"]))

    # Model Card (§48)
    vm = winner["val_metrics"]
    model_card = "\n".join([
        "# AquaIntel Prawn Disease CV Research Prototype — Model Card (`v0.1.0-research`)",
        "",
        "## Governance & Clinical Safety Classifications",
        *[f"- `{g}`" for g in GOVERNANCE_CLASSIFICATIONS],
        "",
        f"**Selected Research Candidate:** `{w_sum['experiment_id']}` (`{w_sum['architecture']}`, weights `{w_sum['weight_identifier']}`)",
        f"**Dataset Provenance:** Phase 4D.5.1 `{integrity['dataset_version_id']}` (`checksums.sha256: {integrity['checksums_sha256_digest']}`)",
        "",
        "## Intended Use & Prohibited Uses",
        "- **Intended Use:** Strictly software-only Phase 4D.5.2 computer vision methodology benchmarking on published research datasets.",
        "- **Prohibited Uses:** Clinical diagnosis, veterinary treatment decisions, pathogen declaration (*WSSV* PCR substitute), commercial deployment on *Litopenaeus vannamei*, or automated feeder/aerator/dosing control.",
        "",
        "## Scientific Limitations (Mandatory Disclosures)",
        "1. **Zero Verified Target Species (`Litopenaeus vannamei` = 0):** *TigerShrimpBD* depicts *Penaeus monodon* (`1,001`); *ShrimpDiseaseImageBD* is `UNKNOWN_SPECIES` (`1,147`).",
        "2. **Zero Lab Confirmation (`lab_confirmed = 0`):** Supervision is source-labeled visual inspection only (not PCR or histopathology).",
        f"3. **Severe Class Imbalance:** Training `YELLOW_HEAD_DISEASE` has only `34` images (validation `n=8`, where 1 sample = 12.5 percentage points recall).",
        f"4. **Background & Source Confounding:** Cramér's V = `{confounding['cramers_v_source_vs_class']}`; empty-border background-only diagnostic achieved Val Macro F1 = `{experiment_records['DIAG_BG_ONLY_BORDER']['val_metrics']['macro_f1']}`.",
        "",
        "## Validation Performance (`n=325`, Frozen Test Partition Untouched)",
        f"- **Validation Accuracy:** `{vm['accuracy']}` | **Macro F1:** `{vm['macro_f1']}` | **Balanced Accuracy:** `{vm['balanced_accuracy']}`",
        f"- **Group-Level Macro F1:** `{winner['group_metrics']['metrics']['macro_f1']}` (groups `{winner['group_metrics']['group_count']}`)",
        f"- **Calibration Status:** `{w_sum['calibration']['calibration_status']}` (ECE `{w_sum['calibration']['expected_calibration_error']}`)",
        f"- **Target-Species Validation Status:** `INSUFFICIENT_TARGET_SPECIES_EVIDENCE`",
        "",
    ])
    (root / "model_card.md").write_text(model_card, encoding="utf-8")

    # Resource report & master checksums.sha256
    res_report = {
        "total_benchmark_wall_clock_seconds": round(time.perf_counter() - t0, 2),
        "compute_device_info": select_compute_device(),
        "experiments_completed": len(all_experiments),
        "winner_experiment_id": w_sum["experiment_id"],
        "winner_val_macro_f1": vm["macro_f1"],
        "multiseed_val_macro_f1s": [round(float(x), 4) for x in multiseed_summaries if x is not None],
        "plots_generated": plots_created,
        "registry": reg_result,
        "inference_loader_smoke": {"uncertainty_status": sample_inf["uncertainty_status"], "top_raw_class": sample_inf.get("top_raw_class")},
    }
    (root / "reports" / "training_resource_report.json").write_text(json.dumps(res_report, indent=2), encoding="utf-8")

    # Write top-level phase4d5_2/checksums.sha256 covering canonical outputs
    ck_lines = []
    for p in sorted(root.rglob("*")):
        if p.is_file() and p.name != "checksums.sha256" and "pretrained_cache" not in p.parts:
            ck_lines.append(f"{compute_file_sha256(p)}  {p.relative_to(root).as_posix()}")
    (root / "checksums.sha256").write_text("\n".join(ck_lines) + "\n", encoding="utf-8")
    (root / "metrics" / "experiment_registry.csv").write_text((root / "metrics" / "experiment_results.csv").read_text(encoding="utf-8"), encoding="utf-8")

    return res_report


def main(argv: Optional[Sequence[str]] = None) -> int:
    parser = argparse.ArgumentParser(description="AquaIntel Phase 4D.5.2 Computer Vision Research Training CLI")
    parser.add_argument("--mode", choices=["benchmark_suite", "single"], default="benchmark_suite")
    parser.add_argument("--dataset-dir", type=Path, default=DEFAULT_DATASET_DIR)
    parser.add_argument("--artifacts-root", type=Path, default=DEFAULT_ARTIFACTS_ROOT)
    parser.add_argument("--arch", type=str, default="mobilenet_v3_small")
    parser.add_argument("--seed", type=int, default=42)
    parser.add_argument("--epochs-stage1", type=int, default=4)
    parser.add_argument("--epochs-stage2", type=int, default=12)
    parser.add_argument("--roi-mode", type=str, default="full_image")
    parser.add_argument("--loss-type", type=str, default="weighted_ce")
    parser.add_argument("--no-multiseed", action="store_true")
    args = parser.parse_args(argv)

    if args.mode == "benchmark_suite":
        out = run_phase4d5_2_benchmark_suite(
            dataset_dir=args.dataset_dir,
            artifacts_root=args.artifacts_root,
            run_multiseed=(not args.no_multiseed),
        )
        print(json.dumps(out, indent=2))
    else:
        verify_phase4d51_dataset_integrity(args.dataset_dir, verify_checksums=True)
        tr_df = load_partition_manifest("train", dataset_dir=args.dataset_dir)
        va_df = load_partition_manifest("validation", dataset_dir=args.dataset_dir)
        cfg = TrainingConfig(
            experiment_id=f"CLI_{args.arch.upper()}_{args.roi_mode.upper()}_S{args.seed}",
            architecture=args.arch,
            stage1_epochs=args.epochs_stage1,
            stage2_epochs=args.epochs_stage2,
            roi_mode=args.roi_mode,
            loss_type=args.loss_type,
            seed=args.seed,
        )
        res = run_single_experiment(cfg, train_df=tr_df, val_df=va_df, dataset_dir=args.dataset_dir)
        print(json.dumps({
            "experiment_id": res["summary"]["experiment_id"],
            "val_macro_f1": res["val_metrics"]["macro_f1"],
            "val_accuracy": res["val_metrics"]["accuracy"],
        }, indent=2))
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
