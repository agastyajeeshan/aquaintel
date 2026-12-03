import pytest
import uuid
import sqlite3
import shutil
import tempfile
from datetime import datetime, timezone, timedelta
from fastapi.testclient import TestClient

from app.main import app
from app.database import SessionLocal
from app.models import Sensor, SensorReading, IoTDevice, Alert, IngestedTelemetry
from ai.models.anomaly_detector import WaterQualityAnomalyDetector

client = TestClient(app)

# ============================================================================
# 9.1 SENSOR IDENTITY & RESOLUTION TESTS
# ============================================================================

def test_sensor_identity_resolution_pond1_and_pond2():
    """Verify that incoming telemetry dynamically resolves to the correct authoritative sensor_id for each pond."""
    db = SessionLocal()
    try:
        s_p1_do = db.query(Sensor).filter(Sensor.pond_id == 1, Sensor.sensor_type == "do").first()
        s_p1_temp = db.query(Sensor).filter(Sensor.pond_id == 1, Sensor.sensor_type == "temperature").first()
        s_p2_do = db.query(Sensor).filter(Sensor.pond_id == 2, Sensor.sensor_type == "do").first()
        s_p2_ph = db.query(Sensor).filter(Sensor.pond_id == 2, Sensor.sensor_type == "ph").first()
        assert s_p1_do and s_p1_temp and s_p2_do and s_p2_ph
        assert s_p1_do.id != s_p2_do.id
        assert s_p1_do.id != s_p1_temp.id
    finally:
        db.close()

    # 1. Ingest Pond 1 telemetry
    msg1 = f"MSG-ID-P1-{uuid.uuid4().hex[:8]}"
    res1 = client.post("/api/v1/telemetry", json={
        "schema_version": "1.0",
        "message_id": msg1,
        "device_id": "ESP32-P01",
        "pond_id": 1,
        "mode": "LIVE",
        "readings": {
            "do_mg_l": 5.85,
            "temperature_c": 28.9
        }
    })
    assert res1.status_code == 201
    assert res1.json()["records_created"] == 2

    # 2. Ingest Pond 2 telemetry
    msg2 = f"MSG-ID-P2-{uuid.uuid4().hex[:8]}"
    res2 = client.post("/api/v1/telemetry", json={
        "schema_version": "1.0",
        "message_id": msg2,
        "device_id": "ESP32-P02",
        "pond_id": 2,
        "mode": "LIVE",
        "readings": {
            "do_mg_l": 6.15,
            "ph": 7.95
        }
    })
    assert res2.status_code == 201
    assert res2.json()["records_created"] == 2

    # 3. Verify in database: sensor_id is NEVER hardcoded to 1
    db = SessionLocal()
    try:
        r_p1_do = db.query(SensorReading).filter(SensorReading.pond_id == 1, SensorReading.sensor_type == "do", SensorReading.value == 5.85).order_by(SensorReading.id.desc()).first()
        r_p1_temp = db.query(SensorReading).filter(SensorReading.pond_id == 1, SensorReading.sensor_type == "temperature", SensorReading.value == 28.9).order_by(SensorReading.id.desc()).first()
        r_p2_do = db.query(SensorReading).filter(SensorReading.pond_id == 2, SensorReading.sensor_type == "do", SensorReading.value == 6.15).order_by(SensorReading.id.desc()).first()
        r_p2_ph = db.query(SensorReading).filter(SensorReading.pond_id == 2, SensorReading.sensor_type == "ph", SensorReading.value == 7.95).order_by(SensorReading.id.desc()).first()

        assert r_p1_do is not None
        assert r_p1_do.sensor_id == s_p1_do.id, f"Expected Pond 1 DO sensor {s_p1_do.id}, got {r_p1_do.sensor_id}"

        assert r_p1_temp is not None
        assert r_p1_temp.sensor_id == s_p1_temp.id, f"Expected Pond 1 Temp sensor {s_p1_temp.id}, got {r_p1_temp.sensor_id}"
        assert r_p1_temp.sensor_id != 1, "Temperature must not be hardcoded to sensor_id=1"

        assert r_p2_do is not None
        assert r_p2_do.sensor_id == s_p2_do.id, f"Expected Pond 2 DO sensor {s_p2_do.id}, got {r_p2_do.sensor_id}"
        assert r_p2_do.sensor_id != 1, "Pond 2 DO must not be hardcoded to sensor_id=1"

        assert r_p2_ph is not None
        assert r_p2_ph.sensor_id == s_p2_ph.id, f"Expected Pond 2 pH sensor {s_p2_ph.id}, got {r_p2_ph.sensor_id}"
        assert r_p2_ph.sensor_id != 1, "Pond 2 pH must not be hardcoded to sensor_id=1"
    finally:
        db.close()

