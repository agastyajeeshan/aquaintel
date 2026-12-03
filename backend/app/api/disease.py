from datetime import datetime, timezone
from pathlib import Path
import sys
from typing import Optional, List
from fastapi import APIRouter, Depends, Query, HTTPException, UploadFile, File, Form
from pydantic import BaseModel, Field
from sqlalchemy.orm import Session
from ..database import get_db
from ..models import Pond, AuditLog, User
from ..core.disease_engine import disease_risk_engine
from ..core.iot_simulator import iot_simulator
from ..core.security import (
    get_current_user,
    get_current_active_user,
    resolve_and_verify_farm,
)
from ..core.water_chemistry import calculate_ammonia_speciation
from ..core.disease_telemetry import (
    extract_pond_real_telemetry,
    DIAGNOSTIC_DISCLAIMER,
)

REPO_ROOT = Path(__file__).resolve().parent.parent.parent.parent
if str(REPO_ROOT) not in sys.path:
    sys.path.insert(0, str(REPO_ROOT))

from ai.inference.disease_classifier import DiseaseRiskInferenceEngine
from ai.vision.inference_service import (
    MAX_UPLOAD_IMAGE_BYTES,
    VisionDiseaseInferenceService,
    build_combined_disease_intelligence_advisory,
)

router = APIRouter(prefix="/disease", tags=["Disease Intelligence"])

class HealthObservationRequest(BaseModel):
    pond_id: int = Field(..., ge=1)
    symptoms: List[str] = Field(default_factory=list)
    mortality_observed: int = Field(0, ge=0)
    feeding_response: str = Field("NORMAL")  # NORMAL, REDUCED, ABNORMAL
    observation_type: str = Field("FARMER_OBSERVED")  # FARMER_OBSERVED, SPECIALIST_ESCALATION, LAB_CONFIRMED
    notes: Optional[str] = None

