"""
AquaIntel — Phase 4D.4.1 Final Independent MLOps, Security & Scientific Audit Suite

Strictly isolated audit verification using per-test tmp_path SQLite databases and
temporary storage directories. Does NOT touch production aquaintel.db or committed
datasets/artifacts.

Tests marked with `@pytest.mark.xfail(strict=True, reason="CONFIRMED FINDING ...")`
verify reproducible security, tenant-isolation, or engineering defects discovered
during the Phase 4D.4.1 independent audit without mutating application source code.
"""

import io
import json
import math
import sqlite3
import tempfile
import uuid
import zipfile
from datetime import datetime, timedelta, timezone
from pathlib import Path

import numpy as np
import pandas as pd
import pytest
from fastapi.testclient import TestClient
from sqlalchemy import create_engine, inspect, text
from sqlalchemy.orm import sessionmaker

from app.config import Settings, settings as app_settings
from app.core.actuator_safety import ActuatorSafetyGate
from app.core.datetime_utils import sanitize_for_log
from app.core.feeding_engine import SmartFeedingEngine
from app.core.security import create_access_token, hash_password
from app.database import Base
from app.main import app
from app.models import (
    ActiveLearningCandidateRecord,
    DatasetQualityReportRecord,
    DatasetVersionRecord,
    Farm,
    ModelApprovalRecord,
    ModelArtifactRecord,
    ModelDriftLog,
    ModelEvaluationRecord,
    ModelPromotionRecord,
    Pond,
    PredictionRecord,
    Sensor,
    TrainingJobRecord,
    TrainingTrialRecord,
    User,
    VerifiedFeedbackRecord,
)

from ai.data_ops import (
    DatasetIngestionEngine,
    DatasetIngestionError,
    DataQualityEngine,
    UnsafeFileError,
)
from ai.evaluation import ChampionChallengerEvaluator, IndependentModelEvaluator
from ai.governance import GovernanceViolationError, ModelGovernanceService
from ai.inference.shadow_runner import ShadowInferenceService
from ai.learning import (
    ActiveLearningEngine,
    LeakagePreventionError,
    SplitStrategy,
    TrainingDatasetBuilder,
    VerifiedFeedbackService,
)
from ai.registry.model_registry import (
    ModelDeploymentStatus,
    ModelLifecycleStatus,
    ModelRegistry,
)
from ai.training.artifact_manager import ArtifactIntegrityError, ModelArtifactManager
from ai.training.hpo import HyperparameterOptimizer
from ai.training.orchestrator import ConcurrencyLimitExceededError, TrainingOrchestrator
from ai.training.triggers import RetrainingTriggerEngine


client = TestClient(app)


def _uid(prefix: str = "ID") -> str:
    return f"{prefix}-{uuid.uuid4().hex[:8].upper()}"


def _make_user_token(db, username: str, role: str, farm_id: int | None, is_active: bool = True, is_platform_admin: bool = False):
    user = User(
        username=username,
        email=f"{username}@audit.aquaintel.io",
        hashed_password=hash_password("AuditPass!123"),
        full_name=f"Audit {username}",
        role=role,
        farm_id=farm_id,
        is_active=is_active,
        is_platform_admin=is_platform_admin,
    )
    db.add(user)
    db.commit()
    db.refresh(user)
    tok = create_access_token(
        data={"sub": user.username, "role": user.role, "farm_id": user.farm_id},
        expires_delta=timedelta(hours=1),
    )
    return user, {"Authorization": f"Bearer {tok}"}


def _seed_two_commercial_farms(db):
    f1 = Farm(id=301, name="Commercial Farm Alpha", location="Nellore", total_area_ha=12.0)
    f2 = Farm(id=302, name="Commercial Farm Beta", location="Bhimavaram", total_area_ha=15.0)
    p1 = Pond(id=3001, farm_id=301, pond_number=301, name="A-01", area_ha=1.5, current_age_days=45)
    p2 = Pond(id=3002, farm_id=302, pond_number=302, name="B-01", area_ha=1.8, current_age_days=50)
    db.add_all([f1, f2, p1, p2])
    db.commit()
    return f1, f2, p1, p2


def _make_wq_csv(n_rows: int = 40, base_ts: datetime | None = None, prefix: str = "WQ") -> bytes:
    start = base_ts or datetime(2026, 10, 1, 0, 0, tzinfo=timezone.utc)
    rows = []
    for i in range(n_rows):
        ts = (start + timedelta(hours=3 * i)).isoformat()
        temp = 27.5 + 1.5 * math.sin(i / 4.0)
        do_0 = 5.4 + 0.8 * math.cos(i / 3.0)
        if i == 10:
            # Valid extreme hypoxia stress reading (should be preserved, NOT discarded!)
            do_0 = 2.1
        sal = 18.0 + 0.02 * i
        ph = 7.9 + 0.01 * (i % 5)
        target_do = max(1.5, do_0 - 0.15 + 0.05 * math.cos(i))
        rows.append(
            {
                "record_id": f"{prefix}-{i:03d}",
                "timestamp_utc": ts,
                "pond_id": 3001,
                "water_temperature": round(temp, 3),
                "init_do": round(do_0, 3),
                "salinity": round(sal, 3),
                "ph": round(ph, 3),
                "forecast_horizon_hours": 3 if i % 2 == 0 else 24,
                "target_do": round(target_do, 3),
            }
        )
    return pd.DataFrame(rows).to_csv(index=False).encode("utf-8")


def _make_disease_csv(n_rows: int = 80, prefix: str = "DIS") -> bytes:
    start = datetime(2026, 10, 1, 0, 0, tzinfo=timezone.utc)
    classes = ["HEALTHY", "HEALTHY", "HEALTHY", "WSSV", "VIBRIOSIS", "AHPND_EMS"]
    rows = []
    for i in range(n_rows):
        cls_lbl = classes[i % len(classes)]
        is_crit = cls_lbl in {"WSSV", "AHPND_EMS"}
        rows.append(
            {
                "record_id": f"{prefix}-{i:03d}",
                "timestamp_utc": (start + timedelta(hours=4 * i)).isoformat(),
                "culture_day": 20 + (i % 60),
                "temperature_c": 31.5 if is_crit else 28.0 + (i % 3) * 0.4,
                "do_mg_l": 3.0 if is_crit else 5.8 - (i % 4) * 0.2,
                "ph": 7.6 if is_crit else 8.0,
                "salinity_ppt": 18.5 + (i % 5) * 0.3,
                "tan_mg_l": 0.9 if is_crit else 0.15 + (i % 4) * 0.05,
                "mortality_count_24h": 45 if is_crit else (5 if cls_lbl == "VIBRIOSIS" else 1),
                "disease_label": cls_lbl,
            }
        )
    return pd.DataFrame(rows).to_csv(index=False).encode("utf-8")


def _make_feeding_csv(n_rows: int = 40, prefix: str = "FEED") -> bytes:
    start = datetime(2026, 10, 1, 0, 0, tzinfo=timezone.utc)
    rows = []
    for i in range(n_rows):
        doc = 20 + i
        biomass = 400.0 + i * 25.0
        temp = 28.5 + 0.5 * math.sin(i / 4.0)
        do_val = 5.5 + 0.3 * math.cos(i / 3.0)
        tan = 0.15 + 0.01 * (i % 6)
        advisory_kg = round(biomass * 0.025, 3)
        rows.append(
            {
                "record_id": f"{prefix}-{i:03d}",
                "timestamp_utc": (start + timedelta(days=i)).isoformat(),
                "doc": doc,
                "biomass_kg": biomass,
                "water_temperature": round(temp, 3),
                "do_mg_l": round(do_val, 3),
                "ammonia_tan": round(tan, 3),
                "recommended_feed_kg": advisory_kg,
            }
        )
    return pd.DataFrame(rows).to_csv(index=False).encode("utf-8")


def _make_growth_csv(n_rows: int = 40, prefix: str = "GRW") -> bytes:
    start = datetime(2026, 10, 1, 0, 0, tzinfo=timezone.utc)
    rows = []
    for i in range(n_rows):
        doc = 10 + i * 2
        w_inf, k, t0 = 42.0, 0.022, -2.0
        abw = w_inf * ((1.0 - math.exp(-k * (doc - t0))) ** 3)
        rows.append(
            {
                "record_id": f"{prefix}-{i:03d}",
                "timestamp_utc": (start + timedelta(days=i * 2)).isoformat(),
                "doc": doc,
                "water_temperature": 29.0,
                "observed_abw_g": round(abw, 3),
            }
        )
    return pd.DataFrame(rows).to_csv(index=False).encode("utf-8")


# ==============================================================================
# 1. BASELINE, CONFIG & OPENAPI INVENTORY VERIFICATION
# ==============================================================================


def test_audit_fail_closed_production_demo_mode_and_foreign_keys(isolated_test_db):
    with pytest.raises(RuntimeError, match="DEMO_MODE cannot be enabled"):
        Settings(ENVIRONMENT="production", DEMO_MODE=True)

    with isolated_test_db.connect() as conn:
        fk_enabled = conn.execute(text("PRAGMA foreign_keys")).scalar()
        assert fk_enabled == 1


def test_audit_openapi_endpoint_inventory():
    spec = app.openapi()
    v1_mlops = [
        (m.upper(), p)
        for p, methods in spec.get("paths", {}).items()
        if p.startswith("/api/v1/ai/mlops")
        for m in methods.keys()
    ]
    # Note: 4D.4 report text wrote "31 endpoints", actual implementation exposes 33 unique /api/v1/ai/mlops operations
    assert len(v1_mlops) == 33


# ==============================================================================
# 2. EXHAUSTIVE 33-ENDPOINT AUTHENTICATION, DEMO MODE & ROLE MATRIX
# ==============================================================================


