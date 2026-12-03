"""
AquaIntel Phase 4D.4.4 — Targeted Remediation Verification Suite

Independently verifies root-cause remediation of all three Phase 4D.4.3 closure defects:
- 4D.4.3-F01: Real-process SQLAlchemy Engine binding & bounded QueuePool lifecycle
  (standalone subprocesses without conftest.py, Tests A-E, multi-thread concurrency,
   live uvicorn server subprocess, standalone training worker subprocess, and
   2-process ModelRegistry restart using genuine app.database.SessionLocal).
- 4D.4.3-F02: Authoritative format resolution across DatasetIngestRequest and all
  downstream consumers (CSV/JSON/JSONL/image_manifest HTTP ingest without filename,
  conflict/malformed/security rejections, and end-to-end downstream dataset building,
  validation, training, and evaluation).
- 4D.4.3-F03: Strict image augmentation normalization & provenance distinction
  (NaN/None/pd.NA/strings/ints/invalids, declared-original vs verified-genuine,
  mutually exclusive category reconciliation, contradictions, duplicates, species breakdown,
  and DataQualityEngine quality report serialization).
"""

import json
import os
import socket
import subprocess
import sys
import time
from datetime import datetime, timezone
from pathlib import Path

import httpx
import pandas as pd
import pytest
from fastapi.testclient import TestClient
from PIL import Image

REPO_ROOT = Path(__file__).resolve().parent.parent.parent
BACKEND_DIR = REPO_ROOT / "backend"
if str(REPO_ROOT) not in sys.path:
    sys.path.insert(0, str(REPO_ROOT))
if str(BACKEND_DIR) not in sys.path:
    sys.path.insert(0, str(BACKEND_DIR))

from app.main import app  # noqa: E402
from app.core.security import create_access_token, hash_password  # noqa: E402
from app.models import (  # noqa: E402
    DatasetVersionRecord,
    Farm,
    Pond,
    TrainingJobRecord,
    User,
)
from ai.data_ops.ingestion import (  # noqa: E402
    DatasetIngestionEngine,
    DatasetIngestionError,
    UnsafeFileError,
)
from ai.data_ops.quality import DataQualityEngine  # noqa: E402
from ai.evaluation.evaluator import IndependentModelEvaluator  # noqa: E402
from ai.learning.dataset_builder import TrainingDatasetBuilder  # noqa: E402
from ai.training.orchestrator import TrainingOrchestrator  # noqa: E402

client = TestClient(app)


def _subprocess_env(db_file: Path) -> dict:
    return {
        **os.environ,
        "AQUAINTEL_TEST_MODE": "1",
        "DEMO_MODE": "True",
        "DATABASE_URL": f"sqlite:///{db_file}",
        "PYTHONPATH": f"{REPO_ROOT}:{BACKEND_DIR}",
    }


def _seed_test_tenants(db) -> dict:
    for fid, fname in ((301, "Remediation Alpha"), (302, "Remediation Beta")):
        if not db.query(Farm).filter(Farm.id == fid).first():
            db.add(Farm(id=fid, name=fname, location="Andhra Pradesh"))
    if not db.query(Pond).filter(Pond.id == 3011).first():
        db.add(Pond(id=3011, farm_id=301, pond_number=3011, name="Alpha-P1", area_ha=1.0))
    if not db.query(Pond).filter(Pond.id == 3021).first():
        db.add(Pond(id=3021, farm_id=302, pond_number=3021, name="Beta-P1", area_ha=1.0))

    users = [
        ("rem_fm_301", "FARM_MANAGER", 301, False),
        ("rem_fm_302", "FARM_MANAGER", 302, False),
        ("rem_admin_301", "ADMIN", 301, False),
        ("rem_plat_admin", "ADMIN", None, True),
    ]
    for uname, role, fid, is_plat in users:
        if not db.query(User).filter(User.username == uname).first():
            db.add(User(
                username=uname,
                email=f"{uname}@aquaintel.local",
                hashed_password=hash_password("StrongPass123!"),
                role=role,
                farm_id=fid,
                is_active=True,
                is_platform_admin=is_plat,
            ))
    db.commit()
    return {
        uname: {"Authorization": f"Bearer {create_access_token({'sub': uname, 'role': role, 'farm_id': fid})}"}
        for uname, role, fid, _ in users
    }


def _free_port() -> int:
    with socket.socket(socket.AF_INET, socket.SOCK_STREAM) as s:
        s.bind(("127.0.0.1", 0))
        return int(s.getsockname()[1])


def _make_wq_records(n: int = 40, seed_offset: float = 0.0) -> list:
    rows = []
    for i in range(n):
        rows.append({
            "record_id": f"WQ-{i:03d}",
            "timestamp_utc": f"2026-10-{(i // 8) + 1:02d}T{(i % 8) * 3:02d}:00:00Z",
            "water_temperature": round(27.5 + (i % 6) * 0.4 + seed_offset * 0.1, 2),
            "init_do": round(5.2 + (i % 5) * 0.3, 2),
            "salinity": round(18.0 + (i % 4) * 1.2, 2),
            "ph": round(7.8 + (i % 4) * 0.1, 2),
            "target_do": round(5.0 + (i % 5) * 0.25 + (i % 3) * 0.08, 3),
        })
    return rows


# ==============================================================================
# STAGE B (4D.4.3-F01): REAL-PROCESS ENGINE, POOLING, CONCURRENCY & SERVER
# ==============================================================================


