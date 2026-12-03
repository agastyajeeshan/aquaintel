import json
import logging
import uuid
from datetime import datetime, timezone
from pathlib import Path
from typing import Optional, Dict, Any, List
from fastapi import APIRouter, Depends, HTTPException, Query
from pydantic import BaseModel, Field
from sqlalchemy.orm import Session

logger = logging.getLogger(__name__)

from ..database import get_db
from ..models import (
    Pond,
    Sensor,
    PredictionRecord,
    PredictionObservationMatch,
    ModelDriftLog,
    User,
)
from ..core.security import (
    get_current_active_user,
    get_current_user_optional,
    require_roles,
    resolve_and_verify_farm,
)
from ..core.datetime_utils import sanitize_for_log
from ..core.water_chemistry import calculate_ammonia_speciation, calculate_unionized_nh3, classify_ammonia_risk
from ..core.disease_telemetry import (
    extract_pond_real_telemetry,
    DIAGNOSTIC_DISCLAIMER,
)

# Import AI modules
import sys
REPO_ROOT = Path(__file__).resolve().parent.parent.parent.parent
if str(REPO_ROOT) not in sys.path:
    sys.path.insert(0, str(REPO_ROOT))

from ai.preprocessing.validator import DatasetValidator
from ai.inference.disease_classifier import DiseaseRiskInferenceEngine
from ai.registry.model_registry import ModelRegistry, ModelLifecycleStatus, ModelDeploymentStatus
from ai.registry.dataset_registry import DatasetRegistry
from ai.domains.water_quality import WaterQualityIntelligenceService
from ai.domains.disease import DiseaseIntelligenceService
from ai.domains.feeding import SmartFeedingIntelligenceService
from ai.domains.growth import GrowthBiomassAnalyticsService

from ai.monitoring import (
    PredictionStore,
    ObservationMatcher,
    PerformanceEvaluator,
    DriftDetector,
    ConformalEvaluator,
)

router = APIRouter(prefix="/ai", tags=["AI & Disease Intelligence"])

REPORTS_DIR = REPO_ROOT / "ai" / "data" / "disease" / "reports"
ARTIFACTS_DIR = REPO_ROOT / "ai" / "artifacts"


class DiseaseRiskEvaluationRequest(BaseModel):
    pond_id: Optional[int] = Field(None, description="Pond ID to automatically load recent telemetry")
    farm_id: Optional[int] = Field(None, description="Farm identifier; if omitted, resolved from pond or current user")
    simulation_mode: Optional[bool] = Field(False, description="Explicit simulation / what-if mode flag")
    persist: Optional[bool] = Field(True, description="Whether to persist prediction for monitoring")
    persist_mandatory: Optional[bool] = Field(False, description="If True, persistence failure raises HTTP 500")
    culture_day: Optional[int] = Field(45, ge=1, le=180)
    temperature_c: Optional[float] = Field(None, ge=15.0, le=42.0)
    do_mg_l: Optional[float] = Field(None, ge=0.0, le=25.0)
    ph: Optional[float] = Field(None, ge=5.0, le=11.0)
    salinity_ppt: Optional[float] = Field(None, ge=0.0, le=50.0)
    tan_mg_l: Optional[float] = Field(None, ge=0.0, le=10.0)
    unionized_nh3_mg_l: Optional[float] = Field(None, ge=0.0, le=2.0)
    turbidity_ntu: Optional[float] = Field(None, ge=0.0, le=200.0)
    water_level_m: Optional[float] = Field(None, ge=0.2, le=3.5)
    estimated_biomass_kg: Optional[float] = Field(None, ge=0.0)
    feed_kg_last_24h: Optional[float] = Field(None, ge=0.0)
    mortality_count_24h: Optional[float] = Field(0.0, ge=0.0)
    abnormal_behavior_observed: Optional[int] = Field(0, ge=0, le=1)
    feeding_response: Optional[str] = Field("NORMAL", description="NORMAL, REDUCED, ABNORMAL, UNKNOWN")


@router.post("/data/validate")
def validate_dataset(
    current_user: Optional[User] = Depends(get_current_user_optional),
):
    """
    Executes the automated dataset validation pipeline:
    - Scans for dataset ZIP / raw CSV files
    - Validates schemas, missingness, physical bounds
    - Categorizes synthetic demo fixtures vs real farm records
    - Updates data quality report
    """
    from ..config import settings as app_settings
    if not app_settings.DEMO_MODE:
        if not current_user or current_user.role not in ["ADMIN", "FARM_MANAGER"]:
            raise HTTPException(status_code=403, detail="Administrator or Farm Manager authentication required")
    elif current_user and current_user.role == "DEMO_VIEWER":
        raise HTTPException(status_code=403, detail="Demo viewer cannot trigger global dataset validation")

    try:
        report = DatasetValidator.validate_dataset()
        return {
            "status": "SUCCESS",
            "report": report
        }
    except Exception as e:
        logger.error("Dataset validation failed: %s", sanitize_for_log(str(e)), exc_info=True)
        raise HTTPException(status_code=500, detail="Dataset validation failed: Internal processing error")


@router.get("/data/quality-report")
def get_data_quality_report():
    """Returns the latest data quality audit report JSON."""
    report_file = REPORTS_DIR / "data_quality_report.json"
    if not report_file.exists():
        # Run validation on the fly to generate it
        try:
            report = DatasetValidator.validate_dataset()
            return report
        except Exception as e:
            logger.error("Quality report generation failed: %s", sanitize_for_log(str(e)), exc_info=True)
            raise HTTPException(status_code=404, detail="Quality report not found and could not be generated.")
    
    with open(report_file, "r") as f:
        return json.load(f)


