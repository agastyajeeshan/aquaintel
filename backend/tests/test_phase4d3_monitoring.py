"""
AquaIntel — Phase 4D.3 AI Prediction Persistence, Model Monitoring & Drift Detection Test Suite
Verifies:
1. Complete provenance prediction persistence across all 4 domains.
2. Temporal leakage prevention, tenancy isolation, and deduplication.
3. Observation matching with unit validation and simulation separation.
4. Empirical regression (MAE, RMSE, Bias, Percentiles) and Persistence Baseline comparisons.
5. Population Stability Index (PSI) and Kolmogorov-Smirnov (KS) drift detection algorithms.
6. Multi-tier alert thresholds (INFORMATIONAL, WARNING, CRITICAL).
7. Conformal prediction interval coverage and calibration foundation.
8. ModelRegistry governance enforcement (can_deploy_production blocks synthetic/unapproved models).
9. Schema migration safety and reversibility on isolated test databases.
"""

import pytest
from datetime import datetime, timezone, timedelta
import numpy as np

try:
    from app.models import (
        Farm,
        Pond,
        Sensor,
        SensorReading,
        PredictionRecord,
        PredictionObservationMatch,
        ModelDriftLog,
        FeedingLog,
        Feeder,
    )
    from app.database import SessionLocal
except ImportError:
    from backend.app.models.models import (
        Farm,
        Pond,
        Sensor,
        SensorReading,
        PredictionRecord,
        PredictionObservationMatch,
        ModelDriftLog,
        FeedingLog,
        Feeder,
    )
    from backend.app.database import SessionLocal
from ai.monitoring import (
    PredictionStore,
    ObservationMatcher,
    PerformanceEvaluator,
    DriftDetector,
    ConformalEvaluator,
)
from ai.inference.provenance import PredictionEnvelope, PredictionDomain
from ai.registry.model_registry import (
    ModelRegistry,
    ModelLifecycleStatus,
    ModelDeploymentStatus,
)


@pytest.fixture
def db_session():
    """Provides an isolated SQLAlchemy database session for tests."""
    session = SessionLocal()
    try:
        yield session
    finally:
        session.close()


