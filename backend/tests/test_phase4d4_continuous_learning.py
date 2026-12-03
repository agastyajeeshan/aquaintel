"""
AquaIntel — Phase 4D.4 Continuous Learning, Feedback Loops, Active Learning & MLOps Governance Test Suite
Covers:
1. Secure Multi-Format Dataset Ingestion, Archive Traversal Defense & Image Manifest Inspection
2. Structural & Scientific Data Quality Engine (preserving true environmental stress)
3. Immutable Dataset Versioning & Tenant Scoping
4. Verified Feedback Lifecycle, Ground-Truth Separation & Revision History
5. Leakage-Free Training Dataset Construction & Training-Only Preprocessing
6. Active Learning Candidate Selection, Budgets, Class Diversity & Uncalibrated Labeling
7. Retraining Trigger Policies, Durable Orchestrator, Atomicity, Cancellation, Retries & Recovery
8. Bounded HPO & Domain-Specific Trainers (Water Quality, Disease, Feeding, Growth)
9. Independent Model Evaluation & Safety-Gated Champion-Challenger Comparison
10. Model Artifact Integrity, Governance Approvals, Isolated Promotion/Rollback & Shadow Inference
11. End-to-End API Security (Auth, Roles, Demo Viewer, Cross-Farm Isolation) & Actuator Safety Invariants
12. Isolated Reversible Schema Verification
"""

import io
import json
import os
import zipfile
from datetime import datetime, timedelta, timezone
from pathlib import Path

import numpy as np
import pandas as pd
import pytest
from fastapi.testclient import TestClient
from sqlalchemy import create_engine, inspect

from app.main import app
from app.database import Base, SessionLocal
from app.models import (
    Farm,
    Pond,
    PredictionRecord,
    PredictionObservationMatch,
    ModelDriftLog,
    User,
    DatasetVersionRecord,
    TrainingJobRecord,
    ModelArtifactRecord,
    ModelEvaluationRecord,
    VerifiedFeedbackRecord,
    ActiveLearningCandidateRecord,
    DeviceCommand,
)
from app.core.security import create_access_token
from app.core.actuator_safety import ActuatorSafetyGate

from ai.data_ops import (
    DatasetIngestionEngine,
    DatasetIngestionError,
    UnsafeFileError,
    DataQualityEngine,
)
from ai.learning import (
    VerifiedFeedbackService,
    TrainingDatasetBuilder,
    SplitStrategy,
    LeakagePreventionError,
    ActiveLearningEngine,
)
from ai.training.triggers import RetrainingTriggerEngine, RetrainingTriggerType
from ai.training.orchestrator import TrainingOrchestrator
from ai.training.artifact_manager import ModelArtifactManager, ArtifactIntegrityError
from ai.evaluation import IndependentModelEvaluator, ChampionChallengerEvaluator, ComparisonVerdict
from ai.governance import ModelGovernanceService, GovernanceViolationError
from ai.inference.shadow_runner import ShadowInferenceService
from ai.registry.model_registry import ModelRegistry, ModelLifecycleStatus

client = TestClient(app)


# ==============================================================================
# Fixtures
# ==============================================================================

@pytest.fixture
def db_session():
    session = SessionLocal()
    try:
        yield session
    finally:
        session.close()


@pytest.fixture
def tenant_setup(db_session):
    """Creates Farm 301 & Farm 302 with users across all roles for isolated MLOps testing."""
    for fid, fname in [(301, "Farm 301 Nellore North"), (302, "Farm 302 Kakinada South")]:
        if not db_session.query(Farm).filter(Farm.id == fid).first():
            db_session.add(Farm(id=fid, name=fname, location="Andhra Pradesh", total_area_ha=6.0, pond_count=2))
    db_session.flush()

    for pid, fid, pnum in [(3011, 301, 3011), (3012, 301, 3012), (3021, 302, 3021)]:
        if not db_session.query(Pond).filter(Pond.id == pid).first():
            db_session.add(Pond(id=pid, farm_id=fid, pond_number=pnum, name=f"Pond {pnum}", area_ha=1.0))

    users_spec = [
        ("mlops_admin", "ADMIN", None, True),
        ("mlops_mgr_301", "FARM_MANAGER", 301, True),
        ("mlops_mgr_302", "FARM_MANAGER", 302, True),
        ("mlops_op_301", "OPERATOR", 301, True),
        ("mlops_viewer_301", "VIEWER", 301, True),
        ("mlops_inactive", "FARM_MANAGER", 301, False),
    ]
    tokens = {}
    for uname, role, fid, active in users_spec:
        u = db_session.query(User).filter(User.username == uname).first()
        if not u:
            u = User(
                username=uname,
                email=f"{uname}@aquaintel.test",
                hashed_password="x",
                full_name=uname,
                role=role,
                farm_id=fid,
                is_active=active,
            )
            db_session.add(u)
            db_session.flush()
        else:
            u.role = role
            u.farm_id = fid
            u.is_active = active
        tokens[uname] = {"Authorization": f"Bearer {create_access_token({'sub': uname})}"}

    tokens["demo_viewer"] = {"Authorization": f"Bearer {create_access_token({'sub': 'demo_user'})}"}
    db_session.commit()
    return tokens


def _make_disease_csv(n_rows: int = 40, seed: int = 42, include_bad_row: bool = False) -> bytes:
    rng = np.random.default_rng(seed)
    classes = ["HEALTHY", "WSSV", "VIBRIOSIS", "AHPND_EMS"]
    rows = []
    t0 = datetime(2026, 10, 1, tzinfo=timezone.utc)
    for i in range(n_rows):
        cls = classes[i % len(classes)]
        do_val = 2.5 if cls == "WSSV" else (6.5 if cls == "HEALTHY" else 4.2)
        rows.append({
            "record_id": f"REC-{seed}-{i:04d}",
            "farm_id": 301 + (i % 3),
            "pond_id": 3011 + (i % 3),
            "timestamp_utc": (t0 + timedelta(hours=i * 6)).isoformat(),
            "species": "Litopenaeus vannamei",
            "culture_day": int(20 + (i % 80)),
            "temperature_c": round(float(28.0 + rng.normal(0, 1.2)), 2),
            "do_mg_l": round(float(max(0.5, do_val + rng.normal(0, 0.4))), 2),
            "ph": round(float(7.8 + rng.normal(0, 0.2)), 2),
            "salinity_ppt": 18.5,
            "tan_mg_l": 0.05 if cls == "HEALTHY" else 0.18,
            "unionized_nh3_mg_l": 0.01 if cls == "HEALTHY" else 0.06,
            "turbidity_ntu": 28.0,
            "water_level_m": 1.2,
            "disease_label": cls,
            "label_source": "LAB_PCR_ASSAY",
        })
    if include_bad_row:
        rows.append({
            "record_id": f"REC-{seed}-BAD",
            "farm_id": 301,
            "pond_id": 3011,
            "timestamp_utc": (t0 + timedelta(hours=999)).isoformat(),
            "species": "Litopenaeus vannamei",
            "culture_day": 45,
            "temperature_c": 29.0,
            "do_mg_l": 95.0,  # Physically impossible (> 25.0 mg/L)
            "ph": 8.0,
            "salinity_ppt": 18.0,
            "tan_mg_l": 0.05,
            "unionized_nh3_mg_l": 0.01,
            "turbidity_ntu": 25.0,
            "water_level_m": 1.2,
            "disease_label": "HEALTHY",
            "label_source": "LAB_PCR_ASSAY",
        })
    return pd.DataFrame(rows).to_csv(index=False).encode("utf-8")