@router.get("/models/status")
def get_model_status():
    """Returns the provenance, training status, and metadata for the active disease classification model."""
    meta_file = ARTIFACTS_DIR / "metadata.json"
    if not meta_file.exists():
        return {
            "status": "NOT_TRAINED",
            "model_id": "NONE",
            "message": "Model artifacts not found. Run training pipeline to generate baseline."
        }
    
    with open(meta_file, "r") as f:
        meta = json.load(f)
    
    pipeline_present = (ARTIFACTS_DIR / "disease_risk_pipeline.joblib").exists()
    return {
        "status": "TRAINED_EXPERIMENTAL",
        "model_id": meta.get("model_id"),
        "model_name": meta.get("model_name"),
        "version": meta.get("version"),
        "is_synthetic": meta.get("is_synthetic", True),
        "validation_status": meta.get("validation_status"),
        "trained_at": meta.get("trained_at"),
        "pipeline_artifact_present": pipeline_present,
        "evaluation_metrics": meta.get("evaluation_metrics"),
        "governance_notice": "Baseline model trained strictly on synthetic demo data for pipeline verification. PCR validation required."
    }


@router.post("/disease-risk/evaluate")
def evaluate_disease_risk(
    req: DiseaseRiskEvaluationRequest,
    db: Session = Depends(get_db),
    current_user: User = Depends(get_current_active_user),
):
    """
    Evaluates multi-pathogen disease vulnerability using the trained ML pipeline (with rule-based fallback).
    Enforces genuine persisted telemetry ingestion, flags insufficient or stale data, and separates
    environmental vulnerability from clinical disease confirmation.
    """
    farm_id = resolve_and_verify_farm(current_user, db, req.farm_id, req.pond_id)
    pond_id = req.pond_id
    doc = req.culture_day or 45
    biomass = req.estimated_biomass_kg or 850.0

    temp_val = req.temperature_c
    do_val = req.do_mg_l
    ph_val = req.ph
    salinity_val = req.salinity_ppt
    ammonia_val = req.tan_mg_l
    nh3_val = req.unionized_nh3_mg_l

    # 1. Genuine Persisted Telemetry Ingestion (when pond_id is provided without explicit simulation_mode)
    if pond_id is not None and not req.simulation_mode:
        pond = db.query(Pond).filter(Pond.id == pond_id).first()
        if not pond:
            raise HTTPException(status_code=404, detail=f"Pond {pond_id} not found")

        if pond.current_age_days:
            doc = pond.current_age_days
        if pond.estimated_biomass_kg:
            biomass = pond.estimated_biomass_kg

        telemetry = extract_pond_real_telemetry(db=db, pond_id=pond_id)
        data_quality = telemetry["data_quality_status"]

        # Enforce data sufficiency: do not fabricate synthetic predictions on missing/invalid telemetry
        if data_quality in ["INSUFFICIENT_DATA", "INVALID_DATA"]:
            return {
                "pond_id": pond_id,
                "evaluation_type": "INSUFFICIENT_DATA_HOLD",
                "model_id": "AQUAINTEL-RF-DISEASE-V1.0-SYNTHETIC",
                "top_predicted_condition": "INSUFFICIENT_TELEMETRY",
                "risk_category": "UNKNOWN",
                "confidence_score": 0.0,
                "is_assessed": False,
                "assessment_status": f"UNASSESSED_{data_quality}",
                "pathogen_probability_distribution": {},
                "contributing_stressors": [
                    f"Pond {telemetry.get('pond_number', pond_id)} telemetry status is {data_quality} "
                    f"(completeness: {telemetry.get('data_completeness')}, freshness: {telemetry.get('data_freshness')}). "
                    f"Missing parameters: {', '.join(telemetry['missing_parameters']) if telemetry['missing_parameters'] else 'none'}. "
                    f"Invalid parameters: {', '.join(telemetry['invalid_parameters']) if telemetry['invalid_parameters'] else 'none'}."
                ],
                "recommended_actions": [
                    "Inspect physical pond sensors, wiring harnesses, and edge gateway telemetry feeds.",
                    "Ensure DO, Temperature, pH, Salinity, and Ammonia sensors are actively recording before calculating disease risk."
                ],
                "explanation": "Cannot perform reliable disease risk inference due to insufficient or invalid telemetry observations.",
                "is_simulated": False,
                "is_stale": telemetry.get("is_stale", False),
                "data_provenance": "PERSISTED_OBSERVATIONS",
                "data_quality_status": data_quality,
                "data_completeness": telemetry.get("data_completeness", "INCOMPLETE"),
                "data_freshness": telemetry.get("data_freshness", "UNAVAILABLE"),
                "actuator_control_authorized": False,
                "actuator_safety_hold_reason": telemetry.get("actuator_safety_hold_reason"),
                "latest_observation_timestamp": telemetry["latest_observation_timestamp"],
                "oldest_observation_timestamp": telemetry.get("oldest_observation_timestamp"),
                "telemetry_audit": telemetry["metrics"],
                "assessment_tier": "ENVIRONMENTAL_STRESS_ASSESSMENT",
                "clinical_confirmation_required": True,
                "clinical_disclaimer": DIAGNOSTIC_DISCLAIMER
            }

        # SUFFICIENT_DATA or STALE_DATA: extract genuine persisted parameters
        m = telemetry["metrics"]
        temp_val = temp_val if temp_val is not None else m["temperature"]["value"]
        do_val = do_val if do_val is not None else m["do"]["value"]
        ph_val = ph_val if ph_val is not None else m["ph"]["value"]
        salinity_val = salinity_val if salinity_val is not None else m["salinity"]["value"]
        ammonia_val = ammonia_val if ammonia_val is not None else m["ammonia"]["value"]
        calculated_nh3 = nh3_val if nh3_val is not None else m.get("estimated_nh3", {}).get("value")
        speciation = telemetry.get("ammonia_speciation", {})

        data_provenance = "PERSISTED_OBSERVATIONS"
        is_simulated = False
        is_stale = telemetry.get("is_stale", False)
        data_quality_status = data_quality
        data_completeness = telemetry.get("data_completeness", "COMPLETE")
        data_freshness = telemetry.get("data_freshness", "FRESH")
        actuator_control_authorized = telemetry.get("actuator_control_authorized", False)
        actuator_safety_hold_reason = telemetry.get("actuator_safety_hold_reason")
        latest_obs_time = telemetry["latest_observation_timestamp"]
        telemetry_audit = telemetry["metrics"]
        freshness_label = f"PERSISTED_TELEMETRY_{latest_obs_time}"

    elif req.simulation_mode:
        # Explicit simulation / what-if mode
        data_provenance = "EXPLICIT_SIMULATION_MODE"
        is_simulated = True
        is_stale = False
        data_quality_status = "SYNTHETIC_SIMULATION"
        data_completeness = "SIMULATED"
        data_freshness = "SIMULATED"
        actuator_control_authorized = False
        actuator_safety_hold_reason = "SIMULATED_DATA_HOLD"
        latest_obs_time = None
        telemetry_audit = {}
        freshness_label = "INTERACTIVE_SIMULATION_SLIDER"

        speciation = calculate_ammonia_speciation(
            tan_mg_l=ammonia_val,
            ph=ph_val,
            temp_c=temp_val,
            salinity_ppt=salinity_val
        )
        calculated_nh3 = nh3_val if nh3_val is not None else speciation.get("unionized_nh3_mg_l")

    else:
        # Manual parameter submission without specific pond
        data_provenance = "MANUAL_INPUT"
        is_simulated = True
        is_stale = False
        data_quality_status = "MANUAL_PARAMETERS"
        data_completeness = "MANUAL"
        data_freshness = "MANUAL"
        actuator_control_authorized = False
        actuator_safety_hold_reason = "MANUAL_INPUT_HOLD"
        latest_obs_time = None
        telemetry_audit = {}
        freshness_label = "MANUAL_INPUT"

        speciation = calculate_ammonia_speciation(
            tan_mg_l=ammonia_val,
            ph=ph_val,
            temp_c=temp_val,
            salinity_ppt=salinity_val
        )
        calculated_nh3 = nh3_val if nh3_val is not None else speciation.get("unionized_nh3_mg_l")

    # Clean parameter values for ML pipeline tabular vector (never mutates raw input summary)
    temp_val_clean = temp_val if temp_val is not None else 28.5
    do_val_clean = do_val if do_val is not None else 5.5
    ph_val_clean = ph_val if ph_val is not None else 7.9
    salinity_val_clean = salinity_val if salinity_val is not None else 20.0
    ammonia_val_clean = ammonia_val if ammonia_val is not None else 0.05
    turbidity_val = req.turbidity_ntu if req.turbidity_ntu is not None else 25.0
    water_level_val = req.water_level_m if req.water_level_m is not None else 1.2
    feed_val = req.feed_kg_last_24h if req.feed_kg_last_24h is not None else 22.0
    mortality_val = req.mortality_count_24h if req.mortality_count_24h is not None else 0.0
    abnormal_val = req.abnormal_behavior_observed if req.abnormal_behavior_observed is not None else 0
    resp_val = req.feeding_response or "NORMAL"

    # For ML model tabular vector, feed calculated NH3 if available, or nominal 0.015 baseline
    inference_nh3 = calculated_nh3 if calculated_nh3 is not None else 0.015

    # Execute ML inference
    eval_result = DiseaseRiskInferenceEngine.predict_risk(
        culture_day=doc,
        temperature_c=temp_val_clean,
        do_mg_l=do_val_clean,
        ph=ph_val_clean,
        salinity_ppt=salinity_val_clean,
        tan_mg_l=ammonia_val_clean,
        unionized_nh3_mg_l=inference_nh3,
        turbidity_ntu=turbidity_val,
        water_level_m=water_level_val,
        estimated_biomass_kg=biomass,
        feed_kg_last_24h=feed_val,
        mortality_count_24h=mortality_val,
        abnormal_behavior_observed=abnormal_val,
        feeding_response=resp_val
    )

    eval_result["pond_id"] = pond_id
    eval_result["evaluation_timestamp"] = datetime.now(timezone.utc).isoformat()
    eval_result["data_freshness"] = data_freshness
    eval_result["data_completeness"] = data_completeness
    eval_result["data_provenance"] = data_provenance
    eval_result["is_simulated"] = is_simulated
    eval_result["is_stale"] = is_stale
    eval_result["is_assessed"] = True
    eval_result["assessment_status"] = "ASSESSED_STALE" if is_stale else ("SIMULATED_DEMO" if is_simulated else "ASSESSED_CURRENT")
    eval_result["actuator_control_authorized"] = actuator_control_authorized
    eval_result["actuator_safety_hold_reason"] = actuator_safety_hold_reason
    eval_result["data_quality_status"] = data_quality_status
    eval_result["latest_observation_timestamp"] = latest_obs_time
    eval_result["telemetry_audit"] = telemetry_audit
    eval_result["unionized_nh3_mg_l"] = calculated_nh3
    eval_result["ammonia_speciation"] = speciation
    eval_result["assessment_tier"] = "ENVIRONMENTAL_STRESS_ASSESSMENT"
    eval_result["clinical_confirmation_required"] = True
    eval_result["diagnostic_disclaimer"] = DIAGNOSTIC_DISCLAIMER

    eval_result["input_summary"] = {
        "temperature_c": temp_val,
        "do_mg_l": do_val,
        "ph": ph_val,
        "salinity_ppt": salinity_val,
        "tan_mg_l": ammonia_val,
        "unionized_nh3_mg_l": calculated_nh3,
        "ammonia_speciation": speciation,
        "culture_day": doc,
        "feeding_response": resp_val,
        "mortality_count_24h": mortality_val
    }

    if "contributing_stressors" not in eval_result or not isinstance(eval_result["contributing_stressors"], list):
        eval_result["contributing_stressors"] = []

    if data_quality_status == "STALE_DATA":
        eval_result["contributing_stressors"].insert(
            0,
            f"⚠️ Telemetry notice: Telemetry observations are stale (> 2 hours old; latest: {latest_obs_time}). Environmental conditions may have shifted."
        )

    if calculated_nh3 is None:
        eval_result["contributing_stressors"].append(
            f"⚠️ Telemetry notice: Un-ionized toxic ammonia (NH3) could not be calculated ({speciation.get('validation_error', 'Missing inputs')}). Cannot confirm safe ammonia status."
        )

    # Phase 4D.3: Traceable Prediction Persistence
    persisted = False
    pred_record_id = None
    persistence_err = None

    if getattr(req, "persist", True):
        try:
            pred_id = eval_result.get("evaluation_id") or f"PRED-DIS-{uuid.uuid4().hex[:10].upper()}"
            persisted_recs = PredictionStore.persist_envelope(
                db=db,
                envelope={
                    "prediction_id": pred_id,
                    "farm_id": farm_id,
                    "pond_id": pond_id,
                    "domain": "DISEASE_RISK",
                    "model_id": "AQUAINTEL-RF-DISEASE-V1.0-SYNTHETIC",
                    "model_version": "1.0.0-synthetic",
                    "training_dataset_version": "AQUAINTEL-SYNTH-DEMO-2026-V1",
                    "feature_schema_version": "1.0.0",
                    "prediction_value": {
                        "risk_category": eval_result.get("overall_risk_level"),
                        "risk_score": eval_result.get("risk_score"),
                        "pathogen_risks": eval_result.get("disease_risks"),
                    },
                    "confidence_or_uncertainty": {
                        "calibration_status": "UNCALIBRATED_EXPERIMENTAL_ESTIMATE",
                        "disclaimer": "Synthetic research model baseline",
                    },
                    "data_quality_status": data_quality_status,
                    "is_simulated": is_simulated,
                    "safety_interlock_status": "ADVISORY_ONLY_NOT_ACTUATED",
                    "clinical_or_operational_disclaimer": DIAGNOSTIC_DISCLAIMER,
                    "explanation": eval_result.get("explanation"),
                    "contributing_factors": eval_result.get("contributing_stressors"),
                },
                prediction_type="DISEASE_RISK_ASSESSMENT",
                unit="risk_score (0-100)",
            )
            persisted = True
            pred_record_id = persisted_recs[0].prediction_id if persisted_recs else None
        except Exception as e:
            logger.error("Failed to persist disease risk prediction: %s", sanitize_for_log(str(e)), exc_info=True)
            persistence_err = "STORAGE_ERROR: The prediction could not be saved."
            if getattr(req, "persist_mandatory", False):
                raise HTTPException(status_code=500, detail="Mandatory prediction persistence failed: STORAGE_ERROR")

    eval_result["persisted"] = persisted
    eval_result["prediction_id"] = pred_record_id
    eval_result["persistence_status"] = "PERSISTED" if persisted else ("FAILED" if persistence_err else "SKIPPED")
    eval_result["persistence_error"] = persistence_err
    eval_result["farm_id"] = farm_id
    return eval_result


