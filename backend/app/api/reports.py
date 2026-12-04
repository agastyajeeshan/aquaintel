from datetime import datetime, timezone
from fastapi import APIRouter, Depends, Response, Query
from sqlalchemy.orm import Session
from ..database import get_db
from ..models import Pond, Sensor, Feeder, Aerator, Alert, FeedingLog, DiseasePrediction
import io
import csv

router = APIRouter(prefix="/reports", tags=["Reports"])

REPORT_TITLES = {
    "daily": "AquaIntel Daily Operational & Water Quality Summary",
    "water": "Water Quality Telemetry & Sensor Compliance Log",
    "feed": "Smart Feeding Quota & FCR Efficiency Audit",
    "disease": "Disease Risk Biosecurity & Veterinary Audit Log",
    "energy": "Aeration Runtime & Energy Consumption Audit",
    "harvest": "Crop Biomass, Survival & Harvest Projection Report",
}

@router.get("/daily")
def generate_daily_report(
    report_type: str = Query("daily", pattern="^(daily|water|feed|disease|energy|harvest)$"),
    pond_id: int | None = Query(None, ge=1),
    db: Session = Depends(get_db)
):
    ponds_q = db.query(Pond).filter((Pond.is_archived == False) | (Pond.is_archived == None)).order_by(Pond.pond_number.asc())
    if pond_id is not None:
        ponds_q = ponds_q.filter(Pond.id == pond_id)
    ponds = ponds_q.all()
    pond_ids = [p.id for p in ponds]

    feeders = db.query(Feeder).filter(Feeder.pond_id.in_(pond_ids)).all() if pond_ids else []
    aerators = db.query(Aerator).filter(Aerator.pond_id.in_(pond_ids)).all() if pond_ids else []
    sensors = db.query(Sensor).filter(Sensor.pond_id.in_(pond_ids)).all() if pond_ids else []
    alerts = db.query(Alert).filter(Alert.status == "ACTIVE").all()
    if pond_id is not None:
        alerts = [a for a in alerts if a.pond_id == pond_id or a.pond_id is None]
    feeding_logs = db.query(FeedingLog).filter(FeedingLog.pond_id.in_(pond_ids)).order_by(FeedingLog.timestamp.desc()).limit(25).all() if pond_ids else []
    disease_preds = db.query(DiseasePrediction).filter(DiseasePrediction.pond_id.in_(pond_ids)).order_by(DiseasePrediction.timestamp.desc()).limit(30).all() if pond_ids else []

    sensor_by_pond = {}
    for s in sensors:
        sensor_by_pond.setdefault(s.pond_id, {})[s.sensor_type] = s.current_value

    feeder_by_pond = {f.pond_id: f for f in feeders}
    aerator_kwh_by_pond = {}
    aerator_running_by_pond = {}
    for a in aerators:
        aerator_kwh_by_pond[a.pond_id] = aerator_kwh_by_pond.get(a.pond_id, 0.0) + (a.total_kwh_today or 0.0)
        if a.status == "RUNNING":
            aerator_running_by_pond[a.pond_id] = aerator_running_by_pond.get(a.pond_id, 0) + 1

    now = datetime.now(timezone.utc)
    total_biomass = round(sum(p.estimated_biomass_kg or 0 for p in ponds), 1)
    total_area_ha = round(sum(p.area_ha or 1.0 for p in ponds), 2)
    total_feed = round(sum(f.dispensed_today_kg or 0 for f in feeders), 1)
    total_kwh = round(sum(a.total_kwh_today or 0 for a in aerators), 1)
    avg_fcr = round(sum(p.target_fcr or 1.24 for p in ponds) / len(ponds), 2) if ponds else None

    return {
        "report_id": f"REP-{report_type.upper()}-{now.strftime('%Y%m%d')}",
        "report_type": report_type,
        "title": REPORT_TITLES.get(report_type, REPORT_TITLES["daily"]),
        "farm_name": "AquaIntel Commercial Delta Estate (10 Hectares)",
        "generated_at": now.strftime("%Y-%m-%d %H:%M:%S UTC"),
        "data_provenance": "ISOLATED_DEMO_DATABASE",
        "executive_summary": {
            "total_ponds": len(ponds),
            "healthy_count": sum(1 for p in ponds if p.status == "GREEN"),
            "warning_count": sum(1 for p in ponds if p.status == "YELLOW"),
            "critical_count": sum(1 for p in ponds if p.status == "RED"),
            "total_biomass_kg": total_biomass,
            "avg_biomass_per_ha_kg": round(total_biomass / total_area_ha, 1) if total_area_ha > 0 else 0.0,
            "average_fcr": avg_fcr,
            "feed_dispensed_today_kg": total_feed,
            "energy_consumed_kwh": total_kwh,
            "estimated_daily_energy_cost_inr": round(total_kwh * 7.50, 2),
            "unresolved_alerts_count": len(alerts),
        },
        "pond_status_table": [{
            "pond_id": p.id,
            "pond_number": p.pond_number,
            "doc": p.current_age_days,
            "biomass_kg": p.estimated_biomass_kg,
            "survival_pct": p.survival_rate_pct,
            "target_fcr": p.target_fcr,
            "status": p.status,
            "do_mg_l": sensor_by_pond.get(p.id, {}).get("do"),
            "temp_c": sensor_by_pond.get(p.id, {}).get("temperature"),
            "ph": sensor_by_pond.get(p.id, {}).get("ph"),
            "ammonia_mg_l": sensor_by_pond.get(p.id, {}).get("ammonia"),
            "salinity_ppt": sensor_by_pond.get(p.id, {}).get("salinity"),
            "feed_dispensed_kg": feeder_by_pond[p.id].dispensed_today_kg if p.id in feeder_by_pond else 0.0,
            "feed_quota_kg": feeder_by_pond[p.id].daily_quota_kg if p.id in feeder_by_pond else 0.0,
            "energy_kwh": round(aerator_kwh_by_pond.get(p.id, 0.0), 1),
            "active_aerators": aerator_running_by_pond.get(p.id, 0),
        } for p in ponds],
        "feeding_logs": [{
            "pond_id": fl.pond_id,
            "amount_kg": fl.amount_kg,
            "planned_amount_kg": fl.planned_amount_kg,
            "status": fl.status,
            "reason": fl.reduction_reason,
            "timestamp": fl.timestamp.isoformat() if fl.timestamp else None,
        } for fl in feeding_logs],
        "disease_predictions": [{
            "pond_id": dp.pond_id,
            "disease_name": dp.disease_name,
            "risk_score": dp.risk_score,
            "risk_level": dp.risk_level,
            "is_demo": dp.is_demo,
            "explanation": dp.explanation,
        } for dp in disease_preds],
        "active_alerts": [{
            "pond_id": a.pond_id,
            "severity": a.severity,
            "title": a.title,
            "recommended_action": a.recommended_action,
        } for a in alerts],
    }