# ==============================================================================
# 1. DATASET INGESTION, DATA QUALITY & VERSIONING TESTS
# ==============================================================================

class TestStageADataFoundation:
    def test_ingest_valid_csv_json_jsonl_and_immutability(self, db_session, tmp_path, tenant_setup):
        csv_bytes = _make_disease_csv(24, seed=10)
        rec_csv, df_csv, _ = DatasetIngestionEngine.ingest_dataset(
            db=db_session,
            dataset_id="DS-PCR-TEST",
            dataset_name="PCR Verified Field Trial",
            domain="DISEASE_RISK",
            version="1.0.0",
            raw_bytes=csv_bytes,
            file_format="csv",
            provenance_classification="LAB_CONFIRMED",
            creator_identity="mlops_mgr_301",
            farm_id=301,
            storage_root=tmp_path,
        )
        assert rec_csv.version_id == "F301::DS-PCR-TEST::1.0.0"
        assert rec_csv.is_synthetic is False
        assert rec_csv.sample_count == 24
        assert rec_csv.source == "UNKNOWN"  # Unknown metadata stays UNKNOWN
        assert rec_csv.license == "UNKNOWN"

        # Immutability: overwriting same dataset_id + version fails
        with pytest.raises(DatasetIngestionError, match="Immutability violation"):
            DatasetIngestionEngine.ingest_dataset(
                db=db_session,
                dataset_id="DS-PCR-TEST",
                dataset_name="Duplicate",
                domain="DISEASE_RISK",
                version="1.0.0",
                raw_bytes=csv_bytes,
                file_format="csv",
                provenance_classification="LAB_CONFIRMED",
                creator_identity="mlops_mgr_301",
                farm_id=301,
                storage_root=tmp_path,
            )

        # JSON & JSONL ingestion
        json_bytes = df_csv.head(10).to_json(orient="records").encode("utf-8")
        rec_json, _, _ = DatasetIngestionEngine.ingest_dataset(
            db=db_session,
            dataset_id="DS-PCR-JSON",
            dataset_name="JSON Trial",
            domain="DISEASE_RISK",
            version="1.0.0",
            raw_bytes=json_bytes,
            file_format="json",
            provenance_classification="RESEARCH_DATA",
            creator_identity="mlops_mgr_301",
            farm_id=301,
            storage_root=tmp_path,
        )
        assert rec_json.sample_count == 10

        jsonl_bytes = "\n".join(json.dumps(r) for r in df_csv.head(8).to_dict(orient="records")).encode("utf-8")
        rec_jsonl, _, _ = DatasetIngestionEngine.ingest_dataset(
            db=db_session,
            dataset_id="DS-PCR-JSONL",
            dataset_name="JSONL Trial",
            domain="DISEASE_RISK",
            version="1.0.0",
            raw_bytes=jsonl_bytes,
            file_format="jsonl",
            provenance_classification="EXPERT_ANNOTATED",
            creator_identity="mlops_mgr_301",
            farm_id=301,
            storage_root=tmp_path,
        )
        assert rec_jsonl.sample_count == 8

    def test_unsafe_file_rejection_and_archive_path_traversal(self, tmp_path):
        # 1. Unsafe extension
        with pytest.raises(UnsafeFileError):
            DatasetIngestionEngine.parse_tabular_bytes(b"fake_pickle_bytes", "csv", filename="payload.pkl")

        # 2. Size limit
        with pytest.raises(UnsafeFileError):
            DatasetIngestionEngine.parse_tabular_bytes(b"a,b\n1,2\n", "csv", filename="ok.csv", max_file_bytes=4)

        # 3. Malformed CSV/JSON
        with pytest.raises(DatasetIngestionError):
            DatasetIngestionEngine.parse_tabular_bytes(b"{not valid json", "json", filename="bad.json")

        # 4. Path traversal in ZIP archive
        bad_zip = tmp_path / "evil_traversal.zip"
        with zipfile.ZipFile(bad_zip, "w") as zf:
            zf.writestr("../../outside.csv", "a,b\n1,2\n")
        with pytest.raises(UnsafeFileError, match="traversal"):
            DatasetIngestionEngine.safe_extract_zip(bad_zip, tmp_path / "extract")

        # 5. Zip entry count limit
        many_zip = tmp_path / "too_many.zip"
        with zipfile.ZipFile(many_zip, "w") as zf:
            for i in range(5):
                zf.writestr(f"f{i}.csv", "x\n1\n")
        with pytest.raises(UnsafeFileError, match="entry count"):
            DatasetIngestionEngine.safe_extract_zip(many_zip, tmp_path / "extract2", max_entries=3)

    def test_image_manifest_tigershrimp_and_genuine_vs_augmented(self, db_session, tmp_path, tenant_setup):
        # Test TigerShrimpBD manifest + genuine vs augmented accounting (no inflation!)
        manifest = [
            {"image_path": "wssv/img_001.jpg", "disease_label": "WSSV", "species": "Penaeus monodon", "is_augmented": False},
            {"image_path": "wssv/img_001_rot90.jpg", "disease_label": "WSSV", "species": "Penaeus monodon", "is_augmented": True},
            {"image_path": "healthy/img_002.jpg", "disease_label": "HEALTHY", "species": "Penaeus monodon", "is_augmented": False},
        ]
        rec, _, audit = DatasetIngestionEngine.ingest_dataset(
            db=db_session,
            dataset_id="DS-TIGERSHRIMP-BD-MANIFEST",
            dataset_name="TigerShrimpBD Audit Manifest",
            domain="DISEASE_IMAGE_CLASSIFICATION",
            version="1.0.0",
            raw_bytes=json.dumps({"images": manifest}).encode("utf-8"),
            file_format="image_manifest",
            provenance_classification="RESEARCH_DATA",
            creator_identity="mlops_admin",
            farm_id=301,
            species="Penaeus monodon",
            storage_root=tmp_path,
            filename="manifest.json",
        )
        assert audit["genuine_images_by_class"]["WSSV"] == 1
        assert audit["augmented_images_by_class"]["WSSV"] == 1
        assert audit["class_readiness_vs_1000_target"]["WSSV"]["deficit_to_target"] == 999
        assert "Penaeus monodon" in audit["cross_species_warning"]

        # Traversal in image manifest rejected
        bad_manifest = [{"image_path": "../secret/img.jpg", "disease_label": "WSSV"}]
        with pytest.raises(UnsafeFileError):
            DatasetIngestionEngine.ingest_dataset(
                db=db_session,
                dataset_id="DS-BAD-IMG",
                dataset_name="Bad Path Manifest",
                domain="DISEASE_IMAGE_CLASSIFICATION",
                version="1.0.0",
                raw_bytes=json.dumps(bad_manifest).encode("utf-8"),
                file_format="image_manifest",
                provenance_classification="RESEARCH_DATA",
                creator_identity="mlops_admin",
                farm_id=301,
                storage_root=tmp_path,
                filename="bad_manifest.json",
            )

    def test_quality_engine_preserves_critical_stress_and_cleans_child_version(self, db_session, tmp_path, tenant_setup):
        # Dataset with genuine critical hypoxia (1.9 mg/L DO) + 1 physically impossible value (95.0 mg/L DO)
        # Also test cm -> m unit conversion (120 cm -> 1.2 m)
        csv_bytes = _make_disease_csv(20, seed=77, include_bad_row=True)
        df_mod = pd.read_csv(io.BytesIO(csv_bytes))
        df_mod.loc[0, "do_mg_l"] = 1.9
        df_mod["water_level_m"] = 120.0
        csv_bytes2 = df_mod.to_csv(index=False).encode("utf-8")

        rec, _, _ = DatasetIngestionEngine.ingest_dataset(
            db=db_session,
            dataset_id="DS-QUAL-STRESS",
            dataset_name="Quality Stress Preservation Trial",
            domain="DISEASE_RISK",
            version="1.0.0",
            raw_bytes=csv_bytes2,
            file_format="csv",
            provenance_classification="LAB_CONFIRMED",
            creator_identity="mlops_mgr_301",
            farm_id=301,
            measurement_units={"do_mg_l": "mg/L", "water_level_m": "cm"},  # test unit conversion
            storage_root=tmp_path,
        )
        rep, clean_child = DataQualityEngine.validate_and_record(
            db=db_session,
            version_id=rec.version_id,
            create_clean_version=True,
            creator_identity="mlops_mgr_301",
            storage_root=tmp_path,
        )
        assert rep.total_samples == 21
        assert rep.invalid_samples == 1  # only the 95.0 mg/L impossible row
        assert rep.valid_samples == 20
        assert rep.scientific_stress_preserved_count >= 1  # 1.9 mg/L hypoxia preserved!
        assert rep.unit_conversion_summary["water_level_m"]["to_unit"] == "m"
        assert clean_child is not None
        assert clean_child.parent_version == "1.0.0"
        assert clean_child.sample_count == 20
        # Original dataset untouched
        assert rec.sample_count == 21

    def test_synthetic_dataset_quarantine(self, db_session, tmp_path, tenant_setup):
        csv_bytes = _make_disease_csv(12, seed=99)
        rec, _, _ = DatasetIngestionEngine.ingest_dataset(
            db=db_session,
            dataset_id="DS-SYNTH-Q",
            dataset_name="Synthetic Quarantine Fixture",
            domain="DISEASE_RISK",
            version="1.0.0",
            raw_bytes=csv_bytes,
            file_format="csv",
            provenance_classification="SYNTHETIC_DATA",
            creator_identity="mlops_mgr_301",
            farm_id=301,
            storage_root=tmp_path,
        )
        assert rec.is_synthetic is True
        assert rec.approval_status == "QUARANTINED"
        rep, _ = DataQualityEngine.validate_and_record(db=db_session, version_id=rec.version_id)
        assert rep.training_eligible is False