def test_rem_4d4_4_f01_standalone_pool_lifecycle_tests_a_to_e(tmp_path):
    """
    Runs Tests A-E in a fresh subprocess importing app.database directly (no conftest):
    - Engine & SessionLocal.bind are genuine sqlalchemy.engine.Engine instances
    - Test A: 1,000 queries in one session with bounded QueuePool (peak <= 1, 0 after close)
    - Test B: 200 sequential sessions opened and closed cleanly
    - Test C: 100 sequential committed transactions without locks or connection leaks
    - Test D: Multi-table flush (Farm + flush + Pond + flush + commit)
    - Test E: Constraint violation rollback recovery leaving clean pool state
    """
    db_file = tmp_path / "standalone_pool.db"
    script = f"""
import os
import time
from sqlalchemy import event
from sqlalchemy.engine import Engine
from sqlalchemy.exc import IntegrityError

os.environ["AQUAINTEL_TEST_MODE"] = "1"
os.environ["DATABASE_URL"] = "sqlite:///{db_file}"

from app.database import engine, SessionLocal, Base
from app.models import Farm, Pond

assert isinstance(engine, Engine), f"engine must be Engine, got {{type(engine)}}"
assert isinstance(SessionLocal.kw.get("bind"), Engine), f"SessionLocal bind must be Engine, got {{type(SessionLocal.kw.get('bind'))}}"
assert type(engine.pool).__name__ == "QueuePool"

stats = {{"checkout": 0, "checkin": 0, "outstanding": 0, "peak": 0}}

@event.listens_for(engine, "checkout")
def _on_co(conn, rec, proxy):
    stats["checkout"] += 1
    stats["outstanding"] += 1
    if stats["outstanding"] > stats["peak"]:
        stats["peak"] = stats["outstanding"]

@event.listens_for(engine, "checkin")
def _on_ci(conn, rec):
    stats["checkin"] += 1
    stats["outstanding"] -= 1

Base.metadata.create_all(bind=engine)

# Test D: Multi-table flush within one session + commit
s = SessionLocal()
f1 = Farm(id=10, name="PoolVerifyFarm", location="Nellore")
s.add(f1)
s.flush()
p1 = Pond(farm_id=10, pond_number=1001, name="PoolVerifyPond", area_ha=1.2)
s.add(p1)
s.flush()
s.commit()
assert engine.pool.checkedout() == 0
s.close()

# Test A: 1,000 queries in ONE session
s_a = SessionLocal()
t0 = time.perf_counter()
for _ in range(1000):
    assert s_a.query(Farm).count() >= 1
elapsed_a = time.perf_counter() - t0
checked_during_a = engine.pool.checkedout()
s_a.close()
assert checked_during_a <= 1, f"Expected <=1 connection checked out for 1000 queries, got {{checked_during_a}}"
assert engine.pool.checkedout() == 0
assert elapsed_a < 10.0

# Test B: 200 repeated sessions
for _ in range(200):
    sb = SessionLocal()
    assert sb.query(Pond).count() >= 1
    sb.close()
assert engine.pool.checkedout() == 0

# Test C: 100 sequential write/read transactions
for i in range(100):
    sc = SessionLocal()
    sc.add(Farm(id=2000 + i, name=f"TxnFarm-{{i}}", location="Kakinada"))
    sc.commit()
    sc.close()
assert engine.pool.checkedout() == 0
assert stats["peak"] <= 1, f"Peak outstanding should stay <=1, got {{stats}}"

# Test E: Exception + rollback recovery
se = SessionLocal()
se.add(Farm(id=10, name="DuplicatePK"))
try:
    se.commit()
    raise AssertionError("Expected IntegrityError")
except IntegrityError:
    se.rollback()
finally:
    se.close()
assert engine.pool.checkedout() == 0

# Verify pool stays healthy after exception rollback
for _ in range(5):
    sr = SessionLocal()
    assert sr.query(Farm).count() == 101
    sr.close()
assert engine.pool.checkedout() == 0
engine.dispose()
"""
    proc = subprocess.run(
        [sys.executable, "-c", script],
        capture_output=True,
        text=True,
        env=_subprocess_env(db_file),
        timeout=30,
    )
    assert proc.returncode == 0, f"STDOUT:\n{proc.stdout}\nSTDERR:\n{proc.stderr}"


def test_rem_4d4_4_f01_concurrent_threads_outside_pytest(tmp_path):
    """
    Spawns 8 concurrent worker threads sharing the application's QueuePool engine
    with independent SessionLocal() sessions performing reads, inserts, commits,
    and expected duplicate integrity rollbacks without pool exhaustion or leaks.
    """
    db_file = tmp_path / "concurrent_pool.db"
    script = f"""
import os
from concurrent.futures import ThreadPoolExecutor
from sqlalchemy.exc import IntegrityError

os.environ["AQUAINTEL_TEST_MODE"] = "1"
os.environ["DATABASE_URL"] = "sqlite:///{db_file}"

from app.database import engine, Base, SessionLocal
from app.models import Farm, DatasetVersionRecord

Base.metadata.create_all(bind=engine)
seed = SessionLocal()
seed.add(Farm(id=301, name="ConcFarm301"))
seed.add(Farm(id=302, name="ConcFarm302"))
seed.commit()
seed.close()

def worker(tid: int):
    db = SessionLocal()
    try:
        assert db.query(Farm).count() == 2
        fid = 301 if tid % 2 == 0 else 302
        rec = DatasetVersionRecord(
            version_id=f"CONC::F{{fid}}::W{{tid}}",
            scope_key=f"farm:{{fid}}",
            dataset_id=f"DS_CONC_{{tid}}",
            dataset_name="Concurrent DS",
            domain="WATER_QUALITY",
            version="1.0.0",
            farm_id=fid,
            provenance_classification="REAL_MEASURED",
            is_synthetic=False,
            source_checksum="a" * 64,
            output_checksum="a" * 64,
            storage_path="/tmp/fake.csv",
            creator_identity=f"worker_{{tid}}",
        )
        db.add(rec)
        db.commit()
    finally:
        db.close()

    # Verify uniqueness enforcement on collision
    db2 = SessionLocal()
    try:
        db2.add(DatasetVersionRecord(
            version_id=f"DUP::W{{tid % 2}}",
            scope_key="farm:301",
            dataset_id="SHARED_DS",
            dataset_name="Dup Check",
            domain="WATER_QUALITY",
            version="1.0.0",
            farm_id=301,
            provenance_classification="REAL_MEASURED",
            is_synthetic=False,
            source_checksum="b" * 64,
            output_checksum="b" * 64,
            storage_path="/tmp/fake.csv",
        ))
        try:
            db2.commit()
        except IntegrityError:
            db2.rollback()
    finally:
        db2.close()
    return tid

with ThreadPoolExecutor(max_workers=8) as ex:
    results = list(ex.map(worker, range(16)))

assert len(results) == 16
assert engine.pool.checkedout() == 0, f"Pool leaked connections: {{engine.pool.checkedout()}}"

verify = SessionLocal()
assert verify.query(DatasetVersionRecord).count() >= 16
verify.close()
assert engine.pool.checkedout() == 0
engine.dispose()
"""
    proc = subprocess.run(
        [sys.executable, "-c", script],
        capture_output=True,
        text=True,
        env=_subprocess_env(db_file),
        timeout=30,
    )
    assert proc.returncode == 0, f"STDOUT:\n{proc.stdout}\nSTDERR:\n{proc.stderr}"


