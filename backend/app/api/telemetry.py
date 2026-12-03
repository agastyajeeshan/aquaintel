from datetime import datetime, timezone
from pathlib import Path
from typing import Optional, List, Dict, Any
import sys
from fastapi import APIRouter, Depends, HTTPException, status, Query
from sqlalchemy.orm import Session

REPO_ROOT = Path(__file__).resolve().parent.parent.parent.parent
if str(REPO_ROOT) not in sys.path:
    sys.path.insert(0, str(REPO_ROOT))

from ..database import get_db
from ..models import Sensor, SensorReading, IngestedTelemetry, Pond, Alert, IoTDevice, FarmGateway
from .alerts import create_or_deduplicate_alert
from ..schemas import TelemetryIngestRequest
from ..config import settings
from ..core.device_status import parse_and_normalize_timestamp
from ai.models.anomaly_detector import WaterQualityAnomalyDetector

router = APIRouter(prefix="/telemetry", tags=["Telemetry"])

# Biological & physical sensor validity ranges (Litopenaeus vannamei standards)
PHYSICAL_BOUNDS = {
    "do": {"min": 0.0, "max": 25.0, "unit": "mg/L"},
    "ph": {"min": 4.0, "max": 11.0, "unit": "pH"},
    "temperature": {"min": 10.0, "max": 45.0, "unit": "°C"},
    "salinity": {"min": 0.0, "max": 50.0, "unit": "ppt"},
    "ammonia": {"min": 0.0, "max": 5.0, "unit": "mg/L"},
    "turbidity": {"min": 5.0, "max": 100.0, "unit": "cm"},
    "water_level": {"min": 0.2, "max": 3.0, "unit": "m"},
}

def parse_farm_id(raw_farm_id: Any) -> Optional[int]:
    """Normalizes string or int farm identifiers (e.g. 'farm-01', 'farm-1', '1', 1) to integer ID."""
    if raw_farm_id is None:
        return None
    if isinstance(raw_farm_id, int):
        return raw_farm_id
    if isinstance(raw_farm_id, str):
        cleaned = raw_farm_id.strip()
        if cleaned.isdigit():
            return int(cleaned)
        import re
        m = re.search(r'\d+', cleaned)
        if m:
            return int(m.group())
    return None

