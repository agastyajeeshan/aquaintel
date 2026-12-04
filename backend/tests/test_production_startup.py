import os
import subprocess
import sys
from pathlib import Path
from secrets import token_urlsafe


def test_production_starts_empty_and_disables_demo_auth(tmp_path):
    backend = Path(__file__).resolve().parents[1]
    program = """
import sys
from unittest.mock import patch

from fastapi.testclient import TestClient
from starlette.websockets import WebSocketDisconnect

from app.bootstrap_production import main
from app.config import Settings
from app.main import app

try:
    Settings(SECRET_KEY="aquaintel-known-default-key-that-is-long-enough")
except RuntimeError:
    pass
else:
    raise AssertionError("Predictable production key accepted")

with TestClient(app) as client:
    assert client.get("/api/ready").status_code == 200
    assert client.get("/api/auth/me").status_code == 401
    assert client.post("/api/auth/login", json={"username": "admin", "password": "admin123"}).status_code == 401
    assert client.post("/api/auth/register", json={
        "username": "visitor", "email": "visitor@example.test", "password": "visitor-password",
    }).status_code == 403
    assert client.post("/api/auth/password-reset/request", json={"email": "visitor@example.test"}).status_code == 503
    try:
        with client.websocket_connect("/ws/telemetry"):
            raise AssertionError("Simulated telemetry exposed in production")
    except WebSocketDisconnect as exc:
        assert exc.code == 1008

    password = "provision-test-password"
    sys.argv = ["bootstrap", "--farm", "Test Farm", "--location", "Test Site", "--area-ha", "2",
                "--username", "farm-admin", "--email", "farm-admin@example.test"]
    with patch("app.bootstrap_production.getpass", side_effect=[password, password]):
        main()
    login = client.post("/api/auth/login", json={"username": "farm-admin", "password": password})
    assert login.status_code == 200, login.text
    assert login.json()["role"] == "ADMIN"
"""
    subprocess.run(
        [sys.executable, "-c", program],
        cwd=backend,
        env=os.environ | {
            "ENVIRONMENT": "production",
            "DEMO_MODE": "false",
            "SECRET_KEY": token_urlsafe(48),
            "DATABASE_URL": f"sqlite:///{tmp_path / 'production_smoke.db'}",
        },
        check=True,
        capture_output=True,
        text=True,
        timeout=45,
    )
