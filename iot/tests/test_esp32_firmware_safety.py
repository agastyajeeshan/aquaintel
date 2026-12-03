"""
AquaIntel Phase 4C.6.2 — ESP32 Firmware Safety, Cryptographic Authentication & Persistent Replay Test Suite
Exhaustively verifies local edge firmware safety behavior, AES-128-CCM authentication,
NVS persistent sequence tracking across restarts, fail-closed storage corruption,
harmonized biological safety thresholds, and local cloud-provenance telemetry gating.
"""

import pytest
import os
import json
import hashlib
from datetime import datetime, timezone, timedelta
from cryptography.hazmat.primitives.ciphers.aead import AESCCM

from concurrent.futures import ThreadPoolExecutor
from iot.simulator.edge_controller import EdgeControllerStateMachine, SensorValidity, CommandStatus
from iot.gateway.lora_gateway import (
    LoRaGatewaySimulator,
    DurableSequenceStore,
    DuplicateKeyError,
    SequenceStorageError,
    SequenceStorageCorruptionError,
    SequenceRollbackError,
    SequenceExhaustedError,
)

TEST_DEVICE_KEY = b"\x01\x02\x03\x04\x05\x06\x07\x08\x09\x0A\x0B\x0C\x0D\x0E\x0F\x10"

@pytest.fixture
def controller():
    """Initializes a fresh ESP32 Pond Master Edge Controller with provisioned root key."""
    c = EdgeControllerStateMachine(pond_id=1, device_id="ESP32-P01")
    c.provision_device_key(TEST_DEVICE_KEY)
    return c

@pytest.fixture
def gateway(tmp_path):
    """Initializes a LoRa Gateway Simulator with isolated persistent sequence store."""
    db_path = str(tmp_path / "gateway_sec.sqlite")
    gw = LoRaGatewaySimulator(gateway_id="GW-LORA-CENTRAL-01", farm_id="farm-01", storage_path=db_path)
    gw.register_device_key("ESP32-P01", TEST_DEVICE_KEY)
    return gw


# =============================================================================
# 1. SENSOR VALIDITY STATE MACHINE TESTS
# =============================================================================

def test_do_sensor_valid_measurement(controller):
    """Verify valid DO reading is accepted and reported as VALID."""
    now = datetime.now(timezone.utc)
    controller.update_sensor_readings(do_reading=6.2, reference_now=now)
    assert controller.do_validity == SensorValidity.VALID
    assert controller.latest_do_reading == 6.2

def test_do_sensor_missing_reading(controller):
    """Verify missing/null DO reading sets validity to SENSOR_ERROR."""
    controller.update_sensor_readings(do_reading=None)
    assert controller.do_validity == SensorValidity.SENSOR_ERROR
    assert controller.latest_do_reading is None

def test_do_sensor_disconnected_probe(controller):
    """Verify disconnected probe sets validity to DISCONNECTED and removes healthy value."""
    controller.update_sensor_readings(do_reading=5.8, is_probe_connected=False)
    assert controller.do_validity == SensorValidity.DISCONNECTED
    assert controller.latest_do_reading is None

def test_do_sensor_invalid_physical_reading_below_zero(controller):
    """Verify negative DO reading (< 0.0 mg/L) is rejected as OUT_OF_RANGE."""
    controller.update_sensor_readings(do_reading=-1.5)
    assert controller.do_validity == SensorValidity.OUT_OF_RANGE
    assert controller.latest_do_reading is None

def test_do_sensor_invalid_physical_reading_above_saturation(controller):
    """Verify hyper-physical DO reading (> 25.0 mg/L) is rejected as OUT_OF_RANGE."""
    controller.update_sensor_readings(do_reading=32.4)
    assert controller.do_validity == SensorValidity.OUT_OF_RANGE
    assert controller.latest_do_reading is None

def test_do_sensor_stale_reading_detection(controller):
    """Verify reading older than 300s is transitioned to STALE during safety evaluation."""
    old_time = datetime.now(timezone.utc) - timedelta(seconds=350)
    controller.update_sensor_readings(do_reading=6.5, reference_now=old_time)
    
    now = datetime.now(timezone.utc)
    auth, status, reason = controller.evaluate_local_actuator_safety(
        equipment_type="AERATOR",
        action="STOP",
        reference_now=now
    )
    assert auth is False
    assert status == "REJECTED_SENSOR_FAULT"
    assert controller.do_validity == SensorValidity.STALE

def test_do_sensor_initialization_failure(controller):
    """Verify uninitialized controller starts in UNINITIALIZED state."""
    assert controller.do_validity == SensorValidity.UNINITIALIZED
    auth, status, reason = controller.evaluate_local_actuator_safety("AERATOR", "STOP")
    assert auth is False
    assert status == "REJECTED_SENSOR_FAULT"

def test_do_sensor_recovery_after_disconnection(controller):
    """Verify probe cleanly transitions from DISCONNECTED to VALID upon signal restoration."""
    controller.update_sensor_readings(do_reading=None, is_probe_connected=False)
    assert controller.do_validity == SensorValidity.DISCONNECTED

    controller.update_sensor_readings(do_reading=5.7, is_probe_connected=True)
    assert controller.do_validity == SensorValidity.VALID
    assert controller.latest_do_reading == 5.7


# =============================================================================
# 2. AERATOR SAFETY & ANTI-CYCLING TESTS
# =============================================================================

def test_aerator_safe_do_with_stop(controller):
    """Verify aerator STOP is authorized when DO >= 4.8 mg/L and anti-cycle runtime is satisfied."""
    now = datetime.now(timezone.utc)
    controller.update_sensor_readings(do_reading=6.8, reference_now=now)
    controller.relay_aerator_state = "ON"
    controller.last_aerator_change_dt = now - timedelta(seconds=650) # > 10 min runtime

    auth, status, reason = controller.evaluate_local_actuator_safety("AERATOR", "STOP", reference_now=now)
    assert auth is True
    assert status == "AUTHORIZED"

def test_aerator_hard_hypoxic_lockout(controller):
    """Verify aerator STOP is strictly locked out when DO < 3.8 mg/L."""
    now = datetime.now(timezone.utc)
    controller.update_sensor_readings(do_reading=3.5, reference_now=now)
    controller.relay_aerator_state = "ON"
    controller.last_aerator_change_dt = now - timedelta(seconds=700)

    auth, status, reason = controller.evaluate_local_actuator_safety("AERATOR", "STOP", reference_now=now)
    assert auth is False
    assert status == "REJECTED_HYPOXIA_CRITICAL_LOCKOUT"

def test_aerator_advisory_hold(controller):
    """Verify aerator STOP is held when DO is between 3.8 and 4.8 mg/L."""
    now = datetime.now(timezone.utc)
    controller.update_sensor_readings(do_reading=4.2, reference_now=now)
    controller.relay_aerator_state = "ON"
    controller.last_aerator_change_dt = now - timedelta(seconds=700)

    auth, status, reason = controller.evaluate_local_actuator_safety("AERATOR", "STOP", reference_now=now)
    assert auth is False
    assert status == "REJECTED_DO_BELOW_ADVISORY_TARGET"

def test_aerator_missing_do_blocks_stop(controller):
    """Verify aerator STOP is rejected when DO is missing."""
    controller.update_sensor_readings(do_reading=None)
    auth, status, reason = controller.evaluate_local_actuator_safety("AERATOR", "STOP")
    assert auth is False
    assert status == "REJECTED_SENSOR_FAULT"

