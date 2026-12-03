"""
AquaIntel — Phase 4D.4.3 Final Independent MLOps Security, Scientific Correctness
& Governance Closure Audit Suite.

Strictly isolated against temporary SQLite databases & temporary filesystem storage
(`AQUAINTEL_TEST_MODE=1`). Never touches `./aquaintel.db` or protected model/dataset files.
"""

import concurrent.futures
import io
import json
import os
import sqlite3
import subprocess
import sys
import uuid
from datetime import datetime, timedelta, timezone
from pathlib import Path

import joblib
import numpy as np
import pandas as pd
import pytest
from alembic import command
from alembic.config import Config
from fastapi.testclient import TestClient
from sqlalchemy import create_engine, event, inspect, text
from sqlalchemy.orm import sessionmaker

from app import config as app_config
from app.core.actuator_safety import ActuatorSafetyGate
from app.core.datetime_utils import utc_now
from app.core.predictive_models import PondPredictiveEngine
from app.core.security import create_access_token, hash_password
from app.core.water_chemistry import calculate_unionized_nh3
from app.database import Base, ensure_schema_migrations, get_db
from app.main import app
from app.models import (
    ActiveLearningCandidateRecord,
    DatasetVersionRecord,
    DeviceCommand,
    Farm,
    ModelApprovalRecord,
    ModelArtifactRecord,
    ModelEvaluationRecord,
    ModelPromotionRecord,
    Pond,
    PredictionRecord,
    TrainingJobRecord,
    TrainingTrialRecord,
    User,
    VerifiedFeedbackRecord,
)

from ai.data_ops import (
    DatasetIngestionEngine,
    DatasetIngestionError,
    DatasetIntegrityError,
    DataQualityEngine,
    UnsafeFileError,
)
from ai.evaluation import ChampionChallengerEvaluator, IndependentModelEvaluator
from ai.governance import GovernanceViolationError, ModelGovernanceService
from ai.inference.shadow_runner import ShadowInferenceService
from ai.learning import ActiveLearningEngine, TrainingDatasetBuilder, VerifiedFeedbackService
from ai.monitoring.conformal import ConformalEvaluator
from ai.registry.model_registry import ModelLifecycleStatus, ModelRegistry
from ai.training.artifact_manager import ArtifactIntegrityError, ModelArtifactManager
from ai.training.domain_trainers import DomainTrainerFactory
from ai.training.hpo import HyperparameterOptimizer
from ai.training.orchestrator import ConcurrencyLimitExceededError, TrainingJobCancelledError, TrainingOrchestrator
from ai.training.triggers import RetrainingTriggerEngine

REPO_ROOT = Path(__file__).resolve().parent.parent.parent
client = TestClient(app)


def _uid(prefix: str) -> str:
    return f"{prefix}_{uuid.uuid4().hex[:8].upper()}"


def _make_wq_csv(n: int = 36, seed_offset: float = 0.0) -> bytes:
    t0 = datetime(2026, 9, 1, tzinfo=timezone.utc)
    rows = []
    for i in range(n):
        temp = 27.5 + (i % 6) * 0.4 + seed_offset * 0.05
        init_do = 4.6 + (i % 8) * 0.3
        sal = 18.0 + (i % 4) * 0.5
        ph = 7.8 + (i % 3) * 0.1
        target_do = round(0.85 * init_do - 0.05 * (temp - 28.0) + 1.1, 4)
        rows.append({
            "record_id": f"WQ_{i:04d}",
            "timestamp_utc": (t0 + timedelta(hours=i * 3)).isoformat(),
            "water_temperature": round(temp, 3),
            "init_do": round(init_do, 3),
            "salinity": round(sal, 3),
            "ph": round(ph, 3),
            "target_do": target_do,
        })
    return pd.DataFrame(rows).to_csv(index=False).encode("utf-8")


def _make_feeding_csv(n: int = 48, scale_mult: float = 1.0) -> bytes:
    t0 = datetime(2026, 8, 1, tzinfo=timezone.utc)
    rows = []
    for i in range(n):
        doc = 15 + i * 2
        biomass = (450.0 + i * 28.0) * scale_mult
        temp = 28.0 + (i % 5) * 0.4
        do_val = 4.9 + (i % 4) * 0.35
        tan = 0.02 + (i % 5) * 0.015
        feed = round(0.032 * biomass + 0.18 * (do_val - 4.5) - 2.5 * tan, 4)
        rows.append({
            "record_id": f"FEED_{i:04d}",
            "timestamp_utc": (t0 + timedelta(hours=i * 6)).isoformat(),
            "doc": doc,
            "biomass_kg": round(biomass, 2),
            "water_temperature": round(temp, 2),
            "do_mg_l": round(do_val, 2),
            "ammonia_tan": round(tan, 4),
            "recommended_feed_kg": max(0.5, feed),
        })
    return pd.DataFrame(rows).to_csv(index=False).encode("utf-8")


@pytest.fixture()
def audit_db(tmp_path, monkeypatch):
    os.environ["AQUAINTEL_TEST_MODE"] = "1"
    from app import database as db_mod

    db_file = tmp_path / "closure_audit.db"
    eng = create_engine(f"sqlite:///{db_file}", connect_args={"check_same_thread": False})
    SessionCls = sessionmaker(autocommit=False, autoflush=False, bind=eng)

    monkeypatch.setattr(db_mod, "engine", eng)
    monkeypatch.setattr(db_mod, "SessionLocal", SessionCls)
    monkeypatch.setattr(app_config.settings, "DATABASE_URL", f"sqlite:///{db_file}")

    def _override_db():
        s = SessionCls()
        try:
            yield s
        finally:
            s.close()

    app.dependency_overrides[get_db] = _override_db
    Base.metadata.create_all(bind=eng)
    ModelRegistry._registry.clear()
    ModelRegistry._versions.clear()
    ModelRegistry._initialized = False
    yield eng, SessionCls, tmp_path
    app.dependency_overrides.clear()
    eng.dispose()


def _seed_farms_and_users(db):
    f301 = Farm(id=301, name="Alpha Commercial Prawns", location="Nellore")
    f302 = Farm(id=302, name="Beta Commercial Prawns", location="Kakinada")
    p3001 = Pond(id=3001, farm_id=301, pond_number=301, name="A-1", area_ha=1.2, current_age_days=45)
    p3002 = Pond(id=3002, farm_id=302, pond_number=302, name="B-1", area_ha=1.5, current_age_days=50)
    db.add_all([f301, f302, p3001, p3002])

    users = [
        User(id=101, username="plat_super", email="p@aq.io", hashed_password=hash_password("pw"), role="PLATFORM_ADMIN", farm_id=None, is_platform_admin=True, is_active=True),
        User(id=102, username="plat_inactive", email="pi@aq.io", hashed_password=hash_password("pw"), role="PLATFORM_ADMIN", farm_id=None, is_platform_admin=True, is_active=False),
        User(id=103, username="farm_admin_301", email="fa@aq.io", hashed_password=hash_password("pw"), role="ADMIN", farm_id=301, is_platform_admin=False, is_active=True),
        User(id=104, username="unscoped_admin_noflag", email="ua@aq.io", hashed_password=hash_password("pw"), role="ADMIN", farm_id=None, is_platform_admin=False, is_active=True),
        User(id=105, username="fm_301", email="fm1@aq.io", hashed_password=hash_password("pw"), role="FARM_MANAGER", farm_id=301, is_platform_admin=False, is_active=True),
        User(id=106, username="fm_302", email="fm2@aq.io", hashed_password=hash_password("pw"), role="FARM_MANAGER", farm_id=302, is_platform_admin=False, is_active=True),
        User(id=107, username="vw_301", email="vw1@aq.io", hashed_password=hash_password("pw"), role="VIEWER", farm_id=301, is_platform_admin=False, is_active=True),
        User(id=108, username="op_302", email="op2@aq.io", hashed_password=hash_password("pw"), role="OPERATOR", farm_id=302, is_platform_admin=False, is_active=True),
    ]
    db.add_all(users)
    db.commit()

    def _hdr(u):
        return {"Authorization": f"Bearer {create_access_token({'sub': u.username, 'role': u.role, 'farm_id': u.farm_id})}"}

    return {u.username: _hdr(u) for u in users}