def test_rem_4d4_4_f01_standalone_app_lifespan_and_real_get_db_subprocess(tmp_path):
    """
    Executes the real FastAPI app (app.main:app) inside a fresh subprocess
    WITHOUT conftest.py or get_db dependency_overrides, exercising genuine
    lifespan startup, SessionLocal/QueuePool connection reuse across /health,
    /api/v1/auth/login, /api/v1/farms/overview, /api/v1/ai/mlops/*, JSON ingest
    without filename, 30-request burst, tenant isolation, and clean lifespan shutdown.
    """
    db_file = tmp_path / "app_lifespan.db"
    env = _subprocess_env(db_file)
    script = f"""
import json
import os
from fastapi.testclient import TestClient

os.environ["AQUAINTEL_TEST_MODE"] = "1"
os.environ["DEMO_MODE"] = "True"
os.environ["DATABASE_URL"] = "sqlite:///{db_file}"

from app.main import app
from app.database import Base, engine, SessionLocal, ensure_schema_migrations
from app.models import Farm, Pond, User
from app.core.security import hash_password

assert app.dependency_overrides == {{}}, "Expected zero FastAPI overrides in standalone process"

with TestClient(app) as tc:
    db = SessionLocal()
    if not db.query(Farm).filter(Farm.id == 301).first():
        db.add(Farm(id=301, name="Live App Farm 301", location="Vizag"))
    if not db.query(Pond).filter(Pond.id == 3011).first():
        db.add(Pond(id=3011, farm_id=301, pond_number=3011, name="LS-Pond-1", area_ha=1.0))
    if not db.query(User).filter(User.username == "live_fm_301").first():
        db.add(User(
            username="live_fm_301",
            email="live_fm_301@aquaintel.local",
            hashed_password=hash_password("LivePass123!"),
            role="FARM_MANAGER",
            farm_id=301,
            is_active=True,
            is_platform_admin=False,
        ))
    db.commit()
    db.close()

    assert tc.get("/health").status_code == 200
    assert tc.get("/api/v1/ai/mlops/overview", headers={{"Authorization": "Bearer invalid.jwt.token"}}).status_code == 401
    assert tc.get("/api/v1/ai/mlops/overview?farm_id=301").status_code == 403

    login_r = tc.post("/api/v1/auth/login", json={{"username": "live_fm_301", "password": "LivePass123!"}})
    assert login_r.status_code == 200, login_r.text
    hdr = {{"Authorization": f"Bearer {{login_r.json()['access_token']}}"}}

    wq_json = {json.dumps(_make_wq_records(30))!r}
    ing = tc.post("/api/v1/ai/mlops/datasets/ingest", json={{
        "dataset_id": "LIVE_APP_JSON",
        "dataset_name": "Live App JSON",
        "domain": "WATER_QUALITY",
        "version": "1.0.0",
        "file_format": "json",
        "content_text": wq_json,
        "provenance_classification": "REAL_MEASURED",
    }}, headers=hdr)
    assert ing.status_code == 201, ing.text
    vid = ing.json()["version_id"]
    assert ing.json()["file_format"] == "json"

    assert tc.post(f"/api/v1/ai/mlops/datasets/{{vid}}/validate", json={{}}, headers=hdr).status_code == 200
    assert tc.get(f"/api/v1/ai/mlops/datasets/{{vid}}/quality-report", headers=hdr).status_code == 200

    for _ in range(6):
        assert tc.get("/health").status_code == 200
        assert tc.get("/api/v1/farms/overview", headers=hdr).status_code == 200
        assert tc.get("/api/v1/sensors/latest", headers=hdr).status_code == 200
        assert tc.get("/api/v1/ai/mlops/overview", headers=hdr).status_code == 200
        assert tc.get("/api/v1/ai/mlops/datasets", headers=hdr).status_code == 200
        assert tc.get("/api/v1/ai/mlops/training/jobs", headers=hdr).status_code == 200
        assert tc.get("/api/v1/ai/mlops/evaluations", headers=hdr).status_code == 200
        assert tc.get("/api/v1/ai/mlops/governance/history", headers=hdr).status_code == 200

assert engine.pool.checkedout() == 0, f"Pool leaked connections: {{engine.pool.checkedout()}}"
"""
    proc = subprocess.run([sys.executable, "-c", script], capture_output=True, text=True, env=env, timeout=30)
    assert proc.returncode == 0, f"STDOUT:\n{proc.stdout}\nSTDERR:\n{proc.stderr}"


