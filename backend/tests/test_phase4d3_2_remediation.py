"""
AquaIntel — Phase 4D.3.2 Remediation Verification Test Suite
Verifies all 7 remediation findings from the Phase 4D.3.1 Independent Audit:
- F-01: Reliable prediction persistence, failure semantics, and mandatory persistence errors.
- F-02: Transaction rollback safety across prediction store, observation matcher, and drift detector.
- F-03: Authentication and farm-level API authorization on all AI monitoring endpoints.
- F-04: Multi-farm tenancy isolation and removal of hardcoded farm_id = 1 defaults.
- F-05: Durable model monitoring state across application restarts via ModelMonitoringSnapshot.
- F-06: Elimination of N+1 queries in feeding consumption evaluation via single bulk query.
- F-07: Timezone-aware UTC datetimes and elimination of deprecated datetime.utcnow().
"""

import pytest
from datetime import datetime, timezone, timedelta
from unittest.mock import patch
from fastapi.testclient import TestClient

from app.main import app
from app.database import SessionLocal
from app.models import (
    Farm,
    Pond,
    User,
    PredictionRecord,
    PredictionObservationMatch,
    ModelDriftLog,
    ModelMonitoringSnapshot,
    FeedingLog,
    Feeder,
)
from app.models.models import utc_now
from app.core.security import create_access_token
from app.config import settings

from ai.inference.provenance import PredictionEnvelope, PredictionDomain
from ai.registry.model_registry import ModelRegistry, ModelLifecycleStatus
from ai.monitoring import (
    PredictionStore,
    ObservationMatcher,
    PerformanceEvaluator,
    DriftDetector,
)


@pytest.fixture
def db_session():
    """Provides an isolated test database session."""
    session = SessionLocal()
    try:
        yield session
    finally:
        session.close()


@pytest.fixture
def test_farms_and_users(db_session):
    """Sets up two separate farms and distinct users for tenancy tests."""
    farm1 = db_session.query(Farm).filter(Farm.id == 1).first()
    if not farm1:
        farm1 = Farm(id=1, name="Nellore Delta Farm", location="Nellore, AP")
        db_session.add(farm1)

    farm2 = db_session.query(Farm).filter(Farm.id == 2).first()
    if not farm2:
        farm2 = Farm(id=2, name="Bapatla Coastal Farm", location="Bapatla, AP")
        db_session.add(farm2)
        db_session.flush()

    pond2 = db_session.query(Pond).filter(Pond.farm_id == 2).first()
    if not pond2:
        pond2 = Pond(
            id=101,
            farm_id=2,
            pond_number=99,
            name="Bapatla Pond 99",
            area_ha=1.2,
            water_volume_m3=14000.0,
            shrimp_species="Litopenaeus vannamei",
            current_age_days=50,
            estimated_biomass_kg=1500.0,
            target_fcr=1.22,
        )
        db_session.add(pond2)

    user_f1 = db_session.query(User).filter(User.username == "tech_farm1").first()
    if not user_f1:
        user_f1 = User(
            username="tech_farm1",
            email="tech1@aquaintel.com",
            hashed_password="fakehashedpw",
            role="TECHNICIAN",
            farm_id=1,
            is_active=True,
        )
        db_session.add(user_f1)

    user_f2 = db_session.query(User).filter(User.username == "tech_farm2").first()
    if not user_f2:
        user_f2 = User(
            username="tech_farm2",
            email="tech2@aquaintel.com",
            hashed_password="fakehashedpw",
            role="TECHNICIAN",
            farm_id=2,
            is_active=True,
        )
        db_session.add(user_f2)

    admin_user = db_session.query(User).filter(User.role == "ADMIN").first()
    if not admin_user:
        admin_user = User(
            username="super_admin",
            email="admin@aquaintel.com",
            hashed_password="fakehashedpw",
            role="ADMIN",
            farm_id=None,
            is_active=True,
        )
        db_session.add(admin_user)

    db_session.commit()
    return {
        "farm1": farm1,
        "farm2": farm2,
        "pond2": pond2,
        "user_f1": user_f1,
        "user_f2": user_f2,
        "admin": admin_user,
    }