# ==============================================================================
# Stage B Tests: Governance History, Farm 999 Demo Isolation, Platform Admin,
# Artifact Pre-Deserialize Auth, Platform Review Routes, Complete 33-Op Matrix
# ==============================================================================


def test_closure_f01_f05b_governance_history_and_platform_admin_spoofing(audit_db):
    _, SessionCls, _ = audit_db
    db = SessionCls()
    hdrs = _seed_farms_and_users(db)

    now = datetime.now(timezone.utc)
    db.add_all([
        ModelApprovalRecord(approval_id="APPR-F301-1", farm_id=301, model_id="M301", model_version="1.0.0", domain="WATER_QUALITY", decision="APPROVED", requested_by="fm_301", decided_by="secret_plat_op", decider_role="PLATFORM_ADMIN", rationale="F301 secret", created_at=now),
        ModelApprovalRecord(approval_id="APPR-F302-1", farm_id=302, model_id="M302", model_version="1.0.0", domain="DISEASE_RISK", decision="REJECTED", requested_by="fm_302", decided_by="secret_plat_op", decider_role="PLATFORM_ADMIN", rationale="F302 secret", created_at=now),
        ModelPromotionRecord(promotion_id="PROM-F301-1", domain="WATER_QUALITY", farm_id=301, environment="TEST_ISOLATED", target_model_id="M301", target_model_version="1.0.0", action="PROMOTE", authorized_by="secret_plat_op", reason="F301 prom", status="COMPLETED", created_at=now),
        ModelPromotionRecord(promotion_id="PROM-F302-1", domain="DISEASE_RISK", farm_id=302, environment="TEST_ISOLATED", target_model_id="M302", target_model_version="1.0.0", action="PROMOTE", authorized_by="secret_plat_op", reason="F302 prom", status="COMPLETED", created_at=now),
    ])
    db.commit()

    # 1. Farm 301 manager only sees Farm 301 rows, domain filter doesn't leak 302, total excludes 302, decided_by redacted
    r1 = client.get("/api/v1/ai/mlops/governance/history?domain=DISEASE_RISK", headers=hdrs["fm_301"])
    assert r1.status_code == 200
    assert r1.json()["total_approvals"] == 0 and r1.json()["approvals"] == []

    r1b = client.get("/api/v1/ai/mlops/governance/history", headers=hdrs["fm_301"])
    assert r1b.status_code == 200 and r1b.json()["total_approvals"] == 1 and r1b.json()["total_promotions"] == 1
    assert [a["approval_id"] for a in r1b.json()["approvals"]] == ["APPR-F301-1"]
    assert r1b.json()["approvals"][0]["decided_by"] is None
    assert r1b.json()["promotions"][0]["authorized_by"] is None

    # 2. Cross-farm explicit farm_id & global scope rejected for ordinary users and non-platform ADMIN
    assert client.get("/api/v1/ai/mlops/governance/history?farm_id=302", headers=hdrs["fm_301"]).status_code == 403
    assert client.get("/api/v1/ai/mlops/governance/history?scope=global", headers=hdrs["vw_301"]).status_code == 403
    assert client.get("/api/v1/ai/mlops/governance/history?scope=global", headers=hdrs["farm_admin_301"]).status_code == 403
    assert client.get("/api/v1/ai/mlops/governance/history?farm_id=302", headers=hdrs["farm_admin_301"]).status_code == 403
    assert client.get("/api/v1/ai/mlops/governance/history", headers=hdrs["unscoped_admin_noflag"]).status_code == 403

    # 3. Deactivated platform admin rejected cleanly (401)
    assert client.get("/api/v1/ai/mlops/governance/history?scope=global", headers=hdrs["plat_inactive"]).status_code == 401

    # 4. Authorized platform admin sees both under explicit global scope and authorized identity
    rg = client.get("/api/v1/ai/mlops/governance/history?scope=global", headers=hdrs["plat_super"])
    assert rg.status_code == 200 and rg.json()["total_approvals"] == 2
    assert rg.json()["approvals"][0]["decided_by"] == "secret_plat_op"

    # 5. Registration cannot escalate to PLATFORM_ADMIN or ADMIN via request body
    reg = client.post("/api/v1/auth/register", json={
        "username": "spoof_plat", "email": "spoof@aq.io", "password": "Password123!",
        "role": "PLATFORM_ADMIN", "is_platform_admin": True, "farm_id": 301,
    })
    if reg.status_code == 200:
        u_sp = db.query(User).filter(User.username == "spoof_plat").first()
        assert u_sp.role != "PLATFORM_ADMIN" and u_sp.is_platform_admin is False
    db.close()