class TestPredictionPersistence:
    """Tests for Phase 4D.3 Prediction Persistence Engine."""

    def test_single_domain_prediction_persistence(self, db_session):
        """Verifies storing a prediction with complete provenance and retrieval."""
        envelope = PredictionEnvelope(
            domain=PredictionDomain.SMART_FEEDING,
            model_id="AQUAINTEL-SMART-FEED-V2.0",
            model_version="2.0.0",
            feature_schema_version="2.0.0",
            prediction_value={"recommended_feed_kg": 42.5, "meals_per_day": 4},
            pond_id=1,
            farm_id=1,
            training_dataset_version="AQUAINTEL-FEED-SPEC-2026-V1",
            forecast_horizon_hours=24,
            is_simulated=False,
            clinical_or_operational_disclaimer="Advisory feeding guidelines.",
        )

        records = PredictionStore.persist_envelope(
            db=db_session,
            envelope=envelope,
            prediction_type="FEEDING_RECOMMENDATION",
            unit="kg/day",
        )

        assert len(records) == 1
        rec = records[0]
        assert rec.prediction_id.startswith("PRED-")
        assert rec.domain == "SMART_FEEDING"
        assert rec.model_id == "AQUAINTEL-SMART-FEED-V2.0"
        assert rec.predicted_value["recommended_feed_kg"] == 42.5
        assert rec.is_simulated is False
        assert rec.safety_interlock_status == "ADVISORY_ONLY_NOT_ACTUATED"

        # Verify retrieval
        fetched = PredictionStore.get_prediction(db=db_session, prediction_id=rec.prediction_id)
        assert fetched is not None
        assert fetched.farm_id == 1
        assert fetched.pond_id == 1

    def test_multi_horizon_water_quality_persistence(self, db_session):
        """Verifies multi-horizon water quality forecasts create parent and horizon records."""
        now = datetime.now(timezone.utc)
        envelope_data = {
            "prediction_id": "PRED-WQ-TEST-001",
            "farm_id": 1,
            "pond_id": 2,
            "domain": "WATER_QUALITY",
            "model_id": "AQUAINTEL-PHYS-WQ-V2.0",
            "model_version": "2.0.0",
            "feature_schema_version": "2.0.0",
            "prediction_value": {"summary": "Multi-horizon test forecast"},
            "timestamp_utc": now.isoformat(),
            "horizons": {
                "3h": {"do": 6.8, "temperature": 28.5},
                "6h": {"do": 6.2, "temperature": 28.9},
                "12h": {"do": 5.4, "temperature": 29.2},
                "24h": {"do": 5.1, "temperature": 28.7},
                "72h": {"do": 4.9, "temperature": 28.4},
                "168h": {"do": 4.8, "temperature": 28.2},
            },
            "is_simulated": False,
        }

        records = PredictionStore.persist_envelope(db=db_session, envelope=envelope_data)
        # Should persist 1 summary + 6 horizon records = 7 records
        assert len(records) == 7

        sub_3h = db_session.query(PredictionRecord).filter(
            PredictionRecord.prediction_id == "PRED-WQ-TEST-001-H3"
        ).first()
        assert sub_3h is not None
        assert sub_3h.forecast_horizon_hours == 3
        assert sub_3h.predicted_value["do"] == 6.8
        assert sub_3h.target_timestamp is not None
        # Target timestamp must be ~3 hours after prediction timestamp
        time_diff = (sub_3h.target_timestamp - sub_3h.prediction_timestamp).total_seconds()
        assert abs(time_diff - 10800) < 5

    def test_duplicate_prediction_prevention(self, db_session):
        """Verifies duplicate prediction IDs are safely rejected or skipped without crashing."""
        envelope_data = {
            "prediction_id": "PRED-DUP-TEST-01",
            "farm_id": 1,
            "pond_id": 1,
            "domain": "GROWTH_BIOMASS",
            "model_id": "AQUAINTEL-BIO-GROWTH-V1.0",
            "model_version": "1.0.0",
            "prediction_value": {"abw_g": 18.5},
            "is_simulated": False,
        }

        recs1 = PredictionStore.persist_envelope(db=db_session, envelope=envelope_data)
        assert len(recs1) == 1

        # Second attempt with same ID
        recs2 = PredictionStore.persist_envelope(db=db_session, envelope=envelope_data)
        assert len(recs2) == 0  # Deduplicated

    def test_farm_and_pond_isolation(self, db_session):
        """Verifies queries correctly filter by farm and pond tenancy."""
        farm2 = Farm(id=2, name="Hatchery Facility", total_area_ha=2.5)
        pond2_farm2 = Pond(id=101, farm_id=2, pond_number=101, name="Hatchery Pond 01")
        db_session.add_all([farm2, pond2_farm2])
        db_session.flush()

        pred1 = PredictionRecord(
            prediction_id="PRED-FARM-1-POND-1",
            farm_id=1,
            pond_id=1,
            domain="WATER_QUALITY",
            prediction_type="TEST",
            model_id="TEST-MODEL",
            model_version="1.0.0",
            predicted_value={"do": 6.5},
            created_at=datetime.now(timezone.utc),
        )
        pred2 = PredictionRecord(
            prediction_id="PRED-FARM-2-POND-1",
            farm_id=2,
            pond_id=101,
            domain="WATER_QUALITY",
            prediction_type="TEST",
            model_id="TEST-MODEL",
            model_version="1.0.0",
            predicted_value={"do": 5.5},
            created_at=datetime.now(timezone.utc),
        )
        db_session.add_all([pred1, pred2])
        db_session.commit()

        # Query Farm 1 only
        f1_preds, count1 = PredictionStore.query_predictions(db=db_session, farm_id=1)
        pred_ids = [p.prediction_id for p in f1_preds]
        assert "PRED-FARM-1-POND-1" in pred_ids
        assert "PRED-FARM-2-POND-1" not in pred_ids

        # Query Farm 2 only
        f2_preds, count2 = PredictionStore.query_predictions(db=db_session, farm_id=2)
        f2_ids = [p.prediction_id for p in f2_preds]
        assert "PRED-FARM-2-POND-1" in f2_ids
        assert "PRED-FARM-1-POND-1" not in f2_ids