@router.get("/risks")
def get_all_disease_risks(
    pond_id: Optional[int] = None,
    allow_simulation: bool = False,
    db: Session = Depends(get_db)
):
    """
    Evaluates multi-pathogen epidemiological risk from genuine persisted sensor telemetry.
    Distinguishes environmental vulnerability from confirmed disease and flags insufficient/stale data.
    Explicit simulation mode is strictly gated behind allow_simulation=True for testing/demos.
    """
    query = db.query(Pond)
    if pond_id:
        query = query.filter(Pond.id == pond_id)
    ponds = query.order_by(Pond.pond_number).all()

    result = []
    diseases = ["WSSV", "Vibriosis", "EMS_AHPND"]

    for p in ponds:
        if allow_simulation:
            # Explicit simulation mode for demo/testing
            sim_data = iot_simulator.generate_current_pond_readings(p.id)
            metrics = sim_data["metrics"]
            do_val = metrics["do"]["value"]
            temp_val = metrics["temperature"]["value"]
            ph_val = metrics["ph"]["value"]
            ammonia_val = metrics["ammonia"]["value"]
            salinity_val = metrics["salinity"]["value"]

            pond_predictions = []
            for d in diseases:
                eval_res = disease_risk_engine.evaluate_risk(
                    disease_key=d,
                    do_mg_l=do_val,
                    temp_c=temp_val,
                    ph=ph_val,
                    ammonia_mg_l=ammonia_val,
                    salinity_ppt=salinity_val,
                    doc=p.current_age_days or 45,
                    feeding_reduction_pct=50.0 if sim_data["status"] == "RED" else 0.0
                )
                eval_res["data_provenance"] = "EXPLICIT_SIMULATION_MODE"
                eval_res["is_simulated"] = True
                eval_res["is_stale"] = False
                eval_res["is_assessed"] = True
                eval_res["assessment_status"] = "SIMULATED_DEMO"
                eval_res["data_quality_status"] = "SYNTHETIC_SIMULATION"
                eval_res["data_completeness"] = "SIMULATED"
                eval_res["data_freshness"] = "SIMULATED"
                eval_res["actuator_control_authorized"] = False
                eval_res["actuator_safety_hold_reason"] = "SIMULATED_DATA_HOLD"
                eval_res["assessment_tier"] = "ENVIRONMENTAL_STRESS_ASSESSMENT"
                eval_res["clinical_confirmation_required"] = True
                pond_predictions.append(eval_res)

            result.append({
                "pond_id": p.id,
                "pond_number": p.pond_number,
                "pond_name": p.name,
                "current_status": sim_data["status"],
                "data_provenance": "EXPLICIT_SIMULATION_MODE",
                "is_simulated": True,
                "is_stale": False,
                "data_quality_status": "SYNTHETIC_SIMULATION",
                "data_completeness": "SIMULATED",
                "data_freshness": "SIMULATED",
                "actuator_control_authorized": False,
                "actuator_safety_hold_reason": "SIMULATED_DATA_HOLD",
                "latest_observation_timestamp": None,
                "oldest_observation_timestamp": None,
                "max_observation_age_seconds": None,
                "doc": p.current_age_days,
                "live_metrics": {
                    "do": do_val,
                    "temperature": temp_val,
                    "ph": ph_val,
                    "ammonia": ammonia_val,
                    "salinity": salinity_val,
                    "estimated_nh3": None
                },
                "telemetry_audit": {},
                "missing_parameters": [],
                "stale_parameters": [],
                "invalid_parameters": [],
                "predictions": pond_predictions,
                "clinical_confirmation_required": True,
                "assessment_tier": "ENVIRONMENTAL_STRESS_ASSESSMENT",
                "disclaimer": DIAGNOSTIC_DISCLAIMER
            })
        else:
            # Production: Genuine persisted sensor observations strictly isolated to pond
            telemetry = extract_pond_real_telemetry(db=db, pond_id=p.id)
            data_quality = telemetry["data_quality_status"]
            pond_predictions = []

            if data_quality in ["INSUFFICIENT_DATA", "INVALID_DATA"]:
                # Do NOT fabricate predictions or substitute synthetic metrics
                for d in diseases:
                    profile = disease_risk_engine.DISEASE_PROFILES.get(d, {})
                    pond_predictions.append({
                        "disease_name": profile.get("name", d),
                        "disease_key": d,
                        "pathogen": profile.get("pathogen", "Unknown"),
                        "risk_score": 0,
                        "risk_level": "UNKNOWN",
                        "is_assessed": False,
                        "assessment_status": f"UNASSESSED_{data_quality}",
                        "status": data_quality,
                        "data_quality_status": data_quality,
                        "data_completeness": telemetry.get("data_completeness", "INCOMPLETE"),
                        "data_freshness": telemetry.get("data_freshness", "UNAVAILABLE"),
                        "is_stale": telemetry.get("is_stale", False),
                        "actuator_control_authorized": False,
                        "actuator_safety_hold_reason": telemetry.get("actuator_safety_hold_reason"),
                        "is_simulated": False,
                        "data_provenance": "PERSISTED_OBSERVATIONS",
                        "missing_parameters": telemetry["missing_parameters"],
                        "invalid_parameters": telemetry["invalid_parameters"],
                        "explanations": [
                            f"Environmental data quality is {data_quality} (completeness: {telemetry.get('data_completeness')}, freshness: {telemetry.get('data_freshness')}). "
                            f"Missing: {', '.join(telemetry['missing_parameters']) if telemetry['missing_parameters'] else 'none'}; "
                            f"Invalid: {', '.join(telemetry['invalid_parameters']) if telemetry['invalid_parameters'] else 'none'}. "
                            "Cannot evaluate epidemiological stress without genuine, valid sensor telemetry."
                        ],
                        "recommendations": [
                            "Inspect telemetry gateway and verify physical sensor deployment in pond.",
                            "Do not assume disease absence or presence from missing or unassessed telemetry."
                        ],
                        "assessment_tier": "ENVIRONMENTAL_STRESS_ASSESSMENT",
                        "clinical_confirmation_required": True
                    })

                current_status = "INSUFFICIENT" if data_quality == "INSUFFICIENT_DATA" else "INVALID"
            else:
                m = telemetry["metrics"]
                do_val = m["do"]["value"]
                temp_val = m["temperature"]["value"]
                ph_val = m["ph"]["value"]
                salinity_val = m["salinity"]["value"]
                ammonia_val = m["ammonia"]["value"]  # TAN
                nh3_val = m.get("estimated_nh3", {}).get("value")  # Unionized toxic NH3
                # Use authoritative un-ionized ammonia for physiological risk if available, else TAN
                ammonia_for_eval = nh3_val if nh3_val is not None else ammonia_val

                for d in diseases:
                    eval_res = disease_risk_engine.evaluate_risk(
                        disease_key=d,
                        do_mg_l=do_val,
                        temp_c=temp_val,
                        ph=ph_val,
                        ammonia_mg_l=ammonia_for_eval,
                        salinity_ppt=salinity_val,
                        doc=p.current_age_days or 45,
                        feeding_reduction_pct=0.0
                    )
                    eval_res["data_provenance"] = "PERSISTED_OBSERVATIONS"
                    eval_res["is_simulated"] = False
                    eval_res["data_quality_status"] = data_quality
                    eval_res["data_completeness"] = telemetry.get("data_completeness")
                    eval_res["data_freshness"] = telemetry.get("data_freshness")
                    eval_res["is_stale"] = telemetry.get("is_stale", False)
                    eval_res["is_assessed"] = True
                    eval_res["assessment_status"] = "ASSESSED_STALE" if telemetry.get("is_stale") else "ASSESSED_CURRENT"
                    eval_res["actuator_control_authorized"] = telemetry.get("actuator_control_authorized", False)
                    eval_res["actuator_safety_hold_reason"] = telemetry.get("actuator_safety_hold_reason")
                    eval_res["latest_observation_timestamp"] = telemetry["latest_observation_timestamp"]
                    eval_res["oldest_observation_timestamp"] = telemetry.get("oldest_observation_timestamp")
                    eval_res["max_observation_age_seconds"] = telemetry.get("max_observation_age_seconds")
                    eval_res["assessment_tier"] = "ENVIRONMENTAL_STRESS_ASSESSMENT"
                    eval_res["clinical_confirmation_required"] = True
                    if telemetry.get("is_stale"):
                        eval_res["explanations"].insert(
                            0,
                            f"⚠️ Telemetry notice: Observations are stale (> 2 hours old; oldest: {telemetry.get('oldest_observation_timestamp')}; latest: {telemetry['latest_observation_timestamp']}). Actuator automation held."
                        )
                    pond_predictions.append(eval_res)

                # Determine pond status
                has_critical = any(pred.get("risk_level") in ["HIGH", "CRITICAL"] for pred in pond_predictions)
                if data_quality == "STALE_DATA":
                    current_status = "STALE"
                elif has_critical:
                    current_status = "RED"
                else:
                    current_status = "NORMAL"

            result.append({
                "pond_id": p.id,
                "pond_number": p.pond_number,
                "pond_name": p.name,
                "current_status": current_status,
                "data_provenance": "PERSISTED_OBSERVATIONS",
                "is_simulated": False,
                "is_stale": telemetry.get("is_stale", False),
                "data_quality_status": data_quality,
                "data_completeness": telemetry.get("data_completeness"),
                "data_freshness": telemetry.get("data_freshness"),
                "actuator_control_authorized": telemetry.get("actuator_control_authorized", False),
                "actuator_safety_hold_reason": telemetry.get("actuator_safety_hold_reason"),
                "latest_observation_timestamp": telemetry["latest_observation_timestamp"],
                "oldest_observation_timestamp": telemetry.get("oldest_observation_timestamp"),
                "max_observation_age_seconds": telemetry.get("max_observation_age_seconds"),
                "doc": p.current_age_days,
                "live_metrics": {
                    "do": telemetry["metrics"].get("do", {}).get("value"),
                    "temperature": telemetry["metrics"].get("temperature", {}).get("value"),
                    "ph": telemetry["metrics"].get("ph", {}).get("value"),
                    "ammonia": telemetry["metrics"].get("ammonia", {}).get("value"),
                    "salinity": telemetry["metrics"].get("salinity", {}).get("value"),
                    "estimated_nh3": telemetry["metrics"].get("estimated_nh3", {}).get("value")
                },
                "telemetry_audit": telemetry["metrics"],
                "missing_parameters": telemetry["missing_parameters"],
                "stale_parameters": telemetry["stale_parameters"],
                "invalid_parameters": telemetry["invalid_parameters"],
                "predictions": pond_predictions,
                "clinical_confirmation_required": True,
                "assessment_tier": "ENVIRONMENTAL_STRESS_ASSESSMENT",
                "disclaimer": DIAGNOSTIC_DISCLAIMER
            })

    return result

