from datetime import datetime, timezone
from typing import Optional
from fastapi import APIRouter, Depends, HTTPException, Query, status
from sqlalchemy.orm import Session
from sqlalchemy import func
from ..database import get_db
from ..models import Farm, Pond, Feeder, Aerator, Alert, IoTDevice, MaintenanceRecord, User
from ..core.iot_simulator import iot_simulator
from ..core.security import get_current_user_optional, is_demo_identity

router = APIRouter(prefix="/farms", tags=["Farms"])

@router.get("/overview")
def get_farm_overview(
    farm_id: Optional[int] = Query(None, description="Optional target farm ID (admin only or matching user tenant)"),
    current_user: Optional[User] = Depends(get_current_user_optional),
    db: Session = Depends(get_db)
):
    # 1. Tenant Verification & Farm Resolution
    farm = None
    if current_user:
        if is_demo_identity(current_user):
            # Demo users cannot view commercial farm overviews, even if commercial Farm 999 exists
            if farm_id is not None and farm_id != 999:
                raise HTTPException(
                    status_code=status.HTTP_403_FORBIDDEN,
                    detail="Access denied: demo user is not authorized for commercial farms"
                )
            candidate_demo_farm = db.query(Farm).filter(Farm.id == 999).first()
            if candidate_demo_farm and "demo" in (candidate_demo_farm.name or "").lower():
                farm = candidate_demo_farm
            if not farm:
                # Return isolated simulated demo overview with zero commercial exposure
                return {
                    "farm_id": 999,
                    "farm_name": "AquaIntel Demo Sandbox Estate",
                    "location": "Simulated Demo Facility",
                    "total_area_ha": 5.0,
                    "total_ponds": 0,
                    "active_ponds": 0,
                    "healthy_ponds": 0,
                    "warning_ponds": 0,
                    "critical_ponds": 0,
                    "total_biomass_kg": 0.0,
                    "today_feed_kg": 0.0,
                    "energy_consumption_kwh": 0.0,
                    "energy_cost_inr": 0.0,
                    "active_alerts_count": 0,
                    "connected_devices": 0,
                    "disconnected_devices": 0,
                    "running_aerators": 0,
                    "total_aerators": 0,
                    "pending_maintenance": 0,
                    "devices_online_ratio": "0/0",
                    "data_provenance": "DEMO",
                    "is_simulated": True,
                    "timestamp": datetime.now(timezone.utc).isoformat(),
                    "connectivity": {
                        "internet": "ONLINE",
                        "lora_gateway": "ONLINE",
                        "sync_queue_records": 0,
                        "data_sync": "ACTIVE"
                    }
                }
        elif current_user.role == "ADMIN":
            if farm_id is not None:
                farm = db.query(Farm).filter(Farm.id == farm_id).first()
                if not farm:
                    raise HTTPException(
                        status_code=status.HTTP_404_NOT_FOUND,
                        detail=f"Farm {farm_id} not found"
                    )
            elif current_user.farm_id is not None:
                farm = db.query(Farm).filter(Farm.id == current_user.farm_id).first()
            if not farm:
                farm = db.query(Farm).first()
        else:
            # Authenticated commercial tenant (FARM_MANAGER, OPERATOR, VIEWER, etc.)
            if current_user.farm_id is None:
                raise HTTPException(
                    status_code=status.HTTP_403_FORBIDDEN,
                    detail="User account is not associated with any farm tenant"
                )
            if farm_id is not None and farm_id != current_user.farm_id:
                raise HTTPException(
                    status_code=status.HTTP_403_FORBIDDEN,
                    detail="Access denied: user is not authorized for requested farm"
                )
            farm = db.query(Farm).filter(Farm.id == current_user.farm_id).first()
            if not farm:
                raise HTTPException(
                    status_code=status.HTTP_404_NOT_FOUND,
                    detail=f"Farm {current_user.farm_id} not found"
                )
    else:
        # Unauthenticated request (e.g. baseline test client or local development)
        if farm_id is not None:
            farm = db.query(Farm).filter(Farm.id == farm_id).first()
            if not farm:
                raise HTTPException(
                    status_code=status.HTTP_404_NOT_FOUND,
                    detail=f"Farm {farm_id} not found"
                )
        else:
            farm = db.query(Farm).first()

    # 2. Scope ponds strictly to resolved farm
    if farm:
        ponds = db.query(Pond).filter(
            (Pond.is_archived == False) | (Pond.is_archived == None),
            Pond.farm_id == farm.id
        ).all()
    else:
        ponds = []

    pond_ids = [p.id for p in ponds]
    total_ponds = len(ponds)

    # 3. Calculate statuses using simulator if active
    healthy_count = 0
    warning_count = 0
    critical_count = 0
    total_biomass = 0.0

    for p in ponds:
        total_biomass += p.estimated_biomass_kg or 0.0
        sim_readings = iot_simulator.generate_current_pond_readings(p.id)
        stat = sim_readings["status"]
        if stat == "RED":
            critical_count += 1
        elif stat == "YELLOW":
            warning_count += 1
        else:
            healthy_count += 1

    # 4. Scope all child entities strictly to resolved pond_ids
    if not pond_ids:
        today_feed_kg = 0.0
        total_kwh = 0.0
        energy_cost_inr = 0.0
        running_aerators = 0
        total_aerators_count = 0
        active_alerts = 0
        pending_maintenance = 0
        total_devices = 0
        online_devices = 0
        disconnected_devices = 0
    else:
        # Today's feed dispensed for this farm's ponds
        feeders = db.query(Feeder).filter(Feeder.pond_id.in_(pond_ids)).all()
        today_feed_kg = sum(f.dispensed_today_kg or 0.0 for f in feeders)

        # Aerator energy & faults for this farm's ponds
        aerators = db.query(Aerator).filter(Aerator.pond_id.in_(pond_ids)).all()
        total_kwh = sum(a.total_kwh_today or 0.0 for a in aerators)
        energy_cost_inr = round(total_kwh * 7.50, 2)
        running_aerators = sum(1 for a in aerators if a.status == "RUNNING")
        total_aerators_count = len(aerators)

        # Active alerts for this farm's ponds
        active_alerts = db.query(Alert).filter(
            Alert.pond_id.in_(pond_ids),
            Alert.status == "ACTIVE"
        ).count()

        # Pending maintenance for this farm's ponds
        pending_maintenance = db.query(MaintenanceRecord).filter(
            MaintenanceRecord.pond_id.in_(pond_ids),
            MaintenanceRecord.status.in_(["PENDING", "IN_PROGRESS"])
        ).count()

        # Devices online for this farm's ponds
        devices = db.query(IoTDevice).filter(IoTDevice.pond_id.in_(pond_ids)).all()
        total_devices = len(devices)
        online_devices = sum(1 for d in devices if d.status == "ONLINE") if not iot_simulator.is_offline else 0
        disconnected_devices = total_devices - online_devices

    return {
        "farm_id": farm.id if farm else 1,
        "farm_name": farm.name if farm else "AquaIntel Commercial Estate",
        "location": farm.location if farm else "Configured Farm Site",
        "total_area_ha": farm.total_area_ha if farm else 10.0,
        "total_ponds": total_ponds,
        "active_ponds": total_ponds,
        "healthy_ponds": healthy_count,
        "warning_ponds": warning_count,
        "critical_ponds": critical_count,
        "total_biomass_kg": round(total_biomass, 1),
        "today_feed_kg": round(today_feed_kg, 1),
        "energy_consumption_kwh": round(total_kwh, 1),
        "energy_cost_inr": energy_cost_inr,
        "active_alerts_count": active_alerts,
        "connected_devices": online_devices,
        "disconnected_devices": disconnected_devices,
        "running_aerators": running_aerators,
        "total_aerators": total_aerators_count,
        "pending_maintenance": pending_maintenance,
        "devices_online_ratio": f"{online_devices}/{total_devices}",
        "data_provenance": "DEMO" if (iot_simulator and getattr(farm, 'id', None) == 999) else "LIVE",
        "is_simulated": True if getattr(farm, 'id', None) == 999 else False,
        "timestamp": datetime.now(timezone.utc).isoformat(),
        "connectivity": {
            "internet": "OFFLINE" if iot_simulator.is_offline else "ONLINE",
            "lora_gateway": "STANDBY_OFFLINE" if iot_simulator.gateway_offline else "ONLINE",
            "sync_queue_records": iot_simulator.offline_queue_count,
            "data_sync": "QUEUED" if iot_simulator.is_offline else "ACTIVE"
        }
    }