# ==============================================================================
# 2. FEEDBACK, LEAKAGE-FREE DATASET BUILDER & ACTIVE LEARNING TESTS
# ==============================================================================

class TestStageBFeedbackAndActiveLearning:
    def test_feedback_lifecycle_ground_truth_rules_and_revision_history(self, db_session, tenant_setup):
        now = datetime.now(timezone.utc)
        # 1. User agreement does NOT qualify as scientific ground truth
        fb_agree = VerifiedFeedbackService.submit_feedback(
            db=db_session,
            farm_id=301,
            pond_id=3011,
            feedback_type="EXPERT_DISEASE_REVIEW",
            label_value={"disease_label": "HEALTHY"},
            observation_timestamp=now,
            verification_method="USER_AGREEMENT",
            label_source="UI_CLICK",
            provenance="EXPERT_ANNOTATED",
            submitted_by="mlops_op_301",
        )
        fb_agree = VerifiedFeedbackService.transition_feedback(
            db=db_session, feedback_id=fb_agree.feedback_id, farm_id=301,
            target_status="VERIFIED", reviewer_identity="mlops_mgr_301",
        )
        assert fb_agree.verification_status == "VERIFIED"
        assert fb_agree.training_eligible is False

        # 2. Dispensed feed adherence does NOT qualify as biological consumption training truth
        fb_disp = VerifiedFeedbackService.submit_feedback(
            db=db_session,
            farm_id=301,
            pond_id=3011,
            feedback_type="FEEDING_OBSERVATION",
            label_value={"dispensed_kg": 42.0},
            observation_timestamp=now,
            verification_method="FEEDER_LOG",
            label_source="SOLAR_FEEDER",
            provenance="DISPENSED_FEED_ADHERENCE",
            submitted_by="mlops_op_301",
        )
        fb_disp = VerifiedFeedbackService.transition_feedback(
            db=db_session, feedback_id=fb_disp.feedback_id, farm_id=301,
            target_status="VERIFIED", reviewer_identity="mlops_mgr_301",
        )
        assert fb_disp.training_eligible is False

        # 3. Genuine LAB_PCR_ASSAY verification qualifies and supports superseding revision history
        fb_pcr = VerifiedFeedbackService.submit_feedback(
            db=db_session,
            farm_id=301,
            pond_id=3011,
            feedback_type="LAB_PCR_DISEASE",
            label_value={"disease_label": "WSSV", "ct_value": 24.5},
            observation_timestamp=now,
            verification_method="LAB_PCR_ASSAY",
            label_source="CENTRAL_LAB",
            provenance="LAB_CONFIRMED",
            submitted_by="mlops_mgr_301",
        )
        fb_pcr = VerifiedFeedbackService.transition_feedback(
            db=db_session, feedback_id=fb_pcr.feedback_id, farm_id=301,
            target_status="UNDER_REVIEW", reviewer_identity="mlops_mgr_301",
        )
        fb_pcr = VerifiedFeedbackService.transition_feedback(
            db=db_session, feedback_id=fb_pcr.feedback_id, farm_id=301,
            target_status="VERIFIED", reviewer_identity="mlops_mgr_301",
        )
        assert fb_pcr.training_eligible is True
        assert fb_pcr.revision_number == 3
        assert len(fb_pcr.revision_history) == 3

        # Supersede with confirmatory update
        old_r, new_r = VerifiedFeedbackService.supersede_feedback(
            db=db_session,
            old_feedback_id=fb_pcr.feedback_id,
            farm_id=301,
            new_label_value={"disease_label": "WSSV", "ct_value": 23.1},
            reviewer_identity="mlops_mgr_301",
            verification_method="LAB_PCR_ASSAY",
            provenance="LAB_CONFIRMED",
        )
        assert old_r.verification_status == "SUPERSEDED"
        assert new_r.revision_number >= 4

    def test_training_dataset_builder_leakage_prevention_and_splits(self):
        # 1. Temporal leakage detection
        t_iss = datetime(2026, 11, 10, 12, 0, tzinfo=timezone.utc)
        bad_df = pd.DataFrame([
            {"issuance_timestamp": t_iss.isoformat(), "observation_timestamp": (t_iss - timedelta(hours=1)).isoformat(), "do_mg_l": 5.5, "disease_label": "HEALTHY"}
        ])
        with pytest.raises(LeakagePreventionError, match="Temporal leakage"):
            TrainingDatasetBuilder.check_temporal_leakage(bad_df)

        # 2. Future feature timestamp leakage detection
        bad_feat_df = pd.DataFrame([
            {"issuance_timestamp": t_iss.isoformat(), "observation_timestamp": (t_iss + timedelta(hours=3)).isoformat(), "feat_ts": (t_iss + timedelta(minutes=10)).isoformat()}
        ])
        with pytest.raises(LeakagePreventionError, match="Future feature leakage"):
            TrainingDatasetBuilder.check_temporal_leakage(bad_feat_df, feature_ts_cols=["feat_ts"])

        # 3. AI_PREDICTION label echo rejection
        echo_df = pd.DataFrame([
            {"do_mg_l": float(i), "temperature_c": 29.0, "disease_label": "HEALTHY", "label_source": "AI_PREDICTION"}
            for i in range(10)
        ])
        with pytest.raises(LeakagePreventionError, match="AI_PREDICTION"):
            TrainingDatasetBuilder.build_splits_from_dataframe(
                df=echo_df, feature_columns=["do_mg_l", "temperature_c"], target_column="disease_label",
                domain="DISEASE_RISK", dataset_version_id="ECHO-TEST"
            )

        # 4. Duplicate leakage prevention & train-only preprocessing isolation
        df_clean = pd.read_csv(io.BytesIO(_make_disease_csv(30, seed=55)))
        # Add exact duplicate row that must be deduplicated cleanly across splits
        df_with_dup = pd.concat([df_clean, df_clean.iloc[[0]]], ignore_index=True)
        # Put extreme value in the last chronological rows (test split) to prove train median/mean unaffected
        df_with_dup.loc[df_with_dup.index[-2], "do_mg_l"] = 24.5

        cohort1 = TrainingDatasetBuilder.build_splits_from_dataframe(
            df=df_with_dup,
            feature_columns=["do_mg_l", "temperature_c", "ph"],
            target_column="disease_label",
            domain="DISEASE_RISK",
            dataset_version_id="CLEAN-TEST",
            split_strategy=SplitStrategy.CHRONOLOGICAL,
            random_seed=42,
        )
        cohort2 = TrainingDatasetBuilder.build_splits_from_dataframe(
            df=df_with_dup,
            feature_columns=["do_mg_l", "temperature_c", "ph"],
            target_column="disease_label",
            domain="DISEASE_RISK",
            dataset_version_id="CLEAN-TEST",
            split_strategy=SplitStrategy.CHRONOLOGICAL,
            random_seed=42,
        )
        assert cohort1["removed_cross_split_duplicates"] == 1
        assert cohort1["cohort_fingerprint"] == cohort2["cohort_fingerprint"]
        train_only_mean = float(cohort1["train_df"]["do_mg_l"].mean())
        assert abs(cohort1["preprocessing_fitted_on_train_only"]["scaler_means"]["do_mg_l"] - train_only_mean) < 1e-4

        # 5. Image group split keeps original + augmented together
        img_rows = []
        for idx in range(6):
            img_rows.append({"original_image_id": f"ORIG-{idx}", "do_mg_l": float(4 + idx), "disease_label": "WSSV" if idx % 2 else "HEALTHY"})
            img_rows.append({"original_image_id": f"ORIG-{idx}", "do_mg_l": float(4.1 + idx), "disease_label": "WSSV" if idx % 2 else "HEALTHY"})
        img_cohort = TrainingDatasetBuilder.build_splits_from_dataframe(
            df=pd.DataFrame(img_rows),
            feature_columns=["do_mg_l"],
            target_column="disease_label",
            domain="DISEASE_IMAGE_CLASSIFICATION",
            dataset_version_id="IMG-GRP",
            split_strategy=SplitStrategy.IMAGE_GROUP_BY_ORIGINAL,
            random_seed=42,
        )
        tr_ids = set(img_cohort["train_df"]["original_image_id"])
        te_ids = set(img_cohort["test_df"]["original_image_id"])
        assert tr_ids.isdisjoint(te_ids)

    def test_active_learning_selection_budget_dedup_and_human_review(self, db_session, tenant_setup):
        now = datetime.now(timezone.utc)
        # Create predictions with real probabilities (uncalibrated) and one without probabilities
        preds_spec = [
            ("PRED-AL-01", {"pathogen_probability_distribution": {"WSSV": 0.48, "HEALTHY": 0.52}, "top_predicted_condition": "HEALTHY"}, {"calibration_status": "UNCALIBRATED_EXPERIMENTAL_ESTIMATE"}),
            ("PRED-AL-02", {"pathogen_probability_distribution": {"WSSV": 0.90, "HEALTHY": 0.10}, "top_predicted_condition": "WSSV"}, {"calibration_status": "UNCALIBRATED_EXPERIMENTAL_ESTIMATE"}),
            ("PRED-AL-03", {"top_predicted_condition": "VIBRIOSIS"}, {"calibration_status": "UNCALIBRATED_EXPERIMENTAL_ESTIMATE"}),  # Missing probs -> no fabricated confidence
        ]
        for pid, pval, conf in preds_spec:
            if not db_session.query(PredictionRecord).filter(PredictionRecord.prediction_id == pid).first():
                db_session.add(PredictionRecord(
                    prediction_id=pid,
                    farm_id=301,
                    pond_id=3011,
                    domain="DISEASE_RISK",
                    prediction_type="DISEASE_RISK_ASSESSMENT",
                    model_id="AQUAINTEL-RF-DISEASE-V1.0-SYNTHETIC",
                    model_version="1.0.0-synthetic",
                    prediction_timestamp=now,
                    predicted_value=pval,
                    confidence_or_uncertainty=conf,
                    is_simulated=False,
                    input_data_refs={"temperature_c": 29.0, "do_mg_l": 4.1, "ph": 7.9},
                ))
        db_session.commit()

        cands = ActiveLearningEngine.select_candidates(
            db=db_session,
            farm_id=301,
            domain="DISEASE_RISK",
            review_budget=2,
            max_per_class=2,
        )
        assert len(cands) == 2
        assert all(c.uncertainty_classification == "HEURISTIC_UNCALIBRATED" for c in cands)
        # Re-running with same predictions respects duplicate prevention
        cands_dup = ActiveLearningEngine.select_candidates(
            db=db_session,
            farm_id=301,
            domain="DISEASE_RISK",
            review_budget=10,
        )
        assert all(c.prediction_id != "PRED-AL-01" for c in cands_dup)

        # Submit human review creating verified PCR feedback
        reviewed, fb = ActiveLearningEngine.submit_human_review(
            db=db_session,
            candidate_id=cands[0].candidate_id,
            farm_id=301,
            reviewer_identity="mlops_mgr_301",
            verified_label={"disease_label": "WSSV"},
            verification_method="LAB_PCR_ASSAY",
            label_source="LAB_REPORT_001",
            provenance="LAB_CONFIRMED",
        )
        assert reviewed.review_status == "REVIEWED_VERIFIED"
        assert fb is not None and fb.training_eligible is True