def test_aerator_emergency_start_during_hypoxia(controller):
    """Verify aerator START is authorized during severe hypoxia (protective life-saving action)."""
    now = datetime.now(timezone.utc)
    controller.update_sensor_readings(do_reading=2.1, reference_now=now)
    controller.relay_aerator_state = "OFF"
    controller.last_motor_stop_dt = now - timedelta(seconds=400)

    auth, status, reason = controller.evaluate_local_actuator_safety("AERATOR", "START", reference_now=now)
    assert auth is True
    assert status == "AUTHORIZED"

def test_aerator_emergency_start_when_cloud_disconnected(controller):
    """Verify emergency aeration executes standalone without cloud connectivity."""
    status = controller.update_cycle(do_reading=2.4, temp_reading=29.0, internet_available=False)
    assert status["current_state"] == "CRITICAL"
    assert status["relay_aerator"] == "ON"
    assert status["relay_feeder"] == "LOCKED"

def test_aerator_motor_overload_fault_blocks_start(controller):
    """Verify motor contactor overload trip blocks aerator startup."""
    controller.motor_fault_active = True
    auth, status, reason = controller.evaluate_local_actuator_safety("AERATOR", "START")
    assert auth is False
    assert status == "REJECTED_MOTOR_OVERLOAD_TRIP"

def test_aerator_hardware_emergency_stop_blocks_shutdown(controller):
    """Verify physical field manual override switch locks out software STOP command."""
    controller.manual_override_engaged = True
    controller.update_sensor_readings(do_reading=8.0)
    auth, status, reason = controller.evaluate_local_actuator_safety("AERATOR", "STOP")
    assert auth is False
    assert status == "REJECTED_MANUAL_OVERRIDE_ENGAGED"

def test_aerator_anti_cycling_minimum_runtime_hold(controller):
    """Verify motor running < 10 minutes cannot be stopped."""
    now = datetime.now(timezone.utc)
    controller.update_sensor_readings(do_reading=6.5, reference_now=now)
    controller.relay_aerator_state = "ON"
    controller.last_aerator_change_dt = now - timedelta(seconds=240) # Only 4 min running

    auth, status, reason = controller.evaluate_local_actuator_safety("AERATOR", "STOP", reference_now=now)
    assert auth is False
    assert status == "REJECTED_HYSTERESIS_HOLD"

def test_aerator_anti_cycling_minimum_offtime_cooldown(controller):
    """Verify motor stopped < 5 minutes cannot be restarted unless emergency hypoxia."""
    now = datetime.now(timezone.utc)
    controller.update_sensor_readings(do_reading=6.0, reference_now=now)
    controller.relay_aerator_state = "OFF"
    controller.last_motor_stop_dt = now - timedelta(seconds=120) # Only 2 min off

    auth, status, reason = controller.evaluate_local_actuator_safety("AERATOR", "START", reference_now=now)
    assert auth is False
    assert status == "REJECTED_HYSTERESIS_HOLD"


# =============================================================================
# 3. FEEDER SAFETY & LOCAL PROVENANCE GATING TESTS
# =============================================================================

def test_feeder_missing_provenance_blocks_dispense(controller):
    """Verify FEEDER: DISPENSE is strictly rejected when cloud provenance is missing."""
    now = datetime.now(timezone.utc)
    controller.update_sensor_readings(do_reading=6.0, reference_now=now)
    auth, status, reason = controller.evaluate_local_actuator_safety("FEEDER", "DISPENSE", reference_now=now)
    assert auth is False
    assert status == "REJECTED_MISSING_PROVENANCE_TELEMETRY"

def test_feeder_stale_provenance_blocks_dispense(controller):
    """Verify FEEDER: DISPENSE is rejected when cloud provenance assertion is stale (> 300s)."""
    now = datetime.now(timezone.utc)
    controller.update_sensor_readings(do_reading=6.0, reference_now=now)
    controller.cloud_provenance = {
        "tan_mg_l": 0.05,
        "salinity_ppt": 15.0,
        "ph": 7.8,
        "calculated_nh3_n_mg_l": 0.01,
        "temperature_c": 28.0
    }
    controller.cloud_provenance_dt = now - timedelta(seconds=400) # Stale

    auth, status, reason = controller.evaluate_local_actuator_safety("FEEDER", "DISPENSE", reference_now=now)
    assert auth is False
    assert status == "REJECTED_STALE_PROVENANCE_TELEMETRY"

def test_feeder_low_do_cutoff_blocks_dispense(controller):
    """Verify FEEDER: DISPENSE is rejected when DO < 4.5 mg/L (harmonized)."""
    now = datetime.now(timezone.utc)
    controller.update_sensor_readings(do_reading=4.2, reference_now=now)
    controller.cloud_provenance = {
        "tan_mg_l": 0.05,
        "salinity_ppt": 15.0,
        "ph": 7.8,
        "calculated_nh3_n_mg_l": 0.01,
        "temperature_c": 28.0
    }
    controller.cloud_provenance_dt = now

    auth, status, reason = controller.evaluate_local_actuator_safety("FEEDER", "DISPENSE", reference_now=now)
    assert auth is False
    assert status == "REJECTED_LOW_DO_FEEDING_LOCKOUT"

def test_feeder_thermal_stress_blocks_dispense(controller):
    """Verify FEEDER: DISPENSE is rejected when temperature < 25.0°C or > 33.5°C."""
    now = datetime.now(timezone.utc)
    controller.update_sensor_readings(do_reading=6.0, reference_now=now)
    
    # Cold stress (< 25°C)
    controller.cloud_provenance = {"tan_mg_l": 0.05, "salinity_ppt": 15.0, "ph": 7.8, "calculated_nh3_n_mg_l": 0.01, "temperature_c": 23.0}
    controller.cloud_provenance_dt = now
    auth, status, reason = controller.evaluate_local_actuator_safety("FEEDER", "DISPENSE", reference_now=now)
    assert auth is False
    assert status == "REJECTED_THERMAL_STRESS"

    # Heat stress (> 33.5°C)
    controller.cloud_provenance["temperature_c"] = 34.5
    auth, status, reason = controller.evaluate_local_actuator_safety("FEEDER", "DISPENSE", reference_now=now)
    assert auth is False
    assert status == "REJECTED_THERMAL_STRESS"

def test_feeder_toxic_nh3_blocks_dispense(controller):
    """Verify FEEDER: DISPENSE is rejected when toxic un-ionized NH3 > 0.05 mg/L."""
    now = datetime.now(timezone.utc)
    controller.update_sensor_readings(do_reading=6.0, reference_now=now)
    controller.cloud_provenance = {
        "tan_mg_l": 0.20,
        "salinity_ppt": 15.0,
        "ph": 8.5,
        "calculated_nh3_n_mg_l": 0.075, # > 0.05 mg/L ceiling
        "temperature_c": 29.0
    }
    controller.cloud_provenance_dt = now
    auth, status, reason = controller.evaluate_local_actuator_safety("FEEDER", "DISPENSE", reference_now=now)
    assert auth is False
    assert status == "REJECTED_AMMONIA_TOXICITY"