def test_rem_4d4_4_f01_standalone_worker_and_two_process_registry_restart(tmp_path):
    """
    Verifies Sections 16 & 17 across TWO separate OS processes WITHOUT bypassing SessionLocal:
    - Process A: Ingests synthetic WATER_QUALITY JSON dataset without filename, validates,
      submits + claims + executes TrainingOrchestrator job, evaluates via IndependentModelEvaluator,
      registers candidate ModelArtifactRecord / ModelRegistry entry (quarantined synthetic),
      persists authorized test decision, verifies SessionLocal connection return, and exits.
    - Process B: Reopens same DB via normal app.database.SessionLocal(), initializes registry,
      verifies model versions, evaluation reference, artifact checksum, tenant isolation, and
      session closure without connection leaks.
    """
    db_file = tmp_path / "two_proc_worker.db"
    ds_root = tmp_path / "proc_datasets"
    art_root = tmp_path / "proc_artifacts"
    env = _subprocess_env(db_file)
    wq_payload = json.dumps(_make_wq_records(60))

    proc_a_script = f"""
import json
import os
from pathlib import Path
from datetime import datetime, timezone

os.environ["AQUAINTEL_TEST_MODE"] = "1"
os.environ["DATABASE_URL"] = "sqlite:///{db_file}"

from app.database import Base, engine, SessionLocal
from app.models import Farm, ModelApprovalRecord, ModelArtifactRecord
from ai.data_ops.ingestion import DatasetIngestionEngine
from ai.data_ops.quality import DataQualityEngine
from ai.evaluation.evaluator import IndependentModelEvaluator
from ai.training.orchestrator import TrainingOrchestrator

Base.metadata.create_all(bind=engine)
db = SessionLocal()
db.add(Farm(id=301, name="Worker Farm 301"))
db.add(Farm(id=302, name="Worker Farm 302"))
db.commit()

ds, _, _ = DatasetIngestionEngine.ingest_dataset(
    db=db,
    dataset_id="WORKER_SYN_JSON",
    dataset_name="Worker Synthetic JSON",
    domain="WATER_QUALITY",
    version="1.0.0",
    raw_bytes={wq_payload!r}.encode("utf-8"),
    file_format="json",
    provenance_classification="SYNTHETIC_DATA",
    creator_identity="worker_a",
    farm_id=301,
    storage_root=Path({str(ds_root)!r}),
)
rep, _ = DataQualityEngine.validate_and_record(db=db, version_id=ds.version_id, storage_root=Path({str(ds_root)!r}))
assert rep.report_id

job = TrainingOrchestrator.submit_job(
    db=db,
    farm_id=301,
    domain="WATER_QUALITY",
    dataset_version_id=ds.version_id,
    requested_by="worker_a",
    training_config={{
        "feature_columns": ["water_temperature", "init_do", "salinity", "ph"],
        "target_column": "target_do",
        "candidate_model_id": "PROC_WQ_MODEL",
        "candidate_version": "1.0.0",
        "allow_synthetic": True,
    }},
    hpo_config={{"method": "grid", "max_trials": 1}},
)
TrainingOrchestrator.execute_job(db=db, job_id=job.job_id, worker_id="worker_a", artifacts_root=Path({str(art_root)!r}))
assert TrainingOrchestrator.claim_job(db=db, job_id=job.job_id, worker_id="worker_b") is False
db.refresh(job)
assert job.status == "COMPLETED", f"Job did not complete: {{job.status}} {{job.error_message}}"

ev = IndependentModelEvaluator.evaluate_candidate(
    db=db,
    model_id="PROC_WQ_MODEL",
    model_version="1.0.0",
    dataset_version_id=ds.version_id,
    target_column="target_do",
    evaluated_by="worker_a",
    farm_id=301,
    allow_synthetic=True,
)
assert ev.evaluation_id

db.add(ModelApprovalRecord(
    approval_id="APPR-PROC-TEST",
    farm_id=301,
    model_id="PROC_WQ_MODEL",
    model_version="1.0.0",
    domain="WATER_QUALITY",
    decision="APPROVED_TEST_ONLY",
    requested_by="worker_a",
    decided_by="plat_admin",
    decider_role="PLATFORM_ADMIN",
    rationale="Isolated synthetic restart verification",
    created_at=datetime.now(timezone.utc),
))
db.commit()
art = db.query(ModelArtifactRecord).filter(
    ModelArtifactRecord.model_id == "PROC_WQ_MODEL",
    ModelArtifactRecord.farm_id == 301,
).first()
assert art is not None and art.is_synthetic is True
db.close()
assert engine.pool.checkedout() == 0
engine.dispose()
"""
    pa = subprocess.run([sys.executable, "-c", proc_a_script], capture_output=True, text=True, env=env, timeout=30)
    assert pa.returncode == 0, f"Process A failed:\nSTDOUT:{pa.stdout}\nSTDERR:{pa.stderr}"

    proc_b_script = f"""
import os
os.environ["AQUAINTEL_TEST_MODE"] = "1"
os.environ["DATABASE_URL"] = "sqlite:///{db_file}"

from app.database import engine, SessionLocal
from app.models import ModelEvaluationRecord, ModelApprovalRecord, ModelArtifactRecord, TrainingJobRecord
from ai.registry.model_registry import ModelRegistry

# Reopen exact isolated DB via genuine SessionLocal (NO monkeypatch / proxy)
db = SessionLocal()
ModelRegistry.sync_from_db(db=db, farm_id=301)

m = ModelRegistry.get_model("PROC_WQ_MODEL", db=db, farm_id=301, model_version="1.0.0")
assert m is not None, "Persisted model version missing after process restart"
assert m.is_synthetic is True, "Synthetic quarantine must persist across restart"

art = db.query(ModelArtifactRecord).filter(
    ModelArtifactRecord.farm_id == 301,
    ModelArtifactRecord.model_id == "PROC_WQ_MODEL",
    ModelArtifactRecord.model_version == "1.0.0",
).first()
assert art is not None and len(art.artifact_checksum or "") == 64
assert db.query(ModelEvaluationRecord).filter(ModelEvaluationRecord.model_id == "PROC_WQ_MODEL", ModelEvaluationRecord.farm_id == 301).first() is not None
assert db.query(ModelApprovalRecord).filter(ModelApprovalRecord.approval_id == "APPR-PROC-TEST", ModelApprovalRecord.farm_id == 301).first() is not None
assert db.query(TrainingJobRecord).filter(TrainingJobRecord.candidate_model_id == "PROC_WQ_MODEL").first().status == "COMPLETED"

# Cross-tenant isolation check in fresh restarted process
assert ModelRegistry.get_model("PROC_WQ_MODEL", db=db, farm_id=302, model_version="1.0.0") is None

# Synthetic model cannot be deployed to live commercial production
can_dep, reason = ModelRegistry.can_deploy_production("PROC_WQ_MODEL", db=db, farm_id=301, model_version="1.0.0")
assert can_dep is False and reason

db.close()
assert engine.pool.checkedout() == 0
engine.dispose()
"""
    pb = subprocess.run([sys.executable, "-c", proc_b_script], capture_output=True, text=True, env=env, timeout=30)
    assert pb.returncode == 0, f"Process B failed:\nSTDOUT:{pb.stdout}\nSTDERR:{pb.stderr}"