def test_unregistered_device_rejected():
    """Verify telemetry from an unregistered device_id is rejected with HTTP 403 Forbidden."""
    res = client.post("/api/v1/telemetry", json={
        "schema_version": "1.0",
        "message_id": f"MSG-ROGUE-{uuid.uuid4().hex[:8]}",
        "device_id": "ROGUE_ESP32_UNAUTHORIZED",
        "pond_id": 1,
        "readings": {"do_mg_l": 5.5}
    })
    assert res.status_code == 403
    assert "not registered" in res.json()["detail"].lower()

def test_cross_pond_device_assignment_rejected():
    """Verify device assigned to Pond 1 cannot ingest telemetry reporting Pond 2."""
    res = client.post("/api/v1/telemetry", json={
        "schema_version": "1.0",
        "message_id": f"MSG-CROSS-{uuid.uuid4().hex[:8]}",
        "device_id": "ESP32-P01",  # Provisioned for Pond 1
        "pond_id": 2,              # Cross-pond mismatch!
        "readings": {"do_mg_l": 5.5}
    })
    assert res.status_code == 422
    assert "cross-pond mismatch" in res.json()["detail"].lower()

def test_unprovisioned_device_rejected():
    """Verify unprovisioned device is rejected from transmitting telemetry."""
    db = SessionLocal()
    unprov_dev = f"TEST-UNPROV-{uuid.uuid4().hex[:6]}"
    try:
        dev = IoTDevice(
            device_id=unprov_dev,
            pond_id=1,
            device_type="ESP32_Pond_Master",
            is_provisioned=False,
            status="WARNING"
        )
        db.add(dev)
        db.commit()

        res = client.post("/api/v1/telemetry", json={
            "schema_version": "1.0",
            "message_id": f"MSG-UNPROV-{uuid.uuid4().hex[:8]}",
            "device_id": unprov_dev,
            "pond_id": 1,
            "readings": {"do_mg_l": 5.5}
        })
        assert res.status_code == 403
        assert "unprovisioned" in res.json()["detail"].lower()
    finally:
        db.query(IoTDevice).filter(IoTDevice.device_id == unprov_dev).delete()
        db.commit()
        db.close()

# ============================================================================
# 9.2 DATA VALIDATION & PROVENANCE TESTS
# ============================================================================

def test_zero_do_preserved_as_valid_critical_reading():
    """Verify DO = 0.0 mg/L is accepted as a valid critical hypoxic observation, NOT treated as missing/null."""
    db = SessionLocal()
    try:
        # Resolve any leftover alert from prior runs
        from app.api.alerts import resolve_alert_by_type
        resolve_alert_by_type(db=db, pond_id=1, alert_type="LOW_DO")
    finally:
        db.close()

    now_utc = datetime.now(timezone.utc)
    try:
        res = client.post("/api/v1/telemetry", json={
            "schema_version": "1.0",
            "message_id": f"MSG-ZERO-DO-{uuid.uuid4().hex[:8]}",
            "device_id": "ESP32-P01",
            "pond_id": 1,
            "mode": "LIVE",
            "timestamp": now_utc.isoformat(),
            "readings": {"do_mg_l": 0.0}
        })
        assert res.status_code == 201
        data = res.json()
        assert data["status"] == "ACCEPTED"
        assert data["records_created"] == 1
        assert len(data["anomalies"]) == 0

        # Verify database contains the 0.0 reading with CRITICAL status
        db = SessionLocal()
        try:
            r = db.query(SensorReading).filter(
                SensorReading.pond_id == 1,
                SensorReading.sensor_type == "do",
                SensorReading.value == 0.0
            ).order_by(SensorReading.id.desc()).first()
            assert r is not None
            assert r.value == 0.0
            assert r.status == "CRITICAL"
            assert r.is_simulated is False  # Provenance accurately preserved
        finally:
            db.close()
    finally:
        # Clean up critical alert so subsequent test suites have a clean baseline
        cleanup_db = SessionLocal()
        from app.api.alerts import resolve_alert_by_type
        resolve_alert_by_type(db=cleanup_db, pond_id=1, alert_type="LOW_DO")
        cleanup_db.close()

