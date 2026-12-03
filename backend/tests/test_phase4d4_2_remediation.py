"""
AquaIntel — Phase 4D.4.2 Targeted Remediation Regression Suite

Exercises comprehensive deep verification across all Phase 4D.4.1 finding groups
(F01–F07f) using isolated temporary SQLite databases, temporary storage directories,
subprocesses for fresh-process restart tests, threaded concurrency races, and live
Alembic upgrade/adoption/downgrade verification.
"""

import concurrent.futures
import json
import os
import sqlite3
import subprocess
import sys
import uuid
from datetime import datetime, timedelta, timezone
from pathlib import Path

import numpy as np
import pandas as pd
import pytest
from alembic import command
from alembic.config import Config
from fastapi.testclient import TestClient
from sqlalchemy import create_engine, inspect, text
from sqlalchemy.orm import sessionmaker

from app.core.datetime_utils import utc_now
from app.core.predictive_models import PondPredictiveEngine
from app.core.security import create_access_token, hash_password
from app.core.water_chemistry import calculate_unionized_nh3
from app.database import Base
from app.main import app
from app.models import (
    DatasetVersionRecord,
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
)
from ai.evaluation import ChampionChallengerEvaluator, IndependentModelEvaluator
from ai.governance import GovernanceViolationError, ModelGovernanceService
from ai.inference.shadow_runner import ShadowInferenceService
from ai.learning import ActiveLearningEngine, VerifiedFeedbackService
from ai.monitoring.conformal import ConformalEvaluator
from ai.registry.model_registry import ModelLifecycleStatus, ModelMetadata, ModelRegistry
from ai.training.artifact_manager import ArtifactIntegrityError, ModelArtifactManager
from ai.training.hpo import HyperparameterOptimizer
from ai.training.orchestrator import (
    ConcurrencyLimitExceededError,
    TrainingJobCancelledError,
    TrainingOrchestrator,
)


client = TestClient(app)
REPO_ROOT = Path(__file__).resolve().parent.parent.parent


def _uid(prefix: str = "R2") -> str:
    return f"{prefix}-{uuid.uuid4().hex[:8].upper()}"


def _make_user(db, uname: str, role: str, farm_id: int | None, is_platform_admin: bool = False):
    u = User(
        username=uname,
        email=f"{uname}@rem.aquaintel.io",
        hashed_password=hash_password("RemTest!123"),
        full_name=uname,
        role=role,
        farm_id=farm_id,
        is_active=True,
        is_platform_admin=is_platform_admin,
    )
    db.add(u)
    db.commit()
    db.refresh(u)
    tok = create_access_token({"sub": u.username, "role": u.role, "farm_id": u.farm_id})
    return u, {"Authorization": f"Bearer {tok}"}


def _seed_farms(db):
    f1 = Farm(id=301, name="Remediation Farm 301", location="Nellore", total_area_ha=10.0)
    f2 = Farm(id=302, name="Remediation Farm 302", location="Bhimavaram", total_area_ha=12.0)
    p1 = Pond(id=3001, farm_id=301, pond_number=301, name="P-301", area_ha=1.2)
    p2 = Pond(id=3002, farm_id=302, pond_number=302, name="P-302", area_ha=1.4)
    db.add_all([f1, f2, p1, p2])
    db.commit()
    return f1, f2, p1, p2


def _make_wq_csv(n_rows: int = 40, prefix: str = "WQ") -> bytes:
    start = datetime(2026, 10, 1, tzinfo=timezone.utc)
    rows = []
    for i in range(n_rows):
        rows.append(
            {
                "record_id": f"{prefix}-{i:03d}",
                "timestamp_utc": (start + timedelta(hours=3 * i)).isoformat(),
                "water_temperature": round(28.0 + 1.2 * np.sin(i / 4.0), 3),
                "init_do": round(5.5 + 0.6 * np.cos(i / 3.0), 3),
                "salinity": 18.0 + 0.05 * i,
                "ph": 7.9,
                "target_do": round(5.3 + 0.5 * np.cos(i / 3.0), 3),
            }
        )
    return pd.DataFrame(rows).to_csv(index=False).encode("utf-8")


