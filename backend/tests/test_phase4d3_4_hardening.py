import os
import copy
import uuid
import pytest
from datetime import datetime, timezone, timedelta
from typing import Dict, Any
from unittest.mock import patch

from fastapi import HTTPException
from fastapi.testclient import TestClient
from sqlalchemy import create_engine, desc, event
from sqlalchemy.orm import sessionmaker

from app.main import app
from app.config import settings, Settings
from app.database import Base, SessionLocal
from app.models import (
    User, Farm, Pond, Sensor, SensorReading, Feeder, FeedingLog,
    Aerator, PredictionRecord, PredictionObservationMatch, ModelDriftLog,
    ModelMonitoringSnapshot, IoTDevice
)
from app.core.security import (
    create_access_token,
    get_current_user,
    resolve_and_verify_farm,
    require_roles,
)
from app.core.datetime_utils import UTCDateTime, utc_now, ensure_utc, sanitize_for_log
from ai.registry.model_registry import (
    ModelRegistry,
    ModelMetadata,
    ModelLifecycleStatus,
    ModelDeploymentStatus,
)
from ai.monitoring import (
    PredictionStore,
    ObservationMatcher,
    PerformanceEvaluator,
    DriftDetector,
)

client = TestClient(app)


# ===========================================================================
# Fixtures for Multi-Tenant Testing
# ===========================================================================

@pytest.fixture
def db_session():
    """Provides an isolated test database session."""
    session = SessionLocal()
    try:
        yield session
    finally:
        session.close()


@pytest.fixture
def multi_tenant_setup(db_session):
    """
    Sets up two isolated commercial farms:
    - Farm A (id=101) with Pond 101-1 and Pond 101-2
    - Farm B (id=102) with Pond 102-1 and Pond 102-2
    And corresponding users:
    - admin_user (ADMIN, can access any farm)
    - user_farm_a (FARM_MANAGER on Farm A)
    - user_farm_b (FARM_MANAGER on Farm B)
    - demo_user (DEMO_VIEWER on Farm 999)
    """
    farm_a = Farm(id=101, name="Farm Alpha (Nellore)", location="Nellore, AP", total_area_ha=5.0, pond_count=2)
    farm_b = Farm(id=102, name="Farm Beta (Kakinada)", location="Kakinada, AP", total_area_ha=5.0, pond_count=2)
    farm_demo = Farm(id=999, name="AquaIntel Demo Virtual Farm", location="Virtual Lab", total_area_ha=1.0, pond_count=1)
    db_session.add_all([farm_a, farm_b, farm_demo])
    db_session.flush()

    p_a1 = Pond(id=1011, farm_id=101, pond_number=1011, name="Alpha P01", area_ha=1.0)
    p_a2 = Pond(id=1012, farm_id=101, pond_number=1012, name="Alpha P02", area_ha=1.0)
    p_b1 = Pond(id=1021, farm_id=102, pond_number=1021, name="Beta P01", area_ha=1.0)
    p_b2 = Pond(id=1022, farm_id=102, pond_number=1022, name="Beta P02", area_ha=1.0)
    db_session.add_all([p_a1, p_a2, p_b1, p_b2])

    u_admin = User(id=501, username="audit_admin", email="admin@audit.io", hashed_password="", role="ADMIN", is_active=True, farm_id=None)
    u_a = User(id=502, username="manager_alpha", email="alpha@audit.io", hashed_password="", role="FARM_MANAGER", is_active=True, farm_id=101)
    u_b = User(id=503, username="manager_beta", email="beta@audit.io", hashed_password="", role="FARM_MANAGER", is_active=True, farm_id=102)
    u_disabled = User(id=504, username="disabled_user", email="disabled@audit.io", hashed_password="", role="OPERATOR", is_active=False, farm_id=101)
    u_demo = User(id=505, username="demo_user", email="demo@aquaintel.io", hashed_password="", role="DEMO_VIEWER", is_active=True, farm_id=999)
    db_session.add_all([u_admin, u_a, u_b, u_disabled, u_demo])

    # Feeder for Farm A and Farm B
    feeder_a = Feeder(id=201, pond_id=1011, feeder_code="FEEDER-A01", name="Alpha Feeder 1")
    feeder_b = Feeder(id=202, pond_id=1021, feeder_code="FEEDER-B01", name="Beta Feeder 1")
    db_session.add_all([feeder_a, feeder_b])

    # Aerators
    aer_a = Aerator(id=301, pond_id=1011, aerator_code="AER-A01", name="Alpha Aerator 1")
    aer_b = Aerator(id=302, pond_id=1021, aerator_code="AER-B01", name="Beta Aerator 1")
    db_session.add_all([aer_a, aer_b])

    db_session.commit()

    return {
        "farm_a": farm_a,
        "farm_b": farm_b,
        "pond_a1": p_a1,
        "pond_b1": p_b1,
        "tokens": {
            "admin": create_access_token({"sub": "audit_admin", "role": "ADMIN"}),
            "farm_a": create_access_token({"sub": "manager_alpha", "role": "FARM_MANAGER", "farm_id": 101}),
            "farm_b": create_access_token({"sub": "manager_beta", "role": "FARM_MANAGER", "farm_id": 102}),
            "disabled": create_access_token({"sub": "disabled_user", "role": "OPERATOR"}),
        }
    }