MLOPS_ENDPOINTS = [
    ("GET", "/api/v1/ai/mlops/overview", None),
    ("GET", "/api/v1/ai/mlops/datasets", None),
    ("POST", "/api/v1/ai/mlops/datasets/ingest", {"dataset_id": "X", "dataset_name": "X", "domain": "WATER_QUALITY", "version": "1", "file_format": "csv", "content_text": "a,b\n1,2", "provenance_classification": "REAL_MEASURED"}),
    ("GET", "/api/v1/ai/mlops/datasets/NONEXISTENT/versions", None),
    ("POST", "/api/v1/ai/mlops/datasets/NONEXISTENT/validate", {}),
    ("GET", "/api/v1/ai/mlops/datasets/NONEXISTENT/quality-report", None),
    ("POST", "/api/v1/ai/mlops/datasets/NONEXISTENT/approve", {}),
    ("POST", "/api/v1/ai/mlops/feedback", {"feedback_type": "SENSOR_MEASUREMENT", "label_value": {"do_mg_l": 5.5}, "verification_method": "CALIBRATED_SENSOR", "label_source": "FIELD", "provenance": "REAL_MEASURED"}),
    ("GET", "/api/v1/ai/mlops/feedback", None),
    ("POST", "/api/v1/ai/mlops/feedback/FB-NONE/review", {}),
    ("POST", "/api/v1/ai/mlops/feedback/FB-NONE/verify", {}),
    ("POST", "/api/v1/ai/mlops/feedback/FB-NONE/reject", {}),
    ("POST", "/api/v1/ai/mlops/active-learning/select", {"domain": "DISEASE_RISK"}),
    ("GET", "/api/v1/ai/mlops/active-learning/candidates", None),
    ("GET", "/api/v1/ai/mlops/active-learning/candidates/AL-NONE", None),
    ("POST", "/api/v1/ai/mlops/active-learning/candidates/AL-NONE/review", {"verified_label": {"disease_label": "HEALTHY"}, "verification_method": "LAB_PCR_ASSAY", "label_source": "LAB"}),
    ("GET", "/api/v1/ai/mlops/active-learning/progress", None),
    ("POST", "/api/v1/ai/mlops/training/triggers/evaluate", {"domain": "WATER_QUALITY", "dataset_version_id": "NONEXISTENT"}),
    ("POST", "/api/v1/ai/mlops/training/jobs", {"domain": "WATER_QUALITY", "dataset_version_id": "NONEXISTENT", "training_config": {"feature_columns": ["a"], "target_column": "b"}}),
    ("GET", "/api/v1/ai/mlops/training/jobs", None),
    ("GET", "/api/v1/ai/mlops/training/jobs/TJ-NONE", None),
    ("POST", "/api/v1/ai/mlops/training/jobs/TJ-NONE/run", None),
    ("POST", "/api/v1/ai/mlops/training/jobs/TJ-NONE/cancel", None),
    ("GET", "/api/v1/ai/mlops/training/jobs/TJ-NONE/trials", None),
    ("POST", "/api/v1/ai/mlops/evaluations/run", {"model_id": "M", "model_version": "1", "dataset_version_id": "D", "target_column": "y"}),
    ("GET", "/api/v1/ai/mlops/evaluations", None),
    ("POST", "/api/v1/ai/mlops/evaluations/compare", {"domain": "WATER_QUALITY", "challenger_evaluation_id": "E-NONE"}),
    ("POST", "/api/v1/ai/mlops/governance/models/M-NONE/request-approval", {"model_version": "1", "rationale": "audit check rationale"}),
    ("POST", "/api/v1/ai/mlops/governance/models/M-NONE/decide", {"model_version": "1", "decision": "APPROVED", "rationale": "audit check rationale"}),
    ("POST", "/api/v1/ai/mlops/governance/promote", {"domain": "WATER_QUALITY", "target_model_id": "M", "target_model_version": "1", "environment": "TEST_ISOLATED", "reason": "audit promote test"}),
    ("POST", "/api/v1/ai/mlops/governance/rollback", {"domain": "WATER_QUALITY", "environment": "TEST_ISOLATED", "reason": "audit rollback test"}),
    ("GET", "/api/v1/ai/mlops/governance/history", None),
    ("POST", "/api/v1/ai/mlops/shadow/predict", {"model_id": "M", "model_version": "1", "pond_id": 3001, "input_features": {"a": 1}, "shadow_enabled": False}),
]


def _snapshot_mlops_counts(db) -> tuple:
    return (
        db.query(DatasetVersionRecord).count(),
        db.query(DatasetQualityReportRecord).count(),
        db.query(VerifiedFeedbackRecord).count(),
        db.query(ActiveLearningCandidateRecord).count(),
        db.query(TrainingJobRecord).count(),
        db.query(TrainingTrialRecord).count(),
        db.query(ModelEvaluationRecord).count(),
        db.query(ModelArtifactRecord).count(),
        db.query(ModelApprovalRecord).count(),
        db.query(ModelPromotionRecord).count(),
    )


def test_audit_all_33_endpoints_reject_unauthenticated_invalid_expired_inactive(isolated_test_db, monkeypatch):
    from app.database import SessionLocal

    db = SessionLocal()
    _seed_two_commercial_farms(db)
    _, inactive_hdr = _make_user_token(db, _uid("inact"), "FARM_MANAGER", 301, is_active=False)

    monkeypatch.setattr(app_settings, "DEMO_MODE", False)
    expired_tok = create_access_token(
        data={"sub": "admin", "role": "ADMIN"},
        expires_delta=timedelta(minutes=-5),
    )

    before_counts = _snapshot_mlops_counts(db)
    for method, path, body in MLOPS_ENDPOINTS:
        req_fn = getattr(client, method.lower())
        kwargs = {"json": body} if body is not None else {}

        # Unauthenticated -> 401
        r_unauth = req_fn(path, **kwargs)
        assert r_unauth.status_code == 401, f"{method} {path} returned {r_unauth.status_code} unauth"

        # Invalid token -> 401
        r_bad = req_fn(path, headers={"Authorization": "Bearer not.a.jwt"}, **kwargs)
        assert r_bad.status_code == 401, f"{method} {path} returned {r_bad.status_code} invalid jwt"

        # Expired token -> 401
        r_exp = req_fn(path, headers={"Authorization": f"Bearer {expired_tok}"}, **kwargs)
        assert r_exp.status_code == 401, f"{method} {path} returned {r_exp.status_code} expired jwt"

        # Deactivated user -> 401
        r_inact = req_fn(path, headers=inactive_hdr, **kwargs)
        assert r_inact.status_code == 401, f"{method} {path} returned {r_inact.status_code} inactive user"

    assert _snapshot_mlops_counts(db) == before_counts
    db.close()


def test_audit_role_and_demo_mutation_guards(isolated_test_db):
    from app.database import SessionLocal

    db = SessionLocal()
    _seed_two_commercial_farms(db)
    _, viewer_hdr = _make_user_token(db, _uid("vw"), "VIEWER", 301)
    _, op_hdr = _make_user_token(db, _uid("op"), "OPERATOR", 301)
    _, fm_hdr = _make_user_token(db, _uid("fm"), "FARM_MANAGER", 301)

    demo_tok = create_access_token(data={"sub": "demo_user", "role": "DEMO_VIEWER", "farm_id": 999})
    demo_hdr = {"Authorization": f"Bearer {demo_tok}"}

    before_counts = _snapshot_mlops_counts(db)

    admin_only_paths = [
        ("POST", "/api/v1/ai/mlops/datasets/DS-X/approve", {}),
        ("POST", "/api/v1/ai/mlops/governance/models/M-X/decide", {"model_version": "1", "decision": "APPROVED", "rationale": "escalation test"}),
        ("POST", "/api/v1/ai/mlops/governance/promote", {"domain": "WATER_QUALITY", "target_model_id": "M", "target_model_version": "1", "environment": "TEST_ISOLATED", "reason": "escalation test"}),
        ("POST", "/api/v1/ai/mlops/governance/rollback", {"domain": "WATER_QUALITY", "environment": "TEST_ISOLATED", "reason": "escalation test"}),
    ]
    for method, path, body in admin_only_paths:
        for hdr in (demo_hdr, viewer_hdr, op_hdr, fm_hdr):
            r = client.post(path, json=body, headers=hdr)
            assert r.status_code == 403, f"Admin-only {path} permitted non-admin ({r.status_code})"

    manager_or_admin_paths = [
        ("POST", "/api/v1/ai/mlops/datasets/ingest", {"dataset_id": "X", "dataset_name": "X", "domain": "WATER_QUALITY", "version": "1", "file_format": "csv", "content_text": "a,b\n1,2", "provenance_classification": "REAL_MEASURED"}),
        ("POST", "/api/v1/ai/mlops/datasets/NONEXISTENT/validate", {}),
        ("POST", "/api/v1/ai/mlops/feedback/FB-NONE/review", {}),
        ("POST", "/api/v1/ai/mlops/feedback/FB-NONE/verify", {}),
        ("POST", "/api/v1/ai/mlops/feedback/FB-NONE/reject", {}),
        ("POST", "/api/v1/ai/mlops/active-learning/select", {"domain": "DISEASE_RISK"}),
        ("POST", "/api/v1/ai/mlops/active-learning/candidates/AL-NONE/review", {"verified_label": {"disease_label": "HEALTHY"}, "verification_method": "LAB_PCR_ASSAY", "label_source": "LAB"}),
        ("POST", "/api/v1/ai/mlops/training/triggers/evaluate", {"domain": "WATER_QUALITY", "dataset_version_id": "NONEXISTENT"}),
        ("POST", "/api/v1/ai/mlops/training/jobs", {"domain": "WATER_QUALITY", "dataset_version_id": "NONEXISTENT", "training_config": {"feature_columns": ["a"], "target_column": "b"}}),
        ("POST", "/api/v1/ai/mlops/evaluations/run", {"model_id": "M", "model_version": "1", "dataset_version_id": "D", "target_column": "y"}),
        ("POST", "/api/v1/ai/mlops/evaluations/compare", {"domain": "WATER_QUALITY", "challenger_evaluation_id": "E-NONE"}),
        ("POST", "/api/v1/ai/mlops/governance/models/M-NONE/request-approval", {"model_version": "1", "rationale": "audit check rationale"}),
        ("POST", "/api/v1/ai/mlops/shadow/predict", {"model_id": "M", "model_version": "1", "pond_id": 3001, "input_features": {"a": 1}, "shadow_enabled": False}),
    ]
    for method, path, body in manager_or_admin_paths:
        for hdr in (demo_hdr, viewer_hdr, op_hdr):
            r = client.post(path, json=body, headers=hdr)
            assert r.status_code == 403, f"Manager endpoint {path} returned {r.status_code}"

    # Demo also cannot submit feedback (even though OPERATOR can)
    r_demo_fb = client.post(
        "/api/v1/ai/mlops/feedback",
        json={"feedback_type": "SENSOR_MEASUREMENT", "label_value": {"do_mg_l": 5.5}, "verification_method": "CALIBRATED_SENSOR", "label_source": "FIELD", "provenance": "REAL_MEASURED"},
        headers=demo_hdr,
    )
    assert r_demo_fb.status_code == 403

    assert _snapshot_mlops_counts(db) == before_counts
    db.close()