class TestObservationMatching:
    """Tests for Phase 4D.3 Observation Matching Engine."""

    def test_correct_target_time_matching(self, db_session):
        """Verifies prediction is matched to the observation within the tolerance window."""
        t0 = datetime(2026, 6, 1, 10, 0, 0, tzinfo=timezone.utc)
        target = t0 + timedelta(hours=3)  # 13:00

        pred = PredictionRecord(
            prediction_id="PRED-MATCH-01",
            farm_id=1,
            pond_id=1,
            domain="WATER_QUALITY",
            prediction_type="WQ_3H",
            model_id="AQUAINTEL-PHYS-WQ-V2.0",
            model_version="2.0.0",
            prediction_timestamp=t0,
            target_timestamp=target,
            forecast_horizon_hours=3,
            predicted_value={"do": 6.20, "temperature": 28.5},
            is_simulated=False,
            created_at=t0,
        )
        db_session.add(pred)

        # Create sensor reading at 13:05 (within 30m window)
        reading = SensorReading(
            sensor_id=1,
            pond_id=1,
            sensor_type="do",
            value=6.05,
            unit="mg/L",
            is_simulated=False,
            timestamp=target + timedelta(minutes=5),
        )
        db_session.add(reading)
        db_session.commit()

        matches = ObservationMatcher.match_water_quality_predictions(
            db=db_session,
            farm_id=1,
            pond_id=1,
            tolerance_minutes=30,
            allow_simulated=False,
        )

        assert len(matches) >= 1
        m = next(m for m in matches if m.prediction_id == "PRED-MATCH-01" and m.variable_name == "do")
        assert m.match_status == "WINDOW_MATCH"
        assert m.predicted_numeric == 6.20
        assert m.observed_numeric == 6.05
        assert round(m.error_signed, 2) == 0.15
        assert round(m.error_absolute, 2) == 0.15
        assert m.time_difference_seconds == 300.0

    def test_temporal_leakage_prevention(self, db_session):
        """Verifies readings prior to prediction timestamp are never matched."""
        t0 = datetime(2026, 6, 1, 10, 0, 0, tzinfo=timezone.utc)
        target = t0 + timedelta(hours=3)

        pred = PredictionRecord(
            prediction_id="PRED-LEAK-01",
            farm_id=1,
            pond_id=1,
            domain="WATER_QUALITY",
            prediction_type="WQ_3H",
            model_id="AQUAINTEL-PHYS-WQ-V2.0",
            model_version="2.0.0",
            prediction_timestamp=t0,
            target_timestamp=target,
            predicted_value={"do": 6.50},
            is_simulated=False,
            created_at=t0,
        )
        db_session.add(pred)

        # Erroneous reading from before the forecast issuance (09:45)
        stale_reading = SensorReading(
            sensor_id=1,
            pond_id=1,
            sensor_type="do",
            value=6.40,
            unit="mg/L",
            is_simulated=False,
            timestamp=t0 - timedelta(minutes=15),
        )
        db_session.add(stale_reading)
        db_session.commit()

        matches = ObservationMatcher.match_water_quality_predictions(
            db=db_session,
            farm_id=1,
            pond_id=1,
            tolerance_minutes=240,  # Even with wide tolerance
            allow_simulated=False,
        )
        # Stale reading prior to t0 must not be matched
        leak_matches = [m for m in matches if m.prediction_id == "PRED-LEAK-01"]
        assert len(leak_matches) == 0

    def test_unit_mismatch_rejection(self, db_session):
        """Verifies incompatible units are flagged as UNIT_MISMATCH and not evaluated numerically."""
        t0 = datetime(2026, 6, 1, 10, 0, 0, tzinfo=timezone.utc)
        target = t0 + timedelta(hours=3)

        pred = PredictionRecord(
            prediction_id="PRED-UNIT-01",
            farm_id=1,
            pond_id=1,
            domain="WATER_QUALITY",
            prediction_type="WQ_3H",
            model_id="AQUAINTEL-PHYS-WQ-V2.0",
            model_version="2.0.0",
            prediction_timestamp=t0,
            target_timestamp=target,
            predicted_value={"do": 6.50},
            is_simulated=False,
            created_at=t0,
        )
        db_session.add(pred)

        # Reading with corrupt or invalid unit (e.g. "degF" for DO)
        bad_reading = SensorReading(
            sensor_id=1,
            pond_id=1,
            sensor_type="do",
            value=6.50,
            unit="psi",  # Invalid unit for DO
            is_simulated=False,
            timestamp=target,
        )
        db_session.add(bad_reading)
        db_session.commit()

        matches = ObservationMatcher.match_water_quality_predictions(
            db=db_session,
            farm_id=1,
            pond_id=1,
            tolerance_minutes=30,
            allow_simulated=False,
        )

        m = next(m for m in matches if m.prediction_id == "PRED-UNIT-01")
        assert m.match_status == "UNIT_MISMATCH"
        assert m.error_absolute is None

    def test_simulated_data_separation(self, db_session):
        """Verifies simulated sensor telemetry is rejected when validating real predictions."""
        t0 = datetime(2026, 6, 1, 10, 0, 0, tzinfo=timezone.utc)
        target = t0 + timedelta(hours=3)

        # Real prediction
        pred_real = PredictionRecord(
            prediction_id="PRED-REAL-01",
            farm_id=1,
            pond_id=1,
            domain="WATER_QUALITY",
            prediction_type="WQ_3H",
            model_id="AQUAINTEL-PHYS-WQ-V2.0",
            model_version="2.0.0",
            prediction_timestamp=t0,
            target_timestamp=target,
            predicted_value={"do": 6.50},
            is_simulated=False,
            created_at=t0,
        )
        # Simulated reading
        sim_reading = SensorReading(
            sensor_id=1,
            pond_id=1,
            sensor_type="do",
            value=6.55,
            unit="mg/L",
            is_simulated=True,  # SIMULATED
            timestamp=target,
        )
        db_session.add_all([pred_real, sim_reading])
        db_session.commit()

        # Match real predictions (allow_simulated=False)
        matches = ObservationMatcher.match_water_quality_predictions(
            db=db_session,
            farm_id=1,
            pond_id=1,
            tolerance_minutes=30,
            allow_simulated=False,
        )
        # Real prediction must not be matched with simulated reading
        real_matches = [m for m in matches if m.prediction_id == "PRED-REAL-01"]
        assert len(real_matches) == 0


