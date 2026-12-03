"""
Unit and Integration Test Suite for Phase 4A.1:
Test Database Isolation, Device Authorization, Sensor Resolution & Telemetry Safety

Validates:
1. Test database isolation:
   - Temporary database files are used per test.
   - Production/development aquaintel.db is never touched.
   - SQLite foreign key enforcement is active.
2. Farm-level device authorization:
   - Unauthorized farm access rejection (payload farm_id mismatch).
   - Cross-farm gateway rejection (gateway farm_id mismatch).
   - Unbounded gateway device rejection (no farm boundary assigned).
   - Cross-pond mismatch rejection (device bound to different pond).
   - Unregistered device rejection.
   - Unprovisioned device rejection.
   - X-Device-Id header spoofing protection (must be registered in DB).
3. Authoritative sensor resolution:
   - Zero matching sensors -> quarantined into anomalies, no reading created.
   - Exactly one matching sensor -> assigned to correct sensor_id.
   - Multiple matching sensors -> ambiguous resolution quarantined, no reading created.
   - Raw telemetry provenance preserved in IngestedTelemetry across all cases.
4. Anomaly detector velocity calculations:
   - 5-second interval.
   - 15-minute interval.
   - 1-hour interval.
   - 6-hour interval.
   - Duplicate timestamps (zero elapsed time).
   - Out-of-order timestamps (temporal inversion).
   - Irregular telemetry sampling intervals.
5. Critical safety invariants:
   - Raw measurements are never mutated by anomaly detector.
   - Critical low DO (< 3.0 mg/L) always generates critical alerts and emergency aeration cascades.
"""

import pytest
import uuid
import sqlite3
import os
from datetime import datetime, timezone, timedelta
from fastapi.testclient import TestClient
from sqlalchemy import text

from app.main import app
from app.database import SessionLocal, engine
from app.models import (
    Farm, Pond, Sensor, SensorReading, IoTDevice, FarmGateway,
    Alert, IngestedTelemetry
)
from ai.models.anomaly_detector import WaterQualityAnomalyDetector

client = TestClient(app)


# ============================================================================
# 1. TEST DATABASE ISOLATION & INTEGRITY
# ============================================================================

def test_sqlite_foreign_keys_are_strictly_enforced():
    """Verify that PRAGMA foreign_keys is ON in all isolated test connections."""
    db = SessionLocal()
    try:
        fk_status = db.execute(text("PRAGMA foreign_keys")).scalar()
        assert fk_status == 1, "Foreign key constraints must be actively enforced"
    finally:
        db.close()


def test_test_database_is_isolated_from_production():
    """Verify that current test database is in a temporary path and distinct from aquaintel.db."""
    db = SessionLocal()
    try:
        db_list = db.execute(text("PRAGMA database_list")).fetchall()
        for seq, name, filepath in db_list:
            if filepath:
                base_name = os.path.basename(filepath)
                assert base_name != "aquaintel.db", "Test must never connect to real aquaintel.db"
                assert "isolated_test" in base_name or "template" in base_name or "test" in base_name
    finally:
        db.close()


# ============================================================================
# 2. FARM-LEVEL DEVICE AUTHORIZATION & ACCESS CONTROL
# ============================================================================

def test_unauthorized_farm_payload_rejected():
    """Verify that telemetry specifying an unauthorized farm_id for the target pond is rejected with 403."""
    res = client.post("/api/v1/telemetry", json={
        "schema_version": "1.0",
        "message_id": f"MSG-FARM-MISMATCH-{uuid.uuid4().hex[:8]}",
        "device_id": "ESP32-P01",
        "farm_id": "farm-02",  # Target Pond 1 belongs to Farm 1
        "pond_id": 1,
        "readings": {"do_mg_l": 6.2}
    })
    assert res.status_code == 403
    assert "unauthorized farm access" in res.json()["detail"].lower()