# ==============================================================================
# 3. CONFIRMED TENANT-ISOLATION, DEMO-999 & GOVERNANCE DEFECT PROOFS
# ==============================================================================


def test_audit_f01_cross_tenant_governance_history_isolation(isolated_test_db):
    from app.database import SessionLocal

    db = SessionLocal()
    _seed_two_commercial_farms(db)
    _, vw_beta_hdr = _make_user_token(db, _uid("vwbeta"), "VIEWER", 302)

    # Farm 301 confidential approval and promotion records
    db.add(
        ModelApprovalRecord(
            approval_id="APPR-ALPHA-SECRET",
            model_id="AQUAINTEL-ALPHA-PRIVATE",
            model_version="1.0.0",
            domain="WATER_QUALITY",
            decision="APPROVED",
            requested_by="alpha_manager",
            decided_by="platform_admin",
            decider_role="ADMIN",
            rationale="Confidential Farm 301 validation notes",
            created_at=datetime.now(timezone.utc),
        )
    )
    db.add(
        ModelPromotionRecord(
            promotion_id="PROM-ALPHA-SECRET",
            domain="WATER_QUALITY",
            farm_id=301,
            environment="TEST_ISOLATED",
            target_model_id="AQUAINTEL-ALPHA-PRIVATE",
            target_model_version="1.0.0",
            action="PROMOTE",
            authorized_by="platform_admin",
            reason="Private Farm 301 promotion",
            status="COMPLETED",
            created_at=datetime.now(timezone.utc),
        )
    )
    db.commit()

    res = client.get("/api/v1/ai/mlops/governance/history", headers=vw_beta_hdr)
    assert res.status_code == 200
    data = res.json()
    leaked_approvals = [a for a in data["approvals"] if a["approval_id"] == "APPR-ALPHA-SECRET"]
    leaked_promotions = [p for p in data["promotions"] if p["promotion_id"] == "PROM-ALPHA-SECRET"]
    db.close()
    assert not leaked_approvals and not leaked_promotions


def test_audit_f02_commercial_farm_999_collision_with_demo_viewer(isolated_test_db, tmp_path):
    from app.database import SessionLocal

    db = SessionLocal()
    # Commercial farm explicitly created with ID 999
    f999 = Farm(id=999, name="Commercial Enterprise 999", location="Kakinada", total_area_ha=40.0)
    p999 = Pond(id=9991, farm_id=999, pond_number=999, name="C999-01", area_ha=2.0, current_age_days=40)
    db.add_all([f999, p999])
    db.commit()

    ds_rec, _, _ = DatasetIngestionEngine.ingest_dataset(
        db=db,
        dataset_id="COMM_999_SECRET",
        dataset_name="Confidential Commercial Farm 999 Dataset",
        domain="WATER_QUALITY",
        version="1.0.0",
        raw_bytes=_make_wq_csv(15),
        file_format="csv",
        provenance_classification="REAL_MEASURED",
        creator_identity="owner999",
        farm_id=999,
        storage_root=tmp_path / "managed_999",
    )
    VerifiedFeedbackService.submit_feedback(
        db=db,
        farm_id=999,
        feedback_type="SENSOR_MEASUREMENT",
        label_value={"do_mg_l": 5.2},
        observation_timestamp=datetime.now(timezone.utc),
        verification_method="CALIBRATED_YSI_PROBE",
        label_source="COMMERCIAL_999_SENSOR",
        provenance="REAL_MEASURED",
        submitted_by="owner999",
        pond_id=9991,
    )
    TrainingOrchestrator.submit_job(
        db=db,
        farm_id=999,
        domain="WATER_QUALITY",
        dataset_version_id=ds_rec.version_id,
        requested_by="owner999",
        training_config={"feature_columns": ["water_temperature", "init_do"], "target_column": "target_do"},
    )

    demo_tok = create_access_token(data={"sub": "demo_user", "role": "DEMO_VIEWER", "farm_id": 999})
    demo_hdr = {"Authorization": f"Bearer {demo_tok}"}

    ov = client.get("/api/v1/ai/mlops/overview", headers=demo_hdr).json()
    ds = client.get("/api/v1/ai/mlops/datasets", headers=demo_hdr).json()
    fb = client.get("/api/v1/ai/mlops/feedback", headers=demo_hdr).json()
    tj = client.get("/api/v1/ai/mlops/training/jobs", headers=demo_hdr).json()
    db.close()

    assert ov["counts"]["managed_dataset_versions"] == 0
    assert len(ds["datasets"]) == 0
    assert fb["total"] == 0
    assert tj["total"] == 0


def test_audit_f05a_cross_tenant_model_artifact_evaluation(isolated_test_db, tmp_path):
    from app.database import SessionLocal

    db = SessionLocal()
    _seed_two_commercial_farms(db)
    _, fm_beta_hdr = _make_user_token(db, _uid("fmbeta"), "FARM_MANAGER", 302)

    ds_alpha, _, _ = DatasetIngestionEngine.ingest_dataset(
        db=db,
        dataset_id=_uid("WQ_ALPHA"),
        dataset_name="Alpha WQ",
        domain="WATER_QUALITY",
        version="1.0.0",
        raw_bytes=_make_wq_csv(30),
        file_format="csv",
        provenance_classification="REAL_MEASURED",
        creator_identity="alpha",
        farm_id=301,
        storage_root=tmp_path / "ds_a",
    )
    ds_beta, _, _ = DatasetIngestionEngine.ingest_dataset(
        db=db,
        dataset_id=_uid("WQ_BETA"),
        dataset_name="Beta WQ",
        domain="WATER_QUALITY",
        version="1.0.0",
        raw_bytes=_make_wq_csv(30, prefix="WQB"),
        file_format="csv",
        provenance_classification="REAL_MEASURED",
        creator_identity="beta",
        farm_id=302,
        storage_root=tmp_path / "ds_b",
    )
    job = TrainingOrchestrator.submit_job(
        db=db,
        farm_id=301,
        domain="WATER_QUALITY",
        dataset_version_id=ds_alpha.version_id,
        requested_by="alpha",
        training_config={
            "feature_columns": ["water_temperature", "init_do", "salinity", "ph"],
            "target_column": "target_do",
        },
        hpo_config={"method": "grid", "max_trials": 2, "param_space": {"alpha": [1.0], "model_family": ["ridge"]}},
    )
    job = TrainingOrchestrator.execute_job(db=db, job_id=job.job_id, artifacts_root=tmp_path / "art_a")

    # Farm 302 attempts to evaluate Farm 301's private candidate model artifact on Farm 302's dataset
    r = client.post(
        "/api/v1/ai/mlops/evaluations/run",
        json={
            "model_id": job.candidate_model_id,
            "model_version": job.candidate_model_version,
            "dataset_version_id": ds_beta.version_id,
            "target_column": "target_do",
        },
        headers=fm_beta_hdr,
    )
    db.close()
    assert r.status_code in (403, 404)


def test_audit_f05b_platform_admin_blocked_from_farm302_feedback_verify(isolated_test_db):
    from app.database import SessionLocal

    db = SessionLocal()
    _seed_two_commercial_farms(db)
    _, admin_hdr = _make_user_token(db, _uid("platadmin"), "ADMIN", farm_id=None, is_platform_admin=True)

    fb = VerifiedFeedbackService.submit_feedback(
        db=db,
        farm_id=302,
        feedback_type="SENSOR_MEASUREMENT",
        label_value={"do_mg_l": 5.4},
        observation_timestamp=datetime.now(timezone.utc),
        verification_method="CALIBRATED_YSI_PROBE",
        label_source="FARM_302_PROBE",
        provenance="REAL_MEASURED",
        submitted_by="beta_op",
        pond_id=3002,
    )
    # Missing farm_id must be rejected cleanly (no silent first-farm fallback)
    r_ambig = client.post(
        f"/api/v1/ai/mlops/feedback/{fb.feedback_id}/verify",
        json={"notes": "Missing farm context"},
        headers=admin_hdr,
    )
    assert r_ambig.status_code == 400

    # Wrong farm_id rejected with 404
    r_wrong = client.post(
        f"/api/v1/ai/mlops/feedback/{fb.feedback_id}/verify?farm_id=301",
        json={"notes": "Wrong farm context"},
        headers=admin_hdr,
    )
    assert r_wrong.status_code == 404

    # Authorized explicit ?farm_id=302 succeeds
    r = client.post(
        f"/api/v1/ai/mlops/feedback/{fb.feedback_id}/verify?farm_id=302",
        json={"notes": "Admin verifying Farm 302 feedback"},
        headers=admin_hdr,
    )
    db.close()
    assert r.status_code == 200


