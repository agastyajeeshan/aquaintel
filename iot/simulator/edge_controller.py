"""
AquaIntel — Firmware-Equivalent Edge Controller & State Machine
Simulates the ESP32 Pond Master local execution runtime in pure Python.
Enforces local safety supremacy, sensor validity state machine, anti-cycle hysteresis,
AES-128-CCM cryptographic authentication, persistent NVS sequence tracking,
local NH3 provenance gating, and pre-actuation safety gates.
"""

import math
import json
import hashlib
from datetime import datetime, timezone, timedelta
from typing import Dict, Any, Optional, List, Tuple
from cryptography.hazmat.primitives.ciphers.aead import AESCCM

class SensorValidity:
    UNINITIALIZED = "UNINITIALIZED"
    VALID = "VALID"
    STALE = "STALE"
    DISCONNECTED = "DISCONNECTED"
    SENSOR_ERROR = "SENSOR_ERROR"
    OUT_OF_RANGE = "OUT_OF_RANGE"

class CommandStatus:
    RECEIVED = "RECEIVED"
    VALIDATED = "VALIDATED"
    REJECTED = "REJECTED"
    AUTHORIZED = "AUTHORIZED"
    OUTPUT_REQUESTED = "OUTPUT_REQUESTED"
    EXECUTED = "EXECUTED"
    FAILED = "FAILED"
    EXPIRED = "EXPIRED"