# ===========================================================================
# 1. Finding 4D.3.3-01: Error Information Disclosure Tests
# ===========================================================================

class TestFinding01SanitizedPersistenceErrors:
    """Verifies that database persistence exceptions never leak SQL, paths, or schema details."""

    def test_database_exceptions_sanitized_in_client_response(self, multi_tenant_setup):
        """Injects sensitive exception details and verifies zero leakage to client."""
        headers = {"Authorization": f"Bearer {multi_tenant_setup['tokens']['farm_a']}"}
        payload = {
            "pond_id": 1011,
            "farm_id": 101,
            "current_readings": {"do": 6.2, "temperature": 29.0},
            "persist": True,
            "persist_mandatory": False,
        }

        sensitive_error_msg = (
            "(sqlite3.IntegrityError) NOT NULL constraint failed: prediction_records.prediction_type "
            "[SQL: INSERT INTO prediction_records (secret_token, db_path) VALUES ('super_secret_jwt_123', '/Users/jeeshan/Documents/projects/aquaintel/aquaintel.db')] "
            "[parameters: (password='SecretPrawn123', token='Bearer eyJhbGciOiJIUzI1Ni...')] "
            "(Background on this error at: https://sqlalche.me/e/21/gkpj)"
        )

        with patch("backend.app.api.ai.PredictionStore.persist_envelope", side_effect=Exception(sensitive_error_msg)):
            res = client.post("/api/v1/ai/water-quality/forecast", json=payload, headers=headers)
            assert res.status_code == 200
            data = res.json()

            # 1. Verify accurate persistence status
            assert data["persisted"] is False
            assert data["prediction_id"] is None
            assert data["persistence_status"] == "FAILED"

            # 2. Verify sanitized error message
            assert data["persistence_error"] == "STORAGE_ERROR: The prediction could not be saved."

            # 3. Verify ZERO sensitive details leak to client
            client_text = res.text
            assert "sqlite3.IntegrityError" not in client_text
            assert "NOT NULL constraint" not in client_text
            assert "prediction_records" not in client_text
            assert "INSERT INTO" not in client_text
            assert "super_secret_jwt_123" not in client_text
            assert "/Users/jeeshan" not in client_text
            assert "SecretPrawn123" not in client_text
            assert "sqlalche.me" not in client_text

    def test_mandatory_persistence_failure_sanitized_500_response(self, multi_tenant_setup):
        """Verifies persist_mandatory=True raises HTTP 500 without disclosing internal database details."""
        headers = {"Authorization": f"Bearer {multi_tenant_setup['tokens']['farm_a']}"}
        payload = {
            "pond_id": 1011,
            "farm_id": 101,
            "current_readings": {"do": 6.2, "temperature": 29.0},
            "persist": True,
            "persist_mandatory": True,
        }

        sensitive_db_err = "OperationalError: table prediction_records locked at /var/data/aquaintel.db"

        with patch("backend.app.api.ai.PredictionStore.persist_envelope", side_effect=Exception(sensitive_db_err)):
            res = client.post("/api/v1/ai/water-quality/forecast", json=payload, headers=headers)
            assert res.status_code == 500
            data = res.json()
            assert data["detail"] == "Mandatory prediction persistence failed: STORAGE_ERROR"
            assert "table prediction_records" not in res.text
            assert "/var/data" not in res.text

    def test_sanitize_for_log_redaction_rules(self):
        """Verifies server-side logging redaction masks tokens, secrets, passwords, and file paths."""
        raw_msg = (
            "DB connection failed: user=admin password='SecretPassword99' "
            "token=Bearer eyJhbGciOiJIUzI1NiIsInR5cCI6IkpXVCJ9.e30.ABC "
            "db_path=/Users/developer/projects/aquaintel/aquaintel.db "
            "[parameters: ('admin', 'password=SuperSecret123')]"
        )
        sanitized = sanitize_for_log(raw_msg)
        assert "SecretPassword99" not in sanitized
        assert "eyJhbGciOi" not in sanitized
        assert "/Users/developer" not in sanitized
        assert "[INTERNAL_PATH]" in sanitized
        assert "Bearer [REDACTED_TOKEN]" in sanitized


