from datetime import datetime, timedelta, timezone
from typing import Optional
from fastapi import APIRouter, Depends, HTTPException, Query, status
from sqlalchemy.orm import Session
from ..database import get_db
from ..models import Pond, Sensor, SensorReading, Feeder, FeedingLog, Aerator, AerationEvent, Alert, DiseasePrediction, AuditLog, Farm, User
from ..schemas import PondCreateRequest, PondUpdateRequest
from ..core.iot_simulator import iot_simulator
from ..core.predictive_models import PondPredictiveEngine
from ..core.security import get_current_user, get_current_user_optional, require_roles

router = APIRouter(prefix="/ponds", tags=["Ponds"])

@router.get("")
def get_all_ponds(
    include_archived: bool = Query(False),
    current_user: Optional[User] = Depends(get_current_user_optional),
    db: Session = Depends(get_db)
):
    query = db.query(Pond)
    if not include_archived:
        query = query.filter((Pond.is_archived == False) | (Pond.is_archived == None))

    # Cross-farm filtering for authenticated non-admin users
    if current_user and current_user.role != "ADMIN" and current_user.farm_id is not None:
        query = query.filter(Pond.farm_id == current_user.farm_id)

    ponds = query.order_by(Pond.pond_number).all()
    result = []
    
    for p in ponds:
        sim_data = iot_simulator.generate_current_pond_readings(p.id)
        
        # Check active aerators
        active_aerators = db.query(Aerator).filter(
            Aerator.pond_id == p.id,
            Aerator.status == "RUNNING"
        ).count()
        total_aerators = db.query(Aerator).filter(Aerator.pond_id == p.id).count() or 4
        
        # Feeder
        feeder = db.query(Feeder).filter(Feeder.pond_id == p.id).first()
        feeder_status = feeder.status if feeder else "STANDBY"
        
        # Max disease risk
        predictions = db.query(DiseasePrediction).filter(DiseasePrediction.pond_id == p.id).all()
        if not predictions:
            max_disease_risk = "UNKNOWN"
            max_score = 0
        else:
            assessed_preds = [pred for pred in predictions if pred.risk_level != "UNKNOWN"]
            if not assessed_preds:
                max_disease_risk = "UNKNOWN"
                max_score = 0
            else:
                max_score = 0
                max_disease_risk = "LOW"
                for pred in assessed_preds:
                    if pred.risk_score > max_score:
                        max_score = pred.risk_score
                        max_disease_risk = pred.risk_level

        # If simulated event is active, update status
        effective_status = sim_data["status"]
        provenance = "DEMO" if sim_data.get("data_provenance") == "SYNTHETIC_SIMULATED" else "LIVE"
        is_stale = bool(sim_data.get("is_stale", False))
        reading_ts = sim_data.get("timestamp")

        result.append({
            "id": p.id,
            "pond_number": p.pond_number,
            "name": p.name,
            "area_ha": p.area_ha,
            "water_volume_m3": p.water_volume_m3,
            "shrimp_species": p.shrimp_species,
            "current_age_days": p.current_age_days,
            "stocking_date": p.stocking_date.isoformat() if p.stocking_date else None,
            "estimated_biomass_kg": p.estimated_biomass_kg,
            "survival_rate_pct": p.survival_rate_pct,
            "target_fcr": p.target_fcr,
            "status": effective_status,
            "active_event": sim_data.get("active_event"),
            "provenance": "STALE" if is_stale else provenance,
            "water_quality": {
                "do": sim_data["metrics"]["do"]["value"],
                "ph": sim_data["metrics"]["ph"]["value"],
                "temperature": sim_data["metrics"]["temperature"]["value"],
                "ammonia": sim_data["metrics"]["ammonia"]["value"],
                "salinity": sim_data["metrics"]["salinity"]["value"],
                "turbidity": sim_data["metrics"]["turbidity"]["value"],
                "water_depth_m": sim_data["metrics"].get("water_level", {}).get("value"),
                "stale": is_stale,
                "last_updated": reading_ts,
                "provenance": "STALE" if is_stale else provenance,
            },
            "aerator_summary": {
                "active_count": active_aerators,
                "total_count": total_aerators,
                "status": "RUNNING" if active_aerators > 0 else "STANDBY"
            },
            "feeding_summary": {
                "status": feeder_status,
                "dispensed_today_kg": feeder.dispensed_today_kg if feeder else 30.0,
                "daily_quota_kg": feeder.daily_quota_kg if feeder else 45.0,
                "next_feeding_time": feeder.next_feeding_time if feeder else "17:00 IST"
            },
            "disease_risk": max_disease_risk,
            "disease_risk_score": max_score
        })
        
    return result