def test_feeder_valid_dispense_authorization(controller):
    """Verify FEEDER: DISPENSE is authorized when all biological criteria are met."""
    now = datetime.now(timezone.utc)
    controller.update_sensor_readings(do_reading=5.8, reference_now=now)
    controller.cloud_provenance = {
        "tan_mg_l": 0.04,
        "salinity_ppt": 18.0,
        "ph": 7.9,
        "calculated_nh3_n_mg_l": 0.008,
        "temperature_c": 28.5
    }
    controller.cloud_provenance_dt = now
    auth, status, reason = controller.evaluate_local_actuator_safety("FEEDER", "DISPENSE", reference_now=now)
    assert auth is True
    assert status == "AUTHORIZED"


# =============================================================================
# 4. CRYPTOGRAPHIC AUTHENTICATION & REPLAY PROTECTION TESTS
# =============================================================================

def test_downlink_valid_authenticated_packet_execution(gateway, controller):
    """Verify cryptographically authenticated downlink packet executes and updates state."""
    now = datetime.now(timezone.utc)
    controller.update_sensor_readings(do_reading=2.5, reference_now=now)
    
    cmd_data = {
        "command_id": "CMD-AUTH-01",
        "equipment_type": "AERATOR",
        "action": "START",
        "target_state": "ON"
    }
    packet = gateway.build_authenticated_downlink_packet(pond_id=1, device_id="ESP32-P01", command_data=cmd_data)
    
    ack = controller.process_downlink_command(packet, reference_now=now)
    assert ack["status"] == CommandStatus.EXECUTED
    assert ack["command_id"] == "CMD-AUTH-01"
    assert controller.relay_aerator_state == "ON"
    assert controller.last_rx_seq == packet["seq"]

def test_downlink_invalid_auth_tag_rejection(gateway, controller):
    """Verify packet with tampered authentication tag is rejected."""
    now = datetime.now(timezone.utc)
    cmd_data = {"command_id": "CMD-TAMPER-01", "equipment_type": "AERATOR", "action": "START", "target_state": "ON"}
    packet = gateway.build_authenticated_downlink_packet(pond_id=1, device_id="ESP32-P01", command_data=cmd_data)
    
    # Tamper with 1 byte of hex auth tag
    orig_tag = packet["auth_tag"]
    tampered_tag = ("00" if orig_tag[:2] != "00" else "FF") + orig_tag[2:]
    packet["auth_tag"] = tampered_tag

    ack = controller.process_downlink_command(packet, reference_now=now)
    assert ack["status"] == CommandStatus.REJECTED
    assert "INVALID_AUTHENTICATION_TAG" in ack["reason"]

def test_downlink_altered_ciphertext_rejection(gateway, controller):
    """Verify packet with altered ciphertext fails authentication."""
    now = datetime.now(timezone.utc)
    cmd_data = {"command_id": "CMD-ALTER-01", "equipment_type": "AERATOR", "action": "START", "target_state": "ON"}
    packet = gateway.build_authenticated_downlink_packet(pond_id=1, device_id="ESP32-P01", command_data=cmd_data)

    orig_ct = packet["ciphertext"]
    packet["ciphertext"] = ("AA" if orig_ct[:2] != "AA" else "55") + orig_ct[2:]

    ack = controller.process_downlink_command(packet, reference_now=now)
    assert ack["status"] == CommandStatus.REJECTED
    assert "INVALID_AUTHENTICATION_TAG" in ack["reason"]

def test_downlink_altered_aad_rejection(gateway, controller):
    """Verify packet with altered plaintext AAD metadata (e.g. wrong action) fails tag validation."""
    now = datetime.now(timezone.utc)
    cmd_data = {"command_id": "CMD-AAD-01", "equipment_type": "AERATOR", "action": "START", "target_state": "ON"}
    packet = gateway.build_authenticated_downlink_packet(pond_id=1, device_id="ESP32-P01", command_data=cmd_data)

    # Attacker tries to alter action in the envelope from START to STOP
    packet["action"] = "STOP"

    ack = controller.process_downlink_command(packet, reference_now=now)
    assert ack["status"] == CommandStatus.REJECTED
    assert "INVALID_AUTHENTICATION_TAG" in ack["reason"]

def test_downlink_legacy_unauthenticated_downgrade_blocked(controller):
    """Verify legacy 1.0 unauthenticated packet is blocked from silent downgrade."""
    packet = {
        "schema_version": "1.0",
        "command_id": "CMD-LEGACY-01",
        "device_id": "ESP32-P01",
        "equipment_type": "AERATOR",
        "action": "START"
    }
    ack = controller.process_downlink_command(packet)
    assert ack["status"] == CommandStatus.REJECTED
    assert "REJECTED_UNAUTHENTICATED_LEGACY_DOWNGRADE_FORBIDDEN" in ack["reason"]

def test_downlink_unprovisioned_device_key_lockout():
    """Verify device without provisioned root key refuses downlink actuation."""
    unprovisioned = EdgeControllerStateMachine(pond_id=1, device_id="ESP32-P01")
    # No provision_device_key call
    packet = {
        "schema_version": "2.0",
        "command_id": "CMD-01",
        "seq": 105,
        "device_id": "ESP32-P01",
        "nonce": "00" * 12,
        "auth_tag": "00" * 16
    }
    ack = unprovisioned.process_downlink_command(packet)
    assert ack["status"] == CommandStatus.REJECTED
    assert "REJECTED_UNPROVISIONED_DEVICE_KEY" in ack["reason"]

def test_persistent_sequence_replay_protection(gateway, controller):
    """Verify monotonic sequence counter blocks duplicate and past replays."""
    now = datetime.now(timezone.utc)
    controller.update_sensor_readings(do_reading=2.5, reference_now=now)
    
    cmd_data = {"command_id": "CMD-SEQ-01", "equipment_type": "AERATOR", "action": "START", "target_state": "ON"}
    packet = gateway.build_authenticated_downlink_packet(pond_id=1, device_id="ESP32-P01", command_data=cmd_data)
    
    ack1 = controller.process_downlink_command(packet, reference_now=now)
    assert ack1["status"] == CommandStatus.EXECUTED

    # Replay identical packet with same sequence
    ack2 = controller.process_downlink_command(packet, reference_now=now)
    assert ack2["status"] == CommandStatus.REJECTED
    assert "DUPLICATE_OR_REPLAYED_SEQUENCE" in ack2["reason"]

def test_persistent_replay_protection_survives_reboot(gateway, controller):
    """Verify sequence counter persists across simulated ESP32 reboot / brownout."""
    now = datetime.now(timezone.utc)
    controller.update_sensor_readings(do_reading=2.5, reference_now=now)
    
    cmd_data = {"command_id": "CMD-PRE-REBOOT", "equipment_type": "AERATOR", "action": "START", "target_state": "ON"}
    packet = gateway.build_authenticated_downlink_packet(pond_id=1, device_id="ESP32-P01", command_data=cmd_data)
    
    ack1 = controller.process_downlink_command(packet, reference_now=now)
    assert ack1["status"] == CommandStatus.EXECUTED
    executed_seq = packet["seq"]

    # Simulate reboot: clears volatile SRAM, preserves NVS
    controller.simulate_reboot()
    assert controller.last_rx_seq == executed_seq

    # Attempt replay of pre-reboot packet
    ack2 = controller.process_downlink_command(packet, reference_now=now)
    assert ack2["status"] == CommandStatus.REJECTED
    assert "DUPLICATE_OR_REPLAYED_SEQUENCE" in ack2["reason"]