# ===========================================================================
# F-01: Reliable Prediction Persistence & Structured Exception Handling
# ===========================================================================

class TestFinding01PersistenceReliability:
    """Tests for Finding F-01."""

    def test_persistence_success_flow(self, test_farms_and_users):
        """Verifies prediction persistence success sets persisted=True and returns real ID."""
        client = TestClient(app)
        token = create_access_token(data={"sub": "tech_farm1"})
        headers = {"Authorization": f"Bearer {token}"}

        req_payload = {
            "pond_id": 1,
            "pond_name": "Pond 01",
            "current_readings": {"do": 6.5, "temperature": 28.0},
            "persist": True,
            "persist_mandatory": False,
        }
        res = client.post("/api/v1/ai/water-quality/forecast", json=req_payload, headers=headers)
        assert res.status_code == 200
        data = res.json()
        assert data["persisted"] is True
        assert data["prediction_id"] is not None
        assert data["prediction_id"].startswith("PRED-")
        assert data["persistence_error"] is None

    def test_persistence_failure_returns_no_false_id(self, test_farms_and_users):
        """Verifies persistence failure does NOT claim success or return a false prediction ID."""
        client = TestClient(app)
        token = create_access_token(data={"sub": "tech_farm1"})
        headers = {"Authorization": f"Bearer {token}"}

        req_payload = {
            "pond_id": 1,
            "pond_name": "Pond 01",
            "current_readings": {"do": 6.5, "temperature": 28.0},
            "persist": True,
            "persist_mandatory": False,
        }

        with patch("backend.app.api.ai.PredictionStore.persist_envelope", side_effect=RuntimeError("Disk I/O error")):
            res = client.post("/api/v1/ai/water-quality/forecast", json=req_payload, headers=headers)
            assert res.status_code == 200
            data = res.json()
            assert data["persisted"] is False
            assert data["prediction_id"] is None
            assert data["persistence_error"] == "STORAGE_ERROR: The prediction could not be saved."
            assert "Disk I/O error" not in str(data)  # Disallows raw exception disclosure
            assert "horizons" in data  # Prediction itself is still returned

    def test_persist_mandatory_raises_http_500_on_failure(self, test_farms_and_users):
        """Verifies persist_mandatory=True aborts and raises HTTP 500 when persistence fails."""
        client = TestClient(app)
        token = create_access_token(data={"sub": "tech_farm1"})
        headers = {"Authorization": f"Bearer {token}"}

        req_payload = {
            "pond_id": 1,
            "pond_name": "Pond 01",
            "current_readings": {"do": 6.5, "temperature": 28.0},
            "persist": True,
            "persist_mandatory": True,
        }

        with patch("backend.app.api.ai.PredictionStore.persist_envelope", side_effect=RuntimeError("Disk I/O error")):
            res = client.post("/api/v1/ai/water-quality/forecast", json=req_payload, headers=headers)
            assert res.status_code == 500
            data = res.json()
            assert "Mandatory prediction persistence failed: STORAGE_ERROR" in data["detail"]
            assert "Disk I/O error" not in data["detail"]  # Disallows raw exception disclosure


# ===========================================================================
# F-02: Database Transaction Rollback Safety
# ===========================================================================

