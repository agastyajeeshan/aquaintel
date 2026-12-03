"""
AquaIntel — Phase 4D.3.6 Security & Remediation Test Suite
Verifies targeted remediations for the three findings identified in Phase 4D.3.5:
  1. Finding 4D.3.5-01: Farm overview tenant exposure & fallback elimination.
  2. Finding 4D.3.5-02: Credential & log sanitization (JSON-quoted keys, URIs, hardware keys).
  3. Finding 4D.3.5-03: Mutation endpoint authentication, role enforcement & tenant boundary.
"""

import pytest
from datetime import datetime, timezone, timedelta
from fastapi.testclient import TestClient
from sqlalchemy.orm import Session

from app.main import app
from app.database import SessionLocal, get_db
from app.models import (
    Farm, Pond, Feeder, Aerator, Alert, IoTDevice, MaintenanceRecord,
    User, AuditLog, AutomationSafetyConfig, AutonomousActionRecord, Sensor
)
from app.core.security import create_access_token
from app.core.datetime_utils import sanitize_for_log
from app.config import settings

client = TestClient(app)

@pytest.fixture
def db_session():
    session = SessionLocal()
    try:
        yield session
    finally:
        session.close()

@pytest.fixture
def auth_headers_factory(db_session: Session):
    def _create_headers(username: str, role: str, farm_id: int):
        if role == "DEMO_VIEWER" or farm_id == 999:
            token = create_access_token({"sub": "demo_user"})
            return {"Authorization": f"Bearer {token}"}

        # Ensure Farm exists to satisfy foreign key constraint
        farm = db_session.query(Farm).filter(Farm.id == farm_id).first()
        if not farm:
            farm = Farm(id=farm_id, name=f"Farm {farm_id} Test Estate", location="Andhra Pradesh", total_area_ha=10.0, pond_count=5)
            db_session.add(farm)
            db_session.commit()

        user = db_session.query(User).filter(User.username == username).first()
        if not user:
            user = User(
                username=username,
                email=f"{username}@aquaintel.test",
                hashed_password="hashed_pw_test",
                full_name=f"Test {username}",
                role=role,
                is_active=True,
                farm_id=farm_id
            )
            db_session.add(user)
            db_session.commit()
            db_session.refresh(user)
        else:
            user.role = role
            user.farm_id = farm_id
            user.is_active = True
            db_session.commit()
        
        token = create_access_token({"sub": username})
        return {"Authorization": f"Bearer {token}"}
    return _create_headers


# ==============================================================================
# 1. FINDING 4D.3.5-01: FARM OVERVIEW TENANT ISOLATION TESTS
# ==============================================================================

class TestFinding4D3501FarmOverviewIsolation:
    """Verifies that GET /api/v1/farms/overview strictly isolates tenant data and eliminates fallback."""

    def test_demo_viewer_fallback_elimination(self, auth_headers_factory):
        """Demo viewer receives virtual/isolated demo overview when Farm 999 does not exist in DB."""
        headers = auth_headers_factory("demo_user", "DEMO_VIEWER", 999)
        res = client.get("/api/v1/farms/overview", headers=headers)
        assert res.status_code == 200
        data = res.json()
        assert data["farm_id"] == 999
        assert data["farm_name"] == "AquaIntel Demo Sandbox Estate"
        assert data["total_ponds"] == 0
        assert data["total_biomass_kg"] == 0.0
        assert data["today_feed_kg"] == 0.0
        assert data["active_alerts_count"] == 0
        assert data["connected_devices"] == 0
        assert data["data_provenance"] == "DEMO"
        assert data["is_simulated"] is True

    def test_demo_viewer_commercial_farm_access_rejected(self, auth_headers_factory):
        """Demo viewer requesting commercial farm_id=1 is rejected with 403 Forbidden."""
        headers = auth_headers_factory("demo_user", "DEMO_VIEWER", 999)
        res = client.get("/api/v1/farms/overview?farm_id=1", headers=headers)
        assert res.status_code == 403
        assert "demo user is not authorized" in res.json()["detail"].lower()

    def test_tenant_cross_farm_overview_rejected(self, db_session, auth_headers_factory):
        """Tenant manager of Farm 2 requesting farm_id=1 is rejected with 403 Forbidden."""
        headers_farm2 = auth_headers_factory("mgr_farm2", "FARM_MANAGER", 2)
        res = client.get("/api/v1/farms/overview?farm_id=1", headers=headers_farm2)
        assert res.status_code == 403
        assert "not authorized for requested farm" in res.json()["detail"].lower()

    def test_tenant_overview_scoped_child_entities(self, db_session, auth_headers_factory):
        """Tenant manager of Farm 2 only sees Farm 2 ponds, feeders, aerators, and alerts."""
        headers_farm2 = auth_headers_factory("mgr_farm2_scoped", "FARM_MANAGER", 2)

        # Ensure a pond belongs to Farm 2
        p20 = db_session.query(Pond).filter(Pond.id == 201).first()
        if not p20:
            p20 = Pond(id=201, farm_id=2, pond_number=201, name="Pond F2-01", area_ha=1.5, estimated_biomass_kg=3000.0)
            db_session.add(p20)
            db_session.commit()

        # Ensure feeder for pond 201
        feeder = db_session.query(Feeder).filter(Feeder.pond_id == 201).first()
        if not feeder:
            feeder = Feeder(pond_id=201, feeder_code="FDR-201", status="FEEDING", dispensed_today_kg=45.0)
            db_session.add(feeder)
            db_session.commit()

        res = client.get("/api/v1/farms/overview", headers=headers_farm2)
        assert res.status_code == 200
        data = res.json()
        assert data["farm_id"] == 2
        assert data["total_ponds"] >= 1
        assert data["today_feed_kg"] >= 45.0
        # Ensure Farm 1 ponds (10 ponds) are not included
        assert data["total_ponds"] < 10

    def test_unauthenticated_overview_baseline_compatibility(self):
        """Unauthenticated call without headers returns baseline farm without throwing."""
        res = client.get("/api/v1/farms/overview")
        assert res.status_code == 200
        data = res.json()
        assert "farm_id" in data
        assert "total_ponds" in data