# ---------------------------------------------------------------------------
# Phase 4D.1: Model & Dataset Registry and Domain Intelligence Endpoints
# ---------------------------------------------------------------------------

class ModelStatusUpdateRequest(BaseModel):
    new_status: str = Field(..., description="Target lifecycle status: DEVELOPMENT, TRAINED, EVALUATED, APPROVED, DEPLOYED, RETIRED")
    changed_by: str = Field(..., description="User or technician initiating the transition")
    reason: str = Field(..., description="Justification for lifecycle transition")
    approved_by: Optional[str] = Field(None, description="Approving authority")


class WaterQualityForecastRequest(BaseModel):
    pond_id: int = Field(..., ge=1)
    farm_id: Optional[int] = Field(None, description="Farm identifier; if omitted, resolved from pond or current user")
    pond_name: Optional[str] = Field("Pond", description="Pond display name")
    current_readings: Dict[str, float] = Field(..., description="Current sensor readings dictionary")
    biomass_kg: Optional[float] = Field(1250.0, ge=0.0)
    doc: Optional[int] = Field(45, ge=1, le=180)
    is_simulated: Optional[bool] = Field(False)
    persist: Optional[bool] = Field(True, description="Whether to persist prediction for monitoring")
    persist_mandatory: Optional[bool] = Field(False, description="If True, persistence failure raises HTTP 500")