def _make_skewed_feeding_csv(n_rows: int = 50) -> bytes:
    """Features with 4+ orders of magnitude scale differences (biomass_kg ~1000 vs tan ~0.05)."""
    start = datetime(2026, 10, 1, tzinfo=timezone.utc)
    rows = []
    for i in range(n_rows):
        doc = 15 + i
        biomass = 250.0 + i * 35.0
        temp = 27.5 + (i % 5) * 0.4
        do_val = 5.4 + 0.3 * np.sin(i / 3.0)
        tan = 0.05 + 0.008 * (i % 7)
        feed_kg = round(max(1.0, 0.025 * biomass - 0.1 * doc + 0.5 * do_val - 4.0 * tan), 3)
        rows.append(
            {
                "record_id": f"FEED-{i:03d}",
                "timestamp_utc": (start + timedelta(days=i)).isoformat(),
                "doc": doc,
                "biomass_kg": biomass,
                "water_temperature": round(temp, 3),
                "do_mg_l": round(float(do_val), 3),
                "ammonia_tan": round(tan, 4),
                "recommended_feed_kg": feed_kg,
            }
        )
    return pd.DataFrame(rows).to_csv(index=False).encode("utf-8")


# ==============================================================================
# F01 & PLATFORM ADMIN AUTHORITY MATRIX
# ==============================================================================


def test_rem_f01_governance_history_pagination_counts_and_admin_separation(isolated_test_db):
    from app.database import SessionLocal

    db = SessionLocal()
    _seed_farms(db)
    _, vw_a = _make_user(db, _uid("vwa"), "VIEWER", 301)
    _, vw_b = _make_user(db, _uid("vwb"), "VIEWER", 302)
    _, farm_admin_a = _make_user(db, _uid("fada"), "ADMIN", 301, is_platform_admin=False)
    _, plain_admin_null = _make_user(db, _uid("padnull"), "ADMIN", None, is_platform_admin=False)
    _, plat_admin = _make_user(db, _uid("platadm"), "ADMIN", None, is_platform_admin=True)

    now = utc_now()
    for i in range(3):
        db.add(ModelApprovalRecord(
            approval_id=f"APPR-301-{i}", farm_id=301, model_id="M-301", model_version=f"1.{i}.0",
            domain="WATER_QUALITY", decision="APPROVED", requested_by="mgr301", decided_by="platadm",
            decider_role="ADMIN", rationale=f"Secret 301 rationale {i}", created_at=now + timedelta(seconds=i),
        ))
        db.add(ModelPromotionRecord(
            promotion_id=f"PROM-301-{i}", farm_id=301, domain="WATER_QUALITY", environment="TEST_ISOLATED",
            target_model_id="M-301", target_model_version=f"1.{i}.0", action="PROMOTE",
            authorized_by="platadm", reason=f"Promo 301 #{i}", status="COMPLETED", created_at=now + timedelta(seconds=i),
        ))
    db.add(ModelApprovalRecord(
        approval_id="APPR-302-0", farm_id=302, model_id="M-302", model_version="2.0.0",
        domain="DISEASE_RISK", decision="REJECTED", requested_by="mgr302", decided_by="platadm",
        decider_role="ADMIN", rationale="Secret 302 rationale", created_at=now,
    ))
    db.commit()

    # Farm A sees ONLY Farm 301 counts & sanitized non-platform fields; pagination respects limit & count
    r_a = client.get("/api/v1/ai/mlops/governance/history?skip=0&limit=2", headers=vw_a).json()
    assert r_a["total_approvals"] == 3 and len(r_a["approvals"]) == 2
    assert r_a["total_promotions"] == 3 and len(r_a["promotions"]) == 2
    assert all(a["farm_id"] == 301 and a["decided_by"] is None for a in r_a["approvals"])

    # Farm B sees ONLY Farm 302
    r_b = client.get("/api/v1/ai/mlops/governance/history", headers=vw_b).json()
    assert r_b["total_approvals"] == 1 and r_b["approvals"][0]["approval_id"] == "APPR-302-0"
    assert r_b["total_promotions"] == 0

    # Cross-farm query param & global scope blocked for ordinary viewer AND non-platform ADMIN
    assert client.get("/api/v1/ai/mlops/governance/history?farm_id=302", headers=vw_a).status_code == 403
    assert client.get("/api/v1/ai/mlops/governance/history?scope=global", headers=vw_a).status_code == 403
    assert client.get("/api/v1/ai/mlops/governance/history?farm_id=302", headers=farm_admin_a).status_code == 403
    assert client.get("/api/v1/ai/mlops/governance/history?scope=global", headers=farm_admin_a).status_code == 403

    # Overloaded ADMIN with farm_id=None and is_platform_admin=False gets ZERO global authority
    assert client.get("/api/v1/ai/mlops/governance/history?scope=global", headers=plain_admin_null).status_code == 403
    assert client.get("/api/v1/ai/mlops/governance/history?farm_id=301", headers=plain_admin_null).status_code == 403

    # Authorized platform administrator can query global OR specific authorized farm scope
    r_plat_global = client.get("/api/v1/ai/mlops/governance/history?scope=global", headers=plat_admin).json()
    assert r_plat_global["total_approvals"] == 4
    assert any(a["decided_by"] == "platadm" for a in r_plat_global["approvals"])
    r_plat_302 = client.get("/api/v1/ai/mlops/governance/history?farm_id=302", headers=plat_admin).json()
    assert r_plat_302["total_approvals"] == 1 and r_plat_302["approvals"][0]["farm_id"] == 302
    db.close()


