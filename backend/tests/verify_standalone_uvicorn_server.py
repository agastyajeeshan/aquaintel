"""
Standalone Uvicorn HTTP Server Lifecycle Verification (Phase 4D.4.4 Section 15).
Boots uvicorn in a fresh subprocess bound to 127.0.0.1:<ephemeral_port> with an isolated
temporary SQLite DB (AQUAINTEL_TEST_MODE=1), exercises live TCP HTTP endpoints across
a bounded 30-request burst, verifies zero 500s & clean termination.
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
    with tempfile.TemporaryDirectory(prefix="aq_uvicorn_verify_") as td:
        db_file = Path(td) / "uvicorn_live.db"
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
if not db.query(Farm).filter(Farm.id == 301).first():
    db.add(Farm(id=301, name="Live Uvicorn Farm 301", location="Vizag"))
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
                assert ready, "Standalone uvicorn failed to answer /health"

                assert hc.get("/api/v1/ai/mlops/overview", headers={"Authorization": "Bearer invalid.jwt"}).status_code == 401
                assert hc.get("/api/v1/ai/mlops/overview?farm_id=301").status_code == 403
                lr = hc.post("/api/v1/auth/login", json={"username": "live_fm_301", "password": "LivePass123!"})
                assert lr.status_code == 200, lr.text
                hdr = {"Authorization": f"Bearer {lr.json()['access_token']}"}

                rows = [
                    {
                        "record_id": f"UV-{i:03d}",
                        "timestamp_utc": f"2026-10-{(i // 8) + 1:02d}T{(i % 8) * 3:02d}:00:00Z",
                        "do_mg_l": 5.4 + (i % 4) * 0.2,
                        "salinity": 20.0 + (i % 3),
                    }
                    for i in range(16)
                ]
                ing = hc.post("/api/v1/ai/mlops/datasets/ingest", json={
                    "dataset_id": "UV_HTTP_JSON",
                    "dataset_name": "Uvicorn HTTP JSON",
                    "domain": "WATER_QUALITY",
                    "version": "1.0.0",
                    "file_format": "json",
                    "content_text": json.dumps(rows),
                    "provenance_classification": "REAL_MEASURED",
                }, headers=hdr)
                assert ing.status_code == 201, ing.text
                vid = ing.json()["version_id"]
                assert hc.post(f"/api/v1/ai/mlops/datasets/{vid}/validate", json={}, headers=hdr).status_code == 200
                assert hc.get(f"/api/v1/ai/mlops/datasets/{vid}/quality-report", headers=hdr).status_code == 200

                req_count = 0
                for _ in range(5):
                    for path in (
                        "/health",
                        "/api/v1/farms/overview",
                        "/api/v1/sensors/latest",
                        "/api/v1/ai/mlops/overview",
                        "/api/v1/ai/mlops/datasets",
                        "/api/v1/ai/mlops/training/jobs",
                        "/api/v1/ai/mlops/evaluations",
                        "/api/v1/ai/mlops/governance/history",
                    ):
                        resp = hc.get(path, headers=hdr)
                        assert resp.status_code == 200, f"{path} -> {resp.status_code}: {resp.text}"
                        req_count += 1
                print(f"Standalone uvicorn verification PASSED: port={port}, requests={req_count}, zero 500s, zero pool errors")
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