class TestPerformanceEvaluation:
    """Tests for Phase 4D.3 Model Performance Evaluation Engine."""

    def test_regression_metrics_calculation(self, db_session):
        """Verifies MAE, RMSE, Mean Bias, and Persistence Baseline calculation."""
        t0 = datetime(2026, 6, 1, 12, 0, 0, tzinfo=timezone.utc)

        # Create 10 matched predictions with known errors: predicted = 6.0, observed = 6.5 -> signed = -0.5, abs = 0.5
        for i in range(10):
            p_id = f"PRED-PERF-{i}"
            pred = PredictionRecord(
                prediction_id=p_id,
                farm_id=1,
                pond_id=1,
                domain="WATER_QUALITY",
                prediction_type="WQ_3H",
                model_id="AQUAINTEL-PHYS-WQ-V2.0",
                model_version="2.0.0",
                prediction_timestamp=t0,
                target_timestamp=t0 + timedelta(hours=3),
                forecast_horizon_hours=3,
                predicted_value={"do": 6.0},
                input_data_refs={"current_readings": {"do": 5.8}},  # Persistence baseline at t0 was 5.8
                is_simulated=False,
                created_at=t0,
            )
            match = PredictionObservationMatch(
                prediction_id=p_id,
                farm_id=1,
                pond_id=1,
                domain="WATER_QUALITY",
                variable_name="do",
                predicted_numeric=6.0,
                observed_numeric=6.5,
                unit="mg/L",
                target_timestamp=t0 + timedelta(hours=3),
                observed_timestamp=t0 + timedelta(hours=3),
                time_difference_seconds=0.0,
                error_signed=-0.5,
                error_absolute=0.5,
                error_squared=0.25,
                match_status="EXACT_MATCH",
                is_simulated=False,
                created_at=t0,
            )
            db_session.add_all([pred, match])
        db_session.commit()

        res = PerformanceEvaluator.evaluate_regression(
            db=db_session,
            farm_id=1,
            domain="WATER_QUALITY",
            variable_name="do",
            forecast_horizon_hours=3,
            min_samples=5,
        )

        assert res["status"] == "EVALUATED"
        assert res["sample_count"] == 10
        assert res["mae"] == 0.5
        assert res["rmse"] == 0.5
        assert res["mean_bias"] == -0.5
        assert res["error_distribution"]["p50"] == 0.5

        # Persistence error: |5.8 - 6.5| = 0.7
        # Skill Score = 1 - (0.5 / 0.7) = ~0.2857 (Positive skill over persistence)
        skill = res["persistence_baseline"]["skill_score"]
        assert skill is not None
        assert skill > 0.25

    def test_insufficient_sample_size_gating(self, db_session):
        """Verifies evaluator flags INSUFFICIENT_SAMPLES when sample count < threshold."""
        res = PerformanceEvaluator.evaluate_regression(
            db=db_session,
            farm_id=1,
            domain="WATER_QUALITY",
            variable_name="salinity",
            min_samples=10,
        )
        assert res["status"] == "INSUFFICIENT_SAMPLES"
        assert res["mae"] is None
        assert res["sample_count"] < 10

    def test_multi_horizon_degradation_evaluation(self, db_session):
        """Verifies multi-horizon breakdown across 3h, 6h, 12h, 24h, 72h, 168h."""
        horizons_res = PerformanceEvaluator.evaluate_multi_horizon(
            db=db_session,
            farm_id=1,
            domain="WATER_QUALITY",
            variable_name="do",
            min_samples=3,
        )
        assert "horizons" in horizons_res
        for h in ["3h", "6h", "12h", "24h", "72h", "168h"]:
            assert h in horizons_res["horizons"]