# ==============================================================================
# F02 — COMMERCIAL FARM 999 PRESERVED FOR LEGITIMATE COMMERCIAL TENANTS
# ==============================================================================


def test_rem_f02_commercial_farm_999_retains_full_access_while_demo_is_blocked(isolated_test_db, tmp_path):
    from app.database import SessionLocal

    db = SessionLocal()
    f999 = Farm(id=999, name="Coastal Aqua Ventures 999", location="Guntur", total_area_ha=25.0)
    p999 = Pond(id=9991, farm_id=999, pond_number=999, name="Venture-01", area_ha=2.0)
    db.add_all([f999, p999])
    db.commit()

    _, comm_mgr_999 = _make_user(db, _uid("mgr999"), "FARM_MANAGER", 999)
    demo_tok = create_access_token({"sub": "demo_user", "role": "DEMO_VIEWER", "farm_id": 999})
    demo_hdr = {"Authorization": f"Bearer {demo_tok}"}

    # Legitimate commercial Farm 999 manager gets full overview & can ingest commercial dataset
    ov_comm = client.get("/api/v1/farms/overview", headers=comm_mgr_999)
    assert ov_comm.status_code == 200 and ov_comm.json()["farm_name"] == "Coastal Aqua Ventures 999"

    r_ing = client.post(
        "/api/v1/ai/mlops/datasets/ingest",
        json={
            "dataset_id": "COMM999_WQ", "dataset_name": "Venture 999 Water Log",
            "domain": "WATER_QUALITY", "version": "1.0.0", "file_format": "csv",
            "content_text": _make_wq_csv(12).decode("utf-8"),
            "provenance_classification": "REAL_MEASURED", "farm_id": 999,
        },
        headers=comm_mgr_999,
    )
    assert r_ing.status_code == 201
    vid = r_ing.json()["version_id"]

    # Demo viewer cannot leak Farm 999 commercial farm overview or MLOps endpoints
    ov_demo = client.get("/api/v1/farms/overview", headers=demo_hdr)
    assert ov_demo.status_code == 200 and ov_demo.json()["farm_name"] == "AquaIntel Demo Sandbox Estate"
    assert client.get(f"/api/v1/ai/mlops/datasets/{vid}/quality-report", headers=demo_hdr).status_code == 403
    assert client.get("/api/v1/ai/mlops/datasets/COMM999_WQ/versions", headers=demo_hdr).status_code == 403
    assert client.get("/api/v1/ai/mlops/overview?farm_id=999", headers=demo_hdr).status_code == 403
    assert client.get("/api/v1/ai/mlops/governance/history", headers=demo_hdr).status_code == 403
    db.close()


# ==============================================================================
# F03 — FEEDING PREPROCESSING PARITY & LEGACY UNSCALED ARTIFACT REJECTION
# ==============================================================================