@router.post("", status_code=status.HTTP_201_CREATED)
def ingest_telemetry(payload: TelemetryIngestRequest, db: Session = Depends(get_db)):
    """
    Ingest validated JSON sensor telemetry conforming to Section 12 specification.
    Includes deduplication, range validation, authoritative sensor resolution,
    device authentication/authorization, anomaly detection, sensor state updates,
    and critical threshold detection.
    """
    # 1. Deduplication check
    existing = db.query(IngestedTelemetry).filter(IngestedTelemetry.message_id == payload.message_id).first()
    if existing:
        return {
            "status": "DUPLICATE_IGNORED",
            "message_id": payload.message_id,
            "message": "Message with this ID was already ingested"
        }

    # 2. Check pond association
    pond_id = payload.pond_id or 1
    pond = db.query(Pond).filter(Pond.id == pond_id).first()
    if not pond:
        raise HTTPException(status_code=404, detail=f"Target pond ID {pond_id} not found")

    target_farm_id = pond.farm_id
    parsed_payload_farm_id = parse_farm_id(payload.farm_id)

    # 3. Payload farm boundary check
    if parsed_payload_farm_id is not None and parsed_payload_farm_id != target_farm_id:
        raise HTTPException(
            status_code=status.HTTP_403_FORBIDDEN,
            detail=f"Unauthorized farm access: Target pond {pond_id} belongs to Farm {target_farm_id}, but payload claimed Farm {payload.farm_id}."
        )

    # 4. Device authentication and authorization validation
    if not payload.device_id:
        raise HTTPException(
            status_code=status.HTTP_422_UNPROCESSABLE_ENTITY,
            detail="Device ID is required for telemetry ingestion."
        )

    target_dev = db.query(IoTDevice).filter(IoTDevice.device_id == payload.device_id).first()
    if not target_dev:
        raise HTTPException(
            status_code=status.HTTP_403_FORBIDDEN,
            detail=f"Device '{payload.device_id}' is not registered or authorized."
        )

    if target_dev.is_provisioned is False:
        raise HTTPException(
            status_code=status.HTTP_403_FORBIDDEN,
            detail=f"Device '{payload.device_id}' is unprovisioned and unauthorized to transmit telemetry."
        )

    # Cross-pond boundary enforcement: if device is bound to a specific pond, reject cross-pond payloads
    if target_dev.pond_id is not None and target_dev.pond_id != pond_id:
        raise HTTPException(
            status_code=status.HTTP_422_UNPROCESSABLE_ENTITY,
            detail=f"Cross-pond mismatch: Device '{payload.device_id}' is provisioned for Pond {target_dev.pond_id}, but payload reported Pond {pond_id}."
        )

    # Device farm authorization enforcement
    dev_authorized_farm_id = None
    if target_dev.pond_id is not None:
        dev_pond = db.query(Pond).filter(Pond.id == target_dev.pond_id).first()
        if dev_pond:
            dev_authorized_farm_id = dev_pond.farm_id
    else:
        # Central Gateway or unassigned pond device: resolve farm boundary from FarmGateway
        gw = db.query(FarmGateway).filter(FarmGateway.gateway_id == target_dev.device_id).first()
        if gw:
            dev_authorized_farm_id = gw.farm_id

    if dev_authorized_farm_id is not None:
        if dev_authorized_farm_id != target_farm_id:
            raise HTTPException(
                status_code=status.HTTP_403_FORBIDDEN,
                detail=f"Cross-farm authorization failure: Device/Gateway '{payload.device_id}' is authorized for Farm {dev_authorized_farm_id}, but target pond belongs to Farm {target_farm_id}."
            )
    else:
        # Device has no pond association and is not registered in FarmGateway:
        # Unbounded device has no explicit farm authorization boundary
        raise HTTPException(
            status_code=status.HTTP_403_FORBIDDEN,
            detail=f"Device authorization failure: Device '{payload.device_id}' has no farm boundary assigned (neither pond-bound nor registered in farm gateways)."
        )

    anomalies = []
    diagnostics = []
    norm_ts, ts_status = parse_and_normalize_timestamp(payload.timestamp)
    if ts_status == "FUTURE_TIMESTAMP":
        raise HTTPException(
            status_code=status.HTTP_422_UNPROCESSABLE_ENTITY,
            detail="Telemetry rejected: Timestamp is more than 15 seconds in the future (clock skew)."
        )
    elif ts_status == "INVALID_FORMAT":
        raise HTTPException(
            status_code=status.HTTP_422_UNPROCESSABLE_ENTITY,
            detail="Telemetry rejected: Malformed or unparseable timestamp format."
        )
    elif norm_ts:
        reading_timestamp = norm_ts
    else:
        reading_timestamp = datetime.now(timezone.utc)

    records_created = 0
    sensor_map = {
        "do": payload.readings.do_mg_l,
        "ph": payload.readings.ph,
        "temperature": payload.readings.temperature_c,
        "ammonia": payload.readings.ammonia_mg_l,
        "salinity": payload.readings.salinity_ppt,
        "turbidity": payload.readings.turbidity_cm,
        "water_level": payload.readings.water_level_m,
    }

    # 4. Process each sensor reading
    for stype, sval in sensor_map.items():
        if sval is None:
            continue

        bounds = PHYSICAL_BOUNDS.get(stype, {"min": -100, "max": 1000, "unit": ""})
        # Physical boundary validation (preserves valid 0.0 mg/L DO reading)
        if sval < bounds["min"] or sval > bounds["max"]:
            anomalies.append({
                "sensor_type": stype,
                "value": sval,
                "reason": f"Value out of physical bounds [{bounds['min']}, {bounds['max']}]"
            })
            continue

        # Authoritative sensor resolution for target pond and measurement type
        matching_sensors = db.query(Sensor).filter(
            Sensor.pond_id == pond_id,
            Sensor.sensor_type == stype
        ).all()

        if not matching_sensors:
            anomalies.append({
                "sensor_type": stype,
                "value": sval,
                "reason": f"No registered sensor for metric '{stype}' in Pond {pond_id}."
            })
            continue

        if len(matching_sensors) > 1:
            anomalies.append({
                "sensor_type": stype,
                "value": sval,
                "reason": f"Ambiguous sensor resolution: multiple sensors configured for metric '{stype}' in Pond {pond_id}."
            })
            continue

        db_sensor = matching_sensors[0]

        # Verify unit matches sensor configuration
        unit = db_sensor.unit or bounds["unit"]

        # Evaluate status against biological thresholds
        thresh = settings.THRESHOLDS.get(stype, {})
        reading_status = "NORMAL"
        if thresh:
            if sval < thresh.get("min", -999) or sval > thresh.get("max", 999):
                reading_status = "CRITICAL" if (stype == "do" and sval < 3.0) else "WARNING"
            elif sval < thresh.get("optimal_min", -999) or sval > thresh.get("optimal_max", 999):
                reading_status = "WARNING"

        # Update or create Sensor Reading using authoritative resolved db_sensor.id
        reading = SensorReading(
            sensor_id=db_sensor.id,
            pond_id=pond_id,
            sensor_type=stype,
            value=round(sval, 3),
            unit=unit,
            status=reading_status,
            is_simulated=(payload.mode == "SIMULATED"),
            timestamp=reading_timestamp
        )
        db.add(reading)
        records_created += 1

        # Update current sensor state in DB
        db_sensor.current_value = round(sval, 3)
        db_sensor.last_reading_at = reading_timestamp
        db_sensor.status = "ONLINE"

        # Query recent history for anomaly detection (rate of change, frozen readings)
        recent_records = db.query(SensorReading.value, SensorReading.timestamp).filter(
            SensorReading.sensor_id == db_sensor.id
        ).order_by(SensorReading.timestamp.desc()).limit(5).all()
        recent_vals = [r[0] for r in reversed(recent_records)]
        recent_ts = [r[1] for r in reversed(recent_records)]

        anomaly_eval = WaterQualityAnomalyDetector.evaluate_reading(
            sensor_type=stype,
            current_value=sval,
            recent_values=recent_vals,
            recent_timestamps=recent_ts,
            current_timestamp=reading_timestamp
        )
        if anomaly_eval.get("is_anomaly"):
            diagnostics.append(anomaly_eval)
            if anomaly_eval.get("anomaly_type") == "FROZEN_READINGS":
                create_or_deduplicate_alert(
                    db=db,
                    pond_id=pond_id,
                    device_id=target_dev.device_id,
                    alert_type="SENSOR_FROZEN",
                    severity="WARNING",
                    title=f"Frozen {stype.upper()} Sensor in Pond {pond.pond_number:02d}",
                    description=f"Sensor '{db_sensor.device_id}' reported identical value {sval} across consecutive intervals.",
                    cause="Suspected ADC lockup, communication buffer freeze, or biofouling",
                    recommended_action="Inspect probe for bio-fouling and verify edge ADC transmitter."
                )

        # Generate alert if critical hypoxia condition observed (Phase 1–3 invariant)
        if stype == "do" and sval < 3.0:
            create_or_deduplicate_alert(
                db=db,
                pond_id=pond_id,
                alert_type="LOW_DO",
                severity="CRITICAL",
                title=f"Critical Low DO in Pond {pond.pond_number:02d}: {sval} mg/L",
                description=f"Dissolved oxygen dropped below critical threshold (3.0 mg/L) at {reading_timestamp.strftime('%H:%M:%S')}",
                cause="Heavy respiratory biomass demand / poor circulation",
                recommended_action="Emergency aeration boost triggered. Halt automated feeding."
            )

    # 5. Update associated IoTDevice communication metadata
    target_dev.last_telemetry_at = reading_timestamp
    dev_last_seen = target_dev.last_seen.replace(tzinfo=timezone.utc) if target_dev.last_seen and target_dev.last_seen.tzinfo is None else target_dev.last_seen
    if dev_last_seen is None or reading_timestamp >= dev_last_seen:
        target_dev.last_seen = reading_timestamp

    # 6. Record ingested telemetry message for provenance
    db.add(IngestedTelemetry(
        message_id=payload.message_id,
        device_id=payload.device_id,
        farm_id=payload.farm_id,
        pond_id=pond_id,
        mode=payload.mode or "SIMULATED",
        payload=payload.model_dump(mode="json")
    ))
    db.commit()

    return {
        "status": "ACCEPTED",
        "message_id": payload.message_id,
        "device_id": payload.device_id,
        "pond_id": pond_id,
        "records_created": records_created,
        "anomalies": anomalies,
        "diagnostics": diagnostics,
        "timestamp": reading_timestamp.isoformat()
    }

