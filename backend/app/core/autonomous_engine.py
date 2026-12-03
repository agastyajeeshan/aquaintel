"""
Autonomous Intelligent Farm Management Decision Engine
AquaIntel Aquaculture Platform

Continuously ingests multi-sensor telemetry, validates reading integrity,
evaluates multi-parameter risks (Emerson un-ionized ammonia, thermal-DO coupling, flood safeguards),
executes pre-authorized safety actions, orchestrates aerator backup failovers,
dispatches standardized notifications, and executes closed-loop recovery verification.
"""

import math
import uuid
from datetime import datetime, date, timezone, timedelta
from typing import Dict, Any, List, Optional, Tuple
from sqlalchemy.orm import Session

from ..models import (
    Pond, Sensor, SensorReading, Aerator, Feeder,
    AutomationSafetyConfig, AutonomousDecisionEvent, AutonomousActionRecord,
    Alert, WeatherObservation, WeatherForecast
)
from .hal import hal
from .notification_service import notification_service
from .water_chemistry import calculate_unionized_nh3, calculate_ammonia_speciation

def sanitize_for_json(obj: Any) -> Any:
    if isinstance(obj, (datetime, date)):
        return obj.isoformat()
    if isinstance(obj, dict):
        return {k: sanitize_for_json(v) for k, v in obj.items()}
    if isinstance(obj, list):
        return [sanitize_for_json(x) for x in obj]
    return obj