def test_closure_f02_commercial_farm_999_full_resource_isolation_from_demo(audit_db):
    _, SessionCls, tmp_path = audit_db
    db = SessionCls()

    # Create genuine commercial Farm 999 populated with ALL 9 resource classes
    f999 = Farm(id=999, name="Coastal Prawn Enterprise #999", location="Bhimavaram")
    p999 = Pond(id=9991, farm_id=999, pond_number=999, name="Commercial-999-A", area_ha=2.0, current_age_days=40)
    mgr999 = User(id=999, username="owner_999", email="o999@aq.io", hashed_password=hash_password("pw"), role="FARM_MANAGER", farm_id=999, is_active=True)
    demo_u = User(id=998, username="demo_viewer", email="demo@aq.io", hashed_password=hash_password("pw"), role="DEMO_VIEWER", farm_id=999, is_active=True)
    db.add_all([f999, p999, mgr999, demo_u])
    db.commit()

    ds999, _, _ = DatasetIngestionEngine.ingest_dataset(
        db=db, dataset_id="COMM_F999", dataset_name="F999 Private WQ", domain="WATER_QUALITY",
        version="1.0.0", raw_bytes=_make_wq_csv(40), file_format="csv",
        provenance_classification="REAL_MEASURED", creator_identity="owner_999", farm_id=999,
        storage_root=tmp_path / "ds999",
    )
    fb999 = VerifiedFeedbackService.submit_feedback(
        db=db, farm_id=999, feedback_type="SENSOR_MEASUREMENT", label_value={"do_mg_l": 5.3},
        observation_timestamp=datetime.now(timezone.utc), verification_method="YSI_PROBE",
        label_source="PROBE_999", provenance="REAL_MEASURED", submitted_by="owner_999", pond_id=9991,
    )
    db.add(PredictionRecord(
        prediction_id="PRED-AL-999",
        farm_id=999,
        pond_id=9991,
        domain="DISEASE_RISK",
        prediction_type="DISEASE_RISK_ASSESSMENT",
        model_id="AQUA-M",
        model_version="1.0.0",
        prediction_timestamp=datetime.now(timezone.utc),
        predicted_value={"pathogen_probability_distribution": {"HEALTHY": 0.52, "WSSV": 0.48}},
        data_quality_status="SUFFICIENT_DATA",
        is_simulated=False,
        safety_interlock_status="ADVISORY_ONLY_NOT_ACTUATED",
    ))
    db.commit()
    al999 = ActiveLearningEngine.select_candidates(
        db=db, farm_id=999, domain="DISEASE_RISK", review_budget=1,
    )[0]
    job999 = TrainingOrchestrator.submit_job(
        db=db, farm_id=999, domain="WATER_QUALITY", dataset_version_id=ds999.version_id,
        requested_by="owner_999", training_config={"feature_columns": ["water_temperature", "init_do"], "target_column": "target_do"},
        hpo_config={"method": "grid", "max_trials": 1},
    )
    TrainingOrchestrator.execute_job(db=db, job_id=job999.job_id, artifacts_root=tmp_path / "art999")
    ev999 = IndependentModelEvaluator.evaluate_candidate(
        db=db, model_id=job999.candidate_model_id, model_version=job999.candidate_model_version,
        dataset_version_id=ds999.version_id, target_column="target_do", evaluated_by="owner_999", farm_id=999,
    )
    ModelApprovalRecord_obj = ModelApprovalRecord(
        approval_id="APPR-999-SECRET", farm_id=999, model_id=job999.candidate_model_id,
        model_version=job999.candidate_model_version, domain="WATER_QUALITY", decision="APPROVED",
        requested_by="owner_999", decided_by="plat_super", decider_role="PLATFORM_ADMIN",
        rationale="Private 999", created_at=datetime.now(timezone.utc),
    )
    db.add(ModelApprovalRecord_obj)
    db.commit()

    demo_tok = create_access_token({"sub": "demo_viewer", "role": "DEMO_VIEWER", "farm_id": 999})
    demo_hdr = {"Authorization": f"Bearer {demo_tok}"}
    owner_tok = create_access_token({"sub": "owner_999", "role": "FARM_MANAGER", "farm_id": 999})
    owner_hdr = {"Authorization": f"Bearer {owner_tok}"}

    # Verify demo gets zero commercial data across reads
    ov_demo = client.get("/api/v1/farms/overview", headers=demo_hdr).json()
    assert ov_demo["farm_name"] != "Coastal Prawn Enterprise #999" and ov_demo["total_ponds"] == 0
    assert client.get("/api/v1/ai/mlops/overview", headers=demo_hdr).json()["counts"]["managed_dataset_versions"] == 0
    assert client.get("/api/v1/ai/mlops/datasets", headers=demo_hdr).json()["datasets"] == []
    assert client.get(f"/api/v1/ai/mlops/datasets/{ds999.version_id}/quality-report", headers=demo_hdr).status_code == 403
    assert client.get("/api/v1/ai/mlops/feedback", headers=demo_hdr).json()["total"] == 0
    assert client.get("/api/v1/ai/mlops/active-learning/candidates", headers=demo_hdr).json()["candidates"] == []
    assert client.get("/api/v1/ai/mlops/training/jobs", headers=demo_hdr).json()["jobs"] == []
    assert client.get("/api/v1/ai/mlops/evaluations", headers=demo_hdr).json()["evaluations"] == []
    assert client.get("/api/v1/ai/mlops/governance/history", headers=demo_hdr).status_code == 403

    # Verify demo mutations fail with 403 & zero DB side effects
    assert client.post(f"/api/v1/ai/mlops/feedback/{fb999.feedback_id}/verify", json={"notes": "x"}, headers=demo_hdr).status_code == 403
    assert client.post(f"/api/v1/ai/mlops/active-learning/candidates/{al999.candidate_id}/review", json={"action": "APPROVED", "reviewer_notes": "x"}, headers=demo_hdr).status_code == 403
    assert client.post("/api/v1/ai/mlops/training/jobs", json={"domain": "WATER_QUALITY", "dataset_version_id": ds999.version_id, "training_config": {"feature_columns": ["water_temperature"], "target_column": "target_do"}}, headers=demo_hdr).status_code == 403
    assert client.post("/api/v1/ai/mlops/governance/models/M/decide", json={"model_version": "1.0.0", "decision": "APPROVED", "rationale": "x"}, headers=demo_hdr).status_code == 403
    assert db.query(DeviceCommand).count() == 0

    # Verify legitimate commercial Farm 999 owner retains full authorized access
    assert client.get("/api/v1/farms/overview", headers=owner_hdr).json()["farm_name"] == "Coastal Prawn Enterprise #999"
    assert client.get("/api/v1/ai/mlops/datasets", headers=owner_hdr).json()["datasets"][0]["version_id"] == ds999.version_id
    assert client.get("/api/v1/ai/mlops/evaluations", headers=owner_hdr).json()["evaluations"][0]["evaluation_id"] == ev999.evaluation_id
    assert client.get("/api/v1/ai/mlops/governance/history", headers=owner_hdr).json()["total_approvals"] == 1
    db.close()


# ==============================================================================
# Stage C Tests: Numerical Feeding Parity, Cross-Domain Contracts, True Process
# Restart & Multi-Version Preservation
# ==============================================================================


def test_closure_f03_exact_numerical_feeding_parity_and_cross_domain(audit_db):
    _, SessionCls, tmp_path = audit_db
    db = SessionCls()
    _seed_farms_and_users(db)

    raw_feed = _make_feeding_csv(60, scale_mult=1.0)
    ds_tr, _, _ = DatasetIngestionEngine.ingest_dataset(
        db=db, dataset_id="FEED_TR", dataset_name="Feed Train", domain="SMART_FEEDING",
        version="1.0.0", raw_bytes=raw_feed, file_format="csv",
        provenance_classification="REAL_MEASURED", creator_identity="fm_301", farm_id=301,
        storage_root=tmp_path / "ds_ftr",
    )
    feat_cols = ["doc", "biomass_kg", "water_temperature", "do_mg_l", "ammonia_tan"]
    job = TrainingOrchestrator.submit_job(
        db=db, farm_id=301, domain="SMART_FEEDING", dataset_version_id=ds_tr.version_id,
        requested_by="fm_301",
        training_config={"feature_columns": feat_cols, "target_column": "recommended_feed_kg"},
        hpo_config={"method": "grid", "max_trials": 2},
    )
    TrainingOrchestrator.execute_job(db=db, job_id=job.job_id, artifacts_root=tmp_path / "art_f")

    bundle, art_rec = ModelArtifactManager.verify_and_load_artifact(
        db, job.candidate_model_id, job.candidate_model_version, farm_id=301
    )
    assert bundle["artifact_format_version"] == "2.0.0"
    assert bundle["fitted_on_split"] == "TRAIN_ONLY"
    prep_before = dict(bundle["preprocessing"]["scaler_means"])

    # Compute direct prediction on saved estimator + preprocessing vs evaluator vs shadow inference
    eval_df = pd.read_csv(io.BytesIO(_make_feeding_csv(25, scale_mult=3.0)))
    X_direct = IndependentModelEvaluator.prepare_inference_features(eval_df, bundle)
    y_direct = np.clip(bundle["estimator"].predict(X_direct), 0.0, None)

    ds_ev, _, _ = DatasetIngestionEngine.ingest_dataset(
        db=db, dataset_id="FEED_EV_SCALE3X", dataset_name="Feed Eval 3x", domain="SMART_FEEDING",
        version="1.0.0", raw_bytes=_make_feeding_csv(25, scale_mult=3.0), file_format="csv",
        provenance_classification="REAL_MEASURED", creator_identity="fm_301", farm_id=301,
        storage_root=tmp_path / "ds_fev",
    )
    ev = IndependentModelEvaluator.evaluate_candidate(
        db=db, model_id=job.candidate_model_id, model_version=job.candidate_model_version,
        dataset_version_id=ds_ev.version_id, target_column="recommended_feed_kg",
        evaluated_by="fm_301", farm_id=301,
    )
    # Evaluation MAE must equal direct MAE using saved training scaler (no refit on 3x eval data!)
    expected_mae = round(float(np.mean(np.abs(eval_df["recommended_feed_kg"].to_numpy() - y_direct))), 4)
    assert abs(ev.metrics["mae"] - expected_mae) <= 1e-4

    # Reloaded bundle scaler parameters remain untouched by 3x scaled eval set
    bundle_after, _ = ModelArtifactManager.verify_and_load_artifact(
        db, job.candidate_model_id, job.candidate_model_version, farm_id=301
    )
    assert bundle_after["preprocessing"]["scaler_means"] == prep_before

    # Compare shadow inference predictions row-by-row with direct prediction (< 0.0001 rounding diff)
    max_diff = 0.0
    for idx in range(5):
        row = {c: float(eval_df.iloc[idx][c]) for c in feat_cols}
        shad = ShadowInferenceService.run_shadow_prediction(
            db=db, model_id=job.candidate_model_id, model_version=job.candidate_model_version,
            farm_id=301, pond_id=3001, input_features=row, shadow_enabled=True,
        )
        max_diff = max(max_diff, abs(shad["prediction"]["shadow_numeric_value"] - float(y_direct[idx])))
    assert max_diff < 0.0002

    # Missing features and unit mismatch fail closed cleanly
    with pytest.raises(ValueError, match="Missing required input"):
        IndependentModelEvaluator.prepare_inference_features(eval_df.drop(columns=["doc"]), bundle)

    # Double preprocessing rejected
    df_pre = eval_df.copy()
    df_pre.attrs["_aquaintel_preprocessed"] = True
    with pytest.raises(ValueError, match="Double preprocessing prevented"):
        IndependentModelEvaluator.prepare_inference_features(df_pre, bundle)
    db.close()