def test_audit_f06a_cross_tenant_dataset_version_namespace_collision(isolated_test_db, tmp_path):
    from app.database import SessionLocal

    db = SessionLocal()
    _seed_two_commercial_farms(db)
    DatasetIngestionEngine.ingest_dataset(
        db=db,
        dataset_id="SHARED_NAME_POND_LOG",
        dataset_name="Farm 301 Log",
        domain="WATER_QUALITY",
        version="1.0.0",
        raw_bytes=_make_wq_csv(12, prefix="A"),
        file_format="csv",
        provenance_classification="REAL_MEASURED",
        creator_identity="alpha",
        farm_id=301,
        storage_root=tmp_path / "d1",
    )
    rec2, _, _ = DatasetIngestionEngine.ingest_dataset(
        db=db,
        dataset_id="SHARED_NAME_POND_LOG",
        dataset_name="Farm 302 Log",
        domain="WATER_QUALITY",
        version="1.0.0",
        raw_bytes=_make_wq_csv(12, prefix="B"),
        file_format="csv",
        provenance_classification="REAL_MEASURED",
        creator_identity="beta",
        farm_id=302,
        storage_root=tmp_path / "d2",
    )
    db.close()
    assert rec2.farm_id == 302


def test_audit_f06b_dataset_tampering_not_verified_on_read(isolated_test_db, tmp_path):
    from app.database import SessionLocal

    db = SessionLocal()
    _seed_two_commercial_farms(db)
    rec, _, _ = DatasetIngestionEngine.ingest_dataset(
        db=db,
        dataset_id=_uid("TAMPER_DS"),
        dataset_name="Tamper Check Dataset",
        domain="WATER_QUALITY",
        version="1.0.0",
        raw_bytes=_make_wq_csv(16),
        file_format="csv",
        provenance_classification="REAL_MEASURED",
        creator_identity="alpha",
        farm_id=301,
        storage_root=tmp_path / "tamper_ds",
    )
    stored_path = Path(rec.storage_path)
    stored_path.write_text(stored_path.read_text(encoding="utf-8").replace("5.4", "9.9"), encoding="utf-8")

    # Expected: checksum mismatch error when attempting to build training splits from tampered file
    with pytest.raises((ValueError, RuntimeError, ArtifactIntegrityError, DatasetIngestionError)):
        TrainingDatasetBuilder.build_from_dataset_version(
            db=db,
            dataset_version_id=rec.version_id,
            feature_columns=["water_temperature", "init_do"],
            target_column="target_do",
            farm_id=301,
        )
    db.close()


# ==============================================================================
# 4. DATASET INGESTION, SAFETY, QUALITY, UNITS & IMAGE READINESS
# ==============================================================================


def test_audit_ingestion_edge_cases_security_and_formats(isolated_test_db, tmp_path):
    from app.database import SessionLocal

    db = SessionLocal()
    _seed_two_commercial_farms(db)

    # Path traversal & unsafe extension blocking
    with pytest.raises(UnsafeFileError):
        DatasetIngestionEngine.validate_safe_relative_path("../../etc/passwd", tmp_path)
    with pytest.raises(UnsafeFileError):
        DatasetIngestionEngine.validate_safe_relative_path("/abs/secret.csv", tmp_path)
    with pytest.raises(UnsafeFileError):
        DatasetIngestionEngine.parse_tabular_bytes(b"abc", "csv", filename="evil.pkl")
    with pytest.raises(UnsafeFileError):
        DatasetIngestionEngine.parse_tabular_bytes(b"1234567890" * 50, "csv", max_file_bytes=100)

    # ZIP symlink and bomb limits
    bad_zip = tmp_path / "symlink.zip"
    with zipfile.ZipFile(bad_zip, "w") as zf:
        zi = zipfile.ZipInfo("evil_link.txt")
        zi.create_system = 3
        zi.external_attr = (0o120777 << 16)
        zf.writestr(zi, "/etc/passwd")
    with pytest.raises(UnsafeFileError, match="Symlink"):
        DatasetIngestionEngine.safe_extract_zip(bad_zip, tmp_path / "out_sym")

    bomb_zip = tmp_path / "bomb.zip"
    with zipfile.ZipFile(bomb_zip, "w", compression=zipfile.ZIP_DEFLATED) as zf:
        zf.writestr("big.csv", b"A" * 50000)
    with pytest.raises(UnsafeFileError, match="uncompressed size"):
        DatasetIngestionEngine.safe_extract_zip(bomb_zip, tmp_path / "out_bomb", max_uncompressed_bytes=1024)

    # Invalid UTF-8 & missing pyarrow error handling
    with pytest.raises(DatasetIngestionError):
        DatasetIngestionEngine.parse_tabular_bytes(b"\xff\xfe\x00\x01", "csv")
    with pytest.raises(DatasetIngestionError, match="pyarrow"):
        DatasetIngestionEngine.parse_tabular_bytes(b"PAR1xxxx", "parquet", filename="data.parquet")

    # JSON, JSONL, duplicate ingest immutability
    json_bytes = json.dumps(
        [{"timestamp_utc": "2026-10-01T00:00:00Z", "do_mg_l": 5.5, "water_temperature": 28.0}] * 3
    ).encode("utf-8")
    ds_j, _, _ = DatasetIngestionEngine.ingest_dataset(
        db=db,
        dataset_id=_uid("JSON_DS"),
        dataset_name="JSON WQ",
        domain="WATER_QUALITY",
        version="1.0.0",
        raw_bytes=json_bytes,
        file_format="json",
        provenance_classification="REAL_MEASURED",
        creator_identity="alpha",
        farm_id=301,
        storage_root=tmp_path / "ds_fmt",
    )
    assert ds_j.sample_count == 3

    with pytest.raises(DatasetIngestionError, match="Immutability violation"):
        DatasetIngestionEngine.ingest_dataset(
            db=db,
            dataset_id=ds_j.dataset_id,
            dataset_name="Overwrite",
            domain="WATER_QUALITY",
            version="1.0.0",
            raw_bytes=json_bytes,
            file_format="json",
            provenance_classification="REAL_MEASURED",
            creator_identity="alpha",
            farm_id=301,
            storage_root=tmp_path / "ds_fmt",
        )

    # JSONL
    jsonl_bytes = b'{"timestamp_utc":"2026-10-01T00:00:00Z","do_mg_l":5.4}\n{"timestamp_utc":"2026-10-01T03:00:00Z","do_mg_l":5.1}\n'
    ds_jl, _, _ = DatasetIngestionEngine.ingest_dataset(
        db=db,
        dataset_id=_uid("JSONL_DS"),
        dataset_name="JSONL WQ",
        domain="WATER_QUALITY",
        version="1.0.0",
        raw_bytes=jsonl_bytes,
        file_format="jsonl",
        provenance_classification="REAL_MEASURED",
        creator_identity="alpha",
        farm_id=301,
        storage_root=tmp_path / "ds_fmt",
    )
    assert ds_jl.sample_count == 2
    db.close()


def test_audit_data_quality_nan_inf_stress_units_and_image_readiness(isolated_test_db, tmp_path):
    from app.database import SessionLocal

    db = SessionLocal()
    _seed_two_commercial_farms(db)

    # CSV with Inf, impossible DO (-5), missingness, genuine hypoxia stress (DO=1.9), ug/L unit conversion
    raw_df = pd.DataFrame([
        {"record_id": "R1", "timestamp_utc": "2026-10-01T00:00:00Z", "do_mg_l": 1.9, "salinity": 18.0, "tan_mg_l": 200.0},   # valid genuine hypoxia + 200 ug/L = 0.2 mg/L
        {"record_id": "R2", "timestamp_utc": "2026-10-01T03:00:00Z", "do_mg_l": 5.8, "salinity": 19.0, "tan_mg_l": 150.0},   # valid
        {"record_id": "R3", "timestamp_utc": "2026-10-01T06:00:00Z", "do_mg_l": -5.0, "salinity": 18.0, "tan_mg_l": 100.0},  # impossible DO < 0
        {"record_id": "R4", "timestamp_utc": "2026-10-01T09:00:00Z", "do_mg_l": float("inf"), "salinity": 18.0, "tan_mg_l": 100.0},  # Inf
        {"record_id": "R5", "timestamp_utc": "bad-date", "do_mg_l": 5.5, "salinity": 18.0, "tan_mg_l": 100.0},               # bad timestamp
    ])
    ds_raw, _, _ = DatasetIngestionEngine.ingest_dataset(
        db=db,
        dataset_id=_uid("QUAL"),
        dataset_name="Mixed Quality DS",
        domain="WATER_QUALITY",
        version="1.0.0",
        raw_bytes=raw_df.to_csv(index=False).encode("utf-8"),
        file_format="csv",
        provenance_classification="REAL_MEASURED",
        creator_identity="alpha",
        farm_id=301,
        measurement_units={"tan_mg_l": "ug/L", "salinity": "psu"},
        storage_root=tmp_path / "qual_ds",
    )
    orig_checksum = ds_raw.output_checksum
    rep, clean_child = DataQualityEngine.validate_and_record(
        db=db,
        version_id=ds_raw.version_id,
        create_clean_version=True,
        creator_identity="alpha",
        storage_root=tmp_path / "qual_ds",
    )
    assert rep.total_samples == 5
    assert rep.valid_samples == 2
    assert rep.invalid_samples == 3
    assert rep.scientific_stress_preserved_count >= 1
    assert rep.unit_conversion_summary["tan_mg_l"]["converted"] is True
    assert rep.unit_conversion_summary["tan_mg_l"]["multiplier"] == 0.001
    assert rep.unit_conversion_summary["salinity"]["to_unit"] == "ppt"
    # Original immutable file untouched
    assert DatasetIngestionEngine.compute_sha256_file(Path(ds_raw.storage_path)) == orig_checksum
    assert clean_child is not None
    assert clean_child.parent_version == "1.0.0"
    assert clean_child.sample_count == 2

    # Image dataset manifest readiness: TigerShrimpBD cross-species + genuine vs augmented separation
    from PIL import Image
    img_dir = tmp_path / "shrimp_imgs"
    img_dir.mkdir(parents=True, exist_ok=True)
    img_a = img_dir / "wssv_orig.jpg"
    Image.new("RGB", (64, 64), color=(180, 40, 40)).save(img_a)
    img_b = img_dir / "healthy_orig.jpg"
    Image.new("RGB", (64, 64), color=(40, 180, 40)).save(img_b)

    manifest = [
        {"image_path": "wssv_orig.jpg", "disease_label": "WSSV", "species": "Penaeus monodon", "is_augmented": False, "original_image_id": "IMG01"},
        {"image_path": "wssv_orig.jpg", "disease_label": "WSSV", "species": "Penaeus monodon", "is_augmented": True, "original_image_id": "IMG01"},
        {"image_path": "healthy_orig.jpg", "disease_label": "HEALTHY", "species": "Litopenaeus vannamei", "is_augmented": False, "original_image_id": "IMG02"},
    ]
    ds_img, _, img_audit = DatasetIngestionEngine.ingest_dataset(
        db=db,
        dataset_id=_uid("TIGER_IMG"),
        dataset_name="TigerShrimpBD Pilot Manifest",
        domain="DISEASE_IMAGE_CLASSIFICATION",
        version="1.0.0",
        raw_bytes=json.dumps(manifest).encode("utf-8"),
        file_format="image_manifest",
        provenance_classification="RESEARCH_DATA",
        creator_identity="alpha",
        farm_id=301,
        filename="manifest.json",
        image_root_dir=img_dir,
        storage_root=tmp_path / "img_ds",
    )
    assert img_audit["genuine_images_by_class"]["WSSV"] == 1
    assert img_audit["augmented_images_by_class"]["WSSV"] == 1
    assert img_audit["duplicate_image_hashes"] == 1
    assert img_audit["cross_species_warning"] is not None and "Penaeus monodon" in img_audit["cross_species_warning"]
    assert img_audit["class_readiness_vs_1000_target"]["WSSV"]["meets_target"] is False
    assert img_audit["class_readiness_vs_1000_target"]["WSSV"]["deficit_to_target"] == 999
    db.close()