@router.get("/{pond_id}")
def get_pond_detail(
    pond_id: int,
    time_range: str = Query("24h", pattern="^(6h|24h|7d|30d)$"),
    current_user: Optional[User] = Depends(get_current_user_optional),
    db: Session = Depends(get_db)
):
    pond = db.query(Pond).filter(Pond.id == pond_id).first()
    if not pond:
        raise HTTPException(status_code=404, detail="Pond not found")

    # Cross-farm authorization check
    if current_user and current_user.role != "ADMIN" and current_user.farm_id is not None:
        if pond.farm_id != current_user.farm_id:
            raise HTTPException(status_code=403, detail="Cross-farm access forbidden: pond belongs to another farm")

    sim_data = iot_simulator.generate_current_pond_readings(pond.id)

    # Calculate date range
    now = datetime.now(timezone.utc)
    hours_map = {"6h": 6, "24h": 24, "7d": 168, "30d": 720}
    hours_back = hours_map.get(time_range, 24)
    start_time = now - timedelta(hours=hours_back)

    # Fetch readings
    readings = db.query(SensorReading).filter(
        SensorReading.pond_id == pond_id,
        SensorReading.timestamp >= start_time
    ).order_by(SensorReading.timestamp.asc()).all()

    # Organize chart data grouped by timestamp or interval
    # Create unified timeseries records for Recharts
    # Group readings by timestamp (hour string)
    timeline_dict = {}
    for r in readings:
        t_key = r.timestamp.strftime("%Y-%m-%d %H:%M")
        if t_key not in timeline_dict:
            timeline_dict[t_key] = {"timestamp": t_key}
        timeline_dict[t_key][r.sensor_type] = r.value

    chart_series = list(timeline_dict.values())
    # If 7d or 30d has sparse data, add synthetic trend points
    if len(chart_series) < 10:
        step_hours = 6 if time_range == "7d" else 24
        steps = hours_back // step_hours
        synth_series = []
        for s in range(steps, 0, -1):
            t_synth = now - timedelta(hours=s * step_hours)
            synth_series.append({
                "timestamp": t_synth.strftime("%b %d %H:%M"),
                "do": round(6.0 + 0.8 * (s % 3 - 1), 2),
                "ph": round(8.0 + 0.15 * (s % 2 - 0.5), 2),
                "temperature": round(29.0 + 1.2 * (s % 4 - 1.5), 1),
                "salinity": round(21.0 + 0.3 * (s % 2), 1),
                "ammonia": round(0.02 + 0.01 * (s % 3), 3),
                "turbidity": round(33.0 + 1.5 * (s % 3), 1),
            })
        chart_series = synth_series

    # Aerators for this pond
    aerators = db.query(Aerator).filter(Aerator.pond_id == pond_id).all()
    aerators_data = [{
        "id": a.id,
        "code": a.aerator_code,
        "name": a.name,
        "type": a.aerator_type,
        "power_rating_kw": a.power_rating_kw,
        "status": a.status,
        "mode": a.mode,
        "runtime_hours_today": a.runtime_hours_today,
        "total_kwh_today": a.total_kwh_today
    } for a in aerators]

    # Feeder for this pond
    feeder = db.query(Feeder).filter(Feeder.pond_id == pond_id).first()
    feeder_data = {
        "id": feeder.id if feeder else 1,
        "code": feeder.feeder_code if feeder else f"FEEDER-P{pond.pond_number:02d}",
        "name": feeder.name if feeder else "Smart Feeder",
        "status": feeder.status if feeder else "STANDBY",
        "hopper_capacity_kg": feeder.hopper_capacity_kg if feeder else 120.0,
        "current_feed_level_kg": feeder.current_feed_level_kg if feeder else 75.0,
        "feed_type": feeder.feed_type if feeder else "Grower Pellet",
        "daily_quota_kg": feeder.daily_quota_kg if feeder else 45.0,
        "dispensed_today_kg": feeder.dispensed_today_kg if feeder else 28.5,
        "next_feeding_time": feeder.next_feeding_time if feeder else "17:00 IST"
    } if feeder else None

    # Disease predictions for this pond
    predictions = db.query(DiseasePrediction).filter(DiseasePrediction.pond_id == pond_id).all()
    disease_data = [{
        "disease_name": p.disease_name,
        "risk_score": p.risk_score,
        "risk_level": p.risk_level,
        "contributors": p.contributors,
        "explanation": p.explanation,
        "recommendations": p.recommendations
    } for p in predictions]

    # Alerts for this pond
    alerts = db.query(Alert).filter(Alert.pond_id == pond_id).order_by(Alert.created_at.desc()).limit(5).all()
    alerts_data = [{
        "id": al.id,
        "severity": al.severity,
        "title": al.title,
        "description": al.description,
        "cause": al.cause,
        "recommended_action": al.recommended_action,
        "status": al.status,
        "created_at": al.created_at.isoformat()
    } for al in alerts]

    # Sensors for this pond
    sensors_rows = db.query(Sensor).filter(Sensor.pond_id == pond_id).all()
    is_stale = bool(sim_data.get("is_stale", False))
    provenance = "STALE" if is_stale else ("DEMO" if sim_data.get("data_provenance") == "SYNTHETIC_SIMULATED" else "LIVE")
    sensor_offline = sim_data.get("sensor_health") == "OFFLINE"
    sensors_data = [{
        "id": s.id,
        "device_id": s.device_id,
        "sensor_type": s.sensor_type,
        "model": s.model,
        "unit": s.unit,
        "current_value": sim_data["metrics"].get(s.sensor_type, {}).get("value", s.current_value),
        "min_safe": s.min_safe,
        "max_safe": s.max_safe,
        "optimal_min": s.optimal_min,
        "optimal_max": s.optimal_max,
        "status": "OFFLINE" if sensor_offline else ("STALE" if is_stale else sim_data["metrics"].get(s.sensor_type, {}).get("status", s.status)),
        "last_reading_at": sim_data.get("timestamp") or (s.last_reading_at.isoformat() if s.last_reading_at else None),
        "is_stale": is_stale,
        "provenance": provenance
    } for s in sensors_rows]

    # Feeding history & Aeration events for this pond
    feeding_logs = db.query(FeedingLog).filter(FeedingLog.pond_id == pond_id).order_by(FeedingLog.timestamp.desc()).limit(10).all()
    feeding_history = [{
        "id": fl.id,
        "amount_kg": fl.amount_kg,
        "planned_amount_kg": fl.planned_amount_kg,
        "reduction_reason": fl.reduction_reason,
        "do_at_feeding": fl.do_at_feeding,
        "temp_at_feeding": fl.temp_at_feeding,
        "status": fl.status,
        "timestamp": fl.timestamp.isoformat() if fl.timestamp else None
    } for fl in feeding_logs]

    aeration_logs = db.query(AerationEvent).filter(AerationEvent.pond_id == pond_id).order_by(AerationEvent.timestamp.desc()).limit(10).all()
    aeration_events = [{
        "id": ae.id,
        "aerator_id": ae.aerator_id,
        "action": ae.action,
        "trigger_reason": ae.trigger_reason,
        "trigger_do_level": ae.trigger_do_level,
        "timestamp": ae.timestamp.isoformat() if ae.timestamp else None
    } for ae in aeration_logs]

    # Backend-calculated NH3 (Emerson et al. 1975 & Bower & Bidwell 1978 formulation)
    m = sim_data["metrics"]
    est_nh3 = PondPredictiveEngine.calculate_unionized_nh3(
        tan_mg_l=m["ammonia"]["value"],
        ph=m["ph"]["value"],
        temp_c=m["temperature"]["value"],
        salinity_ppt=m["salinity"]["value"]
    )
    enriched_metrics = dict(m)
    enriched_metrics["estimated_nh3"] = {
        "value": est_nh3,
        "unit": "mg/L NH3-N",
        "status": (
            "CRITICAL" if est_nh3 is not None and est_nh3 > 0.05
            else ("WARNING" if est_nh3 is not None and est_nh3 > 0.025
            else ("NORMAL" if est_nh3 is not None else "UNAVAILABLE"))
        ),
        "calculated": True
    }

    return {
        "overview": {
            "id": pond.id,
            "pond_number": pond.pond_number,
            "name": pond.name,
            "area_ha": pond.area_ha,
            "water_volume_m3": pond.water_volume_m3,
            "shrimp_species": pond.shrimp_species,
            "stocking_date": pond.stocking_date.isoformat(),
            "current_age_days": pond.current_age_days,
            "estimated_biomass_kg": pond.estimated_biomass_kg,
            "survival_rate_pct": pond.survival_rate_pct,
            "target_fcr": pond.target_fcr,
            "status": sim_data["status"],
            "active_event": sim_data.get("active_event"),
            "provenance": provenance,
            "is_stale": is_stale,
            "last_updated": sim_data.get("timestamp")
        },
        "live_metrics": enriched_metrics,
        "sensors": sensors_data,
        "chart_series": chart_series,
        "time_range": time_range,
        "aerators": aerators_data,
        "feeder": feeder_data,
        "feeding_history": feeding_history,
        "aeration_events": aeration_events,
        "disease_predictions": disease_data,
        "alerts": alerts_data
    }