class EdgeControllerStateMachine:
    """
    Firmware-Equivalent State Machine for ESP32 Pond Master Edge Controller.
    Operates locally at the pond bank with ZERO dependency on cloud or internet.
    Enforces local safety supremacy: cloud commands CANNOT override local biological safety.
    """

    PROTOCOL_VERSION = "2.0"
    POLICY_VERSION = "1.1"

    STATES = [
        "NORMAL",
        "WARNING",
        "CRITICAL",
        "SENSOR_FAULT",
        "ACTUATOR_FAULT",
        "COMMUNICATION_LOSS",
        "MANUAL_OVERRIDE",
        "RECOVERY"
    ]

    # Biological Safety Limits (Litopenaeus vannamei) — Harmonized Contract
    DO_CRITICAL_CUTOFF = 3.0    # mg/L — Emergency hypoxia cutoff
    DO_AERATOR_LOCKOUT = 3.8    # mg/L — Hard safety lockout: aerator STOP strictly forbidden
    DO_AERATOR_ADVISORY = 4.8   # mg/L — Operational advisory hold: aerator STOP held
    DO_SAFE_TARGET = 5.5        # mg/L — Safe DO hysteresis target
    DO_MIN_FEEDING = 4.5        # mg/L — Minimum DO permitted for feeding (harmonized)
    MIN_SAFE_TEMP_C = 25.0      # °C — Optimal shrimp feeding band minimum
    MAX_SAFE_TEMP_C = 33.5      # °C — Thermal stress ceiling
    MAX_TAN_MG_L = 0.15         # mg/L — Total Ammonia Nitrogen ceiling
    MAX_NH3_N_MG_L = 0.05       # mg/L — Toxic un-ionized ammonia ceiling

    DO_PHYSICAL_MIN = 0.0       # mg/L — Sensor physical bounds
    DO_PHYSICAL_MAX = 25.0      # mg/L — Sensor physical bounds
    DO_MAX_AGE_SEC = 300        # 5 minutes — Maximum sensor observation age
    PROVENANCE_MAX_AGE_SEC = 300# 5 minutes — Maximum cloud provenance age

    MIN_MOTOR_RUNTIME_SEC = 600 # 10 minutes anti-cycle motor runtime
    MIN_MOTOR_OFFTIME_SEC = 300 # 5 minutes anti-cycle restart cooldown
    SALINITY_MAX_AGE_SEC = 7200 # 2 hours salinity freshness requirement

    SUPPORTED_EQUIPMENT_ACTIONS = {
        "AERATOR": ["START", "STOP", "BOOST", "CASCADE", "SET_STATE"],
        "BACKUP_AERATOR": ["START", "STOP", "BOOST", "CASCADE", "SET_STATE"],
        "FEEDER": ["DISPENSE", "FEED", "STOP", "SUSPEND", "LOCKOUT", "SET_STATE"]
    }

    FORBIDDEN_EQUIPMENT = ["CHEMICAL_DOSER", "MEDICATION_PUMP", "CHLORINATOR", "OZONE_GENERATOR"]
    FORBIDDEN_ACTIONS = ["DOSE", "APPLY_MEDICATION", "CHLORINATE", "OZONATE"]

    def __init__(self, pond_id: int = 1, device_id: str = "ESP32-P01"):
        self.pond_id = pond_id
        self.device_id = device_id
        self.current_state = "NORMAL"
        self.local_buffer: List[Dict[str, Any]] = []
        self.relay_aerator_state = "ON"    # Default fail-safe boot posture: aerator ON
        self.relay_feeder_state = "LOCKED" # Default fail-safe boot posture: feeder LOCKED
        self.last_state_change = datetime.now(timezone.utc)
        self.manual_override_engaged = False
        self.motor_fault_active = False

        # Monotonic and timestamp trackers
        self.last_aerator_change_dt: Optional[datetime] = datetime.now(timezone.utc)
        self.last_motor_stop_dt: Optional[datetime] = None
        self.last_do_sample_dt: Optional[datetime] = None
        self.latest_do_reading: Optional[float] = None
        self.do_validity = SensorValidity.UNINITIALIZED

        # Persistent Storage (Simulated ESP32 NVS)
        self.nvs_healthy = True
        self.last_rx_seq = 0
        self.device_root_key: Optional[bytes] = None
        self.device_key_provisioned = False

        # Cloud Provenance Water Quality Telemetry
        self.cloud_provenance: Optional[Dict[str, Any]] = None
        self.cloud_provenance_dt: Optional[datetime] = None

        # Multi-parameter telemetry cache for feeding safety
        self.latest_temp_reading: Optional[float] = None
        self.last_temp_sample_dt: Optional[datetime] = None
        self.latest_tan_reading: Optional[float] = None
        self.last_tan_sample_dt: Optional[datetime] = None
        self.latest_salinity_reading: Optional[float] = None
        self.last_salinity_sample_dt: Optional[datetime] = None
        self.latest_ph_reading: Optional[float] = None
        self.last_ph_sample_dt: Optional[datetime] = None

        # Telemetry counter
        self.telemetry_seq = 0
        self.clock_trusted = True
        self.nvs_write_failure_active = False

    def simulate_clock_untrusted(self):
        """Simulates an edge node without a trustworthy clock or NTP synchronization."""
        self.clock_trusted = False

    def restore_clock(self):
        """Restores trusted clock status."""
        self.clock_trusted = True

    def simulate_nvs_write_failure(self, fail: bool = True):
        """Simulates failure of non-volatile storage flash writes for testing."""
        self.nvs_write_failure_active = fail

    def provision_device_key(self, key_bytes: bytes):
        """Provisions the 16-byte root AES key into simulated NVS."""
        if len(key_bytes) != 16:
            raise ValueError("Root key must be 16 bytes.")
        self.device_root_key = key_bytes
        self.device_key_provisioned = True

    def simulate_reboot(self):
        """Simulates an ESP32 hardware restart or brownout."""
        # Non-volatile storage persists in flash
        persisted_seq = self.last_rx_seq
        persisted_key = self.device_root_key
        persisted_prov = self.device_key_provisioned
        nvs_health = self.nvs_healthy

        # Re-initialize volatile state
        self.__init__(pond_id=self.pond_id, device_id=self.device_id)

        # Restore from simulated NVS
        self.last_rx_seq = persisted_seq
        self.device_root_key = persisted_key
        self.device_key_provisioned = persisted_prov
        self.nvs_healthy = nvs_health

    def simulate_storage_corruption(self):
        """Simulates NVS flash corruption, triggering fail-closed state."""
        self.nvs_healthy = False

    def update_sensor_readings(
        self,
        do_reading: Optional[float],
        temp_reading: Optional[float] = None,
        tan_reading: Optional[float] = None,
        salinity_reading: Optional[float] = None,
        ph_reading: Optional[float] = None,
        is_probe_connected: bool = True,
        reference_now: Optional[datetime] = None
    ):
        """
        Updates optical DO and auxiliary water quality observations with explicit validity checks.
        Zero fabricated healthy readings.
        """
        now = reference_now or datetime.now(timezone.utc)
        
        if not is_probe_connected:
            self.do_validity = SensorValidity.DISCONNECTED
            self.latest_do_reading = None
        elif do_reading is None:
            self.do_validity = SensorValidity.SENSOR_ERROR
            self.latest_do_reading = None
        elif math.isnan(do_reading) or do_reading < self.DO_PHYSICAL_MIN or do_reading > self.DO_PHYSICAL_MAX:
            self.do_validity = SensorValidity.OUT_OF_RANGE
            self.latest_do_reading = None
        else:
            self.do_validity = SensorValidity.VALID
            self.latest_do_reading = round(do_reading, 2)
            self.last_do_sample_dt = now

        if temp_reading is not None:
            self.latest_temp_reading = temp_reading
            self.last_temp_sample_dt = now
        if tan_reading is not None:
            self.latest_tan_reading = tan_reading
            self.last_tan_sample_dt = now
        if salinity_reading is not None:
            self.latest_salinity_reading = salinity_reading
            self.last_salinity_sample_dt = now
        if ph_reading is not None:
            self.latest_ph_reading = ph_reading
            self.last_ph_sample_dt = now

    def update_cycle(
        self,
        do_reading: Optional[float],
        temp_reading: Optional[float] = None,
        internet_available: bool = True,
        manual_switch: bool = False,
        is_probe_connected: bool = True,
        motor_fault: bool = False,
        reference_now: Optional[datetime] = None
    ) -> Dict[str, Any]:
        """
        Periodic autonomous execution cycle at pond edge.
        Preserves backward compatibility while enforcing strict sensor validity.
        """
        now = reference_now or datetime.now(timezone.utc)
        prev_state = self.current_state

        self.update_sensor_readings(
            do_reading=do_reading,
            temp_reading=temp_reading,
            is_probe_connected=is_probe_connected,
            reference_now=now
        )
        self.manual_override_engaged = manual_switch
        self.motor_fault_active = motor_fault

        # 1. Manual hardware override takes absolute precedence
        if manual_switch:
            self.current_state = "MANUAL_OVERRIDE"
            self.relay_aerator_state = "ON"
            self.relay_feeder_state = "LOCKED"
            return self._build_status(prev_state, "Physical field toggle switch engaged by operator.")

        # 2. Motor electrical trip fault
        if motor_fault:
            self.current_state = "ACTUATOR_FAULT"
            self.relay_aerator_state = "OFF"
            self.relay_feeder_state = "LOCKED"
            return self._build_status(prev_state, "Motor contactor overload trip detected. Actuators isolated.")

        # 3. Check probe validity and staleness
        if self.do_validity != SensorValidity.VALID:
            self.current_state = "SENSOR_FAULT"
            self.relay_aerator_state = "ON"
            self.relay_feeder_state = "LOCKED"
            return self._build_status(prev_state, f"DO sensor is {self.do_validity}. Fail-safe aeration active.")

        # 4. Critical hypoxia safety interlock (< 3.0 mg/L)
        if self.latest_do_reading < self.DO_CRITICAL_CUTOFF:
            self.current_state = "CRITICAL"
            self.relay_aerator_state = "ON"
            self.relay_feeder_state = "LOCKED"
            return self._build_status(prev_state, f"EMERGENCY HYPOXIA: DO={self.latest_do_reading:.2f} mg/L (< 3.0). All aerators ON, feeding HALTED.")

        # 5. Warning condition
        if self.latest_do_reading < self.DO_AERATOR_ADVISORY:
            self.current_state = "WARNING"
            self.relay_aerator_state = "ON"
            return self._build_status(prev_state, f"Low DO warning ({self.latest_do_reading:.2f} mg/L). Aeration maintained.")

        # 6. Communication loss check
        if not internet_available:
            self.current_state = "COMMUNICATION_LOSS"
            self.local_buffer.append({
                "timestamp": now.isoformat(),
                "do": self.latest_do_reading,
                "temp": temp_reading
            })
            return self._build_status(prev_state, f"Cloud link severed. Local safety running, {len(self.local_buffer)} records queued.")

        # 7. Recovery check
        if prev_state in ["CRITICAL", "WARNING"] and self.latest_do_reading >= self.DO_SAFE_TARGET:
            self.current_state = "RECOVERY"
            return self._build_status(prev_state, f"DO recovered to {self.latest_do_reading:.2f} mg/L. Stabilizing parameters.")

        # Normal operation
        self.current_state = "NORMAL"
        return self._build_status(prev_state, "Normal biological balance.")

    def evaluate_local_actuator_safety(
        self,
        equipment_type: str,
        action: str,
        target_state: Optional[str] = None,
        parameters: Optional[Dict[str, Any]] = None,
        reference_now: Optional[datetime] = None
    ) -> Tuple[bool, str, str]:
        """
        Firmware-level pre-actuation safety function.
        Executes IMMEDIATELY before changing any physical output pins.
        Returns: (is_authorized, status_code, rejection_reason)
        """
        now = reference_now or datetime.now(timezone.utc)
        params = parameters or {}
        eq_type = (equipment_type or "").strip().upper()
        act = (action or "").strip().upper()
        target_st = (target_state or "").strip().upper()

        # Step 0: Action Metadata Validation
        if not eq_type or not act:
            return False, "REJECTED_MALFORMED_METADATA", "MALFORMED_METADATA: Equipment type or action is missing/empty."

        # Step 1: Chemical Dosing Hard Safety Lock
        if eq_type in self.FORBIDDEN_EQUIPMENT or act in self.FORBIDDEN_ACTIONS:
            return False, "REJECTED_HARD_SAFETY_LOCK", "HARD SAFETY LOCK: Autonomous chemical or medication dosing is strictly prohibited."

        # Step 2: Default-Deny Equipment & Action Validation
        if eq_type not in self.SUPPORTED_EQUIPMENT_ACTIONS:
            return False, "REJECTED_UNKNOWN_EQUIPMENT", f"DEFAULT-DENY: Equipment type '{eq_type}' is unknown or unsupported."

        if act not in self.SUPPORTED_EQUIPMENT_ACTIONS[eq_type]:
            return False, "REJECTED_UNSUPPORTED_ACTION", f"DEFAULT-DENY: Action '{act}' is not supported for equipment '{eq_type}'."

        # Step 3: Check Hardware Manual Emergency Toggle Override
        if self.manual_override_engaged:
            if act in ["STOP", "SUSPEND"] or target_st in ["OFF", "STANDBY"]:
                return False, "REJECTED_MANUAL_OVERRIDE_ENGAGED", "LOCAL_SAFETY_HOLD: Physical field emergency toggle switch engaged. Software shutdown locked out."

        # Step 4: Check Hardware Motor Fault / Overload
        if self.motor_fault_active:
            if act in ["START", "BOOST", "CASCADE"] or target_st in ["ON", "RUNNING"]:
                return False, "REJECTED_MOTOR_OVERLOAD_TRIP", "LOCAL_SAFETY_HOLD: Contactor overload thermal trip active on motor. Electrical protection prevents start."

        # Step 5: Check DO Freshness / Staleness using Monotonic Clock
        if self.do_validity == SensorValidity.VALID and self.last_do_sample_dt:
            age_sec = (now - self.last_do_sample_dt).total_seconds()
            if age_sec > self.DO_MAX_AGE_SEC:
                self.do_validity = SensorValidity.STALE

        # -------------------------------------------------------------
        # POLICY A: AERATOR STOP / STANDBY / OFF / SHUTDOWN
        # -------------------------------------------------------------
        if eq_type in ["AERATOR", "BACKUP_AERATOR"] and (act in ["STOP", "STANDBY", "OFF"] or target_st in ["OFF", "STANDBY"]):
            # Rule A1: Sensor Fault or Invalid DO
            if self.do_validity != SensorValidity.VALID or self.latest_do_reading is None:
                return False, "REJECTED_SENSOR_FAULT", f"LOCAL_SAFETY_HOLD: Cannot stop aeration when DO sensor is {self.do_validity}. Fail-safe aeration required."

            # Rule A2: Hard Hypoxia Lockout (< 3.8 mg/L)
            if self.latest_do_reading < self.DO_AERATOR_LOCKOUT:
                return False, "REJECTED_HYPOXIA_CRITICAL_LOCKOUT", f"LOCAL_SAFETY_HOLD: DO ({self.latest_do_reading:.2f} mg/L) is below hard lockout threshold ({self.DO_AERATOR_LOCKOUT} mg/L)."

            # Rule A3: Operational Advisory Hold (< 4.8 mg/L)
            if self.latest_do_reading < self.DO_AERATOR_ADVISORY:
                return False, "REJECTED_DO_BELOW_ADVISORY_TARGET", f"LOCAL_SAFETY_HOLD: DO ({self.latest_do_reading:.2f} mg/L) is below advisory target ({self.DO_AERATOR_ADVISORY} mg/L)."

            # Rule A4: Motor Anti-Cycle Minimum Runtime Hysteresis
            if self.relay_aerator_state == "ON" and self.last_aerator_change_dt:
                elapsed_sec = (now - self.last_aerator_change_dt).total_seconds()
                if elapsed_sec < self.MIN_MOTOR_RUNTIME_SEC:
                    remaining_sec = int(self.MIN_MOTOR_RUNTIME_SEC - elapsed_sec)
                    return False, "REJECTED_HYSTERESIS_HOLD", f"LOCAL_SAFETY_HOLD: Motor anti-cycle runtime protection active. Must remain ON for {remaining_sec}s more."

            return True, "AUTHORIZED", "Authorized aerator shutdown: water quality safe and motor hysteresis satisfied."

        # -------------------------------------------------------------
        # POLICY B: AERATOR START / BOOST / CASCADE / ON
        # -------------------------------------------------------------
        if eq_type in ["AERATOR", "BACKUP_AERATOR"] and (act in ["START", "BOOST", "CASCADE"] or target_st in ["ON", "RUNNING"]):
            # Anti-cycle restart protection
            if self.relay_aerator_state == "OFF" and self.last_motor_stop_dt:
                elapsed_off = (now - self.last_motor_stop_dt).total_seconds()
                if elapsed_off < self.MIN_MOTOR_OFFTIME_SEC:
                    if self.do_validity == SensorValidity.VALID and self.latest_do_reading < self.DO_CRITICAL_CUTOFF:
                        return True, "AUTHORIZED_EMERGENCY_HYPOXIA", "Emergency hypoxia startup: cooldown overridden."
                    rem_sec = int(self.MIN_MOTOR_OFFTIME_SEC - elapsed_off)
                    return False, "REJECTED_HYSTERESIS_HOLD", f"LOCAL_SAFETY_HOLD: Motor anti-cycle restart cooldown active. Must remain OFF for {rem_sec}s more."

            return True, "AUTHORIZED", "Authorized aerator startup: life-saving protective action."

        # -------------------------------------------------------------
        # POLICY C: FEEDER DISPENSE / FEED
        # -------------------------------------------------------------
        if eq_type == "FEEDER" and (act in ["DISPENSE", "FEED", "START"]):
            # Rule F1: Sensor Validity Check
            if self.do_validity != SensorValidity.VALID or self.latest_do_reading is None:
                return False, "REJECTED_SENSOR_FAULT", f"LOCAL_SAFETY_HOLD: Feeding blocked because DO sensor is {self.do_validity}."

            # Rule F2: Hypoxia Feeding Cutoff (Harmonized to 4.5 mg/L)
            if self.latest_do_reading < self.DO_MIN_FEEDING:
                return False, "REJECTED_LOW_DO_FEEDING_LOCKOUT", f"LOCAL_SAFETY_HOLD: Feeding blocked due to low DO ({self.latest_do_reading:.2f} mg/L < {self.DO_MIN_FEEDING} mg/L cutoff)."

            # Rule F3: Provenance Telemetry Assertion Requirement
            prov = params.get("water_quality_assertion") or self.cloud_provenance
            if not prov:
                return False, "REJECTED_MISSING_PROVENANCE_TELEMETRY", "LOCAL_SAFETY_HOLD: Feeding requires verified cloud water-quality assertions (TAN, salinity, temperature, un-ionized NH3). Missing."

            prov_dt = self.cloud_provenance_dt or now
            if (now - prov_dt).total_seconds() > self.PROVENANCE_MAX_AGE_SEC:
                return False, "REJECTED_STALE_PROVENANCE_TELEMETRY", "LOCAL_SAFETY_HOLD: Cloud water-quality provenance assertion is stale (> 300s)."

            # Thermal Stress Check
            temp = prov.get("temperature_c") or self.latest_temp_reading
            if temp is not None:
                if temp < self.MIN_SAFE_TEMP_C or temp > self.MAX_SAFE_TEMP_C:
                    return False, "REJECTED_THERMAL_STRESS", f"LOCAL_SAFETY_HOLD: Temperature {temp:.1f}°C outside safe physiological range [{self.MIN_SAFE_TEMP_C}, {self.MAX_SAFE_TEMP_C}]."

            # TAN and Salinity Speciation Check
            tan = prov.get("tan_mg_l")
            if tan is not None and tan > self.MAX_TAN_MG_L:
                return False, "REJECTED_AMMONIA_TOXICITY", f"LOCAL_SAFETY_HOLD: TAN {tan:.2f} mg/L exceeds safety ceiling {self.MAX_TAN_MG_L} mg/L."

            nh3 = prov.get("calculated_nh3_n_mg_l")
            if nh3 is not None and nh3 > self.MAX_NH3_N_MG_L:
                return False, "REJECTED_AMMONIA_TOXICITY", f"LOCAL_SAFETY_HOLD: Toxic un-ionized ammonia {nh3:.4f} mg/L exceeds critical ceiling {self.MAX_NH3_N_MG_L} mg/L."

            sal = prov.get("salinity_ppt")
            if sal is not None and (sal < 0.0 or sal > 45.0):
                return False, "REJECTED_WATER_QUALITY_OUT_OF_BOUNDS", f"LOCAL_SAFETY_HOLD: Salinity {sal:.1f} ppt out of plausible range."

            ph = prov.get("ph")
            if ph is not None and (ph < 6.5 or ph > 9.0):
                return False, "REJECTED_WATER_QUALITY_OUT_OF_BOUNDS", f"LOCAL_SAFETY_HOLD: pH {ph:.2f} out of physiological range [6.5, 9.0]."

            return True, "AUTHORIZED", "Authorized feed dispense: all water quality and biological constraints satisfied."

        # -------------------------------------------------------------
        # POLICY D: FEEDER STOP / SUSPEND / LOCKOUT
        # -------------------------------------------------------------
        if eq_type == "FEEDER" and (act in ["STOP", "SUSPEND", "LOCKOUT"] or target_st in ["OFF", "LOCKED"]):
            return True, "AUTHORIZED", "Authorized feeder suspend: protective action."

        # Default Deny
        return False, "REJECTED_DEFAULT_DENY", f"DEFAULT-DENY: Equipment '{eq_type}' with action '{act}' fell through without explicit authorization."

    def process_downlink_command(
        self,
        packet: Dict[str, Any],
        reference_now: Optional[datetime] = None
    ) -> Dict[str, Any]:
        """
        Receives, validates, and processes an authenticated downlink LoRa command packet.
        Verifies AES-128-CCM tag and enforces persistent sequence counter.
        """
        now = reference_now or datetime.now(timezone.utc)
        self.telemetry_seq += 1

        cmd_id = packet.get("command_id", "MISSING")
        eq_type = packet.get("equipment_type", "AERATOR")
        action = packet.get("action", "")
        eq_code = packet.get("equipment_code", f"{eq_type}-{self.pond_id}")

        # 1. Fail-Closed Storage Check
        if not self.nvs_healthy:
            return self._build_ack(cmd_id, eq_code, action, CommandStatus.REJECTED, "STORAGE_NVS_INITIALIZATION_FAILURE", now)

        # 2. Schema Version & Downgrade Prevention
        schema_ver = packet.get("schema_version")
        if schema_ver == "1.0":
            return self._build_ack(cmd_id, eq_code, action, CommandStatus.REJECTED, "REJECTED_UNAUTHENTICATED_LEGACY_DOWNGRADE_FORBIDDEN", now)
        if schema_ver != self.PROTOCOL_VERSION:
            return self._build_ack(cmd_id, eq_code, action, CommandStatus.REJECTED, f"UNSUPPORTED_PROTOCOL_VERSION: Version '{schema_ver}' not supported.", now)

        # 3. Device & Pond Identity (Strict Unicast — Broadcast 'ALL' Unsupported)
        target_dev = packet.get("device_id", "")
        target_pond = packet.get("pond_id", self.pond_id)
        if target_dev == "ALL":
            return self._build_ack(cmd_id, eq_code, action, CommandStatus.REJECTED, "REJECTED_UNSUPPORTED_BROADCAST: Broadcast commands ('ALL') are strictly unsupported under per-device key architecture.", now)
        if target_dev != self.device_id:
            return self._build_ack(cmd_id, eq_code, action, CommandStatus.REJECTED, f"DEVICE_MISMATCH: Directed to '{target_dev}', local is '{self.device_id}'.", now)
        if target_pond != self.pond_id:
            return self._build_ack(cmd_id, eq_code, action, CommandStatus.REJECTED, f"POND_MISMATCH: Directed to pond {target_pond}, local is {self.pond_id}.", now)

        # 4. Key Provisioning Check
        if not self.device_key_provisioned or not self.device_root_key:
            return self._build_ack(cmd_id, eq_code, action, CommandStatus.REJECTED, "REJECTED_UNPROVISIONED_DEVICE_KEY", now)

        # 5. Persistent Sequence & Replay Protection
        seq = packet.get("seq", 0)
        if seq <= self.last_rx_seq:
            return self._build_ack(cmd_id, eq_code, action, CommandStatus.REJECTED, f"DUPLICATE_OR_REPLAYED_SEQUENCE: seq {seq} <= last persisted {self.last_rx_seq}", now)

        # 6. Command Temporal Freshness & Expiry Validation
        issued_at = packet.get("issued_at", "")
        expires_at = packet.get("expires_at", "")
        ttl_seconds = packet.get("ttl_seconds", 300)

        if not isinstance(ttl_seconds, int) or ttl_seconds <= 0 or ttl_seconds > 3600:
            return self._build_ack(cmd_id, eq_code, action, CommandStatus.REJECTED, "REJECTED_EXCESSIVE_OR_INVALID_TTL: ttl_seconds must be between 1 and 3600", now)

        if not self.clock_trusted:
            return self._build_ack(cmd_id, eq_code, action, CommandStatus.REJECTED, "REJECTED_CLOCK_UNTRUSTED_EXPIRY_UNCERTAIN: Edge node clock is untrusted or uncertain.", now)

        try:
            issued_dt = datetime.fromisoformat(issued_at.replace("Z", "+00:00"))
            expires_dt = datetime.fromisoformat(expires_at.replace("Z", "+00:00"))
            expected_expires = issued_dt + timedelta(seconds=ttl_seconds)
            if abs((expires_dt - expected_expires).total_seconds()) > 2.0:
                return self._build_ack(cmd_id, eq_code, action, CommandStatus.REJECTED, "REJECTED_INCONSISTENT_EXPIRY: expires_at does not match issued_at + ttl_seconds", now)
        except Exception as e:
            return self._build_ack(cmd_id, eq_code, action, CommandStatus.REJECTED, f"REJECTED_MALFORMED_EXPIRY_TIMESTAMPS: {str(e)}", now)

        if issued_dt > now + timedelta(seconds=60):
            return self._build_ack(cmd_id, eq_code, action, CommandStatus.REJECTED, f"REJECTED_FUTURE_ISSUED_COMMAND: issued_at {issued_at} is future-dated (> 60s tolerance)", now)

        if now > expires_dt:
            return self._build_ack(cmd_id, eq_code, action, CommandStatus.REJECTED, f"REJECTED_COMMAND_EXPIRED: Current time {now.isoformat()} > expires_at {expires_at}", now)

        # 7. Cryptographic Authentication (AES-128-CCM)
        nonce_hex = packet.get("nonce", "")
        tag_hex = packet.get("auth_tag", "")
        ct_hex = packet.get("ciphertext", "")
        policy_ver = packet.get("policy_version", self.POLICY_VERSION)
        target_state = packet.get("target_state", "")

        if not nonce_hex or not tag_hex:
            return self._build_ack(cmd_id, eq_code, action, CommandStatus.REJECTED, "MALFORMED_SECURITY_METADATA: Missing nonce or auth_tag", now)

        try:
            nonce = bytes.fromhex(nonce_hex)
            tag = bytes.fromhex(tag_hex)
            ct = bytes.fromhex(ct_hex) if ct_hex else b""
            if len(nonce) != 12 or len(tag) != 16:
                return self._build_ack(cmd_id, eq_code, action, CommandStatus.REJECTED, "MALFORMED_SECURITY_METADATA: Invalid nonce or tag length", now)

            # Deterministic Nonce Prefix Verification
            expected_prefix = hashlib.sha256(self.device_id.encode("utf-8")).digest()[:4]
            if nonce[:4] != expected_prefix:
                return self._build_ack(cmd_id, eq_code, action, CommandStatus.REJECTED, f"REJECTED_NONCE_DEVICE_MISMATCH: Nonce prefix {nonce[:4].hex()} does not match device {self.device_id}", now)

            # Reconstruct canonical AAD with full temporal metadata
            aad = f"{schema_ver}|{target_dev}|{target_pond}|{cmd_id}|{seq}|{policy_ver}|{eq_type}|{action}|{target_state}|{issued_at}|{expires_at}|{ttl_seconds}".encode("utf-8")

            # Decrypt with AESCCM
            aesccm = AESCCM(self.device_root_key, tag_length=16)
            payload_bytes = aesccm.decrypt(nonce, ct + tag, aad)
            params = json.loads(payload_bytes.decode("utf-8")) if payload_bytes else {}
        except Exception as e:
            return self._build_ack(cmd_id, eq_code, action, CommandStatus.REJECTED, f"INVALID_AUTHENTICATION_TAG: Cryptographic verification failed ({str(e)})", now)

        # 8. Ingest Water Quality Provenance EXCLUSIVELY from Authenticated Decrypted Parameters (P0 Fix)
        wq = params.get("water_quality_assertion")
        if eq_type == "FEEDER" and (action in ["DISPENSE", "FEED", "START"]):
            if not wq:
                return self._build_ack(cmd_id, eq_code, action, CommandStatus.REJECTED, "REJECTED_MISSING_PROVENANCE_TELEMETRY: Feeder commands require authenticated water quality assertion in payload.", now)

            req_fields = [
                "farm_id", "pond_id", "device_id", "source_id", "measurement_timestamp", "assertion_timestamp",
                "tan_mg_l", "tan_unit", "ph", "temperature_c", "temperature_unit",
                "salinity_ppt", "salinity_unit", "calculated_nh3_n_mg_l", "nh3_unit",
                "calculation_method", "policy_version", "is_valid"
            ]
            for fld in req_fields:
                if fld not in wq:
                    return self._build_ack(cmd_id, eq_code, action, CommandStatus.REJECTED, f"REJECTED_MALFORMED_PROVENANCE: Missing required field '{fld}'.", now)

            if wq["pond_id"] != self.pond_id:
                return self._build_ack(cmd_id, eq_code, action, CommandStatus.REJECTED, f"REJECTED_CROSS_POND_PROVENANCE: Assertion pond {wq['pond_id']} != local pond {self.pond_id}", now)

            if wq["tan_unit"] != "mg/L" or wq["temperature_unit"] not in ["C", "°C"] or wq["salinity_unit"] != "ppt" or wq["nh3_unit"] != "mg/L":
                return self._build_ack(cmd_id, eq_code, action, CommandStatus.REJECTED, "REJECTED_INVALID_UNITS: Assertion units invalid (must be mg/L, C, ppt).", now)

            if wq.get("is_simulated", False) or wq.get("source_id") == "SIMULATOR":
                return self._build_ack(cmd_id, eq_code, action, CommandStatus.REJECTED, "REJECTED_SIMULATED_PROVENANCE: Simulated water quality provenance cannot authorize physical actuation.", now)

            try:
                ast_ts = wq["assertion_timestamp"]
                ast_dt = datetime.fromisoformat(ast_ts.replace("Z", "+00:00")) if isinstance(ast_ts, str) else datetime.fromtimestamp(ast_ts, timezone.utc)
                if ast_dt > now + timedelta(seconds=60):
                    return self._build_ack(cmd_id, eq_code, action, CommandStatus.REJECTED, "REJECTED_FUTURE_DATED_PROVENANCE: Assertion timestamp is in the future.", now)
                if (now - ast_dt).total_seconds() > self.PROVENANCE_MAX_AGE_SEC:
                    return self._build_ack(cmd_id, eq_code, action, CommandStatus.REJECTED, "REJECTED_STALE_PROVENANCE_TELEMETRY: Assertion is older than 300 seconds.", now)
            except Exception as e:
                return self._build_ack(cmd_id, eq_code, action, CommandStatus.REJECTED, f"REJECTED_MALFORMED_PROVENANCE_TIMESTAMP: {str(e)}", now)

            if wq.get("policy_version") != self.POLICY_VERSION:
                return self._build_ack(cmd_id, eq_code, action, CommandStatus.REJECTED, f"REJECTED_INVALID_POLICY_VERSION: Assertion policy {wq.get('policy_version')} != local policy {self.POLICY_VERSION}", now)

            self.cloud_provenance = wq
            self.cloud_provenance_dt = now

        # 9. Commit Sequence to Simulated NVS BEFORE Actuation
        if self.nvs_write_failure_active:
            return self._build_ack(
                cmd_id, eq_code, action, CommandStatus.REJECTED,
                "STORAGE_NVS_WRITE_FAILURE: Failed to commit sequence counter to persistent storage.",
                now
            )
        self.last_rx_seq = seq

        # 10. Local Pre-Actuation Safety Gate Check
        params["water_quality_assertion"] = self.cloud_provenance
        is_auth, status_code, reason = self.evaluate_local_actuator_safety(
            equipment_type=eq_type,
            action=action,
            target_state=target_state,
            parameters=params,
            reference_now=now
        )

        if not is_auth:
            return self._build_ack(cmd_id, eq_code, action, CommandStatus.REJECTED, f"{status_code}: {reason}", now)

        # 10. Physical Actuation
        if eq_type in ["AERATOR", "BACKUP_AERATOR"]:
            if action in ["START", "BOOST", "CASCADE"] or target_state == "ON":
                self.relay_aerator_state = "ON"
                self.last_aerator_change_dt = now
            elif action in ["STOP", "STANDBY", "OFF"] or target_state == "OFF":
                self.relay_aerator_state = "OFF"
                self.last_aerator_change_dt = now
                self.last_motor_stop_dt = now
        elif eq_type == "FEEDER":
            if action in ["DISPENSE", "FEED"]:
                self.relay_feeder_state = "ENABLED"
            elif action in ["STOP", "SUSPEND", "LOCKOUT"]:
                self.relay_feeder_state = "LOCKED"

        return self._build_ack(cmd_id, eq_code, action, CommandStatus.EXECUTED, "LOCAL_SAFETY_AND_SECURITY_VALIDATED", now)

    def _build_status(self, prev_state: str, details: str) -> Dict[str, Any]:
        return {
            "current_state": self.current_state,
            "previous_state": prev_state,
            "relay_aerator": self.relay_aerator_state,
            "relay_feeder": self.relay_feeder_state,
            "actuators": {
                "aerator_relays": self.relay_aerator_state,
                "feeder_lockout": self.relay_feeder_state
            },
            "buffered_records_count": len(self.local_buffer),
            "details": details,
            "timestamp": datetime.now(timezone.utc).isoformat()
        }

    def _build_ack(
        self,
        command_id: str,
        equipment_code: str,
        action: str,
        status: str,
        reason: str,
        now: datetime
    ) -> Dict[str, Any]:
        return {
            "schema_version": self.PROTOCOL_VERSION,
            "policy_version": self.POLICY_VERSION,
            "command_id": command_id,
            "device_id": self.device_id,
            "pond_id": self.pond_id,
            "equipment_code": equipment_code,
            "action": action,
            "status": status,
            "reason": reason,
            "actual_state": self.relay_aerator_state,
            "nvs_seq": self.last_rx_seq,
            "timestamp": now.isoformat()
        }