# ===========================================================================
# 2. Finding 4D.3.3-02: Eliminate Demo Mode Authentication Bypass Tests
# ===========================================================================

class TestFinding02EliminateDemoModeBypass:
    """Verifies that unauthenticated requests never gain administrator privileges."""

    def test_01_missing_token_with_default_configuration_rejected(self):
        """Missing token with default configuration (DEMO_MODE=False) must return 401."""
        orig_demo = settings.DEMO_MODE
        try:
            settings.DEMO_MODE = False
            res = client.post("/api/v1/ai/water-quality/forecast", json={"pond_id": 1, "current_readings": {"do": 6.0}})
            assert res.status_code == 401
            assert "Authentication required" in res.json()["detail"]
        finally:
            settings.DEMO_MODE = orig_demo

    def test_02_invalid_token_rejected_with_401(self):
        """Malformed or forged token returns 401 and never falls back to demo identity."""
        headers = {"Authorization": "Bearer forged_invalid_jwt_token_12345"}
        res = client.post("/api/v1/ai/water-quality/forecast", json={"pond_id": 1, "current_readings": {"do": 6.0}}, headers=headers)
        assert res.status_code == 401
        assert "Could not validate credentials" in res.json()["detail"]

    def test_03_expired_token_rejected_with_401(self):
        """Expired JWT token returns 401."""
        expired_token = create_access_token({"sub": "audit_admin", "exp": datetime.now(timezone.utc) - timedelta(hours=1)})
        headers = {"Authorization": f"Bearer {expired_token}"}
        res = client.post("/api/v1/ai/water-quality/forecast", json={"pond_id": 1, "current_readings": {"do": 6.0}}, headers=headers)
        assert res.status_code == 401

    def test_04_disabled_user_rejected_with_401(self, multi_tenant_setup):
        """Deactivated user account returns 401 even with valid JWT."""
        headers = {"Authorization": f"Bearer {multi_tenant_setup['tokens']['disabled']}"}
        res = client.post("/api/v1/ai/water-quality/forecast", json={"pond_id": 1011, "current_readings": {"do": 6.0}}, headers=headers)
        assert res.status_code == 401
        assert "deactivated" in res.json()["detail"].lower()

    def test_05_valid_administrator_token_succeeds(self, multi_tenant_setup):
        """Admin token successfully authorizes requests across farms."""
        headers = {"Authorization": f"Bearer {multi_tenant_setup['tokens']['admin']}"}
        res = client.post("/api/v1/ai/water-quality/forecast", json={
            "pond_id": 1011,
            "farm_id": 101,
            "current_readings": {"do": 6.2, "temperature": 29.0},
            "persist": False,
        }, headers=headers)
        assert res.status_code == 200

    def test_06_valid_regular_user_token_succeeds_on_own_farm(self, multi_tenant_setup):
        """Farm manager token succeeds on own farm."""
        headers = {"Authorization": f"Bearer {multi_tenant_setup['tokens']['farm_a']}"}
        res = client.post("/api/v1/ai/water-quality/forecast", json={
            "pond_id": 1011,
            "farm_id": 101,
            "current_readings": {"do": 6.2, "temperature": 29.0},
            "persist": False,
        }, headers=headers)
        assert res.status_code == 200

    def test_07_demo_mode_enabled_provides_restricted_identity(self, db_session):
        """In DEMO_MODE, unauthenticated request gets DEMO_VIEWER role, never ADMIN."""
        orig_demo = settings.DEMO_MODE
        try:
            settings.DEMO_MODE = True
            user = get_current_user(token=None, db=db_session)
            assert user is not None
            assert user.username == "demo_user"
            assert user.role == "DEMO_VIEWER"
            assert user.role != "ADMIN"
            assert user.farm_id == 999
        finally:
            settings.DEMO_MODE = orig_demo

    def test_08_demo_identity_requesting_admin_routes_rejected(self):
        """Demo identity attempting administrative endpoints is rejected with 403 Forbidden."""
        orig_demo = settings.DEMO_MODE
        try:
            settings.DEMO_MODE = True
            # Attempt model status lifecycle change without token in demo mode
            res = client.post("/api/v1/ai/models/registry/AQUAINTEL-PHYS-WQ-V2.0/status", json={
                "new_status": "DEPLOYED",
                "changed_by": "unauthenticated_demo_user",
                "reason": "Unauthorized deployment attempt"
            })
            assert res.status_code == 403
            assert "Operation not permitted" in res.json()["detail"]
        finally:
            settings.DEMO_MODE = orig_demo

    def test_09_demo_identity_requesting_production_farm_rejected(self):
        """Demo identity attempting to access Farm 101 is rejected with 403 or 404."""
        orig_demo = settings.DEMO_MODE
        try:
            settings.DEMO_MODE = True
            res = client.post("/api/v1/ai/water-quality/forecast", json={
                "pond_id": 1011,
                "farm_id": 101,
                "current_readings": {"do": 6.2, "temperature": 29.0},
                "persist": False,
            })
            # Since demo user has farm_id=999, requesting farm 101 is forbidden
            assert res.status_code in [403, 404]
        finally:
            settings.DEMO_MODE = orig_demo

    def test_10_demo_identity_attempting_actuator_execution_rejected(self):
        """Demo identity attempting feeder or aerator control is rejected with 403."""
        orig_demo = settings.DEMO_MODE
        try:
            settings.DEMO_MODE = True
            res = client.post("/api/v1/aeration/301/control", json={"action": "START"})
            assert res.status_code == 403
            assert "Not authorized" in res.json()["detail"]
        finally:
            settings.DEMO_MODE = orig_demo

    def test_11_production_startup_rejects_unsafe_demo_mode(self):
        """Settings initialization in production with DEMO_MODE=True raises RuntimeError."""
        with pytest.raises(RuntimeError) as exc_info:
            Settings(ENVIRONMENT="production", DEMO_MODE=True)
        assert "CRITICAL SECURITY CONFIGURATION ERROR" in str(exc_info.value)