@router.get("/export-csv")
def export_csv_data(
    report_type: str = Query("daily", pattern="^(daily|water|feed|disease|energy|harvest)$"),
    pond_id: int | None = Query(None, ge=1),
    db: Session = Depends(get_db)
):
    ponds_q = db.query(Pond).filter((Pond.is_archived == False) | (Pond.is_archived == None)).order_by(Pond.pond_number.asc())
    if pond_id is not None:
        ponds_q = ponds_q.filter(Pond.id == pond_id)
    ponds = ponds_q.all()
    sensors = db.query(Sensor).all()
    sensor_by_pond = {}
    for s in sensors:
        sensor_by_pond.setdefault(s.pond_id, {})[s.sensor_type] = s.current_value
    feeders = {f.pond_id: f for f in db.query(Feeder).all()}
    aerators = db.query(Aerator).all()
    kwh_by_pond = {}
    for a in aerators:
        kwh_by_pond[a.pond_id] = kwh_by_pond.get(a.pond_id, 0.0) + (a.total_kwh_today or 0.0)

    output = io.StringIO()
    writer = csv.writer(output)
    writer.writerow([
        "Report Type", "Pond Number", "Name", "Area (Ha)", "Species", "DOC",
        "Biomass (kg)", "Survival (%)", "Target FCR", "DO (mg/L)", "Temp (C)",
        "pH", "TAN (mg/L)", "Feed Today (kg)", "Energy Today (kWh)", "Status"
    ])
    for p in ponds:
        sm = sensor_by_pond.get(p.id, {})
        f = feeders.get(p.id)
        writer.writerow([
            report_type,
            p.pond_number,
            p.name,
            p.area_ha,
            p.shrimp_species,
            p.current_age_days,
            p.estimated_biomass_kg,
            p.survival_rate_pct,
            p.target_fcr,
            sm.get("do", ""),
            sm.get("temperature", ""),
            sm.get("ph", ""),
            sm.get("ammonia", ""),
            f.dispensed_today_kg if f else 0.0,
            round(kwh_by_pond.get(p.id, 0.0), 1),
            p.status
        ])

    csv_content = output.getvalue()
    return Response(
        content=csv_content,
        media_type="text/csv",
        headers={"Content-Disposition": f"attachment; filename=aquaintel_{report_type}_report_{datetime.now(timezone.utc).strftime('%Y%m%d')}.csv"}
    )