# ==============================================================================
# 3. TRAINING ORCHESTRATION, ALL 4 DOMAIN TRAINERS, EVALUATION & GOVERNANCE
# ==============================================================================

class TestStageCAndDTrainingEvaluationGovernance:
    def test_durable_training_all_four_domains_hpo_triggers_and_artifacts(self, db_session, tmp_path, tenant_setup):
        # 1. Disease Risk Training (Field-labeled real-format test fixture -> candidate evaluated, never auto-deployed)
        dis_csv = _make_disease_csv(40, seed=101)
        ds_dis, _, _ = DatasetIngestionEngine.ingest_dataset(
            db=db_session,
            dataset_id="DS-TRAIN-DIS",
            dataset_name="Field PCR Test Fixture",
            domain="DISEASE_RISK",
            version="1.0.0",
            raw_bytes=dis_csv,
            file_format="csv",
            provenance_classification="LAB_CONFIRMED",
            creator_identity="mlops_admin",
            farm_id=301,
            storage_root=tmp_path,
        )
        DataQualityEngine.validate_and_record(db=db_session, version_id=ds_dis.version_id)
        ds_dis.approval_status = "APPROVED"
        db_session.commit()

        # Scheduled trigger is disabled by default
        trig_sched = RetrainingTriggerEngine.evaluate_trigger_eligibility(
            db=db_session, farm_id=301, domain="DISEASE_RISK", dataset_version_id=ds_dis.version_id,
            trigger_type=RetrainingTriggerType.SCHEDULED_EVALUATION.value,
        )
        assert trig_sched["eligible"] is False
        assert trig_sched["auto_deploy_authorized"] is False

        # Manual trigger eligible
        trig_ok = RetrainingTriggerEngine.evaluate_trigger_eligibility(
            db=db_session, farm_id=301, domain="DISEASE_RISK", dataset_version_id=ds_dis.version_id,
            trigger_type=RetrainingTriggerType.MANUAL_AUTHORIZED.value,
        )
        assert trig_ok["eligible"] is True

        # Idempotent submission + atomic claiming + execution
        t_cfg = {
            "feature_columns": ["culture_day", "temperature_c", "do_mg_l", "ph", "salinity_ppt", "tan_mg_l", "unionized_nh3_mg_l"],
            "target_column": "disease_label",
            "candidate_model_id": "AQUAINTEL-CAND-DIS-TEST1",
            "candidate_version": "2.0.1-cand",
        }
        job1 = TrainingOrchestrator.submit_job(
            db=db_session, farm_id=301, domain="DISEASE_RISK", dataset_version_id=ds_dis.version_id,
            requested_by="mlops_mgr_301", training_config=t_cfg,
            hpo_config={"method": "grid", "max_trials": 2}, idempotency_key="idem-dis-1",
        )
        job1_dup = TrainingOrchestrator.submit_job(
            db=db_session, farm_id=301, domain="DISEASE_RISK", dataset_version_id=ds_dis.version_id,
            requested_by="mlops_mgr_301", training_config=t_cfg, idempotency_key="idem-dis-1",
        )
        assert job1.job_id == job1_dup.job_id

        executed_dis = TrainingOrchestrator.execute_job(db=db_session, job_id=job1.job_id, artifacts_root=tmp_path)
        assert executed_dis.status == "COMPLETED"
        assert executed_dis.progress_pct == 100.0
        assert executed_dis.evaluation_results["metrics"]["macro_f1"] is not None
        assert len(executed_dis.trials) == 2

        # Repeated retraining on unchanged dataset is blocked cleanly
        trig_repeat = RetrainingTriggerEngine.evaluate_trigger_eligibility(
            db=db_session, farm_id=301, domain="DISEASE_RISK", dataset_version_id=ds_dis.version_id,
        )
        assert trig_repeat["eligible"] is False
        assert any("unchanged" in r.lower() for r in trig_repeat["reasons"])

        # Verify candidate in ModelRegistry is EVALUATED, NOT APPROVED or DEPLOYED
        reg_cand = ModelRegistry.get_model("AQUAINTEL-CAND-DIS-TEST1")
        assert reg_cand.lifecycle_status == ModelLifecycleStatus.EVALUATED

        # 2. Water Quality Training (multi-horizon regression + persistence skill)
        wq_rows = []
        t0 = datetime(2026, 10, 1, tzinfo=timezone.utc)
        for i in range(36):
            init_do = 5.0 + 0.5 * np.sin(i / 4.0)
            h_hrs = [3, 6, 12, 24][i % 4]
            wq_rows.append({
                "timestamp_utc": (t0 + timedelta(hours=i * 2)).isoformat(),
                "init_do": round(float(init_do), 3),
                "temperature_c": 29.0 + (i % 4) * 0.4,
                "air_temperature_c": 30.5,
                "horizon_hours": h_hrs,
                "target_do": round(float(init_do - 0.03 * h_hrs + 0.1 * np.cos(i)), 3),
            })
        ds_wq, _, _ = DatasetIngestionEngine.ingest_dataset(
            db=db_session, dataset_id="DS-TRAIN-WQ", dataset_name="WQ Horizon Test", domain="WATER_QUALITY",
            version="1.0.0", raw_bytes=pd.DataFrame(wq_rows).to_csv(index=False).encode("utf-8"),
            file_format="csv", provenance_classification="REAL_MEASURED", creator_identity="mlops_admin",
            farm_id=301, storage_root=tmp_path,
        )
        job_wq = TrainingOrchestrator.submit_job(
            db=db_session, farm_id=301, domain="WATER_QUALITY", dataset_version_id=ds_wq.version_id,
            requested_by="mlops_admin",
            training_config={
                "feature_columns": ["init_do", "temperature_c", "air_temperature_c", "horizon_hours"],
                "target_column": "target_do",
                "candidate_model_id": "AQUAINTEL-CAND-WQ-TEST1",
                "candidate_version": "2.1.0-cand",
            },
            hpo_config={"method": "grid", "max_trials": 3},
        )
        ex_wq = TrainingOrchestrator.execute_job(db=db_session, job_id=job_wq.job_id, artifacts_root=tmp_path)
        assert ex_wq.status == "COMPLETED"
        assert "horizon_breakdown" in ex_wq.evaluation_results["metrics"]

        # 3. Feeding Optimization Training
        feed_rows = [
            {"timestamp_utc": (t0 + timedelta(days=i)).isoformat(), "doc": 20 + i, "biomass_kg": 400 + i * 25.0,
             "do_mg_l": 5.8, "temp_c": 29.5, "recommended_feed_kg": round((400 + i * 25.0) * 0.03, 2)}
            for i in range(25)
        ]
        ds_feed, _, _ = DatasetIngestionEngine.ingest_dataset(
            db=db_session, dataset_id="DS-TRAIN-FEED", dataset_name="Feeding Schedule Fixture", domain="SMART_FEEDING",
            version="1.0.0", raw_bytes=pd.DataFrame(feed_rows).to_csv(index=False).encode("utf-8"),
            file_format="csv", provenance_classification="REAL_MEASURED", creator_identity="mlops_admin",
            farm_id=301, storage_root=tmp_path,
        )
        job_feed = TrainingOrchestrator.submit_job(
            db=db_session, farm_id=301, domain="SMART_FEEDING", dataset_version_id=ds_feed.version_id,
            requested_by="mlops_admin",
            training_config={
                "feature_columns": ["doc", "biomass_kg", "do_mg_l", "temp_c"],
                "target_column": "recommended_feed_kg",
                "candidate_model_id": "AQUAINTEL-CAND-FEED-TEST1",
                "candidate_version": "2.1.0-cand",
            },
        )
        ex_feed = TrainingOrchestrator.execute_job(db=db_session, job_id=job_feed.job_id, artifacts_root=tmp_path)
        assert ex_feed.status == "COMPLETED"

        # 4. Growth & Biomass Calibration Training (Von Bertalanffy)
        growth_rows = []
        for i in range(1, 25):
            doc = i * 4
            abw = 45.0 * ((1.0 - np.exp(-0.021 * (doc + 1.0))) ** 3)
            growth_rows.append({"timestamp_utc": (t0 + timedelta(days=doc)).isoformat(), "doc": doc, "observed_abw_g": round(float(abw), 2)})
        ds_gr, _, _ = DatasetIngestionEngine.ingest_dataset(
            db=db_session, dataset_id="DS-TRAIN-GROWTH", dataset_name="Growth Sampling Fixture", domain="GROWTH_BIOMASS",
            version="1.0.0", raw_bytes=pd.DataFrame(growth_rows).to_csv(index=False).encode("utf-8"),
            file_format="csv", provenance_classification="REAL_MEASURED", creator_identity="mlops_admin",
            farm_id=301, storage_root=tmp_path,
        )
        job_gr = TrainingOrchestrator.submit_job(
            db=db_session, farm_id=301, domain="GROWTH_BIOMASS", dataset_version_id=ds_gr.version_id,
            requested_by="mlops_admin",
            training_config={
                "feature_columns": ["doc"],
                "target_column": "observed_abw_g",
                "candidate_model_id": "AQUAINTEL-CAND-GR-TEST1",
                "candidate_version": "1.1.0-cand",
            },
        )
        ex_gr = TrainingOrchestrator.execute_job(db=db_session, job_id=job_gr.job_id, artifacts_root=tmp_path)
        assert ex_gr.status == "COMPLETED"
        assert "stage_performance" in ex_gr.evaluation_results["metrics"]

    def test_concurrent_claiming_cancellation_restart_recovery_and_failure(self, db_session, tmp_path, tenant_setup):
        ds, _, _ = DatasetIngestionEngine.ingest_dataset(
            db=db_session, dataset_id="DS-JOB-LIFE", dataset_name="Job Lifecycle DS", domain="DISEASE_RISK",
            version="1.0.0", raw_bytes=_make_disease_csv(18, seed=12), file_format="csv",
            provenance_classification="REAL_MEASURED", creator_identity="mlops_admin", farm_id=301, storage_root=tmp_path,
        )
        job = TrainingOrchestrator.submit_job(
            db=db_session, farm_id=301, domain="DISEASE_RISK", dataset_version_id=ds.version_id,
            requested_by="mlops_admin",
            training_config={"feature_columns": ["do_mg_l", "temperature_c"], "target_column": "disease_label"},
            max_retries=1,
        )
        # Concurrent atomic claiming: worker-A wins, worker-B loses
        assert TrainingOrchestrator.claim_job(db_session, job.job_id, "worker-A") is True
        assert TrainingOrchestrator.claim_job(db_session, job.job_id, "worker-B") is False

        # Restart recovery: orphaned VALIDATING_DATA job gets re-queued once, then FAILED on 2nd crash
        recovered1 = TrainingOrchestrator.recover_stalled_jobs(db_session)
        assert recovered1 == 1
        db_session.refresh(job)
        assert job.status == "QUEUED"
        assert job.retry_count == 1

        TrainingOrchestrator.claim_job(db_session, job.job_id, "worker-C")
        TrainingOrchestrator.recover_stalled_jobs(db_session)
        db_session.refresh(job)
        assert job.status == "FAILED"
        assert job.failure_category == "WORKER_RESTART_INTERRUPTED"

        # Cancellation test
        job_c = TrainingOrchestrator.submit_job(
            db=db_session, farm_id=301, domain="DISEASE_RISK", dataset_version_id=ds.version_id,
            requested_by="mlops_admin",
            training_config={"feature_columns": ["do_mg_l"], "target_column": "disease_label"},
        )
        cancelled = TrainingOrchestrator.cancel_job(db_session, job_c.job_id, farm_id=301, requested_by="mlops_admin")
        assert cancelled.status == "CANCELLED"

        # Failure handling when target_column missing
        job_fail = TrainingOrchestrator.submit_job(
            db=db_session, farm_id=301, domain="DISEASE_RISK", dataset_version_id=ds.version_id,
            requested_by="mlops_admin",
            training_config={"feature_columns": ["do_mg_l"], "target_column": "nonexistent_col"},
        )
        res_fail = TrainingOrchestrator.execute_job(db_session, job_fail.job_id, artifacts_root=tmp_path)
        assert res_fail.status == "FAILED"
        assert res_fail.failure_category == "ValueError"

    def test_artifact_integrity_governance_promotion_rollback_and_shadow(self, db_session, tmp_path, tenant_setup):
        # Train two WQ versions so we can test approval, isolated promotion, and rollback
        t0 = datetime(2026, 10, 1, tzinfo=timezone.utc)
        rows = [
            {"timestamp_utc": (t0 + timedelta(hours=i)).isoformat(), "init_do": round(4.5 + i * 0.08, 3), "temperature_c": round(28.0 + (i % 7) * 0.3, 2), "target_do": round(4.45 + i * 0.08, 3)}
            for i in range(30)
        ]
        ds, _, _ = DatasetIngestionEngine.ingest_dataset(
            db=db_session, dataset_id="DS-GOV-WQ", dataset_name="Governance WQ Eval", domain="WATER_QUALITY",
            version="1.0.0", raw_bytes=pd.DataFrame(rows).to_csv(index=False).encode("utf-8"),
            file_format="csv", provenance_classification="REAL_MEASURED", creator_identity="mlops_admin",
            farm_id=301, storage_root=tmp_path,
        )

        # Train candidate V1 & V2 (note: >= 10 eval samples needed for approval gate -> test_df is 15% of 30 = 4 -> let's ingest a larger eval DS)
        eval_rows = [
            {"timestamp_utc": (t0 + timedelta(hours=100 + i)).isoformat(), "init_do": 5.2 + (i % 5) * 0.2, "temperature_c": 29.0, "target_do": 5.15 + (i % 5) * 0.2}
            for i in range(25)
        ]
        ds_eval, _, _ = DatasetIngestionEngine.ingest_dataset(
            db=db_session, dataset_id="DS-GOV-WQ-EVAL", dataset_name="Independent Eval WQ", domain="WATER_QUALITY",
            version="1.0.0", raw_bytes=pd.DataFrame(eval_rows).to_csv(index=False).encode("utf-8"),
            file_format="csv", provenance_classification="REAL_MEASURED", creator_identity="mlops_admin",
            farm_id=301, storage_root=tmp_path,
        )

        j1 = TrainingOrchestrator.submit_job(
            db=db_session, farm_id=301, domain="WATER_QUALITY", dataset_version_id=ds.version_id,
            requested_by="mlops_admin",
            training_config={"feature_columns": ["init_do", "temperature_c"], "target_column": "target_do",
                             "candidate_model_id": "AQUAINTEL-GOV-WQ", "candidate_version": "3.0.0"},
        )
        TrainingOrchestrator.execute_job(db=db_session, job_id=j1.job_id, artifacts_root=tmp_path)
        ev1 = IndependentModelEvaluator.evaluate_candidate(
            db=db_session, model_id="AQUAINTEL-GOV-WQ", model_version="3.0.0",
            dataset_version_id=ds_eval.version_id, target_column="target_do", evaluated_by="mlops_admin", farm_id=301,
        )
        assert ev1.sample_count == 25
        assert ev1.calibration_status == "UNCALIBRATED_EXPERIMENTAL_ESTIMATE"

        # Farm manager CANNOT approve model
        with pytest.raises(GovernanceViolationError, match="ADMIN privileges required"):
            ModelGovernanceService.decide_approval(
                db=db_session, model_id="AQUAINTEL-GOV-WQ", model_version="3.0.0",
                decision="APPROVED", decider_username="mlops_mgr_301", decider_role="FARM_MANAGER", rationale="Try approve",
            )

        # Admin approves V3.0.0
        ModelGovernanceService.decide_approval(
            db=db_session, model_id="AQUAINTEL-GOV-WQ", model_version="3.0.0",
            decision="APPROVED", decider_username="mlops_admin", decider_role="ADMIN",
            rationale="Verified 25 independent samples.", evaluation_id=ev1.evaluation_id,
        )

        # Live production promotion is LOCKED
        with pytest.raises(GovernanceViolationError, match="production promotion is locked"):
            ModelGovernanceService.promote_to_environment(
                db=db_session, domain="WATER_QUALITY", target_model_id="AQUAINTEL-GOV-WQ",
                target_model_version="3.0.0", environment="PRODUCTION", authorized_by="mlops_admin",
                authorized_role="ADMIN", reason="Try prod",
            )

        # Isolated test promotion succeeds for V3.0.0
        p1 = ModelGovernanceService.promote_to_environment(
            db=db_session, domain="WATER_QUALITY", target_model_id="AQUAINTEL-GOV-WQ",
            target_model_version="3.0.0", environment="TEST_ISOLATED", authorized_by="mlops_admin",
            authorized_role="ADMIN", reason="Isolated test v3.0.0", farm_id=301,
        )
        assert p1.artifact_checksum_verified is True

        # Now publish & approve V3.0.1, promote, and rollback to V3.0.0
        j2 = TrainingOrchestrator.submit_job(
            db=db_session, farm_id=301, domain="WATER_QUALITY", dataset_version_id=ds.version_id,
            requested_by="mlops_admin",
            training_config={"feature_columns": ["init_do", "temperature_c"], "target_column": "target_do",
                             "candidate_model_id": "AQUAINTEL-GOV-WQ", "candidate_version": "3.0.1"},
            random_seed=99,
        )
        TrainingOrchestrator.execute_job(db=db_session, job_id=j2.job_id, artifacts_root=tmp_path)
        # Ensure ModelRegistry has 3.0.1 version updated on model entry and evaluate on ds_eval
        ev2 = IndependentModelEvaluator.evaluate_candidate(
            db=db_session, model_id="AQUAINTEL-GOV-WQ", model_version="3.0.1",
            dataset_version_id=ds_eval.version_id, target_column="target_do", evaluated_by="mlops_admin", farm_id=301,
        )
        # Champion vs challenger comparison never auto-promotes
        comp = ChampionChallengerEvaluator.compare(
            db=db_session, domain="WATER_QUALITY", challenger_evaluation_id=ev2.evaluation_id,
            champion_evaluation_id=ev1.evaluation_id, farm_id=301,
        )
        assert comp["auto_promoted"] is False
        assert comp["verdict"] in {ComparisonVerdict.CHAMPION_RETAINED.value, ComparisonVerdict.CHALLENGER_OUTPERFORMS_ADVISORY.value}

        ModelGovernanceService.decide_approval(
            db=db_session, model_id="AQUAINTEL-GOV-WQ", model_version="3.0.1",
            decision="APPROVED", decider_username="mlops_admin", decider_role="ADMIN",
            rationale="Approved v3.0.1", evaluation_id=ev2.evaluation_id,
        )
        ModelGovernanceService.promote_to_environment(
            db=db_session, domain="WATER_QUALITY", target_model_id="AQUAINTEL-GOV-WQ",
            target_model_version="3.0.1", environment="TEST_ISOLATED", authorized_by="mlops_admin",
            authorized_role="ADMIN", reason="Isolated test v3.0.1", farm_id=301,
        )

        rb = ModelGovernanceService.rollback_environment(
            db=db_session, domain="WATER_QUALITY", environment="TEST_ISOLATED",
            authorized_by="mlops_admin", authorized_role="ADMIN", reason="Rollback test", farm_id=301,
        )
        assert rb.action == "ROLLBACK"
        assert rb.target_model_version == "3.0.0"

        # Shadow inference disabled by default
        sh_off = ShadowInferenceService.run_shadow_prediction(
            db=db_session, model_id="AQUAINTEL-GOV-WQ", model_version="3.0.0",
            farm_id=301, pond_id=3011, input_features={"init_do": 5.5, "temperature_c": 29.0},
        )
        assert sh_off["executed"] is False
        assert sh_off["status"] == "SHADOW_DISABLED"

        # Shadow inference enabled -> strictly isolated shadow record, zero actuator influence
        sh_on = ShadowInferenceService.run_shadow_prediction(
            db=db_session, model_id="AQUAINTEL-GOV-WQ", model_version="3.0.0",
            farm_id=301, pond_id=3011, input_features={"init_do": 5.5, "temperature_c": 29.0},
            shadow_enabled=True,
        )
        assert sh_on["executed"] is True
        assert sh_on["is_shadow"] is True
        assert sh_on["authoritative_recommendation_modified"] is False
        assert sh_on["actuator_control_authorized"] is False

        # Artifact integrity tamper detection
        art_rec = db_session.query(ModelArtifactRecord).filter(
            ModelArtifactRecord.model_id == "AQUAINTEL-GOV-WQ",
            ModelArtifactRecord.model_version == "3.0.0",
        ).first()
        Path(art_rec.artifact_location).write_bytes(b"TAMPERED_BYTES")
        with pytest.raises(ArtifactIntegrityError, match="Checksum mismatch"):
            ModelArtifactManager.verify_and_load_artifact(db_session, "AQUAINTEL-GOV-WQ", "3.0.0")

    def test_champion_challenger_safety_regression_rejection(self, db_session, tmp_path, tenant_setup):
        # Verify higher accuracy/f1 CANNOT compensate for worse critical pathogen recall
        ds, _, _ = DatasetIngestionEngine.ingest_dataset(
            db=db_session, dataset_id="DS-CC-SAF", dataset_name="CC Safety Eval", domain="DISEASE_RISK",
            version="1.0.0", raw_bytes=_make_disease_csv(25, seed=21), file_format="csv",
            provenance_classification="LAB_CONFIRMED", creator_identity="mlops_admin", farm_id=301, storage_root=tmp_path,
        )
        ev_champ = ModelEvaluationRecord(
            evaluation_id="EVAL-CC-CHAMP", model_id="M-CHAMP", model_version="1.0", domain="DISEASE_RISK",
            farm_id=301, dataset_version_id=ds.version_id, feature_schema_version="1.0.0", sample_count=25,
            provenance="LAB_CONFIRMED", is_synthetic=False, metrics={"macro_f1": 0.72},
            safety_metrics={"critical_pathogen_min_recall": 0.92},
        )
        ev_chal = ModelEvaluationRecord(
            evaluation_id="EVAL-CC-CHAL", model_id="M-CHAL", model_version="2.0", domain="DISEASE_RISK",
            farm_id=301, dataset_version_id=ds.version_id, feature_schema_version="1.0.0", sample_count=25,
            provenance="LAB_CONFIRMED", is_synthetic=False, metrics={"macro_f1": 0.85},
            safety_metrics={"critical_pathogen_min_recall": 0.60},  # Safety regression!
        )
        db_session.add_all([ev_champ, ev_chal])
        db_session.commit()

        res = ChampionChallengerEvaluator.compare(
            db=db_session, domain="DISEASE_RISK",
            challenger_evaluation_id="EVAL-CC-CHAL", champion_evaluation_id="EVAL-CC-CHAMP", farm_id=301,
        )
        assert res["verdict"] == ComparisonVerdict.SAFETY_REGRESSION_REJECTED.value