def test_cross_farm_pond_device_rejected():
    """Verify that a device provisioned for a pond in Farm 2 cannot submit telemetry for Farm 1."""
    db = SessionLocal()
    try:
        # Create Farm 2 and a Pond 101 on Farm 2
        f2 = Farm(name="Second Estate Farm", total_area_ha=5.0, pond_count=5)
        db.add(f2)
        db.commit()
        db.refresh(f2)

        p101 = Pond(farm_id=f2.id, pond_number=101, name="Pond 101")
        db.add(p101)
        db.commit()
        db.refresh(p101)

        # Device provisioned for Pond 101 (Farm 2)
        dev_f2 = IoTDevice(
            device_id="ESP32-F2-P101",
            pond_id=p101.id,
            device_type="ESP32_Pond_Master",
            is_provisioned=True
        )
        db.add(dev_f2)
        db.commit()
    finally:
        db.close()

    # Now attempt to report for Pond 1 (Farm 1)
    res = client.post("/api/v1/telemetry", json={
        "schema_version": "1.0",
        "message_id": f"MSG-CROSS-FARM-DEV-{uuid.uuid4().hex[:8]}",
        "device_id": "ESP32-F2-P101",
        "pond_id": 1,
        "readings": {"do_mg_l": 5.9}
    })
    assert res.status_code == 422 or res.status_code == 403
    detail = res.json()["detail"].lower()
    assert "cross-pond mismatch" in detail or "unauthorized farm" in detail


def test_cross_farm_gateway_submission_rejected():
    """Verify that a central gateway authorized for Farm 2 cannot submit telemetry for Farm 1."""
    db = SessionLocal()
    try:
        # Create Farm 2 and a gateway bound to Farm 2
        f2 = Farm(name="Delta North Farm", total_area_ha=5.0, pond_count=5)
        db.add(f2)
        db.commit()
        db.refresh(f2)
        f2_id = f2.id

        gw_f2 = FarmGateway(
            gateway_id="GW-DELTA-NORTH-01",
            farm_id=f2_id,
            name="Delta North Gateway",
            status="ONLINE"
        )
        dev_gw_f2 = IoTDevice(
            device_id="GW-DELTA-NORTH-01",
            pond_id=None,
            device_type="LoRa_Gateway",
            is_provisioned=True
        )
        db.add_all([gw_f2, dev_gw_f2])
        db.commit()
    finally:
        db.close()

    # Gateway from Farm 2 reports for Pond 1 (Farm 1)
    res = client.post("/api/v1/telemetry", json={
        "schema_version": "1.0",
        "message_id": f"MSG-GW-CROSS-FARM-{uuid.uuid4().hex[:8]}",
        "device_id": "GW-DELTA-NORTH-01",
        "farm_id": f"farm-{f2_id}",
        "pond_id": 1,
        "readings": {"do_mg_l": 6.1}
    })
    assert res.status_code == 403
    assert "cross-farm authorization failure" in res.json()["detail"].lower() or "unauthorized farm access" in res.json()["detail"].lower()


def test_unbounded_gateway_device_rejected():
    """Verify that an IoTDevice with pond_id=None and no FarmGateway record is rejected."""
    db = SessionLocal()
    try:
        unbounded_dev = IoTDevice(
            device_id="GW-ORPHAN-UNKNOWN",
            pond_id=None,
            device_type="LoRa_Gateway",
            is_provisioned=True
        )
        db.add(unbounded_dev)
        db.commit()
    finally:
        db.close()

    res = client.post("/api/v1/telemetry", json={
        "schema_version": "1.0",
        "message_id": f"MSG-ORPHAN-GW-{uuid.uuid4().hex[:8]}",
        "device_id": "GW-ORPHAN-UNKNOWN",
        "pond_id": 1,
        "readings": {"do_mg_l": 5.7}
    })
    assert res.status_code == 403
    assert "no farm boundary assigned" in res.json()["detail"].lower()


