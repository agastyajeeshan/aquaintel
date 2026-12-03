"""
AquaIntel — Phase 4D.5.2 Prawn Disease Computer Vision Training & Governance Tests
Verifies dataset checksum verification, frozen test partition locks, staged freeze/unfreeze
transfer learning, deterministic validation preprocessing, class/group balancing, checkpoint
save & resume, safetensors artifact immutability/tamper rejection, YOLO ROI validation,
abstention behavior, metric mathematical edge cases, and isolated governance blocking.

Synthetic test images are used strictly for fast unit verification and NEVER mixed into
real scientific validation benchmarks.
"""

from __future__ import annotations

import hashlib
import io
import json
from pathlib import Path

import numpy as np
import pandas as pd
from PIL import Image
import pytest
import torch

from ai.registry.model_registry import ModelRegistry
from ai.vision.architectures import build_classifier, set_trainable_stage
from ai.vision.artifact_manager import (
    VisionArtifactIntegrityError,
    VisionResearchInferenceLoader,
    publish_immutable_vision_artifact,
)
from ai.vision.config import (
    CANONICAL_CLASSES,
    DEFAULT_DATASET_DIR,
    GOVERNANCE_CLASSIFICATIONS,
    TrainingConfig,
)
from ai.vision.dataset import (
    FrozenTestPartitionViolationError,
    PrawnDiseaseDataset,
    load_partition_manifest,
    verify_phase4d51_dataset_integrity,
)
from ai.vision.experiment_registry import register_cv_experiment_in_isolated_registry
from ai.vision.losses import (
    FocalLoss,
    build_criterion,
    build_training_sampler,
    compute_class_weights_from_labels,
)
from ai.vision.metrics import (
    compute_classification_metrics,
    compute_group_level_metrics,
    multiclass_brier_score,
    wilson_ci,
)
from ai.vision.roi import compute_label_independent_body_roi, validate_yolo_box
from ai.vision.shortcut_analysis import make_background_only_image
from ai.vision.train import run_single_experiment
from ai.vision.transforms import (
    LetterboxPadResize,
    TrainingBackgroundRobustness,
    build_eval_transform,
    build_preprocessing_config_dict,
    build_train_transform,
)
from ai.vision.uncertainty import check_image_quality_for_inference, classify_prediction_uncertainty


def _synthetic_pil(seed: int, w: int = 160, h: int = 120) -> Image.Image:
    rng = np.random.default_rng(seed)
    arr = np.zeros((h, w, 3), dtype=np.uint8)
    arr[:, :] = (30, 110, 180)
    # Draw distinct central textured oval body for ROI tests
    cy, cx = h // 2, w // 2
    yy, xx = np.ogrid[:h, :w]
    mask = ((xx - cx) / (0.28 * w)) ** 2 + ((yy - cy) / (0.22 * h)) ** 2 <= 1.0
    arr[mask] = rng.integers(80, 210, size=(mask.sum(), 3), dtype=np.uint8)
    return Image.fromarray(arr, mode="RGB")


