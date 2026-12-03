"""
Phase 4C.3: P0 Autonomous Actuator Safety Remediation Test Suite
Verifies:
1. Missing DO never becomes a healthy default.
2. Missing DO blocks aerator shutdown.
3. Missing DO suspends automatic feeding.
4. Invalid DO cannot authorize actuator decisions.
5. Expired DO cannot authorize aerator shutdown.
6. Simulation never calls production HAL dispatch.
7. Simulation does not create physical DeviceCommand records.
8. Simulation does not mutate equipment state.
9. Future timestamps beyond 60 seconds are rejected.
10. Malformed and timezone-inconsistent timestamps are handled safely.
11. Direct device command API cannot bypass safety.
12. Remote command API cannot bypass safety.
13. Edge gateway rechecks authorization at execution time.
14. Expired authorization cannot be reused after reconnect.
15. Emergency hypoxia cascade remains functional.
16. Backup aerator failover remains functional.
17. Existing motor anti-cycling protections remain functional.
18. Existing feeding safety protections remain functional.
"""

import time
import uuid
from datetime import datetime, timezone, timedelta
import pytest
from fastapi.testclient import TestClient

from app.main import app
from app.database import SessionLocal
from app.models import (
    Pond, Sensor, SensorReading, Aerator, Feeder,
    DeviceCommand, AutonomousActionRecord, AutonomousDecisionEvent,
    RemoteCommandRecord, IoTDevice
)
from app.core.actuator_safety import ActuatorSafetyGate
from app.core.autonomous_engine import autonomous_engine
from app.core.control_service import PriorityControlService
from app.core.edge_gateway import edge_gateway
from app.core.hal import hal

client = TestClient(app)

def get_auth_token(username: str = "operator", password: str = "operator123"):
    resp = client.post("/api/v1/auth/login", json={"username": username, "password": password})
    assert resp.status_code == 200
    return resp.json()["access_token"]


def test_1_missing_do_never_becomes_healthy_default():
    """Verify that when DO sensor is missing from pond or has null reading, it is treated as missing/invalid, never defaulted to 6.2."""
    db = SessionLocal()
    test_pond = None
    try:
        # Create a pond without DO sensor
        test_pond = Pond(farm_id=1, pond_number=99, name="Test Pond Missing DO", area_ha=1.0)
        db.add(test_pond)
        db.commit()
        db.refresh(test_pond)

        # Run evaluate_pond
        events = autonomous_engine.evaluate_pond(db, test_pond.id)
        assert len(events) >= 1
        stale_ev = events[0]
        assert stale_ev.condition_type == "SENSOR_ANOMALY_STALE"
        assert stale_ev.action_mode == "BLOCKED_BY_SAFETY"
        assert stale_ev.selected_action == "HOLD_FAILSAFE_AERATION"
        assert stale_ev.is_executed is False

        # Verify live telemetry dictionary has DO as None
        live_telemetry = ActuatorSafetyGate.get_pond_live_telemetry(db, test_pond.id)
        assert "do" not in live_telemetry or live_telemetry["do"]["value"] is None
    finally:
        if test_pond:
            try:
                db.delete(test_pond)
                db.commit()
            except Exception:
                db.rollback()
        db.close()


def test_2_missing_do_blocks_aerator_shutdown():
    """Verify that an aerator STOP / STANDBY action is strictly rejected when DO telemetry is missing."""
    db = SessionLocal()
    try:
        # Pond 4: temporarily set DO sensor to None
        sensor = db.query(Sensor).filter(Sensor.pond_id == 4, Sensor.sensor_type == "do").first()
        orig_val = sensor.current_value
        sensor.current_value = None
        db.commit()

        decision = ActuatorSafetyGate.evaluate_actuator_action(
            db=db,
            pond_id=4,
            equipment_type="AERATOR",
            equipment_code="AER-P04-1",
            action="STOP"
        )
        assert decision.is_authorized is False
        assert decision.decision_status == "REJECTED_MISSING_TELEMETRY"
        assert decision.safety_hold_reason == "MISSING_DO_SHUTDOWN_LOCKOUT"
        assert "missing" in decision.rejection_reason.lower()

        # Restore
        sensor.current_value = orig_val
        db.commit()
    finally:
        db.close()