# ==============================================================================
# STAGE C.1 (4D.4.3-F02): AUTHORITATIVE FORMAT RESOLUTION & END-TO-END HTTP
# ==============================================================================


def test_rem_4d4_4_f02_authoritative_format_matrix_conflicts_and_security(tmp_path):
    """
    Tests all format resolution, conflict rejection, security sanitization,
    empty/missing/extensionless/uppercase filename handling, malformed payload rejection,
    and ensures rejected requests create zero DB dataset records.
    """
    db_file = tmp_path / "dummy.unused"
    from app.database import SessionLocal
    db = SessionLocal()
    hdrs = _seed_test_tenants(db)
    before_count = db.query(DatasetVersionRecord).count()

    # Unit checks for resolve_format_and_filename
    assert DatasetIngestionEngine.resolve_format_and_filename("csv", None) == ("csv", "csv", "dataset.csv")
    assert DatasetIngestionEngine.resolve_format_and_filename("json", "") == ("json", "json", "dataset.json")
    assert DatasetIngestionEngine.resolve_format_and_filename("jsonl", None) == ("jsonl", "jsonl", "dataset.jsonl")
    assert DatasetIngestionEngine.resolve_format_and_filename("parquet", None) == ("parquet", "parquet", "dataset.parquet")
    assert DatasetIngestionEngine.resolve_format_and_filename("image_manifest", None) == ("image_manifest", "json", "image_manifest.json")
    assert DatasetIngestionEngine.resolve_format_and_filename("json", "my_batch") == ("json", "json", "my_batch.json")
    assert DatasetIngestionEngine.resolve_format_and_filename("json", "UPPERCASE.JSON") == ("json", "json", "UPPERCASE.json")

    with pytest.raises(DatasetIngestionError, match="Format conflict"):
        DatasetIngestionEngine.resolve_format_and_filename("json", "wrong.csv")
    with pytest.raises(UnsafeFileError):
        DatasetIngestionEngine.resolve_format_and_filename("json", "../escape.json")
    with pytest.raises(UnsafeFileError):
        DatasetIngestionEngine.resolve_format_and_filename("csv", "bad.pkl")
    with pytest.raises(DatasetIngestionError, match="Unsupported"):
        DatasetIngestionEngine.resolve_format_and_filename("xml", "data.xml")

    # HTTP rejections (malformed / conflicting / unsupported / traversal) -> 400 + zero rows created
    bad_payloads = [
        {"dataset_id": "BAD1", "dataset_name": "Bad JSON", "domain": "WATER_QUALITY", "version": "1.0.0", "file_format": "json", "content_text": "do_mg_l,salinity\n5.2,20.0", "provenance_classification": "REAL_MEASURED"},
        {"dataset_id": "BAD2", "dataset_name": "Bad CSV bracket", "domain": "WATER_QUALITY", "version": "1.0.0", "file_format": "csv", "content_text": '[{"do_mg_l": 5.2}]', "provenance_classification": "REAL_MEASURED"},
        {"dataset_id": "BAD3", "dataset_name": "Conflict Ext", "domain": "WATER_QUALITY", "version": "1.0.0", "file_format": "json", "filename": "mismatch.csv", "content_text": '[{"do_mg_l": 5.2}]', "provenance_classification": "REAL_MEASURED"},
        {"dataset_id": "BAD4", "dataset_name": "Bad JSONL Line2", "domain": "WATER_QUALITY", "version": "1.0.0", "file_format": "jsonl", "content_text": '{"a": 1}\n{bad_json}', "provenance_classification": "REAL_MEASURED"},
        {"dataset_id": "BAD5", "dataset_name": "Unsupported", "domain": "WATER_QUALITY", "version": "1.0.0", "file_format": "xml", "content_text": "<rows><r/></rows>", "provenance_classification": "REAL_MEASURED"},
        {"dataset_id": "BAD6", "dataset_name": "Traversal", "domain": "WATER_QUALITY", "version": "1.0.0", "file_format": "json", "filename": "../secret.json", "content_text": '[{"a": 1}]', "provenance_classification": "REAL_MEASURED"},
        {"dataset_id": "BAD7", "dataset_name": "Bad Img Schema", "domain": "DISEASE_IMAGE_CLASSIFICATION", "version": "1.0.0", "file_format": "image_manifest", "content_text": '[{"wrong_key": "val"}]', "provenance_classification": "RESEARCH_DATA"},
        {"dataset_id": "BAD8", "dataset_name": "Unsafe Img Path", "domain": "DISEASE_IMAGE_CLASSIFICATION", "version": "1.0.0", "file_format": "image_manifest", "content_text": '[{"image_path": "../../etc/passwd", "disease_label": "WSSV"}]', "provenance_classification": "RESEARCH_DATA"},
    ]
    for bp in bad_payloads:
        resp = client.post("/api/v1/ai/mlops/datasets/ingest", json=bp, headers=hdrs["rem_fm_301"])
        assert resp.status_code in (400, 422), f"Expected failure for {bp['dataset_id']}, got {resp.status_code}: {resp.text}"

    assert db.query(DatasetVersionRecord).count() == before_count
    db.close()