@router.post("/evaluate")
def evaluate_custom_risk(
    disease_key: str = Query("WSSV", pattern="^(WSSV|Vibriosis|EMS_AHPND)$"),
    do_mg_l: float = 4.2,
    temp_c: float = 27.5,
    ph: float = 8.1,
    ammonia_mg_l: float = 0.08,
    salinity_ppt: float = 22.0,
    doc: int = 45,
    feeding_reduction_pct: float = 20.0
):
    """
    Evaluates explainable disease vulnerability for interactive simulation what-if scenarios.
    Explicitly tags results with EXPLICIT_SIMULATION_MODE provenance.
    """
    eval_res = disease_risk_engine.evaluate_risk(
        disease_key=disease_key,
        do_mg_l=do_mg_l,
        temp_c=temp_c,
        ph=ph,
        ammonia_mg_l=ammonia_mg_l,
        salinity_ppt=salinity_ppt,
        doc=doc,
        feeding_reduction_pct=feeding_reduction_pct
    )
    eval_res["data_provenance"] = "EXPLICIT_SIMULATION_MODE"
    eval_res["is_simulated"] = True
    eval_res["assessment_tier"] = "ENVIRONMENTAL_STRESS_ASSESSMENT"
    eval_res["clinical_confirmation_required"] = True
    eval_res["diagnostic_disclaimer"] = DIAGNOSTIC_DISCLAIMER
    return eval_res