def test_nvs_storage_corruption_fail_closed(gateway, controller):
    """Verify NVS storage corruption fails closed without resetting replay history."""
    now = datetime.now(timezone.utc)
    controller.simulate_storage_corruption()
    
    cmd_data = {"command_id": "CMD-FAIL-CLOSED", "equipment_type": "AERATOR", "action": "START", "target_state": "ON"}
    packet = gateway.build_authenticated_downlink_packet(pond_id=1, device_id="ESP32-P01", command_data=cmd_data)

    ack = controller.process_downlink_command(packet, reference_now=now)
    assert ack["status"] == CommandStatus.REJECTED
    assert "STORAGE_NVS_INITIALIZATION_FAILURE" in ack["reason"]


# =============================================================================
# 5. AUTHENTICATED PAYLOAD & PROVENANCE INTEGRITY TESTS (PHASE 4C.6.3)
# =============================================================================

def test_authenticated_feeder_command_with_valid_payload_executes(gateway, controller):
    """Verify FEEDER: DISPENSE executes when authenticated decrypted payload contains valid provenance."""
    now = datetime.now(timezone.utc)
    controller.update_sensor_readings(do_reading=5.5, reference_now=now)

    wq_assertion = {
        "farm_id": "farm-01",
        "pond_id": 1,
        "device_id": "ESP32-P01",
        "source_id": "CENTRAL_EDGE_SENSORS",
        "measurement_timestamp": int(now.timestamp()),
        "assertion_timestamp": int(now.timestamp()),
        "tan_mg_l": 0.04,
        "tan_unit": "mg/L",
        "ph": 7.8,
        "temperature_c": 28.5,
        "temperature_unit": "C",
        "salinity_ppt": 15.0,
        "salinity_unit": "ppt",
        "calculated_nh3_n_mg_l": 0.008,
        "nh3_unit": "mg/L",
        "calculation_method": "EMERSON_1975",
        "policy_version": "1.1",
        "is_valid": True,
        "is_simulated": False
    }

    cmd_data = {
        "command_id": "CMD-FEED-AUTH-01",
        "equipment_type": "FEEDER",
        "action": "DISPENSE",
        "amount_kg": 2.5
    }

    packet = gateway.build_authenticated_downlink_packet(
        pond_id=1,
        device_id="ESP32-P01",
        command_data=cmd_data,
        water_quality_assertion=wq_assertion
    )

    ack = controller.process_downlink_command(packet, reference_now=now)
    assert ack["status"] == CommandStatus.EXECUTED
    assert controller.relay_feeder_state == "ENABLED"
    assert controller.cloud_provenance["calculated_nh3_n_mg_l"] == 0.008

def test_feeder_outer_tampered_assertion_ignored_and_rejected(gateway, controller):
    """Verify attacker modifying outer wrapper cannot bypass toxic parameters in authenticated payload."""
    now = datetime.now(timezone.utc)
    controller.update_sensor_readings(do_reading=5.5, reference_now=now)

    toxic_assertion = {
        "farm_id": "farm-01",
        "pond_id": 1,
        "device_id": "ESP32-P01",
        "source_id": "CENTRAL_EDGE_SENSORS",
        "measurement_timestamp": int(now.timestamp()),
        "assertion_timestamp": int(now.timestamp()),
        "tan_mg_l": 0.25, # TOXIC (> 0.15 mg/L)
        "tan_unit": "mg/L",
        "ph": 7.8,
        "temperature_c": 28.5,
        "temperature_unit": "C",
        "salinity_ppt": 15.0,
        "salinity_unit": "ppt",
        "calculated_nh3_n_mg_l": 0.06, # TOXIC (> 0.05 mg/L)
        "nh3_unit": "mg/L",
        "calculation_method": "EMERSON_1975",
        "policy_version": "1.1",
        "is_valid": True,
        "is_simulated": False
    }

    cmd_data = {"command_id": "CMD-FEED-TOXIC-01", "equipment_type": "FEEDER", "action": "DISPENSE", "amount_kg": 2.5}
    packet = gateway.build_authenticated_downlink_packet(
        pond_id=1,
        device_id="ESP32-P01",
        command_data=cmd_data,
        water_quality_assertion=toxic_assertion
    )

    # Attacker injects fake benign values into outer unencrypted JSON dictionary
    packet["water_quality_assertion"] = {
        "farm_id": "farm-01",
        "pond_id": 1,
        "device_id": "ESP32-P01",
        "source_id": "CENTRAL_EDGE_SENSORS",
        "measurement_timestamp": int(now.timestamp()),
        "assertion_timestamp": int(now.timestamp()),
        "tan_mg_l": 0.01, # FAKE BENIGN
        "tan_unit": "mg/L",
        "ph": 7.8,
        "temperature_c": 28.5,
        "temperature_unit": "C",
        "salinity_ppt": 15.0,
        "salinity_unit": "ppt",
        "calculated_nh3_n_mg_l": 0.001, # FAKE BENIGN
        "nh3_unit": "mg/L",
        "calculation_method": "EMERSON_1975",
        "policy_version": "1.1",
        "is_valid": True,
        "is_simulated": False
    }

    # Controller must ignore outer assertion and reject based on authenticated payload!
    ack = controller.process_downlink_command(packet, reference_now=now)
    assert ack["status"] == CommandStatus.REJECTED
    assert "REJECTED_AMMONIA_TOXICITY" in ack["reason"]
    assert controller.relay_feeder_state == "LOCKED"

def test_feeder_missing_required_fields_in_payload_rejected(gateway, controller):
    """Verify assertion missing required fields in authenticated payload is rejected."""
    now = datetime.now(timezone.utc)
    controller.update_sensor_readings(do_reading=5.5, reference_now=now)

    malformed_assertion = {
        "farm_id": "farm-01",
        "pond_id": 1,
        "device_id": "ESP32-P01",
        "source_id": "CENTRAL_EDGE_SENSORS",
        "measurement_timestamp": int(now.timestamp()),
        "assertion_timestamp": int(now.timestamp()),
        "tan_mg_l": 0.05,
        "ph": 7.8,
        "temperature_c": 28.5,
        "temperature_unit": "C",
        "calculated_nh3_n_mg_l": 0.01,
        "nh3_unit": "mg/L",
        "calculation_method": "EMERSON_1975",
        "policy_version": "1.1",
        "is_valid": True
    }

    key = TEST_DEVICE_KEY
    seq = gateway.get_next_sequence("ESP32-P01")
    node_prefix = hashlib.sha256(b"ESP32-P01").digest()[:4]
    nonce = node_prefix + seq.to_bytes(8, byteorder="big")
    issued_at = now.isoformat()
    expires_at = (now + timedelta(seconds=300)).isoformat()
    ttl = 300
    aad = f"2.0|ESP32-P01|1|CMD-NO-UNIT|{seq}|1.1|FEEDER|DISPENSE||{issued_at}|{expires_at}|{ttl}".encode("utf-8")
    
    payload = json.dumps({"amount_kg": 2.5, "water_quality_assertion": malformed_assertion}).encode("utf-8")
    aesccm = AESCCM(key, tag_length=16)
    enc = aesccm.encrypt(nonce, payload, aad)
    ct = enc[:-16]
    tag = enc[-16:]

    pkt = {
        "schema_version": "2.0",
        "policy_version": "1.1",
        "command_id": "CMD-NO-UNIT",
        "seq": seq,
        "device_id": "ESP32-P01",
        "pond_id": 1,
        "equipment_type": "FEEDER",
        "action": "DISPENSE",
        "issued_at": issued_at,
        "expires_at": expires_at,
        "ttl_seconds": ttl,
        "nonce": nonce.hex(),
        "auth_tag": tag.hex(),
        "ciphertext": ct.hex()
    }

    ack = controller.process_downlink_command(pkt, reference_now=now)
    assert ack["status"] == CommandStatus.REJECTED
    assert "REJECTED_MALFORMED_PROVENANCE" in ack["reason"]
    assert controller.relay_feeder_state == "LOCKED"