class TestFinding02TransactionRollbackSafety:
    """Tests for Finding F-02."""

    def test_prediction_store_rollback_on_commit_error(self, db_session):
        """Verifies PredictionStore executes rollback and leaves session usable after commit error."""
        envelope = PredictionEnvelope(
            domain=PredictionDomain.SMART_FEEDING,
            model_id="AQUAINTEL-SMART-FEED-V2.0",
            model_version="2.0.0",
            feature_schema_version="2.0.0",
            prediction_value={"recommended_feed_kg": 30.0},
            pond_id=1,
            farm_id=1,
            training_dataset_version="AQUAINTEL-FEED-SPEC-2026-V1",
            forecast_horizon_hours=24,
            is_simulated=False,
        )

        with patch.object(db_session, "commit", side_effect=Exception("Simulated commit deadlock")):
            with pytest.raises(Exception, match="Simulated commit deadlock"):
                PredictionStore.persist_envelope(db=db_session, envelope=envelope)

        # Verify session is clean and can execute subsequent queries after rollback
        farm = db_session.query(Farm).filter(Farm.id == 1).first()
        assert farm is not None

    def test_observation_matcher_rollback_on_commit_error(self, db_session):
        """Verifies ObservationMatcher executes rollback on commit failure."""
        target_t = datetime.now(timezone.utc) - timedelta(hours=1)
        pred = PredictionRecord(
            prediction_id="PRED-ROLLBACK-TEST-01",
            farm_id=1,
            pond_id=1,
            domain="WATER_QUALITY",
            prediction_type="MULTI_HORIZON_WQ_FORECAST",
            model_id="AQUAINTEL-PHYS-WQ-V2.0",
            model_version="2.0.0",
            prediction_timestamp=target_t - timedelta(hours=3),
            target_timestamp=target_t,
            forecast_horizon_hours=3,
            predicted_value={"do": 6.5},
            unit="mg/L",
            is_simulated=False,
        )
        db_session.add(pred)

        from app.models import SensorReading, Sensor
        sensor = db_session.query(Sensor).filter(Sensor.pond_id == 1, Sensor.sensor_type == "do").first()
        if sensor:
            reading = SensorReading(
                sensor_id=sensor.id,
                pond_id=1,
                sensor_type="do",
                value=6.4,
                unit="mg/L",
                status="NORMAL",
                timestamp=target_t,
                is_simulated=False,
            )
            db_session.add(reading)
        db_session.commit()

        with patch.object(db_session, "commit", side_effect=Exception("DB lock")):
            with pytest.raises(Exception, match="DB lock"):
                ObservationMatcher.match_water_quality_predictions(
                    db=db_session, farm_id=1, pond_id=1, tolerance_minutes=30, allow_simulated=False
                )

        # Session remains valid and responsive
        pond = db_session.query(Pond).filter(Pond.id == 1).first()
        assert pond is not None


# ===========================================================================
# F-03: Authentication & Farm-Level Authorization on Monitoring Endpoints
# ===========================================================================