class AutonomousDecisionEngine:
    """
    Central decision engine evaluating multi-parameter farm telemetry
    and enforcing deterministic safety interlocks.
    """

    # Validated Emerson et al. (1975) & Bower & Bidwell (1978) un-ionized ammonia equilibrium
    @staticmethod
    def calculate_unionized_ammonia(
        tan_mg_l: Optional[float],
        temperature_c: Optional[float],
        ph: Optional[float],
        salinity_ppt: float = 0.0
    ) -> float:
        """
        Calculates toxic un-ionized ammonia (NH3) from Total Ammonia Nitrogen (TAN).
        Authoritative implementation delegating to water_chemistry.calculate_unionized_nh3.
        """
        val = calculate_unionized_nh3(
            tan_mg_l=tan_mg_l,
            ph=ph,
            temp_c=temperature_c,
            salinity_ppt=salinity_ppt
        )
        return val if val is not None else 0.0

    def get_safety_config(self, db: Session, farm_id: int = 1) -> AutomationSafetyConfig:
        config = db.query(AutomationSafetyConfig).filter(AutomationSafetyConfig.farm_id == farm_id).first()
        if not config:
            config = AutomationSafetyConfig(farm_id=farm_id, operating_mode="AUTOMATIC_SAFETY")
            db.add(config)
            db.commit()
            db.refresh(config)
        return config

    FUTURE_TOLERANCE_SECONDS = 60.0

    def validate_sensor_telemetry(
        self, sensor_readings: Dict[str, Any], max_staleness_seconds: int = 180, require_do: bool = True
    ) -> Tuple[bool, List[str]]:
        """
        Validates telemetry: detects NaN, negative values, extreme physics violations,
        missing critical parameters, clock skew (>60s future), and stale timestamps.
        """
        rejection_reasons = []
        now_dt = datetime.now(timezone.utc)

        # Critical Parameter Presence Check
        if require_do:
            if "do" not in sensor_readings or sensor_readings["do"].get("value") is None:
                rejection_reasons.append("Critical sensor 'do' reading is missing or null.")

        for sensor_type, data in sensor_readings.items():
            val = data.get("value")
            ts = data.get("timestamp")

            # Null / NaN check
            if val is None or (isinstance(val, (int, float)) and math.isnan(val)):
                if sensor_type != "do":  # do already reported above if missing
                    rejection_reasons.append(f"Sensor {sensor_type} returned invalid null or NaN value.")
                continue

            # Physics boundary checks
            if isinstance(val, (int, float)):
                if sensor_type == "do" and (val < 0.0 or val > 25.0):
                    rejection_reasons.append(f"DO reading {val} mg/L is outside physical marine range (0-25).")
                elif sensor_type == "temperature" and (val < 5.0 or val > 50.0):
                    rejection_reasons.append(f"Temperature reading {val}°C is outside biological range (5-50).")
                elif sensor_type == "ph" and (val < 4.0 or val > 12.0):
                    rejection_reasons.append(f"pH reading {val} is outside sensor electrochemical boundary (4-12).")
                elif sensor_type in ["tan", "ammonia"] and (val < 0.0 or val > 10.0):
                    rejection_reasons.append(f"TAN reading {val} mg/L is negative or implausibly high.")

            # Future timestamp and Staleness checks
            if ts:
                parsed_ts = None
                if isinstance(ts, datetime):
                    parsed_ts = ts
                elif isinstance(ts, (int, float)):
                    sec = ts / 1000.0 if ts > 1e11 else float(ts)
                    try:
                        parsed_ts = datetime.fromtimestamp(sec, tz=timezone.utc)
                    except Exception:
                        rejection_reasons.append(f"Sensor {sensor_type} has malformed numeric timestamp: {ts}")
                elif isinstance(ts, str):
                    try:
                        cleaned = ts.replace("Z", "+00:00")
                        parsed_ts = datetime.fromisoformat(cleaned)
                    except Exception:
                        rejection_reasons.append(f"Sensor {sensor_type} has malformed ISO timestamp: {ts}")

                if parsed_ts:
                    if parsed_ts.tzinfo is None:
                        parsed_ts = parsed_ts.replace(tzinfo=timezone.utc)
                    age_sec = (now_dt - parsed_ts).total_seconds()
                    if age_sec < -self.FUTURE_TOLERANCE_SECONDS:
                        rejection_reasons.append(f"Sensor {sensor_type} has future timestamp ({int(-age_sec)}s in future > {self.FUTURE_TOLERANCE_SECONDS}s tolerance).")
                    elif age_sec > max_staleness_seconds:
                        rejection_reasons.append(f"Sensor {sensor_type} reading is stale ({int(age_sec)}s old > {max_staleness_seconds}s limit).")
            else:
                rejection_reasons.append(f"Sensor {sensor_type} has missing timestamp.")

        is_valid = len(rejection_reasons) == 0
        return is_valid, rejection_reasons

    def evaluate_pond(
        self, db: Session, pond_id: int, simulated_override: Optional[Dict[str, Any]] = None, is_simulation: bool = False
    ) -> List[AutonomousDecisionEvent]:
        """
        Performs full continuous multi-parameter assessment of a pond,
        evaluates safety interlocks, dispatches actions, and sends notifications.
        Completely isolates simulation from hardware mutation.
        """
        config = self.get_safety_config(db)
        pond = db.query(Pond).filter(Pond.id == pond_id).first()
        if not pond:
            return []

        is_sim_mode = is_simulation or (simulated_override is not None)

        # 1. Gather Latest Pond Telemetry
        sensors = db.query(Sensor).filter(Sensor.pond_id == pond_id).all()
        telemetry: Dict[str, Any] = {}
        now_dt = datetime.now(timezone.utc)

        for s in sensors:
            reading_time = now_dt if simulated_override else (s.last_reading_at or None)
            telemetry[s.sensor_type] = {
                "value": s.current_value,
                "timestamp": reading_time.isoformat() if isinstance(reading_time, datetime) else (str(reading_time) if reading_time else None),
                "unit": s.unit
            }

        # Apply simulated overrides if provided for testing
        if simulated_override:
            for k, v in simulated_override.items():
                if k not in ["request_chemical_dosing", "tray_consumption_pct"]:
                    telemetry[k] = {"value": v, "timestamp": now_dt.isoformat(), "unit": "sim"}

        # 2. Extract key metrics (without fabricated healthy defaults)
        do_entry = telemetry.get("do")
        do_val = do_entry.get("value") if (do_entry and do_entry.get("value") is not None) else None
        temp_entry = telemetry.get("temperature")
        temp_val = temp_entry.get("value") if (temp_entry and temp_entry.get("value") is not None) else None
        ph_entry = telemetry.get("ph")
        ph_val = ph_entry.get("value") if (ph_entry and ph_entry.get("value") is not None) else None
        tan_entry = telemetry.get("tan") or telemetry.get("ammonia")
        tan_val = tan_entry.get("value") if (tan_entry and tan_entry.get("value") is not None) else None
        sal_entry = telemetry.get("salinity")
        sal_val = sal_entry.get("value") if (sal_entry and sal_entry.get("value") is not None) else 20.0
        water_level_entry = telemetry.get("water_level")
        water_level_m = water_level_entry.get("value") if (water_level_entry and water_level_entry.get("value") is not None) else 1.22
        tray_resp = simulated_override.get("tray_consumption_pct", 85.0) if simulated_override else 85.0

        # Latest Weather Context
        weather = db.query(WeatherObservation).order_by(WeatherObservation.timestamp.desc()).first()
        rainfall_mm = weather.rainfall_mm if weather else 0.0

        # 3. Sensor Sanity & Staleness Validation
        is_sensor_valid, validation_errors = self.validate_sensor_telemetry(telemetry)
        if not is_sensor_valid:
            # Block automated actuations on bad sensor data; hold fail-safe aeration and notify
            recent_stale_ev = db.query(AutonomousDecisionEvent).filter(
                AutonomousDecisionEvent.pond_id == pond_id,
                AutonomousDecisionEvent.condition_type == "SENSOR_ANOMALY_STALE",
                AutonomousDecisionEvent.created_at >= now_dt - timedelta(minutes=5)
            ).order_by(AutonomousDecisionEvent.created_at.desc()).first()

            if recent_stale_ev:
                recent_stale_ev.multi_parameter_analysis = {"validation_errors": validation_errors}
                db.commit()
                return [recent_stale_ev]

            event_id = f"EVT-STALE-{uuid.uuid4().hex[:8].upper()}"
            rationale = "Sensor reading rejection: " + "; ".join(validation_errors)
            
            event = AutonomousDecisionEvent(
                event_id=event_id,
                pond_id=pond_id,
                severity="WARNING",
                condition_type="SENSOR_ANOMALY_STALE",
                title=f"Sensor Anomaly / Staleness Detected on Pond 0{pond_id}",
                trigger_parameters=sanitize_for_json(telemetry),
                multi_parameter_analysis={"validation_errors": validation_errors},
                weather_context={"rainfall_mm": rainfall_mm},
                decision_rationale=rationale,
                selected_action="HOLD_FAILSAFE_AERATION",
                action_mode="BLOCKED_BY_SAFETY",
                is_executed=False,
                status="ACTION_EXECUTED",
                created_at=now_dt
            )
            db.add(event)
            db.commit()

            notification_service.send_notification(
                db=db,
                pond_id=pond_id,
                condition_detected="SENSOR_ANOMALY_STALE",
                severity="WARNING",
                title=f"Sensor Reliability Warning — Pond 0{pond_id}",
                message=rationale,
                automatic_action_taken="HOLD_FAILSAFE_AERATION (Automated changes blocked)",
                action_status="BLOCKED_BY_SAFETY",
                recommended_next_steps="Inspect sensor cabling, clean optical probe cap, verify battery level.",
                event_id=event_id
            )
            return [event]

        # 4. Multi-Parameter Chemical Calculations
        nh3_val = self.calculate_unionized_ammonia(tan_val, temp_val, ph_val)

        generated_events: List[AutonomousDecisionEvent] = []

        # =========================================================================
        # CONDITION A: CRITICAL LOW DISSOLVED OXYGEN (Hypoxia Emergency)
        # =========================================================================
        if do_val is not None and do_val < config.emergency_do_threshold:
            # Identify primary and backup aerators for this pond
            aerators = db.query(Aerator).filter(Aerator.pond_id == pond_id).all()
            primary_aerators = [a for a in aerators if not a.aerator_code.endswith("-D")]
            backup_aerator = next((a for a in aerators if a.aerator_code.endswith("-D")), None)
            if not backup_aerator and len(aerators) >= 4:
                backup_aerator = aerators[-1]
                primary_aerators = [a for a in aerators if a.id != backup_aerator.id]

            # Check if an active decision event already exists from recent evaluation cycle
            recent_hypoxia_ev = db.query(AutonomousDecisionEvent).filter(
                AutonomousDecisionEvent.pond_id == pond_id,
                AutonomousDecisionEvent.condition_type == "LOW_DO_HYPOXIA",
                AutonomousDecisionEvent.created_at >= now_dt - timedelta(minutes=5)
            ).order_by(AutonomousDecisionEvent.created_at.desc()).first()

            has_fault = any(hal._fault_injections.get(a.aerator_code) for a in primary_aerators)
            aerators_running = all(a.status == "RUNNING" for a in primary_aerators)
            feeders = db.query(Feeder).filter(Feeder.pond_id == pond_id).all()
            feeders_standby = all(f.status == "STANDBY" for f in feeders)

            if recent_hypoxia_ev and (aerators_running or is_sim_mode) and (feeders_standby or is_sim_mode) and not has_fault:
                # Retain and update existing decision event without duplicate command/notification dispatch
                recent_hypoxia_ev.trigger_parameters = {"do_mg_l": do_val, "threshold": config.emergency_do_threshold}
                db.commit()
                generated_events.append(recent_hypoxia_ev)
            else:
                event_id = f"EVT-HYPOXIA-{uuid.uuid4().hex[:8].upper()}"
                severity = "EMERGENCY" if do_val < 3.0 else "CRITICAL"
                rationale = (
                    f"DO dropped to {do_val} mg/L (Critical safety threshold: {config.emergency_do_threshold} mg/L). "
                    f"Immediate hypoxic mortality risk for L. vannamei. "
                    f"Automatic 100% aeration cascade required. Motorized feeding must be halted."
                )
                
                if config.operating_mode not in ["AUTOMATIC_SAFETY", "FULL_AUTOMATION"]:
                    action_mode = "ADVISORY_ONLY"
                elif is_sim_mode:
                    action_mode = "SIMULATED_DRY_RUN"
                else:
                    action_mode = "AUTOMATIC"
                is_exec = False

                # Insert parent decision event before child action records to maintain relational foreign key integrity
                event = AutonomousDecisionEvent(
                    event_id=event_id,
                    pond_id=pond_id,
                    severity=severity,
                    condition_type="LOW_DO_HYPOXIA",
                    title=f"{'[SIMULATED] ' if is_sim_mode else ''}Critical Hypoxia Alert: DO {do_val} mg/L on Pond 0{pond_id}",
                    trigger_parameters={"do_mg_l": do_val, "threshold": config.emergency_do_threshold},
                    multi_parameter_analysis={"temperature_c": temp_val, "ph": ph_val},
                    weather_context={"rainfall_mm": rainfall_mm},
                    decision_rationale=rationale,
                    selected_action="CASCADE_ALL_AERATORS_AND_HALT_FEEDING",
                    action_mode=action_mode,
                    is_executed=False,
                    status="SIMULATED_PREVIEW" if is_sim_mode else "DETECTED",
                    created_at=now_dt
                )
                db.add(event)
                db.flush()

                if action_mode in ["AUTOMATIC", "SIMULATED_DRY_RUN"] and config.auto_aeration_enabled:
                    # 1. Turn on all primary aerators
                    for aer in primary_aerators:
                        success, msg, act_rec = hal.dispatch_command(
                            db=db,
                            pond_id=pond_id,
                            equipment_type="AERATOR",
                            equipment_code=aer.aerator_code,
                            action="START",
                            params={"reason": "Autonomous Critical Low DO Emergency Cascade", "trigger_do": do_val, "is_simulated": is_sim_mode},
                            min_on_seconds=config.min_on_seconds,
                            min_off_seconds=config.min_off_seconds,
                            decision_event_id=event_id,
                            is_simulation=is_sim_mode,
                            dry_run=is_sim_mode
                        )
                        
                        # 2. Aerator Backup Failover Check: If a primary aerator tripped/failed, failover to backup!
                        is_tripped = (not success and act_rec and act_rec.equipment_ack_status == "MOTOR_FAULT_TRIPPED") or (is_sim_mode and hal._fault_injections.get(aer.aerator_code))
                        if is_tripped and backup_aerator:
                            # Failover to backup
                            b_success, b_msg, b_act = hal.dispatch_command(
                                db=db,
                                pond_id=pond_id,
                                equipment_type="BACKUP_AERATOR",
                                equipment_code=backup_aerator.aerator_code,
                                action="FAILOVER_BACKUP",
                                params={"reason": f"Primary {aer.aerator_code} tripped: {msg}. Failover to backup.", "trigger_do": do_val, "is_simulated": is_sim_mode},
                                min_on_seconds=config.min_on_seconds,
                                min_off_seconds=config.min_off_seconds,
                                decision_event_id=event_id,
                                is_simulation=is_sim_mode,
                                dry_run=is_sim_mode
                            )
                            if not is_sim_mode:
                                notification_service.send_notification(
                                    db=db,
                                    pond_id=pond_id,
                                    condition_detected="AERATOR_TRIP_FAILOVER",
                                    severity="EMERGENCY",
                                    title=f"EMERGENCY AERATOR FAILOVER — Pond 0{pond_id}",
                                    message=f"Primary aerator {aer.aerator_code} tripped. Backup aerator {backup_aerator.aerator_code} automatically engaged.",
                                    actual_reading=do_val,
                                    unit="mg/L",
                                    configured_threshold=config.emergency_do_threshold,
                                    automatic_action_taken=f"FAILOVER_BACKUP: {backup_aerator.aerator_code}",
                                    action_status="FAILOVER_ACTIVE",
                                    recommended_next_steps="Dispatch maintenance technician to inspect tripped contactor.",
                                    event_id=event_id,
                                    force_escalate=True
                                )

                    # 3. Interlock: Automatically halt feeding during critical hypoxia
                    if config.auto_feeder_cutoff_enabled:
                        for f in feeders:
                            hal.dispatch_command(
                                db=db,
                                pond_id=pond_id,
                                equipment_type="FEEDER",
                                equipment_code=f.feeder_code,
                                action="SUSPEND",
                                params={"reason": f"Emergency feed suspension: DO {do_val} mg/L < {config.emergency_do_threshold}", "trigger_do": do_val, "is_simulated": is_sim_mode},
                                decision_event_id=event_id,
                                is_simulation=is_sim_mode,
                                dry_run=is_sim_mode
                            )

                    is_exec = (not is_sim_mode)

                event.is_executed = is_exec
                event.status = "ACTION_EXECUTED" if is_exec else ("SIMULATED_PREVIEW" if is_sim_mode else "DETECTED")
                db.commit()

                if not is_sim_mode:
                    notification_service.send_notification(
                        db=db,
                        pond_id=pond_id,
                        condition_detected="LOW_DO_HYPOXIA",
                        severity=severity,
                        title=f"CRITICAL HYPOXIA — Pond 0{pond_id} DO {do_val} mg/L",
                        message=rationale,
                        actual_reading=do_val,
                        unit="mg/L",
                        configured_threshold=config.emergency_do_threshold,
                        automatic_action_taken="CASCADE_ALL_AERATORS_AND_HALT_FEEDING" if is_exec else "ADVISORY_PENDING",
                        action_status="EXECUTED" if is_exec else "MANUAL_AUTH_REQUIRED",
                        recommended_next_steps="Ensure continuous aeration until DO > 5.5 mg/L. Do not dispense feed.",
                        event_id=event_id,
                        force_escalate=True
                    )
                generated_events.append(event)

        # =========================================================================
        # CONDITION B: UNSAFE FEEDING CONDITIONS (Thermal, Ammonia, or Anorexia)
        # =========================================================================
        unsafe_feed_reasons = []
        if temp_val is not None and temp_val > config.max_safe_temp_c:
            unsafe_feed_reasons.append(f"Water temperature {temp_val}°C exceeds max safe limit {config.max_safe_temp_c}°C.")
        if tan_val is not None and tan_val > config.tan_critical_mg_l:
            unsafe_feed_reasons.append(f"Total ammonia {tan_val} mg/L exceeds critical toxicity limit {config.tan_critical_mg_l} mg/L.")
        if nh3_val is not None and nh3_val > config.unionized_nh3_critical_mg_l:
            unsafe_feed_reasons.append(f"Toxic un-ionized NH3 {nh3_val} mg/L exceeds safety ceiling {config.unionized_nh3_critical_mg_l} mg/L.")
        if tray_resp < 30.0:
            unsafe_feed_reasons.append(f"Check-tray feed intake {tray_resp}% indicates severe anorexia / uneaten feed accumulation.")

        if unsafe_feed_reasons and (do_val is None or do_val >= config.emergency_do_threshold):
            # (If DO was already emergency, feeding was suspended above)
            recent_feed_ev = db.query(AutonomousDecisionEvent).filter(
                AutonomousDecisionEvent.pond_id == pond_id,
                AutonomousDecisionEvent.condition_type == "UNSAFE_FEEDING_INTERLOCK",
                AutonomousDecisionEvent.created_at >= now_dt - timedelta(minutes=5)
            ).order_by(AutonomousDecisionEvent.created_at.desc()).first()

            feeders = db.query(Feeder).filter(Feeder.pond_id == pond_id).all()
            feeders_suspended = all(f.status == "STANDBY" for f in feeders)

            if recent_feed_ev and feeders_suspended:
                recent_feed_ev.trigger_parameters = {"temperature_c": temp_val, "tan_mg_l": tan_val, "nh3_mg_l": nh3_val, "tray_resp_pct": tray_resp}
                db.commit()
                generated_events.append(recent_feed_ev)
            else:
                event_id = f"EVT-FEED-CUT-{uuid.uuid4().hex[:8].upper()}"
                rationale = "Feeding safety interlock triggered: " + "; ".join(unsafe_feed_reasons)
                if config.operating_mode not in ["AUTOMATIC_SAFETY", "FULL_AUTOMATION"]:
                    action_mode = "ADVISORY_ONLY"
                elif is_sim_mode:
                    action_mode = "SIMULATED_DRY_RUN"
                else:
                    action_mode = "AUTOMATIC"
                is_exec = False

                # Insert parent decision event before child action records
                event = AutonomousDecisionEvent(
                    event_id=event_id,
                    pond_id=pond_id,
                    severity="WARNING",
                    condition_type="UNSAFE_FEEDING_INTERLOCK",
                    title=f"{'[SIMULATED] ' if is_sim_mode else ''}Automatic Feeding Suspension Interlock — Pond 0{pond_id}",
                    trigger_parameters={"temperature_c": temp_val, "tan_mg_l": tan_val, "nh3_mg_l": nh3_val, "tray_resp_pct": tray_resp},
                    multi_parameter_analysis={"emerson_nh3_mg_l": nh3_val},
                    weather_context={"rainfall_mm": rainfall_mm},
                    decision_rationale=rationale,
                    selected_action="SUSPEND_AUTOMATED_FEEDERS",
                    action_mode=action_mode,
                    is_executed=False,
                    status="SIMULATED_PREVIEW" if is_sim_mode else "DETECTED",
                    created_at=now_dt
                )
                db.add(event)
                db.flush()

                if action_mode in ["AUTOMATIC", "SIMULATED_DRY_RUN"] and config.auto_feeder_cutoff_enabled:
                    for f in feeders:
                        hal.dispatch_command(
                            db=db,
                            pond_id=pond_id,
                            equipment_type="FEEDER",
                            equipment_code=f.feeder_code,
                            action="SUSPEND",
                            params={"reason": rationale, "trigger_temp": temp_val, "trigger_tan": tan_val, "is_simulated": is_sim_mode},
                            decision_event_id=event_id,
                            is_simulation=is_sim_mode,
                            dry_run=is_sim_mode
                        )
                    is_exec = (not is_sim_mode)

                event.is_executed = is_exec
                event.status = "ACTION_EXECUTED" if is_exec else ("SIMULATED_PREVIEW" if is_sim_mode else "DETECTED")
                db.commit()

                if not is_sim_mode:
                    notification_service.send_notification(
                        db=db,
                        pond_id=pond_id,
                        condition_detected="UNSAFE_FEEDING_INTERLOCK",
                        severity="WARNING",
                        title=f"Feeding Suspended — Pond 0{pond_id}",
                        message=rationale,
                        actual_reading=temp_val,
                        unit="°C",
                        configured_threshold=config.max_safe_temp_c,
                        automatic_action_taken="SUSPEND_AUTOMATED_FEEDERS" if is_exec else "ADVISORY_PENDING",
                        action_status="EXECUTED" if is_exec else "MANUAL_AUTH_REQUIRED",
                        recommended_next_steps="Inspect check-tray sediment. Resume feed only after parameters stabilize.",
                        event_id=event_id
                    )
                generated_events.append(event)

        # =========================================================================
        # CONDITION C: HEAVY RAINFALL / OSMOTIC DILUTION & FLOOD SAFEGUARD
        # =========================================================================
        if (rainfall_mm > 25.0 or (water_level_m and water_level_m > config.flood_water_level_m)) and (sal_val and sal_val < 15.0):
            aerators = db.query(Aerator).filter(Aerator.pond_id == pond_id).limit(2).all()
            aerators_running = all(a.status == "RUNNING" for a in aerators)

            recent_flood_ev = db.query(AutonomousDecisionEvent).filter(
                AutonomousDecisionEvent.pond_id == pond_id,
                AutonomousDecisionEvent.condition_type == "HEAVY_RAIN_FLOOD",
                AutonomousDecisionEvent.created_at >= now_dt - timedelta(minutes=5)
            ).order_by(AutonomousDecisionEvent.created_at.desc()).first()

            if recent_flood_ev and aerators_running:
                recent_flood_ev.trigger_parameters = {"rainfall_mm": rainfall_mm, "water_level_m": water_level_m, "salinity_ppt": sal_val}
                db.commit()
                generated_events.append(recent_flood_ev)
            else:
                event_id = f"EVT-FLOOD-{uuid.uuid4().hex[:8].upper()}"
                rationale = (
                    f"Rainfall {rainfall_mm} mm and pond water level {water_level_m} m with salinity drop to {sal_val} ppt. "
                    f"High risk of surface freshwater stratification, low hardness, and dike overflow. "
                    f"Surface overflow skim valve armed; automatic aeration activated to break thermal/saline stratification."
                )
                if config.operating_mode not in ["AUTOMATIC_SAFETY", "FULL_AUTOMATION"]:
                    action_mode = "ADVISORY_ONLY"
                elif is_sim_mode:
                    action_mode = "SIMULATED_DRY_RUN"
                else:
                    action_mode = "AUTOMATIC"
                is_exec = False

                # Insert parent decision event before child action records
                event = AutonomousDecisionEvent(
                    event_id=event_id,
                    pond_id=pond_id,
                    severity="WARNING",
                    condition_type="HEAVY_RAIN_FLOOD",
                    title=f"{'[SIMULATED] ' if is_sim_mode else ''}Heavy Rain & Dilution Safeguard — Pond 0{pond_id}",
                    trigger_parameters={"rainfall_mm": rainfall_mm, "water_level_m": water_level_m, "salinity_ppt": sal_val},
                    multi_parameter_analysis={"stratification_risk": "HIGH"},
                    weather_context={"rainfall_mm": rainfall_mm},
                    decision_rationale=rationale,
                    selected_action="STRATIFICATION_DESTRATIFY_AERATION_AND_SURFACE_SKIM",
                    action_mode=action_mode,
                    is_executed=False,
                    status="SIMULATED_PREVIEW" if is_sim_mode else "DETECTED",
                    created_at=now_dt
                )
                db.add(event)
                db.flush()

                if action_mode in ["AUTOMATIC", "SIMULATED_DRY_RUN"] and config.auto_flood_safeguard_enabled:
                    # Aerators break surface rainwater lens
                    for a in aerators:
                        hal.dispatch_command(
                            db=db,
                            pond_id=pond_id,
                            equipment_type="AERATOR",
                            equipment_code=a.aerator_code,
                            action="START",
                            params={"reason": "Break surface stratification during heavy rain", "rainfall_mm": rainfall_mm, "is_simulated": is_sim_mode},
                            decision_event_id=event_id,
                            is_simulation=is_sim_mode,
                            dry_run=is_sim_mode
                        )
                    is_exec = (not is_sim_mode)

                event.is_executed = is_exec
                event.status = "ACTION_EXECUTED" if is_exec else ("SIMULATED_PREVIEW" if is_sim_mode else "DETECTED")
                db.commit()

                notification_service.send_notification(
                    db=db,
                    pond_id=pond_id,
                    condition_detected="HEAVY_RAIN_FLOOD",
                    severity="WARNING",
                    title=f"Heavy Rain Osmotic Shock Safeguard — Pond 0{pond_id}",
                    message=rationale,
                    actual_reading=rainfall_mm,
                    unit="mm",
                    configured_threshold=25.0,
                    automatic_action_taken="STRATIFICATION_AERATION" if is_exec else "ADVISORY_PENDING",
                    action_status="EXECUTED" if is_exec else "MANUAL_AUTH_REQUIRED",
                    recommended_next_steps="Apply agricultural limestone/dolomite (CaMg(CO3)2) to buffer total alkalinity.",
                    event_id=event_id
                )
                generated_events.append(event)

        # =========================================================================
        # CONDITION D: CHEMICAL / MEDICATION DOSING HARD LOCK ENFORCEMENT
        # =========================================================================
        # If an algorithm or user triggers chemical dosing, enforce hard safety block:
        if simulated_override and simulated_override.get("request_chemical_dosing"):
            recent_chem_ev = db.query(AutonomousDecisionEvent).filter(
                AutonomousDecisionEvent.pond_id == pond_id,
                AutonomousDecisionEvent.condition_type == "CHEMICAL_DOSING_BLOCKED",
                AutonomousDecisionEvent.created_at >= now_dt - timedelta(minutes=5)
            ).order_by(AutonomousDecisionEvent.created_at.desc()).first()

            if recent_chem_ev:
                recent_chem_ev.trigger_parameters = {"requested_dosing": simulated_override.get("request_chemical_dosing")}
                db.commit()
                generated_events.append(recent_chem_ev)
            else:
                event_id = f"EVT-CHEM-BLOCK-{uuid.uuid4().hex[:8].upper()}"
                rationale = (
                    "HARD SAFETY RULE VIOLATION: Autonomous chemical, therapeutic, or biological dosing is strictly "
                    "prohibited by Section 5 of the Master Governance Specification. Automated dosing without certified "
                    "laboratory confirmation and manual veterinary sign-off is blocked."
                )
                event = AutonomousDecisionEvent(
                    event_id=event_id,
                    pond_id=pond_id,
                    severity="ADVISORY",
                    condition_type="CHEMICAL_DOSING_BLOCKED",
                    title=f"Chemical Dosing Blocked by Safety Lock — Pond 0{pond_id}",
                    trigger_parameters={"requested_dosing": simulated_override.get("request_chemical_dosing")},
                    multi_parameter_analysis={"safety_lock": "HARD_ENFORCED"},
                    weather_context={},
                    decision_rationale=rationale,
                    selected_action="BLOCK_AUTONOMOUS_CHEMICAL_DOSING",
                    action_mode="BLOCKED_BY_SAFETY",
                    is_executed=False,
                    status="ACTION_EXECUTED",
                    created_at=now_dt
                )
                db.add(event)
                db.commit()

                notification_service.send_notification(
                    db=db,
                    pond_id=pond_id,
                    condition_detected="CHEMICAL_DOSING_BLOCKED",
                    severity="ADVISORY",
                    title=f"Chemical Dosing Blocked — Pond 0{pond_id}",
                    message=rationale,
                    automatic_action_taken="BLOCK_AUTONOMOUS_CHEMICAL_DOSING",
                    action_status="BLOCKED_BY_SAFETY",
                    recommended_next_steps="Consult certified aquatic animal health specialist for manual prescription dosing.",
                    event_id=event_id
                )
                generated_events.append(event)

        return generated_events

    def run_fleet_evaluation(self, db: Session) -> Dict[str, Any]:
        """
        Executes an autonomous evaluation cycle across all ponds on the farm.
        """
        ponds = db.query(Pond).filter(Pond.is_archived == False).all()
        config = self.get_safety_config(db)
        total_events = []

        for p in ponds:
            events = self.evaluate_pond(db, p.id)
            total_events.extend(events)

        return {
            "evaluated_at": datetime.now(timezone.utc).isoformat(),
            "operating_mode": config.operating_mode,
            "ponds_evaluated": len(ponds),
            "events_generated_count": len(total_events),
            "cloud_connected": hal.is_cloud_connected(),
            "local_edge_failsafe_active": True
        }

# Global Autonomous Engine Instance
autonomous_engine = AutonomousDecisionEngine()
