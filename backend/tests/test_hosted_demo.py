from fastapi import FastAPI, Request
from fastapi.testclient import TestClient

from app.core.hosted_demo import FACULTY_USERNAME, HostedDemoGuard
from app.core.security import create_access_token


def test_hosted_demo_auth_and_action_boundaries():
    app = FastAPI()
    app.add_middleware(HostedDemoGuard)

    @app.api_route("/{path:path}", methods=["GET", "POST", "PUT"])
    async def endpoint(request: Request):
        return {"accepted": request.url.path}

    with TestClient(app) as client:
        faculty = {"Authorization": "Bearer " + create_access_token({"sub": FACULTY_USERNAME})}
        wrong_account = {"Authorization": "Bearer " + create_access_token({"sub": "admin"})}
        assert client.get("/ready").status_code == 200
        assert client.get("/api/farms/overview").status_code == 401
        assert client.get("/api/farms/overview", headers=wrong_account).status_code == 401
        assert client.get("/api/farms/overview", headers=faculty).status_code == 200
        for path in (
            "/api/v1/feeding/1/control", "/api/aeration/1/control", "/api/auth/register",
            "/api/ai/mlops/governance/promote", "/api/devices/example/commands",
        ):
            assert client.post(path, headers=faculty, json={}).status_code == 403
        assert client.put("/api/settings", headers=faculty, json={}).status_code == 403
        assert client.post("/api/v1/disease/combined-intelligence", headers=faculty, data={"pond_id": 1}).status_code == 200
        oversized = faculty | {"Content-Length": str(12 * 1024 * 1024)}
        assert client.post("/api/cv/disease-classify", headers=oversized, content=b"x").status_code == 413
        assert client.post("/api/auth/login", json={}).status_code == 200
        for _ in range(19):
            assert client.post("/api/auth/login", json={}).status_code == 200
        assert client.post("/api/auth/login", json={}).status_code == 429