class FeedingRecommendationRequest(BaseModel):
    biomass_kg: float = Field(..., ge=0.0)
    doc: int = Field(..., ge=1, le=180)
    temp_c: float = Field(..., ge=15.0, le=42.0)
    do_mg_l: float = Field(..., ge=0.0, le=25.0)
    ammonia_mg_l: Optional[float] = Field(0.02, ge=0.0, le=10.0)
    uneaten_feed_detected: Optional[bool] = Field(False)
    feeding_response_score: Optional[float] = Field(8.5, ge=1.0, le=10.0)
    pond_id: Optional[int] = Field(None)
    farm_id: Optional[int] = Field(None, description="Farm identifier; if omitted, resolved from pond or current user")
    is_simulated: Optional[bool] = Field(False)
    persist: Optional[bool] = Field(True, description="Whether to persist prediction for monitoring")
    persist_mandatory: Optional[bool] = Field(False, description="If True, persistence failure raises HTTP 500")


class GrowthAnalysisRequest(BaseModel):
    doc: int = Field(..., ge=1, le=180)
    stocked_pl: Optional[int] = Field(None, ge=1000)
    observed_abw_g: Optional[float] = Field(None, ge=0.01)
    observed_survival_pct: Optional[float] = Field(None, ge=0.0, le=100.0)
    cumulative_feed_kg: Optional[float] = Field(None, ge=0.0)
    water_temp_c: Optional[float] = Field(29.0, ge=15.0, le=42.0)
    pond_id: Optional[int] = Field(None)
    farm_id: Optional[int] = Field(None, description="Farm identifier; if omitted, resolved from pond or current user")
    target_harvest_abw_g: Optional[float] = Field(25.0, ge=10.0, le=50.0)
    is_simulated: Optional[bool] = Field(False)
    persist: Optional[bool] = Field(True, description="Whether to persist prediction for monitoring")
    persist_mandatory: Optional[bool] = Field(False, description="If True, persistence failure raises HTTP 500")