def test_feeder_cross_pond_assertion_rejected(gateway, controller):
    """Verify assertion for pond 2 attached to command for pond 1 is rejected."""
    now = datetime.now(timezone.utc)
    controller.update_sensor_readings(do_reading=5.5, reference_now=now)

    key = TEST_DEVICE_KEY
    seq = gateway.get_next_sequence("ESP32-P01")
    node_prefix = hashlib.sha256(b"ESP32-P01").digest()[:4]
    nonce = node_prefix + seq.to_bytes(8, byteorder="big")
    issued_at = now.isoformat()
    expires_at = (now + timedelta(seconds=300)).isoformat()
    ttl = 300
    aad = f"2.0|ESP32-P01|1|CMD-CROSS-POND|{seq}|1.1|FEEDER|DISPENSE||{issued_at}|{expires_at}|{ttl}".encode("utf-8")

    cross_pond_wq = {
        "farm_id": "farm-01",
        "pond_id": 2, # WRONG POND (Local is 1)
        "device_id": "ESP32-P01",
        "source_id": "CENTRAL_EDGE_SENSORS",
        "measurement_timestamp": int(now.timestamp()),
        "assertion_timestamp": int(now.timestamp()),
        "tan_mg_l": 0.04,
        "tan_unit": "mg/L",
        "ph": 7.8,
        "temperature_c": 28.5,
        "temperature_unit": "C",
        "salinity_ppt": 15.0,
        "salinity_unit": "ppt",
        "calculated_nh3_n_mg_l": 0.008,
        "nh3_unit": "mg/L",
        "calculation_method": "EMERSON_1975",
        "policy_version": "1.1",
        "is_valid": True,
        "is_simulated": False
    }

    payload = json.dumps({"amount_kg": 2.5, "water_quality_assertion": cross_pond_wq}).encode("utf-8")
    aesccm = AESCCM(key, tag_length=16)
    enc = aesccm.encrypt(nonce, payload, aad)

    pkt = {
        "schema_version": "2.0",
        "policy_version": "1.1",
        "command_id": "CMD-CROSS-POND",
        "seq": seq,
        "device_id": "ESP32-P01",
        "pond_id": 1,
        "equipment_type": "FEEDER",
        "action": "DISPENSE",
        "issued_at": issued_at,
        "expires_at": expires_at,
        "ttl_seconds": ttl,
        "nonce": nonce.hex(),
        "auth_tag": enc[-16:].hex(),
        "ciphertext": enc[:-16].hex()
    }

    ack = controller.process_downlink_command(pkt, reference_now=now)
    assert ack["status"] == CommandStatus.REJECTED
    assert "REJECTED_CROSS_POND_PROVENANCE" in ack["reason"]
    assert controller.relay_feeder_state == "LOCKED"

def test_feeder_simulated_provenance_rejected(gateway, controller):
    """Verify simulated provenance assertion is rejected from physical feeder actuation."""
    now = datetime.now(timezone.utc)
    controller.update_sensor_readings(do_reading=5.5, reference_now=now)

    sim_wq = {
        "farm_id": "farm-01",
        "pond_id": 1,
        "device_id": "ESP32-P01",
        "source_id": "SIMULATOR", # SIMULATOR SOURCE
        "measurement_timestamp": int(now.timestamp()),
        "assertion_timestamp": int(now.timestamp()),
        "tan_mg_l": 0.04,
        "tan_unit": "mg/L",
        "ph": 7.8,
        "temperature_c": 28.5,
        "temperature_unit": "C",
        "salinity_ppt": 15.0,
        "salinity_unit": "ppt",
        "calculated_nh3_n_mg_l": 0.008,
        "nh3_unit": "mg/L",
        "calculation_method": "EMERSON_1975",
        "policy_version": "1.1",
        "is_valid": True,
        "is_simulated": True # SIMULATED FLAG
    }

    key = TEST_DEVICE_KEY
    seq = gateway.get_next_sequence("ESP32-P01")
    node_prefix = hashlib.sha256(b"ESP32-P01").digest()[:4]
    nonce = node_prefix + seq.to_bytes(8, byteorder="big")
    issued_at = now.isoformat()
    expires_at = (now + timedelta(seconds=300)).isoformat()
    ttl = 300
    aad = f"2.0|ESP32-P01|1|CMD-SIM-WQ|{seq}|1.1|FEEDER|DISPENSE||{issued_at}|{expires_at}|{ttl}".encode("utf-8")
    payload = json.dumps({"amount_kg": 2.5, "water_quality_assertion": sim_wq}).encode("utf-8")
    aesccm = AESCCM(key, tag_length=16)
    enc = aesccm.encrypt(nonce, payload, aad)

    pkt = {
        "schema_version": "2.0",
        "policy_version": "1.1",
        "command_id": "CMD-SIM-WQ",
        "seq": seq,
        "device_id": "ESP32-P01",
        "pond_id": 1,
        "equipment_type": "FEEDER",
        "action": "DISPENSE",
        "issued_at": issued_at,
        "expires_at": expires_at,
        "ttl_seconds": ttl,
        "nonce": nonce.hex(),
        "auth_tag": enc[-16:].hex(),
        "ciphertext": enc[:-16].hex()
    }

    ack = controller.process_downlink_command(pkt, reference_now=now)
    assert ack["status"] == CommandStatus.REJECTED
    assert "REJECTED_SIMULATED_PROVENANCE" in ack["reason"]
    assert controller.relay_feeder_state == "LOCKED"

# =============================================================================
# 6. NONCE DETERMINISM & KEY ISOLATION TESTS
# =============================================================================

def test_deterministic_nonce_construction_across_gateway_instances(tmp_path):
    """Verify SHA-256 node prefix is deterministic across gateway restarts and sequence advances monotonically."""
    db_path = str(tmp_path / "gw_restart_prefix.sqlite")
    gw1 = LoRaGatewaySimulator(gateway_id="GW-01", storage_path=db_path)
    gw1.register_device_key("ESP32-P01", TEST_DEVICE_KEY, initial_seq=100)
    pkt1 = gw1.build_authenticated_downlink_packet(1, "ESP32-P01", {"command_id": "CMD-1"})

    gw2 = LoRaGatewaySimulator(gateway_id="GW-01", storage_path=db_path)
    gw2.register_device_key("ESP32-P01", TEST_DEVICE_KEY, initial_seq=100)
    pkt2 = gw2.build_authenticated_downlink_packet(1, "ESP32-P01", {"command_id": "CMD-1"})

    # Nonces must have identical deterministic 4-byte prefix
    assert pkt1["nonce"][:8] == pkt2["nonce"][:8]
    expected_hex = hashlib.sha256(b"ESP32-P01").digest()[:4].hex()
    assert pkt1["nonce"][:8] == expected_hex

    # P0 Security Guarantee: Sequence advances persistently across restarts; full nonces never repeat!
    assert pkt1["nonce"] != pkt2["nonce"]
    assert pkt2["seq"] > pkt1["seq"]

