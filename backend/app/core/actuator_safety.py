"""
AquaIntel Authoritative Actuator Safety Gate
Central hardware authorization and boundary safety enforcement service.

Enforces deterministic action-specific safety policies across all actuator pathways:
1. Autonomous decision command creation
2. HAL command dispatch
3. Direct device command API (POST /devices/{id}/commands)
4. Remote cloud command handling (POST /cloud/remote-command)
5. Edge gateway command execution & reconnect replay

Guarantees:
- Missing, invalid, expired, or stale DO NEVER authorizes aerator shutdown or feeding.
- Simulation data is strictly quarantined from physical actuation.
- Action-specific freshness limits (aerator shutdown and feeding require <= 15 min DO).
- Future timestamps (> 60s) and clock skew are strictly rejected.
"""

from datetime import datetime, timezone, timedelta
from typing import Dict, Any, Optional, Tuple, List
from dataclasses import dataclass, field
from sqlalchemy.orm import Session

from ..models import (
    Pond, Sensor, SensorReading, Aerator, Feeder, EdgeTelemetryBuffer
)
from .water_chemistry import calculate_unionized_nh3

@dataclass
class ActuatorSafetyDecision:
    is_authorized: bool
    decision_status: str  # AUTHORIZED, REJECTED_SAFETY_HOLD, REJECTED_SIMULATION_DATA, REJECTED_MISSING_TELEMETRY, etc.
    action_mode: str      # AUTOMATIC, MANUAL, SIMULATED_DRY_RUN, BLOCKED_BY_SAFETY
    rejection_reason: Optional[str] = None
    safety_hold_reason: Optional[str] = None
    effective_telemetry: Dict[str, Any] = field(default_factory=dict)
    telemetry_validation: Dict[str, Any] = field(default_factory=dict)