# ==============================================================================
# 5. FEEDBACK INTEGRITY & SCIENTIFIC LEAKAGE ATTACKS
# ==============================================================================


def test_audit_feedback_state_machine_revisions_and_ground_truth_rules(isolated_test_db):
    from app.database import SessionLocal

    db = SessionLocal()
    _seed_two_commercial_farms(db)

    # Prediction at t0
    t0 = datetime(2026, 11, 1, 10, 0, tzinfo=timezone.utc)
    pred = PredictionRecord(
        prediction_id=_uid("PRED"),
        farm_id=301,
        pond_id=3001,
        domain="DISEASE_RISK",
        prediction_type="DISEASE_PROBABILITY",
        model_id="AQUAINTEL-RF-DISEASE-V1.0-SYNTHETIC",
        model_version="1.0.0-synthetic",
        training_dataset_version="TEST",
        feature_schema_version="1.0.0",
        prediction_timestamp=t0,
        predicted_value={"pathogen_probability_distribution": {"WSSV": 0.48, "HEALTHY": 0.52}},
        input_data_refs={"do_mg_l": 4.8, "temperature_c": 29.0},
        is_simulated=False,
    )
    db.add(pred)
    db.commit()

    # Attack 1: Observation preceding prediction issuance rejected
    with pytest.raises(ValueError, match="Temporal leakage"):
        VerifiedFeedbackService.submit_feedback(
            db=db,
            farm_id=301,
            feedback_type="LAB_PCR_DISEASE",
            label_value={"disease_label": "WSSV"},
            observation_timestamp=t0 - timedelta(minutes=10),
            verification_method="LAB_PCR_ASSAY",
            label_source="LAB_PCR",
            provenance="LAB_CONFIRMED",
            submitted_by="vet",
            pond_id=3001,
            prediction_id=pred.prediction_id,
        )

    # Attack 2: User agreement cannot produce training_eligible=True
    fb_agree = VerifiedFeedbackService.submit_feedback(
        db=db,
        farm_id=301,
        feedback_type="LAB_PCR_DISEASE",
        label_value={"disease_label": "WSSV"},
        observation_timestamp=t0 + timedelta(hours=2),
        verification_method="USER_AGREEMENT",
        label_source="FARMER_CLICK",
        provenance="EXPERT_ANNOTATED",
        submitted_by="op1",
        pond_id=3001,
        prediction_id=pred.prediction_id,
    )
    fb_agree_ver = VerifiedFeedbackService.transition_feedback(
        db=db,
        feedback_id=fb_agree.feedback_id,
        farm_id=301,
        target_status="VERIFIED",
        reviewer_identity="mgr",
    )
    assert fb_agree_ver.training_eligible is False

    # Attack 3: Dispensed feeding adherence cannot become training-eligible biological consumption
    fb_disp = VerifiedFeedbackService.submit_feedback(
        db=db,
        farm_id=301,
        feedback_type="FEEDING_OBSERVATION",
        label_value={"dispensed_feed_kg": 12.0},
        observation_timestamp=t0 + timedelta(hours=1),
        verification_method="FEEDER_LOG",
        label_source="AUTO_FEEDER",
        provenance="DISPENSED_FEED_ADHERENCE",
        submitted_by="op1",
        pond_id=3001,
    )
    fb_disp_ver = VerifiedFeedbackService.transition_feedback(
        db=db,
        feedback_id=fb_disp.feedback_id,
        farm_id=301,
        target_status="VERIFIED",
        reviewer_identity="mgr",
    )
    assert fb_disp_ver.training_eligible is False

    # Valid LAB_PCR -> revision history + superseding
    fb_lab = VerifiedFeedbackService.submit_feedback(
        db=db,
        farm_id=301,
        feedback_type="LAB_PCR_DISEASE",
        label_value={"disease_label": "WSSV"},
        observation_timestamp=t0 + timedelta(hours=4),
        verification_method="LAB_PCR_ASSAY",
        label_source="STATE_AQUA_LAB",
        provenance="LAB_CONFIRMED",
        submitted_by="vet",
        pond_id=3001,
        prediction_id=pred.prediction_id,
    )
    VerifiedFeedbackService.transition_feedback(db=db, feedback_id=fb_lab.feedback_id, farm_id=301, target_status="UNDER_REVIEW", reviewer_identity="vet2")
    fb_ver = VerifiedFeedbackService.transition_feedback(db=db, feedback_id=fb_lab.feedback_id, farm_id=301, target_status="VERIFIED", reviewer_identity="vet2", notes="Confirmed WSSV CT=18.2")
    assert fb_ver.training_eligible is True
    assert fb_ver.revision_number == 3
    assert len(fb_ver.revision_history) == 3

    old_sup, sup = VerifiedFeedbackService.supersede_feedback(
        db=db,
        old_feedback_id=fb_ver.feedback_id,
        farm_id=301,
        new_label_value={"disease_label": "WSSV", "severity": "HIGH"},
        reviewer_identity="vet2",
        verification_method="LAB_PCR_ASSAY",
        provenance="LAB_CONFIRMED",
        notes="Updated quantitative PCR reading",
    )
    assert sup.feedback_id != fb_ver.feedback_id
    db.refresh(fb_ver)
    assert fb_ver.verification_status == "SUPERSEDED"
    assert fb_ver.training_eligible is False
    # Terminal state check
    with pytest.raises(ValueError):
        VerifiedFeedbackService.transition_feedback(db=db, feedback_id=fb_ver.feedback_id, farm_id=301, target_status="VERIFIED", reviewer_identity="vet2")
    db.close()


def test_audit_leakage_attacks_on_dataset_builder():
    t0 = datetime(2026, 10, 1, tzinfo=timezone.utc)
    # 1. Future feature timestamp attack
    df_future = pd.DataFrame([
        {
            "issuance_timestamp": t0.isoformat(),
            "observation_timestamp": (t0 + timedelta(hours=3)).isoformat(),
            "future_feat_ts": (t0 + timedelta(hours=1)).isoformat(),
            "temp": 28.0,
            "target_do": 5.2,
        }
    ] * 8)
    with pytest.raises(LeakagePreventionError, match="Future feature leakage"):
        TrainingDatasetBuilder.check_temporal_leakage(df_future, feature_ts_cols=["future_feat_ts"])

    # 2. AI prediction echo label_source attack
    df_echo = pd.DataFrame([{"temp": 28.0 + i * 0.1, "label_source": "AI_PREDICTION", "target_do": 5.0 + i * 0.05} for i in range(10)])
    with pytest.raises(LeakagePreventionError, match="AI_PREDICTION"):
        TrainingDatasetBuilder.build_splits_from_dataframe(
            df=df_echo, feature_columns=["temp"], target_column="target_do", domain="WATER_QUALITY", dataset_version_id="ECHO"
        )

    # 3. Cross-split duplicate stripping + train-only scaling verification
    df_dup = pd.DataFrame(
        [{"timestamp_utc": (t0 + timedelta(hours=i)).isoformat(), "feat_x": 10.0 if i < 10 else 100.0 + i, "target_y": 1.0 if i < 10 else 2.0 + i} for i in range(25)]
    )
    cohort = TrainingDatasetBuilder.build_splits_from_dataframe(
        df=df_dup,
        feature_columns=["feat_x"],
        target_column="target_y",
        domain="WATER_QUALITY",
        dataset_version_id="DEDUP",
        split_strategy=SplitStrategy.CHRONOLOGICAL,
    )
    assert cohort["removed_cross_split_duplicates"] == 9
    # Verify StandardScaler mean comes ONLY from train_df, NOT polluted by extreme test rows
    expected_train_mean = float(cohort["train_df"]["feat_x"].mean())
    assert abs(cohort["preprocessing_fitted_on_train_only"]["scaler_means"]["feat_x"] - expected_train_mean) < 1e-4

    # 4. IMAGE_GROUP_BY_ORIGINAL keeps originals and augmented derivatives in the SAME split
    img_rows = []
    for g in range(9):
        orig_id = f"ORIG-{g}"
        for aug in range(3):
            img_rows.append({"original_image_id": orig_id, "feat": float(g * 10 + aug), "disease_label": "WSSV" if g % 2 == 0 else "HEALTHY"})
    img_cohort = TrainingDatasetBuilder.build_splits_from_dataframe(
        df=pd.DataFrame(img_rows),
        feature_columns=["feat"],
        target_column="disease_label",
        domain="DISEASE_IMAGE_CLASSIFICATION",
        dataset_version_id="IMG_GRP",
        split_strategy=SplitStrategy.IMAGE_GROUP_BY_ORIGINAL,
    )
    tr_g = set(img_cohort["train_df"]["original_image_id"])
    va_g = set(img_cohort["val_df"]["original_image_id"])
    te_g = set(img_cohort["test_df"]["original_image_id"])
    assert not (tr_g & va_g) and not (tr_g & te_g) and not (va_g & te_g)