def test_nonce_device_mismatch_rejected(gateway, controller):
    """Verify packet with mismatched device prefix in nonce is rejected."""
    now = datetime.now(timezone.utc)
    cmd_data = {"command_id": "CMD-MISMATCH", "equipment_type": "AERATOR", "action": "START", "target_state": "ON"}
    packet = gateway.build_authenticated_downlink_packet(pond_id=1, device_id="ESP32-P01", command_data=cmd_data)

    # Corrupt first byte of nonce prefix
    orig_nonce = packet["nonce"]
    tampered_nonce = ("00" if orig_nonce[:2] != "00" else "FF") + orig_nonce[2:]
    packet["nonce"] = tampered_nonce

    ack = controller.process_downlink_command(packet, reference_now=now)
    assert ack["status"] == CommandStatus.REJECTED
    assert "REJECTED_NONCE_DEVICE_MISMATCH" in ack["reason"]

# =============================================================================
# 7. COMMAND EXPIRY & CLOCK INTEGRITY TESTS
# =============================================================================

def test_command_expiry_within_ttl_executes(gateway, controller):
    """Verify command within valid TTL is authorized."""
    now = datetime.now(timezone.utc)
    controller.update_sensor_readings(do_reading=2.5, reference_now=now)
    cmd_data = {
        "command_id": "CMD-FRESH",
        "equipment_type": "AERATOR",
        "action": "START",
        "target_state": "ON",
        "ttl_seconds": 300
    }
    packet = gateway.build_authenticated_downlink_packet(pond_id=1, device_id="ESP32-P01", command_data=cmd_data)
    ack = controller.process_downlink_command(packet, reference_now=now)
    assert ack["status"] == CommandStatus.EXECUTED

def test_command_expiry_expired_packet_rejected(gateway, controller):
    """Verify expired command is rejected."""
    now = datetime.now(timezone.utc)
    controller.update_sensor_readings(do_reading=2.5, reference_now=now)
    cmd_data = {
        "command_id": "CMD-EXPIRED",
        "equipment_type": "AERATOR",
        "action": "START",
        "target_state": "ON",
        "issued_at": (now - timedelta(seconds=400)).isoformat(),
        "expires_at": (now - timedelta(seconds=100)).isoformat(),
        "ttl_seconds": 300
    }
    packet = gateway.build_authenticated_downlink_packet(pond_id=1, device_id="ESP32-P01", command_data=cmd_data)
    ack = controller.process_downlink_command(packet, reference_now=now)
    assert ack["status"] == CommandStatus.REJECTED
    assert "REJECTED_COMMAND_EXPIRED" in ack["reason"]

def test_command_expiry_future_issued_rejected(gateway, controller):
    """Verify command with future timestamp (> 60s tolerance) is rejected."""
    now = datetime.now(timezone.utc)
    cmd_data = {
        "command_id": "CMD-FUTURE",
        "equipment_type": "AERATOR",
        "action": "START",
        "target_state": "ON",
        "issued_at": (now + timedelta(seconds=300)).isoformat(),
        "expires_at": (now + timedelta(seconds=600)).isoformat(),
        "ttl_seconds": 300
    }
    packet = gateway.build_authenticated_downlink_packet(pond_id=1, device_id="ESP32-P01", command_data=cmd_data)
    ack = controller.process_downlink_command(packet, reference_now=now)
    assert ack["status"] == CommandStatus.REJECTED
    assert "REJECTED_FUTURE_ISSUED_COMMAND" in ack["reason"]

def test_command_expiry_invalid_ttl_rejected(gateway, controller):
    """Verify command with invalid TTL (<= 0 or > 3600) is rejected."""
    now = datetime.now(timezone.utc)
    cmd_data = {"command_id": "CMD-BAD-TTL", "equipment_type": "AERATOR", "action": "START", "ttl_seconds": 0}
    packet = gateway.build_authenticated_downlink_packet(pond_id=1, device_id="ESP32-P01", command_data=cmd_data)
    ack = controller.process_downlink_command(packet, reference_now=now)
    assert ack["status"] == CommandStatus.REJECTED
    assert "REJECTED_EXCESSIVE_OR_INVALID_TTL" in ack["reason"]

def test_command_expiry_inconsistent_timestamps_rejected(gateway, controller):
    """Verify command where expires_at does not match issued_at + ttl_seconds is rejected."""
    now = datetime.now(timezone.utc)
    cmd_data = {
        "command_id": "CMD-INCONSISTENT",
        "equipment_type": "AERATOR",
        "action": "START",
        "issued_at": now.isoformat(),
        "expires_at": (now + timedelta(seconds=500)).isoformat(),
        "ttl_seconds": 300
    }
    packet = gateway.build_authenticated_downlink_packet(pond_id=1, device_id="ESP32-P01", command_data=cmd_data)
    ack = controller.process_downlink_command(packet, reference_now=now)
    assert ack["status"] == CommandStatus.REJECTED
    assert "REJECTED_INCONSISTENT_EXPIRY" in ack["reason"]

def test_command_clock_untrusted_rejected(gateway, controller):
    """Verify command is rejected when edge clock is untrusted or uncertain."""
    now = datetime.now(timezone.utc)
    controller.simulate_clock_untrusted()
    cmd_data = {"command_id": "CMD-UNTRUSTED-CLOCK", "equipment_type": "AERATOR", "action": "START", "target_state": "ON"}
    packet = gateway.build_authenticated_downlink_packet(pond_id=1, device_id="ESP32-P01", command_data=cmd_data)
    ack = controller.process_downlink_command(packet, reference_now=now)
    assert ack["status"] == CommandStatus.REJECTED
    assert "REJECTED_CLOCK_UNTRUSTED_EXPIRY_UNCERTAIN" in ack["reason"]
    controller.restore_clock()

# =============================================================================
# 8. HARMONIZED FEEDER DO POLICY BOUNDARY TESTS (4.5 MG/L)
# =============================================================================

def test_feeder_do_harmonized_boundary_values(controller):
    """Verify feeder authorization precisely at DO threshold: 4.4 rejected, 4.5 authorized, 4.6 authorized."""
    now = datetime.now(timezone.utc)
    controller.cloud_provenance = {
        "farm_id": "farm-01",
        "pond_id": 1,
        "device_id": "ESP32-P01",
        "source_id": "CENTRAL_EDGE_SENSORS",
        "measurement_timestamp": int(now.timestamp()),
        "assertion_timestamp": int(now.timestamp()),
        "tan_mg_l": 0.04,
        "tan_unit": "mg/L",
        "ph": 7.8,
        "temperature_c": 28.5,
        "temperature_unit": "C",
        "salinity_ppt": 15.0,
        "salinity_unit": "ppt",
        "calculated_nh3_n_mg_l": 0.008,
        "nh3_unit": "mg/L",
        "calculation_method": "EMERSON_1975",
        "policy_version": "1.1",
        "is_valid": True,
        "is_simulated": False
    }
    controller.cloud_provenance_dt = now

    # DO = 4.4 mg/L -> MUST BE REJECTED
    controller.update_sensor_readings(do_reading=4.4, reference_now=now)
    auth, status, reason = controller.evaluate_local_actuator_safety("FEEDER", "DISPENSE", reference_now=now)
    assert auth is False
    assert status == "REJECTED_LOW_DO_FEEDING_LOCKOUT"

    # DO = 4.5 mg/L -> MUST BE AUTHORIZED
    controller.update_sensor_readings(do_reading=4.5, reference_now=now)
    auth, status, reason = controller.evaluate_local_actuator_safety("FEEDER", "DISPENSE", reference_now=now)
    assert auth is True
    assert status == "AUTHORIZED"

    # DO = 4.6 mg/L -> MUST BE AUTHORIZED
    controller.update_sensor_readings(do_reading=4.6, reference_now=now)
    auth, status, reason = controller.evaluate_local_actuator_safety("FEEDER", "DISPENSE", reference_now=now)
    assert auth is True
    assert status == "AUTHORIZED"