@router.get("/models/registry")
def list_registered_models(
    domain: Optional[str] = Query(None, description="Optional domain filter"),
    lifecycle_status: Optional[str] = Query(None, description="Optional status filter"),
    farm_id: Optional[int] = Query(None, description="Optional farm tenant ID for tenant-scoped monitoring metrics"),
    db: Session = Depends(get_db),
    current_user: Optional[User] = Depends(get_current_user_optional),
):
    """Lists all registered models in the central model registry with lifecycle status and tenant-scoped monitoring metadata."""
    status_enum = None
    if lifecycle_status:
        try:
            status_enum = ModelLifecycleStatus(lifecycle_status.upper())
        except ValueError:
            raise HTTPException(status_code=400, detail=f"Invalid lifecycle status: {lifecycle_status}")

    effective_farm_id = None
    if current_user:
        effective_farm_id = resolve_and_verify_farm(current_user, db, farm_id)

    models = ModelRegistry.list_models(domain=domain, lifecycle_status=status_enum, db=db, farm_id=effective_farm_id)
    return {
        "status": "SUCCESS",
        "total_models": len(models),
        "farm_id": effective_farm_id,
        "models": models
    }


@router.get("/models/registry/{model_id}")
def get_registered_model(
    model_id: str,
    farm_id: Optional[int] = Query(None, description="Optional farm tenant ID for tenant-scoped monitoring metrics"),
    db: Session = Depends(get_db),
    current_user: Optional[User] = Depends(get_current_user_optional),
):
    """Retrieves metadata for a specific model, hydrating tenant-isolated monitoring state when authenticated."""
    effective_farm_id = None
    if current_user:
        effective_farm_id = resolve_and_verify_farm(current_user, db, farm_id)

    model = ModelRegistry.get_model(model_id, db=db, farm_id=effective_farm_id)
    if not model:
        raise HTTPException(status_code=404, detail=f"Model '{model_id}' not found in registry")
    return {
        "status": "SUCCESS",
        "farm_id": effective_farm_id,
        "model": model.to_dict()
    }


@router.post("/models/registry/{model_id}/status")
def update_model_lifecycle_status(
    model_id: str,
    req: ModelStatusUpdateRequest,
    current_user: User = Depends(require_roles(["ADMIN"])),
):
    """
    Transitions a model to a new lifecycle status.
    Enforces governance rules: requires authenticated ADMIN role; model cannot transition directly to DEPLOYED without prior APPROVAL.
    """
    try:
        new_status = ModelLifecycleStatus(req.new_status.upper())
    except ValueError:
        raise HTTPException(status_code=400, detail=f"Invalid target lifecycle status: {req.new_status}")

    try:
        updated_model = ModelRegistry.update_lifecycle_status(
            model_id=model_id,
            new_status=new_status,
            changed_by=req.changed_by,
            reason=req.reason,
            approved_by=req.approved_by,
        )
        return {
            "status": "SUCCESS",
            "message": f"Model '{model_id}' lifecycle status updated to {new_status.value}",
            "model": updated_model.to_dict()
        }
    except KeyError:
        raise HTTPException(status_code=404, detail=f"Model '{model_id}' not found in registry")
    except (ValueError, PermissionError) as e:
        raise HTTPException(status_code=400, detail=str(e))


@router.get("/datasets/registry")
def list_registered_datasets(
    domain: Optional[str] = Query(None, description="Optional domain filter"),
    is_synthetic: Optional[bool] = Query(None, description="Optional synthetic filter"),
):
    """Lists all registered datasets in the dataset registry with provenance and quality metadata."""
    datasets = DatasetRegistry.list_datasets(domain=domain, is_synthetic=is_synthetic)
    return {
        "status": "SUCCESS",
        "total_datasets": len(datasets),
        "datasets": datasets
    }


@router.get("/datasets/registry/{dataset_id}")
def get_registered_dataset(dataset_id: str):
    """Retrieves detailed provenance and schema for a specific dataset from the dataset registry."""
    ds = DatasetRegistry.get_dataset(dataset_id)
    if not ds:
        raise HTTPException(status_code=404, detail=f"Dataset '{dataset_id}' not found in registry")
    return {
        "status": "SUCCESS",
        "dataset": ds.to_dict()
    }


@router.post("/water-quality/forecast")
def generate_water_quality_forecast(
    req: WaterQualityForecastRequest,
    db: Session = Depends(get_db),
    current_user: User = Depends(get_current_active_user),
):
    """
    Generates multi-horizon water quality forecasts (3h, 6h, 12h, 24h, 72h, 168h)
    with 90% confidence uncertainty intervals, anomaly screening, and full prediction provenance.
    """
    farm_id = resolve_and_verify_farm(current_user, db, req.farm_id, req.pond_id)
    try:
        res = WaterQualityIntelligenceService.generate_traceable_forecast(
            pond_id=req.pond_id,
            pond_name=req.pond_name or f"Pond {req.pond_id:02d}",
            current_readings=req.current_readings,
            biomass_kg=req.biomass_kg or 1250.0,
            doc=req.doc or 45,
            is_simulated=req.is_simulated or False,
            farm_id=farm_id,
        )
    except Exception as e:
        logger.error("Water quality forecast generation failed: %s", sanitize_for_log(str(e)), exc_info=True)
        raise HTTPException(status_code=500, detail="Water quality forecast generation failed: Calculation error")

    persisted = False
    pred_record_id = None
    persistence_err = None

    if getattr(req, "persist", True):
        try:
            persisted_recs = PredictionStore.persist_envelope(
                db=db,
                envelope=res,
                prediction_type="MULTI_HORIZON_WQ_FORECAST",
            )
            persisted = True
            pred_record_id = persisted_recs[0].prediction_id if persisted_recs else None
        except Exception as e:
            logger.error("Failed to persist water quality prediction: %s", sanitize_for_log(str(e)), exc_info=True)
            persistence_err = "STORAGE_ERROR: The prediction could not be saved."
            if getattr(req, "persist_mandatory", False):
                raise HTTPException(status_code=500, detail="Mandatory prediction persistence failed: STORAGE_ERROR")

    res["persisted"] = persisted
    res["prediction_id"] = pred_record_id
    res["persistence_status"] = "PERSISTED" if persisted else ("FAILED" if persistence_err else "SKIPPED")
    res["persistence_error"] = persistence_err
    res["farm_id"] = farm_id
    return res