# ==============================================================================
# 6. FOUR-DOMAIN TRAINING, MATH VERIFICATION, HPO & DURABILITY
# ==============================================================================


def test_audit_end_to_end_training_all_4_domains_and_hand_math(isolated_test_db, tmp_path):
    from app.database import SessionLocal

    db = SessionLocal()
    _seed_two_commercial_farms(db)
    art_root = tmp_path / "cand_artifacts"
    ds_root = tmp_path / "cand_ds"

    configs = [
        ("WATER_QUALITY", _make_wq_csv(48), ["water_temperature", "init_do", "salinity", "ph", "forecast_horizon_hours"], "target_do"),
        ("DISEASE_RISK", _make_disease_csv(90), ["culture_day", "temperature_c", "do_mg_l", "ph", "salinity_ppt", "tan_mg_l", "mortality_count_24h"], "disease_label"),
        ("SMART_FEEDING", _make_feeding_csv(40), ["doc", "biomass_kg", "water_temperature", "do_mg_l", "ammonia_tan"], "recommended_feed_kg"),
        ("GROWTH_BIOMASS", _make_growth_csv(40), ["doc", "water_temperature"], "observed_abw_g"),
    ]

    for dom, payload, feats, tgt in configs:
        ds, _, _ = DatasetIngestionEngine.ingest_dataset(
            db=db,
            dataset_id=_uid(dom[:4]),
            dataset_name=f"{dom} Audit DS",
            domain=dom,
            version="1.0.0",
            raw_bytes=payload,
            file_format="csv",
            provenance_classification="REAL_MEASURED",
            creator_identity="alpha",
            farm_id=301,
            storage_root=ds_root,
        )
        job = TrainingOrchestrator.submit_job(
            db=db,
            farm_id=301,
            domain=dom,
            dataset_version_id=ds.version_id,
            requested_by="alpha",
            training_config={"feature_columns": feats, "target_column": tgt},
            hpo_config={"method": "grid", "max_trials": 2, "max_runtime_seconds": 15.0},
        )
        done_job = TrainingOrchestrator.execute_job(db=db, job_id=job.job_id, artifacts_root=art_root)
        assert done_job.status == "COMPLETED", f"{dom} failed: {done_job.error_message}"
        assert done_job.progress_pct == 100.0
        assert done_job.artifact_checksum is not None

        # Candidate NEVER self-approves or deploys
        art = db.query(ModelArtifactRecord).filter(
            ModelArtifactRecord.model_id == done_job.candidate_model_id,
            ModelArtifactRecord.model_version == done_job.candidate_model_version,
        ).first()
        assert art.approval_status == "CANDIDATE"
        assert done_job.evaluation_results["metrics"]["sample_count"] >= 4

    # Hand-verify IndependentModelEvaluator regression formulas
    y_t = np.array([4.0, 5.0, 6.0, 3.0, 4.5])
    y_p = np.array([4.2, 4.7, 5.8, 3.5, 4.3])
    y_0 = np.array([4.5, 5.5, 5.5, 3.0, 4.0])
    m, b, u = {}, {}, {}
    IndependentModelEvaluator._populate_regression_eval(m, b, u, y_t, y_p, pd.DataFrame({"init_do": y_0}))
    exp_mae = float(np.mean(np.abs(y_t - y_p)))
    exp_rmse = float(np.sqrt(np.mean((y_t - y_p) ** 2)))
    exp_bias = float(np.mean(y_p - y_t))
    exp_pmae = float(np.mean(np.abs(y_t - y_0)))
    exp_skill = 1.0 - (exp_mae / exp_pmae)
    assert abs(m["mae"] - exp_mae) < 1e-3
    assert abs(m["rmse"] - exp_rmse) < 1e-3
    assert abs(m["mean_bias"] - exp_bias) < 1e-3
    assert abs(b["persistence_mae"] - exp_pmae) < 1e-3
    assert abs(b["skill_score"] - exp_skill) < 1e-3
    db.close()


def test_audit_f03_smart_feeding_missing_saved_preprocessing(isolated_test_db, tmp_path):
    from app.database import SessionLocal

    db = SessionLocal()
    _seed_two_commercial_farms(db)
    ds, _, _ = DatasetIngestionEngine.ingest_dataset(
        db=db,
        dataset_id=_uid("FEED_PREP"),
        dataset_name="Feeding Preprocessing Audit",
        domain="SMART_FEEDING",
        version="1.0.0",
        raw_bytes=_make_feeding_csv(40),
        file_format="csv",
        provenance_classification="REAL_MEASURED",
        creator_identity="alpha",
        farm_id=301,
        storage_root=tmp_path / "ds_f",
    )
    job = TrainingOrchestrator.submit_job(
        db=db,
        farm_id=301,
        domain="SMART_FEEDING",
        dataset_version_id=ds.version_id,
        requested_by="alpha",
        training_config={
            "feature_columns": ["doc", "biomass_kg", "water_temperature", "do_mg_l", "ammonia_tan"],
            "target_column": "recommended_feed_kg",
        },
        hpo_config={"method": "grid", "max_trials": 2},
    )
    job = TrainingOrchestrator.execute_job(db=db, job_id=job.job_id, artifacts_root=tmp_path / "art_f")
    train_mae = job.evaluation_results["metrics"]["mae"]

    # Re-evaluate saved artifact on same dataset via IndependentModelEvaluator
    ev = IndependentModelEvaluator.evaluate_candidate(
        db=db,
        model_id=job.candidate_model_id,
        model_version=job.candidate_model_version,
        dataset_version_id=ds.version_id,
        target_column="recommended_feed_kg",
        evaluated_by="alpha",
        farm_id=301,
    )
    eval_mae = ev.metrics["mae"]
    db.close()
    # Unscaled raw features (biomass ~1000 kg) passed to standardized Ridge causes massive MAE distortion (>5x)
    assert eval_mae < max(train_mae * 3.0, 2.0)


def test_audit_job_atomic_claim_idempotency_cancellation_restart_and_hpo_bounds(isolated_test_db, tmp_path):
    from app.database import SessionLocal

    db = SessionLocal()
    _seed_two_commercial_farms(db)
    ds, _, _ = DatasetIngestionEngine.ingest_dataset(
        db=db,
        dataset_id=_uid("DUR"),
        dataset_name="Durability WQ",
        domain="WATER_QUALITY",
        version="1.0.0",
        raw_bytes=_make_wq_csv(32),
        file_format="csv",
        provenance_classification="REAL_MEASURED",
        creator_identity="alpha",
        farm_id=301,
        storage_root=tmp_path / "ds_dur",
    )

    # Idempotency
    j1 = TrainingOrchestrator.submit_job(
        db=db, farm_id=301, domain="WATER_QUALITY", dataset_version_id=ds.version_id,
        requested_by="alpha", training_config={"feature_columns": ["water_temperature", "init_do"], "target_column": "target_do"},
        idempotency_key="IDEM-KEY-AUDIT-1", max_retries=1,
    )
    j2 = TrainingOrchestrator.submit_job(
        db=db, farm_id=301, domain="WATER_QUALITY", dataset_version_id=ds.version_id,
        requested_by="alpha", training_config={"feature_columns": ["water_temperature", "init_do"], "target_column": "target_do"},
        idempotency_key="IDEM-KEY-AUDIT-1",
    )
    assert j1.job_id == j2.job_id

    # Two-worker atomic claim: only ONE wins
    assert TrainingOrchestrator.claim_job(db, j1.job_id, "worker-1") is True
    assert TrainingOrchestrator.claim_job(db, j1.job_id, "worker-2") is False

    # Crash / stall recovery: first stall -> requeued; second stall -> FAILED
    assert TrainingOrchestrator.recover_stalled_jobs(db) == 1
    db.refresh(j1)
    assert j1.status == "QUEUED" and j1.retry_count == 1
    assert TrainingOrchestrator.claim_job(db, j1.job_id, "worker-3") is True
    assert TrainingOrchestrator.recover_stalled_jobs(db) == 1
    db.refresh(j1)
    assert j1.status == "FAILED" and j1.failure_category == "WORKER_RESTART_INTERRUPTED"

    # Queued cancellation
    j_cancel = TrainingOrchestrator.submit_job(
        db=db, farm_id=301, domain="WATER_QUALITY", dataset_version_id=ds.version_id,
        requested_by="alpha", training_config={"feature_columns": ["water_temperature", "init_do"], "target_column": "target_do"},
    )
    canceled = TrainingOrchestrator.cancel_job(db, j_cancel.job_id, 301, "alpha")
    assert canceled.status == "CANCELLED"

    # HPO max_trials hard cap (25) even if larger requested
    best_p, _, trials = HyperparameterOptimizer.run_search(
        db=db,
        job_id=j_cancel.job_id,
        param_space={"x": list(range(40))},
        objective_fn=lambda p: (float(p["x"]), {}),
        max_trials=100,
    )
    assert len(trials) == HyperparameterOptimizer.MAX_ALLOWED_TRIALS == 25
    assert best_p["x"] == 24
    db.close()