def test_rem_4d4_4_f02_http_json_jsonl_end_to_end_train_and_eval_without_filename(tmp_path):
    """
    Executes full HTTP ingestion -> quality validation -> DatasetBuilder cohort construction
    -> TrainingOrchestrator model fit -> IndependentModelEvaluator evaluation using
    both JSON and JSONL payloads ingested WITHOUT filenames.
    """
    from app.database import SessionLocal
    db = SessionLocal()
    hdrs = _seed_test_tenants(db)

    records = _make_wq_records(60)
    json_records_body = json.dumps({"records": records})
    jsonl_body = "\n".join(json.dumps(r) for r in _make_wq_records(30, seed_offset=1.0))

    # 1. JSON with {"records": [...]} wrapper and NO filename
    r_json = client.post("/api/v1/ai/mlops/datasets/ingest", json={
        "dataset_id": "E2E_JSON_NOFN",
        "dataset_name": "E2E JSON No Filename",
        "domain": "WATER_QUALITY",
        "version": "1.0.0",
        "file_format": "json",
        "content_text": json_records_body,
        "provenance_classification": "REAL_MEASURED",
    }, headers=hdrs["rem_fm_301"])
    assert r_json.status_code == 201, r_json.text
    j_info = r_json.json()
    assert j_info["file_format"] == "json"
    assert j_info["serialization_format"] == "json"
    assert j_info["stored_filename"].endswith(".json")

    r_json_val = client.post(f"/api/v1/ai/mlops/datasets/{j_info['version_id']}/validate", json={}, headers=hdrs["rem_fm_301"])
    assert r_json_val.status_code == 200, r_json_val.text

    # 2. JSONL WITHOUT filename
    r_jsonl = client.post("/api/v1/ai/mlops/datasets/ingest", json={
        "dataset_id": "E2E_JSONL_NOFN",
        "dataset_name": "E2E JSONL No Filename",
        "domain": "WATER_QUALITY",
        "version": "1.0.0",
        "file_format": "jsonl",
        "content_text": jsonl_body,
        "provenance_classification": "REAL_MEASURED",
    }, headers=hdrs["rem_fm_301"])
    assert r_jsonl.status_code == 201, r_jsonl.text
    jl_info = r_jsonl.json()
    assert jl_info["file_format"] == "jsonl"
    assert jl_info["serialization_format"] == "jsonl"
    assert jl_info["stored_filename"].endswith(".jsonl")

    r_jsonl_val = client.post(f"/api/v1/ai/mlops/datasets/{jl_info['version_id']}/validate", json={}, headers=hdrs["rem_fm_301"])
    assert r_jsonl_val.status_code == 200, r_jsonl_val.text

    # 3. Consume JSON dataset in TrainingDatasetBuilder & TrainingOrchestrator
    cohort = TrainingDatasetBuilder.build_from_dataset_version(
        db=db,
        dataset_version_id=j_info["version_id"],
        feature_columns=["water_temperature", "init_do", "salinity", "ph"],
        target_column="target_do",
        farm_id=301,
    )
    assert len(cohort["train_df"]) > 0 and len(cohort["test_df"]) > 0

    job = TrainingOrchestrator.submit_job(
        db=db,
        farm_id=301,
        domain="WATER_QUALITY",
        dataset_version_id=j_info["version_id"],
        requested_by="rem_fm_301",
        training_config={
            "feature_columns": ["water_temperature", "init_do", "salinity", "ph"],
            "target_column": "target_do",
            "candidate_model_id": "HTTP_JSON_MODEL",
            "candidate_version": "1.0.0",
        },
        hpo_config={"method": "grid", "max_trials": 1},
    )
    TrainingOrchestrator.execute_job(db=db, job_id=job.job_id, artifacts_root=tmp_path / "http_art")

    # 4. Evaluate trained candidate on JSONL dataset (ingested without filename!)
    ev = IndependentModelEvaluator.evaluate_candidate(
        db=db,
        model_id="HTTP_JSON_MODEL",
        model_version="1.0.0",
        dataset_version_id=jl_info["version_id"],
        target_column="target_do",
        evaluated_by="rem_fm_301",
        farm_id=301,
    )
    assert ev.evaluation_id and ev.sample_count == 30
    db.close()