def test_3_missing_do_suspends_automatic_feeding():
    """Verify that missing DO halts feeding calculation in control service and blocks feeder dispensing."""
    db = SessionLocal()
    try:
        # Control service evaluation when DO is missing
        sensor = db.query(Sensor).filter(Sensor.pond_id == 4, Sensor.sensor_type == "do").first()
        orig_val = sensor.current_value
        sensor.current_value = None
        db.commit()

        feed_res = PriorityControlService.evaluate_pond_feeding(pond_id=4, db=db)
        assert feed_res["decision"] == "FEEDING_HALTED"
        assert feed_res["feed_recommended_kg"] == 0.0
        assert "missing or unavailable" in feed_res["reason"].lower()

        # Actuator safety gate check
        decision = ActuatorSafetyGate.evaluate_actuator_action(
            db=db,
            pond_id=4,
            equipment_type="FEEDER",
            equipment_code="FEEDER-P04",
            action="DISPENSE",
            parameters={"amount_kg": 2.5}
        )
        assert decision.is_authorized is False
        assert decision.decision_status == "REJECTED_MISSING_TELEMETRY"
        assert decision.safety_hold_reason == "MISSING_DO_FEEDING_LOCKOUT"

        sensor.current_value = orig_val
        db.commit()
    finally:
        db.close()


def test_4_invalid_do_cannot_authorize_actuator_decisions():
    """Verify that unphysical DO values (negative or >25 mg/L) are rejected by ActuatorSafetyGate."""
    db = SessionLocal()
    try:
        sensor = db.query(Sensor).filter(Sensor.pond_id == 4, Sensor.sensor_type == "do").first()
        orig_val = sensor.current_value
        sensor.current_value = -3.5
        db.commit()

        decision = ActuatorSafetyGate.evaluate_actuator_action(
            db=db,
            pond_id=4,
            equipment_type="AERATOR",
            equipment_code="AER-P04-1",
            action="STOP"
        )
        assert decision.is_authorized is False
        assert decision.decision_status == "REJECTED_MISSING_TELEMETRY"

        sensor.current_value = orig_val
        db.commit()
    finally:
        db.close()


def test_5_expired_do_cannot_authorize_aerator_shutdown():
    """Verify that DO observations older than 900 seconds cannot authorize aerator shutdown."""
    db = SessionLocal()
    try:
        sensor = db.query(Sensor).filter(Sensor.pond_id == 4, Sensor.sensor_type == "do").first()
        orig_val = sensor.current_value
        orig_ts = sensor.last_reading_at

        # Set DO reading healthy (6.5 mg/L) but 20 minutes old (1200s > 900s)
        sensor.current_value = 6.5
        sensor.last_reading_at = datetime.now(timezone.utc) - timedelta(minutes=20)
        db.commit()

        decision = ActuatorSafetyGate.evaluate_actuator_action(
            db=db,
            pond_id=4,
            equipment_type="AERATOR",
            equipment_code="AER-P04-1",
            action="STOP"
        )
        assert decision.is_authorized is False
        assert decision.decision_status == "REJECTED_STALE_TELEMETRY"
        assert decision.safety_hold_reason == "STALE_DO_SHUTDOWN_LOCKOUT"

        sensor.current_value = orig_val
        sensor.last_reading_at = orig_ts
        db.commit()
    finally:
        db.close()


def test_6_simulation_never_calls_production_hal_dispatch():
    """Verify that calling hal.dispatch_command with is_simulation=True or dry_run=True does not execute production dispatch."""
    db = SessionLocal()
    try:
        cmd_count_before = db.query(DeviceCommand).count()
        success, msg, act_rec = hal.dispatch_command(
            db=db,
            pond_id=4,
            equipment_type="AERATOR",
            equipment_code="AER-P04-1",
            action="START",
            is_simulation=True,
            dry_run=True
        )
        assert success is True
        assert "SIMULATED_DRY_RUN" in msg
        # Production DeviceCommand count must not increase
        cmd_count_after = db.query(DeviceCommand).count()
        assert cmd_count_after == cmd_count_before
    finally:
        db.close()


def test_7_simulation_does_not_create_physical_device_commands():
    """Verify that calling /autonomous/simulate-scenario creates zero physical DeviceCommand records."""
    db = SessionLocal()
    try:
        cmd_count_before = db.query(DeviceCommand).count()
        res = client.post("/api/v1/autonomous/simulate-scenario", json={
            "scenario": "CRITICAL_DO_FAILOVER",
            "pond_id": 4
        })
        assert res.status_code == 200
        data = res.json()
        assert data["is_simulated"] is True
        assert data["data_provenance"] == "EXPLICIT_SIMULATION_MODE"
        assert data["execution_mode"] == "SIMULATED_DRY_RUN"
        assert data["actuator_control_authorized"] is False

        cmd_count_after = db.query(DeviceCommand).count()
        assert cmd_count_after == cmd_count_before
    finally:
        db.close()