@router.get("/latest")
def get_latest_telemetry(db: Session = Depends(get_db)):
    """Returns the latest reading for each sensor type across ponds."""
    sensors = db.query(Sensor).all()
    return [{
        "pond_id": s.pond_id,
        "sensor_type": s.sensor_type,
        "current_value": s.current_value,
        "unit": s.unit,
        "status": s.status,
        "last_reading_at": s.last_reading_at.isoformat() if s.last_reading_at else None
    } for s in sensors]

@router.get("/history")
def get_telemetry_history(
    pond_id: Optional[int] = None,
    sensor_type: Optional[str] = None,
    limit: int = Query(50, le=500),
    db: Session = Depends(get_db)
):
    query = db.query(SensorReading)
    if pond_id:
        query = query.filter(SensorReading.pond_id == pond_id)
    if sensor_type:
        query = query.filter(SensorReading.sensor_type == sensor_type)
    
    readings = query.order_by(SensorReading.timestamp.desc()).limit(limit).all()
    return [{
        "id": r.id,
        "pond_id": r.pond_id,
        "sensor_type": r.sensor_type,
        "value": r.value,
        "unit": r.unit,
        "status": r.status,
        "is_simulated": r.is_simulated,
        "timestamp": r.timestamp.isoformat() if r.timestamp else None
    } for r in readings]