# ===========================================================================
# 3. Finding 4D.3.3-03: Model Monitoring Tenant Isolation Tests
# ===========================================================================

class TestFinding03ModelMonitoringTenantIsolation:
    """Verifies that ModelRegistry and ModelMonitoringSnapshot enforce complete tenant isolation."""

    def test_distinct_monitoring_snapshots_for_farms(self, db_session, multi_tenant_setup):
        """Creates distinct monitoring snapshots for Farm A and Farm B on identical model."""
        model_id = "AQUAINTEL-PHYS-WQ-V2.0"

        # Farm A metrics: Excellent performance (MAE = 0.15), zero drift
        snap_a = ModelRegistry.update_monitoring(
            model_id=model_id,
            latest_performance={"mae": 0.15, "rmse": 0.22, "sample_count": 100},
            active_drift_alerts=[],
            monitoring_status="OPTIMAL",
            db=db_session,
            farm_id=101,
        )

        # Farm B metrics: Severe degradation (MAE = 1.45), critical drift alert
        snap_b = ModelRegistry.update_monitoring(
            model_id=model_id,
            latest_performance={"mae": 1.45, "rmse": 2.10, "sample_count": 50},
            active_drift_alerts=[{"metric": "PSI_DO", "level": "CRITICAL", "drift_score": 0.45}],
            monitoring_status="DEGRADED",
            db=db_session,
            farm_id=102,
        )

        # 1. Farm A receives ONLY Farm A metrics
        model_a = ModelRegistry.get_model(model_id, db=db_session, farm_id=101)
        assert model_a.latest_performance["mae"] == 0.15
        assert len(model_a.active_drift_alerts) == 0
        assert model_a.monitoring_status == "OPTIMAL"

        # 2. Farm B receives ONLY Farm B metrics
        model_b = ModelRegistry.get_model(model_id, db=db_session, farm_id=102)
        assert model_b.latest_performance["mae"] == 1.45
        assert len(model_b.active_drift_alerts) == 1
        assert model_b.active_drift_alerts[0]["level"] == "CRITICAL"
        assert model_b.monitoring_status == "DEGRADED"

        # 3. Global model definition in ModelRegistry is NOT contaminated
        raw_global = ModelRegistry._registry[model_id]
        assert raw_global.latest_performance != {"mae": 1.45}
        assert raw_global.active_drift_alerts == []

        # 4. Unauthenticated / global query without farm_id does not receive Farm B's alerts
        clean_model = ModelRegistry.get_model(model_id, db=db_session, farm_id=None)
        assert clean_model.active_drift_alerts == []

    def test_switching_farms_preserves_isolation_and_survives_wipe(self, db_session, multi_tenant_setup):
        """Verifies alternating tenant queries do not contaminate registry after process restart."""
        model_id = "AQUAINTEL-SMART-FEED-V2.0"

        # Farm A update
        ModelRegistry.update_monitoring(
            model_id=model_id,
            latest_performance={"mae": 0.8},
            monitoring_status="FARM_A_ACTIVE",
            db=db_session,
            farm_id=101,
        )
        # Farm B update
        ModelRegistry.update_monitoring(
            model_id=model_id,
            latest_performance={"mae": 2.5},
            monitoring_status="FARM_B_ACTIVE",
            db=db_session,
            farm_id=102,
        )

        # Simulate process restart (wipe in-memory registry)
        ModelRegistry._registry.clear()
        ModelRegistry._initialized = False
        ModelRegistry._initialize_defaults()

        # Re-query Farm A
        m_a = ModelRegistry.get_model(model_id, db=db_session, farm_id=101)
        assert m_a.monitoring_status == "FARM_A_ACTIVE"
        assert m_a.latest_performance["mae"] == 0.8

        # Re-query Farm B
        m_b = ModelRegistry.get_model(model_id, db=db_session, farm_id=102)
        assert m_b.monitoring_status == "FARM_B_ACTIVE"
        assert m_b.latest_performance["mae"] == 2.5

    def test_cross_tenant_registry_api_access_blocked(self, multi_tenant_setup):
        """Farm A user attempting to query Farm B's registry monitoring is rejected with 403."""
        headers_a = {"Authorization": f"Bearer {multi_tenant_setup['tokens']['farm_a']}"}
        # Farm A user specifies farm_id=102 (Farm B)
        res = client.get("/api/v1/ai/models/registry/AQUAINTEL-PHYS-WQ-V2.0?farm_id=102", headers=headers_a)
        assert res.status_code == 403
        assert "not authorized" in res.json()["detail"].lower()