def test_unregistered_and_unprovisioned_devices_rejected():
    """Verify that unregistered and unprovisioned devices are rejected with 403."""
    # 1. Unregistered device
    res1 = client.post("/api/v1/telemetry", json={
        "schema_version": "1.0",
        "message_id": f"MSG-UNREG-{uuid.uuid4().hex[:8]}",
        "device_id": "UNREGISTERED_HW_NODE_999",
        "pond_id": 1,
        "readings": {"do_mg_l": 6.0}
    })
    assert res1.status_code == 403
    assert "not registered" in res1.json()["detail"].lower()

    # 2. Unprovisioned device
    db = SessionLocal()
    try:
        dev_unprov = IoTDevice(
            device_id="ESP32-UNPROVISIONED",
            pond_id=1,
            device_type="ESP32_Pond_Master",
            is_provisioned=False
        )
        db.add(dev_unprov)
        db.commit()
    finally:
        db.close()

    res2 = client.post("/api/v1/telemetry", json={
        "schema_version": "1.0",
        "message_id": f"MSG-UNPROV-{uuid.uuid4().hex[:8]}",
        "device_id": "ESP32-UNPROVISIONED",
        "pond_id": 1,
        "readings": {"do_mg_l": 6.0}
    })
    assert res2.status_code == 403
    assert "unprovisioned" in res2.json()["detail"].lower()


def test_x_device_id_header_spoofing_prevented():
    """Verify that sending arbitrary X-Device-Id header does not bypass authentication."""
    res = client.post(
        "/api/v1/telemetry",
        headers={"X-Device-Id": "ESP32-P01"},
        json={
            "schema_version": "1.0",
            "message_id": f"MSG-HEADER-SPOOF-{uuid.uuid4().hex[:8]}",
            "device_id": "ATTACKER_DEVICE_NODE",
            "pond_id": 1,
            "readings": {"do_mg_l": 6.0}
        }
    )
    assert res.status_code == 403
    assert "not registered" in res.json()["detail"].lower()


# ============================================================================
# 3. AUTHORITATIVE SENSOR RESOLUTION & MAPPING SAFETY
# ============================================================================

def test_sensor_resolution_zero_matching_sensors():
    """Verify that sending a metric with zero matching sensors quarantines it into anomalies."""
    db = SessionLocal()
    try:
        # Create a pond with NO sensors configured
        p_empty = Pond(farm_id=1, pond_number=99, name="Empty Test Pond")
        db.add(p_empty)
        db.commit()
        db.refresh(p_empty)

        dev_p_empty = IoTDevice(
            device_id="ESP32-EMPTY-P99",
            pond_id=p_empty.id,
            device_type="ESP32_Pond_Master",
            is_provisioned=True
        )
        db.add(dev_p_empty)
        db.commit()
        empty_pond_id = p_empty.id
    finally:
        db.close()

    msg_id = f"MSG-ZERO-SENSOR-{uuid.uuid4().hex[:8]}"
    res = client.post("/api/v1/telemetry", json={
        "schema_version": "1.0",
        "message_id": msg_id,
        "device_id": "ESP32-EMPTY-P99",
        "pond_id": empty_pond_id,
        "readings": {"do_mg_l": 6.4, "temperature_c": 29.1}
    })
    assert res.status_code == 201
    data = res.json()
    assert data["records_created"] == 0
    assert len(data["anomalies"]) == 2
    for anom in data["anomalies"]:
        assert "no registered sensor" in anom["reason"].lower()

    # Verify raw message is still saved in IngestedTelemetry
    db = SessionLocal()
    try:
        raw_msg = db.query(IngestedTelemetry).filter(IngestedTelemetry.message_id == msg_id).first()
        assert raw_msg is not None
        assert raw_msg.pond_id == empty_pond_id
    finally:
        db.close()