# ==============================================================================
# 2. FINDING 4D.3.5-02: CREDENTIAL & LOG SANITIZATION TESTS
# ==============================================================================

class TestFinding4D3502LogSanitization:
    """Verifies that sanitize_for_log redacts JSON-quoted keys, DB URIs, and hardware keys."""

    def test_json_quoted_api_key_redacted(self):
        msg = '{"api_key": "sk-antigravity-9999999999", "tenant_id": 42}'
        sanitized = sanitize_for_log(msg)
        assert "sk-antigravity" not in sanitized
        assert '"api_key": "[REDACTED]"' in sanitized
        assert '"tenant_id": 42' in sanitized

    def test_json_quoted_password_redacted(self):
        msg = '{"username": "admin", "password": "SuperSecretPassword!", "farm_id": 1}'
        sanitized = sanitize_for_log(msg)
        assert "SuperSecretPassword!" not in sanitized
        assert '"password": "[REDACTED]"' in sanitized
        assert '"username": "admin"' in sanitized

    def test_database_uri_credentials_redacted(self):
        uris = [
            "postgresql://postgres:MySecurePassword123@db.prod.internal:5432/aquaintel",
            "mysql://app_user:DbSecret99@10.0.0.15:3306/aquaintel_db",
            "amqp://guest:clusterPass@rabbit.internal:5672/vhost"
        ]
        for uri in uris:
            sanitized = sanitize_for_log(f"Connection error to {uri}")
            assert "MySecurePassword123" not in sanitized
            assert "DbSecret99" not in sanitized
            assert "clusterPass" not in sanitized
            assert ":[REDACTED]@" in sanitized

    def test_hardware_device_and_root_keys_redacted(self):
        msg = "lora_gateway: device_key=0123456789abcdef0123456789abcdef root_key=fedcba9876543210 packet_id=102"
        sanitized = sanitize_for_log(msg)
        assert "0123456789abcdef0123456789abcdef" not in sanitized
        assert "fedcba9876543210" not in sanitized
        assert 'device_key="[REDACTED]"' in sanitized
        assert 'root_key="[REDACTED]"' in sanitized
        assert "packet_id=102" in sanitized

    def test_jwt_and_bearer_redacted_with_keyword_intact(self):
        msg = "Authorization header: Bearer eyJhbGciOiJIUzI1NiIsInR5cCI6IkpXVCJ9.e30.ABC123Signature"
        sanitized = sanitize_for_log(msg)
        assert "ABC123Signature" not in sanitized
        assert "Bearer [REDACTED_TOKEN]" in sanitized

    def test_benign_telemetry_unaltered(self):
        msg = "Telemetry ingested: pond_id=1, DO=5.4 mg/L, pH=7.8, temp=28.5C at 2026-11-30T10:00:00Z"
        sanitized = sanitize_for_log(msg)
        assert sanitized == msg


# ==============================================================================
# 3. FINDING 4D.3.5-03: MUTATION ENDPOINT AUTH & ROLE ENFORCEMENT TESTS
# ==============================================================================