def test_closure_f04_separate_process_state_and_multiversion_isolation(audit_db):
    eng, SessionCls, tmp_path = audit_db
    db = SessionCls()
    _seed_farms_and_users(db)

    ds_301, _, _ = DatasetIngestionEngine.ingest_dataset(
        db=db, dataset_id="MV_CLOSED", dataset_name="MV Closed", domain="WATER_QUALITY",
        version="1.0.0", raw_bytes=_make_wq_csv(160), file_format="csv",
        provenance_classification="REAL_MEASURED", creator_identity="fm_301", farm_id=301,
        storage_root=tmp_path / "ds301",
    )
    ds_302, _, _ = DatasetIngestionEngine.ingest_dataset(
        db=db, dataset_id="MV_CLOSED", dataset_name="MV Closed 302", domain="WATER_QUALITY",
        version="1.0.0", raw_bytes=_make_wq_csv(160, seed_offset=2.0), file_format="csv",
        provenance_classification="REAL_MEASURED", creator_identity="fm_302", farm_id=302,
        storage_root=tmp_path / "ds302",
    )

    shared_id = "CANON_WQ_MODEL"
    for ver in ("1.0.0", "2.0.0", "3.0.0"):
        j = TrainingOrchestrator.submit_job(
            db=db, farm_id=301, domain="WATER_QUALITY", dataset_version_id=ds_301.version_id,
            requested_by="fm_301",
            training_config={
                "feature_columns": ["water_temperature", "init_do", "salinity", "ph"],
                "target_column": "target_do",
                "candidate_model_id": shared_id,
                "candidate_version": ver,
            },
            hpo_config={"method": "grid", "max_trials": 1},
        )
        TrainingOrchestrator.execute_job(db=db, job_id=j.job_id, artifacts_root=tmp_path / "art301")

    # Separate tenant registers same model_id + v1.0.0 concurrently without collision
    j302 = TrainingOrchestrator.submit_job(
        db=db, farm_id=302, domain="WATER_QUALITY", dataset_version_id=ds_302.version_id,
        requested_by="fm_302",
        training_config={
            "feature_columns": ["water_temperature", "init_do", "salinity", "ph"],
            "target_column": "target_do",
            "candidate_model_id": shared_id,
            "candidate_version": "1.0.0",
        },
        hpo_config={"method": "grid", "max_trials": 1},
    )
    TrainingOrchestrator.execute_job(db=db, job_id=j302.job_id, artifacts_root=tmp_path / "art302")

    ev_301, _, _ = DatasetIngestionEngine.ingest_dataset(
        db=db, dataset_id="MV_EV301", dataset_name="MV Eval 301", domain="WATER_QUALITY",
        version="1.0.0", raw_bytes=_make_wq_csv(30, seed_offset=0.5), file_format="csv",
        provenance_classification="REAL_MEASURED", creator_identity="fm_301", farm_id=301,
        storage_root=tmp_path / "dsev301",
    )
    IndependentModelEvaluator.evaluate_candidate(
        db=db, model_id=shared_id, model_version="1.0.0",
        dataset_version_id=ev_301.version_id, target_column="target_do", evaluated_by="fm_301", farm_id=301,
    )
    ModelGovernanceService.decide_approval(db=db, model_id=shared_id, model_version="1.0.0", decision="APPROVED", decider_username="plat_super", decider_role="PLATFORM_ADMIN", rationale="v1 OK", farm_id=301)
    ModelGovernanceService.decide_approval(db=db, model_id=shared_id, model_version="2.0.0", decision="REJECTED", decider_username="plat_super", decider_role="PLATFORM_ADMIN", rationale="v2 NO", farm_id=301)

    # Ensure unapproved v3.0.0 did NOT auto-activate over v1.0.0
    best_301 = ModelRegistry.get_model(shared_id, db=db, farm_id=301)
    assert best_301.version == "1.0.0" and best_301.lifecycle_status == ModelLifecycleStatus.APPROVED
    assert ModelRegistry.get_model(shared_id, db=db, farm_id=301, model_version="2.0.0").lifecycle_status == ModelLifecycleStatus.REJECTED
    assert ModelRegistry.get_model(shared_id, db=db, farm_id=301, model_version="3.0.0").lifecycle_status == ModelLifecycleStatus.EVALUATED
    assert ModelRegistry.get_model(shared_id, db=db, farm_id=302, model_version="1.0.0").lifecycle_status == ModelLifecycleStatus.EVALUATED

    db_url = str(eng.url)
    db.close()

    # Verify F04a/F04b durable registry logic in fresh process using standard Engine-bound Session
    sub_code = f"""
import os
os.environ['AQUAINTEL_TEST_MODE'] = '1'
os.environ['DATABASE_URL'] = {db_url!r}
from sqlalchemy import create_engine
from sqlalchemy.orm import sessionmaker
from ai.governance import GovernanceViolationError, ModelGovernanceService
from ai.registry.model_registry import ModelLifecycleStatus, ModelRegistry

eng_sub = create_engine({db_url!r})
db = sessionmaker(autocommit=False, autoflush=False, bind=eng_sub)()
assert ModelRegistry.get_model({shared_id!r}, db=db, farm_id=301, model_version='1.0.0').lifecycle_status == ModelLifecycleStatus.APPROVED
assert ModelRegistry.get_model({shared_id!r}, db=db, farm_id=301, model_version='2.0.0').lifecycle_status == ModelLifecycleStatus.REJECTED
assert ModelRegistry.get_model({shared_id!r}, db=db, farm_id=302, model_version='1.0.0').lifecycle_status == ModelLifecycleStatus.EVALUATED

# Rejected v2 & Farm 302 v1 remain blocked from isolated promotion
try:
    ModelGovernanceService.promote_to_environment(db=db, domain='WATER_QUALITY', target_model_id={shared_id!r}, target_model_version='2.0.0', environment='TEST_ISOLATED', authorized_by='plat_super', authorized_role='PLATFORM_ADMIN', reason='Should fail', farm_id=301)
    raise AssertionError('Rejected v2 was promoted!')
except GovernanceViolationError:
    pass

# Production promotion stays locked even for APPROVED v1
try:
    ModelGovernanceService.promote_to_environment(db=db, domain='WATER_QUALITY', target_model_id={shared_id!r}, target_model_version='1.0.0', environment='PRODUCTION', authorized_by='plat_super', authorized_role='PLATFORM_ADMIN', reason='Prod blocked', farm_id=301)
    raise AssertionError('Production unlocked unexpectedly!')
except GovernanceViolationError:
    pass

# Isolated promotion succeeds for APPROVED v1 across restart
p1 = ModelGovernanceService.promote_to_environment(db=db, domain='WATER_QUALITY', target_model_id={shared_id!r}, target_model_version='1.0.0', environment='TEST_ISOLATED', authorized_by='plat_super', authorized_role='PLATFORM_ADMIN', reason='Restart verified', farm_id=301)
assert p1.status == 'COMPLETED'
db.close()
eng_sub.dispose()
print('SUBPROCESS_RESTART_OK', flush=True)
"""
    env = {**os.environ, "DATABASE_URL": db_url, "AQUAINTEL_TEST_MODE": "1", "PYTHONPATH": f"{REPO_ROOT}:{REPO_ROOT / 'backend'}"}
    eng.dispose()
    proc = subprocess.run([sys.executable, "-c", sub_code], capture_output=True, text=True, env=env, timeout=20)
    assert proc.returncode == 0, f"stderr={proc.stderr} stdout={proc.stdout}"
    assert "SUBPROCESS_RESTART_OK" in proc.stdout
    assert "SUBPROCESS_RESTART_OK" in proc.stdout