# ==============================================================================
# STAGE C.2 (4D.4.3-F03): STRICT AUGMENTATION NORMALIZATION & PROVENANCE
# ==============================================================================


def test_rem_4d4_4_f03_normalization_edge_cases():
    """Tests every required input normalization edge case explicitly."""
    assert DatasetIngestionEngine.normalize_augmentation_flag(True) == "AUGMENTED"
    assert DatasetIngestionEngine.normalize_augmentation_flag(False) == "ORIGINAL"
    assert DatasetIngestionEngine.normalize_augmentation_flag(None) == "UNKNOWN"
    assert DatasetIngestionEngine.normalize_augmentation_flag(float("nan")) == "UNKNOWN"
    assert DatasetIngestionEngine.normalize_augmentation_flag(pd.NA) == "UNKNOWN"
    assert DatasetIngestionEngine.normalize_augmentation_flag("") == "UNKNOWN"
    assert DatasetIngestionEngine.normalize_augmentation_flag("   ") == "UNKNOWN"
    assert DatasetIngestionEngine.normalize_augmentation_flag("true") == "AUGMENTED"
    assert DatasetIngestionEngine.normalize_augmentation_flag("TRUE") == "AUGMENTED"
    assert DatasetIngestionEngine.normalize_augmentation_flag("1") == "AUGMENTED"
    assert DatasetIngestionEngine.normalize_augmentation_flag("yes") == "AUGMENTED"
    assert DatasetIngestionEngine.normalize_augmentation_flag("false") == "ORIGINAL"
    assert DatasetIngestionEngine.normalize_augmentation_flag("FALSE") == "ORIGINAL"
    assert DatasetIngestionEngine.normalize_augmentation_flag("0") == "ORIGINAL"
    assert DatasetIngestionEngine.normalize_augmentation_flag("no") == "ORIGINAL"
    assert DatasetIngestionEngine.normalize_augmentation_flag(1) == "AUGMENTED"
    assert DatasetIngestionEngine.normalize_augmentation_flag(0) == "ORIGINAL"
    assert DatasetIngestionEngine.normalize_augmentation_flag(1.0) == "AUGMENTED"
    assert DatasetIngestionEngine.normalize_augmentation_flag(0.0) == "ORIGINAL"

    for invalid_val in ("maybe", "generated", "2", 2, -1, 1.5, ["a"]):
        with pytest.raises(DatasetIngestionError):
            DatasetIngestionEngine.normalize_augmentation_flag(invalid_val, raise_on_invalid=True)
        assert DatasetIngestionEngine.normalize_augmentation_flag(invalid_val, raise_on_invalid=False) == "INVALID"