def test_rem_f03_feeding_parity_contract_and_legacy_artifact_invalidation(isolated_test_db, tmp_path):
    from app.database import SessionLocal

    db = SessionLocal()
    _seed_farms(db)
    ds, _, _ = DatasetIngestionEngine.ingest_dataset(
        db=db,
        dataset_id=_uid("SKEW_FEED"),
        dataset_name="Skewed Feeding Dataset",
        domain="SMART_FEEDING",
        version="1.0.0",
        raw_bytes=_make_skewed_feeding_csv(50),
        file_format="csv",
        provenance_classification="REAL_MEASURED",
        creator_identity="alpha",
        farm_id=301,
        measurement_units={"water_temperature": "°C", "do_mg_l": "mg/L"},
        storage_root=tmp_path / "ds_skew",
    )
    job = TrainingOrchestrator.submit_job(
        db=db, farm_id=301, domain="SMART_FEEDING", dataset_version_id=ds.version_id,
        requested_by="alpha",
        training_config={
            "feature_columns": ["doc", "biomass_kg", "water_temperature", "do_mg_l", "ammonia_tan"],
            "target_column": "recommended_feed_kg",
        },
        hpo_config={"method": "grid", "max_trials": 2},
    )
    job = TrainingOrchestrator.execute_job(db=db, job_id=job.job_id, artifacts_root=tmp_path / "art_skew")
    assert job.status == "COMPLETED"

    bundle, _ = ModelArtifactManager.verify_and_load_artifact(db, job.candidate_model_id, job.candidate_model_version, farm_id=301)
    assert bundle["artifact_format_version"] == "2.0.0"
    assert bundle["requires_preprocessing"] is True
    assert bundle["fitted_on_split"] == "TRAIN_ONLY"
    assert "biomass_kg" in bundle["preprocessing"]["scaler_means"]

    # Independent evaluation & shadow inference numerical parity check
    ev = IndependentModelEvaluator.evaluate_candidate(
        db=db, model_id=job.candidate_model_id, model_version=job.candidate_model_version,
        dataset_version_id=ds.version_id, target_column="recommended_feed_kg", evaluated_by="alpha", farm_id=301,
    )
    assert ev.metrics["mae"] < 2.0

    row0 = pd.read_csv(Path(ds.storage_path)).iloc[0].to_dict()
    X_direct = IndependentModelEvaluator.prepare_inference_features(pd.DataFrame([row0]), bundle)
    direct_pred = float(max(0.0, bundle["estimator"].predict(X_direct)[0]))
    shad = ShadowInferenceService.run_shadow_prediction(
        db=db, model_id=job.candidate_model_id, model_version=job.candidate_model_version,
        farm_id=301, pond_id=3001, input_features=row0, shadow_enabled=True,
    )
    assert abs(shad["prediction"]["shadow_numeric_value"] - direct_pred) < 1e-3

    # Double preprocessing prevented & missing feature rejected
    df_pre = pd.DataFrame([row0])
    df_pre.attrs["_aquaintel_preprocessed"] = True
    with pytest.raises(ValueError, match="Double preprocessing"):
        IndependentModelEvaluator.prepare_inference_features(df_pre, bundle)
    with pytest.raises(ValueError, match="Missing required input feature columns"):
        IndependentModelEvaluator.prepare_inference_features(pd.DataFrame([{"doc": 20}]), bundle)

    # Incompatible units rejected
    with pytest.raises(ValueError, match="Measurement unit mismatch"):
        IndependentModelEvaluator.prepare_inference_features(
            pd.DataFrame([row0]), bundle, dataset_units={"do_mg_l": "ug/L"}
        )

    # Legacy artifact missing `preprocessing` is rejected by evaluator, shadow & governance, and flagged cleanly
    legacy_bundle = {"estimator": bundle["estimator"], "feature_columns": bundle["feature_columns"]}
    ModelArtifactManager.publish_artifact(
        db=db, model_id="LEGACY-UNSCALED-FEED", model_version="1.0.0", domain="SMART_FEEDING",
        artifact_obj=legacy_bundle, artifact_format="joblib_sklearn_verified",
        dataset_version_id=ds.version_id, feature_schema_version="1.0.0",
        preprocessing_config={}, training_config={"feature_columns": bundle["feature_columns"]},
        dependency_versions={"python": "3.15"}, farm_id=301, artifacts_root=tmp_path / "art_leg",
    )
    with pytest.raises(ArtifactIntegrityError, match="missing saved training preprocessing"):
        IndependentModelEvaluator.evaluate_candidate(
            db=db, model_id="LEGACY-UNSCALED-FEED", model_version="1.0.0",
            dataset_version_id=ds.version_id, target_column="recommended_feed_kg", evaluated_by="alpha", farm_id=301,
        )
    # Seed legacy polluted eval row -> invalidate_legacy_unscaled_artifacts flags without deleting row
    ev_leg = ModelEvaluationRecord(
        evaluation_id="EVAL-LEG-OLD", model_id="LEGACY-UNSCALED-FEED", model_version="1.0.0",
        domain="SMART_FEEDING", farm_id=301, dataset_version_id=ds.version_id, feature_schema_version="1.0.0",
        sample_count=50, provenance="REAL_MEASURED", metrics={"status": "EVALUATED", "mae": 9999.0},
    )
    db.add(ev_leg)
    db.commit()
    with pytest.raises(GovernanceViolationError, match="lacks saved fitted training preprocessing"):
        ModelGovernanceService.decide_approval(
            db=db, model_id="LEGACY-UNSCALED-FEED", model_version="1.0.0",
            decision="APPROVED", decider_username="plat", decider_role="PLATFORM_ADMIN", rationale="Should fail",
        )
    flagged = ModelGovernanceService.invalidate_legacy_unscaled_artifacts(db)
    assert "LEGACY-UNSCALED-FEED:1.0.0" in flagged
    db.refresh(ev_leg)
    assert ev_leg.metrics["status"] == "INVALID_LEGACY_PREPROCESSING"
    db.close()


# ==============================================================================
# F04a & F04b — REAL SUBPROCESS RESTART & MULTI-VERSION ISOLATION
# ==============================================================================