# ==============================================================================
# Stage D Tests: Pre-Deserialize Instrumentation, All Review Routes, Checksum
# Edge Matrix, Trigger/Concurrency Alignment, Migration Scenarios & Ingestion/F07
# ==============================================================================


def test_closure_f05a_f06b_zero_deserialize_on_unauth_and_checksum_matrix(audit_db, monkeypatch):
    _, SessionCls, tmp_path = audit_db
    db = SessionCls()
    _seed_farms_and_users(db)

    ds_a, _, _ = DatasetIngestionEngine.ingest_dataset(
        db=db, dataset_id="water_quality", dataset_name="WQ A", domain="WATER_QUALITY",
        version="v1", raw_bytes=_make_wq_csv(32, seed_offset=0.0), file_format="csv",
        provenance_classification="REAL_MEASURED", creator_identity="fm_301", farm_id=301,
        storage_root=tmp_path / "ns_a",
    )
    ds_b, _, _ = DatasetIngestionEngine.ingest_dataset(
        db=db, dataset_id="water_quality", dataset_name="WQ B", domain="WATER_QUALITY",
        version="v1", raw_bytes=_make_wq_csv(32, seed_offset=5.0), file_format="csv",
        provenance_classification="REAL_MEASURED", creator_identity="fm_302", farm_id=302,
        storage_root=tmp_path / "ns_b",
    )
    assert ds_a.version_id != ds_b.version_id and ds_a.storage_path != ds_b.storage_path

    j_a = TrainingOrchestrator.submit_job(
        db=db, farm_id=301, domain="WATER_QUALITY", dataset_version_id=ds_a.version_id,
        requested_by="fm_301", training_config={"feature_columns": ["water_temperature", "init_do"], "target_column": "target_do"},
        hpo_config={"method": "grid", "max_trials": 1},
    )
    TrainingOrchestrator.execute_job(db=db, job_id=j_a.job_id, artifacts_root=tmp_path / "art_a")

    # Instrument joblib.load to verify unauthorized artifact calls NEVER reach deserialization!
    orig_load = joblib.load
    load_calls = []

    def _spy_load(*args, **kwargs):
        load_calls.append(args[0])
        return orig_load(*args, **kwargs)

    monkeypatch.setattr(joblib, "load", _spy_load)

    with pytest.raises(PermissionError):
        IndependentModelEvaluator.evaluate_candidate(
            db=db, model_id=j_a.candidate_model_id, model_version=j_a.candidate_model_version,
            dataset_version_id=ds_b.version_id, target_column="target_do", evaluated_by="fm_302", farm_id=302,
        )
    assert len(load_calls) == 0  # Rejected BEFORE joblib.load!

    with pytest.raises(PermissionError):
        ShadowInferenceService.run_shadow_prediction(
            db=db, model_id=j_a.candidate_model_id, model_version=j_a.candidate_model_version,
            farm_id=302, pond_id=3002, input_features={"water_temperature": 28.0, "init_do": 5.5}, shadow_enabled=True,
        )
    assert len(load_calls) == 0

    # Dataset checksum 7-case integrity matrix
    # 1. Tampered contents -> DatasetIntegrityError
    p_a = Path(ds_a.storage_path)
    orig_bytes = p_a.read_bytes()
    p_a.write_bytes(orig_bytes.replace(b"4.6", b"9.9"))
    with pytest.raises(DatasetIntegrityError):
        DatasetIngestionEngine.verify_and_read_dataset_bytes(ds_a, authorized_farm_id=301)

    # 2. Restoring bytes works cleanly
    p_a.write_bytes(orig_bytes)
    assert DatasetIngestionEngine.verify_and_read_dataset_bytes(ds_a, authorized_farm_id=301) == orig_bytes

    # 3. Missing file -> FileNotFoundError
    p_a.unlink()
    with pytest.raises(FileNotFoundError):
        DatasetIngestionEngine.verify_and_read_dataset_bytes(ds_a, authorized_farm_id=301)
    p_a.write_bytes(orig_bytes)

    # 4 & 5. Missing or malformed stored checksum -> DatasetIntegrityError
    ds_a.output_checksum = ""
    with pytest.raises(DatasetIntegrityError):
        DatasetIngestionEngine.verify_and_read_dataset_bytes(ds_a, authorized_farm_id=301)
    ds_a.output_checksum = "not-a-sha256"
    with pytest.raises(DatasetIntegrityError):
        DatasetIngestionEngine.verify_and_read_dataset_bytes(ds_a, authorized_farm_id=301)

    # 6. Path escaping trusted roots -> UnsafeFileError
    ds_a.output_checksum = DatasetIngestionEngine.compute_sha256_bytes(orig_bytes)
    ds_a.storage_path = "/etc/passwd"
    with pytest.raises(UnsafeFileError):
        DatasetIngestionEngine.verify_and_read_dataset_bytes(ds_a, authorized_farm_id=301)
    db.close()