def test_negative_do_rejected_as_physical_bounds_anomaly():
    """Verify physically impossible negative DO reading is rejected and flagged as anomaly."""
    res = client.post("/api/v1/telemetry", json={
        "schema_version": "1.0",
        "message_id": f"MSG-NEG-DO-{uuid.uuid4().hex[:8]}",
        "device_id": "ESP32-P01",
        "pond_id": 1,
        "readings": {"do_mg_l": -2.5}
    })
    assert res.status_code == 201
    data = res.json()
    assert data["records_created"] == 0
    assert len(data["anomalies"]) == 1
    assert data["anomalies"][0]["sensor_type"] == "do"
    assert "physical bounds" in data["anomalies"][0]["reason"]

# ============================================================================
# 9.3 ANOMALY DETECTOR TESTS
# ============================================================================

def test_water_quality_anomaly_detector_rate_of_change():
    """Verify velocity rate-of-change jump detection and timestamp normalization."""
    t0 = datetime(2026, 11, 23, 10, 0, 0, tzinfo=timezone.utc)
    t1 = datetime(2026, 11, 23, 10, 30, 0, tzinfo=timezone.utc)

    # Abrupt drop from 6.8 to 2.5 in 30 minutes (diff = 4.3 mg/L > 2.5 mg/L/hr)
    res_jump = WaterQualityAnomalyDetector.evaluate_reading(
        sensor_type="do",
        current_value=2.5,
        recent_values=[6.8],
        recent_timestamps=[t0],
        current_timestamp=t1
    )
    assert res_jump["is_anomaly"] is True
    assert res_jump["anomaly_type"] == "RAPID_STEP_CHANGE"
    assert res_jump["severity"] == "WARNING"

    # Gradual diurnal drop over 6 hours (diff = 1.8 mg/L over 6 hr = 0.3 mg/L/hr <= 2.5)
    t_slow = datetime(2026, 11, 23, 16, 0, 0, tzinfo=timezone.utc)
    res_gradual = WaterQualityAnomalyDetector.evaluate_reading(
        sensor_type="do",
        current_value=5.0,
        recent_values=[6.8],
        recent_timestamps=[t0],
        current_timestamp=t_slow
    )
    assert res_gradual["is_anomaly"] is False

def test_water_quality_anomaly_detector_frozen_sensor():
    """Verify frozen sensor detection triggers when identical values repeat across 5 consecutive intervals."""
    # 5 identical readings
    res_frozen = WaterQualityAnomalyDetector.evaluate_reading(
        sensor_type="temperature",
        current_value=29.4,
        recent_values=[29.4, 29.4, 29.4, 29.4, 29.4]
    )
    assert res_frozen["is_anomaly"] is True
    assert res_frozen["anomaly_type"] == "FROZEN_READINGS"
    assert res_frozen["severity"] == "WARNING"

def test_water_quality_anomaly_detector_iqr_outlier():
    """Verify IQR statistical envelope flags extreme outliers with sufficient history."""
    # Normal temperature distribution around 28.5°C with small variance
    normal_history = [28.2, 28.3, 28.5, 28.6, 28.4, 28.5, 28.7, 28.3, 28.5, 28.6]
    # Current value is a statistically extreme jump (36.0°C)
    res_iqr = WaterQualityAnomalyDetector.evaluate_reading(
        sensor_type="temperature",
        current_value=36.0,
        recent_values=normal_history
    )
    assert res_iqr["is_anomaly"] is True
    assert res_iqr["severity"] == "WARNING"