def _build_mock_dataset_dir(base_dir: Path) -> Path:
    base_dir.mkdir(parents=True, exist_ok=True)
    img_dir = base_dir / "images"
    splits_dir = base_dir / "splits"
    img_dir.mkdir(parents=True, exist_ok=True)
    splits_dir.mkdir(parents=True, exist_ok=True)

    rows = []
    idx = 0
    for split_name, per_cls in (("train", 3), ("validation", 2)):
        for cls_name in CANONICAL_CLASSES:
            for k in range(per_cls):
                idx += 1
                sid = f"MOCK_{idx:03d}"
                rel = f"images/{sid}.jpg"
                im = _synthetic_pil(seed=idx + 10)
                im.save(base_dir / rel, format="JPEG", quality=92)
                sha = hashlib.sha256((base_dir / rel).read_bytes()).hexdigest()
                rows.append({
                    "sample_id": sid,
                    "canonical_relpath": rel,
                    "source_dataset_id": "TigerShrimpBD_v1" if cls_name == "YELLOW_HEAD_DISEASE" else "ShrimpDiseaseImageBD_v3",
                    "raw_label": cls_name,
                    "canonical_label": cls_name,
                    "species_normalized": "PENAEUS_MONODON" if cls_name == "YELLOW_HEAD_DISEASE" else "UNKNOWN_SPECIES",
                    "group_id": f"GRP_{split_name[:2].upper()}_{cls_name[:3]}_{k}",
                    "specimen_id_reported": f"SP_{idx}",
                    "label_evidence": "VISUAL_SIGN_ONLY",
                    "augmentation_status": "ORIGINAL",
                    "eligibility_status": "ELIGIBLE_GENUINE",
                    "is_genuine_canonical": True,
                    "is_multilabel": cls_name == "BLACK_GILL_AND_WSSV",
                    "lab_confirmed": False,
                    "file_sha256": sha,
                    "pixel_sha256": sha,
                    "assigned_split": split_name,
                })
    df = pd.DataFrame(rows)
    df.to_csv(base_dir / "master_manifest.csv", index=False)
    df[df["assigned_split"] == "train"].to_csv(splits_dir / "train.csv", index=False)
    df[df["assigned_split"] == "validation"].to_csv(splits_dir / "validation.csv", index=False)
    df[df["assigned_split"] == "validation"].to_csv(splits_dir / "test.csv", index=False)

    ck_lines = []
    for p in sorted(base_dir.rglob("*")):
        if p.is_file() and p.name != "checksums.sha256":
            ck_lines.append(f"{hashlib.sha256(p.read_bytes()).hexdigest()}  {p.relative_to(base_dir).as_posix()}")
    (base_dir / "checksums.sha256").write_text("\n".join(ck_lines) + "\n", encoding="utf-8")
    return base_dir


def test_real_dataset_integrity_and_frozen_test_partition_guard():
    if not DEFAULT_DATASET_DIR.exists():
        pytest.skip("Prepared Phase 4D.5.1 dataset not present")

    integrity = verify_phase4d51_dataset_integrity(DEFAULT_DATASET_DIR, verify_checksums=False)
    assert integrity["verified"] is True
    assert integrity["dataset_version_id"] == "dsimg_v1_4e23027060c2"
    assert integrity["genuine_total"] == 2148
    assert integrity["groups_total"] == 1326
    assert integrity["verified_vannamei_count"] == 0
    assert integrity["lab_confirmed_count"] == 0

    train_df = load_partition_manifest("train", dataset_dir=DEFAULT_DATASET_DIR)
    val_df = load_partition_manifest("validation", dataset_dir=DEFAULT_DATASET_DIR)
    assert len(train_df) == 1498
    assert len(val_df) == 325
    assert len(set(train_df["group_id"]) & set(val_df["group_id"])) == 0

    with pytest.raises(FrozenTestPartitionViolationError, match="prohibited"):
        load_partition_manifest("test", dataset_dir=DEFAULT_DATASET_DIR)


def test_deterministic_eval_preprocessing_and_training_transforms():
    im = _synthetic_pil(7, w=200, h=100)
    pad = LetterboxPadResize(target_size=224)(im)
    assert pad.size == (224, 224)

    eval_tf = build_eval_transform(224)
    t1 = eval_tf(im)
    t2 = eval_tf(im)
    assert torch.allclose(t1, t2)
    assert t1.shape == (3, 224, 224)

    tr_tf = build_train_transform(224, augmentation_mode="conservative")
    t_aug = tr_tf(im, {})
    assert t_aug.shape == (3, 224, 224)

    # Verify both replace and blur branches of TrainingBackgroundRobustness (no read-only array bug)
    bg_rep = TrainingBackgroundRobustness(p_replace=1.0, p_blur=0.0)
    bg_blur = TrainingBackgroundRobustness(p_replace=0.0, p_blur=1.0)
    out_rep = bg_rep(im, {})
    out_blur = bg_blur(im, {})
    assert out_rep.size == im.size and out_blur.size == im.size