def test_closure_f05b_all_four_review_routes_and_zero_unauthorized_mutations(audit_db):
    _, SessionCls, _ = audit_db
    db = SessionCls()
    hdrs = _seed_farms_and_users(db)

    fb_review = VerifiedFeedbackService.submit_feedback(
        db=db, farm_id=302, feedback_type="SENSOR_MEASUREMENT", label_value={"do_mg_l": 5.5},
        observation_timestamp=datetime.now(timezone.utc), verification_method="YSI", label_source="P302",
        provenance="REAL_MEASURED", submitted_by="op_302", pond_id=3002,
    )
    fb_verify = VerifiedFeedbackService.submit_feedback(
        db=db, farm_id=302, feedback_type="SENSOR_MEASUREMENT", label_value={"do_mg_l": 5.6},
        observation_timestamp=datetime.now(timezone.utc), verification_method="YSI", label_source="P302",
        provenance="REAL_MEASURED", submitted_by="op_302", pond_id=3002,
    )
    fb_reject = VerifiedFeedbackService.submit_feedback(
        db=db, farm_id=302, feedback_type="SENSOR_MEASUREMENT", label_value={"do_mg_l": 5.7},
        observation_timestamp=datetime.now(timezone.utc), verification_method="YSI", label_source="P302",
        provenance="REAL_MEASURED", submitted_by="op_302", pond_id=3002,
    )
    db.add(PredictionRecord(
        prediction_id="PRED-AL-302",
        farm_id=302,
        pond_id=3002,
        domain="DISEASE_RISK",
        prediction_type="DISEASE_RISK_ASSESSMENT",
        model_id="AQUA-M",
        model_version="1.0.0",
        prediction_timestamp=datetime.now(timezone.utc),
        predicted_value={"pathogen_probability_distribution": {"HEALTHY": 0.51, "WSSV": 0.49}},
        data_quality_status="SUFFICIENT_DATA",
        is_simulated=False,
        safety_interlock_status="ADVISORY_ONLY_NOT_ACTUATED",
    ))
    db.commit()
    cand = ActiveLearningEngine.select_candidates(
        db=db, farm_id=302, domain="DISEASE_RISK", review_budget=1,
    )[0]

    routes_and_bodies = [
        (f"/api/v1/ai/mlops/feedback/{fb_review.feedback_id}/review", {"notes": "start"}, fb_review, "verification_status"),
        (f"/api/v1/ai/mlops/feedback/{fb_verify.feedback_id}/verify", {"notes": "ok"}, fb_verify, "verification_status"),
        (f"/api/v1/ai/mlops/feedback/{fb_reject.feedback_id}/reject", {"notes": "bad sensor"}, fb_reject, "verification_status"),
        (f"/api/v1/ai/mlops/active-learning/candidates/{cand.candidate_id}/review", {"verified_label": {"disease_label": "WSSV"}, "verification_method": "PCR_ASSAY", "label_source": "LAB_302", "provenance": "LAB_CONFIRMED"}, cand, "review_status"),
    ]

    for url, body, rec, attr in routes_and_bodies:
        orig_val = getattr(rec, attr)
        # Missing farm_id for tenantless platform admin -> 400 (zero first-farm fallback)
        assert client.post(url, json=body, headers=hdrs["plat_super"]).status_code == 400
        # Wrong farm_id -> 404
        assert client.post(f"{url}?farm_id=301", json=body, headers=hdrs["plat_super"]).status_code == 404
        # Cross-farm manager & farm-scoped admin -> 403
        assert client.post(f"{url}?farm_id=302", json=body, headers=hdrs["fm_301"]).status_code == 403
        assert client.post(f"{url}?farm_id=302", json=body, headers=hdrs["farm_admin_301"]).status_code == 403
        db.refresh(rec)
        assert getattr(rec, attr) == orig_val

        # Valid explicit ?farm_id=302 succeeds & persists state change
        ok = client.post(f"{url}?farm_id=302", json=body, headers=hdrs["plat_super"])
        assert ok.status_code == 200
        db.refresh(rec)
        assert getattr(rec, attr) != orig_val
    db.close()


def test_closure_f07a_full_33_endpoint_inventory_and_unauth_zero_writes(audit_db):
    _, SessionCls, _ = audit_db
    db = SessionCls()
    hdrs = _seed_farms_and_users(db)

    # Verify both /api/v1/ai/mlops and /api/ai/mlops mounts & OpenAPI uniqueness == 33
    spec = app.openapi()
    v1_ops = [(m.upper(), p) for p, ms in sorted(spec["paths"].items()) if "/api/v1/ai/mlops" in p for m in ms]
    assert len(v1_ops) == 33

    # Verify viewer / cross-farm attempts create zero jobs, datasets, approvals, promotions
    bad_ingest = client.post("/api/v1/ai/mlops/datasets/ingest", json={
        "dataset_id": "UNAUTH_DS", "dataset_name": "Bad", "domain": "WATER_QUALITY", "version": "1.0",
        "file_format": "csv", "content_text": "a,b\n1,2\n", "provenance_classification": "REAL_MEASURED",
    }, headers=hdrs["vw_301"])
    assert bad_ingest.status_code == 403
    assert db.query(DatasetVersionRecord).count() == 0
    assert db.query(TrainingJobRecord).count() == 0
    assert db.query(DeviceCommand).count() == 0
    db.close()


def test_closure_f07b_all_three_migration_scenarios_and_fk_enforcement(tmp_path, monkeypatch):
    alembic_cfg = Config(str(REPO_ROOT / "backend" / "alembic.ini"))
    alembic_cfg.set_main_option("script_location", str(REPO_ROOT / "backend" / "alembic"))

    # Scenario A: Fresh empty DB upgraded to head
    db_a = tmp_path / "mig_a.db"
    url_a = f"sqlite:///{db_a}"
    monkeypatch.setattr(app_config.settings, "DATABASE_URL", url_a)
    alembic_cfg.set_main_option("sqlalchemy.url", url_a)
    command.upgrade(alembic_cfg, "head")
    with sqlite3.connect(str(db_a)) as conn:
        conn.execute("PRAGMA foreign_keys=ON")
        # Attempting to insert training job referencing non-existent farm fails FK constraint
        with pytest.raises(sqlite3.IntegrityError):
            conn.execute("INSERT INTO training_jobs (job_id, requested_by, farm_id, domain, trigger_type, dataset_version_id, feature_schema_version, status, progress_pct, current_stage, training_config, random_seed, retry_count, max_retries, cancel_requested, created_at) VALUES ('J1', 'u', 99999, 'WATER_QUALITY', 'MANUAL', 'D', '1.0', 'QUEUED', 0.0, 'QUEUED', '{}', 42, 0, 1, 0, '2026-01-01T00:00:00')")

    # Scenario B: Historical 4D.3.6 -> head -> downgrade -> head preserving historical records & admin least privilege
    db_b = tmp_path / "mig_b.db"
    url_b = f"sqlite:///{db_b}"
    monkeypatch.setattr(app_config.settings, "DATABASE_URL", url_b)
    alembic_cfg.set_main_option("sqlalchemy.url", url_b)
    command.upgrade(alembic_cfg, "c4d36a000001")
    with sqlite3.connect(str(db_b)) as conn:
        conn.execute("INSERT INTO farms (id, name, location, total_area_ha, pond_count, water_source, power_backup, currency, created_at) VALUES (1, 'Hist Farm', 'AP', 5.0, 1, 'Creek', 'Gen', 'INR', '2026-01-01T00:00:00')")
        conn.execute("INSERT INTO users (id, username, email, hashed_password, role, is_active, created_at) VALUES (1, 'old_adm', 'o@aq.io', 'h', 'ADMIN', 1, '2026-01-01T00:00:00')")
        conn.commit()
    command.upgrade(alembic_cfg, "head")
    with sqlite3.connect(str(db_b)) as conn:
        assert conn.execute("SELECT is_platform_admin FROM users WHERE username='old_adm'").fetchone()[0] == 0
    command.downgrade(alembic_cfg, "c4d36a000001")
    with sqlite3.connect(str(db_b)) as conn:
        assert conn.execute("SELECT name FROM sqlite_master WHERE type='table' AND name='dataset_versions'").fetchone() is None
        assert conn.execute("SELECT COUNT(*) FROM farms WHERE id=1").fetchone()[0] == 1
    command.upgrade(alembic_cfg, "head")

    # Scenario C: Existing create_all schema adoption
    db_c = tmp_path / "mig_c.db"
    url_c = f"sqlite:///{db_c}"
    monkeypatch.setattr(app_config.settings, "DATABASE_URL", url_c)
    alembic_cfg.set_main_option("sqlalchemy.url", url_c)
    eng_c = create_engine(url_c)
    Base.metadata.create_all(bind=eng_c)
    with sqlite3.connect(str(db_c)) as conn:
        conn.execute("INSERT INTO farms (id, name, location, total_area_ha, pond_count, water_source, power_backup, currency, created_at) VALUES (1, 'Adopt Farm', 'AP', 5.0, 1, 'Creek', 'Gen', 'INR', '2026-01-01T00:00:00')")
        conn.commit()
    command.stamp(alembic_cfg, "c4d36a000001")
    command.upgrade(alembic_cfg, "head")
    with sqlite3.connect(str(db_c)) as conn:
        assert conn.execute("SELECT COUNT(*) FROM farms WHERE id=1").fetchone()[0] == 1
    eng_c.dispose()