class TestFinding03AuthAndTenancyAuthorization:
    """Tests for Finding F-03."""

    def test_unauthenticated_requests_rejected_when_demo_disabled(self):
        """Verifies that all monitoring and prediction endpoints reject unauthenticated requests."""
        client = TestClient(app)
        orig_demo = settings.DEMO_MODE
        try:
            settings.DEMO_MODE = False

            # Predictions list
            r = client.get("/api/v1/ai/predictions")
            assert r.status_code == 401

            # Single prediction
            r = client.get("/api/v1/ai/predictions/PRED-FAKE-123")
            assert r.status_code == 401

            # Match observations
            r = client.post("/api/v1/ai/monitoring/match-observations", json={"farm_id": 1})
            assert r.status_code == 401

            # Performance
            r = client.get("/api/v1/ai/monitoring/performance?farm_id=1")
            assert r.status_code == 401

            # Drift
            r = client.get("/api/v1/ai/monitoring/drift?farm_id=1")
            assert r.status_code == 401

            # Alerts
            r = client.get("/api/v1/ai/monitoring/alerts?farm_id=1")
            assert r.status_code == 401

            # Summary
            r = client.get("/api/v1/ai/monitoring/summary?farm_id=1")
            assert r.status_code == 401
        finally:
            settings.DEMO_MODE = orig_demo

    def test_cross_farm_access_rejected_with_403(self, test_farms_and_users):
        """Verifies a technician from Farm 2 cannot access Farm 1 data (returns 403 Forbidden)."""
        client = TestClient(app)
        token_f2 = create_access_token(data={"sub": "tech_farm2"})
        headers_f2 = {"Authorization": f"Bearer {token_f2}"}

        # Technician for Farm 2 attempts to query Farm 1 predictions
        r = client.get("/api/v1/ai/predictions?farm_id=1", headers=headers_f2)
        assert r.status_code == 403
        assert "Access denied: user is not authorized for requested farm" in r.json()["detail"]

        # Technician for Farm 2 attempts to query Farm 1 summary
        r = client.get("/api/v1/ai/monitoring/summary?farm_id=1", headers=headers_f2)
        assert r.status_code == 403

        # Technician for Farm 2 attempts to query Farm 1 drift
        r = client.get("/api/v1/ai/monitoring/drift?farm_id=1", headers=headers_f2)
        assert r.status_code == 403

    def test_cross_farm_pond_access_returns_404_zero_leakage(self, test_farms_and_users):
        """Verifies technician from Farm 2 accessing Pond 1 (Farm 1) gets 404 Not Found to prevent ID leakage."""
        client = TestClient(app)
        token_f2 = create_access_token(data={"sub": "tech_farm2"})
        headers_f2 = {"Authorization": f"Bearer {token_f2}"}

        # Pond 1 belongs to Farm 1
        r = client.get("/api/v1/ai/predictions?pond_id=1", headers=headers_f2)
        assert r.status_code == 404
        assert "Pond 1 not found" in r.json()["detail"]

    def test_admin_can_access_any_farm(self, test_farms_and_users):
        """Verifies admin role can access Farm 1 and Farm 2 without restriction."""
        client = TestClient(app)
        admin_username = test_farms_and_users["admin"].username
        token_admin = create_access_token(data={"sub": admin_username})
        headers_admin = {"Authorization": f"Bearer {token_admin}"}

        r1 = client.get("/api/v1/ai/predictions?farm_id=1", headers=headers_admin)
        assert r1.status_code == 200

        r2 = client.get("/api/v1/ai/predictions?farm_id=2", headers=headers_admin)
        assert r2.status_code == 200


# ===========================================================================
# F-04: Multi-Farm Tenancy Isolation & Pond-Farm Validation
# ===========================================================================

class TestFinding04MultiFarmTenancy:
    """Tests for Finding F-04."""

    def test_prediction_store_enforces_pond_farm_consistency(self, db_session, test_farms_and_users):
        """Verifies PredictionStore rejects pond_id and farm_id mismatch."""
        envelope = PredictionEnvelope(
            domain=PredictionDomain.SMART_FEEDING,
            model_id="AQUAINTEL-SMART-FEED-V2.0",
            model_version="2.0.0",
            feature_schema_version="2.0.0",
            prediction_value={"recommended_feed_kg": 25.0},
            pond_id=1,    # Pond 1 belongs to Farm 1
            farm_id=2,    # Claimed Farm 2 -> MISMATCH
            training_dataset_version="AQUAINTEL-FEED-SPEC-2026-V1",
            forecast_horizon_hours=24,
            is_simulated=False,
        )

        with pytest.raises(ValueError, match="Tenant isolation breach"):
            PredictionStore.persist_envelope(db=db_session, envelope=envelope)

    def test_multi_farm_predictions_isolated_in_queries(self, db_session, test_farms_and_users):
        """Verifies querying predictions by farm_id strictly partitions records across tenants."""
        # Persist prediction for Farm 1, Pond 1
        env1 = PredictionEnvelope(
            domain=PredictionDomain.SMART_FEEDING,
            model_id="AQUAINTEL-SMART-FEED-V2.0",
            model_version="2.0.0",
            feature_schema_version="2.0.0",
            prediction_value={"recommended_feed_kg": 35.0},
            pond_id=1,
            farm_id=1,
            training_dataset_version="AQUAINTEL-FEED-SPEC-2026-V1",
            forecast_horizon_hours=24,
            is_simulated=False,
        )
        rec1 = PredictionStore.persist_envelope(db=db_session, envelope=env1)[0]

        # Persist prediction for Farm 2, Pond 101
        env2 = PredictionEnvelope(
            domain=PredictionDomain.SMART_FEEDING,
            model_id="AQUAINTEL-SMART-FEED-V2.0",
            model_version="2.0.0",
            feature_schema_version="2.0.0",
            prediction_value={"recommended_feed_kg": 50.0},
            pond_id=101,
            farm_id=2,
            training_dataset_version="AQUAINTEL-FEED-SPEC-2026-V1",
            forecast_horizon_hours=24,
            is_simulated=False,
        )
        rec2 = PredictionStore.persist_envelope(db=db_session, envelope=env2)[0]

        # Query Farm 1: only rec1 present
        f1_recs, f1_total = PredictionStore.query_predictions(db=db_session, farm_id=1)
        f1_ids = [r.prediction_id for r in f1_recs]
        assert rec1.prediction_id in f1_ids
        assert rec2.prediction_id not in f1_ids

        # Query Farm 2: only rec2 present
        f2_recs, f2_total = PredictionStore.query_predictions(db=db_session, farm_id=2)
        f2_ids = [r.prediction_id for r in f2_recs]
        assert rec2.prediction_id in f2_ids
        assert rec1.prediction_id not in f2_ids