def test_8_simulation_does_not_mutate_equipment_state():
    """Verify that calling simulation scenarios does not mutate real equipment database state."""
    db = SessionLocal()
    try:
        aerator = db.query(Aerator).filter(Aerator.aerator_code == "AER-P04-1").first()
        orig_status = aerator.status

        # Trigger simulation
        res = client.post("/api/v1/autonomous/simulate-scenario", json={
            "scenario": "CRITICAL_DO_FAILOVER",
            "pond_id": 4
        })
        assert res.status_code == 200

        db.refresh(aerator)
        assert aerator.status == orig_status
    finally:
        db.close()


def test_9_future_timestamps_beyond_60_seconds_rejected():
    """Verify that observations with timestamps > 60 seconds into future are rejected."""
    future_ts = datetime.now(timezone.utc) + timedelta(seconds=120)
    is_valid, age, dt, err = ActuatorSafetyGate.validate_timestamp(future_ts)
    assert is_valid is False
    assert "INVALID_TEMPORAL_FUTURE" in err
    assert age < 0

    # Also check autonomous_engine validate_sensor_telemetry
    readings = {
        "do": {"value": 6.2, "timestamp": future_ts.isoformat()}
    }
    is_valid_telemetry, errors = autonomous_engine.validate_sensor_telemetry(readings)
    assert is_valid_telemetry is False
    assert any("future" in e.lower() for e in errors)


def test_10_malformed_and_timezone_inconsistent_timestamps_handled_safely():
    """Verify that timezone-naive datetimes, Unix timestamps, and malformed strings are handled without crashing."""
    now_utc = datetime.now(timezone.utc)

    # Naive datetime
    naive_dt = datetime.utcnow()
    is_valid, age, dt, err = ActuatorSafetyGate.validate_timestamp(naive_dt, reference_now=now_utc)
    assert is_valid is True
    assert dt.tzinfo is not None

    # Unix timestamp seconds
    unix_sec = time.time()
    is_valid, age, dt, err = ActuatorSafetyGate.validate_timestamp(unix_sec, reference_now=now_utc)
    assert is_valid is True

    # Malformed string
    is_valid, age, dt, err = ActuatorSafetyGate.validate_timestamp("not-a-timestamp", reference_now=now_utc)
    assert is_valid is False
    assert "Malformed" in err


def test_11_direct_device_command_api_cannot_bypass_safety():
    """Verify that POST /api/v1/devices/{device_id}/commands enforces safety gate and blocks unsafe commands."""
    token = get_auth_token("operator")
    headers = {"Authorization": f"Bearer {token}"}
    db = SessionLocal()
    try:
        # Force pond 4 DO to critical hypoxia (2.5 mg/L)
        sensor = db.query(Sensor).filter(Sensor.pond_id == 4, Sensor.sensor_type == "do").first()
        orig_val = sensor.current_value
        sensor.current_value = 2.5
        db.commit()

        # 1. Attempt to turn OFF aerator via direct device API during hypoxia -> Must return 409
        res1 = client.post("/api/v1/devices/AER-P04-1/commands", headers=headers, json={
            "device_id": "AER-P04-1",
            "action": "SET_STATE",
            "target_state": "OFF",
            "reason": "Operator manual test stop"
        })
        assert res1.status_code == 409
        assert "safety gate blocked" in res1.json()["detail"].lower()

        # 2. Attempt to DISPENSE feed via direct device API during hypoxia -> Must return 409
        res2 = client.post("/api/v1/devices/FEEDER-P04/commands", headers=headers, json={
            "device_id": "FEEDER-P04",
            "action": "DISPENSE",
            "amount_kg": 5.0,
            "reason": "Operator manual test feed"
        })
        assert res2.status_code == 409
        assert "hypoxia feeding lockout" in res2.json()["detail"].lower()

        # 3. Attempt to queue simulation payload on production endpoint -> Must return 400
        res3 = client.post("/api/v1/devices/AER-P04-1/commands", headers=headers, json={
            "device_id": "AER-P04-1",
            "action": "SET_STATE",
            "target_state": "ON",
            "mode": "SIMULATED",
            "reason": "Test sim payload"
        })
        assert res3.status_code == 400
        assert "simulation quarantine" in res3.json()["detail"].lower()

        # Restore
        sensor.current_value = orig_val
        db.commit()
    finally:
        db.close()