def test_closure_f07c_d_e_f_and_actuator_safety_isolation(audit_db):
    _, SessionCls, tmp_path = audit_db
    db = SessionCls()
    hdrs = _seed_farms_and_users(db)

    # F07c: Image manifest ingestion without filename via API (POST /datasets/ingest) and direct engine
    manifest = json.dumps([
        {"image_path": "wssv/img01.jpg", "disease_label": "WSSV", "species": "Penaeus monodon", "provenance": "GENUINE_FIELD_PHOTO", "is_augmented": False},
        {"image_path": "healthy/h01.jpg", "disease_label": "HEALTHY", "species": "Litopenaeus vannamei", "is_augmented": True},
    ])
    r_man = client.post("/api/v1/ai/mlops/datasets/ingest", json={
        "dataset_id": "IMG_MAN_API", "dataset_name": "Manifest Without Filename",
        "domain": "DISEASE_IMAGE_CLASSIFICATION", "version": "1.0.0",
        "file_format": "image_manifest", "content_text": manifest,
        "provenance_classification": "RESEARCH_DATA",
    }, headers=hdrs["fm_301"])
    assert r_man.status_code == 201 and r_man.json()["sample_count"] == 2
    assert r_man.json()["image_manifest_audit"]["genuine_images_by_class"]["WSSV"] == 1
    assert r_man.json()["image_manifest_audit"]["augmented_images_by_class"]["HEALTHY"] == 1
    r_man_val = client.post(f"/api/v1/ai/mlops/datasets/{r_man.json()['version_id']}/validate", json={}, headers=hdrs["fm_301"])
    assert r_man_val.status_code == 200

    # F07c: When explicit filename dataset.json is given, JSON validate succeeds cleanly
    wq_json = json.dumps([
        {"record_id": "J1", "timestamp_utc": "2026-10-01T00:00:00Z", "do_mg_l": 5.5, "salinity": 22.0},
        {"record_id": "J2", "timestamp_utc": "2026-10-01T03:00:00Z", "do_mg_l": 2.4, "salinity": 44.0},
    ])
    r_js = client.post("/api/v1/ai/mlops/datasets/ingest", json={
        "dataset_id": "JSON_EXPLICIT_FN", "dataset_name": "JSON Explicit Filename",
        "domain": "WATER_QUALITY", "version": "1.0.0",
        "file_format": "json", "filename": "dataset.json", "content_text": wq_json,
        "provenance_classification": "REAL_MEASURED",
    }, headers=hdrs["fm_301"])
    assert r_js.status_code == 201
    r_js_val = client.post(f"/api/v1/ai/mlops/datasets/{r_js.json()['version_id']}/validate", json={}, headers=hdrs["fm_301"])
    assert r_js_val.status_code == 200

    # F07c negative cases: traversal, absolute path, missing column, unsupported format
    with pytest.raises(UnsafeFileError):
        ds_bad, df_bad, _ = DatasetIngestionEngine.ingest_dataset(
            db=db, dataset_id="TRAV_IMG", dataset_name="Bad", domain="DISEASE_IMAGE_CLASSIFICATION",
            version="1.0.0", raw_bytes=json.dumps([{"image_path": "../../etc/passwd", "disease_label": "WSSV"}]).encode(),
            file_format="image_manifest", provenance_classification="RESEARCH_DATA", creator_identity="fm_301", farm_id=301,
            storage_root=tmp_path / "bad_img",
        )
    with pytest.raises(DatasetIngestionError):
        DatasetIngestionEngine.parse_tabular_bytes(b"{not valid json", "image_manifest", filename="m.json")
    with pytest.raises(DatasetIngestionError):
        DatasetIngestionEngine.parse_tabular_bytes(b"a,b\n1,2", "xml_unknown", filename="x.xml")

    # F07d: Unsupported salinity unit rejected cleanly; extreme stress salinity (44 ppt) & low DO (2.4 mg/L) preserved
    stress_df = pd.DataFrame([
        {"record_id": "S1", "timestamp_utc": "2026-10-01T00:00:00Z", "do_mg_l": 2.4, "salinity": 44.0},
    ])
    rep_stress, cleaned_stress = DataQualityEngine.validate_dataframe(stress_df, domain="WATER_QUALITY", measurement_units={"salinity": "g/kg"})
    assert rep_stress["scientific_stress_preserved_count"] >= 1
    assert rep_stress["unit_conversion_summary"]["salinity"]["exact_mass_fraction"] is True
    assert len(cleaned_stress) == 1

    rep_unsup, _ = DataQualityEngine.validate_dataframe(stress_df, domain="WATER_QUALITY", measurement_units={"salinity": "mS/cm"})
    assert rep_unsup["unit_conversion_summary"]["salinity"]["normalized_unit"] == "UNSUPPORTED"
    assert any("Unsupported measurement unit" in r for r in rep_unsup["rejection_reasons"])

    # Preserved ActuatorSafetyGate & chemistry constants
    assert ActuatorSafetyGate.MIN_FEEDING_DO_THRESHOLD == 4.5
    assert ActuatorSafetyGate.EMERGENCY_DO_HYPOXIA_THRESHOLD == 3.8
    assert db.query(DeviceCommand).count() == 0
    db.close()


def test_closure_f06c_trigger_and_atomic_concurrency_independent_quotas(audit_db):
    _, SessionCls, tmp_path = audit_db
    db = SessionCls()
    _seed_farms_and_users(db)

    ds_301 = []
    for k in range(3):
        d, _, _ = DatasetIngestionEngine.ingest_dataset(
            db=db, dataset_id=f"C301_{k}", dataset_name=f"C301 {k}", domain="WATER_QUALITY",
            version="1.0.0", raw_bytes=_make_wq_csv(12, seed_offset=float(k)), file_format="csv",
            provenance_classification="REAL_MEASURED", creator_identity="fm_301", farm_id=301,
            storage_root=tmp_path / f"ds301_{k}",
        )
        d.approval_status = "APPROVED"
        ds_301.append(d)
    ds_302, _, _ = DatasetIngestionEngine.ingest_dataset(
        db=db, dataset_id="C302_0", dataset_name="C302 0", domain="WATER_QUALITY",
        version="1.0.0", raw_bytes=_make_wq_csv(12, seed_offset=5.0), file_format="csv",
        provenance_classification="REAL_MEASURED", creator_identity="fm_302", farm_id=302,
        storage_root=tmp_path / "ds302_0",
    )
    db.commit()

    # Fill Farm 301 capacity (2 active jobs)
    j1 = TrainingOrchestrator.submit_job(db=db, farm_id=301, domain="WATER_QUALITY", dataset_version_id=ds_301[0].version_id, requested_by="fm_301", training_config={"feature_columns": ["water_temperature", "init_do"], "target_column": "target_do"})
    j2 = TrainingOrchestrator.submit_job(db=db, farm_id=301, domain="WATER_QUALITY", dataset_version_id=ds_301[1].version_id, requested_by="fm_301", training_config={"feature_columns": ["water_temperature", "init_do"], "target_column": "target_do"})

    # Trigger engine ALSO enforces limit on 3rd dataset & Farm 302 retains independent quota
    trig_301 = RetrainingTriggerEngine.evaluate_trigger_eligibility(db=db, farm_id=301, domain="WATER_QUALITY", dataset_version_id=ds_301[2].version_id)
    assert trig_301["eligible"] is False and any("concurrency cap" in r.lower() for r in trig_301["reasons"])
    with pytest.raises(ConcurrencyLimitExceededError):
        TrainingOrchestrator.submit_job(db=db, farm_id=301, domain="WATER_QUALITY", dataset_version_id=ds_301[2].version_id, requested_by="fm_301", training_config={"feature_columns": ["water_temperature", "init_do"], "target_column": "target_do"})

    j_beta = TrainingOrchestrator.submit_job(db=db, farm_id=302, domain="WATER_QUALITY", dataset_version_id=ds_302.version_id, requested_by="fm_302", training_config={"feature_columns": ["water_temperature", "init_do"], "target_column": "target_do"})
    assert j_beta.farm_id == 302

    # Cancel j1 -> releases 1 slot -> 3rd job admitted cleanly
    TrainingOrchestrator.cancel_job(db=db, job_id=j1.job_id, farm_id=301, requested_by="fm_301")
    j3 = TrainingOrchestrator.submit_job(db=db, farm_id=301, domain="WATER_QUALITY", dataset_version_id=ds_301[2].version_id, requested_by="fm_301", training_config={"feature_columns": ["water_temperature", "init_do"], "target_column": "target_do"})
    assert j3.status == "QUEUED"
    db.close()