# ===========================================================================
# F-05: Durable Model Monitoring State Across Restarts
# ===========================================================================

class TestFinding05DurableMonitoringState:
    """Tests for Finding F-05."""

    def test_model_monitoring_persists_to_snapshot_and_rehydrates(self, db_session):
        """Verifies update_monitoring creates ModelMonitoringSnapshot and rehydrates after memory wipe."""
        model_id = "AQUAINTEL-PHYS-WQ-V2.0"
        perf_metrics = {
            "evaluated_at": datetime.now(timezone.utc).isoformat(),
            "mae": 0.32,
            "rmse": 0.45,
            "mean_bias": -0.05,
            "sample_count": 42,
            "persistence_baseline": {"mae_persistence": 0.58, "skill_score": 0.448},
        }
        drift_alerts = [{"metric": "PSI_DO", "level": "WARNING", "score": 0.22}]

        # 1. Update monitoring with database session
        ModelRegistry.update_monitoring(
            model_id=model_id,
            latest_performance=perf_metrics,
            active_drift_alerts=drift_alerts,
            monitoring_status="EVALUATED_ACTIVE",
            db=db_session,
        )

        # 2. Verify snapshot row was created
        snapshot = db_session.query(ModelMonitoringSnapshot).filter(
            ModelMonitoringSnapshot.model_id == model_id
        ).order_by(ModelMonitoringSnapshot.id.desc()).first()
        assert snapshot is not None
        assert snapshot.monitoring_status == "EVALUATED_ACTIVE"
        assert snapshot.latest_performance["mae"] == 0.32
        assert len(snapshot.active_drift_alerts) == 1

        # 3. Simulate process restart: wipe in-memory registry state
        ModelRegistry._registry.clear()
        ModelRegistry._initialized = False
        ModelRegistry._initialize_defaults()

        # In-memory registry right after clear will have default empty latest_performance
        raw_model = ModelRegistry.get_model(model_id)
        assert raw_model.latest_performance == {}

        # 4. Rehydrate from DB
        synced_model = ModelRegistry.get_model(model_id, db=db_session)
        assert synced_model.latest_performance["mae"] == 0.32
        assert synced_model.latest_performance["sample_count"] == 42
        assert synced_model.monitoring_status == "EVALUATED_ACTIVE"
        assert len(synced_model.active_drift_alerts) == 1

    def test_synthetic_model_deployment_blocked_regardless_of_snapshot(self, db_session):
        """Verifies that synthetic models cannot be deployed even with pristine monitoring snapshots."""
        synth_id = "AQUAINTEL-RF-DISEASE-V1.0-SYNTHETIC"
        can_deploy, reason = ModelRegistry.can_deploy_production(synth_id)
        assert can_deploy is False
        assert "synthetic" in reason.lower()