class ActuatorSafetyGate:
    """
    Authoritative safety gate protecting physical aquaculture equipment.
    """

    # Action-Specific Freshness Thresholds (seconds)
    DO_MAX_AGE_FOR_AERATOR_OFF = 900     # 15 min: Aerator stop requires strictly fresh DO
    DO_MAX_AGE_FOR_FEEDING = 900         # 15 min: Feeder activation requires fresh DO
    TEMP_MAX_AGE_FOR_FEEDING = 1800      # 30 min: Feeder activation requires fresh Temperature
    AMMONIA_MAX_AGE_FOR_FEEDING = 7200   # 2 hours: Feeder activation requires recent TAN/NH3
    SALINITY_MAX_AGE_FOR_FEEDING = 7200  # 2 hours: Salinity freshness for accurate un-ionized NH3 calculation
    GENERAL_TELEMETRY_STALE_SEC = 900    # 15 min default staleness boundary

    # Clock Jitter & Future Timestamp Boundaries (seconds)
    FUTURE_TOLERANCE_SECONDS = 60.0

    # Critical Biological & Equipment Safety Ceilings (Litopenaeus vannamei)
    EMERGENCY_DO_HYPOXIA_THRESHOLD = 3.8  # mg/L: Below this, aerators CANNOT be stopped; must cascade
    BOOST_DO_THRESHOLD = 4.8              # mg/L: Below this, normal aerators should run
    MIN_FEEDING_DO_THRESHOLD = 4.5        # mg/L: Below this, feeding is strictly locked out (Harmonized to 4.5 mg/L)
    MIN_SAFE_TEMP_C = 25.0                # °C
    MAX_SAFE_TEMP_C = 33.5                # °C
    CRITICAL_TAN_MG_L = 0.15              # mg/L TAN
    CRITICAL_UNIONIZED_NH3_MG_L = 0.05    # mg/L NH3

    # Physical Bounds for Plausibility Validation
    PHYSICAL_BOUNDS = {
        "do": {"min": 0.0, "max": 25.0, "unit": "mg/L"},
        "temperature": {"min": 5.0, "max": 50.0, "unit": "°C"},
        "ph": {"min": 4.0, "max": 12.0, "unit": "pH"},
        "salinity": {"min": 0.0, "max": 50.0, "unit": "ppt"},
        "tan": {"min": 0.0, "max": 10.0, "unit": "mg/L"},
        "ammonia": {"min": 0.0, "max": 10.0, "unit": "mg/L"},
        "water_level": {"min": 0.1, "max": 3.5, "unit": "m"},
    }

    # Strict Whitelist of Permitted Equipment Types and Allowed Actions (DEFAULT-DENY)
    SUPPORTED_EQUIPMENT_ACTIONS = {
        "AERATOR": {
            "STOP": "POLICY_A",
            "STANDBY": "POLICY_A",
            "OFF": "POLICY_A",
            "SHUTDOWN": "POLICY_A",
            "START": "POLICY_B",
            "BOOST": "POLICY_B",
            "CASCADE": "POLICY_B",
            "CASCADE_ALL": "POLICY_B",
            "FAILOVER_BACKUP": "POLICY_B",
            "ON": "POLICY_B",
            "RUNNING": "POLICY_B",
        },
        "BACKUP_AERATOR": {
            "STOP": "POLICY_A",
            "STANDBY": "POLICY_A",
            "OFF": "POLICY_A",
            "SHUTDOWN": "POLICY_A",
            "START": "POLICY_B",
            "BOOST": "POLICY_B",
            "CASCADE": "POLICY_B",
            "CASCADE_ALL": "POLICY_B",
            "FAILOVER_BACKUP": "POLICY_B",
            "ON": "POLICY_B",
            "RUNNING": "POLICY_B",
        },
        "FEEDER": {
            "START": "POLICY_C",
            "DISPENSE": "POLICY_C",
            "FEED": "POLICY_C",
            "RESUME": "POLICY_C",
            "ON": "POLICY_C",
            "STOP": "POLICY_D",
            "SUSPEND": "POLICY_D",
            "LOCKOUT": "POLICY_D",
            "OFF": "POLICY_D",
            "STANDBY": "POLICY_D",
        }
    }

    FORBIDDEN_EQUIPMENT = {"CHEMICAL_DOSER", "MEDICATION_PUMP"}
    FORBIDDEN_ACTIONS = {"DOSE", "DISPENSE_CHEMICAL"}

    @classmethod
    def validate_timestamp(
        cls,
        ts: Any,
        reference_now: Optional[datetime] = None
    ) -> Tuple[bool, Optional[float], Optional[datetime], Optional[str]]:
        """
        Validates timestamp: handles naive/aware datetime, strings, floats.
        Rejects timestamps > 60s in the future.
        Returns: (is_valid, age_seconds, normalized_utc_datetime, error_message)
        """
        now = reference_now or datetime.now(timezone.utc)
        if now.tzinfo is None:
            now = now.replace(tzinfo=timezone.utc)

        if ts is None:
            return False, None, None, "Timestamp is missing or null"

        dt: Optional[datetime] = None
        if isinstance(ts, datetime):
            dt = ts
        elif isinstance(ts, (int, float)):
            try:
                # Handle Unix sec vs ms
                sec = ts / 1000.0 if ts > 1e11 else float(ts)
                dt = datetime.fromtimestamp(sec, tz=timezone.utc)
            except Exception:
                return False, None, None, f"Malformed numeric timestamp: {ts}"
        elif isinstance(ts, str):
            try:
                cleaned = ts.replace("Z", "+00:00")
                dt = datetime.fromisoformat(cleaned)
            except Exception:
                return False, None, None, f"Malformed ISO timestamp string: {ts}"
        else:
            return False, None, None, f"Unsupported timestamp type: {type(ts)}"

        if dt.tzinfo is None:
            dt = dt.replace(tzinfo=timezone.utc)

        age_sec = (now - dt).total_seconds()

        # Clock skew / Future timestamp check
        if age_sec < -cls.FUTURE_TOLERANCE_SECONDS:
            skew_sec = round(-age_sec, 1)
            return False, age_sec, dt, f"INVALID_TEMPORAL_FUTURE: Timestamp {dt.isoformat()} is {skew_sec}s in the future (> {cls.FUTURE_TOLERANCE_SECONDS}s tolerance)"

        return True, max(0.0, age_sec), dt, None

    @classmethod
    def get_pond_live_telemetry(
        cls,
        db: Session,
        pond_id: int,
        reference_now: Optional[datetime] = None
    ) -> Dict[str, Any]:
        """
        Gathers latest genuine telemetry for pond from Sensor and SensorReading tables.
        Evaluates physical bounds and timestamp validity.
        Never falls back to simulated data or nominal defaults.
        """
        now = reference_now or datetime.now(timezone.utc)
        if now.tzinfo is None:
            now = now.replace(tzinfo=timezone.utc)

        sensors = db.query(Sensor).filter(Sensor.pond_id == pond_id).all()
        telemetry: Dict[str, Any] = {}

        for s in sensors:
            val = s.current_value
            ts = s.last_reading_at

            # Check EdgeTelemetryBuffer for newer unsynced local edge observations
            latest_buf = db.query(EdgeTelemetryBuffer).filter(
                EdgeTelemetryBuffer.pond_id == pond_id,
                EdgeTelemetryBuffer.sensor_type == s.sensor_type,
                EdgeTelemetryBuffer.is_synced == False
            ).order_by(EdgeTelemetryBuffer.timestamp.desc()).first()
            if latest_buf:
                buf_ts = latest_buf.timestamp
                if ts is None or (buf_ts and buf_ts > ts):
                    val = latest_buf.value
                    ts = buf_ts

            is_valid_ts, age_sec, norm_dt, ts_err = cls.validate_timestamp(ts, reference_now=now)

            # Validate physical boundaries
            bounds = cls.PHYSICAL_BOUNDS.get(s.sensor_type)
            is_valid_physics = True
            physics_err = None
            if val is not None and bounds:
                if val < bounds["min"] or val > bounds["max"]:
                    is_valid_physics = False
                    physics_err = f"Value {val} outside bounds [{bounds['min']}, {bounds['max']}]"

            telemetry[s.sensor_type] = {
                "sensor_id": s.id,
                "sensor_code": getattr(s, "sensor_code", f"{s.sensor_type}_{s.id}"),
                "value": val if (is_valid_ts and is_valid_physics) else None,
                "raw_value": val,
                "timestamp": norm_dt.isoformat() if norm_dt else None,
                "age_seconds": age_sec,
                "is_valid_timestamp": is_valid_ts,
                "is_valid_physics": is_valid_physics,
                "error": ts_err or physics_err,
                "unit": s.unit
            }

        return telemetry

    @classmethod
    def evaluate_actuator_action(
        cls,
        db: Session,
        pond_id: int,
        equipment_type: str,
        equipment_code: str,
        action: str,
        parameters: Optional[Dict[str, Any]] = None,
        is_simulation: bool = False,
        is_emergency_override: bool = False,
        user_role: Optional[str] = None,
        reference_now: Optional[datetime] = None
    ) -> ActuatorSafetyDecision:
        """
        Authoritative gate deciding whether an actuator command is physically safe to execute.
        Checks simulation quarantine, pond/equipment validity, genuine telemetry freshness,
        and action-specific biological safety constraints.
        """
        params = parameters or {}
        # Step 0: Action Metadata Validation
        if not equipment_type or not isinstance(equipment_type, str) or not equipment_type.strip():
            return ActuatorSafetyDecision(
                is_authorized=False,
                decision_status="REJECTED_MALFORMED_METADATA",
                action_mode="BLOCKED_BY_SAFETY",
                rejection_reason="MALFORMED_METADATA: Equipment type is missing, empty, or malformed.",
                safety_hold_reason="MALFORMED_METADATA_LOCKOUT"
            )
        if not action or not isinstance(action, str) or not action.strip():
            return ActuatorSafetyDecision(
                is_authorized=False,
                decision_status="REJECTED_MALFORMED_METADATA",
                action_mode="BLOCKED_BY_SAFETY",
                rejection_reason="MALFORMED_METADATA: Action is missing, empty, or malformed.",
                safety_hold_reason="MALFORMED_METADATA_LOCKOUT"
            )

        eq_type = equipment_type.strip().upper()
        act = action.strip().upper()

        # Step 1: Strict Simulation Quarantine
        if is_simulation or params.get("is_simulated") or params.get("simulation_mode"):
            return ActuatorSafetyDecision(
                is_authorized=False,
                decision_status="REJECTED_SIMULATION_DATA",
                action_mode="SIMULATED_DRY_RUN",
                rejection_reason="SIMULATION_QUARANTINE: Simulated data cannot authorize physical hardware actuation.",
                safety_hold_reason="SIMULATION_HARDWARE_LOCK",
                effective_telemetry={"is_simulated": True}
            )

        # Step 2: Validate Pond Existence
        pond = db.query(Pond).filter(Pond.id == pond_id).first()
        if not pond:
            return ActuatorSafetyDecision(
                is_authorized=False,
                decision_status="REJECTED_INVALID_POND",
                action_mode="BLOCKED_BY_SAFETY",
                rejection_reason=f"Pond {pond_id} does not exist in registry.",
                safety_hold_reason="UNKNOWN_POND_HOLD"
            )

        # Step 3: Hard Safety Lock: Chemical Dosing
        if eq_type in cls.FORBIDDEN_EQUIPMENT or act in cls.FORBIDDEN_ACTIONS:
            return ActuatorSafetyDecision(
                is_authorized=False,
                decision_status="REJECTED_HARD_SAFETY_LOCK",
                action_mode="BLOCKED_BY_SAFETY",
                rejection_reason="HARD SAFETY LOCK: Autonomous chemical or medication dosing is strictly prohibited.",
                safety_hold_reason="CHEMICAL_DOSING_HARD_LOCK"
            )

        # Step 3.5: DEFAULT-DENY Authorization Check on Equipment and Action
        if eq_type not in cls.SUPPORTED_EQUIPMENT_ACTIONS:
            return ActuatorSafetyDecision(
                is_authorized=False,
                decision_status="REJECTED_UNKNOWN_EQUIPMENT",
                action_mode="BLOCKED_BY_SAFETY",
                rejection_reason=f"DEFAULT-DENY: Equipment type '{equipment_type}' is unknown or unsupported by actuator safety gate.",
                safety_hold_reason="UNKNOWN_EQUIPMENT_LOCKOUT"
            )

        allowed_actions = cls.SUPPORTED_EQUIPMENT_ACTIONS[eq_type]
        if act not in allowed_actions:
            return ActuatorSafetyDecision(
                is_authorized=False,
                decision_status="REJECTED_UNSUPPORTED_ACTION",
                action_mode="BLOCKED_BY_SAFETY",
                rejection_reason=f"DEFAULT-DENY: Action '{action}' is not supported for equipment type '{eq_type}'.",
                safety_hold_reason="UNSUPPORTED_ACTION_LOCKOUT"
            )

        # Step 4: Gather Live Genuine Telemetry
        telemetry = cls.get_pond_live_telemetry(db, pond_id, reference_now=reference_now)

        do_entry = telemetry.get("do", {})
        do_val = do_entry.get("value")
        do_age = do_entry.get("age_seconds")
        do_err = do_entry.get("error")

        temp_entry = telemetry.get("temperature", {})
        temp_val = temp_entry.get("value")
        temp_age = temp_entry.get("age_seconds")

        tan_entry = telemetry.get("tan") or telemetry.get("ammonia", {})
        tan_val = tan_entry.get("value")
        tan_age = tan_entry.get("age_seconds")

        ph_entry = telemetry.get("ph", {})
        ph_val = ph_entry.get("value")

        sal_entry = telemetry.get("salinity", {})
        sal_val = sal_entry.get("value")
        sal_age = sal_entry.get("age_seconds")
        sal_err = sal_entry.get("error")

        # Step 5: Action-Specific Safety Policy Evaluation

        # ---------------------------------------------------------------------
        # POLICY A: AERATOR STOP / STANDBY / OFF / SHUTDOWN
        # ---------------------------------------------------------------------
        if eq_type in ["AERATOR", "BACKUP_AERATOR"] and act in ["STOP", "STANDBY", "OFF", "SHUTDOWN"]:
            # Rule A1: Missing DO Telemetry -> STRICT LOCKOUT
            if do_val is None:
                reason = f"MISSING DO TELEMETRY HOLD: Cannot stop aerator {equipment_code}. Dissolved oxygen sensor reading is missing, invalid, or offline. Safety policy requires holding aeration active."
                return ActuatorSafetyDecision(
                    is_authorized=False,
                    decision_status="REJECTED_MISSING_TELEMETRY",
                    action_mode="BLOCKED_BY_SAFETY",
                    rejection_reason=reason,
                    safety_hold_reason="MISSING_DO_SHUTDOWN_LOCKOUT",
                    effective_telemetry={"do": None, "error": do_err}
                )

            # Rule A2: Stale DO Telemetry -> STRICT LOCKOUT
            if do_age is None or do_age > cls.DO_MAX_AGE_FOR_AERATOR_OFF:
                age_str = f"{int(do_age)}s" if do_age is not None else "unknown age"
                reason = f"STALE DO TELEMETRY HOLD: Cannot stop aerator {equipment_code}. DO reading is {age_str} old (limit <= {cls.DO_MAX_AGE_FOR_AERATOR_OFF}s). Fresh observation required to confirm safe oxygen conditions."
                return ActuatorSafetyDecision(
                    is_authorized=False,
                    decision_status="REJECTED_STALE_TELEMETRY",
                    action_mode="BLOCKED_BY_SAFETY",
                    rejection_reason=reason,
                    safety_hold_reason="STALE_DO_SHUTDOWN_LOCKOUT",
                    effective_telemetry={"do": do_val, "age_seconds": do_age}
                )

            # Rule A3: Hypoxia Emergency -> LOCAL SAFETY SUPREMACY
            if do_val < cls.EMERGENCY_DO_HYPOXIA_THRESHOLD:
                reason = f"LOCAL EDGE SAFETY HOLD: Cannot stop aerator {equipment_code}. Pond 0{pond_id} is in critical hypoxia (DO {do_val} mg/L < {cls.EMERGENCY_DO_HYPOXIA_THRESHOLD} mg/L safety ceiling)."
                return ActuatorSafetyDecision(
                    is_authorized=False,
                    decision_status="REJECTED_LOCAL_SAFETY_HOLD",
                    action_mode="BLOCKED_BY_SAFETY",
                    rejection_reason=reason,
                    safety_hold_reason="CRITICAL_HYPOXIA_AERATOR_LOCKOUT",
                    effective_telemetry={"do": do_val, "threshold": cls.EMERGENCY_DO_HYPOXIA_THRESHOLD}
                )

            # Rule A4: Sub-optimal DO below Boost Threshold
            if do_val < cls.BOOST_DO_THRESHOLD:
                reason = f"LOW DO HOLD: Cannot stop aerator {equipment_code}. DO is {do_val} mg/L (below boost threshold {cls.BOOST_DO_THRESHOLD} mg/L). Active aeration required."
                return ActuatorSafetyDecision(
                    is_authorized=False,
                    decision_status="REJECTED_LOW_DO",
                    action_mode="BLOCKED_BY_SAFETY",
                    rejection_reason=reason,
                    safety_hold_reason="SUBOPTIMAL_DO_HOLD",
                    effective_telemetry={"do": do_val, "threshold": cls.BOOST_DO_THRESHOLD}
                )

            # Safe to shut off aerator
            return ActuatorSafetyDecision(
                is_authorized=True,
                decision_status="AUTHORIZED",
                action_mode="MANUAL" if is_emergency_override else "AUTOMATIC",
                effective_telemetry={"do": do_val, "age_seconds": do_age}
            )

        # ---------------------------------------------------------------------
        # POLICY B: AERATOR START / BOOST / CASCADE / FAILOVER_BACKUP
        # ---------------------------------------------------------------------
        if eq_type in ["AERATOR", "BACKUP_AERATOR"] and act in ["START", "BOOST", "CASCADE", "CASCADE_ALL", "FAILOVER_BACKUP", "ON", "RUNNING"]:
            # Starting aerator is protective. If DO is measured low: emergency start.
            # If DO is missing or stale: failsafe aeration start is authorized.
            if do_val is not None and do_val < cls.EMERGENCY_DO_HYPOXIA_THRESHOLD:
                return ActuatorSafetyDecision(
                    is_authorized=True,
                    decision_status="AUTHORIZED_EMERGENCY_HYPOXIA",
                    action_mode="AUTOMATIC",
                    effective_telemetry={"do": do_val, "trigger": "CRITICAL_HYPOXIA"}
                )

            return ActuatorSafetyDecision(
                is_authorized=True,
                decision_status="AUTHORIZED",
                action_mode="MANUAL" if is_emergency_override else "AUTOMATIC",
                effective_telemetry={"do": do_val, "age_seconds": do_age}
            )

        # ---------------------------------------------------------------------
        # POLICY C: FEEDER START / DISPENSE / FEED / RESUME
        # ---------------------------------------------------------------------
        if eq_type == "FEEDER" and act in ["START", "DISPENSE", "FEED", "RESUME", "ON"]:
            # Rule C1: Missing DO -> STRICT LOCKOUT
            if do_val is None:
                reason = f"FEEDING BLOCKED: DO telemetry for Pond 0{pond_id} is missing or invalid. Feeding cannot be authorized without verified dissolved oxygen."
                return ActuatorSafetyDecision(
                    is_authorized=False,
                    decision_status="REJECTED_MISSING_TELEMETRY",
                    action_mode="BLOCKED_BY_SAFETY",
                    rejection_reason=reason,
                    safety_hold_reason="MISSING_DO_FEEDING_LOCKOUT"
                )

            # Rule C2: Stale DO -> STRICT LOCKOUT
            if do_age is None or do_age > cls.DO_MAX_AGE_FOR_FEEDING:
                age_str = f"{int(do_age)}s" if do_age is not None else "unknown"
                reason = f"FEEDING BLOCKED: DO telemetry is stale ({age_str} > {cls.DO_MAX_AGE_FOR_FEEDING}s limit). Feeding requires verified fresh oxygen."
                return ActuatorSafetyDecision(
                    is_authorized=False,
                    decision_status="REJECTED_STALE_TELEMETRY",
                    action_mode="BLOCKED_BY_SAFETY",
                    rejection_reason=reason,
                    safety_hold_reason="STALE_DO_FEEDING_LOCKOUT"
                )

            # Rule C3: Hypoxic Feeding Lockout (DO < 4.5 mg/L)
            if do_val < cls.MIN_FEEDING_DO_THRESHOLD:
                reason = f"HYPOXIA FEEDING LOCKOUT: Pond 0{pond_id} DO is {do_val} mg/L (< {cls.MIN_FEEDING_DO_THRESHOLD} mg/L safe feeding minimum). Shrimp cease ingestion and unconsumed feed degrades benthic substrate."
                return ActuatorSafetyDecision(
                    is_authorized=False,
                    decision_status="REJECTED_HYPOXIA_LOCKOUT",
                    action_mode="BLOCKED_BY_SAFETY",
                    rejection_reason=reason,
                    safety_hold_reason="CRITICAL_DO_FEEDING_LOCKOUT",
                    effective_telemetry={"do": do_val, "threshold": cls.MIN_FEEDING_DO_THRESHOLD}
                )

            # Rule C4: Temperature Checks
            if temp_val is not None:
                if temp_age and temp_age > cls.TEMP_MAX_AGE_FOR_FEEDING:
                    reason = f"FEEDING BLOCKED: Water temperature telemetry is stale ({int(temp_age)}s > {cls.TEMP_MAX_AGE_FOR_FEEDING}s limit)."
                    return ActuatorSafetyDecision(
                        is_authorized=False,
                        decision_status="REJECTED_STALE_TELEMETRY",
                        action_mode="BLOCKED_BY_SAFETY",
                        rejection_reason=reason,
                        safety_hold_reason="STALE_TEMP_FEEDING_LOCKOUT"
                    )
                if temp_val < cls.MIN_SAFE_TEMP_C or temp_val > cls.MAX_SAFE_TEMP_C:
                    reason = f"THERMAL STRESS FEEDING LOCKOUT: Water temp {temp_val}°C is outside safe physiological range ({cls.MIN_SAFE_TEMP_C} - {cls.MAX_SAFE_TEMP_C}°C)."
                    return ActuatorSafetyDecision(
                        is_authorized=False,
                        decision_status="REJECTED_THERMAL_STRESS",
                        action_mode="BLOCKED_BY_SAFETY",
                        rejection_reason=reason,
                        safety_hold_reason="THERMAL_STRESS_FEEDING_LOCKOUT",
                        effective_telemetry={"temperature": temp_val}
                    )

            # Rule C5: Ammonia Checks & Salinity-Corrected NH3 Validation
            if tan_val is not None:
                if tan_val > cls.CRITICAL_TAN_MG_L:
                    reason = f"AMMONIA TOXICITY FEEDING LOCKOUT: Total Ammonia Nitrogen {tan_val} mg/L exceeds safety ceiling {cls.CRITICAL_TAN_MG_L} mg/L."
                    return ActuatorSafetyDecision(
                        is_authorized=False,
                        decision_status="REJECTED_AMMONIA_TOXICITY",
                        action_mode="BLOCKED_BY_SAFETY",
                        rejection_reason=reason,
                        safety_hold_reason="TAN_TOXICITY_FEEDING_LOCKOUT",
                        effective_telemetry={"tan": tan_val}
                    )
                if temp_val is not None and ph_val is not None:
                    # Salinity presence validation
                    if sal_val is None:
                        reason = f"AMMONIA EVALUATION BLOCKED: Pond 0{pond_id} salinity telemetry is missing or invalid. Un-ionized ammonia toxicity cannot be calculated for safe feeding in brackish waters."
                        return ActuatorSafetyDecision(
                            is_authorized=False,
                            decision_status="REJECTED_MISSING_TELEMETRY",
                            action_mode="BLOCKED_BY_SAFETY",
                            rejection_reason=reason,
                            safety_hold_reason="MISSING_SALINITY_FEEDING_LOCKOUT",
                            effective_telemetry={"salinity": None, "error": sal_err}
                        )
                    if sal_age is None or sal_age > cls.SALINITY_MAX_AGE_FOR_FEEDING:
                        age_str = f"{int(sal_age)}s" if sal_age is not None else "unknown"
                        reason = f"AMMONIA EVALUATION BLOCKED: Salinity telemetry is stale ({age_str} > {cls.SALINITY_MAX_AGE_FOR_FEEDING}s limit). Fresh salinity observation required for un-ionized ammonia calculation."
                        return ActuatorSafetyDecision(
                            is_authorized=False,
                            decision_status="REJECTED_STALE_TELEMETRY",
                            action_mode="BLOCKED_BY_SAFETY",
                            rejection_reason=reason,
                            safety_hold_reason="STALE_SALINITY_FEEDING_LOCKOUT",
                            effective_telemetry={"salinity": sal_val, "age_seconds": sal_age}
                        )

                    # Compute authoritative salinity-corrected un-ionized NH3
                    nh3 = calculate_unionized_nh3(tan_mg_l=tan_val, ph=ph_val, temp_c=temp_val, salinity_ppt=sal_val)
                    if nh3 is not None and nh3 > cls.CRITICAL_UNIONIZED_NH3_MG_L:
                        reason = f"TOXIC NH3 FEEDING LOCKOUT: Toxic un-ionized ammonia {nh3:.4f} mg/L (at {sal_val:.1f} ppt salinity, {temp_val:.1f}°C, pH {ph_val:.2f}) exceeds critical ceiling {cls.CRITICAL_UNIONIZED_NH3_MG_L} mg/L."
                        return ActuatorSafetyDecision(
                            is_authorized=False,
                            decision_status="REJECTED_AMMONIA_TOXICITY",
                            action_mode="BLOCKED_BY_SAFETY",
                            rejection_reason=reason,
                            safety_hold_reason="NH3_TOXICITY_FEEDING_LOCKOUT",
                            effective_telemetry={"nh3": nh3, "salinity": sal_val}
                        )

            return ActuatorSafetyDecision(
                is_authorized=True,
                decision_status="AUTHORIZED",
                action_mode="MANUAL" if is_emergency_override else "AUTOMATIC",
                effective_telemetry={"do": do_val, "temperature": temp_val, "tan": tan_val, "salinity": sal_val}
            )

        # ---------------------------------------------------------------------
        # POLICY D: FEEDER STOP / SUSPEND / LOCKOUT
        # ---------------------------------------------------------------------
        if eq_type == "FEEDER" and act in ["STOP", "SUSPEND", "LOCKOUT", "OFF", "STANDBY"]:
            # Suspending feed is protective: always authorized
            return ActuatorSafetyDecision(
                is_authorized=True,
                decision_status="AUTHORIZED",
                action_mode="AUTOMATIC"
            )

        # Step 6: Strict DEFAULT-DENY Fall-through
        return ActuatorSafetyDecision(
            is_authorized=False,
            decision_status="REJECTED_DEFAULT_DENY",
            action_mode="BLOCKED_BY_SAFETY",
            rejection_reason=f"DEFAULT-DENY: Equipment '{eq_type}' with action '{act}' fell through without explicit authorization.",
            safety_hold_reason="DEFAULT_DENY_LOCKOUT"
        )