# ==============================================================================
# 4. API SECURITY, TENANT ISOLATION & ACTUATOR SAFETY INVARIANT TESTS
# ==============================================================================

class TestPhase4D4SecurityAndSafety:
    def test_auth_demo_role_and_cross_farm_isolation_on_mlops_api(self, db_session, tenant_setup):
        # 1. Invalid token -> 401
        r_bad = client.get("/api/v1/ai/mlops/overview", headers={"Authorization": "Bearer invalid.jwt.token"})
        assert r_bad.status_code == 401

        # 2. Expired token -> 401
        expired_tok = create_access_token({"sub": "mlops_mgr_301"}, expires_delta=timedelta(minutes=-5))
        r_exp = client.get("/api/v1/ai/mlops/overview", headers={"Authorization": f"Bearer {expired_tok}"})
        assert r_exp.status_code == 401

        # 3. Inactive user -> 401
        r_inact = client.get("/api/v1/ai/mlops/overview", headers=tenant_setup["mlops_inactive"])
        assert r_inact.status_code == 401

        # 4. Demo viewer cannot ingest datasets, submit jobs, verify feedback, or decide governance
        r_demo_ing = client.post(
            "/api/v1/ai/mlops/datasets/ingest",
            headers=tenant_setup["demo_viewer"],
            json={
                "dataset_id": "DS-DEMO-TRY", "dataset_name": "Demo", "domain": "DISEASE_RISK",
                "version": "1.0.0", "file_format": "csv", "content_text": "do_mg_l,disease_label\n5.0,HEALTHY",
                "provenance_classification": "REAL_MEASURED",
            },
        )
        assert r_demo_ing.status_code == 403

        r_demo_job = client.post(
            "/api/v1/ai/mlops/training/jobs",
            headers=tenant_setup["demo_viewer"],
            json={"domain": "DISEASE_RISK", "dataset_version_id": "ANY", "training_config": {}},
        )
        assert r_demo_job.status_code == 403

        # 5. Farm 301 manager ingests dataset via API; Farm 302 manager CANNOT validate or view it
        csv_text = _make_disease_csv(12, seed=88).decode("utf-8")
        r_ing = client.post(
            "/api/v1/ai/mlops/datasets/ingest",
            headers=tenant_setup["mlops_mgr_301"],
            json={
                "dataset_id": "DS-API-301", "dataset_name": "API 301 Dataset", "domain": "DISEASE_RISK",
                "version": "1.0.0", "file_format": "csv", "content_text": csv_text,
                "provenance_classification": "LAB_CONFIRMED", "farm_id": 301,
            },
        )
        assert r_ing.status_code == 201
        ver_id = r_ing.json()["version_id"]

        r_cross_val = client.post(
            f"/api/v1/ai/mlops/datasets/{ver_id}/validate",
            headers=tenant_setup["mlops_mgr_302"],
            json={},
        )
        assert r_cross_val.status_code == 403

        # 6. Farm manager CANNOT approve global datasets or decide model governance (ADMIN only)
        r_mgr_ds_appr = client.post(f"/api/v1/ai/mlops/datasets/{ver_id}/approve", headers=tenant_setup["mlops_mgr_301"])
        assert r_mgr_ds_appr.status_code == 403

        r_mgr_gov = client.post(
            "/api/v1/ai/mlops/governance/models/M1/decide",
            headers=tenant_setup["mlops_mgr_301"],
            json={"model_version": "1.0", "decision": "APPROVED", "rationale": "Manager unauthorized"},
        )
        assert r_mgr_gov.status_code == 403

        # 7. Training job cross-farm isolation: Farm 301 submits job, Farm 302 CANNOT inspect or cancel it
        r_job = client.post(
            "/api/v1/ai/mlops/training/jobs",
            headers=tenant_setup["mlops_mgr_301"],
            json={
                "farm_id": 301, "domain": "DISEASE_RISK", "dataset_version_id": ver_id,
                "training_config": {"feature_columns": ["do_mg_l", "temperature_c"], "target_column": "disease_label"},
            },
        )
        assert r_job.status_code == 201
        jid = r_job.json()["job_id"]

        r_cross_job = client.get(f"/api/v1/ai/mlops/training/jobs/{jid}", headers=tenant_setup["mlops_mgr_302"])
        assert r_cross_job.status_code == 404
        r_cross_cancel = client.post(f"/api/v1/ai/mlops/training/jobs/{jid}/cancel", headers=tenant_setup["mlops_mgr_302"])
        assert r_cross_cancel.status_code == 404

    def test_mlops_pipeline_zero_actuator_side_effects_and_preserved_safety_constants(self, db_session):
        # Verify safety thresholds remain exact and zero DeviceCommand rows created by MLOps tests
        assert ActuatorSafetyGate.MIN_FEEDING_DO_THRESHOLD == 4.5
        assert ActuatorSafetyGate.EMERGENCY_DO_HYPOXIA_THRESHOLD == 3.8

        # Confirm synthetic disease model stays quarantined from production deployment
        ok, reason = ModelRegistry.can_deploy_production("AQUAINTEL-RF-DISEASE-V1.0-SYNTHETIC")
        assert ok is False
        assert "synthetic" in reason.lower()

        # Verify no device commands were created for Pond 3011 or 3021 during MLOps execution
        cmds = db_session.query(DeviceCommand).filter(DeviceCommand.pond_id.in_([3011, 3021])).count()
        assert cmds == 0

    def test_isolated_reversible_schema_migration(self, tmp_path):
        iso_db = tmp_path / "isolated_migration_test.db"
        eng = create_engine(f"sqlite:///{iso_db}")
        Base.metadata.create_all(bind=eng)
        insp = inspect(eng)
        tables_before = set(insp.get_table_names())
        new_tables = [
            "dataset_versions", "dataset_quality_reports", "verified_feedback",
            "active_learning_candidates", "training_jobs", "training_trials",
            "model_evaluations", "model_artifacts", "model_approvals", "model_promotions",
        ]
        for t in new_tables:
            assert t in tables_before

        # Reversible drop of Phase 4D.4 tables on isolated test DB
        phase4d4_tables = [Base.metadata.tables[t] for t in reversed(new_tables)]
        Base.metadata.drop_all(bind=eng, tables=phase4d4_tables)
        tables_after = set(inspect(eng).get_table_names())
        for t in new_tables:
            assert t not in tables_after
        assert "ponds" in tables_after  # Core tables preserved
        eng.dispose()