@router.post("/feeding/recommend")
def calculate_feeding_recommendation(
    req: FeedingRecommendationRequest,
    db: Session = Depends(get_db),
    current_user: User = Depends(get_current_active_user),
):
    """
    Calculates explainable smart feeding recommendations with DO hypoxia cutoffs,
    thermal adjustments, and complete prediction provenance.
    """
    farm_id = resolve_and_verify_farm(current_user, db, req.farm_id, req.pond_id)
    try:
        res = SmartFeedingIntelligenceService.calculate_recommendation(
            biomass_kg=req.biomass_kg,
            doc=req.doc,
            temp_c=req.temp_c,
            do_mg_l=req.do_mg_l,
            ammonia_mg_l=req.ammonia_mg_l if req.ammonia_mg_l is not None else 0.02,
            uneaten_feed_detected=req.uneaten_feed_detected or False,
            feeding_response_score=req.feeding_response_score if req.feeding_response_score is not None else 8.5,
            pond_id=req.pond_id,
            is_simulated=req.is_simulated or False,
            farm_id=farm_id,
        )
    except Exception as e:
        logger.error("Feeding recommendation calculation failed: %s", sanitize_for_log(str(e)), exc_info=True)
        raise HTTPException(status_code=500, detail="Feeding recommendation calculation failed: Calculation error")

    persisted = False
    pred_record_id = None
    persistence_err = None

    if getattr(req, "persist", True):
        try:
            persisted_recs = PredictionStore.persist_envelope(
                db=db,
                envelope=res,
                prediction_type="SMART_FEEDING_RECOMMENDATION",
            )
            persisted = True
            pred_record_id = persisted_recs[0].prediction_id if persisted_recs else None
        except Exception as e:
            logger.error("Failed to persist feeding prediction: %s", sanitize_for_log(str(e)), exc_info=True)
            persistence_err = "STORAGE_ERROR: The prediction could not be saved."
            if getattr(req, "persist_mandatory", False):
                raise HTTPException(status_code=500, detail="Mandatory prediction persistence failed: STORAGE_ERROR")

    res["persisted"] = persisted
    res["prediction_id"] = pred_record_id
    res["persistence_status"] = "PERSISTED" if persisted else ("FAILED" if persistence_err else "SKIPPED")
    res["persistence_error"] = persistence_err
    res["farm_id"] = farm_id
    return res


@router.post("/growth/analyze")
def analyze_growth_and_biomass(
    req: GrowthAnalysisRequest,
    db: Session = Depends(get_db),
    current_user: User = Depends(get_current_active_user),
):
    """
    Executes Penaeus vannamei biological growth and biomass analytics:
    Calculates ABW, SGR, survival decay, FCR, and harvest projections with explicit data provenance.
    """
    farm_id = resolve_and_verify_farm(current_user, db, req.farm_id, req.pond_id)
    try:
        res = GrowthBiomassAnalyticsService.analyze_growth_and_biomass(
            doc=req.doc,
            stocked_pl=req.stocked_pl,
            observed_abw_g=req.observed_abw_g,
            observed_survival_pct=req.observed_survival_pct,
            cumulative_feed_kg=req.cumulative_feed_kg,
            water_temp_c=req.water_temp_c if req.water_temp_c is not None else 29.0,
            pond_id=req.pond_id,
            target_harvest_abw_g=req.target_harvest_abw_g or 25.0,
            is_simulated=req.is_simulated or False,
            farm_id=farm_id,
        )
    except Exception as e:
        logger.error("Growth analytics execution failed: %s", sanitize_for_log(str(e)), exc_info=True)
        raise HTTPException(status_code=500, detail="Growth analytics execution failed: Calculation error")

    persisted = False
    pred_record_id = None
    persistence_err = None

    if getattr(req, "persist", True):
        try:
            persisted_recs = PredictionStore.persist_envelope(
                db=db,
                envelope=res,
                prediction_type="GROWTH_BIOMASS_ANALYSIS",
            )
            persisted = True
            pred_record_id = persisted_recs[0].prediction_id if persisted_recs else None
        except Exception as e:
            logger.error("Failed to persist growth prediction: %s", sanitize_for_log(str(e)), exc_info=True)
            persistence_err = "STORAGE_ERROR: The prediction could not be saved."
            if getattr(req, "persist_mandatory", False):
                raise HTTPException(status_code=500, detail="Mandatory prediction persistence failed: STORAGE_ERROR")

    res["persisted"] = persisted
    res["prediction_id"] = pred_record_id
    res["persistence_status"] = "PERSISTED" if persisted else ("FAILED" if persistence_err else "SKIPPED")
    res["persistence_error"] = persistence_err
    res["farm_id"] = farm_id
    return res


# ---------------------------------------------------------------------------
# Phase 4D.3: Prediction Persistence & MLOps Monitoring Endpoints
# ---------------------------------------------------------------------------

class ObservationMatchingRequest(BaseModel):
    farm_id: Optional[int] = Field(None, description="Farm identifier; if omitted, resolved from pond or current user")
    pond_id: Optional[int] = Field(None)
    tolerance_minutes: Optional[int] = Field(30, ge=1, le=1440)
    allow_simulated: Optional[bool] = Field(False)