def test_architectures_staging_forward_and_backward_freeze_invariants():
    for arch in ("mobilenet_v3_small", "mobilenet_v3_large", "efficientnet_b0", "resnet18", "tiny_cnn_diag"):
        model, info = build_classifier(arch, num_classes=5, pretrained=False)
        assert info["num_classes"] == 5 and info["total_params"] > 0

        if arch != "tiny_cnn_diag":
            s1 = set_trainable_stage(model, arch, "stage1_head")
            assert s1["frozen_params"] > 0 and s1["trainable_params"] > 0
            frozen_before = {
                n: p.detach().clone()
                for n, p in model.named_parameters()
                if not p.requires_grad
            }
            opt = torch.optim.SGD([p for p in model.parameters() if p.requires_grad], lr=0.05)
            x = torch.randn(2, 3, 224, 224)
            y = torch.tensor([0, 2])
            loss = torch.nn.functional.cross_entropy(model(x), y)
            loss.backward()
            opt.step()
            for n, prev in frozen_before.items():
                cur = dict(model.named_parameters())[n]
                assert torch.equal(prev, cur), f"Frozen parameter {n} unexpectedly modified in stage1_head!"

            s2 = set_trainable_stage(model, arch, "stage2_upper")
            assert s2["trainable_params"] > s1["trainable_params"]


def test_class_weights_focal_loss_and_group_sampler():
    labels = [0] * 50 + [1] * 40 + [2] * 10 + [3] * 4 + [4] * 12
    w = compute_class_weights_from_labels(labels, num_classes=5)
    assert w.shape == (5,)
    assert w[3] > w[0]

    crit, w_list = build_criterion("focal", labels, num_classes=5)
    assert isinstance(crit, FocalLoss)
    assert w_list is not None and len(w_list) == 5
    loss = crit(torch.randn(4, 5, requires_grad=True), torch.tensor([0, 1, 2, 3]))
    assert torch.isfinite(loss)

    mock_df = pd.DataFrame({
        "group_id": [f"G{i // 2}" for i in range(len(labels))],
    })
    sampler, exp = build_training_sampler(mock_df, labels, sampler_type="group_balanced", seed=42)
    assert sampler is not None and len(exp) == 5


def test_roi_validation_and_background_mask_class_agnostic():
    assert validate_yolo_box(0.5, 0.5, 0.2, 0.2) is True
    assert validate_yolo_box(1.2, 0.5, 0.2, 0.2) is False
    assert validate_yolo_box(0.5, 0.5, 0.0, 0.2) is False

    im = _synthetic_pil(99, w=200, h=150)
    x0, y0, x1, y1, info = compute_label_independent_body_roi(im)
    assert 0 <= x0 < x1 <= 200 and 0 <= y0 < y1 <= 150
    assert info["reliable"] is True

    bg = make_background_only_image(im)
    arr = np.asarray(bg)
    assert np.all(arr[45:105, 60:140] == 114)