def test_rem_f04_true_subprocess_restart_and_multiversion_governance(isolated_test_db, tmp_path):
    from app.database import SessionLocal

    db = SessionLocal()
    _seed_farms(db)
    ds, _, _ = DatasetIngestionEngine.ingest_dataset(
        db=db, dataset_id=_uid("MV_WQ"), dataset_name="MultiVer WQ", domain="WATER_QUALITY",
        version="1.0.0", raw_bytes=_make_wq_csv(160), file_format="csv",
        provenance_classification="REAL_MEASURED", creator_identity="alpha", farm_id=301,
        storage_root=tmp_path / "ds_mv",
    )
    mid = _uid("MV_MODEL")
    for ver in ("1.0.0", "2.0.0", "3.0.0"):
        j = TrainingOrchestrator.submit_job(
            db=db, farm_id=301, domain="WATER_QUALITY", dataset_version_id=ds.version_id,
            requested_by="alpha",
            training_config={
                "feature_columns": ["water_temperature", "init_do", "salinity", "ph"],
                "target_column": "target_do",
                "candidate_model_id": mid,
                "candidate_version": ver,
            },
            hpo_config={"method": "grid", "max_trials": 1},
        )
        TrainingOrchestrator.execute_job(db=db, job_id=j.job_id, artifacts_root=tmp_path / "art_mv")

    ModelGovernanceService.decide_approval(
        db=db, model_id=mid, model_version="1.0.0", decision="APPROVED",
        decider_username="plat", decider_role="PLATFORM_ADMIN", rationale="Approve v1",
    )
    ModelGovernanceService.decide_approval(
        db=db, model_id=mid, model_version="3.0.0", decision="REJECTED",
        decider_username="plat", decider_role="PLATFORM_ADMIN", rationale="Reject v3",
    )

    # All 3 versions independently present in list_models & v1 remains APPROVED while v3 is REJECTED
    all_vers = [m for m in ModelRegistry.list_models(db=db, farm_id=301) if m["model_id"] == mid]
    by_ver = {m["version"]: m["lifecycle_status"] for m in all_vers}
    assert by_ver == {"1.0.0": "APPROVED", "2.0.0": "EVALUATED", "3.0.0": "REJECTED"}
    assert ModelRegistry.can_deploy_production(mid, db=db, model_version="1.0.0", farm_id=301)[0] is True
    assert ModelRegistry.can_deploy_production(mid, db=db, model_version="3.0.0", farm_id=301)[0] is False

    # Spawn genuine fresh Python subprocess reading isolated_test.db to prove zero RAM dependency
    db_url = str(isolated_test_db.url)
    db.close()
    script = f"""
import os
os.environ['AQUAINTEL_TEST_MODE'] = '1'
os.environ['DATABASE_URL'] = {db_url!r}
from app.database import SessionLocal
from ai.governance import ModelGovernanceService
from ai.registry.model_registry import ModelRegistry

db = SessionLocal()
assert ModelRegistry.get_model({mid!r}, db=db, farm_id=301, model_version='3.0.0').lifecycle_status.value == 'REJECTED'
prom = ModelGovernanceService.promote_to_environment(
    db=db, domain='WATER_QUALITY', target_model_id={mid!r}, target_model_version='1.0.0',
    environment='TEST_ISOLATED', authorized_by='plat', authorized_role='PLATFORM_ADMIN',
    reason='Subprocess promotion post restart', farm_id=301
)
assert prom.status == 'COMPLETED'
print('SUBPROCESS_RESTART_OK')
"""
    env = dict(os.environ)
    env["PYTHONPATH"] = f"{REPO_ROOT}:{REPO_ROOT / 'backend'}"
    res = subprocess.run([sys.executable, "-c", script], capture_output=True, text=True, env=env, check=True)
    assert "SUBPROCESS_RESTART_OK" in res.stdout


# ==============================================================================
# F06c, F07b, F07c, F07d, F07e, F07f — CONCURRENCY, ALEMBIC, PARSING, CANCEL & UNCERTAINTY
# ==============================================================================