@router.post("", status_code=201)
def create_pond(
    req: PondCreateRequest,
    current_user: User = Depends(get_current_user),
    db: Session = Depends(get_db)
):
    if current_user.role not in ["ADMIN", "FARM_MANAGER"]:
        raise HTTPException(status_code=403, detail="Only administrators and farm managers can create ponds")

    existing = db.query(Pond).filter(Pond.pond_number == req.pond_number).first()
    if existing:
        raise HTTPException(status_code=400, detail=f"Pond with number {req.pond_number} already exists")

    farm = db.query(Farm).first()
    farm_id = current_user.farm_id or (farm.id if farm else 1)

    new_pond = Pond(
        farm_id=farm_id,
        pond_number=req.pond_number,
        name=req.name,
        area_ha=req.area_ha or 1.0,
        water_volume_m3=req.water_volume_m3 or 12000.0,
        shrimp_species=req.shrimp_species or "Litopenaeus vannamei",
        current_age_days=req.current_age_days or 1,
        post_larvae_count=req.post_larvae_count or 450000,
        estimated_biomass_kg=req.estimated_biomass_kg or 100.0,
        target_fcr=req.target_fcr or 1.25,
        status="GREEN",
        notes=req.notes,
        is_archived=False
    )
    db.add(new_pond)
    db.commit()
    db.refresh(new_pond)

    # Automatically provision standard sensor package
    sensor_types = [
        ("do", "Optical DO Probe", "mg/L", 4.0, 8.5, 5.0, 7.5, 6.5),
        ("ph", "Industrial Glass pH Sensor", "pH", 7.5, 8.5, 7.8, 8.3, 8.0),
        ("temperature", "PT100 RTD Submersible", "°C", 26.0, 33.0, 28.0, 31.0, 29.0),
        ("salinity", "Toroidal Inductive Conductivity", "ppt", 10.0, 30.0, 16.0, 24.0, 20.0),
        ("ammonia", "Ion Selective Electrode", "mg/L", 0.0, 0.1, 0.0, 0.05, 0.02),
        ("turbidity", "Infrared Scatter Turbidity", "cm", 25.0, 45.0, 30.0, 40.0, 35.0),
        ("water_level", "Ultrasonic Distance Sensor", "m", 1.0, 1.6, 1.2, 1.4, 1.3),
    ]
    for stype, model, unit, smin, smax, omin, omax, init_val in sensor_types:
        db.add(Sensor(
            pond_id=new_pond.id,
            sensor_type=stype,
            device_id=f"SENS-P{new_pond.pond_number:02d}-{stype.upper()}",
            model=model,
            unit=unit,
            min_safe=smin,
            max_safe=smax,
            optimal_min=omin,
            optimal_max=omax,
            current_value=init_val,
            status="ONLINE"
        ))

    # Add default aerator and feeder (skip if feeder_code already provisioned)
    feeder_code = f"FEEDER-P{new_pond.pond_number:02d}"
    if not db.query(Feeder).filter(Feeder.feeder_code == feeder_code).first():
        biomass = float(new_pond.estimated_biomass_kg or 1250.0)
        quota_calc = round(biomass * 0.035, 1)
        db.add(Feeder(
            pond_id=new_pond.id,
            feeder_code=feeder_code,
            name=f"Solar Smart Feeder P{new_pond.pond_number:02d}",
            hopper_capacity_kg=120.0,
            current_feed_level_kg=max(40.0, round(95.0 - (new_pond.pond_number * 2.5), 1)),
            feed_type="High-Pro Grower 38% Pellet (1.8mm)",
            feeding_mode="SMART_AUTO",
            daily_quota_kg=quota_calc,
            dispensed_today_kg=round(quota_calc * 0.45, 1),
            next_feeding_time="17:00 IST",
            is_active=True
        ))
    db.add(Aerator(
        pond_id=new_pond.id,
        aerator_code=f"AER-P{new_pond.pond_number:02d}-A",
        name=f"Paddlewheel Aerator P{new_pond.pond_number:02d}",
        power_rating_kw=1.5
    ))

    # Record Audit Log
    db.add(AuditLog(
        user_id=current_user.id,
        username=current_user.username,
        action="POND_CREATED",
        resource_type="POND",
        resource_id=str(new_pond.id),
        details={"pond_number": new_pond.pond_number, "name": new_pond.name}
    ))
    db.commit()

    return {
        "status": "SUCCESS",
        "message": f"Pond '{new_pond.name}' created with standard sensors and actuators",
        "pond_id": new_pond.id
    }