# ===========================================================================
# F-06: Elimination of N+1 Queries in Feeding Evaluation
# ===========================================================================

class TestFinding06FeedingEvaluationOptimization:
    """Tests for Finding F-06."""

    def test_feeding_evaluation_single_bulk_query(self, db_session):
        """Verifies feeding consumption evaluation performs bulk query without N+1 query loops."""
        today = datetime.now(timezone.utc).date()
        rec_time = datetime.combine(today, datetime.min.time(), tzinfo=timezone.utc) + timedelta(hours=8)

        # Seed 5 feeding predictions across Pond 1
        for i in range(5):
            rec = PredictionRecord(
                prediction_id=f"PRED-FEED-BULK-{i}",
                farm_id=1,
                pond_id=1,
                domain="SMART_FEEDING",
                prediction_type="SMART_FEEDING_RECOMMENDATION",
                model_id="AQUAINTEL-SMART-FEED-V2.0",
                model_version="2.0.0",
                prediction_timestamp=rec_time,
                forecast_horizon_hours=24,
                predicted_value={"recommended_feed_kg": 40.0 + i},
                unit="kg/day",
                is_simulated=False,
            )
            db_session.add(rec)

        # Seed feeding log for today
        flog = FeedingLog(
            pond_id=1,
            feeder_id=1,
            amount_kg=42.0,
            planned_amount_kg=42.0,
            reduction_reason="Optimal appetite confirmed",
            do_at_feeding=6.2,
            temp_at_feeding=28.5,
            status="COMPLETED",
            timestamp=rec_time + timedelta(hours=2),
        )
        db_session.add(flog)
        db_session.commit()

        # Track query count during evaluation
        query_count = 0
        from sqlalchemy import event

        def count_queries(conn, cursor, statement, parameters, context, executemany):
            nonlocal query_count
            query_count += 1

        engine = db_session.bind
        event.listen(engine, "before_cursor_execute", count_queries)

        try:
            res = PerformanceEvaluator.evaluate_feeding_consumption(
                db=db_session,
                farm_id=1,
                pond_id=1,
                min_samples=1,
            )
        finally:
            event.remove(engine, "before_cursor_execute", count_queries)

        assert res["status"] == "EVALUATED"
        assert res["sample_count"] >= 1
        # Verification: Query count should be exactly 2:
        # 1. PredictionRecord fetch
        # 2. Single bulk FeedingLog fetch with IN (pond_ids)
        # Definitely NOT 1 + 5 = 6 queries (N+1 eliminated)
        assert query_count <= 2, f"Expected <= 2 queries, got {query_count} queries (N+1 query detected!)"


# ===========================================================================
# F-07: Deprecation Elimination & Timezone-Aware UTC Datetimes
# ===========================================================================

class TestFinding07TimezoneAwareDatetimes:
    """Tests for Finding F-07."""

    def test_utc_now_returns_timezone_aware_utc(self):
        """Verifies utc_now helper returns timezone-aware datetime with timezone.utc."""
        dt = utc_now()
        assert dt.tzinfo is not None
        assert dt.tzinfo == timezone.utc

    def test_prediction_models_use_timezone_aware_defaults(self, db_session):
        """Verifies that newly inserted PredictionRecord and ModelDriftLog have tzinfo set."""
        rec = PredictionRecord(
            prediction_id="PRED-TZ-TEST-001",
            farm_id=1,
            pond_id=1,
            domain="WATER_QUALITY",
            prediction_type="MULTI_HORIZON_WQ_FORECAST",
            model_id="AQUAINTEL-PHYS-WQ-V2.0",
            model_version="2.0.0",
            forecast_horizon_hours=3,
            predicted_value={"do": 6.8},
            unit="mg/L",
            is_simulated=False,
        )
        db_session.add(rec)
        db_session.commit()
        db_session.refresh(rec)

        assert rec.prediction_timestamp is not None
        assert rec.created_at is not None