# ===========================================================================
# 4. Finding 4D.3.3-04: Feeding Consumption Evaluation Tests
# ===========================================================================

class TestFinding04FeedingConsumptionEvaluation:
    """Verifies that feeding evaluations correctly aggregate multi-batch dispensed quantities."""

    def test_multi_batch_daily_dispensed_feed_aggregation(self, db_session, multi_tenant_setup):
        """
        Tests 1 recommendation (40 kg) with 4 completed batches (10 kg each) on the same date.
        Verifies total dispensed feed is 40.0 kg, resulting in 0.0 kg deviation.
        """
        rec_time = datetime(2026, 11, 28, 6, 0, 0, tzinfo=timezone.utc)
        # 1. Daily Feeding Recommendation: 40 kg
        rec = PredictionRecord(
            prediction_id=f"PRED-FEED-{uuid.uuid4().hex[:8]}",
            model_id="AQUAINTEL-SMART-FEED-V2.0",
            model_version="2.0.0",
            domain="SMART_FEEDING",
            prediction_type="SMART_FEEDING_RECOMMENDATION",
            target_timestamp=rec_time,
            prediction_timestamp=rec_time,
            farm_id=101,
            pond_id=1011,
            predicted_value={"recommended_feed_kg": 40.0, "biomass_kg": 2000.0},
            is_simulated=False,
        )
        db_session.add(rec)

        # 2. Four distinct batches dispensed throughout the day (10 kg each)
        for i, hour in enumerate([7, 11, 15, 18]):
            flog = FeedingLog(
                pond_id=1011,
                feeder_id=201,
                amount_kg=10.0,
                planned_amount_kg=10.0,
                status="COMPLETED",
                timestamp=datetime(2026, 11, 28, hour, 0, 0, tzinfo=timezone.utc),
            )
            db_session.add(flog)
        db_session.commit()

        # 3. Evaluate
        eval_res = PerformanceEvaluator.evaluate_feeding_consumption(
            db=db_session,
            farm_id=101,
            pond_id=1011,
            min_samples=1,
        )

        assert eval_res["status"] == "EVALUATED"
        assert eval_res["sample_count"] == 1
        comp = eval_res["comparisons"][0]
        assert comp["recommended_feed_kg"] == 40.0
        assert comp["actual_feed_kg"] == 40.0
        assert comp["dispensed_feed_kg"] == 40.0
        assert comp["batch_count"] == 4
        assert comp["deviation_kg"] == 0.0
        assert comp["status"] == "COMPLETED"

    def test_authoritative_revision_selection_prevents_duplicate_counting(self, db_session, multi_tenant_setup):
        """
        When two recommendations exist for the same pond on the same day (morning plan vs afternoon revision),
        picks the authoritative revision and does not double-count daily batches.
        """
        date_val = datetime(2026, 11, 29, 6, 0, 0, tzinfo=timezone.utc)
        # Morning recommendation: 45 kg
        rec_morning = PredictionRecord(
            prediction_id=f"PRED-FEED-MORN-{uuid.uuid4().hex[:6]}",
            model_id="AQUAINTEL-SMART-FEED-V2.0",
            model_version="2.0.0",
            domain="SMART_FEEDING",
            prediction_type="SMART_FEEDING_RECOMMENDATION",
            target_timestamp=date_val,
            prediction_timestamp=date_val,
            farm_id=101,
            pond_id=1011,
            predicted_value={"recommended_feed_kg": 45.0},
            is_simulated=False,
        )
        # Afternoon revised recommendation: 38 kg (due to temperature drop)
        rec_afternoon = PredictionRecord(
            prediction_id=f"PRED-FEED-AFT-{uuid.uuid4().hex[:6]}",
            model_id="AQUAINTEL-SMART-FEED-V2.0",
            model_version="2.0.0",
            domain="SMART_FEEDING",
            prediction_type="SMART_FEEDING_RECOMMENDATION",
            target_timestamp=date_val + timedelta(hours=6),
            prediction_timestamp=date_val + timedelta(hours=6),
            farm_id=101,
            pond_id=1011,
            predicted_value={"recommended_feed_kg": 38.0},
            is_simulated=False,
        )
        db_session.add_all([rec_morning, rec_afternoon])

        # Completed batches totaling 38 kg
        for kg in [10.0, 10.0, 10.0, 8.0]:
            flog = FeedingLog(
                pond_id=1011,
                feeder_id=201,
                amount_kg=kg,
                planned_amount_kg=10.0,
                status="COMPLETED",
                timestamp=date_val + timedelta(hours=2),
            )
            db_session.add(flog)
        db_session.commit()

        eval_res = PerformanceEvaluator.evaluate_feeding_consumption(
            db=db_session,
            farm_id=101,
            pond_id=1011,
            min_samples=1,
            start_time=date_val - timedelta(hours=1),
            end_time=date_val + timedelta(hours=23),
        )

        assert eval_res["status"] == "EVALUATED"
        # Exactly 1 comparison for that date (authoritative revision), not 2
        assert eval_res["sample_count"] == 1
        comp = eval_res["comparisons"][0]
        assert comp["recommended_feed_kg"] == 38.0  # Uses afternoon revision
        assert comp["dispensed_feed_kg"] == 38.0
        assert comp["deviation_kg"] == 0.0

    def test_cancelled_and_failed_batches_excluded(self, db_session, multi_tenant_setup):
        """Cancelled or 0 kg failed feeding events are excluded from dispensed feed totals."""
        dt = datetime(2026, 11, 27, 8, 0, 0, tzinfo=timezone.utc)
        rec = PredictionRecord(
            prediction_id=f"PRED-FEED-{uuid.uuid4().hex[:6]}",
            model_id="AQUAINTEL-SMART-FEED-V2.0",
            model_version="2.0.0",
            domain="SMART_FEEDING",
            prediction_type="SMART_FEEDING_RECOMMENDATION",
            target_timestamp=dt,
            prediction_timestamp=dt,
            farm_id=101,
            pond_id=1011,
            predicted_value={"recommended_feed_kg": 20.0},
            is_simulated=False,
        )
        # Valid completed batch (15 kg)
        flog_valid = FeedingLog(
            pond_id=1011, feeder_id=201, amount_kg=15.0, planned_amount_kg=15.0,
            status="COMPLETED", timestamp=dt + timedelta(hours=1)
        )
        # Cancelled batch (5 kg)
        flog_cancelled = FeedingLog(
            pond_id=1011, feeder_id=201, amount_kg=5.0, planned_amount_kg=5.0,
            status="CANCELLED", timestamp=dt + timedelta(hours=3)
        )
        # Failed batch (0 kg)
        flog_failed = FeedingLog(
            pond_id=1011, feeder_id=201, amount_kg=0.0, planned_amount_kg=5.0,
            status="FAILED", timestamp=dt + timedelta(hours=5)
        )
        db_session.add_all([rec, flog_valid, flog_cancelled, flog_failed])
        db_session.commit()

        eval_res = PerformanceEvaluator.evaluate_feeding_consumption(
            db=db_session,
            farm_id=101,
            pond_id=1011,
            min_samples=1,
            start_time=dt - timedelta(hours=1),
            end_time=dt + timedelta(hours=12),
        )
        assert eval_res["status"] == "EVALUATED"
        comp = eval_res["comparisons"][0]
        # Only 15 kg was delivered, cancelled and failed are excluded
        assert comp["dispensed_feed_kg"] == 15.0
        assert comp["batch_count"] == 1