def test_sensor_resolution_single_authoritative_match():
    """Verify that exactly one matching sensor resolves correctly and creates a SensorReading."""
    msg_id = f"MSG-EXACT-ONE-{uuid.uuid4().hex[:8]}"
    res = client.post("/api/v1/telemetry", json={
        "schema_version": "1.0",
        "message_id": msg_id,
        "device_id": "ESP32-P01",
        "pond_id": 1,
        "readings": {"do_mg_l": 6.75}
    })
    assert res.status_code == 201
    data = res.json()
    assert data["records_created"] == 1
    assert len(data["anomalies"]) == 0

    # Verify sensor state updated
    db = SessionLocal()
    try:
        s = db.query(Sensor).filter(Sensor.pond_id == 1, Sensor.sensor_type == "do").first()
        assert s is not None
        assert s.current_value == 6.75
        reading = db.query(SensorReading).filter(
            SensorReading.sensor_id == s.id,
            SensorReading.pond_id == 1,
            SensorReading.value == 6.75
        ).order_by(SensorReading.id.desc()).first()
        assert reading is not None
    finally:
        db.close()


def test_sensor_resolution_multiple_ambiguous_sensors():
    """Verify that duplicate matching sensors in a pond are quarantined and never arbitrarily picked via .first()."""
    db = SessionLocal()
    try:
        # Create a second DO sensor in Pond 1 to introduce ambiguity
        s_dup = Sensor(
            pond_id=1,
            sensor_type="do",
            device_id="ESP32-P01",
            model="Duplicate Optical DO Sensor",
            unit="mg/L"
        )
        db.add(s_dup)
        db.commit()
    finally:
        db.close()

    msg_id = f"MSG-AMBIGUOUS-{uuid.uuid4().hex[:8]}"
    res = client.post("/api/v1/telemetry", json={
        "schema_version": "1.0",
        "message_id": msg_id,
        "device_id": "ESP32-P01",
        "pond_id": 1,
        "readings": {"do_mg_l": 6.8}
    })
    assert res.status_code == 201
    data = res.json()
    # Ambiguous resolution must NOT create a sensor reading
    assert data["records_created"] == 0
    assert len(data["anomalies"]) >= 1
    ambiguous_anoms = [a for a in data["anomalies"] if a["sensor_type"] == "do"]
    assert len(ambiguous_anoms) == 1
    assert "ambiguous sensor resolution" in ambiguous_anoms[0]["reason"].lower()

    # Raw telemetry must still be recorded for provenance
    db = SessionLocal()
    try:
        raw_msg = db.query(IngestedTelemetry).filter(IngestedTelemetry.message_id == msg_id).first()
        assert raw_msg is not None
    finally:
        db.close()


# ============================================================================
# 4. ANOMALY DETECTOR VELOCITY & SAMPLING INTERVAL TESTS
# ============================================================================

def test_anomaly_velocity_five_second_interval():
    """Verify velocity calculation accurately flags sudden jump over a 5-second interval."""
    t0 = datetime(2026, 11, 23, 10, 0, 0, tzinfo=timezone.utc)
    t1 = t0 + timedelta(seconds=5)

    # 1. Rapid DO drop: 6.0 -> 5.0 in 5s (Velocity: 1.0 mg/L in 5s = 720 mg/L/hr >> 2.5 mg/L/hr)
    res_jump = WaterQualityAnomalyDetector.evaluate_reading(
        sensor_type="do",
        current_value=5.0,
        recent_values=[6.0],
        recent_timestamps=[t0],
        current_timestamp=t1
    )
    assert res_jump["is_anomaly"] is True
    assert res_jump["anomaly_type"] == "RAPID_STEP_CHANGE"
    assert "720.00/hr" in res_jump["reason"]

    # 2. Normal minor noise in 5s: 6.0 -> 6.001 in 5s (Velocity: 0.001 * 720 = 0.72 mg/L/hr <= 2.5 mg/L/hr)
    res_normal = WaterQualityAnomalyDetector.evaluate_reading(
        sensor_type="do",
        current_value=6.001,
        recent_values=[6.0],
        recent_timestamps=[t0],
        current_timestamp=t1
    )
    assert res_normal["is_anomaly"] is False