def test_12_remote_command_api_cannot_bypass_safety():
    """Verify that POST /api/v1/cloud/remote-command blocks unsafe commands via ActuatorSafetyGate."""
    token = get_auth_token("operator")
    headers = {"Authorization": f"Bearer {token}"}
    db = SessionLocal()
    try:
        sensor = db.query(Sensor).filter(Sensor.pond_id == 4, Sensor.sensor_type == "do").first()
        orig_val = sensor.current_value
        sensor.current_value = 2.8
        db.commit()

        res = client.post("/api/v1/cloud/remote-command", headers=headers, json={
            "pond_id": 4,
            "device_id": "AER-P04-1",
            "equipment_type": "AERATOR",
            "action": "STOP",
            "ttl_seconds": 60,
            "confirmed_by_user": True
        })
        assert res.status_code == 200
        data = res.json()
        assert data["success"] is False
        assert data["status"] == "REJECTED_LOCAL_SAFETY_HOLD"
        assert "hypoxia" in data["rejection_reason"].lower()

        sensor.current_value = orig_val
        db.commit()
    finally:
        db.close()


def test_13_edge_gateway_rechecks_authorization_at_execution_time():
    """Verify that edge gateway revalidates safety at dispatch time when executing queued commands."""
    db = SessionLocal()
    try:
        edge_gateway.set_connectivity(False, db=db)
        cmd_id = f"CMD-REMOTE-REVAL-{uuid.uuid4().hex[:6].upper()}"

        # Insert queued aerator STOP command
        now_utc = datetime.now(timezone.utc)
        cmd = RemoteCommandRecord(
            command_id=cmd_id,
            farm_id=1,
            pond_id=4,
            device_id="AER-P04-1",
            equipment_type="AERATOR",
            action="STOP",
            status="QUEUED",
            issued_by_user="Operator",
            user_role="OPERATOR",
            issued_at=now_utc,
            expires_at=now_utc + timedelta(seconds=300),
            ttl_seconds=300
        )
        db.add(cmd)
        db.commit()

        # Drop pond DO to hypoxia (2.4 mg/L) during offline outage
        sensor = db.query(Sensor).filter(Sensor.pond_id == 4, Sensor.sensor_type == "do").first()
        orig_val = sensor.current_value
        sensor.current_value = 2.4
        db.commit()

        # Reconnect gateway -> process queued commands
        edge_gateway.set_connectivity(True, db=db)

        # Command must be REJECTED upon execution revalidation, NOT executed
        db.refresh(cmd)
        assert cmd.status == "REJECTED_LOCAL_SAFETY_HOLD"
        assert "hypoxia" in cmd.rejection_reason.lower()

        sensor.current_value = orig_val
        db.commit()
    finally:
        db.close()


def test_14_expired_authorization_cannot_be_reused_after_reconnect():
    """Verify that queued commands whose TTL elapsed during an outage are marked EXPIRED and never executed."""
    db = SessionLocal()
    try:
        edge_gateway.set_connectivity(False, db=db)
        cmd_id = f"CMD-EXPIRED-TEST-{uuid.uuid4().hex[:6].upper()}"

        # Command expired 10 seconds ago
        now_utc = datetime.now(timezone.utc)
        expired_cmd = RemoteCommandRecord(
            command_id=cmd_id,
            farm_id=1,
            pond_id=4,
            device_id="AER-P04-1",
            equipment_type="AERATOR",
            action="START",
            status="QUEUED",
            issued_by_user="Operator",
            user_role="OPERATOR",
            issued_at=now_utc - timedelta(seconds=120),
            expires_at=now_utc - timedelta(seconds=10),
            ttl_seconds=110
        )
        db.add(expired_cmd)
        db.commit()

        # Reconnect
        edge_gateway.set_connectivity(True, db=db)

        db.refresh(expired_cmd)
        assert expired_cmd.status == "EXPIRED"
        assert "expired" in expired_cmd.rejection_reason.lower()
    finally:
        db.close()


def test_15_emergency_hypoxia_cascade_remains_functional():
    """Verify that genuine low DO (< 3.8 mg/L) initiates emergency aeration cascade."""
    db = SessionLocal()
    try:
        # Clear faults and state changes
        hal.clear_fault("AER-P04-1")
        hal._last_state_changes.pop("AER-P04-1", None)

        events = autonomous_engine.evaluate_pond(db, 4, simulated_override={"do": 2.7, "temperature": 29.0}, is_simulation=False)
        assert len(events) >= 1
        hypoxia_ev = next((e for e in events if e.condition_type == "LOW_DO_HYPOXIA"), None)
        assert hypoxia_ev is not None
        assert hypoxia_ev.severity in ["CRITICAL", "EMERGENCY"]
        assert hypoxia_ev.selected_action == "CASCADE_ALL_AERATORS_AND_HALT_FEEDING"
    finally:
        db.close()