@router.post("/observations", status_code=201)
def record_health_observation(
    req: HealthObservationRequest,
    current_user: User = Depends(get_current_user),
    db: Session = Depends(get_db)
):
    """Records farmer-observed symptoms or requests specialist pathology escalation."""
    if current_user.role not in ["ADMIN", "FARM_MANAGER", "OPERATOR"]:
        raise HTTPException(status_code=403, detail="Not authorized to submit pond health observations")

    pond = db.query(Pond).filter(Pond.id == req.pond_id).first()
    if not pond:
        raise HTTPException(status_code=404, detail="Pond not found")

    action_type = "SPECIALIST_ESCALATION_REQUESTED" if req.observation_type == "SPECIALIST_ESCALATION" else "POND_HEALTH_OBSERVATION"
    log = AuditLog(
        user_id=current_user.id,
        username=current_user.username,
        action=action_type,
        resource_type="POND",
        resource_id=str(req.pond_id),
        details={
            "pond_id": req.pond_id,
            "pond_name": pond.name,
            "observation_type": req.observation_type,
            "symptoms": req.symptoms,
            "mortality_observed": req.mortality_observed,
            "feeding_response": req.feeding_response,
            "notes": req.notes,
            "recorded_by": current_user.full_name or current_user.username,
        }
    )
    db.add(log)
    db.commit()
    db.refresh(log)

    return {
        "status": "SUCCESS",
        "observation_id": log.id,
        "action": action_type,
        "pond_id": req.pond_id,
        "observation_type": req.observation_type,
        "recorded_at": log.timestamp.isoformat() if log.timestamp else datetime.now(timezone.utc).isoformat(),
        "message": "Specialist escalation logged to farm audit trail." if req.observation_type == "SPECIALIST_ESCALATION" else "Farmer health observation recorded."
    }

@router.get("/observations")
def list_health_observations(
    pond_id: Optional[int] = None,
    limit: int = Query(30, le=100),
    db: Session = Depends(get_db)
):
    """Lists recent farmer health observations and specialist escalations."""
    logs = db.query(AuditLog).filter(
        AuditLog.action.in_(["POND_HEALTH_OBSERVATION", "SPECIALIST_ESCALATION_REQUESTED"])
    ).order_by(AuditLog.timestamp.desc()).limit(limit).all()

    items = []
    for l in logs:
        details = l.details or {}
        if pond_id and details.get("pond_id") != pond_id:
            continue
        items.append({
            "id": l.id,
            "action": l.action,
            "pond_id": details.get("pond_id"),
            "pond_name": details.get("pond_name"),
            "observation_type": details.get("observation_type", "FARMER_OBSERVED"),
            "symptoms": details.get("symptoms", []),
            "mortality_observed": details.get("mortality_observed", 0),
            "feeding_response": details.get("feeding_response", "NORMAL"),
            "notes": details.get("notes"),
            "recorded_by": details.get("recorded_by") or l.username,
            "timestamp": l.timestamp.isoformat() if l.timestamp else None
        })
    return items