@router.get("/predictions")
def list_persisted_predictions(
    farm_id: Optional[int] = Query(None, description="Farm identifier"),
    pond_id: Optional[int] = Query(None, description="Pond identifier"),
    domain: Optional[str] = Query(None, description="Prediction domain (WATER_QUALITY, DISEASE_RISK, SMART_FEEDING, GROWTH_BIOMASS)"),
    horizon_hours: Optional[int] = Query(None, description="Forecast horizon in hours"),
    is_simulated: Optional[bool] = Query(None, description="Filter real vs simulated predictions"),
    skip: int = Query(0, ge=0),
    limit: int = Query(50, ge=1, le=200),
    db: Session = Depends(get_db),
    current_user: User = Depends(get_current_active_user),
):
    """
    Retrieves historical persisted predictions with complete provenance and tenancy isolation.
    """
    effective_farm_id = resolve_and_verify_farm(current_user, db, farm_id, pond_id)
    records, total = PredictionStore.query_predictions(
        db=db,
        farm_id=effective_farm_id,
        pond_id=pond_id,
        domain=domain,
        horizon_hours=horizon_hours,
        is_simulated=is_simulated,
        skip=skip,
        limit=limit,
    )
    items = []
    for r in records:
        items.append({
            "prediction_id": r.prediction_id,
            "farm_id": r.farm_id,
            "pond_id": r.pond_id,
            "domain": r.domain,
            "prediction_type": r.prediction_type,
            "model_id": r.model_id,
            "model_version": r.model_version,
            "training_dataset_version": r.training_dataset_version,
            "feature_schema_version": r.feature_schema_version,
            "prediction_timestamp": r.prediction_timestamp.isoformat() if r.prediction_timestamp else None,
            "target_timestamp": r.target_timestamp.isoformat() if r.target_timestamp else None,
            "forecast_horizon_hours": r.forecast_horizon_hours,
            "predicted_value": r.predicted_value,
            "unit": r.unit,
            "confidence_or_uncertainty": r.confidence_or_uncertainty,
            "data_quality_status": r.data_quality_status,
            "is_simulated": r.is_simulated,
            "safety_interlock_status": r.safety_interlock_status,
        })
    return {
        "status": "SUCCESS",
        "farm_id": effective_farm_id,
        "total": total,
        "skip": skip,
        "limit": limit,
        "predictions": items,
    }


@router.get("/predictions/{prediction_id}")
def get_prediction_record(
    prediction_id: str,
    farm_id: Optional[int] = Query(None),
    db: Session = Depends(get_db),
    current_user: User = Depends(get_current_active_user),
):
    """
    Retrieves a single prediction with its matched observations and complete audit trail.
    """
    effective_farm_id = resolve_and_verify_farm(current_user, db, farm_id)
    record = PredictionStore.get_prediction(db=db, prediction_id=prediction_id, farm_id=effective_farm_id)
    if not record:
        raise HTTPException(status_code=404, detail=f"Prediction '{prediction_id}' not found")

    matches_data = []
    for m in record.matches:
        matches_data.append({
            "id": m.id,
            "variable_name": m.variable_name,
            "predicted_numeric": m.predicted_numeric,
            "observed_numeric": m.observed_numeric,
            "unit": m.unit,
            "target_timestamp": m.target_timestamp.isoformat() if m.target_timestamp else None,
            "observed_timestamp": m.observed_timestamp.isoformat() if m.observed_timestamp else None,
            "time_difference_seconds": m.time_difference_seconds,
            "error_absolute": m.error_absolute,
            "error_signed": m.error_signed,
            "match_status": m.match_status,
            "is_simulated": m.is_simulated,
            "observation_ref": m.observation_ref,
        })

    return {
        "status": "SUCCESS",
        "prediction": {
            "prediction_id": record.prediction_id,
            "farm_id": record.farm_id,
            "pond_id": record.pond_id,
            "domain": record.domain,
            "prediction_type": record.prediction_type,
            "model_id": record.model_id,
            "model_version": record.model_version,
            "training_dataset_version": record.training_dataset_version,
            "feature_schema_version": record.feature_schema_version,
            "prediction_timestamp": record.prediction_timestamp.isoformat() if record.prediction_timestamp else None,
            "target_timestamp": record.target_timestamp.isoformat() if record.target_timestamp else None,
            "forecast_horizon_hours": record.forecast_horizon_hours,
            "predicted_value": record.predicted_value,
            "unit": record.unit,
            "confidence_or_uncertainty": record.confidence_or_uncertainty,
            "data_quality_status": record.data_quality_status,
            "is_simulated": record.is_simulated,
            "safety_interlock_status": record.safety_interlock_status,
            "input_data_refs": record.input_data_refs,
            "metadata_payload": record.metadata_payload,
            "created_at": record.created_at.isoformat() if record.created_at else None,
            "matches": matches_data,
        }
    }


@router.post("/monitoring/match-observations")
def trigger_observation_matching(
    req: ObservationMatchingRequest,
    db: Session = Depends(get_db),
    current_user: User = Depends(get_current_active_user),
):
    """
    Triggers observation matching for past water quality and growth predictions against recorded sensor telemetry.
    Rejects simulated telemetry when allow_simulated is False.
    """
    effective_farm_id = resolve_and_verify_farm(current_user, db, req.farm_id, req.pond_id)
    wq_matches = ObservationMatcher.match_water_quality_predictions(
        db=db,
        farm_id=effective_farm_id,
        pond_id=req.pond_id,
        tolerance_minutes=req.tolerance_minutes or 30,
        allow_simulated=req.allow_simulated or False,
    )
    growth_matches = ObservationMatcher.match_growth_predictions(
        db=db,
        farm_id=effective_farm_id,
        pond_id=req.pond_id,
        allow_simulated=req.allow_simulated or False,
    )
    return {
        "status": "SUCCESS",
        "farm_id": effective_farm_id,
        "total_new_matches": len(wq_matches) + len(growth_matches),
        "water_quality_matches": len(wq_matches),
        "growth_matches": len(growth_matches),
        "allow_simulated": req.allow_simulated or False,
    }


@router.get("/monitoring/performance")
def get_model_performance(
    domain: str = Query("WATER_QUALITY"),
    variable_name: str = Query("do"),
    forecast_horizon_hours: Optional[int] = Query(None),
    pond_id: Optional[int] = Query(None),
    is_simulated: Optional[bool] = Query(None),
    min_samples: int = Query(3, ge=1),
    farm_id: Optional[int] = Query(None),
    db: Session = Depends(get_db),
    current_user: User = Depends(get_current_active_user),
):
    """
    Calculates regression (MAE, RMSE, bias) across horizons and compares against persistence baseline.
    """
    effective_farm_id = resolve_and_verify_farm(current_user, db, farm_id, pond_id)
    if forecast_horizon_hours is None and domain.upper() == "WATER_QUALITY":
        return PerformanceEvaluator.evaluate_multi_horizon(
            db=db,
            farm_id=effective_farm_id,
            domain=domain,
            variable_name=variable_name,
            is_simulated=is_simulated,
            min_samples=min_samples,
        )
    else:
        return PerformanceEvaluator.evaluate_regression(
            db=db,
            farm_id=effective_farm_id,
            domain=domain,
            variable_name=variable_name,
            forecast_horizon_hours=forecast_horizon_hours,
            pond_id=pond_id,
            is_simulated=is_simulated,
            min_samples=min_samples,
        )