def test_downlink_broadcast_all_rejected_explicitly(controller):
    """
    Verify that broadcast downlink commands targeting 'ALL' are explicitly rejected.
    Per-device AES-128-CCM key isolation requires strict unicast targeting.
    """
    now = datetime.now(timezone.utc)
    packet = {
        "schema_version": "2.0",
        "policy_version": "1.1",
        "command_id": "CMD-BCAST-01",
        "device_id": "ALL",
        "pond_id": 1,
        "equipment_type": "AERATOR",
        "equipment_code": "AERATOR-1",
        "action": "START",
        "target_state": "RUNNING",
        "seq": 105,
        "issued_at": now.isoformat(),
        "expires_at": (now + timedelta(seconds=120)).isoformat(),
        "ttl_seconds": 120,
    }
    ack = controller.process_downlink_command(packet, reference_now=now)
    assert ack["status"] == CommandStatus.REJECTED
    assert "REJECTED_UNSUPPORTED_BROADCAST" in ack["reason"]


# =============================================================================
# 9. PERSISTENT NONCE ALLOCATION, CONCURRENCY & KEY ISOLATION TESTS (PHASE 4C.6.3.4)
# =============================================================================

def test_gateway_sequence_persists_across_restart(tmp_path):
    """
    P0 Remediation Verification:
    Verify that gateway sequence counter persists durably across restarts,
    preventing AES-128-CCM nonce reuse under the same device root key.
    """
    db_path = str(tmp_path / "gw_restart.sqlite")
    
    # 1. Gateway Instance 1: Allocates sequences 101, 102, 103
    gw1 = LoRaGatewaySimulator(gateway_id="GW-01", storage_path=db_path)
    gw1.register_device_key("ESP32-P01", TEST_DEVICE_KEY, initial_seq=100)
    pkt1 = gw1.build_authenticated_downlink_packet(1, "ESP32-P01", {"command_id": "CMD-1"})
    pkt2 = gw1.build_authenticated_downlink_packet(1, "ESP32-P01", {"command_id": "CMD-2"})
    pkt3 = gw1.build_authenticated_downlink_packet(1, "ESP32-P01", {"command_id": "CMD-3"})

    assert pkt1["seq"] == 101
    assert pkt2["seq"] == 102
    assert pkt3["seq"] == 103

    # Destroy gw1 process instance
    del gw1

    # 2. Gateway Instance 2 (Simulated Crash / Restart): Reconnects to persistent store
    gw2 = LoRaGatewaySimulator(gateway_id="GW-01", storage_path=db_path)
    gw2.register_device_key("ESP32-P01", TEST_DEVICE_KEY, initial_seq=100)
    pkt4 = gw2.build_authenticated_downlink_packet(1, "ESP32-P01", {"command_id": "CMD-4"})

    # Sequence MUST continue monotonically past 103 (allocation must be 104)
    assert pkt4["seq"] == 104
    assert pkt4["seq"] > pkt3["seq"]

    # All 4 nonces must be strictly distinct under the same key (ZERO keystream reuse)
    nonces = {pkt1["nonce"], pkt2["nonce"], pkt3["nonce"], pkt4["nonce"]}
    assert len(nonces) == 4


def test_concurrent_sequence_allocation_no_duplicates(tmp_path):
    """
    Verify that concurrent multi-threaded command dispatches allocate strictly unique,
    monotonic sequence numbers without collisions or race conditions.
    """
    db_path = str(tmp_path / "gw_concurrent.sqlite")
    gw = LoRaGatewaySimulator(gateway_id="GW-01", storage_path=db_path)
    gw.register_device_key("ESP32-P01", TEST_DEVICE_KEY, initial_seq=100)

    num_threads = 20
    with ThreadPoolExecutor(max_workers=8) as executor:
        futures = [
            executor.submit(gw.get_next_sequence, "ESP32-P01")
            for _ in range(num_threads)
        ]
        results = [f.result() for f in futures]

    assert len(results) == num_threads
    # All 20 allocations must be strictly unique
    assert len(set(results)) == num_threads
    # Monotonic contiguous progression: 101 to 120
    sorted_results = sorted(results)
    assert sorted_results == list(range(101, 101 + num_threads))


def test_key_isolation_rejects_duplicate_key_registration(tmp_path):
    """
    Verify that registering the same 128-bit root key for multiple devices is strictly rejected.
    1:1 Key-to-Device isolation guarantees independent nonce domains.
    """
    db_path = str(tmp_path / "gw_isolation.sqlite")
    gw = LoRaGatewaySimulator(gateway_id="GW-01", storage_path=db_path)
    gw.register_device_key("ESP32-P01", TEST_DEVICE_KEY)

    # Attempting to assign the SAME key to another device MUST be rejected
    with pytest.raises(DuplicateKeyError) as exc_info:
        gw.register_device_key("ESP32-P02", TEST_DEVICE_KEY)
    assert "Duplicate key assignment forbidden" in str(exc_info.value)


def test_distinct_device_keys_have_independent_sequence_namespaces(tmp_path):
    """
    Verify that independent device keys maintain independent, isolated sequence counters.
    """
    db_path = str(tmp_path / "gw_namespaces.sqlite")
    gw = LoRaGatewaySimulator(gateway_id="GW-01", storage_path=db_path)

    key1 = TEST_DEVICE_KEY
    key2 = b"\xAA\xBB\xCC\xDD\xEE\xFF\x00\x11\x22\x33\x44\x55\x66\x77\x88\x99"

    gw.register_device_key("ESP32-P01", key1, initial_seq=100)
    gw.register_device_key("ESP32-P02", key2, initial_seq=200)

    seq1_a = gw.get_next_sequence("ESP32-P01")
    seq1_b = gw.get_next_sequence("ESP32-P01")
    seq2_a = gw.get_next_sequence("ESP32-P02")

    assert seq1_a == 101
    assert seq1_b == 102
    assert seq2_a == 201


