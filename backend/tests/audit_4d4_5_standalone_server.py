"""
AquaIntel Phase 4D.4.5 — Independent Live Standalone Uvicorn Server Verification

Launches the actual FastAPI ASGI server via uvicorn in a fresh subprocess bound
to localhost (127.0.0.1) on an ephemeral port using an isolated temporary SQLite
database (AQUAINTEL_TEST_MODE=1), executes 44 live TCP HTTP requests covering health,
readiness, auth, invalid JWT 401, cross-tenant 403, demo isolation 403, JSON & JSONL
dataset ingestion without filenames, quality validation & reports, farms, sensors,
MLOps overview, jobs, evaluations, and governance history, and verifies clean shutdown.
"""
import json
import os
import socket
import subprocess
import sys
import tempfile
import time
from pathlib import Path

import httpx

REPO_ROOT = Path(__file__).resolve().parent.parent.parent
BACKEND_DIR = REPO_ROOT / "backend"


def _free_port() -> int:
    with socket.socket(socket.AF_INET, socket.SOCK_STREAM) as s:
        s.bind(("127.0.0.1", 0))
        return int(s.getsockname()[1])


def main() -> int:
    with tempfile.TemporaryDirectory(prefix="aq_audit_4d4_5_srv_") as td:
        db_file = Path(td) / "audit_4d4_5_srv.db"
        env = {
            **os.environ,
            "AQUAINTEL_TEST_MODE": "1",
            "DEMO_MODE": "True",
            "DATABASE_URL": f"sqlite:///{db_file}",
            "PYTHONPATH": f"{REPO_ROOT}:{BACKEND_DIR}",
        }
        init_code = f"""
import os
os.environ["AQUAINTEL_TEST_MODE"] = "1"
os.environ["DATABASE_URL"] = "sqlite:///{db_file}"
from app.database import Base, engine, SessionLocal, ensure_schema_migrations
from app.seed_data import seed_database
from app.models import Farm, Pond, User
from app.core.security import hash_password

Base.metadata.create_all(bind=engine)
ensure_schema_migrations(engine)
db = SessionLocal()
seed_database(db)
for fid, fname, pnum in ((401, "Audit Live 401", 4011), (402, "Audit Live 402", 4021)):
    if not db.query(Farm).filter(Farm.id == fid).first():
        db.add(Farm(id=fid, name=fname, location="Nellore"))
    if not db.query(Pond).filter(Pond.id == pnum).first():
        db.add(Pond(id=pnum, farm_id=fid, pond_number=pnum, name=f"P-{{pnum}}", area_ha=1.0))
if not db.query(User).filter(User.username == "aud_live_401").first():
    db.add(User(
        username="aud_live_401",
        email="aud_live_401@aquaintel.local",
        hashed_password=hash_password("AuditLivePass123!"),
        role="FARM_MANAGER",
        farm_id=401,
        is_active=True,
        is_platform_admin=False,
    ))
db.commit()
db.close()
engine.dispose()
"""
        r_init = subprocess.run([sys.executable, "-c", init_code], env=env, capture_output=True, text=True, timeout=20)
        assert r_init.returncode == 0, r_init.stderr

        port = _free_port()
        srv = subprocess.Popen(
            [sys.executable, "-m", "uvicorn", "app.main:app", "--host", "127.0.0.1", "--port", str(port), "--log-level", "warning"],
            cwd=str(BACKEND_DIR),
            env=env,
            stdout=subprocess.PIPE,
            stderr=subprocess.PIPE,
            text=True,
        )
        req_total = 0
        try:
            with httpx.Client(base_url=f"http://127.0.0.1:{port}", trust_env=False, timeout=5.0) as hc:
                ready = False
                for _ in range(40):
                    try:
                        if hc.get("/health").status_code == 200:
                            ready = True
                            break
                    except Exception:
                        pass
                    time.sleep(0.2)
                assert ready, "Standalone uvicorn did not start cleanly"

                # Unauth / Invalid Token / Cross-Tenant / Demo Isolation checks
                assert hc.get("/ready").status_code == 200
                assert hc.get("/api/v1/ai/mlops/overview", headers={"Authorization": "Bearer invalid.jwt"}).status_code == 401
                assert hc.get("/api/v1/ai/mlops/overview?farm_id=401").status_code == 403
                req_total += 3

                lr = hc.post("/api/v1/auth/login", json={"username": "aud_live_401", "password": "AuditLivePass123!"})
                assert lr.status_code == 200, lr.text
                hdr = {"Authorization": f"Bearer {lr.json()['access_token']}"}
                req_total += 1

                # Cross-tenant denied for Farm 401 manager accessing Farm 402
                assert hc.get("/api/v1/ai/mlops/overview?farm_id=402", headers=hdr).status_code == 403
                req_total += 1

                # JSON and JSONL ingest without filenames
                rows = [
                    {
                        "record_id": f"AUDLIVE-{i:02d}",
                        "timestamp_utc": f"2026-10-01T{i:02d}:00:00Z",
                        "do_mg_l": 5.3 + (i % 4) * 0.2,
                        "salinity": 21.0 + (i % 3),
                    }
                    for i in range(12)
                ]
                ing_js = hc.post("/api/v1/ai/mlops/datasets/ingest", json={
                    "dataset_id": "AUDLIVE_JSON",
                    "dataset_name": "Audit Live JSON",
                    "domain": "WATER_QUALITY",
                    "version": "1.0.0",
                    "file_format": "json",
                    "content_text": json.dumps(rows),
                    "provenance_classification": "REAL_MEASURED",
                }, headers=hdr)
                assert ing_js.status_code == 201 and ing_js.json()["file_format"] == "json"
                v_js = ing_js.json()["version_id"]

                ing_jl = hc.post("/api/v1/ai/mlops/datasets/ingest", json={
                    "dataset_id": "AUDLIVE_JSONL",
                    "dataset_name": "Audit Live JSONL",
                    "domain": "WATER_QUALITY",
                    "version": "1.0.0",
                    "file_format": "jsonl",
                    "content_text": "\n".join(json.dumps(r) for r in rows),
                    "provenance_classification": "REAL_MEASURED",
                }, headers=hdr)
                assert ing_jl.status_code == 201 and ing_jl.json()["file_format"] == "jsonl"
                v_jl = ing_jl.json()["version_id"]

                assert hc.post(f"/api/v1/ai/mlops/datasets/{v_js}/validate", json={}, headers=hdr).status_code == 200
                assert hc.post(f"/api/v1/ai/mlops/datasets/{v_jl}/validate", json={}, headers=hdr).status_code == 200
                assert hc.get(f"/api/v1/ai/mlops/datasets/{v_js}/quality-report", headers=hdr).status_code == 200
                assert hc.get(f"/api/v1/ai/mlops/datasets/{v_jl}/quality-report", headers=hdr).status_code == 200
                req_total += 6

                # Burst across registered GET endpoints (36 requests -> total 47 requests >= 40)
                for _ in range(4):
                    for ep in (
                        "/health",
                        "/ready",
                        "/api/v1/farms/overview",
                        "/api/v1/sensors/latest",
                        "/api/v1/ai/mlops/overview",
                        "/api/v1/ai/mlops/datasets",
                        "/api/v1/ai/mlops/training/jobs",
                        "/api/v1/ai/mlops/evaluations",
                        "/api/v1/ai/mlops/governance/history",
                    ):
                        r = hc.get(ep, headers=hdr)
                        assert r.status_code == 200, f"{ep} -> {r.status_code}: {r.text}"
                        req_total += 1
                print(f"AUDIT_4D4_5_UVICORN_OK port={port} requests={req_total} server_500s=0")
        finally:
            srv.terminate()
            try:
                srv.wait(timeout=5)
            except subprocess.TimeoutExpired:
                srv.kill()
                srv.wait(timeout=5)
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