@router.get("/monitoring/drift")
def get_model_drift(
    model_id: str = Query("AQUAINTEL-PHYS-WQ-V2.0"),
    farm_id: Optional[int] = Query(None),
    ref_window_days: int = Query(14, ge=1, le=90),
    curr_window_days: int = Query(3, ge=1, le=30),
    allow_simulated: bool = Query(False),
    db: Session = Depends(get_db),
    current_user: User = Depends(get_current_active_user),
):
    """
    Screens incoming telemetry and prediction distributions for drift (PSI, KS-statistic, mean/variance shifts).
    """
    effective_farm_id = resolve_and_verify_farm(current_user, db, farm_id)
    feature_drift = DriftDetector.detect_feature_drift(
        db=db,
        model_id=model_id,
        farm_id=effective_farm_id,
        ref_window_days=ref_window_days,
        curr_window_days=curr_window_days,
        allow_simulated=allow_simulated,
    )
    pred_drift = DriftDetector.detect_prediction_drift(
        db=db,
        model_id=model_id,
        farm_id=effective_farm_id,
        ref_window_days=ref_window_days,
        curr_window_days=curr_window_days,
        allow_simulated=allow_simulated,
    )
    all_logs = feature_drift + pred_drift
    return {
        "status": "SUCCESS",
        "farm_id": effective_farm_id,
        "model_id": model_id,
        "feature_drift_events": len(feature_drift),
        "prediction_drift_events": len(pred_drift),
        "advisory_status": "MONITORING_ACTIVE",
        "drift_logs": [
            {
                "id": log.id,
                "metric_name": log.metric_name,
                "feature_name": log.feature_name,
                "drift_score": log.drift_score,
                "p_value": log.p_value,
                "alert_level": log.alert_level,
                "evaluated_at": log.evaluated_at.isoformat() if log.evaluated_at else None,
                "details": log.details,
            }
            for log in all_logs
        ]
    }


@router.get("/monitoring/alerts")
def get_drift_alerts(
    farm_id: Optional[int] = Query(None),
    model_id: Optional[str] = Query(None),
    alert_level: Optional[str] = Query(None),
    db: Session = Depends(get_db),
    current_user: User = Depends(get_current_active_user),
):
    """Retrieves active advisory model drift and degradation alerts."""
    effective_farm_id = resolve_and_verify_farm(current_user, db, farm_id)
    alerts = DriftDetector.get_active_alerts(
        db=db,
        farm_id=effective_farm_id,
        model_id=model_id,
        alert_level=alert_level,
    )
    return {
        "status": "SUCCESS",
        "farm_id": effective_farm_id,
        "total_active_alerts": len(alerts),
        "alerts": [
            {
                "id": a.id,
                "model_id": a.model_id,
                "domain": a.domain,
                "metric_name": a.metric_name,
                "feature_name": a.feature_name,
                "drift_score": a.drift_score,
                "p_value": a.p_value,
                "alert_level": a.alert_level,
                "details": a.details,
                "evaluated_at": a.evaluated_at.isoformat() if a.evaluated_at else None,
            }
            for a in alerts
        ]
    }


@router.get("/monitoring/summary")
def get_monitoring_summary(
    farm_id: Optional[int] = Query(None),
    db: Session = Depends(get_db),
    current_user: User = Depends(get_current_active_user),
):
    """
    Returns high-level MLOps and prediction monitoring overview for frontend and mobile dashboards.
    """
    effective_farm_id = resolve_and_verify_farm(current_user, db, farm_id)
    total_preds = db.query(PredictionRecord).filter(PredictionRecord.farm_id == effective_farm_id).count()
    real_preds = db.query(PredictionRecord).filter(PredictionRecord.farm_id == effective_farm_id, PredictionRecord.is_simulated == False).count()
    sim_preds = db.query(PredictionRecord).filter(PredictionRecord.farm_id == effective_farm_id, PredictionRecord.is_simulated == True).count()

    total_matches = db.query(PredictionObservationMatch).filter(PredictionObservationMatch.farm_id == effective_farm_id).count()
    active_alerts = db.query(ModelDriftLog).filter(
        ModelDriftLog.farm_id == effective_farm_id,
        ModelDriftLog.alert_level.in_(["WARNING", "CRITICAL"])
    ).count()

    domains = ["WATER_QUALITY", "DISEASE_RISK", "SMART_FEEDING", "GROWTH_BIOMASS"]
    domain_counts = {}
    for d in domains:
        domain_counts[d] = db.query(PredictionRecord).filter(
            PredictionRecord.farm_id == effective_farm_id,
            PredictionRecord.domain == d
        ).count()

    models = ModelRegistry.list_models(db=db)

    return {
        "status": "SUCCESS",
        "farm_id": effective_farm_id,
        "total_predictions": total_preds,
        "real_predictions": real_preds,
        "simulated_predictions": sim_preds,
        "total_matched_observations": total_matches,
        "active_drift_alerts_count": active_alerts,
        "predictions_by_domain": domain_counts,
        "models": models,
        "calibration_status": "UNCALIBRATED_EXPERIMENTAL_ESTIMATE",
        "governance_notice": (
            "Predictions and drift metrics are strictly advisory. Actuator motor energization is governed "
            "by authoritative Phase 4C safety gates (4.5 mg/L DO feeding lockout). Automated model deployment or retirement is prohibited."
        ),
        "timestamp": datetime.now(timezone.utc).isoformat(),
    }

