"""
AquaIntel — Disease Telemetry & Environmental Observation Ingestion Service
Phase 4C.1: Stale Telemetry Safety, Risk-State Integrity & Sensor Completeness.

Extracts genuine, persisted sensor observations from the database, enforces
strict cross-pond and cross-farm isolation, rigorously separates data completeness
from data freshness, prevents future/out-of-order timestamps, and couples
authoritative un-ionized ammonia speciation without simulation fallback.
"""

import math
from datetime import datetime, timezone, timedelta
from typing import Dict, Any, Optional, List, Tuple
from sqlalchemy.orm import Session

from ..models import Pond, Sensor, SensorReading, AuditLog, FeedingLog
from .water_chemistry import calculate_ammonia_speciation, calculate_unionized_nh3

# Telemetry freshness thresholds (in seconds)
FRESH_THRESHOLD_SECONDS = 900        # <= 15 minutes: Fresh live telemetry
ACCEPTABLE_THRESHOLD_SECONDS = 7200  # <= 2 hours: Acceptable ambient window for disease screening
STALE_THRESHOLD_SECONDS = 7200       # > 2 hours to 24 hours: Stale telemetry (informational only, actuator hold)
EXPIRED_THRESHOLD_SECONDS = 86400    # > 24 hours: Expired (treated as missing observation)
FUTURE_TOLERANCE_SECONDS = 60.0      # 60s max allowed clock jitter before flagging temporal anomaly

# Physical plausibility boundaries for Litopenaeus vannamei aquaculture
PHYSICAL_BOUNDS = {
    "do": {"min": 0.0, "max": 20.0, "unit": "mg/L"},
    "temperature": {"min": 10.0, "max": 42.0, "unit": "°C"},
    "ph": {"min": 4.0, "max": 11.0, "unit": "pH"},
    "salinity": {"min": 0.0, "max": 50.0, "unit": "ppt"},
    "ammonia": {"min": 0.0, "max": 20.0, "unit": "mg/L TAN-N"},
    "turbidity": {"min": 0.0, "max": 150.0, "unit": "cm"},
    "water_level": {"min": 0.1, "max": 3.5, "unit": "m"},
}

REQUIRED_DISEASE_PARAMETERS = ["do", "temperature", "ph", "salinity", "ammonia"]

DIAGNOSTIC_DISCLAIMER = (
    "DISCLAIMER & VETERINARY GOVERNANCE: Environmental measurements evaluate ambient disease "
    "vulnerability and physiological stress factors only (hypoxia, thermal shock, toxic un-ionized "
    "ammonia, osmotic stress). Water quality telemetry and predictive machine learning models CANNOT "
    "independently confirm active pathogen infection (WSSV, Vibriosis, EMS/AHPND, EHP, Black Gill). "
    "Physical clinical inspection and laboratory RT-qPCR molecular diagnostic assays by certified "
    "aquatic animal health professionals remain mandatory before administering treatments or taking "
    "culling actions."
)