def test_audit_f06c_submit_job_bypasses_per_farm_concurrency_limit(isolated_test_db, tmp_path):
    from app.database import SessionLocal

    db = SessionLocal()
    _seed_two_commercial_farms(db)
    datasets = []
    for k in range(3):
        ds, _, _ = DatasetIngestionEngine.ingest_dataset(
            db=db,
            dataset_id=_uid(f"CONC_{k}"),
            dataset_name=f"Conc {k}",
            domain="WATER_QUALITY",
            version="1.0.0",
            raw_bytes=_make_wq_csv(12, prefix=f"C{k}"),
            file_format="csv",
            provenance_classification="REAL_MEASURED",
            creator_identity="alpha",
            farm_id=301,
            storage_root=tmp_path / f"ds_c{k}",
        )
        datasets.append(ds)

    TrainingOrchestrator.submit_job(
        db=db, farm_id=301, domain="WATER_QUALITY", dataset_version_id=datasets[0].version_id,
        requested_by="alpha", training_config={"feature_columns": ["water_temperature", "init_do"], "target_column": "target_do"},
    )
    TrainingOrchestrator.submit_job(
        db=db, farm_id=301, domain="WATER_QUALITY", dataset_version_id=datasets[1].version_id,
        requested_by="alpha", training_config={"feature_columns": ["water_temperature", "init_do"], "target_column": "target_do"},
    )
    with pytest.raises(ConcurrencyLimitExceededError):
        TrainingOrchestrator.submit_job(
            db=db, farm_id=301, domain="WATER_QUALITY", dataset_version_id=datasets[2].version_id,
            requested_by="alpha", training_config={"feature_columns": ["water_temperature", "init_do"], "target_column": "target_do"},
        )
    active_cnt = db.query(TrainingJobRecord).filter(TrainingJobRecord.farm_id == 301, TrainingJobRecord.status == "QUEUED").count()
    db.close()
    assert active_cnt == 2


# ==============================================================================
# 7. GOVERNANCE, SYNTHETIC QUARANTINE, REGISTRY BUGS & ROLLBACK
# ==============================================================================


def test_audit_governance_synthetic_quarantine_tamper_promotion_and_rollback(isolated_test_db, tmp_path):
    from app.database import SessionLocal

    db = SessionLocal()
    _seed_two_commercial_farms(db)
    art_root = tmp_path / "gov_arts"
    ds_root = tmp_path / "gov_ds"

    # Synthetic candidate quarantined from ADMIN approval
    ds_synth, _, _ = DatasetIngestionEngine.ingest_dataset(
        db=db,
        dataset_id=_uid("SYNTH"),
        dataset_name="Synthetic Quarantine Test",
        domain="DISEASE_RISK",
        version="1.0.0",
        raw_bytes=_make_disease_csv(60),
        file_format="csv",
        provenance_classification="SYNTHETIC_DATA",
        creator_identity="alpha",
        farm_id=301,
        storage_root=ds_root,
    )
    assert ds_synth.approval_status == "QUARANTINED"
    j_synth = TrainingOrchestrator.submit_job(
        db=db, farm_id=301, domain="DISEASE_RISK", dataset_version_id=ds_synth.version_id,
        requested_by="alpha",
        training_config={
            "feature_columns": ["culture_day", "temperature_c", "do_mg_l", "ph", "salinity_ppt", "tan_mg_l", "mortality_count_24h"],
            "target_column": "disease_label",
            "allow_synthetic": True,
        },
        hpo_config={"method": "grid", "max_trials": 1},
    )
    j_synth = TrainingOrchestrator.execute_job(db=db, job_id=j_synth.job_id, artifacts_root=art_root)
    with pytest.raises(GovernanceViolationError, match="Synthetic model"):
        ModelGovernanceService.decide_approval(
            db=db,
            model_id=j_synth.candidate_model_id,
            model_version=j_synth.candidate_model_version,
            decision="APPROVED",
            decider_username="admin",
            decider_role="ADMIN",
            rationale="Attempt illegal approval of synthetic candidate",
        )

    # Real candidate lifecycle: train v1 & v2 (distinct model_ids here to test isolated promote & rollback)
    ds_real, _, _ = DatasetIngestionEngine.ingest_dataset(
        db=db,
        dataset_id=_uid("REAL_WQ"),
        dataset_name="Real WQ Calibration",
        domain="WATER_QUALITY",
        version="1.0.0",
        raw_bytes=_make_wq_csv(160),
        file_format="csv",
        provenance_classification="REAL_MEASURED",
        creator_identity="alpha",
        farm_id=301,
        storage_root=ds_root,
    )
    cands = []
    for idx in (1, 2):
        j = TrainingOrchestrator.submit_job(
            db=db, farm_id=301, domain="WATER_QUALITY", dataset_version_id=ds_real.version_id,
            requested_by="alpha",
            training_config={
                "feature_columns": ["water_temperature", "init_do", "salinity", "ph"],
                "target_column": "target_do",
                "candidate_model_id": f"M-GOV-{idx}",
                "candidate_version": f"{idx}.0.0",
            },
            hpo_config={"method": "grid", "max_trials": 1},
        )
        j = TrainingOrchestrator.execute_job(db=db, job_id=j.job_id, artifacts_root=art_root)
        ModelGovernanceService.decide_approval(
            db=db, model_id=j.candidate_model_id, model_version=j.candidate_model_version,
            decision="APPROVED", decider_username="admin", decider_role="ADMIN",
            rationale=f"Audit approval candidate {idx}",
        )
        cands.append(j)

    # Live production blocked
    with pytest.raises(GovernanceViolationError, match="Live production promotion is locked"):
        ModelGovernanceService.promote_to_environment(
            db=db, domain="WATER_QUALITY",
            target_model_id=cands[0].candidate_model_id, target_model_version=cands[0].candidate_model_version,
            environment="PRODUCTION", authorized_by="admin", authorized_role="ADMIN", reason="Should fail",
        )

    # Schema mismatch blocked
    with pytest.raises(GovernanceViolationError, match="Feature schema mismatch"):
        ModelGovernanceService.promote_to_environment(
            db=db, domain="WATER_QUALITY",
            target_model_id=cands[0].candidate_model_id, target_model_version=cands[0].candidate_model_version,
            environment="TEST_ISOLATED", authorized_by="admin", authorized_role="ADMIN",
            reason="Schema mismatch check", expected_feature_schema_version="9.9.9",
        )

    # Promote v1 -> promote v2 -> rollback to v1
    ModelGovernanceService.promote_to_environment(
        db=db, domain="WATER_QUALITY", target_model_id=cands[0].candidate_model_id,
        target_model_version=cands[0].candidate_model_version, environment="TEST_ISOLATED",
        authorized_by="admin", authorized_role="ADMIN", reason="Promote M1",
    )
    ModelGovernanceService.promote_to_environment(
        db=db, domain="WATER_QUALITY", target_model_id=cands[1].candidate_model_id,
        target_model_version=cands[1].candidate_model_version, environment="TEST_ISOLATED",
        authorized_by="admin", authorized_role="ADMIN", reason="Promote M2",
    )
    rb = ModelGovernanceService.rollback_environment(
        db=db, domain="WATER_QUALITY", environment="TEST_ISOLATED",
        authorized_by="admin", authorized_role="ADMIN", reason="Restore M1",
    )
    assert rb.action == "ROLLBACK"
    assert rb.target_model_id == cands[0].candidate_model_id

    # Tamper disk artifact -> verify SHA-256 detection
    art2 = db.query(ModelArtifactRecord).filter(
        ModelArtifactRecord.model_id == cands[1].candidate_model_id,
        ModelArtifactRecord.model_version == cands[1].candidate_model_version,
    ).first()
    Path(art2.artifact_location).write_bytes(b"TAMPERED_BINARY")
    with pytest.raises(ArtifactIntegrityError, match="Checksum mismatch"):
        ModelArtifactManager.verify_and_load_artifact(db, art2.model_id, art2.model_version)
    db.close()


def test_audit_f04a_model_registry_restart_blocks_approved_promotion(isolated_test_db, tmp_path):
    from app.database import SessionLocal

    db = SessionLocal()
    _seed_two_commercial_farms(db)
    ds, _, _ = DatasetIngestionEngine.ingest_dataset(
        db=db, dataset_id=_uid("RST"), dataset_name="Restart DS", domain="WATER_QUALITY",
        version="1.0.0", raw_bytes=_make_wq_csv(160), file_format="csv",
        provenance_classification="REAL_MEASURED", creator_identity="alpha", farm_id=301,
        storage_root=tmp_path / "ds_r",
    )
    j = TrainingOrchestrator.submit_job(
        db=db, farm_id=301, domain="WATER_QUALITY", dataset_version_id=ds.version_id,
        requested_by="alpha",
        training_config={"feature_columns": ["water_temperature", "init_do"], "target_column": "target_do", "candidate_model_id": _uid("RST_M"), "candidate_version": "1.0.0"},
        hpo_config={"method": "grid", "max_trials": 1},
    )
    j = TrainingOrchestrator.execute_job(db=db, job_id=j.job_id, artifacts_root=tmp_path / "art_r")
    ModelGovernanceService.decide_approval(
        db=db, model_id=j.candidate_model_id, model_version=j.candidate_model_version,
        decision="APPROVED", decider_username="admin", decider_role="ADMIN", rationale="Approved pre-restart",
    )

    # Simulate process restart resetting in-memory ModelRegistry cache
    ModelRegistry._registry.clear()
    ModelRegistry._initialized = False

    prom = ModelGovernanceService.promote_to_environment(
        db=db, domain="WATER_QUALITY", target_model_id=j.candidate_model_id,
        target_model_version=j.candidate_model_version, environment="TEST_ISOLATED",
        authorized_by="admin", authorized_role="ADMIN", reason="Promote after restart",
    )
    db.close()
    assert prom.status == "COMPLETED"