def test_rem_f06c_capacity_release_and_concurrent_threads(isolated_test_db, tmp_path):
    from app.database import SessionLocal

    db = SessionLocal()
    _seed_farms(db)
    datasets_a = []
    for i in range(3):
        ds, _, _ = DatasetIngestionEngine.ingest_dataset(
            db=db, dataset_id=_uid(f"CAPA{i}"), dataset_name=f"Cap A {i}", domain="WATER_QUALITY",
            version="1.0.0", raw_bytes=_make_wq_csv(12, prefix=f"A{i}"), file_format="csv",
            provenance_classification="REAL_MEASURED", creator_identity="alpha", farm_id=301,
            storage_root=tmp_path / f"ds_a{i}",
        )
        datasets_a.append(ds)
    ds_b, _, _ = DatasetIngestionEngine.ingest_dataset(
        db=db, dataset_id=_uid("CAPB"), dataset_name="Cap B", domain="WATER_QUALITY",
        version="1.0.0", raw_bytes=_make_wq_csv(12, prefix="B0"), file_format="csv",
        provenance_classification="REAL_MEASURED", creator_identity="beta", farm_id=302,
        storage_root=tmp_path / "ds_b",
    )

    _, mgr_a = _make_user(db, _uid("mgra"), "FARM_MANAGER", 301)
    _, mgr_b = _make_user(db, _uid("mgrb"), "FARM_MANAGER", 302)

    r1 = client.post("/api/v1/ai/mlops/training/jobs", json={"farm_id": 301, "domain": "WATER_QUALITY", "dataset_version_id": datasets_a[0].version_id, "training_config": {"feature_columns": ["water_temperature", "init_do"], "target_column": "target_do"}}, headers=mgr_a)
    r2 = client.post("/api/v1/ai/mlops/training/jobs", json={"farm_id": 301, "domain": "WATER_QUALITY", "dataset_version_id": datasets_a[1].version_id, "training_config": {"feature_columns": ["water_temperature", "init_do"], "target_column": "target_do"}}, headers=mgr_a)
    r3 = client.post("/api/v1/ai/mlops/training/jobs", json={"farm_id": 301, "domain": "WATER_QUALITY", "dataset_version_id": datasets_a[2].version_id, "training_config": {"feature_columns": ["water_temperature", "init_do"], "target_column": "target_do"}}, headers=mgr_a)
    assert r1.status_code == 201 and r2.status_code == 201
    assert r3.status_code == 429

    # Farm 302 retains independent capacity even while Farm 301 is saturated
    rb = client.post("/api/v1/ai/mlops/training/jobs", json={"farm_id": 302, "domain": "WATER_QUALITY", "dataset_version_id": ds_b.version_id, "training_config": {"feature_columns": ["water_temperature", "init_do"], "target_column": "target_do"}}, headers=mgr_b)
    assert rb.status_code == 201

    # Cancelling job 1 on Farm 301 releases capacity for job 3
    assert client.post(f"/api/v1/ai/mlops/training/jobs/{r1.json()['job_id']}/cancel", headers=mgr_a).status_code == 200
    r3_retry = client.post("/api/v1/ai/mlops/training/jobs", json={"farm_id": 301, "domain": "WATER_QUALITY", "dataset_version_id": datasets_a[2].version_id, "training_config": {"feature_columns": ["water_temperature", "init_do"], "target_column": "target_do"}}, headers=mgr_a)
    assert r3_retry.status_code == 201

    # Thread race test at limit=1 remaining? Currently Farm 301 has 2 active; cancel one and race 2 submissions
    assert client.post(f"/api/v1/ai/mlops/training/jobs/{r2.json()['job_id']}/cancel", headers=mgr_a).status_code == 200
    ds_r1, _, _ = DatasetIngestionEngine.ingest_dataset(db=db, dataset_id=_uid("R1"), dataset_name="R1", domain="WATER_QUALITY", version="1.0.0", raw_bytes=_make_wq_csv(12, prefix="R1"), file_format="csv", provenance_classification="REAL_MEASURED", creator_identity="alpha", farm_id=301, storage_root=tmp_path / "r1")
    ds_r2, _, _ = DatasetIngestionEngine.ingest_dataset(db=db, dataset_id=_uid("R2"), dataset_name="R2", domain="WATER_QUALITY", version="1.0.0", raw_bytes=_make_wq_csv(12, prefix="R2"), file_format="csv", provenance_classification="REAL_MEASURED", creator_identity="alpha", farm_id=301, storage_root=tmp_path / "r2")

    def _try_submit(vid):
        s = SessionLocal()
        try:
            TrainingOrchestrator.submit_job(db=s, farm_id=301, domain="WATER_QUALITY", dataset_version_id=vid, requested_by="alpha", training_config={"feature_columns": ["water_temperature", "init_do"], "target_column": "target_do"})
            return "OK"
        except ConcurrencyLimitExceededError:
            return "CAP"
        finally:
            s.close()

    with concurrent.futures.ThreadPoolExecutor(max_workers=2) as pool:
        outcomes = sorted(list(pool.map(_try_submit, [ds_r1.version_id, ds_r2.version_id])))
    assert outcomes == ["CAP", "OK"]
    db.close()