@router.patch("/{pond_id}")
def update_pond(
    pond_id: int,
    req: PondUpdateRequest,
    current_user: User = Depends(get_current_user),
    db: Session = Depends(get_db)
):
    if current_user.role not in ["ADMIN", "FARM_MANAGER"]:
        raise HTTPException(status_code=403, detail="Only administrators and farm managers can modify ponds")

    pond = db.query(Pond).filter(Pond.id == pond_id).first()
    if not pond:
        raise HTTPException(status_code=404, detail="Pond not found")

    # Cross-farm authorization check
    if current_user.role != "ADMIN" and current_user.farm_id is not None and pond.farm_id != current_user.farm_id:
        raise HTTPException(status_code=403, detail="Cross-farm modification forbidden: pond belongs to another farm")

    updated_fields = {}
    for field, val in req.model_dump(exclude_unset=True).items():
        setattr(pond, field, val)
        updated_fields[field] = val

    db.add(AuditLog(
        user_id=current_user.id,
        username=current_user.username,
        action="POND_UPDATED",
        resource_type="POND",
        resource_id=str(pond.id),
        details=updated_fields
    ))
    db.commit()

    return {
        "status": "SUCCESS",
        "message": f"Pond {pond_id} updated",
        "updated_fields": updated_fields
    }

@router.delete("/{pond_id}")
def archive_pond(
    pond_id: int,
    current_user: User = Depends(get_current_user),
    db: Session = Depends(get_db)
):
    if current_user.role not in ["ADMIN", "FARM_MANAGER"]:
        raise HTTPException(status_code=403, detail="Only administrators and farm managers can archive ponds")

    pond = db.query(Pond).filter(Pond.id == pond_id).first()
    if not pond:
        raise HTTPException(status_code=404, detail="Pond not found")

    # Cross-farm authorization check
    if current_user.role != "ADMIN" and current_user.farm_id is not None and pond.farm_id != current_user.farm_id:
        raise HTTPException(status_code=403, detail="Cross-farm archival forbidden: pond belongs to another farm")

    pond.is_archived = True
    db.add(AuditLog(
        user_id=current_user.id,
        username=current_user.username,
        action="POND_ARCHIVED",
        resource_type="POND",
        resource_id=str(pond.id),
        details={"pond_number": pond.pond_number, "name": pond.name}
    ))
    db.commit()

    return {
        "status": "SUCCESS",
        "message": f"Pond {pond_id} archived successfully"
    }