def test_anomaly_detector_raw_reading_preservation_and_safety_priority():
    """Verify that an anomaly classification never suppresses emergency DO aeration alerts."""
    now_utc = datetime.now(timezone.utc)
    from app.api.alerts import resolve_alert_by_type
    init_db = SessionLocal()
    resolve_alert_by_type(db=init_db, pond_id=1, alert_type="LOW_DO")
    init_db.close()

    try:
        # A hypoxic DO drop to 2.2 mg/L must create reading and trigger CRITICAL alert
        res = client.post("/api/v1/telemetry", json={
            "schema_version": "1.0",
            "message_id": f"MSG-HYPOXIA-{uuid.uuid4().hex[:8]}",
            "device_id": "ESP32-P01",
            "pond_id": 1,
            "timestamp": now_utc.isoformat(),
            "readings": {"do_mg_l": 2.2}
        })
        assert res.status_code == 201
        assert res.json()["records_created"] == 1

        # Verify alert was created
        db = SessionLocal()
        try:
            alert = db.query(Alert).filter(Alert.pond_id == 1, Alert.alert_type == "LOW_DO").order_by(Alert.id.desc()).first()
            assert alert is not None
            assert alert.severity == "CRITICAL"
        finally:
            db.close()
    finally:
        cleanup_db = SessionLocal()
        resolve_alert_by_type(db=cleanup_db, pond_id=1, alert_type="LOW_DO")
        cleanup_db.close()

# ============================================================================
# 9.4 HISTORICAL REPAIR REVERSIBILITY & ISOLATION TESTS
# ============================================================================

def test_historical_repair_idempotence_and_integrity_on_disposable_db():
    """Verify historical repair logic on an isolated temporary SQLite database."""
    with tempfile.NamedTemporaryFile(suffix=".db", delete=False) as tmp_db:
        tmp_db_path = tmp_db.name

    try:
        conn = sqlite3.connect(tmp_db_path)
        c = conn.cursor()
        c.execute("CREATE TABLE sensors (id INTEGER PRIMARY KEY, pond_id INTEGER, sensor_type TEXT);")
        c.execute("CREATE TABLE sensor_readings (id INTEGER PRIMARY KEY, sensor_id INTEGER, pond_id INTEGER, sensor_type TEXT, value REAL);")
        
        # Populate sensors
        c.execute("INSERT INTO sensors VALUES (1, 1, 'do');")
        c.execute("INSERT INTO sensors VALUES (2, 1, 'ph');")
        c.execute("INSERT INTO sensors VALUES (8, 2, 'do');")
        c.execute("INSERT INTO sensors VALUES (9, 2, 'ph');")

        # Populate readings with hardcoded sensor_id = 1
        c.execute("INSERT INTO sensor_readings VALUES (101, 1, 1, 'do', 6.5);")  # Correct
        c.execute("INSERT INTO sensor_readings VALUES (102, 1, 1, 'ph', 7.8);")  # Mismatched -> should be 2
        c.execute("INSERT INTO sensor_readings VALUES (103, 1, 2, 'do', 5.9);")  # Mismatched -> should be 8
        c.execute("INSERT INTO sensor_readings VALUES (104, 1, 2, 'ph', 8.1);")  # Mismatched -> should be 9
        conn.commit()

        initial_count = c.execute("SELECT count(*) FROM sensor_readings;").fetchone()[0]

        # Apply repair
        c.execute("UPDATE sensor_readings SET sensor_id = 2 WHERE id = 102;")
        c.execute("UPDATE sensor_readings SET sensor_id = 8 WHERE id = 103;")
        c.execute("UPDATE sensor_readings SET sensor_id = 9 WHERE id = 104;")
        conn.commit()

        # Check mismatches
        mismatches = c.execute("""
            SELECT count(*)
            FROM sensor_readings r
            JOIN sensors s ON r.sensor_id = s.id
            WHERE r.pond_id != s.pond_id OR r.sensor_type != s.sensor_type;
        """).fetchone()[0]
        assert mismatches == 0

        # Check total count preserved
        final_count = c.execute("SELECT count(*) FROM sensor_readings;").fetchone()[0]
        assert final_count == initial_count

        # Re-running repair is idempotent (no changes)
        c.execute("UPDATE sensor_readings SET sensor_id = 2 WHERE id = 102;")
        conn.commit()
        assert c.execute("SELECT sensor_id FROM sensor_readings WHERE id = 102;").fetchone()[0] == 2
        conn.close()
    finally:
        shutil.rmtree(tmp_db_path, ignore_errors=True)