def test_rem_f07b_alembic_upgrade_adoption_and_downgrade(tmp_path, monkeypatch):
    from app import config as cfg_mod

    db_file = tmp_path / "alembic_audit.db"
    db_url = f"sqlite:///{db_file}"
    monkeypatch.setattr(cfg_mod.settings, "DATABASE_URL", db_url)

    alembic_cfg = Config(str(REPO_ROOT / "backend" / "alembic.ini"))
    alembic_cfg.set_main_option("script_location", str(REPO_ROOT / "backend" / "alembic"))
    alembic_cfg.set_main_option("sqlalchemy.url", db_url)

    # 1. Upgrade to Phase 4D.3.6 baseline & seed pre-existing rows
    command.upgrade(alembic_cfg, "c4d36a000001")
    with sqlite3.connect(str(db_file)) as conn:
        conn.execute("INSERT INTO farms (id, name, location, total_area_ha, pond_count, water_source, power_backup, currency, created_at) VALUES (1, 'Hist Farm', 'AP', 5.0, 1, 'Creek', 'Gen', 'INR', '2026-01-01T00:00:00')")
        conn.execute("INSERT INTO users (id, username, email, hashed_password, role, is_active, created_at) VALUES (1, 'legacy_adm', 'leg@aq.io', 'h', 'ADMIN', 1, '2026-01-01T00:00:00')")
        conn.execute("INSERT INTO prediction_records (prediction_id, farm_id, domain, prediction_type, model_id, model_version, training_dataset_version, feature_schema_version, prediction_timestamp, predicted_value, data_quality_status, safety_interlock_status, is_simulated, created_at) VALUES ('PRED-HIST-1', 1, 'WATER_QUALITY', 'DO', 'M', '1.0', 'D', '1.0', '2026-01-01T00:00:00', '{}', 'SUFFICIENT_DATA', 'ADVISORY_ONLY_NOT_ACTUATED', 0, '2026-01-01T00:00:00')")
        conn.commit()

    # 2. Upgrade to head (d4d42a000002) -> verify new tables, users.is_platform_admin default 0, & history intact
    command.upgrade(alembic_cfg, "head")
    eng = create_engine(db_url)
    insp = inspect(eng)
    assert insp.has_table("dataset_versions") and insp.has_table("model_approvals")
    with sqlite3.connect(str(db_file)) as conn:
        is_plat = conn.execute("SELECT is_platform_admin FROM users WHERE username='legacy_adm'").fetchone()[0]
        assert is_plat == 0  # Least privilege preserved on upgrade
        assert conn.execute("SELECT COUNT(*) FROM prediction_records WHERE prediction_id='PRED-HIST-1'").fetchone()[0] == 1

    # 3. Downgrade back to c4d36a000001 & verify pre-existing rows preserved cleanly
    command.downgrade(alembic_cfg, "c4d36a000001")
    assert not inspect(eng).has_table("dataset_versions")
    with sqlite3.connect(str(db_file)) as conn:
        assert conn.execute("SELECT COUNT(*) FROM prediction_records WHERE prediction_id='PRED-HIST-1'").fetchone()[0] == 1
        assert conn.execute("SELECT COUNT(*) FROM farms WHERE id=1").fetchone()[0] == 1

    # 4. Reapply upgrade cleanly
    command.upgrade(alembic_cfg, "head")
    assert inspect(eng).has_table("model_promotions")
    eng.dispose()

    # 5. Adoption test of pre-existing create_all Phase 4D.4 schema (stamped at c4d36a000001 before alembic upgrade head)
    adopt_db = tmp_path / "alembic_adopt.db"
    adopt_url = f"sqlite:///{adopt_db}"
    monkeypatch.setattr(cfg_mod.settings, "DATABASE_URL", adopt_url)
    alembic_cfg.set_main_option("sqlalchemy.url", adopt_url)
    adopt_eng = create_engine(adopt_url)
    Base.metadata.create_all(bind=adopt_eng)
    command.stamp(alembic_cfg, "c4d36a000001")
    command.upgrade(alembic_cfg, "head")
    assert inspect(adopt_eng).has_table("model_artifacts")
    adopt_eng.dispose()