# ===========================================================================
# 5. Finding 4D.3.3-05: UTC Timestamp Compatibility Tests
# ===========================================================================

class TestFinding05UTCTimestampCompatibility:
    """Verifies that SQLite timestamps are consistently timezone-aware in UTC and subtraction is safe."""

    def test_utc_datetime_type_decorator_round_trip(self, db_session):
        """Verifies UTCDateTime TypeDecorator stores and loads timezone-aware UTC objects."""
        now_aware = datetime.now(timezone.utc)
        rec = PredictionRecord(
            prediction_id=f"PRED-UTC-{uuid.uuid4().hex[:6]}",
            model_id="AQUAINTEL-PHYS-WQ-V2.0",
            model_version="2.0.0",
            domain="WATER_QUALITY",
            prediction_type="TEST_UTC",
            target_timestamp=now_aware,
            prediction_timestamp=now_aware,
            farm_id=1,
            pond_id=1,
            predicted_value={"do": 6.5},
            is_simulated=False,
        )
        db_session.add(rec)
        db_session.commit()
        db_session.refresh(rec)

        # Loaded object MUST have tzinfo == timezone.utc
        assert rec.prediction_timestamp.tzinfo is not None
        assert rec.prediction_timestamp.tzinfo == timezone.utc

        # Direct arithmetic with datetime.now(timezone.utc) MUST succeed without TypeError
        time_diff = datetime.now(timezone.utc) - rec.prediction_timestamp
        assert isinstance(time_diff, timedelta)
        assert time_diff.total_seconds() >= 0

    def test_legacy_naive_utc_datetime_conversion(self):
        """Verifies ensure_utc safely attaches timezone.utc to naive datetimes."""
        naive_dt = datetime(2026, 11, 30, 10, 30, 0)
        aware_dt = ensure_utc(naive_dt)
        assert aware_dt.tzinfo == timezone.utc
        assert aware_dt.hour == 10
        assert aware_dt.minute == 30

    def test_non_utc_offset_normalized_to_utc(self):
        """Verifies non-UTC timezone offsets (e.g. +05:30 IST) are converted to UTC."""
        ist_tz = timezone(timedelta(hours=5, minutes=30))
        ist_dt = datetime(2026, 11, 30, 15, 30, 0, tzinfo=ist_tz)
        utc_dt = ensure_utc(ist_dt)
        assert utc_dt.tzinfo == timezone.utc
        # 15:30 IST is 10:00 UTC
        assert utc_dt.hour == 10
        assert utc_dt.minute == 0

    def test_iso_string_datetime_parsing(self):
        """Verifies ISO strings with or without Z are converted to timezone-aware UTC objects."""
        s1 = "2026-11-30T12:00:00Z"
        s2 = "2026-11-30T17:30:00+05:30"
        s3 = "2026-11-30T12:00:00"

        d1 = ensure_utc(s1)
        d2 = ensure_utc(s2)
        d3 = ensure_utc(s3)

        assert d1.tzinfo == timezone.utc
        assert d2.tzinfo == timezone.utc
        assert d3.tzinfo == timezone.utc
        assert d1.hour == 12
        assert d2.hour == 12  # 17:30 +05:30 -> 12:00 UTC
        assert d3.hour == 12

    def test_invalid_datetime_input_raises_value_error(self):
        """Invalid timestamp input raises ValueError cleanly."""
        with pytest.raises(ValueError):
            ensure_utc("not-a-valid-iso-date")