@router.post("/combined-intelligence")
async def evaluate_combined_disease_intelligence(
    file: Optional[UploadFile] = File(None),
    sample_id: Optional[str] = Form(None),
    confidence_threshold: float = Form(0.60),
    include_gradcam: bool = Form(True),
    pond_id: Optional[int] = Form(None),
    farm_id: Optional[int] = Form(None),
    simulation_mode: bool = Form(False),
    culture_day: int = Form(45),
    temperature_c: Optional[float] = Form(None),
    do_mg_l: Optional[float] = Form(None),
    ph: Optional[float] = Form(None),
    salinity_ppt: Optional[float] = Form(None),
    tan_mg_l: Optional[float] = Form(None),
    turbidity_ntu: Optional[float] = Form(None),
    mortality_count_24h: float = Form(0.0),
    abnormal_behavior_observed: int = Form(0),
    feeding_response: str = Form("NORMAL"),
    db: Session = Depends(get_db),
    current_user: User = Depends(get_current_active_user),
):
    """
    Mode C — Reconciles Mode A (ResNet-18 Computer Vision) and Mode B (Tabular Environmental Disease Risk)
    side-by-side with transparent rule-based advisory logic and safety thresholds (DO < 4.5 actuator lockout,
    DO < 3.2 AI feed stop advisory), without training a multimodal model or fusing incompatible probabilities.
    """
    if not (0.0 <= confidence_threshold <= 0.99):
        raise HTTPException(status_code=400, detail="confidence_threshold must be between 0.0 and 0.99")

    if pond_id is not None or farm_id is not None:
        resolve_and_verify_farm(current_user, db, farm_id, pond_id)

    # --- MODE A: Image-Based Computer Vision (Real Phase 4D.5.2 ResNet-18) ---
    cv_result = None
    if file is not None and file.filename:
        image_bytes = await file.read(MAX_UPLOAD_IMAGE_BYTES + 1)
        if len(image_bytes) > MAX_UPLOAD_IMAGE_BYTES:
            raise HTTPException(status_code=413, detail="Uploaded image exceeds 10 MB maximum size limit")
        cv_result = VisionDiseaseInferenceService.classify_image_bytes(
            image_bytes,
            filename=Path(file.filename).name,
            confidence_threshold=confidence_threshold,
            include_gradcam=include_gradcam,
        )
    elif sample_id:
        sample_path = VisionDiseaseInferenceService.get_curated_sample_image_path(sample_id)
        if sample_path is None:
            raise HTTPException(status_code=404, detail=f"Curated validation specimen '{sample_id}' not found")
        samples = VisionDiseaseInferenceService.list_curated_validation_samples()
        source_meta = next((s for s in samples if s["sample_id"] == sample_id), None)
        cv_result = VisionDiseaseInferenceService.classify_image_bytes(
            sample_path.read_bytes(),
            filename=sample_path.name,
            confidence_threshold=confidence_threshold,
            include_gradcam=include_gradcam,
            source_sample_meta=source_meta,
        )

    # --- MODE B: Data-Based Disease Risk (Synthetic RF Pipeline + Environmental Telemetry) ---
    doc = culture_day
    biomass = 850.0
    temp_val = temperature_c
    do_val = do_mg_l
    ph_val = ph
    salinity_val = salinity_ppt
    tan_val = tan_mg_l
    calculated_nh3 = None

    if pond_id is not None and not simulation_mode:
        pond = db.query(Pond).filter(Pond.id == pond_id).first()
        if not pond:
            raise HTTPException(status_code=404, detail=f"Pond {pond_id} not found")
        if pond.current_age_days:
            doc = pond.current_age_days
        if pond.estimated_biomass_kg:
            biomass = pond.estimated_biomass_kg

        telemetry = extract_pond_real_telemetry(db=db, pond_id=pond_id)
        dq = telemetry["data_quality_status"]
        if dq in ("INSUFFICIENT_DATA", "INVALID_DATA"):
            env_result = {
                "pond_id": pond_id,
                "evaluation_type": "INSUFFICIENT_DATA_HOLD",
                "model_id": "AQUAINTEL-RF-DISEASE-V1.0-SYNTHETIC",
                "validation_status": "SYNTHETIC_DATA_TRAINED_EXPERIMENTAL",
                "is_synthetic_model": True,
                "top_predicted_condition": "INSUFFICIENT_TELEMETRY",
                "risk_category": "UNKNOWN",
                "confidence_score": 0.0,
                "is_assessed": False,
                "is_simulated": False,
                "data_provenance": "PERSISTED_OBSERVATIONS",
                "data_quality_status": dq,
                "pathogen_probability_distribution": {},
                "contributing_stressors": [
                    f"Pond telemetry status is {dq} (missing={telemetry['missing_parameters']}, invalid={telemetry['invalid_parameters']})."
                ],
                "recommended_actions": [
                    "Verify pond DO, temperature, pH, salinity, and ammonia telemetry sensors before automated environmental assessment."
                ],
                "clinical_disclaimer": DIAGNOSTIC_DISCLAIMER,
            }
        else:
            m = telemetry["metrics"]
            temp_val = temp_val if temp_val is not None else m["temperature"]["value"]
            do_val = do_val if do_val is not None else m["do"]["value"]
            ph_val = ph_val if ph_val is not None else m["ph"]["value"]
            salinity_val = salinity_val if salinity_val is not None else m["salinity"]["value"]
            tan_val = tan_val if tan_val is not None else m["ammonia"]["value"]
            calculated_nh3 = m.get("estimated_nh3", {}).get("value")
            env_result = DiseaseRiskInferenceEngine.predict_risk(
                culture_day=doc,
                temperature_c=temp_val if temp_val is not None else 28.5,
                do_mg_l=do_val if do_val is not None else 5.5,
                ph=ph_val if ph_val is not None else 7.9,
                salinity_ppt=salinity_val if salinity_val is not None else 20.0,
                tan_mg_l=tan_val if tan_val is not None else 0.05,
                unionized_nh3_mg_l=calculated_nh3 if calculated_nh3 is not None else 0.015,
                turbidity_ntu=turbidity_ntu if turbidity_ntu is not None else 25.0,
                estimated_biomass_kg=biomass,
                mortality_count_24h=mortality_count_24h,
                abnormal_behavior_observed=abnormal_behavior_observed,
                feeding_response=feeding_response,
            )
            env_result["pond_id"] = pond_id
            env_result["is_assessed"] = True
            env_result["is_simulated"] = False
            env_result["data_provenance"] = "PERSISTED_OBSERVATIONS"
            env_result["data_quality_status"] = dq
            env_result["is_stale"] = telemetry.get("is_stale", False)
            env_result["latest_observation_timestamp"] = telemetry.get("latest_observation_timestamp")
            env_result["telemetry_snapshot"] = {
                "do_mg_l": do_val,
                "temperature_c": temp_val,
                "ph": ph_val,
                "salinity_ppt": salinity_val,
                "tan_mg_l": tan_val,
                "unionized_nh3_mg_l": calculated_nh3,
            }
    else:
        temp_clean = temp_val if temp_val is not None else 28.5
        do_clean = do_val if do_val is not None else 5.5
        ph_clean = ph_val if ph_val is not None else 7.9
        sal_clean = salinity_val if salinity_val is not None else 20.0
        tan_clean = tan_val if tan_val is not None else 0.05
        spec = calculate_ammonia_speciation(
            tan_mg_l=tan_clean,
            ph=ph_clean,
            temp_c=temp_clean,
            salinity_ppt=sal_clean,
        )
        calculated_nh3 = spec.get("unionized_nh3_mg_l")
        do_val = do_clean
        env_result = DiseaseRiskInferenceEngine.predict_risk(
            culture_day=doc,
            temperature_c=temp_clean,
            do_mg_l=do_clean,
            ph=ph_clean,
            salinity_ppt=sal_clean,
            tan_mg_l=tan_clean,
            unionized_nh3_mg_l=calculated_nh3 if calculated_nh3 is not None else 0.015,
            turbidity_ntu=turbidity_ntu if turbidity_ntu is not None else 25.0,
            estimated_biomass_kg=biomass,
            mortality_count_24h=mortality_count_24h,
            abnormal_behavior_observed=abnormal_behavior_observed,
            feeding_response=feeding_response,
        )
        env_result["pond_id"] = pond_id
        env_result["is_assessed"] = True
        env_result["is_simulated"] = True
        env_result["data_provenance"] = "EXPLICIT_SIMULATION_MODE" if simulation_mode else "MANUAL_SENSOR_INPUT"
        env_result["data_quality_status"] = "SYNTHETIC_SIMULATION" if simulation_mode else "MANUAL_INPUT"
        env_result["telemetry_snapshot"] = {
            "do_mg_l": do_clean,
            "temperature_c": temp_clean,
            "ph": ph_clean,
            "salinity_ppt": sal_clean,
            "tan_mg_l": tan_clean,
            "unionized_nh3_mg_l": calculated_nh3,
        }

    # --- MODE C: Combined Rule-Based Intelligence ---
    advisory = build_combined_disease_intelligence_advisory(
        cv_result=cv_result,
        env_result=env_result,
        do_mg_l=do_val,
        unionized_nh3_mg_l=calculated_nh3,
        mortality_count_24h=mortality_count_24h,
    )

    return {
        "mode_a_computer_vision": cv_result,
        "mode_b_environmental_disease_risk": env_result,
        "mode_c_combined_advisory": advisory,
        "evaluated_at_utc": datetime.now(timezone.utc).isoformat(),
    }