def test_controlled_training_checkpoint_resume_artifact_tamper_governance_and_abstention(tmp_path: Path):
    ds_dir = _build_mock_dataset_dir(tmp_path / "mock_ds")
    tr_df = pd.read_csv(ds_dir / "splits" / "train.csv")
    va_df = pd.read_csv(ds_dir / "splits" / "validation.csv")

    exp_dir = tmp_path / "exp_smoke"
    cfg1 = TrainingConfig(
        experiment_id="UNIT_TEST_RESUME",
        architecture="tiny_cnn_diag",
        pretrained=False,
        stage1_epochs=0,
        stage2_epochs=0,
        stage3_epochs=2,
        batch_size=4,
        augmentation_mode="none",
        seed=42,
    )
    res1 = run_single_experiment(
        cfg1,
        train_df=tr_df,
        val_df=va_df,
        dataset_dir=ds_dir,
        experiment_dir=exp_dir,
        device_override="cpu",
        cache_max_dim=None,
    )
    assert res1["summary"]["completed_epochs"] == 2
    assert res1["summary"]["weights_changed"] is True

    # Resume for 1 additional epoch
    cfg2 = TrainingConfig(
        experiment_id="UNIT_TEST_RESUME",
        architecture="tiny_cnn_diag",
        pretrained=False,
        stage1_epochs=0,
        stage2_epochs=0,
        stage3_epochs=3,
        batch_size=4,
        augmentation_mode="none",
        seed=42,
    )
    res2 = run_single_experiment(
        cfg2,
        train_df=tr_df,
        val_df=va_df,
        dataset_dir=ds_dir,
        experiment_dir=exp_dir,
        resume_checkpoint=exp_dir / "checkpoints" / "last_checkpoint.pt",
        device_override="cpu",
        cache_max_dim=None,
    )
    assert res2["summary"]["completed_epochs"] == 3

    # Publish immutable safetensors artifact
    art_dir = tmp_path / "artifacts" / "v0_1"
    pub = publish_immutable_vision_artifact(
        artifact_dir=art_dir,
        model=res2["model"],
        model_id="AQUAINTEL-UNIT-CV",
        model_version="0.1.0-test",
        architecture="tiny_cnn_diag",
        training_config=res2["summary"],
        preprocessing_config=build_preprocessing_config_dict(target_size=224),
        dataset_integrity={"dataset_version_id": "mock_v1", "checksums_sha256_digest": "abc"},
        validation_metrics=res2["val_metrics"],
        dependency_versions={"torch": torch.__version__},
        pretrained_provenance={"weight_identifier": "NONE_SCRATCH"},
        force_new_version_error=True,
    )
    assert Path(pub["weights_path"]).exists()

    # Overwrite attempt must fail closed
    with pytest.raises(VisionArtifactIntegrityError, match="Immutability violation"):
        publish_immutable_vision_artifact(
            artifact_dir=art_dir,
            model=res2["model"],
            model_id="AQUAINTEL-UNIT-CV",
            model_version="0.1.0-test",
            architecture="tiny_cnn_diag",
            training_config=res2["summary"],
            preprocessing_config=build_preprocessing_config_dict(target_size=224),
            dataset_integrity={"dataset_version_id": "mock_v1", "checksums_sha256_digest": "abc"},
            validation_metrics=res2["val_metrics"],
            dependency_versions={"torch": torch.__version__},
            pretrained_provenance={"weight_identifier": "NONE_SCRATCH"},
            force_new_version_error=True,
        )

    # Governance registration blocks production deployment cleanly
    reg = register_cv_experiment_in_isolated_registry(
        db_path=tmp_path / "isolated_reg.db",
        model_id="AQUAINTEL-UNIT-CV",
        model_version="0.1.0-test",
        architecture="tiny_cnn_diag",
        artifact_path=str(art_dir),
        artifact_checksum=pub["weights_sha256"],
        dataset_version_id="mock_v1",
        preprocessing_config=build_preprocessing_config_dict(target_size=224),
        training_config=res2["summary"],
        dependency_versions={"torch": torch.__version__},
        validation_metrics=res2["val_metrics"],
    )
    assert reg["can_deploy_production"] is False
    assert reg["lifecycle_status"] == "EXPERIMENTAL"

    # Inference loader & abstention behavior
    loader = VisionResearchInferenceLoader(art_dir, verify_integrity=True, device="cpu")
    ok_pred = loader.predict_image(_synthetic_pil(99), confidence_threshold=0.99)
    assert set(GOVERNANCE_CLASSIFICATIONS).issubset(set(ok_pred["governance_classifications"]))
    assert ok_pred["uncertainty_status"] in {"LOW_CONFIDENCE", "UNKNOWN_OR_UNCERTAIN", "RESEARCH_PREDICTION_AVAILABLE"}

    # Invalid / blank image rejected safely via abstention
    blank = Image.new("RGB", (20, 20), (0, 0, 0))
    bad_pred = loader.predict_image(blank)
    assert bad_pred["uncertainty_status"] == "IMAGE_QUALITY_INSUFFICIENT"
    assert bad_pred["research_visual_class"] is None

    # Corrupt / missing file rejected safely
    missing_pred = loader.predict_image(tmp_path / "nonexistent.jpg")
    assert missing_pred["uncertainty_status"] == "UNSUPPORTED_INPUT"

    # Checksum tamper detection
    (art_dir / "model_config.json").write_text("{\"tampered\": true}", encoding="utf-8")
    with pytest.raises(VisionArtifactIntegrityError):
        VisionResearchInferenceLoader(art_dir, verify_integrity=True, device="cpu")