class TestFinding4D3503MutationEndpointAuthorization:
    """Verifies that mutation endpoints enforce authentication, roles, and tenant boundaries."""

    def test_add_device_role_and_tenant_enforcement(self, auth_headers_factory):
        """POST /api/v1/devices requires ADMIN or FARM_MANAGER on authorized farm."""
        headers_viewer = auth_headers_factory("viewer_user", "VIEWER", 1)
        headers_mgr1 = auth_headers_factory("mgr_user1", "FARM_MANAGER", 1)

        # Viewer is rejected with 403
        res = client.post(
            "/api/v1/devices?device_id=NEW-DEV-01&device_type=AERATOR_CONTROLLER&pond_id=1",
            headers=headers_viewer
        )
        assert res.status_code == 403

        # Manager on Farm 1 attempting to register device on Pond 201 (Farm 2) is rejected
        res_cross = client.post(
            "/api/v1/devices?device_id=NEW-DEV-02&device_type=AERATOR_CONTROLLER&pond_id=201",
            headers=headers_mgr1
        )
        assert res_cross.status_code in [403, 404]

        # Manager on Farm 1 registering device on Pond 1 succeeds
        res_ok = client.post(
            "/api/v1/devices?device_id=NEW-DEV-F1-01&device_type=AERATOR_CONTROLLER&pond_id=1",
            headers=headers_mgr1
        )
        assert res_ok.status_code == 200
        assert res_ok.json()["device_id"] == "NEW-DEV-F1-01"

    def test_ignore_alert_role_and_tenant_enforcement(self, db_session, auth_headers_factory):
        """POST /api/v1/alerts/{alert_id}/ignore requires authorized operator and matching farm."""
        # Create an active alert for Pond 1
        alert = db_session.query(Alert).filter(Alert.pond_id == 1, Alert.status == "ACTIVE").first()
        if not alert:
            alert = Alert(pond_id=1, alert_type="HYPOXIA_CRITICAL", severity="CRITICAL", title="DO Low", description="DO critical", status="ACTIVE")
            db_session.add(alert)
            db_session.commit()
            db_session.refresh(alert)

        headers_farm2 = auth_headers_factory("op_farm2", "OPERATOR", 2)
        headers_farm1 = auth_headers_factory("op_farm1", "OPERATOR", 1)

        # Operator from Farm 2 cannot ignore Farm 1 alert
        res_cross = client.post(f"/api/v1/alerts/{alert.id}/ignore", headers=headers_farm2)
        assert res_cross.status_code in [403, 404]

        # Operator from Farm 1 can ignore Farm 1 alert
        res_ok = client.post(f"/api/v1/alerts/{alert.id}/ignore", headers=headers_farm1)
        assert res_ok.status_code == 200
        assert res_ok.json()["new_status"] == "IGNORED"

    def test_climate_approve_demo_viewer_rejected(self, auth_headers_factory):
        """Demo viewer cannot approve operational climate actions on commercial ponds."""
        headers_demo = auth_headers_factory("demo_user", "DEMO_VIEWER", 999)
        res = client.post(
            "/api/v1/climate/ponds/1/approve",
            headers=headers_demo,
            json={"action_type": "AERATION_VERTICAL_MIXING", "notes": "Demo attempt"}
        )
        assert res.status_code == 403
        assert "demo viewer cannot approve" in res.json()["detail"].lower()

    def test_autonomous_mode_demo_viewer_rejected(self, auth_headers_factory):
        """Demo viewer cannot alter farm autonomous operating mode."""
        headers_demo = auth_headers_factory("demo_user", "DEMO_VIEWER", 999)
        res = client.post(
            "/api/v1/autonomous/mode",
            headers=headers_demo,
            json={"mode": "MONITOR", "reason": "Unauthorized demo attempt"}
        )
        assert res.status_code == 403
        assert "demo viewer role cannot alter" in res.json()["detail"].lower()

    def test_autonomous_override_demo_viewer_rejected(self, auth_headers_factory):
        """Demo viewer cannot trigger emergency actuator overrides."""
        headers_demo = auth_headers_factory("demo_user", "DEMO_VIEWER", 999)
        res = client.post(
            "/api/v1/autonomous/override",
            headers=headers_demo,
            json={"action": "CASCADE_AERATION_ALL", "pond_id": 1}
        )
        assert res.status_code == 403
        assert "demo viewer role cannot execute emergency overrides" in res.json()["detail"].lower()

    def test_safety_config_update_role_enforcement(self, auth_headers_factory):
        """PUT /api/v1/autonomous/safety-config requires platform ADMIN role."""
        headers_mgr = auth_headers_factory("manager_safety", "FARM_MANAGER", 1)
        headers_admin = auth_headers_factory("admin_safety", "ADMIN", 1)

        # Manager is rejected with 403
        res = client.put(
            "/api/v1/autonomous/safety-config",
            headers=headers_mgr,
            json={"emergency_do_threshold": 3.5}
        )
        assert res.status_code == 403

        # Admin succeeds
        res_ok = client.put(
            "/api/v1/autonomous/safety-config",
            headers=headers_admin,
            json={"emergency_do_threshold": 3.8}
        )
        assert res_ok.status_code == 200
        assert res_ok.json()["success"] is True

    def test_settings_demo_viewer_restrictions(self, auth_headers_factory):
        """Demo viewer is barred from commercial settings mutation, user lists, and audit logs."""
        headers_demo = auth_headers_factory("demo_user", "DEMO_VIEWER", 999)

        # Settings update rejected
        res_put = client.put("/api/v1/settings", headers=headers_demo, json={"hysteresis_minutes": 15})
        assert res_put.status_code == 403

        # User list rejected
        res_users = client.get("/api/v1/settings/users", headers=headers_demo)
        assert res_users.status_code == 403

        # Audit logs rejected
        res_logs = client.get("/api/v1/settings/audit-logs", headers=headers_demo)
        assert res_logs.status_code == 403