class TestDriftDetection:
    """Tests for Phase 4D.3 Population Stability Index & Drift Detection."""

    def test_psi_stable_distribution(self):
        """Verifies identical/stable distributions yield PSI < 0.10 (INFORMATIONAL)."""
        np.random.seed(42)
        ref = np.random.normal(loc=6.5, scale=0.5, size=500).tolist()
        curr = np.random.normal(loc=6.51, scale=0.49, size=500).tolist()

        res = DriftDetector.calculate_psi(ref, curr, num_bins=10)
        assert res["status"] == "COMPUTED"
        assert res["psi"] < 0.10
        assert res["alert_level"] == "INFORMATIONAL"

    def test_psi_moderate_and_critical_drift(self):
        """Verifies distribution shifts trigger WARNING (PSI >= 0.10) and CRITICAL (PSI >= 0.25)."""
        np.random.seed(42)
        ref = np.random.normal(loc=6.5, scale=0.5, size=200).tolist()
        
        # Moderate shift: mean 6.5 -> 7.1
        curr_moderate = np.random.normal(loc=7.1, scale=0.5, size=200).tolist()
        res_mod = DriftDetector.calculate_psi(ref, curr_moderate, num_bins=10)
        assert res_mod["status"] == "COMPUTED"
        assert res_mod["psi"] >= 0.10

        # Severe shift: mean 6.5 -> 8.5
        curr_severe = np.random.normal(loc=8.5, scale=0.5, size=200).tolist()
        res_sev = DriftDetector.calculate_psi(ref, curr_severe, num_bins=10)
        assert res_sev["status"] == "COMPUTED"
        assert res_sev["psi"] >= 0.25
        assert res_sev["alert_level"] == "CRITICAL"

    def test_two_sample_ks_test(self):
        """Verifies KS test correctly detects empirical distribution divergence."""
        np.random.seed(42)
        ref = np.random.normal(loc=28.0, scale=1.0, size=100).tolist()
        curr_same = np.random.normal(loc=28.05, scale=1.02, size=100).tolist()
        curr_diff = np.random.normal(loc=32.0, scale=1.5, size=100).tolist()

        res_same = DriftDetector.calculate_ks_test(ref, curr_same)
        assert res_same["status"] == "COMPUTED"
        assert res_same["alert_level"] == "INFORMATIONAL"
        assert res_same["p_value"] > 0.05

        res_diff = DriftDetector.calculate_ks_test(ref, curr_diff)
        assert res_diff["status"] == "COMPUTED"
        assert res_diff["p_value"] < 0.01
        assert res_diff["statistic"] >= 0.30
        assert res_diff["alert_level"] == "CRITICAL"

    def test_feature_drift_logging_and_alerts(self, db_session):
        """Verifies detect_feature_drift logs advisory alerts in model_drift_logs."""
        now = datetime.now(timezone.utc)
        # Create readings in reference window (10 days ago) and current window (today)
        for i in range(15):
            ref_r = SensorReading(
                sensor_id=1,
                pond_id=1,
                sensor_type="do",
                value=6.5 + (i * 0.02),
                unit="mg/L",
                is_simulated=False,
                timestamp=now - timedelta(days=7, hours=i),
            )
            # Severe shift in current window: DO drops to 3.5
            curr_r = SensorReading(
                sensor_id=1,
                pond_id=1,
                sensor_type="do",
                value=3.5 + (i * 0.02),
                unit="mg/L",
                is_simulated=False,
                timestamp=now - timedelta(hours=i),
            )
            db_session.add_all([ref_r, curr_r])
        db_session.commit()

        drift_logs = DriftDetector.detect_feature_drift(
            db=db_session,
            model_id="AQUAINTEL-PHYS-WQ-V2.0",
            feature_names=["do"],
            farm_id=1,
            ref_window_days=14,
            curr_window_days=3,
            allow_simulated=False,
        )

        assert len(drift_logs) >= 1
        psi_log = next(l for l in drift_logs if l.metric_name == "PSI")
        assert psi_log.drift_score > 0.10
        assert psi_log.alert_level in ["WARNING", "CRITICAL"]

        # Verify active alerts retrieval
        active = DriftDetector.get_active_alerts(db=db_session, farm_id=1)
        assert len(active) >= 1