def test_anomaly_velocity_fifteen_minute_interval():
    """Verify velocity calculation over a 15-minute interval."""
    t0 = datetime(2026, 11, 23, 10, 0, 0, tzinfo=timezone.utc)
    t1 = t0 + timedelta(minutes=15)

    # 1. Drop of 1.0 mg/L in 15 min = 4.0 mg/L/hr > 2.5 mg/L/hr threshold
    res_jump = WaterQualityAnomalyDetector.evaluate_reading(
        sensor_type="do",
        current_value=5.0,
        recent_values=[6.0],
        recent_timestamps=[t0],
        current_timestamp=t1
    )
    assert res_jump["is_anomaly"] is True
    assert res_jump["anomaly_type"] == "RAPID_STEP_CHANGE"
    assert "4.00/hr" in res_jump["reason"]

    # 2. Normal change of 0.2 mg/L in 15 min = 0.8 mg/L/hr <= 2.5 mg/L/hr
    res_normal = WaterQualityAnomalyDetector.evaluate_reading(
        sensor_type="do",
        current_value=5.8,
        recent_values=[6.0],
        recent_timestamps=[t0],
        current_timestamp=t1
    )
    assert res_normal["is_anomaly"] is False


def test_anomaly_velocity_one_hour_interval():
    """Verify velocity calculation over a standard 1-hour interval."""
    t0 = datetime(2026, 11, 23, 10, 0, 0, tzinfo=timezone.utc)
    t1 = t0 + timedelta(hours=1)

    # 1. Drop of 3.0 mg/L in 1 hr = 3.0 mg/L/hr > 2.5 mg/L/hr
    res_jump = WaterQualityAnomalyDetector.evaluate_reading(
        sensor_type="do",
        current_value=4.0,
        recent_values=[7.0],
        recent_timestamps=[t0],
        current_timestamp=t1
    )
    assert res_jump["is_anomaly"] is True
    assert res_jump["anomaly_type"] == "RAPID_STEP_CHANGE"
    assert "3.00/hr" in res_jump["reason"]

    # 2. Change of 1.5 mg/L in 1 hr = 1.5 mg/L/hr <= 2.5 mg/L/hr
    res_normal = WaterQualityAnomalyDetector.evaluate_reading(
        sensor_type="do",
        current_value=5.5,
        recent_values=[7.0],
        recent_timestamps=[t0],
        current_timestamp=t1
    )
    assert res_normal["is_anomaly"] is False


def test_anomaly_velocity_six_hour_interval():
    """Verify velocity calculation over a prolonged 6-hour interval."""
    t0 = datetime(2026, 11, 23, 6, 0, 0, tzinfo=timezone.utc)
    t1 = t0 + timedelta(hours=6)

    # 1. Gradual diurnal shift: 2.0 mg/L change over 6 hours = 0.33 mg/L/hr <= 2.5 mg/L/hr
    res_normal = WaterQualityAnomalyDetector.evaluate_reading(
        sensor_type="do",
        current_value=8.0,
        recent_values=[6.0],
        recent_timestamps=[t0],
        current_timestamp=t1
    )
    assert res_normal["is_anomaly"] is False

    # 2. Catastrophic crash: 18.0 mg/L change over 6 hours = 3.0 mg/L/hr > 2.5 mg/L/hr
    res_crash = WaterQualityAnomalyDetector.evaluate_reading(
        sensor_type="do",
        current_value=1.0,
        recent_values=[19.0],
        recent_timestamps=[t0],
        current_timestamp=t1
    )
    assert res_crash["is_anomaly"] is True
    assert res_crash["anomaly_type"] == "RAPID_STEP_CHANGE"


def test_anomaly_duplicate_timestamps():
    """Verify that duplicate timestamps (zero elapsed time) are safely handled without division by zero."""
    t0 = datetime(2026, 11, 23, 10, 0, 0, tzinfo=timezone.utc)

    # 1. Duplicate timestamp with conflicting reading -> DUPLICATE_TIMESTAMP_VALUE_MISMATCH
    res_conflict = WaterQualityAnomalyDetector.evaluate_reading(
        sensor_type="do",
        current_value=6.5,
        recent_values=[5.0],
        recent_timestamps=[t0],
        current_timestamp=t0
    )
    assert res_conflict["is_anomaly"] is True
    assert res_conflict["anomaly_type"] == "DUPLICATE_TIMESTAMP_VALUE_MISMATCH"

    # 2. Duplicate timestamp with identical reading -> Zero rate, not an anomalous step jump
    res_identical = WaterQualityAnomalyDetector.evaluate_reading(
        sensor_type="do",
        current_value=6.5,
        recent_values=[6.5],
        recent_timestamps=[t0],
        current_timestamp=t0
    )
    assert res_identical["is_anomaly"] is False