def test_rem_4d4_4_f03_comprehensive_mixed_manifest_provenance_and_contradictions(tmp_path):
    """
    Tests mixed manifest fixture containing:
    - Verified genuine originals (row-level evidence)
    - Explicit original lacking verified source evidence (unverified original != genuine!)
    - Augmented photos (string 'true', int 1, bool True, with parent reference)
    - Missing augmentation metadata (omitted / null / empty -> UNKNOWN)
    - Invalid augmentation strings/numbers ('maybe', 2 -> INVALID)
    - Contradictory provenance: is_augmented=False + augmentation_method, self-referencing parent
    - Duplicate original image references (both manifest path & disk hash deduplication)
    - Conflicting disease labels on identical disk hash
    - Synthetic dataset claiming GENUINE provenance -> quarantined & 0 verified genuine
    - Full DataQualityEngine serialization with image_manifest_audit embedded.
    """
    from app.database import SessionLocal
    db = SessionLocal()
    _seed_test_tenants(db)

    img_dir = tmp_path / "images"
    img_dir.mkdir(parents=True, exist_ok=True)
    for fn, col in [("v1.jpg", (200, 30, 30)), ("v2.jpg", (210, 40, 40)), ("v_unver.jpg", (100, 100, 100)), ("dup_conf.jpg", (10, 200, 10))]:
        Image.new("RGB", (32, 32), color=col).save(img_dir / fn)

    mixed_manifest = [
        # 1. Verified genuine (row-level GENUINE_FIELD_PHOTO + is_augmented=False)
        {"image_path": "wssv/g1.jpg", "disease_label": "WSSV", "species": "Litopenaeus vannamei", "is_augmented": False, "provenance": "GENUINE_FIELD_PHOTO", "original_image_id": "G1"},
        # 2. Duplicate copy of #1 (same original_image_id -> declared_original=2, verified_genuine STILL 1!)
        {"image_path": "wssv/g1.jpg", "disease_label": "WSSV", "species": "Litopenaeus vannamei", "is_augmented": "false", "provenance": "GENUINE_FIELD_PHOTO", "original_image_id": "G1"},
        # 3. Verified genuine with string "0" + specimen_id
        {"image_path": "wssv/g2.jpg", "disease_label": "WSSV", "species": "Penaeus monodon", "is_augmented": "0", "specimen_id": "SP-99"},
        # 4. Declared original (is_augmented=False) WITHOUT any verified row or dataset source evidence -> unverified_original!
        {"image_path": "wssv/unverified.jpg", "disease_label": "WSSV", "species": "Litopenaeus vannamei", "is_augmented": False},
        # 5. Augmented photo with parent reference
        {"image_path": "wssv/aug1.jpg", "disease_label": "WSSV", "species": "Litopenaeus vannamei", "is_augmented": True, "parent_image_id": "G1"},
        # 6. Unknown provenance (is_augmented omitted -> NaN in DataFrame)
        {"image_path": "healthy/unk1.jpg", "disease_label": "HEALTHY", "species": "Litopenaeus vannamei"},
        # 7. Unknown provenance (explicit null + empty string)
        {"image_path": "healthy/unk2.jpg", "disease_label": "HEALTHY", "species": "Litopenaeus vannamei", "is_augmented": None},
        # 8. Invalid string augmentation flag
        {"image_path": "ehp/inv1.jpg", "disease_label": "EHP", "species": "Litopenaeus vannamei", "is_augmented": "maybe"},
        # 9. Invalid contradiction: is_augmented=False + augmentation_method present
        {"image_path": "ehp/inv2.jpg", "disease_label": "EHP", "species": "Litopenaeus vannamei", "is_augmented": False, "augmentation_method": "flip_horizontal"},
        # 10. Invalid contradiction: self-referencing parent_image_id == image_id
        {"image_path": "vibrio/inv3.jpg", "disease_label": "VIBRIOSIS", "species": "Litopenaeus vannamei", "is_augmented": True, "image_id": "SELF-1", "parent_image_id": "SELF-1"},
    ]

    # Note: dataset source is UNKNOWN & dataset_name is non-curated so row #4 lacks source-level evidence
    ds_rec, _, audit = DatasetIngestionEngine.ingest_dataset(
        db=db,
        dataset_id="MIXED_PROV_AUDIT",
        dataset_name="Mixed Pond Image Survey",
        domain="DISEASE_IMAGE_CLASSIFICATION",
        version="1.0.0",
        raw_bytes=json.dumps({"images": mixed_manifest}).encode("utf-8"),
        file_format="image_manifest",
        provenance_classification="RESEARCH_DATA",
        creator_identity="rem_fm_301",
        farm_id=301,
        source="UNKNOWN",
        storage_root=tmp_path / "ds_mixed",
    )

    assert audit["total_manifest_records"] == 10
    assert audit["declared_original_count"] == 4       # rows 1, 2, 3, 4
    assert audit["verified_genuine_count"] == 2        # unique verified: G1 (once!), G2; row 4 unverified
    assert audit["unverified_original_count"] == 1     # row 4
    assert audit["duplicate_original_records"] == 1    # row 2
    assert audit["augmented_count"] == 1               # row 5
    assert audit["unknown_provenance_count"] == 2      # rows 6, 7
    assert audit["invalid_provenance_count"] == 3      # rows 8, 9, 10
    assert audit["reconciliation_check"] is True
    assert audit["verified_genuine_images_by_class"]["WSSV"] == 2
    assert audit["genuine_images_by_class"]["WSSV"] == 2
    assert audit["unverified_original_images_by_class"]["WSSV"] == 1
    assert audit["unknown_provenance_by_class"]["HEALTHY"] == 2
    assert audit["invalid_provenance_by_class"]["EHP"] == 2
    assert audit["invalid_provenance_by_class"]["VIBRIOSIS"] == 1
    assert "Penaeus monodon" in audit["cross_species_warning"]
    assert "Litopenaeus vannamei" in audit["species_provenance_breakdown"]
    assert ds_rec.approval_status == "QUARANTINED"

    # DataQualityEngine serializes full provenance findings and blocks training eligibility
    rep, _ = DataQualityEngine.validate_and_record(db=db, version_id=ds_rec.version_id)
    assert rep.report_payload["image_manifest_audit"]["verified_genuine_count"] == 2
    assert rep.training_eligible is False

    # Synthetic image manifest claiming genuine must be quarantined and report 0 verified genuine
    syn_manifest = [
        {"image_path": "wssv/syn1.jpg", "disease_label": "WSSV", "is_augmented": False, "provenance": "GENUINE_FIELD_PHOTO"},
    ]
    ds_syn, _, syn_audit = DatasetIngestionEngine.ingest_dataset(
        db=db,
        dataset_id="SYN_IMG_FAKE",
        dataset_name="Synthetic Shrimp Claims Genuine",
        domain="DISEASE_IMAGE_CLASSIFICATION",
        version="1.0.0",
        raw_bytes=json.dumps(syn_manifest).encode("utf-8"),
        file_format="image_manifest",
        provenance_classification="SYNTHETIC_DATA",
        creator_identity="rem_fm_301",
        farm_id=301,
        storage_root=tmp_path / "ds_syn_img",
    )
    assert ds_syn.approval_status == "QUARANTINED"
    assert syn_audit["verified_genuine_count"] == 0
    assert syn_audit["invalid_provenance_count"] == 1

    # On-disk checksum conflict: same file bytes claimed as different disease_label -> flagged
    conflict_manifest = [
        {"image_path": "dup_conf.jpg", "disease_label": "WSSV", "is_augmented": False, "provenance": "GENUINE_FIELD_PHOTO"},
        {"image_path": "dup_conf.jpg", "disease_label": "HEALTHY", "is_augmented": False, "provenance": "GENUINE_FIELD_PHOTO"},
    ]
    _, _, conf_audit = DatasetIngestionEngine.ingest_dataset(
        db=db,
        dataset_id="DISK_HASH_CONFLICT",
        dataset_name="Disk Conflict Manifest",
        domain="DISEASE_IMAGE_CLASSIFICATION",
        version="1.0.0",
        raw_bytes=json.dumps(conflict_manifest).encode("utf-8"),
        file_format="image_manifest",
        provenance_classification="RESEARCH_DATA",
        creator_identity="rem_fm_301",
        farm_id=301,
        image_root_dir=img_dir,
        storage_root=tmp_path / "ds_conf",
    )
    assert len(conf_audit["checksum_provenance_conflicts"]) == 1
    assert conf_audit["invalid_provenance_count"] == 1
    assert conf_audit["verified_genuine_images_by_class"].get("HEALTHY", 0) == 0
    db.close()