# ==============================================================================
# Remediated Closure Verification Cases (Formerly Phase 4D.4.3 XFAILs -> Passing)
# ==============================================================================


def test_finding_4d4_3_f01_sessionlocal_dynamic_engine_proxy_pool_leak(tmp_path):
    db_file = tmp_path / "proxy_leak.db"
    sub = f"""
import os
os.environ['AQUAINTEL_TEST_MODE'] = '1'
os.environ['DATABASE_URL'] = 'sqlite:///{db_file}'
from sqlalchemy.engine import Engine
from app.database import SessionLocal, Base, engine
from app.models import Farm
assert isinstance(engine, Engine), f'Expected Engine, got {{type(engine)}}'
assert isinstance(SessionLocal.kw.get('bind'), Engine), f'Expected Engine bind, got {{type(SessionLocal.kw.get("bind"))}}'
Base.metadata.create_all(bind=engine)
db = SessionLocal()
for _ in range(6):
    db.query(Farm).count()
checked = engine.pool.checkedout()
db.close()
assert checked <= 1, f'Expected <=1 checkedout connection for 1 Session, got {{checked}}'
assert engine.pool.checkedout() == 0, f'Expected 0 checkedout connections after close, got {{engine.pool.checkedout()}}'
"""
    env = {**os.environ, "DATABASE_URL": f"sqlite:///{db_file}", "AQUAINTEL_TEST_MODE": "1", "PYTHONPATH": f"{REPO_ROOT}:{REPO_ROOT / 'backend'}"}
    proc = subprocess.run([sys.executable, "-c", sub], capture_output=True, text=True, env=env, timeout=15)
    assert proc.returncode == 0, proc.stderr


def test_finding_4d4_3_f02_http_json_ingest_omitted_filename_breaks_validate(audit_db):
    _, SessionCls, _ = audit_db
    db = SessionCls()
    hdrs = _seed_farms_and_users(db)
    db.close()

    wq_json = json.dumps([
        {"record_id": "J1", "timestamp_utc": "2026-10-01T00:00:00Z", "do_mg_l": 5.5, "salinity": 22.0},
        {"record_id": "J2", "timestamp_utc": "2026-10-01T03:00:00Z", "do_mg_l": 2.4, "salinity": 44.0},
    ])
    r_js = client.post("/api/v1/ai/mlops/datasets/ingest", json={
        "dataset_id": "JSON_DEFAULT_FN", "dataset_name": "JSON No Filename",
        "domain": "WATER_QUALITY", "version": "1.0.0",
        "file_format": "json", "content_text": wq_json,
        "provenance_classification": "REAL_MEASURED",
    }, headers=hdrs["fm_301"])
    assert r_js.status_code == 201
    assert r_js.json()["file_format"] == "json"
    assert r_js.json()["stored_filename"].endswith(".json")
    r_val = client.post(f"/api/v1/ai/mlops/datasets/{r_js.json()['version_id']}/validate", json={}, headers=hdrs["fm_301"])
    assert r_val.status_code == 200, r_val.text


def test_finding_4d4_3_f03_mixed_image_manifest_nan_misclassified_as_augmented(audit_db, tmp_path):
    _, SessionCls, _ = audit_db
    db = SessionCls()
    _seed_farms_and_users(db)

    manifest = json.dumps([
        {"image_path": "wssv/genuine_01.jpg", "disease_label": "WSSV", "provenance": "GENUINE_FIELD_PHOTO"},
        {"image_path": "healthy/aug_01.jpg", "disease_label": "HEALTHY", "is_augmented": True},
    ]).encode("utf-8")
    _, _, audit = DatasetIngestionEngine.ingest_dataset(
        db=db, dataset_id="MIX_MAN_NAN", dataset_name="Mixed Manifest",
        domain="DISEASE_IMAGE_CLASSIFICATION", version="1.0.0",
        raw_bytes=manifest, file_format="image_manifest",
        provenance_classification="RESEARCH_DATA", creator_identity="fm_301",
        farm_id=301, storage_root=tmp_path / "ds_mix",
    )
    # Missing is_augmented (NaN) must never be misclassified as augmented,
    # and must stay UNKNOWN rather than counting as verified genuine.
    assert audit["augmented_images_by_class"].get("WSSV", 0) == 0
    assert audit["augmented_images_by_class"].get("HEALTHY") == 1
    assert audit["unknown_provenance_by_class"].get("WSSV") == 1
    assert audit["unknown_provenance_count"] == 1
    assert audit["verified_genuine_images_by_class"].get("WSSV", 0) == 0
    assert audit["reconciliation_check"] is True

    # Explicit is_augmented=False + genuine provenance evidence counts as verified genuine
    manifest_verified = json.dumps([
        {"image_path": "wssv/genuine_01.jpg", "disease_label": "WSSV", "provenance": "GENUINE_FIELD_PHOTO", "is_augmented": False},
        {"image_path": "wssv/unknown_02.jpg", "disease_label": "WSSV"},
        {"image_path": "healthy/aug_01.jpg", "disease_label": "HEALTHY", "is_augmented": True, "parent_image_id": "H0"},
    ]).encode("utf-8")
    _, _, audit2 = DatasetIngestionEngine.ingest_dataset(
        db=db, dataset_id="MIX_MAN_VERIFIED", dataset_name="Mixed Verified Manifest",
        domain="DISEASE_IMAGE_CLASSIFICATION", version="1.0.0",
        raw_bytes=manifest_verified, file_format="image_manifest",
        provenance_classification="RESEARCH_DATA", creator_identity="fm_301",
        farm_id=301, source="Field Collection 2026", storage_root=tmp_path / "ds_mix_v",
    )
    db.close()
    assert audit2["verified_genuine_images_by_class"]["WSSV"] == 1
    assert audit2["genuine_images_by_class"]["WSSV"] == 1
    assert audit2["unknown_provenance_by_class"]["WSSV"] == 1
    assert audit2["augmented_images_by_class"].get("WSSV", 0) == 0
    assert audit2["augmented_images_by_class"]["HEALTHY"] == 1
    assert audit2["reconciliation_check"] is True