def test_anomaly_out_of_order_timestamps():
    """Verify that out-of-order timestamps (temporal inversion) are detected and handled without negative rates."""
    t0 = datetime(2026, 11, 23, 10, 0, 0, tzinfo=timezone.utc)
    t_earlier = t0 - timedelta(minutes=10)

    res_ooo = WaterQualityAnomalyDetector.evaluate_reading(
        sensor_type="do",
        current_value=5.5,
        recent_values=[6.0],
        recent_timestamps=[t0],
        current_timestamp=t_earlier
    )
    assert res_ooo["is_anomaly"] is True
    assert res_ooo["anomaly_type"] == "OUT_OF_ORDER_TIMESTAMP"


def test_anomaly_irregular_intervals():
    """Verify robust velocity calculation across irregular sampling intervals (e.g. 12s, 42s, 300s)."""
    t0 = datetime(2026, 11, 23, 10, 0, 0, tzinfo=timezone.utc)
    intervals_sec = [12, 42, 300]

    for sec in intervals_sec:
        t_curr = t0 + timedelta(seconds=sec)
        # Choose a diff that exceeds max_step_change_per_hr (2.5 mg/L/hr)
        # diff > 2.5 * (sec / 3600.0)
        excessive_diff = (2.5 * (sec / 3600.0)) + 0.1
        val_jump = 6.0 + excessive_diff

        res = WaterQualityAnomalyDetector.evaluate_reading(
            sensor_type="do",
            current_value=val_jump,
            recent_values=[6.0],
            recent_timestamps=[t0],
            current_timestamp=t_curr
        )
        assert res["is_anomaly"] is True
        assert res["anomaly_type"] == "RAPID_STEP_CHANGE"


# ============================================================================
# 5. SAFETY INVARIANTS: RAW MEASUREMENT PRESERVATION & CRITICAL DO ALERTS
# ============================================================================

def test_anomaly_detector_never_mutates_raw_measurements():
    """Verify that anomaly evaluation is purely diagnostic and does not mutate input floats."""
    raw_val = 2.4567
    t0 = datetime(2026, 11, 23, 10, 0, 0, tzinfo=timezone.utc)
    res = WaterQualityAnomalyDetector.evaluate_reading(
        sensor_type="do",
        current_value=raw_val,
        recent_values=[6.0],
        recent_timestamps=[t0 - timedelta(minutes=5)],
        current_timestamp=t0
    )
    assert res["observed_value"] == raw_val


def test_critical_do_always_triggers_emergency_aeration_alert():
    """Verify that critical hypoxia (DO < 3.0 mg/L) ALWAYS triggers emergency alerts regardless of anomaly status."""
    now_utc = datetime.now(timezone.utc)
    msg_id = f"MSG-HYPOXIA-CRIT-{uuid.uuid4().hex[:8]}"

    res = client.post("/api/v1/telemetry", json={
        "schema_version": "1.0",
        "message_id": msg_id,
        "device_id": "ESP32-P01",
        "pond_id": 1,
        "timestamp": now_utc.isoformat(),
        "readings": {"do_mg_l": 2.1}  # Severe hypoxia
    })
    assert res.status_code == 201

    # Verify that a CRITICAL LOW_DO alert was created
    db = SessionLocal()
    try:
        alert = db.query(Alert).filter(
            Alert.pond_id == 1,
            Alert.alert_type == "LOW_DO",
            Alert.severity == "CRITICAL"
        ).order_by(Alert.id.desc()).first()
        assert alert is not None
        assert "critical low do" in alert.title.lower()
        assert "emergency aeration boost triggered" in alert.recommended_action.lower()
    finally:
        db.close()