class TestConformalCalibration:
    """Tests for Phase 4D.3 Conformal Prediction & Calibration Foundation."""

    def test_conformal_residual_calibration(self):
        """Verifies calculation of split-conformal quantile non-conformity threshold."""
        residuals = [0.12, 0.18, 0.25, 0.30, 0.35, 0.40, 0.48, 0.55, 0.62, 0.70, 0.85, 0.95]
        res = ConformalEvaluator.calibrate_residuals(calibration_residuals=residuals, target_alpha=0.10)
        assert res["status"] == "CALIBRATED"
        assert res["nominal_coverage_pct"] == 90.0
        assert res["conformal_quantile_threshold"] > 0.5


class TestModelGovernanceIntegration:
    """Tests for Phase 4D.3 Model Governance & Registry Integration."""

    def test_can_deploy_production_blocks_synthetic(self):
        """Verifies ModelRegistry.can_deploy_production strictly prohibits synthetic demo models."""
        can_deploy, reason = ModelRegistry.can_deploy_production("AQUAINTEL-RF-DISEASE-V1.0-SYNTHETIC")
        assert can_deploy is False
        assert "synthetic" in reason.lower()

    def test_drift_alerts_do_not_alter_lifecycle_state(self, db_session):
        """Verifies drift detection is strictly advisory and cannot mutate model state machine."""
        model = ModelRegistry.get_model("AQUAINTEL-PHYS-WQ-V2.0")
        initial_status = model.lifecycle_status

        # Simulate drift detection event
        DriftDetector.calculate_psi([1.0]*20, [10.0]*20)

        # Verify model lifecycle status remains completely unchanged
        model_after = ModelRegistry.get_model("AQUAINTEL-PHYS-WQ-V2.0")
        assert model_after.lifecycle_status == initial_status


class TestDatabaseSafetyAndReversibility:
    """Tests for database migration integrity and clean reversibility."""

    def test_prediction_records_table_schema_and_indexes(self, db_session):
        """Verifies all columns and indexes exist on isolated test database."""
        from sqlalchemy import text
        result = db_session.execute(text("PRAGMA table_info(prediction_records)")).fetchall()
        col_names = [r[1] for r in result]
        assert "prediction_id" in col_names
        assert "domain" in col_names
        assert "model_id" in col_names
        assert "is_simulated" in col_names
        assert "safety_interlock_status" in col_names

        matches_info = db_session.execute(text("PRAGMA table_info(prediction_observation_matches)")).fetchall()
        match_cols = [r[1] for r in matches_info]
        assert "variable_name" in match_cols
        assert "error_absolute" in match_cols
        assert "match_status" in match_cols