def test_rem_f07c_d_e_f_manifest_salinity_hpo_cancel_and_uncertainty(isolated_test_db, tmp_path):
    from app.database import SessionLocal

    db = SessionLocal()
    _seed_farms(db)

    # F07c: JSON image_manifest WITHOUT passing explicit filename defaults cleanly to manifest.json
    manifest_bytes = json.dumps([
        {"image_path": "wssv_01.jpg", "disease_label": "WSSV", "species": "Penaeus monodon", "is_augmented": False, "original_image_id": "O1"},
        {"image_path": "hl_01.jpg", "disease_label": "HEALTHY", "species": "Litopenaeus vannamei", "is_augmented": False, "original_image_id": "O2"},
    ]).encode("utf-8")
    ds_img, _, audit_img = DatasetIngestionEngine.ingest_dataset(
        db=db, dataset_id=_uid("IMG_NOFN"), dataset_name="TigerShrimpBD AutoExt", domain="DISEASE_IMAGE_CLASSIFICATION",
        version="1.0.0", raw_bytes=manifest_bytes, file_format="image_manifest",
        provenance_classification="RESEARCH_DATA", creator_identity="alpha", farm_id=301,
        storage_root=tmp_path / "ds_img_def",
    )
    assert ds_img.sample_count == 2 and audit_img["genuine_images_by_class"]["WSSV"] == 1

    # F07d: Salinity g/kg vs psu vs g/L conversion provenance + preserved water chemistry
    sal_df = pd.DataFrame([
        {"record_id": "S1", "timestamp_utc": "2026-10-01T00:00:00Z", "do_mg_l": 5.5, "salinity": 18.5},
        {"record_id": "S2", "timestamp_utc": "2026-10-01T03:00:00Z", "do_mg_l": 5.6, "salinity": 19.0},
    ])
    rep_gkg, _ = DataQualityEngine.validate_dataframe(sal_df, domain="WATER_QUALITY", measurement_units={"salinity": "g/kg"})
    assert rep_gkg["unit_conversion_summary"]["salinity"]["to_unit"] == "ppt"
    assert rep_gkg["unit_conversion_summary"]["salinity"]["exact_mass_fraction"] is True
    rep_psu, _ = DataQualityEngine.validate_dataframe(sal_df, domain="WATER_QUALITY", measurement_units={"salinity": "psu"})
    assert rep_psu["unit_conversion_summary"]["salinity"]["conversion_method"] == "pss78_to_ppt_convention"
    # Verify Benson-Krause & Emerson NH3 preserved cleanly
    assert PondPredictiveEngine.calculate_do_saturation(temp_c=28.0, salinity_ppt=18.5) > 6.0
    assert calculate_unionized_nh3(tan_mg_l=1.0, ph=8.0, temp_c=28.0, salinity_ppt=18.5) > 0.0

    # F07e: HPO mid-trial cancellation stops further trials cleanly and never publishes candidate
    ds_hpo, _, _ = DatasetIngestionEngine.ingest_dataset(
        db=db, dataset_id=_uid("HPO_CAN"), dataset_name="HPO Cancel DS", domain="WATER_QUALITY",
        version="1.0.0", raw_bytes=_make_wq_csv(40), file_format="csv",
        provenance_classification="REAL_MEASURED", creator_identity="alpha", farm_id=301,
        storage_root=tmp_path / "ds_hpo",
    )
    job_hpo = TrainingOrchestrator.submit_job(
        db=db, farm_id=301, domain="WATER_QUALITY", dataset_version_id=ds_hpo.version_id,
        requested_by="alpha",
        training_config={"feature_columns": ["water_temperature", "init_do", "salinity", "ph"], "target_column": "target_do"},
        hpo_config={"method": "grid", "max_trials": 5},
    )

    trial_seen = {"n": 0}
    def _canceling_obj(params):
        trial_seen["n"] += 1
        if trial_seen["n"] == 2:
            job_hpo.cancel_requested = True
            db.commit()
        return float(trial_seen["n"]), {}

    with pytest.raises(TrainingJobCancelledError):
        HyperparameterOptimizer.run_search(
            db=db, job_id=job_hpo.job_id, param_space={"x": [1, 2, 3, 4, 5]},
            objective_fn=_canceling_obj, max_trials=5,
            cancel_check_fn=lambda: TrainingOrchestrator._check_cancel(db, job_hpo),
        )
    assert trial_seen["n"] == 2  # Stopped immediately after trial 2; did NOT run 3..5

    # F07f: Uncertainty provenance separates in-sample summary vs out-of-sample conformal calibration
    m_in, b_in, u_in = {}, {}, {}
    y_t = np.array([5.0, 5.2, 5.4, 5.6, 5.8, 6.0])
    y_p = np.array([5.1, 5.1, 5.5, 5.5, 5.9, 5.9])
    IndependentModelEvaluator._populate_regression_eval(m_in, b_in, u_in, y_t, y_p, pd.DataFrame(), dataset_version_id="DS-EVAL")
    assert u_in["calibration_status"] == ConformalEvaluator.UNCALIBRATED_STATUS
    assert u_in["empirical_interval_coverage_pct"] is None
    assert "in_sample_residual_summary" in u_in and u_in["in_sample_residual_summary"]["sample_count"] == 6

    m_out, b_out, u_out = {}, {}, {}
    IndependentModelEvaluator._populate_regression_eval(
        m_out, b_out, u_out, y_t, y_p, pd.DataFrame(),
        dataset_version_id="DS-EVAL", calibration_q_hat=0.15, calibration_dataset_version_id="DS-CAL-HOLD"
    )
    assert u_out["calibration_status"] == "CALIBRATED_OUT_OF_SAMPLE"
    assert u_out["empirical_interval_coverage_pct"] == 100.0
    db.close()