def test_audit_f04b_model_registry_single_version_key_collision(isolated_test_db, tmp_path):
    from app.database import SessionLocal

    db = SessionLocal()
    _seed_two_commercial_farms(db)
    ds, _, _ = DatasetIngestionEngine.ingest_dataset(
        db=db, dataset_id=_uid("VER"), dataset_name="Version Collision DS", domain="WATER_QUALITY",
        version="1.0.0", raw_bytes=_make_wq_csv(160), file_format="csv",
        provenance_classification="REAL_MEASURED", creator_identity="alpha", farm_id=301,
        storage_root=tmp_path / "ds_v",
    )
    shared_mid = _uid("SHARED_M")
    j1 = TrainingOrchestrator.submit_job(
        db=db, farm_id=301, domain="WATER_QUALITY", dataset_version_id=ds.version_id,
        requested_by="alpha",
        training_config={"feature_columns": ["water_temperature", "init_do"], "target_column": "target_do", "candidate_model_id": shared_mid, "candidate_version": "1.0.0"},
        hpo_config={"method": "grid", "max_trials": 1},
    )
    j1 = TrainingOrchestrator.execute_job(db=db, job_id=j1.job_id, artifacts_root=tmp_path / "art_v1")
    ModelGovernanceService.decide_approval(
        db=db, model_id=shared_mid, model_version="1.0.0",
        decision="APPROVED", decider_username="admin", decider_role="ADMIN", rationale="Approve v1",
    )

    # Train v2 under same model_id (unapproved!) -> overwrites _registry[shared_mid]
    j2 = TrainingOrchestrator.submit_job(
        db=db, farm_id=301, domain="WATER_QUALITY", dataset_version_id=ds.version_id,
        requested_by="alpha",
        training_config={"feature_columns": ["water_temperature", "init_do"], "target_column": "target_do", "candidate_model_id": shared_mid, "candidate_version": "2.0.0"},
        hpo_config={"method": "grid", "max_trials": 1},
    )
    TrainingOrchestrator.execute_job(db=db, job_id=j2.job_id, artifacts_root=tmp_path / "art_v2")

    ok, _ = ModelRegistry.can_deploy_production(shared_mid, db=db, model_version="1.0.0")
    db.close()
    assert ok is True


# ==============================================================================
# 8. SHADOW INFERENCE, ACTUATOR SAFETY PRESERVATION, LOG SANITIZATION & MIGRATION
# ==============================================================================


def test_audit_shadow_isolation_actuator_safety_and_log_sanitization(isolated_test_db, tmp_path):
    from app.database import SessionLocal

    db = SessionLocal()
    _seed_two_commercial_farms(db)
    ds, _, _ = DatasetIngestionEngine.ingest_dataset(
        db=db, dataset_id=_uid("SHAD"), dataset_name="Shadow DS", domain="WATER_QUALITY",
        version="1.0.0", raw_bytes=_make_wq_csv(40), file_format="csv",
        provenance_classification="REAL_MEASURED", creator_identity="alpha", farm_id=301,
        storage_root=tmp_path / "ds_s",
    )
    j = TrainingOrchestrator.submit_job(
        db=db, farm_id=301, domain="WATER_QUALITY", dataset_version_id=ds.version_id,
        requested_by="alpha",
        training_config={"feature_columns": ["water_temperature", "init_do", "salinity", "ph"], "target_column": "target_do"},
        hpo_config={"method": "grid", "max_trials": 1},
    )
    j = TrainingOrchestrator.execute_job(db=db, job_id=j.job_id, artifacts_root=tmp_path / "art_s")

    # Disabled by default
    dis = ShadowInferenceService.run_shadow_prediction(
        db=db, model_id=j.candidate_model_id, model_version=j.candidate_model_version,
        farm_id=301, pond_id=3001, input_features={"water_temperature": 28.0, "init_do": 5.5, "salinity": 18.0, "ph": 8.0},
    )
    assert dis["executed"] is False and dis["status"] == "SHADOW_DISABLED"
    assert db.query(PredictionRecord).filter(PredictionRecord.data_provenance == "SHADOW_CANDIDATE_EVALUATION").count() == 0

    # Enabled shadow isolates provenance and cannot modify actuator gate
    en = ShadowInferenceService.run_shadow_prediction(
        db=db, model_id=j.candidate_model_id, model_version=j.candidate_model_version,
        farm_id=301, pond_id=3001, input_features={"water_temperature": 28.0, "init_do": 5.5, "salinity": 18.0, "ph": 8.0},
        shadow_enabled=True,
    )
    assert en["executed"] is True and en["is_shadow"] is True
    assert en["authoritative_recommendation_modified"] is False
    assert en["actuator_control_authorized"] is False

    # Cross-farm shadow blocked
    with pytest.raises(PermissionError, match="Tenant isolation"):
        ShadowInferenceService.run_shadow_prediction(
            db=db, model_id=j.candidate_model_id, model_version=j.candidate_model_version,
            farm_id=302, pond_id=3002, input_features={"water_temperature": 28.0, "init_do": 5.5, "salinity": 18.0, "ph": 8.0},
            shadow_enabled=True,
        )

    # Feeding Safety Thresholds Unmodified (3.2 advisory cessation & 4.5 authoritative gate)
    rec_31 = SmartFeedingEngine.calculate_feeding_recommendation(biomass_kg=500.0, doc=45, temp_c=28.0, do_mg_l=3.1, ammonia_mg_l=0.1)
    assert rec_31["recommended_feed_kg"] == 0.0 and rec_31["status"] == "CRITICAL_STOP"

    now_dt = datetime.now(timezone.utc)
    s_do = Sensor(pond_id=3001, device_id="S-DO-3001", sensor_type="do", unit="mg/L", current_value=4.4, last_reading_at=now_dt, status="ONLINE")
    s_temp = Sensor(pond_id=3001, device_id="S-TMP-3001", sensor_type="temperature", unit="°C", current_value=28.5, last_reading_at=now_dt, status="ONLINE")
    db.add_all([s_do, s_temp])
    db.commit()

    gate_44 = ActuatorSafetyGate.evaluate_actuator_action(
        db=db, pond_id=3001, equipment_type="FEEDER", equipment_code="FDR-3001", action="DISPENSE", reference_now=now_dt
    )
    assert gate_44.is_authorized is False and gate_44.decision_status == "REJECTED_HYPOXIA_LOCKOUT"

    s_do.current_value = 4.6
    db.commit()
    gate_46 = ActuatorSafetyGate.evaluate_actuator_action(
        db=db, pond_id=3001, equipment_type="FEEDER", equipment_code="FDR-3001", action="DISPENSE", reference_now=now_dt
    )
    assert gate_46.is_authorized is True

    # Log sanitization masks secrets, connection credentials, and absolute file paths
    dirty = "Authorization: Bearer super_secret_jwt_12345 postgresql://user:pass@db/aq /Users/jeeshan/secret/app.py"
    cleaned = sanitize_for_log(dirty)
    assert "super_secret_jwt_12345" not in cleaned
    assert "user:pass" not in cleaned
    assert "/Users/jeeshan" not in cleaned
    assert "[REDACTED_TOKEN]" in cleaned and "[INTERNAL_PATH]" in cleaned
    db.close()


def test_audit_migration_upgrade_and_reversible_downgrade_preserves_4d36_data(tmp_path):
    """
    Verifies additive Phase 4D.4 schema upgrade and reversible table drop preserve
    pre-existing Phase 4D.3.6 tables and rows cleanly on an isolated SQLite DB.
    """
    mig_db = tmp_path / "mig_test.db"
    eng = create_engine(f"sqlite:///{mig_db}", connect_args={"check_same_thread": False})
    SessionMig = sessionmaker(bind=eng)

    phase4d4_table_names = [
        "dataset_versions",
        "dataset_quality_reports",
        "verified_feedback",
        "active_learning_candidates",
        "training_jobs",
        "training_trials",
        "model_evaluations",
        "model_artifacts",
        "model_approvals",
        "model_promotions",
    ]
    pre_tables = [t for t in Base.metadata.sorted_tables if t.name not in phase4d4_table_names]
    Base.metadata.create_all(bind=eng, tables=pre_tables)

    # Seed pre-existing Phase 4D.3.6 data
    db = SessionMig()
    db.add(Farm(id=1, name="Legacy Farm", location="AP", total_area_ha=5.0))
    db.add(
        PredictionRecord(
            prediction_id="PRED-LEGACY-1",
            farm_id=1,
            domain="WATER_QUALITY",
            prediction_type="DO",
            model_id="AQUAINTEL-PHYS-WQ-V2.0",
            model_version="2.0.0",
            training_dataset_version="HIST",
            feature_schema_version="2.0.0",
            prediction_timestamp=datetime.now(timezone.utc),
            predicted_value={"do": 5.6},
            is_simulated=False,
        )
    )
    db.commit()
    db.close()

    # Upgrade to Phase 4D.4
    Base.metadata.create_all(bind=eng)
    insp = inspect(eng)
    for tname in phase4d4_table_names:
        assert insp.has_table(tname), f"Missing Phase 4D.4 table {tname}"

    # Verify downgrade (drop 4D.4 tables only) preserves pre-existing Phase 4D.3.6 rows intact
    drop_tables = [Base.metadata.tables[t] for t in reversed(phase4d4_table_names)]
    Base.metadata.drop_all(bind=eng, tables=drop_tables)
    insp2 = inspect(eng)
    for tname in phase4d4_table_names:
        assert not insp2.has_table(tname)

    with sqlite3.connect(str(mig_db)) as sconn:
        farm_cnt = sconn.execute("SELECT COUNT(*) FROM farms").fetchone()[0]
        pred_cnt = sconn.execute("SELECT COUNT(*) FROM prediction_records WHERE prediction_id='PRED-LEGACY-1'").fetchone()[0]
        assert farm_cnt == 1 and pred_cnt == 1
    eng.dispose()
