"""
AquaIntel Phase 4C.5 Final Actuator Safety Enforcement & Verification Test Suite
Verifies:
1. P0: Command queue-time & edge execution-time safety revalidation (GET /devices/{id}/commands)
2. P1: Elimination of internal ControlService dispatch bypasses (_dispatch_single_aerator, _dispatch_aerator_command)
3. P1: Elimination of synthetic fallback (5.8) in closed-loop recovery verification (verify_action)
4. P1: Strict DEFAULT-DENY safety gate policy for unknown equipment, actions, and combinations
5. P2: Salinity-corrected un-ionized ammonia (NH3) feeding evaluation (0, 15, 20, 25 ppt)
6. Preservation of existing emergency aeration, anti-cycling, and failover behavior.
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
    RemoteCommandRecord, IoTDevice, EdgeTelemetryBuffer
)
from app.core.actuator_safety import ActuatorSafetyGate
from app.core.autonomous_engine import autonomous_engine
from app.core.control_service import PriorityControlService
from app.core.edge_gateway import edge_gateway
from app.core.hal import hal
from app.core.water_chemistry import calculate_unionized_nh3

client = TestClient(app)

def get_auth_token(username: str = "operator", password: str = "operator123"):
    resp = client.post("/api/v1/auth/login", json={"username": username, "password": password})
    assert resp.status_code == 200
    return resp.json()["access_token"]


# =============================================================================
# GROUP 1: COMMAND QUEUE & EXECUTION-TIME REVALIDATION
# =============================================================================

def test_queue_revalidation_rejects_pending_command_when_do_drops_to_hypoxia():
    """Verify that a pending aerator STOP command queued when DO was healthy is REJECTED if DO crashes before polling."""
    db = SessionLocal()
    token = get_auth_token("operator")
    headers = {"Authorization": f"Bearer {token}"}
    sensor = db.query(Sensor).filter(Sensor.pond_id == 4, Sensor.sensor_type == "do").first()
    orig_val = sensor.current_value
    cmd_id = f"CMD-REVAL-HYP-{uuid.uuid4().hex[:6].upper()}"

    try:
        # 1. Initially healthy DO (6.5 mg/L)
        now_utc = datetime.now(timezone.utc)
        sensor.current_value = 6.5
        sensor.last_reading_at = now_utc
        db.commit()

        # Insert a PENDING aerator STOP command
        pending_cmd = DeviceCommand(
            command_id=cmd_id,
            device_id="AER-P04-1",
            pond_id=4,
            action="SET_STATE",
            payload={"target_state": "OFF"},
            status="PENDING",
            reason="Operator routine schedule stop",
            mode="MANUAL",
            issued_at=now_utc - timedelta(seconds=30),
            expires_at=now_utc + timedelta(seconds=270)
        )
        db.add(pending_cmd)
        db.commit()

        # 2. Water conditions deteriorate before execution: DO drops to hypoxia (2.3 mg/L)
        sensor.current_value = 2.3
        sensor.last_reading_at = datetime.now(timezone.utc)
        db.commit()

        # 3. Edge controller polls GET /api/v1/devices/{device_id}/commands
        res = client.get("/api/v1/devices/AER-P04-1/commands", headers=headers)
        assert res.status_code == 200
        commands = res.json()
        cmd_entry = next((c for c in commands if c["command_id"] == cmd_id), None)
        assert cmd_entry is not None
        assert cmd_entry["status"] == "REJECTED"
        assert "safety hold" in cmd_entry["error_message"].lower()

        # 4. Verify DB persistence: status must be REJECTED, not PENDING
        db.refresh(pending_cmd)
        assert pending_cmd.status == "REJECTED"
        assert "safety hold" in pending_cmd.error_message.lower()
    finally:
        sensor.current_value = orig_val
        sensor.last_reading_at = datetime.now(timezone.utc)
        db.commit()
        db.close()


def test_queue_revalidation_rejects_pending_command_when_do_becomes_stale():
    """Verify that a pending aerator STOP command is REJECTED if DO telemetry becomes stale while queued."""
    db = SessionLocal()
    token = get_auth_token("operator")
    headers = {"Authorization": f"Bearer {token}"}
    sensor = db.query(Sensor).filter(Sensor.pond_id == 4, Sensor.sensor_type == "do").first()
    orig_val = sensor.current_value
    orig_ts = sensor.last_reading_at
    cmd_id = f"CMD-REVAL-STALE-{uuid.uuid4().hex[:6].upper()}"

    try:
        now_utc = datetime.now(timezone.utc)
        # Reading is 25 minutes old (> 900s limit)
        sensor.current_value = 6.2
        sensor.last_reading_at = now_utc - timedelta(minutes=25)
        db.commit()

        pending_cmd = DeviceCommand(
            command_id=cmd_id,
            device_id="AER-P04-1",
            pond_id=4,
            action="SET_STATE",
            payload={"target_state": "OFF"},
            status="PENDING",
            reason="Operator shutdown request",
            mode="MANUAL",
            issued_at=now_utc - timedelta(seconds=10),
            expires_at=now_utc + timedelta(seconds=290)
        )
        db.add(pending_cmd)
        db.commit()

        # Polling endpoint must revalidate and reject due to stale telemetry
        res = client.get("/api/v1/devices/AER-P04-1/commands", headers=headers)
        assert res.status_code == 200
        cmd_entry = next((c for c in res.json() if c["command_id"] == cmd_id), None)
        assert cmd_entry is not None
        assert cmd_entry["status"] == "REJECTED"
        assert "stale" in cmd_entry["error_message"].lower()

        db.refresh(pending_cmd)
        assert pending_cmd.status == "REJECTED"
    finally:
        sensor.current_value = orig_val
        sensor.last_reading_at = orig_ts
        db.commit()
        db.close()


def test_queue_revalidation_rejects_pending_feeding_when_do_is_missing():
    """Verify that a pending feeding DISPENSE command is REJECTED if DO sensor value is null/missing at queue retrieval."""
    db = SessionLocal()
    token = get_auth_token("operator")
    headers = {"Authorization": f"Bearer {token}"}
    sensor = db.query(Sensor).filter(Sensor.pond_id == 4, Sensor.sensor_type == "do").first()
    orig_val = sensor.current_value
    cmd_id = f"CMD-FEED-MISSING-{uuid.uuid4().hex[:6].upper()}"

    try:
        now_utc = datetime.now(timezone.utc)
        sensor.current_value = None
        db.commit()

        pending_cmd = DeviceCommand(
            command_id=cmd_id,
            device_id="FEEDER-P04",
            pond_id=4,
            action="DISPENSE",
            payload={"amount_kg": 5.0},
            status="PENDING",
            reason="Scheduled afternoon ration",
            mode="MANUAL",
            issued_at=now_utc - timedelta(seconds=15),
            expires_at=now_utc + timedelta(seconds=285)
        )
        db.add(pending_cmd)
        db.commit()

        res = client.get("/api/v1/devices/FEEDER-P04/commands", headers=headers)
        assert res.status_code == 200
        cmd_entry = next((c for c in res.json() if c["command_id"] == cmd_id), None)
        assert cmd_entry is not None
        assert cmd_entry["status"] == "REJECTED"
        assert "missing" in cmd_entry["error_message"].lower()

        db.refresh(pending_cmd)
        assert pending_cmd.status == "REJECTED"
    finally:
        sensor.current_value = orig_val
        db.commit()
        db.close()


def test_terminal_rejected_command_cannot_be_acknowledged():
    """Verify that an edge controller cannot transition a REJECTED command to EXECUTED or ACKNOWLEDGED."""
    db = SessionLocal()
    cmd_id = f"CMD-REJ-ACK-{uuid.uuid4().hex[:6].upper()}"
    now_utc = datetime.now(timezone.utc)
    try:
        cmd = DeviceCommand(
            command_id=cmd_id,
            device_id="AER-P04-1",
            pond_id=4,
            action="SET_STATE",
            status="REJECTED",
            error_message="Execution safety hold: Hypoxia lockout",
            issued_at=now_utc - timedelta(seconds=60),
            expires_at=now_utc + timedelta(seconds=240)
        )
        db.add(cmd)
        db.commit()

        ack_res = client.post("/api/v1/devices/AER-P04-1/ack", json={
            "command_id": cmd_id,
            "device_id": "AER-P04-1",
            "status": "EXECUTED",
            "actual_state": "OFF"
        })
        assert ack_res.status_code == 400
        assert "terminal command" in ack_res.json()["detail"].lower()
    finally:
        db.close()


def test_repeated_polling_preserves_idempotency_without_duplicate_execution():
    """Verify that repeated polling on GET /devices/{id}/commands does not duplicate execution or mutate completed commands."""
    token = get_auth_token("operator")
    headers = {"Authorization": f"Bearer {token}"}
    db = SessionLocal()
    cmd_id = f"CMD-IDEMP-POLL-{uuid.uuid4().hex[:6].upper()}"
    now_utc = datetime.now(timezone.utc)
    try:
        cmd = DeviceCommand(
            command_id=cmd_id,
            device_id="ESP32-P01",
            pond_id=1,
            action="SET_STATE",
            status="COMPLETED",
            issued_at=now_utc - timedelta(seconds=120),
            completed_at=now_utc - timedelta(seconds=60)
        )
        db.add(cmd)
        db.commit()

        # Poll 1
        res1 = client.get("/api/v1/devices/ESP32-P01/commands", headers=headers)
        assert res1.status_code == 200
        entry1 = next(c for c in res1.json() if c["command_id"] == cmd_id)
        assert entry1["status"] == "COMPLETED"

        # Poll 2
        res2 = client.get("/api/v1/devices/ESP32-P01/commands", headers=headers)
        assert res2.status_code == 200
        entry2 = next(c for c in res2.json() if c["command_id"] == cmd_id)
        assert entry2["status"] == "COMPLETED"

        db.refresh(cmd)
        assert cmd.status == "COMPLETED"
    finally:
        db.close()


# =============================================================================
# GROUP 2: REMOVAL OF INTERNAL CONTROL SERVICE DISPATCH BYPASSES
# =============================================================================

def test_control_service_single_aerator_routes_through_hal_and_safety_gate():
    """Verify that PriorityControlService._dispatch_single_aerator invokes ActuatorSafetyGate and blocks unsafe STOP."""
    db = SessionLocal()
    sensor = db.query(Sensor).filter(Sensor.pond_id == 4, Sensor.sensor_type == "do").first()
    orig_val = sensor.current_value
    aerator = db.query(Aerator).filter(Aerator.pond_id == 4).first()
    orig_status = aerator.status

    try:
        # Drop DO to hypoxia (2.6 mg/L)
        sensor.current_value = 2.6
        sensor.last_reading_at = datetime.now(timezone.utc)
        aerator.status = "RUNNING"
        db.commit()

        # Attempt to stop aerator directly via internal private dispatch method
        success, msg, act_rec = PriorityControlService._dispatch_single_aerator(
            aerator=aerator,
            target_state="STANDBY",
            reason="Test automated shutdown",
            db=db
        )
        # Must be rejected by ActuatorSafetyGate inside HAL!
        assert success is False
        assert "safety gate hold" in msg.lower() or "hypoxia" in msg.lower()
        assert act_rec is None

        # Aerator must remain RUNNING in database
        db.refresh(aerator)
        assert aerator.status == "RUNNING"
    finally:
        sensor.current_value = orig_val
        aerator.status = orig_status
        db.commit()
        db.close()


def test_control_service_aerator_cluster_routes_through_hal_and_safety_gate():
    """Verify that PriorityControlService._dispatch_aerator_command invokes ActuatorSafetyGate and blocks unsafe STOP for all aerators."""
    db = SessionLocal()
    sensor = db.query(Sensor).filter(Sensor.pond_id == 4, Sensor.sensor_type == "do").first()
    orig_val = sensor.current_value
    aerators = db.query(Aerator).filter(Aerator.pond_id == 4).all()

    try:
        # Missing DO reading
        sensor.current_value = None
        db.commit()

        results = PriorityControlService._dispatch_aerator_command(
            aerators=aerators,
            target_state="STANDBY",
            action_code="ALL_OFF",
            reason="Test cluster shutdown",
            db=db
        )
        # All dispatches must fail due to missing DO
        assert len(results) == len(aerators)
        for success, msg, act_rec in results:
            assert success is False
            assert "safety gate hold" in msg.lower() or "missing" in msg.lower()
            assert act_rec is None
    finally:
        sensor.current_value = orig_val
        db.commit()
        db.close()


def test_control_service_emergency_aeration_start_authorized_during_hypoxia():
    """Verify that PriorityControlService._dispatch_single_aerator authorizes protective START during emergency hypoxia."""
    db = SessionLocal()
    sensor = db.query(Sensor).filter(Sensor.pond_id == 4, Sensor.sensor_type == "do").first()
    orig_val = sensor.current_value
    aerator = db.query(Aerator).filter(Aerator.pond_id == 4).first()

    try:
        hal.clear_fault(aerator.aerator_code)
        hal._last_state_changes.pop(aerator.aerator_code, None)

        sensor.current_value = 2.4
        sensor.last_reading_at = datetime.now(timezone.utc)
        aerator.status = "STANDBY"
        db.commit()

        success, msg, act_rec = PriorityControlService._dispatch_single_aerator(
            aerator=aerator,
            target_state="RUNNING",
            reason="Hypoxia emergency start",
            db=db
        )
        assert success is True
        assert "acknowledged" in msg.lower()

        db.refresh(aerator)
        assert aerator.status == "RUNNING"
    finally:
        sensor.current_value = orig_val
        db.commit()
        db.close()


# =============================================================================
# GROUP 3: REMOVAL OF SYNTHETIC FALLBACK IN RECOVERY VERIFICATION
# =============================================================================

def test_verify_action_returns_unverifiable_on_missing_do_sensor():
    """Verify verify_action returns UNVERIFIABLE when DO sensor does not exist on pond (no 5.8 fallback)."""
    db = SessionLocal()
    action_id = f"ACT-NO-DO-{uuid.uuid4().hex[:6].upper()}"
    test_pond = None
    try:
        test_pond = Pond(farm_id=1, pond_number=97, name="Pond Without DO", area_ha=1.0)
        db.add(test_pond)
        db.commit()

        action = AutonomousActionRecord(
            action_id=action_id,
            pond_id=test_pond.id,
            equipment_type="AERATOR",
            equipment_code="AER-TEST",
            command_action="START",
            dispatched_at=datetime.now(timezone.utc),
            equipment_ack_status="ACKNOWLEDGED"
        )
        db.add(action)
        db.commit()

        res = client.post(f"/api/v1/autonomous/verify-action/{action_id}")
        assert res.status_code == 200
        data = res.json()
        assert data["recovery_verified"] is False
        assert data["verification_status"] == "UNVERIFIABLE"
        assert data["current_reading"] is None
        assert "missing or reading is null" in data["reason"].lower()
    finally:
        if test_pond:
            db.delete(test_pond)
            db.commit()
        db.close()


def test_verify_action_returns_unverifiable_on_null_do_reading():
    """Verify verify_action returns UNVERIFIABLE when DO sensor current_value is null."""
    db = SessionLocal()
    action_id = f"ACT-NULL-DO-{uuid.uuid4().hex[:6].upper()}"
    sensor = db.query(Sensor).filter(Sensor.pond_id == 4, Sensor.sensor_type == "do").first()
    orig_val = sensor.current_value

    try:
        sensor.current_value = None
        db.commit()

        action = AutonomousActionRecord(
            action_id=action_id,
            pond_id=4,
            equipment_type="AERATOR",
            equipment_code="AER-P04-1",
            command_action="START",
            dispatched_at=datetime.now(timezone.utc),
            equipment_ack_status="ACKNOWLEDGED"
        )
        db.add(action)
        db.commit()

        res = client.post(f"/api/v1/autonomous/verify-action/{action_id}")
        assert res.status_code == 200
        data = res.json()
        assert data["recovery_verified"] is False
        assert data["verification_status"] == "UNVERIFIABLE"
        assert data["current_reading"] is None
    finally:
        sensor.current_value = orig_val
        db.commit()
        db.close()


def test_verify_action_returns_unverifiable_on_stale_do():
    """Verify verify_action returns UNVERIFIABLE when DO sensor reading is older than 900 seconds."""
    db = SessionLocal()
    action_id = f"ACT-STALE-DO-{uuid.uuid4().hex[:6].upper()}"
    sensor = db.query(Sensor).filter(Sensor.pond_id == 4, Sensor.sensor_type == "do").first()
    orig_val = sensor.current_value
    orig_ts = sensor.last_reading_at

    try:
        # DO reading appears nominally healthy (6.5) but is 30 minutes old
        sensor.current_value = 6.5
        sensor.last_reading_at = datetime.now(timezone.utc) - timedelta(minutes=30)
        db.commit()

        action = AutonomousActionRecord(
            action_id=action_id,
            pond_id=4,
            equipment_type="AERATOR",
            equipment_code="AER-P04-1",
            command_action="START",
            dispatched_at=datetime.now(timezone.utc),
            equipment_ack_status="ACKNOWLEDGED"
        )
        db.add(action)
        db.commit()

        res = client.post(f"/api/v1/autonomous/verify-action/{action_id}")
        assert res.status_code == 200
        data = res.json()
        assert data["recovery_verified"] is False
        assert data["verification_status"] == "UNVERIFIABLE"
        assert "stale" in data["reason"].lower()
    finally:
        sensor.current_value = orig_val
        sensor.last_reading_at = orig_ts
        db.commit()
        db.close()


def test_verify_action_returns_unverifiable_on_unphysical_do():
    """Verify verify_action returns UNVERIFIABLE when DO reading violates physical bounds (e.g. -2.0 or 28.0 mg/L)."""
    db = SessionLocal()
    action_id = f"ACT-UNPHYS-DO-{uuid.uuid4().hex[:6].upper()}"
    sensor = db.query(Sensor).filter(Sensor.pond_id == 4, Sensor.sensor_type == "do").first()
    orig_val = sensor.current_value

    try:
        sensor.current_value = -2.5
        sensor.last_reading_at = datetime.now(timezone.utc)
        db.commit()

        action = AutonomousActionRecord(
            action_id=action_id,
            pond_id=4,
            equipment_type="AERATOR",
            equipment_code="AER-P04-1",
            command_action="START",
            dispatched_at=datetime.now(timezone.utc),
            equipment_ack_status="ACKNOWLEDGED"
        )
        db.add(action)
        db.commit()

        res = client.post(f"/api/v1/autonomous/verify-action/{action_id}")
        assert res.status_code == 200
        data = res.json()
        assert data["recovery_verified"] is False
        assert data["verification_status"] == "UNVERIFIABLE"
        assert "physical plausibility bounds" in data["reason"].lower()
    finally:
        sensor.current_value = orig_val
        db.commit()
        db.close()


def test_verify_action_evaluates_valid_fresh_do():
    """Verify verify_action evaluates recovery against 4.5 threshold only when reading is genuine and fresh."""
    db = SessionLocal()
    action_id = f"ACT-FRESH-DO-{uuid.uuid4().hex[:6].upper()}"
    sensor = db.query(Sensor).filter(Sensor.pond_id == 4, Sensor.sensor_type == "do").first()
    orig_val = sensor.current_value
    orig_ts = sensor.last_reading_at

    try:
        # Case A: Fresh DO = 3.8 mg/L (< 4.5 threshold) -> NOT_RECOVERED
        sensor.current_value = 3.8
        sensor.last_reading_at = datetime.now(timezone.utc)
        db.commit()

        action = AutonomousActionRecord(
            action_id=action_id,
            pond_id=4,
            equipment_type="AERATOR",
            equipment_code="AER-P04-1",
            command_action="START",
            dispatched_at=datetime.now(timezone.utc),
            equipment_ack_status="ACKNOWLEDGED"
        )
        db.add(action)
        db.commit()

        res_a = client.post(f"/api/v1/autonomous/verify-action/{action_id}")
        assert res_a.status_code == 200
        data_a = res_a.json()
        assert data_a["recovery_verified"] is False
        assert data_a["verification_status"] == "NOT_RECOVERED"
        assert data_a["current_reading"] == 3.8

        # Case B: Fresh DO = 5.2 mg/L (>= 4.5 threshold) -> VERIFIED
        sensor.current_value = 5.2
        sensor.last_reading_at = datetime.now(timezone.utc)
        db.commit()

        res_b = client.post(f"/api/v1/autonomous/verify-action/{action_id}")
        assert res_b.status_code == 200
        data_b = res_b.json()
        assert data_b["recovery_verified"] is True
        assert data_b["verification_status"] == "VERIFIED"
        assert data_b["current_reading"] == 5.2
    finally:
        sensor.current_value = orig_val
        sensor.last_reading_at = orig_ts
        db.commit()
        db.close()


# =============================================================================
# GROUP 4: STRICT DEFAULT-DENY AUTHORIZATION
# =============================================================================

def test_default_deny_rejects_unknown_equipment_type():
    """Verify that unsupported equipment types (e.g. SLUICE_GATE, DRONE) are rejected by default-deny."""
    db = SessionLocal()
    try:
        decision = ActuatorSafetyGate.evaluate_actuator_action(
            db=db,
            pond_id=4,
            equipment_type="SLUICE_GATE",
            equipment_code="GATE-01",
            action="OPEN"
        )
        assert decision.is_authorized is False
        assert decision.decision_status == "REJECTED_UNKNOWN_EQUIPMENT"
        assert "default-deny" in decision.rejection_reason.lower()
    finally:
        db.close()


def test_default_deny_rejects_unknown_action():
    """Verify that unsupported action strings (e.g. EXPLODE, PURGE, DRAIN) are rejected by default-deny."""
    db = SessionLocal()
    try:
        decision = ActuatorSafetyGate.evaluate_actuator_action(
            db=db,
            pond_id=4,
            equipment_type="AERATOR",
            equipment_code="AER-P04-1",
            action="EXPLODE"
        )
        assert decision.is_authorized is False
        assert decision.decision_status == "REJECTED_UNSUPPORTED_ACTION"
        assert "not supported" in decision.rejection_reason.lower()
    finally:
        db.close()


def test_default_deny_rejects_unsupported_equipment_action_combination():
    """Verify that actions valid for other equipment (e.g. DISPENSE on AERATOR or CASCADE on FEEDER) are rejected."""
    db = SessionLocal()
    try:
        decision = ActuatorSafetyGate.evaluate_actuator_action(
            db=db,
            pond_id=4,
            equipment_type="AERATOR",
            equipment_code="AER-P04-1",
            action="DISPENSE"
        )
        assert decision.is_authorized is False
        assert decision.decision_status == "REJECTED_UNSUPPORTED_ACTION"
    finally:
        db.close()


def test_default_deny_rejects_malformed_metadata():
    """Verify that empty, null, or malformed equipment_type or action metadata is rejected with structured error."""
    db = SessionLocal()
    try:
        decision1 = ActuatorSafetyGate.evaluate_actuator_action(
            db=db,
            pond_id=4,
            equipment_type="",
            equipment_code="AER-P04-1",
            action="START"
        )
        assert decision1.is_authorized is False
        assert decision1.decision_status == "REJECTED_MALFORMED_METADATA"

        decision2 = ActuatorSafetyGate.evaluate_actuator_action(
            db=db,
            pond_id=4,
            equipment_type="AERATOR",
            equipment_code="AER-P04-1",
            action=""
        )
        assert decision2.is_authorized is False
        assert decision2.decision_status == "REJECTED_MALFORMED_METADATA"
    finally:
        db.close()


# =============================================================================
# GROUP 5: SALINITY-CORRECTED UN-IONIZED AMMONIA (NH3) EVALUATION
# =============================================================================

def test_feeding_rejects_when_salinity_is_missing_and_tan_present():
    """Verify that feeding is REJECTED when TAN is present but salinity sensor reading is missing (cannot compute NH3)."""
    db = SessionLocal()
    sal_sensor = db.query(Sensor).filter(Sensor.pond_id == 4, Sensor.sensor_type == "salinity").first()
    do_sensor = db.query(Sensor).filter(Sensor.pond_id == 4, Sensor.sensor_type == "do").first()
    orig_sal = sal_sensor.current_value if sal_sensor else None
    orig_do = do_sensor.current_value if do_sensor else None

    try:
        if sal_sensor:
            sal_sensor.current_value = None
        if do_sensor:
            do_sensor.current_value = 6.0  # Above 4.5 mg/L to isolate salinity test
        db.commit()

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
        assert decision.safety_hold_reason == "MISSING_SALINITY_FEEDING_LOCKOUT"
        assert "salinity telemetry is missing" in decision.rejection_reason.lower()
    finally:
        if sal_sensor:
            sal_sensor.current_value = orig_sal
        if do_sensor:
            do_sensor.current_value = orig_do
        db.commit()
        db.close()


def test_feeding_rejects_when_salinity_is_stale_and_tan_present():
    """Verify that feeding is REJECTED when salinity telemetry is older than 7200 seconds (2 hours)."""
    db = SessionLocal()
    sal_sensor = db.query(Sensor).filter(Sensor.pond_id == 4, Sensor.sensor_type == "salinity").first()
    do_sensor = db.query(Sensor).filter(Sensor.pond_id == 4, Sensor.sensor_type == "do").first()
    orig_sal = sal_sensor.current_value if sal_sensor else None
    orig_ts = sal_sensor.last_reading_at if sal_sensor else None
    orig_do = do_sensor.current_value if do_sensor else None

    try:
        if sal_sensor:
            sal_sensor.current_value = 20.0
            sal_sensor.last_reading_at = datetime.now(timezone.utc) - timedelta(hours=3)
        if do_sensor:
            do_sensor.current_value = 6.0  # Above 4.5 mg/L to isolate salinity test
        db.commit()

        decision = ActuatorSafetyGate.evaluate_actuator_action(
            db=db,
            pond_id=4,
            equipment_type="FEEDER",
            equipment_code="FEEDER-P04",
            action="DISPENSE",
            parameters={"amount_kg": 2.5}
        )
        assert decision.is_authorized is False
        assert decision.decision_status == "REJECTED_STALE_TELEMETRY"
        assert decision.safety_hold_reason == "STALE_SALINITY_FEEDING_LOCKOUT"
        assert "salinity telemetry is stale" in decision.rejection_reason.lower()
    finally:
        if sal_sensor:
            sal_sensor.current_value = orig_sal
            sal_sensor.last_reading_at = orig_ts
        if do_sensor:
            do_sensor.current_value = orig_do
        db.commit()
        db.close()


def test_feeding_evaluates_brackish_salinity_at_15_20_25_ppt():
    """Verify that feeding evaluation computes salinity-corrected NH3 at 15, 20, and 25 ppt using Phase 4B chemistry."""
    db = SessionLocal()
    sal_sensor = db.query(Sensor).filter(Sensor.pond_id == 4, Sensor.sensor_type == "salinity").first()
    tan_sensor = db.query(Sensor).filter(Sensor.pond_id == 4, Sensor.sensor_type.in_(["tan", "ammonia"])).first()
    ph_sensor = db.query(Sensor).filter(Sensor.pond_id == 4, Sensor.sensor_type == "ph").first()
    temp_sensor = db.query(Sensor).filter(Sensor.pond_id == 4, Sensor.sensor_type == "temperature").first()
    do_sensor = db.query(Sensor).filter(Sensor.pond_id == 4, Sensor.sensor_type == "do").first()

    orig_sal = sal_sensor.current_value if sal_sensor else None
    orig_tan = tan_sensor.current_value if tan_sensor else None
    orig_ph = ph_sensor.current_value if ph_sensor else None
    orig_temp = temp_sensor.current_value if temp_sensor else None
    orig_do = do_sensor.current_value if do_sensor else None
    now_utc = datetime.now(timezone.utc)

    try:
        # At pH 8.4, 30°C: TAN = 0.12 mg/L
        # In freshwater (0 ppt): pKa ~ 9.09 -> fNH3 ~ 17.0% -> NH3 ~ 0.0204 mg/L (Safe < 0.05)
        # At 25 ppt: pKa ~ 9.21 (salinity ionic strength correction)
        if do_sensor:
            do_sensor.current_value = 6.0  # Above 4.5 mg/L to isolate salinity test
            do_sensor.last_reading_at = now_utc
        temp_sensor.current_value = 30.0
        temp_sensor.last_reading_at = now_utc
        ph_sensor.current_value = 8.4
        ph_sensor.last_reading_at = now_utc
        tan_sensor.current_value = 0.12
        tan_sensor.last_reading_at = now_utc

        for test_sal in [15.0, 20.0, 25.0]:
            sal_sensor.current_value = test_sal
            sal_sensor.last_reading_at = now_utc
            db.commit()

            decision = ActuatorSafetyGate.evaluate_actuator_action(
                db=db,
                pond_id=4,
                equipment_type="FEEDER",
                equipment_code="FEEDER-P04",
                action="DISPENSE",
                parameters={"amount_kg": 2.5}
            )
            assert decision.is_authorized is True
            assert decision.decision_status == "AUTHORIZED"
            assert decision.effective_telemetry["salinity"] == test_sal

        # High TAN + High pH at 20 ppt that triggers critical NH3 > 0.05 mg/L
        # TAN = 0.14 mg/L at pH 8.9, 32°C, 20 ppt -> NH3 = 0.0545 mg/L exceeds 0.05 mg/L ceiling
        temp_sensor.current_value = 32.0
        ph_sensor.current_value = 8.9
        tan_sensor.current_value = 0.14
        sal_sensor.current_value = 20.0
        db.commit()

        decision_toxic = ActuatorSafetyGate.evaluate_actuator_action(
            db=db,
            pond_id=4,
            equipment_type="FEEDER",
            equipment_code="FEEDER-P04",
            action="DISPENSE",
            parameters={"amount_kg": 2.5}
        )
        assert decision_toxic.is_authorized is False
        assert decision_toxic.decision_status == "REJECTED_AMMONIA_TOXICITY"
        assert decision_toxic.safety_hold_reason == "NH3_TOXICITY_FEEDING_LOCKOUT"
        assert "toxic un-ionized ammonia" in decision_toxic.rejection_reason.lower()
        assert decision_toxic.effective_telemetry["salinity"] == 20.0
    finally:
        if sal_sensor:
            sal_sensor.current_value = orig_sal
        if tan_sensor:
            tan_sensor.current_value = orig_tan
        if ph_sensor:
            ph_sensor.current_value = orig_ph
        if temp_sensor:
            temp_sensor.current_value = orig_temp
        if do_sensor:
            do_sensor.current_value = orig_do
        db.commit()
        db.close()


def test_feeding_do_harmonized_4_5_threshold_boundary():
    """Verify backend ActuatorSafetyGate enforces exact 4.5 mg/L DO boundary: 4.4 rejected, 4.5 authorized, 4.6 authorized."""
    db = SessionLocal()
    do_sensor = db.query(Sensor).filter(Sensor.pond_id == 4, Sensor.sensor_type == "do").first()
    sal_sensor = db.query(Sensor).filter(Sensor.pond_id == 4, Sensor.sensor_type == "salinity").first()
    tan_sensor = db.query(Sensor).filter(Sensor.pond_id == 4, Sensor.sensor_type.in_(["tan", "ammonia"])).first()
    ph_sensor = db.query(Sensor).filter(Sensor.pond_id == 4, Sensor.sensor_type == "ph").first()
    temp_sensor = db.query(Sensor).filter(Sensor.pond_id == 4, Sensor.sensor_type == "temperature").first()

    orig_do = do_sensor.current_value if do_sensor else None
    orig_sal = sal_sensor.current_value if sal_sensor else None
    orig_tan = tan_sensor.current_value if tan_sensor else None
    orig_ph = ph_sensor.current_value if ph_sensor else None
    orig_temp = temp_sensor.current_value if temp_sensor else None
    now_utc = datetime.now(timezone.utc)

    try:
        # Set normal water parameters: temp 28.0C, pH 7.8, TAN 0.04 mg/L, Salinity 15.0 ppt
        if temp_sensor:
            temp_sensor.current_value = 28.0
            temp_sensor.last_reading_at = now_utc
        if ph_sensor:
            ph_sensor.current_value = 7.8
            ph_sensor.last_reading_at = now_utc
        if tan_sensor:
            tan_sensor.current_value = 0.04
            tan_sensor.last_reading_at = now_utc
        if sal_sensor:
            sal_sensor.current_value = 15.0
            sal_sensor.last_reading_at = now_utc

        # 1. Test DO = 4.4 mg/L -> MUST BE REJECTED (< 4.5 mg/L)
        if do_sensor:
            do_sensor.current_value = 4.4
            do_sensor.last_reading_at = now_utc
            db.commit()

        dec_44 = ActuatorSafetyGate.evaluate_actuator_action(
            db=db, pond_id=4, equipment_type="FEEDER", equipment_code="FEEDER-P04", action="DISPENSE", parameters={"amount_kg": 2.5}
        )
        assert dec_44.is_authorized is False
        assert dec_44.decision_status == "REJECTED_HYPOXIA_LOCKOUT"

        # 2. Test DO = 4.5 mg/L -> MUST BE AUTHORIZED (== 4.5 mg/L)
        if do_sensor:
            do_sensor.current_value = 4.5
            do_sensor.last_reading_at = now_utc
            db.commit()

        dec_45 = ActuatorSafetyGate.evaluate_actuator_action(
            db=db, pond_id=4, equipment_type="FEEDER", equipment_code="FEEDER-P04", action="DISPENSE", parameters={"amount_kg": 2.5}
        )
        assert dec_45.is_authorized is True
        assert dec_45.decision_status == "AUTHORIZED"

        # 3. Test DO = 4.6 mg/L -> MUST BE AUTHORIZED (> 4.5 mg/L)
        if do_sensor:
            do_sensor.current_value = 4.6
            do_sensor.last_reading_at = now_utc
            db.commit()

        dec_46 = ActuatorSafetyGate.evaluate_actuator_action(
            db=db, pond_id=4, equipment_type="FEEDER", equipment_code="FEEDER-P04", action="DISPENSE", parameters={"amount_kg": 2.5}
        )
        assert dec_46.is_authorized is True
        assert dec_46.decision_status == "AUTHORIZED"
    finally:
        if do_sensor:
            do_sensor.current_value = orig_do
        if sal_sensor:
            sal_sensor.current_value = orig_sal
        if tan_sensor:
            tan_sensor.current_value = orig_tan
        if ph_sensor:
            ph_sensor.current_value = orig_ph
        if temp_sensor:
            temp_sensor.current_value = orig_temp
        db.commit()
        db.close()