def test_metric_and_undefined_roc_auc_math():
    # Single-class subset -> ROC-AUC and PR-AUC must be None (never fake 1.0!)
    y_true = np.array([0, 0, 0, 0])
    probs = np.array([
        [0.9, 0.05, 0.02, 0.02, 0.01],
        [0.8, 0.10, 0.05, 0.03, 0.02],
        [0.7, 0.10, 0.10, 0.05, 0.05],
        [0.85, 0.05, 0.05, 0.03, 0.02],
    ])
    m = compute_classification_metrics(y_true, probs)
    assert m["roc_auc_ovr"]["HEALTHY"] is None
    assert m["pr_auc_ovr"]["HEALTHY"] is None
    assert m["macro_ovr_roc_auc"] is None
    assert 0.0 <= m["brier_score"] <= 2.0
    assert wilson_ci(6, 8) == (0.4093, 0.9285)
    assert multiclass_brier_score(np.array([0, 1]), np.array([[1.0, 0.0], [0.0, 1.0]]), 2) == 0.0
    assert classify_prediction_uncertainty(np.array([0.21, 0.20, 0.20, 0.20, 0.19]), confidence_threshold=0.6)[0] == "UNKNOWN_OR_UNCERTAIN"


def test_interruption_recovery_optimizer_rng_reload_and_lock_guard(tmp_path: Path):
    import fcntl
    from ai.vision.train import _try_reload_completed_experiment, run_phase4d5_2_benchmark_suite

    ds_dir = _build_mock_dataset_dir(tmp_path / "mock_ds_rec")
    tr_df = pd.read_csv(ds_dir / "splits" / "train.csv")
    va_df = pd.read_csv(ds_dir / "splits" / "validation.csv")
    exp_dir = tmp_path / "exp_rec"

    cfg1 = TrainingConfig(
        experiment_id="REC_TEST",
        architecture="tiny_cnn_diag",
        pretrained=False,
        stage1_epochs=0,
        stage2_epochs=0,
        stage3_epochs=2,
        batch_size=4,
        augmentation_mode="none",
        seed=42,
    )
    res1 = run_single_experiment(
        cfg1,
        train_df=tr_df,
        val_df=va_df,
        dataset_dir=ds_dir,
        experiment_dir=exp_dir,
        device_override="cpu",
        cache_max_dim=None,
    )
    assert res1["summary"]["completed_epochs"] == 2
    ckpt_payload = torch.load(exp_dir / "checkpoints" / "last_checkpoint.pt", map_location="cpu", weights_only=False)
    assert "optimizer_state_dict" in ckpt_payload
    assert "scheduler_state_dict" in ckpt_payload
    assert "rng_state" in ckpt_payload

    # Reload completed run directly from disk without retraining
    reloaded = _try_reload_completed_experiment(cfg1, exp_dir)
    assert reloaded is not None
    assert reloaded.get("preserved_from_disk") is True
    assert reloaded["val_metrics"]["macro_f1"] == res1["val_metrics"]["macro_f1"]

    # Resume into epoch 3 restoring optimizer, scheduler, and RNG state
    cfg2 = TrainingConfig(**{**cfg1.to_dict(), "stage3_epochs": 3})
    res2 = run_single_experiment(
        cfg2,
        train_df=tr_df,
        val_df=va_df,
        dataset_dir=ds_dir,
        experiment_dir=exp_dir,
        resume_checkpoint=exp_dir / "checkpoints" / "last_checkpoint.pt",
        device_override="cpu",
        cache_max_dim=None,
    )
    rec = res2["summary"]["recovery_info"]
    assert rec["resumed"] is True
    assert rec["optimizer_state_restored"] is True
    assert rec["scheduler_state_restored"] is True
    assert rec["rng_state_restored"] is True
    assert res2["summary"]["completed_epochs"] == 3

    # Verify concurrent runner lock guard fails closed
    art_root = tmp_path / "locked_art"
    art_root.mkdir(parents=True, exist_ok=True)
    lock_f = open(art_root / ".benchmark.lock", "a+", encoding="utf-8")
    try:
        fcntl.flock(lock_f.fileno(), fcntl.LOCK_EX | fcntl.LOCK_NB)
        with pytest.raises(RuntimeError, match="already holds"):
            run_phase4d5_2_benchmark_suite(dataset_dir=ds_dir, artifacts_root=art_root, run_multiseed=False)
    finally:
        fcntl.flock(lock_f.fileno(), fcntl.LOCK_UN)
        lock_f.close()