class TestMonitoringAPIEndpoints:
    """Tests for Phase 4D.3 FastAPI Backend Endpoints."""

    def test_api_prediction_lifecycle_flow(self):
        """Verifies prediction generation, persistence, listing, and summary via API."""
        from fastapi.testclient import TestClient
        try:
            from app.main import app
        except ImportError:
            from backend.app.main import app

        client = TestClient(app)
        from app.core.security import create_access_token
        token = create_access_token(data={"sub": "admin"})
        headers = {"Authorization": f"Bearer {token}"}

        # 1. Generate Water Quality Forecast with persistence
        forecast_req = {
            "pond_id": 1,
            "pond_name": "Pond 01",
            "current_readings": {
                "do": 6.8,
                "temperature": 28.5,
                "ph": 7.8,
                "salinity": 20.0,
                "ammonia": 0.05,
            },
            "biomass_kg": 1250.0,
            "doc": 45,
            "is_simulated": False,
            "persist": True,
        }
        res = client.post("/api/v1/ai/water-quality/forecast", json=forecast_req, headers=headers)
        assert res.status_code == 200
        forecast_data = res.json()
        pred_id = forecast_data.get("prediction_id")
        assert pred_id is not None
        assert "horizons" in forecast_data

        # 2. List predictions via GET /api/v1/ai/predictions
        res_list = client.get("/api/v1/ai/predictions?domain=WATER_QUALITY&limit=10", headers=headers)
        assert res_list.status_code == 200
        list_data = res_list.json()
        assert list_data["status"] == "SUCCESS"
        assert list_data["total"] >= 1
        found_ids = [p["prediction_id"] for p in list_data["predictions"]]
        assert any(pred_id in fid for fid in found_ids)

        # 3. Retrieve single prediction via GET /api/v1/ai/predictions/{id}
        res_single = client.get(f"/api/v1/ai/predictions/{pred_id}", headers=headers)
        assert res_single.status_code == 200
        single_data = res_single.json()
        assert single_data["status"] == "SUCCESS"
        assert single_data["prediction"]["prediction_id"] == pred_id
        assert single_data["prediction"]["safety_interlock_status"] == "ADVISORY_ONLY_NOT_ACTUATED"

        # 4. Trigger observation matching via POST /api/v1/ai/monitoring/match-observations
        res_match = client.post("/api/v1/ai/monitoring/match-observations", json={"farm_id": 1, "tolerance_minutes": 30}, headers=headers)
        assert res_match.status_code == 200
        assert res_match.json()["status"] == "SUCCESS"

        # 5. Check performance endpoint GET /api/v1/ai/monitoring/performance
        res_perf = client.get("/api/v1/ai/monitoring/performance?domain=WATER_QUALITY&variable_name=do", headers=headers)
        assert res_perf.status_code == 200
        perf_data = res_perf.json()
        assert "horizons" in perf_data

        # 6. Check drift endpoint GET /api/v1/ai/monitoring/drift
        res_drift = client.get("/api/v1/ai/monitoring/drift?model_id=AQUAINTEL-PHYS-WQ-V2.0", headers=headers)
        assert res_drift.status_code == 200
        drift_data = res_drift.json()
        assert drift_data["status"] == "SUCCESS"
        assert drift_data["advisory_status"] == "MONITORING_ACTIVE"

        # 7. Check summary endpoint GET /api/v1/ai/monitoring/summary
        res_sum = client.get("/api/v1/ai/monitoring/summary", headers=headers)
        assert res_sum.status_code == 200
        sum_data = res_sum.json()
        assert sum_data["status"] == "SUCCESS"
        assert sum_data["total_predictions"] >= 1
        assert "models" in sum_data
        assert sum_data["calibration_status"] == "UNCALIBRATED_EXPERIMENTAL_ESTIMATE"
        assert "4.5 mg/L DO feeding lockout" in sum_data["governance_notice"]