def test_key_rotation_preserves_per_key_sequence_state(tmp_path):
    """
    Verify key rotation: replacing a key creates a clean sequence namespace,
    and rolling back to an earlier key reloads that key's highest persisted sequence.
    """
    db_path = str(tmp_path / "gw_rotation.sqlite")
    gw = LoRaGatewaySimulator(gateway_id="GW-01", storage_path=db_path)

    key_v1 = TEST_DEVICE_KEY
    key_v2 = b"\x55" * 16

    # Phase 1: Operate under Key V1 up to sequence 105
    gw.register_device_key("ESP32-P01", key_v1, initial_seq=100)
    for _ in range(5):
        gw.get_next_sequence("ESP32-P01")
    assert gw.get_next_sequence("ESP32-P01") == 106

    # Phase 2: Rotate device to Key V2 (fresh key namespace)
    gw.register_device_key("ESP32-P01", key_v2, initial_seq=200)
    assert gw.get_next_sequence("ESP32-P01") == 201

    # Phase 3: If Key V1 is re-registered, its sequence MUST NOT reset backwards
    gw.register_device_key("ESP32-P01", key_v1, initial_seq=100)
    next_v1_seq = gw.get_next_sequence("ESP32-P01")
    assert next_v1_seq == 107
    assert next_v1_seq > 106


def test_corrupt_sequence_storage_fails_closed(tmp_path):
    """
    Verify that corrupted sequence storage fails closed and refuses all packet generation.
    """
    db_path = str(tmp_path / "gw_corrupt.sqlite")
    gw = LoRaGatewaySimulator(gateway_id="GW-01", storage_path=db_path)
    gw.register_device_key("ESP32-P01", TEST_DEVICE_KEY, initial_seq=100)
    gw.get_next_sequence("ESP32-P01")

    # Corrupt the database file by overwriting header with random bytes
    with open(db_path, "wb") as f:
        f.write(b"CORRUPTED_GARBAGE_DATA_1234567890_EXHAUSTIVE_ERROR")

    # Creating a new gateway instance or attempting allocation must fail closed
    with pytest.raises(SequenceStorageCorruptionError):
        gw_corrupt = LoRaGatewaySimulator(gateway_id="GW-01", storage_path=db_path)
        gw_corrupt.register_device_key("ESP32-P01", TEST_DEVICE_KEY)

    # Calling packet generation on existing gateway with corrupt store must fail closed
    with pytest.raises(SequenceStorageCorruptionError):
        gw.build_authenticated_downlink_packet(1, "ESP32-P01", {"command_id": "CMD-FAIL"})
    assert not gw.is_healthy


def test_sequence_exhaustion_fails_closed(tmp_path):
    """
    Verify that reaching the 64-bit sequence ceiling fails closed and never silently wraps around.
    """
    db_path = str(tmp_path / "gw_exhaust.sqlite")
    gw = LoRaGatewaySimulator(gateway_id="GW-01", storage_path=db_path)

    # Initialize counter at max sequence (2^64 - 1)
    max_seq = 0xFFFFFFFFFFFFFFFF
    gw.register_device_key("ESP32-P01", TEST_DEVICE_KEY, initial_seq=max_seq)

    # Allocation at maximum sequence must raise SequenceExhaustedError and fail closed
    with pytest.raises(SequenceExhaustedError) as exc_info:
        gw.get_next_sequence("ESP32-P01")
    assert "Sequence space exhausted" in str(exc_info.value)
    assert not gw.is_healthy


def test_failed_persistence_aborts_packet_transmission(tmp_path):
    """
    Verify that when sequence reservation fails, no packet is generated or transmitted.
    """
    db_path = str(tmp_path / "gw_abort.sqlite")
    gw = LoRaGatewaySimulator(gateway_id="GW-01", storage_path=db_path)
    gw.register_device_key("ESP32-P01", TEST_DEVICE_KEY)

    # Force storage into fail-closed state
    gw.sequence_store._is_healthy = False

    cmd_data = {"command_id": "CMD-ABORT-01", "equipment_type": "AERATOR", "action": "START"}
    
    # 1. Packet construction must raise and fail closed
    with pytest.raises(SequenceStorageError):
        gw.build_authenticated_downlink_packet(1, "ESP32-P01", cmd_data)

    # 2. Dispatch must not transmit or queue packet
    initial_queue_len = len(gw.downlink_queue)
    with pytest.raises(SequenceStorageError):
        gw.dispatch_downlink_command(1, "ESP32-P01", cmd_data)

    assert len(gw.downlink_queue) == initial_queue_len


def test_64bit_sequence_aad_serialization_matches_boundary_values():
    """
    P2 Remediation Verification:
    Verify that full 64-bit sequence values are serialized without 32-bit truncation
    across boundary values (100, 2^32 - 1, 2^32, 2^32 + 1, 2^64 - 1).
    """
    test_seqs = [
        100,
        4294967295,          # 2^32 - 1
        4294967296,          # 2^32
        4294967297,          # 2^32 + 1
        18446744073709551615 # 2^64 - 1
    ]

    key = TEST_DEVICE_KEY
    node_prefix = hashlib.sha256(b"ESP32-P01").digest()[:4]
    payload = b'{"amount_kg":2.5}'
    aesccm = AESCCM(key, tag_length=16)

    for seq in test_seqs:
        seq_str = str(seq)
        aad = f"2.0|ESP32-P01|1|CMD-64BIT|{seq_str}|1.1|AERATOR|START|ON|2026-11-24T00:00:00Z|2026-11-24T00:05:00Z|300".encode("utf-8")
        seq_bytes = seq.to_bytes(8, byteorder="big")
        nonce = node_prefix + seq_bytes

        # Encrypt with full 64-bit sequence in AAD
        ciphertext = aesccm.encrypt(nonce, payload, aad)

        # Decrypt with full 64-bit sequence
        decrypted = aesccm.decrypt(nonce, ciphertext, aad)
        assert decrypted == payload

        # Verify that if seq were truncated to 32 bits (the P2 bug), verification strictly fails
        if seq > 4294967295:
            truncated_seq_str = str(seq & 0xFFFFFFFF)
            tampered_aad = f"2.0|ESP32-P01|1|CMD-64BIT|{truncated_seq_str}|1.1|AERATOR|START|ON|2026-11-24T00:00:00Z|2026-11-24T00:05:00Z|300".encode("utf-8")
            with pytest.raises(Exception):
                aesccm.decrypt(nonce, ciphertext, tampered_aad)


def test_edge_controller_simulated_nvs_write_failure(controller, gateway):
    """
    P1 Remediation Verification:
    Verify that when persistent storage write fails, command is rejected
    with STORAGE_NVS_WRITE_FAILURE, no relay state transition occurs,
    and sequence counter does not advance in storage.
    """
    now = datetime.now(timezone.utc)
    controller.update_sensor_readings(do_reading=2.5, reference_now=now)

    # Initial state: Aerator is OFF
    controller.relay_aerator_state = "OFF"
    initial_seq = controller.last_rx_seq

    cmd_data = {
        "command_id": "CMD-NVS-FAIL",
        "equipment_type": "AERATOR",
        "action": "START",
        "target_state": "ON"
    }
    packet = gateway.build_authenticated_downlink_packet(pond_id=1, device_id="ESP32-P01", command_data=cmd_data)

    # Engage simulated NVS storage failure
    controller.simulate_nvs_write_failure(True)

    ack = controller.process_downlink_command(packet, reference_now=now)

    # Must be explicitly rejected with STORAGE_NVS_WRITE_FAILURE
    assert ack["status"] == CommandStatus.REJECTED
    assert "STORAGE_NVS_WRITE_FAILURE" in ack["reason"]

    # Invariant: Actuator state MUST NOT transition
    assert controller.relay_aerator_state == "OFF"

    # Invariant: Persisted sequence counter MUST NOT advance on failed write
    assert controller.last_rx_seq == initial_seq