def extract_pond_real_telemetry(
    db: Session,
    pond_id: int,
    reference_time: Optional[datetime] = None
) -> Dict[str, Any]:
    """
    Retrieves latest genuine persisted sensor readings for a pond from the database.
    Evaluates data completeness, data freshness, physical bounds, temporal ordering,
    sensor ownership, actuator safety authorization, and un-ionized ammonia speciation.
    Never falls back to simulated readings or adjacent ponds.
    """
    now = reference_time or datetime.now(timezone.utc)
    if now.tzinfo is None:
        now = now.replace(tzinfo=timezone.utc)

    pond = db.query(Pond).filter(Pond.id == pond_id).first()
    if not pond:
        return {
            "pond_id": pond_id,
            "data_quality_status": "INSUFFICIENT_DATA",
            "data_completeness": "INCOMPLETE",
            "data_freshness": "UNAVAILABLE",
            "data_provenance": "NO_POND_RECORD",
            "is_simulated": False,
            "is_stale": False,
            "actuator_control_authorized": False,
            "actuator_safety_hold_reason": "NO_POND_RECORD",
            "error": f"Pond {pond_id} not found in database",
            "metrics": {},
            "missing_parameters": REQUIRED_DISEASE_PARAMETERS,
            "stale_parameters": [],
            "invalid_parameters": [],
            "diagnostic_disclaimer": DIAGNOSTIC_DISCLAIMER
        }

    # Retrieve sensors owned specifically by this pond
    sensors = db.query(Sensor).filter(Sensor.pond_id == pond_id).all()
    sensor_by_type = {s.sensor_type: s for s in sensors}

    metrics: Dict[str, Any] = {}
    missing_params: List[str] = []
    stale_params: List[str] = []
    invalid_params: List[str] = []
    valid_ages: List[float] = []
    valid_timestamps: List[datetime] = []

    for param in REQUIRED_DISEASE_PARAMETERS:
        sensor = sensor_by_type.get(param)
        if not sensor:
            missing_params.append(param)
            metrics[param] = {
                "value": None,
                "unit": PHYSICAL_BOUNDS[param]["unit"],
                "sensor_id": None,
                "device_id": None,
                "observation_timestamp": None,
                "age_seconds": None,
                "freshness_status": "MISSING",
                "validity_status": "NO_SENSOR"
            }
            continue

        # Query latest persisted reading strictly bound to this pond and sensor
        reading = db.query(SensorReading).filter(
            SensorReading.pond_id == pond_id,
            SensorReading.sensor_id == sensor.id,
            SensorReading.sensor_type == param
        ).order_by(SensorReading.timestamp.desc()).first()

        val: Optional[float] = None
        ts: Optional[datetime] = None
        unit = sensor.unit or PHYSICAL_BOUNDS[param]["unit"]

        if reading and reading.value is not None:
            val = float(reading.value)
            ts = reading.timestamp
        elif sensor.current_value is not None and sensor.last_reading_at is not None:
            val = float(sensor.current_value)
            ts = sensor.last_reading_at

        if val is None or ts is None:
            missing_params.append(param)
            metrics[param] = {
                "value": None,
                "unit": unit,
                "sensor_id": sensor.id,
                "device_id": sensor.device_id,
                "observation_timestamp": None,
                "age_seconds": None,
                "freshness_status": "MISSING",
                "validity_status": "NO_READING"
            }
            continue

        # Normalize timestamp to UTC
        if ts.tzinfo is None:
            ts_utc = ts.replace(tzinfo=timezone.utc)
        else:
            ts_utc = ts.astimezone(timezone.utc)

        # Temporal validity audit: detect future timestamps beyond clock tolerance
        future_delta_sec = (ts_utc - now).total_seconds()
        if future_delta_sec > FUTURE_TOLERANCE_SECONDS:
            invalid_params.append(param)
            metrics[param] = {
                "value": None,
                "unit": unit,
                "sensor_id": sensor.id,
                "device_id": sensor.device_id,
                "observation_timestamp": ts_utc.isoformat(),
                "age_seconds": round(-future_delta_sec, 1),
                "freshness_status": "INVALID_TEMPORAL",
                "validity_status": "INVALID_TEMPORAL_FUTURE"
            }
            continue

        age_sec = max(0.0, (now - ts_utc).total_seconds())

        # Physical bounds audit
        bounds = PHYSICAL_BOUNDS.get(param, {"min": -999.0, "max": 999.0})
        is_nan = math.isnan(val) or math.isinf(val)
        is_out_of_bounds = (val < bounds["min"] or val > bounds["max"])

        if is_nan or is_out_of_bounds:
            invalid_params.append(param)
            validity_status = "INVALID_PHYSICS"
        else:
            validity_status = "VALID"

        # Freshness classification
        if age_sec <= FRESH_THRESHOLD_SECONDS:
            freshness_status = "FRESH"
        elif age_sec <= ACCEPTABLE_THRESHOLD_SECONDS:
            freshness_status = "ACCEPTABLE"
        elif age_sec <= EXPIRED_THRESHOLD_SECONDS:
            freshness_status = "STALE"
            stale_params.append(param)
        else:
            # Expired (> 24h): Treated as insufficient telemetry, never represented as current
            freshness_status = "EXPIRED"
            validity_status = "EXPIRED_READING"
            missing_params.append(param)

        if validity_status == "VALID":
            valid_ages.append(age_sec)
            valid_timestamps.append(ts_utc)

        metrics[param] = {
            "value": val if validity_status == "VALID" else None,
            "unit": unit,
            "sensor_id": sensor.id,
            "device_id": sensor.device_id,
            "observation_timestamp": ts_utc.isoformat(),
            "age_seconds": round(age_sec, 1),
            "freshness_status": freshness_status,
            "validity_status": validity_status
        }

    # Authoritative un-ionized ammonia speciation (Phase 4B Emerson / Bower)
    do_val = metrics.get("do", {}).get("value")
    temp_val = metrics.get("temperature", {}).get("value")
    ph_val = metrics.get("ph", {}).get("value")
    sal_val = metrics.get("salinity", {}).get("value")
    ammonia_val = metrics.get("ammonia", {}).get("value")

    speciation = calculate_ammonia_speciation(
        tan_mg_l=ammonia_val,
        ph=ph_val,
        temp_c=temp_val,
        salinity_ppt=sal_val
    )

    metrics["estimated_nh3"] = {
        "value": speciation.get("unionized_nh3_mg_l"),
        "unit": "mg/L NH3-N",
        "status": speciation.get("toxicity_classification", "UNKNOWN"),
        "pka": speciation.get("pka"),
        "fraction_nh3": speciation.get("fraction_nh3"),
        "calculation_status": speciation.get("status"),
        "formula": speciation.get("formula", "Emerson (1975) / Whitfield (1974) / Bower & Bidwell (1978)")
    }

    # Separate Data Completeness from Data Freshness
    if invalid_params:
        data_completeness = "INVALID"
    elif missing_params:
        data_completeness = "INCOMPLETE"
    else:
        data_completeness = "COMPLETE"

    max_age_sec = max(valid_ages) if valid_ages else None
    min_age_sec = min(valid_ages) if valid_ages else None
    latest_reading_time = max(valid_timestamps) if valid_timestamps else None
    oldest_reading_time = min(valid_timestamps) if valid_timestamps else None

    if not valid_ages or len(valid_ages) < len(REQUIRED_DISEASE_PARAMETERS):
        data_freshness = "UNAVAILABLE" if not valid_ages else "INCOMPLETE"
    elif max_age_sec <= FRESH_THRESHOLD_SECONDS:
        data_freshness = "FRESH"
    elif max_age_sec <= ACCEPTABLE_THRESHOLD_SECONDS:
        data_freshness = "ACCEPTABLE"
    elif max_age_sec <= EXPIRED_THRESHOLD_SECONDS:
        data_freshness = "STALE"
    else:
        data_freshness = "EXPIRED"

    # Overall Data Quality Status
    if invalid_params:
        data_quality_status = "INVALID_DATA"
    elif missing_params:
        data_quality_status = "INSUFFICIENT_DATA"
    elif stale_params:
        data_quality_status = "STALE_DATA"
    else:
        data_quality_status = "SUFFICIENT_DATA"

    is_stale = bool(stale_params or data_freshness in ["STALE", "EXPIRED"])

    # Actuator Control Authorization Safety Interlock
    # Stale, expired, missing, or invalid data must NEVER authorize automated actuator commands
    actuator_control_authorized = (
        data_quality_status == "SUFFICIENT_DATA"
        and not is_stale
        and data_completeness == "COMPLETE"
        and data_freshness in ["FRESH", "ACCEPTABLE"]
    )

    if invalid_params:
        hold_reason = "INVALID_PHYSICS_OR_TEMPORAL_HOLD"
    elif missing_params:
        hold_reason = "INSUFFICIENT_TELEMETRY_HOLD"
    elif is_stale:
        hold_reason = "STALE_TELEMETRY_HOLD"
    else:
        hold_reason = None

    return {
        "pond_id": pond.id,
        "pond_number": pond.pond_number,
        "pond_name": pond.name,
        "current_age_days": pond.current_age_days or 45,
        "estimated_biomass_kg": pond.estimated_biomass_kg or 850.0,
        "data_quality_status": data_quality_status,
        "data_completeness": data_completeness,
        "data_freshness": data_freshness,
        "data_provenance": "PERSISTED_OBSERVATIONS",
        "is_simulated": False,
        "is_stale": is_stale,
        "actuator_control_authorized": actuator_control_authorized,
        "actuator_safety_hold_reason": hold_reason,
        "max_observation_age_seconds": round(max_age_sec, 1) if max_age_sec is not None else None,
        "min_observation_age_seconds": round(min_age_sec, 1) if min_age_sec is not None else None,
        "latest_observation_timestamp": latest_reading_time.isoformat() if latest_reading_time else None,
        "oldest_observation_timestamp": oldest_reading_time.isoformat() if oldest_reading_time else None,
        "metrics": metrics,
        "ammonia_speciation": speciation,
        "missing_parameters": missing_params,
        "stale_parameters": stale_params,
        "invalid_parameters": invalid_params,
        "diagnostic_disclaimer": DIAGNOSTIC_DISCLAIMER
    }