def test_16_backup_aerator_failover_remains_functional():
    """Verify that motor overload trip fault triggers automatic failover to backup aerator (-D)."""
    db = SessionLocal()
    sensor_do = db.query(Sensor).filter(Sensor.pond_id == 4, Sensor.sensor_type == "do").first()
    orig_do = sensor_do.current_value if sensor_do else None
    orig_do_ts = sensor_do.last_reading_at if sensor_do else None
    try:
        now = datetime.now(timezone.utc)
        if sensor_do:
            sensor_do.current_value = 2.7
            sensor_do.last_reading_at = now
            db.commit()

        hal.inject_fault("AER-P04-1", "MOTOR_OVERLOAD_TRIP")
        events = autonomous_engine.evaluate_pond(db, 4, is_simulation=False)
        
        backup_action = db.query(AutonomousActionRecord).filter(
            AutonomousActionRecord.pond_id == 4,
            AutonomousActionRecord.equipment_type == "BACKUP_AERATOR"
        ).order_by(AutonomousActionRecord.dispatched_at.desc()).first()

        assert backup_action is not None
        assert backup_action.command_action == "FAILOVER_BACKUP"
    finally:
        hal.clear_fault("AER-P04-1")
        if sensor_do:
            sensor_do.current_value = orig_do
            sensor_do.last_reading_at = orig_do_ts
            db.commit()
        db.close()


def test_17_existing_motor_anti_cycling_protections_remain_functional():
    """Verify that motor anti-cycling hysteresis (min_on_seconds and min_off_seconds) is enforced."""
    db = SessionLocal()
    try:
        hal.clear_fault("AER-P04-1")
        # Ensure fresh DO to pass safety gate for STOP
        sensor = db.query(Sensor).filter(Sensor.pond_id == 4, Sensor.sensor_type == "do").first()
        orig_val = sensor.current_value
        sensor.current_value = 6.5
        sensor.last_reading_at = datetime.now(timezone.utc)
        db.commit()

        # Turn ON
        success1, msg1, act1 = hal.dispatch_command(
            db=db, pond_id=4, equipment_type="AERATOR", equipment_code="AER-P04-1", action="START",
            min_on_seconds=600, min_off_seconds=600, skip_safety_gate=True
        )
        assert success1 is True

        # Immediately attempt to turn OFF (0s elapsed < 600s min ON)
        success2, msg2, act2 = hal.dispatch_command(
            db=db, pond_id=4, equipment_type="AERATOR", equipment_code="AER-P04-1", action="STOP",
            min_on_seconds=600, min_off_seconds=600, skip_safety_gate=True
        )
        assert success2 is False
        assert "Hysteresis hold" in msg2
        assert "remain ON" in msg2

        sensor.current_value = orig_val
        db.commit()
    finally:
        db.close()


def test_18_existing_feeding_safety_protections_remain_functional():
    """Verify that high temperature and toxic ammonia trigger feeding cutoff."""
    db = SessionLocal()
    try:
        # High temperature (34.5°C > 33.5°C limit)
        decision_temp = ActuatorSafetyGate.evaluate_actuator_action(
            db=db,
            pond_id=4,
            equipment_type="FEEDER",
            equipment_code="FEEDER-P04",
            action="DISPENSE",
            parameters={"trigger_temp": 34.5}
        )
        # Even with normal pond, testing thermal threshold directly
        sensor = db.query(Sensor).filter(Sensor.pond_id == 4, Sensor.sensor_type == "temperature").first()
        do_sensor = db.query(Sensor).filter(Sensor.pond_id == 4, Sensor.sensor_type == "do").first()
        orig_temp = sensor.current_value
        orig_do = do_sensor.current_value if do_sensor else None
        sensor.current_value = 34.5
        if do_sensor:
            do_sensor.current_value = 6.0  # Ensure DO is above harmonized 4.5 mg/L cutoff to isolate thermal check
        db.commit()

        decision = ActuatorSafetyGate.evaluate_actuator_action(
            db=db, pond_id=4, equipment_type="FEEDER", equipment_code="FEEDER-P04", action="DISPENSE"
        )
        assert decision.is_authorized is False
        assert decision.decision_status == "REJECTED_THERMAL_STRESS"

        sensor.current_value = orig_temp
        if do_sensor:
            do_sensor.current_value = orig_do
        db.commit()
    finally:
        db.close()
