"""
AquaIntel — Phase 4D.4 Continuous Learning, Active Learning & MLOps Governance Router
Exposes authenticated, tenant-isolated, role-restricted endpoints for:
- Dataset Ingestion, Validation, Quality Reports & Versioning
- Verified Feedback Submission, Review, Verification & Rejection
- Active Learning Selection, Queue Inspection & Human Review
- Retraining Trigger Policies & Durable Training Job Orchestration
- Independent Model Evaluation & Champion-Challenger Comparison
- Model Governance Approvals, Isolated Test Promotion, Rollback & Shadow Inference
"""

import logging
import os
from datetime import datetime, timezone
from pathlib import Path
from typing import Any, Dict, List, Optional

from fastapi import APIRouter, Depends, HTTPException, Query, status
from pydantic import BaseModel, Field
from sqlalchemy import desc
from sqlalchemy.orm import Session

from ..config import settings as app_settings
from ..core.datetime_utils import sanitize_for_log
from ..core.security import (
    get_current_active_user,
    has_platform_admin_authority,
    is_demo_identity,
    require_platform_admin,
    require_roles,
    resolve_mlops_farm,
)
from ..database import get_db
from ..models import (
    ActiveLearningCandidateRecord,
    DatasetQualityReportRecord,
    DatasetVersionRecord,
    Farm,
    ModelApprovalRecord,
    ModelArtifactRecord,
    ModelEvaluationRecord,
    ModelPromotionRecord,
    TrainingJobRecord,
    TrainingTrialRecord,
    User,
    VerifiedFeedbackRecord,
)

from ai.data_ops import (
    DatasetIngestionEngine,
    DatasetIngestionError,
    DatasetIntegrityError,
    DataQualityEngine,
    UnsafeFileError,
)
from ai.evaluation import ChampionChallengerEvaluator, IndependentModelEvaluator
from ai.governance import GovernanceViolationError, ModelGovernanceService
from ai.inference.shadow_runner import ShadowInferenceService
from ai.learning import ActiveLearningEngine, VerifiedFeedbackService
from ai.registry.dataset_registry import DatasetRegistry
from ai.registry.model_registry import ModelRegistry
from ai.training.artifact_manager import ArtifactIntegrityError
from ai.training.orchestrator import ConcurrencyLimitExceededError, TrainingOrchestrator
from ai.training.triggers import RetrainingTriggerEngine

mlops_logger = logging.getLogger("aquaintel.mlops")
router = APIRouter(prefix="/ai/mlops", tags=["AI MLOps & Continuous Learning"])


def _block_demo_mutation(current_user: User, action_desc: str) -> None:
    if is_demo_identity(current_user):
        raise HTTPException(
            status_code=status.HTTP_403_FORBIDDEN,
            detail=f"Demo user cannot {action_desc}. Authenticate with an authorized farm account.",
        )


def _reject_demo_commercial_scope(current_user: User, farm_id: Optional[int], resource_desc: str) -> None:
    if is_demo_identity(current_user) and farm_id is not None:
        raise HTTPException(
            status_code=status.HTTP_403_FORBIDDEN,
            detail=f"Demo viewer cannot access commercial {resource_desc} for farm {farm_id}.",
        )


def _log_mlops(event: str, **fields: Any) -> None:
    safe_kv = {k: sanitize_for_log(v) for k, v in fields.items() if v is not None}
    mlops_logger.info("MLOPS_EVENT event=%s details=%s", event, safe_kv)


# ==============================================================================
# Pydantic Request Schemas
# ==============================================================================

class DatasetIngestRequest(BaseModel):
    dataset_id: str = Field(..., min_length=2, max_length=64)
    dataset_name: str = Field(..., min_length=2, max_length=150)
    domain: str = Field(...)
    version: str = Field(..., min_length=1, max_length=32)
    file_format: str = Field(..., description="csv, json, jsonl, parquet, image_manifest")
    content_text: str = Field(..., min_length=2, max_length=5_000_000)
    filename: Optional[str] = Field(None, max_length=120)
    provenance_classification: str = Field(...)
    farm_id: Optional[int] = None
    pond_id: Optional[int] = None
    source: Optional[str] = None
    source_reference: Optional[str] = None
    license_name: Optional[str] = None
    acquisition_date: Optional[str] = None
    species: Optional[str] = "Litopenaeus vannamei"
    geographic_region: Optional[str] = None
    collection_methodology: Optional[str] = None
    measurement_units: Optional[Dict[str, str]] = None
    feature_schema_version: str = "1.0.0"
    label_schema_version: str = "1.0.0"


class DatasetValidateRequest(BaseModel):
    create_clean_version: bool = False


class FeedbackSubmitRequest(BaseModel):
    farm_id: Optional[int] = None
    pond_id: Optional[int] = None
    prediction_id: Optional[str] = None
    feedback_type: str
    label_value: Dict[str, Any]
    observation_timestamp: Optional[datetime] = None
    verification_method: str
    label_source: str
    provenance: str
    observation_ref: Optional[str] = None
    domain: Optional[str] = None
    is_simulated: bool = False
    notes: Optional[str] = None


class FeedbackTransitionRequest(BaseModel):
    notes: Optional[str] = None
    updated_label_value: Optional[Dict[str, Any]] = None
    verification_method: Optional[str] = None


class ActiveLearningSelectRequest(BaseModel):
    farm_id: Optional[int] = None
    domain: str = "DISEASE_RISK"
    strategies: Optional[List[str]] = None
    review_budget: int = Field(10, ge=1, le=50)
    max_per_class: int = Field(4, ge=1, le=20)
    allow_simulated: bool = False


class ActiveLearningReviewRequest(BaseModel):
    verified_label: Dict[str, Any]
    verification_method: str
    label_source: str
    provenance: str = "EXPERT_ANNOTATED"
    dismiss: bool = False
    notes: Optional[str] = None


class TriggerEvaluateRequest(BaseModel):
    farm_id: Optional[int] = None
    domain: str
    dataset_version_id: str
    trigger_type: str = "MANUAL_AUTHORIZED"
    feature_schema_version: str = "1.0.0"
    force_retrain: bool = False
    allow_synthetic_in_tests: bool = False


class TrainingJobSubmitRequest(BaseModel):
    farm_id: Optional[int] = None
    pond_id: Optional[int] = None
    domain: str
    dataset_version_id: str
    training_config: Dict[str, Any]
    hpo_config: Optional[Dict[str, Any]] = None
    base_model_id: Optional[str] = None
    base_model_version: Optional[str] = None
    feature_schema_version: str = "1.0.0"
    random_seed: int = 42
    idempotency_key: Optional[str] = None
    execute_immediately: bool = False


class EvaluationRunRequest(BaseModel):
    farm_id: Optional[int] = None
    model_id: str
    model_version: str
    dataset_version_id: str
    target_column: str
    allow_synthetic: bool = False
    min_samples: int = Field(5, ge=1, le=1000)


class ChampionChallengerCompareRequest(BaseModel):
    farm_id: Optional[int] = None
    domain: str
    challenger_evaluation_id: str
    champion_evaluation_id: Optional[str] = None


class GovernanceApprovalRequest(BaseModel):
    model_version: str
    rationale: str = Field(..., min_length=5)
    evaluation_id: Optional[str] = None


class GovernanceDecisionRequest(BaseModel):
    model_version: str
    decision: str = Field(..., description="APPROVED, REJECTED, or REVOKED")
    rationale: str = Field(..., min_length=5)
    evaluation_id: Optional[str] = None


class PromotionRequest(BaseModel):
    domain: str
    target_model_id: str
    target_model_version: str
    environment: str = "TEST_ISOLATED"
    reason: str = Field(..., min_length=5)
    expected_feature_schema_version: Optional[str] = None
    farm_id: Optional[int] = None


class RollbackRequest(BaseModel):
    domain: str
    environment: str = "TEST_ISOLATED"
    reason: str = Field(..., min_length=5)
    farm_id: Optional[int] = None


class ShadowInferenceRequest(BaseModel):
    model_id: str
    model_version: str
    farm_id: Optional[int] = None
    pond_id: int
    input_features: Dict[str, Any]
    shadow_enabled: bool = False


# ==============================================================================
# Overview Endpoint
# ==============================================================================

@router.get("/overview")
def get_mlops_overview(
    farm_id: Optional[int] = Query(None),
    db: Session = Depends(get_db),
    current_user: User = Depends(get_current_active_user),
):
    """Returns tenant-scoped MLOps overview across datasets, jobs, feedback, active learning, and governance."""
    if is_demo_identity(current_user):
        _reject_demo_commercial_scope(current_user, farm_id, "MLOps overview")
        demo_models = ModelRegistry.list_models(db=None, is_demo_user=True)
        exp_models = [m for m in demo_models if m["lifecycle_status"] in {"DEVELOPMENT", "EXPERIMENTAL", "TRAINED", "CANDIDATE", "EVALUATED"}]
        app_models = [m for m in demo_models if m["lifecycle_status"] in {"APPROVED", "DEPLOYED"}]
        return {
            "status": "SUCCESS",
            "farm_id": None,
            "is_demo_sandbox": True,
            "counts": {
                "registered_datasets": len(DatasetRegistry.list_datasets()),
                "managed_dataset_versions": 0,
                "eligible_datasets": 0,
                "active_training_jobs": 0,
                "completed_training_jobs": 0,
                "pending_feedback": 0,
                "pending_active_learning_candidates": 0,
                "experimental_models": len(exp_models),
                "approved_models": len(app_models),
            },
            "models": demo_models,
            "shadow_inference_enabled_by_default": ShadowInferenceService.DEFAULT_ENABLED,
            "automated_retraining_scheduling_enabled": RetrainingTriggerEngine.DEFAULT_POLICY["automated_scheduling_enabled"],
            "governance_notice": "Demo sandbox overview only. Commercial farm datasets, jobs, and governance records remain isolated.",
            "timestamp": datetime.now(timezone.utc).isoformat(),
        }

    effective_farm_id = resolve_mlops_farm(current_user, db, farm_id, require_explicit_farm_for_admin=True)

    datasets = db.query(DatasetVersionRecord).filter(
        (DatasetVersionRecord.farm_id == effective_farm_id) | (DatasetVersionRecord.farm_id.is_(None))
    ).all()
    eligible_ds = [d for d in datasets if d.training_eligible]
    jobs = db.query(TrainingJobRecord).filter(TrainingJobRecord.farm_id == effective_farm_id).all()
    pending_fb = db.query(VerifiedFeedbackRecord).filter(
        VerifiedFeedbackRecord.farm_id == effective_farm_id,
        VerifiedFeedbackRecord.verification_status.in_(["PENDING", "UNDER_REVIEW"]),
    ).count()
    pending_al = db.query(ActiveLearningCandidateRecord).filter(
        ActiveLearningCandidateRecord.farm_id == effective_farm_id,
        ActiveLearningCandidateRecord.review_status == "PENDING",
    ).count()

    models = ModelRegistry.list_models(db=db, farm_id=effective_farm_id, is_demo_user=False)
    exp_models = [m for m in models if m["lifecycle_status"] in {"DEVELOPMENT", "EXPERIMENTAL", "TRAINED", "CANDIDATE", "EVALUATED"}]
    app_models = [m for m in models if m["lifecycle_status"] in {"APPROVED", "DEPLOYED"}]

    return {
        "status": "SUCCESS",
        "farm_id": effective_farm_id,
        "counts": {
            "registered_datasets": len(datasets) + len(DatasetRegistry.list_datasets()),
            "managed_dataset_versions": len(datasets),
            "eligible_datasets": len(eligible_ds),
            "active_training_jobs": sum(1 for j in jobs if j.status in {"QUEUED", "VALIDATING_DATA", "PREPARING_FEATURES", "TRAINING", "EVALUATING", "REGISTERING_CANDIDATE"}),
            "completed_training_jobs": sum(1 for j in jobs if j.status == "COMPLETED"),
            "pending_feedback": pending_fb,
            "pending_active_learning_candidates": pending_al,
            "experimental_models": len(exp_models),
            "approved_models": len(app_models),
        },
        "models": models,
        "shadow_inference_enabled_by_default": ShadowInferenceService.DEFAULT_ENABLED,
        "automated_retraining_scheduling_enabled": RetrainingTriggerEngine.DEFAULT_POLICY["automated_scheduling_enabled"],
        "governance_notice": "Automated retraining produces evaluated candidates only. Platform ADMIN approval is required; auto-deployment to production is disabled.",
        "timestamp": datetime.now(timezone.utc).isoformat(),
    }


# ==============================================================================
# Dataset Management Endpoints
# ==============================================================================

@router.get("/datasets")
def list_dataset_versions(
    farm_id: Optional[int] = Query(None),
    domain: Optional[str] = Query(None),
    skip: int = Query(0, ge=0),
    limit: int = Query(50, ge=1, le=100),
    db: Session = Depends(get_db),
    current_user: User = Depends(get_current_active_user),
):
    if is_demo_identity(current_user):
        _reject_demo_commercial_scope(current_user, farm_id, "datasets")
        return {"status": "SUCCESS", "farm_id": None, "is_demo_sandbox": True, "total": 0, "datasets": []}

    effective_farm_id = resolve_mlops_farm(current_user, db, farm_id, require_explicit_farm_for_admin=True)
    q = db.query(DatasetVersionRecord).filter(
        (DatasetVersionRecord.farm_id == effective_farm_id) | (DatasetVersionRecord.farm_id.is_(None))
    )
    if domain:
        q = q.filter(DatasetVersionRecord.domain == domain.upper())

    total = q.count()
    items = q.order_by(desc(DatasetVersionRecord.created_at)).offset(skip).limit(limit).all()
    return {
        "status": "SUCCESS",
        "farm_id": effective_farm_id,
        "total": total,
        "datasets": [
            {
                "version_id": d.version_id,
                "dataset_id": d.dataset_id,
                "dataset_name": d.dataset_name,
                "domain": d.domain,
                "version": d.version,
                "parent_version": d.parent_version,
                "farm_id": d.farm_id,
                "source": d.source,
                "license": d.license,
                "species": d.species,
                "sample_count": d.sample_count,
                "provenance_classification": d.provenance_classification,
                "is_synthetic": d.is_synthetic,
                "source_checksum": d.source_checksum,
                "output_checksum": d.output_checksum,
                "feature_schema_version": d.feature_schema_version,
                "data_quality_status": d.data_quality_status,
                "approval_status": d.approval_status,
                "training_eligible": d.training_eligible,
                "created_at": d.created_at.isoformat() if d.created_at else None,
            }
            for d in items
        ],
    }


@router.post("/datasets/ingest", status_code=status.HTTP_201_CREATED)
def ingest_dataset_version(
    req: DatasetIngestRequest,
    db: Session = Depends(get_db),
    current_user: User = Depends(require_roles(["ADMIN", "FARM_MANAGER"])),
):
    _block_demo_mutation(current_user, "ingest managed datasets")
    effective_farm_id = resolve_mlops_farm(current_user, db, req.farm_id, req.pond_id)
    try:
        storage_root = None
        if os.getenv("AQUAINTEL_TEST_MODE") == "1":
            import tempfile
            storage_root = Path(tempfile.gettempdir()) / "aquaintel_test_managed_data"

        rec, _, image_audit = DatasetIngestionEngine.ingest_dataset(
            db=db,
            dataset_id=req.dataset_id,
            dataset_name=req.dataset_name,
            domain=req.domain,
            version=req.version,
            raw_bytes=req.content_text.encode("utf-8"),
            file_format=req.file_format,
            provenance_classification=req.provenance_classification,
            creator_identity=current_user.username,
            farm_id=effective_farm_id,
            pond_id=req.pond_id,
            source=req.source,
            source_reference=req.source_reference,
            license_name=req.license_name,
            acquisition_date=req.acquisition_date,
            species=req.species,
            geographic_region=req.geographic_region,
            collection_methodology=req.collection_methodology,
            measurement_units=req.measurement_units,
            feature_schema_version=req.feature_schema_version,
            label_schema_version=req.label_schema_version,
            filename=req.filename,
            storage_root=storage_root,
        )
        _log_mlops("dataset_ingestion", version_id=rec.version_id, farm_id=effective_farm_id, user=current_user.username)
        cfg = rec.transformation_config if isinstance(rec.transformation_config, dict) else {}
        return {
            "status": "INGESTED",
            "version_id": rec.version_id,
            "checksum": rec.output_checksum,
            "sample_count": rec.sample_count,
            "approval_status": rec.approval_status,
            "is_synthetic": rec.is_synthetic,
            "file_format": cfg.get("resolved_format"),
            "serialization_format": cfg.get("serialization_format"),
            "stored_filename": cfg.get("stored_filename"),
            "image_manifest_audit": image_audit,
        }
    except UnsafeFileError as ue:
        _log_mlops("resource_limit_or_safety_violation", reason=str(ue), farm_id=effective_farm_id)
        raise HTTPException(status_code=400, detail=sanitize_for_log(str(ue)))
    except DatasetIngestionError as de:
        raise HTTPException(status_code=400, detail=sanitize_for_log(str(de)))


@router.get("/datasets/{dataset_id}/versions")
def get_dataset_versions(
    dataset_id: str,
    farm_id: Optional[int] = Query(None),
    db: Session = Depends(get_db),
    current_user: User = Depends(get_current_active_user),
):
    if is_demo_identity(current_user):
        raise HTTPException(
            status_code=status.HTTP_403_FORBIDDEN,
            detail="Demo viewer cannot inspect commercial dataset versions.",
        )
    effective_farm_id = resolve_mlops_farm(current_user, db, farm_id, require_explicit_farm_for_admin=True)
    versions = DatasetRegistry.list_dataset_versions(dataset_id, db=db, farm_id=effective_farm_id, is_demo_user=False)
    if not versions:
        raise HTTPException(status_code=404, detail=f"No versions found for dataset '{dataset_id}'.")
    return {"status": "SUCCESS", "dataset_id": dataset_id, "versions": versions}


@router.post("/datasets/{version_id}/validate")
def validate_dataset_version(
    version_id: str,
    req: DatasetValidateRequest = DatasetValidateRequest(),
    db: Session = Depends(get_db),
    current_user: User = Depends(require_roles(["ADMIN", "FARM_MANAGER"])),
):
    _block_demo_mutation(current_user, "validate datasets")
    ds_rec = db.query(DatasetVersionRecord).filter(DatasetVersionRecord.version_id == version_id).first()
    if not ds_rec:
        raise HTTPException(status_code=404, detail="Dataset version not found.")
    if ds_rec.farm_id is None:
        if not has_platform_admin_authority(current_user):
            raise HTTPException(status_code=403, detail="Platform administrator authority required to validate global datasets.")
    else:
        resolve_mlops_farm(current_user, db, ds_rec.farm_id)

    try:
        storage_root = None
        if os.getenv("AQUAINTEL_TEST_MODE") == "1":
            import tempfile
            storage_root = Path(tempfile.gettempdir()) / "aquaintel_test_managed_data"
        rep, clean_child = DataQualityEngine.validate_and_record(
            db=db,
            version_id=version_id,
            create_clean_version=req.create_clean_version,
            creator_identity=current_user.username,
            storage_root=storage_root,
        )
        return {
            "status": "VALIDATED",
            "report_id": rep.report_id,
            "version_id": version_id,
            "total_samples": rep.total_samples,
            "valid_samples": rep.valid_samples,
            "invalid_samples": rep.invalid_samples,
            "scientific_stress_preserved_count": rep.scientific_stress_preserved_count,
            "training_eligible": rep.training_eligible,
            "rejection_reasons": rep.rejection_reasons,
            "clean_child_version_id": clean_child.version_id if clean_child else None,
        }
    except DatasetIntegrityError as die:
        _log_mlops("dataset_integrity_failure", version_id=version_id, err=str(die))
        raise HTTPException(status_code=400, detail=sanitize_for_log(str(die)))
    except Exception as e:
        _log_mlops("dataset_validation_failed", version_id=version_id, err=str(e))
        raise HTTPException(status_code=400, detail="Dataset validation failed due to malformed or missing input.")


@router.get("/datasets/{version_id}/quality-report")
def get_version_quality_report(
    version_id: str,
    db: Session = Depends(get_db),
    current_user: User = Depends(get_current_active_user),
):
    if is_demo_identity(current_user):
        raise HTTPException(status_code=403, detail="Demo user cannot access commercial quality reports.")
    ds_rec = db.query(DatasetVersionRecord).filter(DatasetVersionRecord.version_id == version_id).first()
    if not ds_rec:
        raise HTTPException(status_code=404, detail="Dataset version not found.")
    if ds_rec.farm_id is not None:
        resolve_mlops_farm(current_user, db, ds_rec.farm_id)
    elif not has_platform_admin_authority(current_user) and current_user.farm_id is None:
        raise HTTPException(status_code=403, detail="Authorized farm or platform administrator scope required.")

    rep = db.query(DatasetQualityReportRecord).filter(
        DatasetQualityReportRecord.version_id == version_id
    ).order_by(desc(DatasetQualityReportRecord.created_at)).first()
    if not rep:
        raise HTTPException(status_code=404, detail="Quality report not yet generated for this dataset version.")
    return {"status": "SUCCESS", "report_id": rep.report_id, "version_id": version_id, "report": rep.report_payload}


@router.post("/datasets/{version_id}/approve")
def approve_dataset_version(
    version_id: str,
    db: Session = Depends(get_db),
    current_user: User = Depends(require_platform_admin),
):
    """Platform ADMIN endpoint approving a non-synthetic validated dataset version for training."""
    ds_rec = db.query(DatasetVersionRecord).filter(DatasetVersionRecord.version_id == version_id).first()
    if not ds_rec:
        raise HTTPException(status_code=404, detail="Dataset version not found.")
    if ds_rec.is_synthetic:
        raise HTTPException(status_code=400, detail="Synthetic datasets cannot be approved for commercial training.")
    if ds_rec.data_quality_status not in {"PASSED", "PASSED_WITH_WARNINGS"}:
        raise HTTPException(status_code=400, detail=f"Dataset quality status is '{ds_rec.data_quality_status}'; validate first.")

    ds_rec.approval_status = "APPROVED"
    db.commit()
    return {"status": "APPROVED", "version_id": version_id, "approved_by": current_user.username}


# ==============================================================================
# Verified Feedback Endpoints
# ==============================================================================

@router.post("/feedback", status_code=status.HTTP_201_CREATED)
def submit_feedback(
    req: FeedbackSubmitRequest,
    db: Session = Depends(get_db),
    current_user: User = Depends(require_roles(["ADMIN", "FARM_MANAGER", "OPERATOR"])),
):
    _block_demo_mutation(current_user, "submit verified field feedback")
    effective_farm_id = resolve_mlops_farm(current_user, db, req.farm_id, req.pond_id)
    try:
        rec = VerifiedFeedbackService.submit_feedback(
            db=db,
            farm_id=effective_farm_id,
            feedback_type=req.feedback_type,
            label_value=req.label_value,
            observation_timestamp=req.observation_timestamp or datetime.now(timezone.utc),
            verification_method=req.verification_method,
            label_source=req.label_source,
            provenance=req.provenance,
            submitted_by=current_user.username,
            pond_id=req.pond_id,
            prediction_id=req.prediction_id,
            observation_ref=req.observation_ref,
            domain=req.domain,
            is_simulated=req.is_simulated,
            notes=req.notes,
        )
        return {
            "status": "SUBMITTED",
            "feedback_id": rec.feedback_id,
            "verification_status": rec.verification_status,
            "training_eligible": rec.training_eligible,
        }
    except (ValueError, PermissionError) as e:
        raise HTTPException(status_code=400, detail=sanitize_for_log(str(e)))


@router.get("/feedback")
def list_feedback(
    farm_id: Optional[int] = Query(None),
    domain: Optional[str] = Query(None),
    verification_status: Optional[str] = Query(None),
    training_eligible_only: bool = Query(False),
    skip: int = Query(0, ge=0),
    limit: int = Query(50, ge=1, le=100),
    db: Session = Depends(get_db),
    current_user: User = Depends(get_current_active_user),
):
    if is_demo_identity(current_user):
        _reject_demo_commercial_scope(current_user, farm_id, "feedback records")
        return {"status": "SUCCESS", "farm_id": None, "is_demo_sandbox": True, "total": 0, "feedback": []}

    effective_farm_id = resolve_mlops_farm(current_user, db, farm_id, require_explicit_farm_for_admin=True)
    items, total = VerifiedFeedbackService.list_feedback(
        db=db,
        farm_id=effective_farm_id,
        domain=domain,
        verification_status=verification_status,
        training_eligible_only=training_eligible_only,
        skip=skip,
        limit=limit,
    )
    return {
        "status": "SUCCESS",
        "farm_id": effective_farm_id,
        "total": total,
        "feedback": [
            {
                "feedback_id": f.feedback_id,
                "prediction_id": f.prediction_id,
                "farm_id": f.farm_id,
                "pond_id": f.pond_id,
                "domain": f.domain,
                "feedback_type": f.feedback_type,
                "verification_method": f.verification_method,
                "verification_status": f.verification_status,
                "training_eligible": f.training_eligible,
                "provenance": f.provenance,
                "label_value": f.label_value,
                "revision_number": f.revision_number,
                "observation_timestamp": f.observation_timestamp.isoformat() if f.observation_timestamp else None,
            }
            for f in items
        ],
    }


@router.post("/feedback/{feedback_id}/review")
def start_feedback_review(
    feedback_id: str,
    farm_id: Optional[int] = Query(None),
    req: FeedbackTransitionRequest = FeedbackTransitionRequest(),
    db: Session = Depends(get_db),
    current_user: User = Depends(require_roles(["ADMIN", "FARM_MANAGER"])),
):
    _block_demo_mutation(current_user, "review feedback")
    effective_farm_id = resolve_mlops_farm(current_user, db, requested_farm_id=farm_id, require_explicit_farm_for_admin=True)
    try:
        rec = VerifiedFeedbackService.transition_feedback(
            db=db,
            feedback_id=feedback_id,
            farm_id=effective_farm_id,
            target_status="UNDER_REVIEW",
            reviewer_identity=current_user.username,
            notes=req.notes,
        )
        return {"status": rec.verification_status, "feedback_id": rec.feedback_id}
    except LookupError as le:
        raise HTTPException(status_code=404, detail=str(le))
    except ValueError as ve:
        raise HTTPException(status_code=400, detail=str(ve))


@router.post("/feedback/{feedback_id}/verify")
def verify_feedback(
    feedback_id: str,
    farm_id: Optional[int] = Query(None),
    req: FeedbackTransitionRequest = FeedbackTransitionRequest(),
    db: Session = Depends(get_db),
    current_user: User = Depends(require_roles(["ADMIN", "FARM_MANAGER"])),
):
    _block_demo_mutation(current_user, "verify feedback")
    effective_farm_id = resolve_mlops_farm(current_user, db, requested_farm_id=farm_id, require_explicit_farm_for_admin=True)
    try:
        rec = VerifiedFeedbackService.transition_feedback(
            db=db,
            feedback_id=feedback_id,
            farm_id=effective_farm_id,
            target_status="VERIFIED",
            reviewer_identity=current_user.username,
            notes=req.notes,
            updated_label_value=req.updated_label_value,
            verification_method=req.verification_method,
        )
        _log_mlops("feedback_verified", feedback_id=rec.feedback_id, eligible=rec.training_eligible, reviewer=current_user.username)
        return {
            "status": rec.verification_status,
            "feedback_id": rec.feedback_id,
            "training_eligible": rec.training_eligible,
            "revision_number": rec.revision_number,
        }
    except LookupError as le:
        raise HTTPException(status_code=404, detail=str(le))
    except ValueError as ve:
        raise HTTPException(status_code=400, detail=str(ve))


@router.post("/feedback/{feedback_id}/reject")
def reject_feedback(
    feedback_id: str,
    farm_id: Optional[int] = Query(None),
    req: FeedbackTransitionRequest = FeedbackTransitionRequest(),
    db: Session = Depends(get_db),
    current_user: User = Depends(require_roles(["ADMIN", "FARM_MANAGER"])),
):
    _block_demo_mutation(current_user, "reject feedback")
    effective_farm_id = resolve_mlops_farm(current_user, db, requested_farm_id=farm_id, require_explicit_farm_for_admin=True)
    try:
        rec = VerifiedFeedbackService.transition_feedback(
            db=db,
            feedback_id=feedback_id,
            farm_id=effective_farm_id,
            target_status="REJECTED",
            reviewer_identity=current_user.username,
            notes=req.notes,
        )
        return {"status": rec.verification_status, "feedback_id": rec.feedback_id}
    except LookupError as le:
        raise HTTPException(status_code=404, detail=str(le))
    except ValueError as ve:
        raise HTTPException(status_code=400, detail=str(ve))


# ==============================================================================
# Active Learning Endpoints
# ==============================================================================

@router.post("/active-learning/select")
def select_active_learning_candidates(
    req: ActiveLearningSelectRequest,
    db: Session = Depends(get_db),
    current_user: User = Depends(require_roles(["ADMIN", "FARM_MANAGER"])),
):
    _block_demo_mutation(current_user, "select active learning candidates")
    effective_farm_id = resolve_mlops_farm(current_user, db, req.farm_id)
    cands = ActiveLearningEngine.select_candidates(
        db=db,
        farm_id=effective_farm_id,
        domain=req.domain,
        strategies=req.strategies,
        review_budget=req.review_budget,
        max_per_class=req.max_per_class,
        allow_simulated=req.allow_simulated,
    )
    _log_mlops("active_learning_selected", farm_id=effective_farm_id, domain=req.domain, count=len(cands))
    return {
        "status": "SUCCESS",
        "selected_count": len(cands),
        "candidates": [
            {
                "candidate_id": c.candidate_id,
                "domain": c.domain,
                "selection_strategy": c.selection_strategy,
                "selection_score": c.selection_score,
                "uncertainty_classification": c.uncertainty_classification,
                "review_priority": c.review_priority,
                "review_status": c.review_status,
                "selection_reason": c.selection_reason,
            }
            for c in cands
        ],
    }


@router.get("/active-learning/candidates")
def list_active_learning_candidates(
    farm_id: Optional[int] = Query(None),
    domain: Optional[str] = Query(None),
    review_status: Optional[str] = Query(None),
    skip: int = Query(0, ge=0),
    limit: int = Query(50, ge=1, le=100),
    db: Session = Depends(get_db),
    current_user: User = Depends(get_current_active_user),
):
    if is_demo_identity(current_user):
        _reject_demo_commercial_scope(current_user, farm_id, "active learning candidates")
        return {"status": "SUCCESS", "farm_id": None, "is_demo_sandbox": True, "total": 0, "candidates": []}

    effective_farm_id = resolve_mlops_farm(current_user, db, farm_id, require_explicit_farm_for_admin=True)
    q = db.query(ActiveLearningCandidateRecord).filter(
        ActiveLearningCandidateRecord.farm_id == effective_farm_id
    )
    if domain:
        q = q.filter(ActiveLearningCandidateRecord.domain == domain.upper())
    if review_status:
        q = q.filter(ActiveLearningCandidateRecord.review_status == review_status.upper())

    total = q.count()
    items = q.order_by(desc(ActiveLearningCandidateRecord.review_priority)).offset(skip).limit(limit).all()
    return {
        "status": "SUCCESS",
        "farm_id": effective_farm_id,
        "total": total,
        "candidates": [
            {
                "candidate_id": c.candidate_id,
                "domain": c.domain,
                "model_id": c.model_id,
                "model_version": c.model_version,
                "pond_id": c.pond_id,
                "selection_strategy": c.selection_strategy,
                "selection_score": c.selection_score,
                "selection_reason": c.selection_reason,
                "uncertainty_classification": c.uncertainty_classification,
                "review_priority": c.review_priority,
                "review_status": c.review_status,
                "predicted_summary": c.predicted_summary,
                "feedback_id": c.feedback_id,
                "created_at": c.created_at.isoformat() if c.created_at else None,
            }
            for c in items
        ],
    }


@router.get("/active-learning/candidates/{candidate_id}")
def get_active_learning_candidate(
    candidate_id: str,
    farm_id: Optional[int] = Query(None),
    db: Session = Depends(get_db),
    current_user: User = Depends(get_current_active_user),
):
    if is_demo_identity(current_user):
        raise HTTPException(status_code=403, detail="Demo viewer cannot access commercial active learning candidates.")
    effective_farm_id = resolve_mlops_farm(current_user, db, farm_id, require_explicit_farm_for_admin=True)
    c = db.query(ActiveLearningCandidateRecord).filter(
        ActiveLearningCandidateRecord.candidate_id == candidate_id,
        ActiveLearningCandidateRecord.farm_id == effective_farm_id,
    ).first()
    if not c:
        raise HTTPException(status_code=404, detail="Active learning candidate not found.")
    return {
        "status": "SUCCESS",
        "candidate": {
            "candidate_id": c.candidate_id,
            "domain": c.domain,
            "model_id": c.model_id,
            "model_version": c.model_version,
            "observation_ref": c.observation_ref,
            "prediction_id": c.prediction_id,
            "selection_strategy": c.selection_strategy,
            "selection_score": c.selection_score,
            "selection_reason": c.selection_reason,
            "uncertainty_classification": c.uncertainty_classification,
            "review_priority": c.review_priority,
            "review_status": c.review_status,
            "feature_snapshot": c.feature_snapshot,
            "verified_label": c.verified_label,
            "feedback_id": c.feedback_id,
        },
    }


@router.post("/active-learning/candidates/{candidate_id}/review")
def submit_active_learning_review(
    candidate_id: str,
    req: ActiveLearningReviewRequest,
    farm_id: Optional[int] = Query(None),
    db: Session = Depends(get_db),
    current_user: User = Depends(require_roles(["ADMIN", "FARM_MANAGER"])),
):
    _block_demo_mutation(current_user, "submit active learning reviews")
    effective_farm_id = resolve_mlops_farm(current_user, db, requested_farm_id=farm_id, require_explicit_farm_for_admin=True)
    try:
        cand, fb = ActiveLearningEngine.submit_human_review(
            db=db,
            candidate_id=candidate_id,
            farm_id=effective_farm_id,
            reviewer_identity=current_user.username,
            verified_label=req.verified_label,
            verification_method=req.verification_method,
            label_source=req.label_source,
            provenance=req.provenance,
            dismiss=req.dismiss,
            notes=req.notes,
        )
        return {
            "status": cand.review_status,
            "candidate_id": cand.candidate_id,
            "feedback_id": fb.feedback_id if fb else None,
            "training_eligible": fb.training_eligible if fb else False,
        }
    except LookupError as le:
        raise HTTPException(status_code=404, detail=str(le))
    except (ValueError, PermissionError) as ve:
        raise HTTPException(status_code=400, detail=str(ve))


@router.get("/active-learning/progress")
def get_active_learning_progress(
    farm_id: Optional[int] = Query(None),
    db: Session = Depends(get_db),
    current_user: User = Depends(get_current_active_user),
):
    if is_demo_identity(current_user):
        _reject_demo_commercial_scope(current_user, farm_id, "active learning progress")
        return {
            "status": "SUCCESS",
            "farm_id": None,
            "is_demo_sandbox": True,
            "total_candidates": 0,
            "pending_review": 0,
            "reviewed_verified": 0,
            "dismissed": 0,
        }

    effective_farm_id = resolve_mlops_farm(current_user, db, farm_id, require_explicit_farm_for_admin=True)
    base_q = db.query(ActiveLearningCandidateRecord).filter(
        ActiveLearningCandidateRecord.farm_id == effective_farm_id
    )
    total = base_q.count()
    pending = base_q.filter(ActiveLearningCandidateRecord.review_status == "PENDING").count()
    reviewed = base_q.filter(ActiveLearningCandidateRecord.review_status == "REVIEWED_VERIFIED").count()
    dismissed = base_q.filter(ActiveLearningCandidateRecord.review_status == "DISMISSED").count()
    return {
        "status": "SUCCESS",
        "farm_id": effective_farm_id,
        "total_candidates": total,
        "pending_review": pending,
        "reviewed_verified": reviewed,
        "dismissed": dismissed,
    }


# ==============================================================================
# Training Triggers & Orchestration Endpoints
# ==============================================================================

@router.post("/training/triggers/evaluate")
def evaluate_retraining_trigger(
    req: TriggerEvaluateRequest,
    db: Session = Depends(get_db),
    current_user: User = Depends(require_roles(["ADMIN", "FARM_MANAGER"])),
):
    _block_demo_mutation(current_user, "evaluate retraining triggers")
    effective_farm_id = resolve_mlops_farm(current_user, db, req.farm_id)
    res = RetrainingTriggerEngine.evaluate_trigger_eligibility(
        db=db,
        farm_id=effective_farm_id,
        domain=req.domain,
        dataset_version_id=req.dataset_version_id,
        trigger_type=req.trigger_type,
        feature_schema_version=req.feature_schema_version,
        policy_overrides={"allow_synthetic_in_tests": req.allow_synthetic_in_tests},
        force_retrain=req.force_retrain,
    )
    return res


@router.post("/training/jobs", status_code=status.HTTP_201_CREATED)
def submit_training_job(
    req: TrainingJobSubmitRequest,
    db: Session = Depends(get_db),
    current_user: User = Depends(require_roles(["ADMIN", "FARM_MANAGER"])),
):
    _block_demo_mutation(current_user, "launch training jobs")
    effective_farm_id = resolve_mlops_farm(current_user, db, req.farm_id, req.pond_id)
    try:
        job = TrainingOrchestrator.submit_job(
            db=db,
            farm_id=effective_farm_id,
            domain=req.domain,
            dataset_version_id=req.dataset_version_id,
            requested_by=current_user.username,
            training_config=req.training_config,
            hpo_config=req.hpo_config,
            base_model_id=req.base_model_id,
            base_model_version=req.base_model_version,
            pond_id=req.pond_id,
            feature_schema_version=req.feature_schema_version,
            random_seed=req.random_seed,
            idempotency_key=req.idempotency_key,
        )
        _log_mlops("training_job_created", job_id=job.job_id, domain=job.domain, farm_id=effective_farm_id)

        if req.execute_immediately:
            art_root = None
            if os.getenv("AQUAINTEL_TEST_MODE") == "1":
                import tempfile
                art_root = Path(tempfile.gettempdir()) / "aquaintel_test_artifacts"
            job = TrainingOrchestrator.execute_job(db=db, job_id=job.job_id, artifacts_root=art_root)

        return {
            "status": job.status,
            "job_id": job.job_id,
            "domain": job.domain,
            "dataset_version_id": job.dataset_version_id,
            "progress_pct": job.progress_pct,
            "candidate_model_id": job.candidate_model_id,
            "candidate_model_version": job.candidate_model_version,
            "artifact_checksum": job.artifact_checksum,
            "evaluation_results": job.evaluation_results,
            "error_message": job.error_message,
        }
    except LookupError as le:
        raise HTTPException(status_code=404, detail=str(le))
    except ConcurrencyLimitExceededError as ce:
        raise HTTPException(status_code=status.HTTP_429_TOO_MANY_REQUESTS, detail=sanitize_for_log(str(ce)))
    except (ValueError, PermissionError, DatasetIntegrityError) as e:
        raise HTTPException(status_code=400, detail=sanitize_for_log(str(e)))


@router.get("/training/jobs")
def list_training_jobs(
    farm_id: Optional[int] = Query(None),
    domain: Optional[str] = Query(None),
    status_filter: Optional[str] = Query(None),
    skip: int = Query(0, ge=0),
    limit: int = Query(50, ge=1, le=100),
    db: Session = Depends(get_db),
    current_user: User = Depends(get_current_active_user),
):
    if is_demo_identity(current_user):
        _reject_demo_commercial_scope(current_user, farm_id, "training jobs")
        return {"status": "SUCCESS", "farm_id": None, "is_demo_sandbox": True, "total": 0, "jobs": []}

    effective_farm_id = resolve_mlops_farm(current_user, db, farm_id, require_explicit_farm_for_admin=True)
    q = db.query(TrainingJobRecord).filter(TrainingJobRecord.farm_id == effective_farm_id)
    if domain:
        q = q.filter(TrainingJobRecord.domain == domain.upper())
    if status_filter:
        q = q.filter(TrainingJobRecord.status == status_filter.upper())
    total = q.count()
    items = q.order_by(desc(TrainingJobRecord.created_at)).offset(skip).limit(limit).all()
    return {
        "status": "SUCCESS",
        "farm_id": effective_farm_id,
        "total": total,
        "jobs": [
            {
                "job_id": j.job_id,
                "domain": j.domain,
                "dataset_version_id": j.dataset_version_id,
                "status": j.status,
                "current_stage": j.current_stage,
                "progress_pct": j.progress_pct,
                "runtime_seconds": j.runtime_seconds,
                "candidate_model_id": j.candidate_model_id,
                "candidate_model_version": j.candidate_model_version,
                "artifact_checksum": j.artifact_checksum,
                "evaluation_results": j.evaluation_results,
                "failure_category": j.failure_category,
                "error_message": j.error_message,
                "requested_by": j.requested_by,
                "created_at": j.created_at.isoformat() if j.created_at else None,
            }
            for j in items
        ],
    }


@router.get("/training/jobs/{job_id}")
def get_training_job_detail(
    job_id: str,
    farm_id: Optional[int] = Query(None),
    db: Session = Depends(get_db),
    current_user: User = Depends(get_current_active_user),
):
    if is_demo_identity(current_user):
        raise HTTPException(status_code=403, detail="Demo viewer cannot access commercial training job details.")
    effective_farm_id = resolve_mlops_farm(current_user, db, farm_id, require_explicit_farm_for_admin=True)
    job = db.query(TrainingJobRecord).filter(
        TrainingJobRecord.job_id == job_id,
        TrainingJobRecord.farm_id == effective_farm_id,
    ).first()
    if not job:
        raise HTTPException(status_code=404, detail="Training job not found.")
    return {
        "status": "SUCCESS",
        "job": {
            "job_id": job.job_id,
            "farm_id": job.farm_id,
            "domain": job.domain,
            "dataset_version_id": job.dataset_version_id,
            "feature_schema_version": job.feature_schema_version,
            "status": job.status,
            "current_stage": job.current_stage,
            "progress_pct": job.progress_pct,
            "random_seed": job.random_seed,
            "dependency_versions": job.dependency_versions,
            "code_revision": job.code_revision,
            "runtime_seconds": job.runtime_seconds,
            "evaluation_results": job.evaluation_results,
            "candidate_model_id": job.candidate_model_id,
            "candidate_model_version": job.candidate_model_version,
            "artifact_checksum": job.artifact_checksum,
            "failure_category": job.failure_category,
            "error_message": job.error_message,
        },
    }


@router.post("/training/jobs/{job_id}/run")
def execute_training_job_endpoint(
    job_id: str,
    farm_id: Optional[int] = Query(None),
    db: Session = Depends(get_db),
    current_user: User = Depends(require_roles(["ADMIN", "FARM_MANAGER"])),
):
    _block_demo_mutation(current_user, "execute training jobs")
    job = db.query(TrainingJobRecord).filter(TrainingJobRecord.job_id == job_id).first()
    if not job:
        raise HTTPException(status_code=404, detail="Training job not found.")
    effective_farm_id = resolve_mlops_farm(
        current_user, db, requested_farm_id=farm_id if farm_id is not None else job.farm_id, require_explicit_farm_for_admin=True
    )
    if job.farm_id != effective_farm_id:
        raise HTTPException(status_code=404, detail="Training job not found on authorized farm.")

    art_root = None
    if os.getenv("AQUAINTEL_TEST_MODE") == "1":
        import tempfile
        art_root = Path(tempfile.gettempdir()) / "aquaintel_test_artifacts"

    updated = TrainingOrchestrator.execute_job(db=db, job_id=job_id, artifacts_root=art_root)
    return {"status": updated.status, "job_id": updated.job_id, "evaluation_results": updated.evaluation_results}


@router.post("/training/jobs/{job_id}/cancel")
def cancel_training_job_endpoint(
    job_id: str,
    farm_id: Optional[int] = Query(None),
    db: Session = Depends(get_db),
    current_user: User = Depends(require_roles(["ADMIN", "FARM_MANAGER"])),
):
    _block_demo_mutation(current_user, "cancel training jobs")
    job = db.query(TrainingJobRecord).filter(TrainingJobRecord.job_id == job_id).first()
    if not job:
        raise HTTPException(status_code=404, detail="Training job not found.")
    try:
        effective_farm_id = resolve_mlops_farm(
            current_user, db, requested_farm_id=farm_id if farm_id is not None else job.farm_id, require_explicit_farm_for_admin=True
        )
    except HTTPException as he:
        if he.status_code == 403 and not has_platform_admin_authority(current_user):
            raise HTTPException(status_code=404, detail="Training job not found on authorized farm.")
        raise
    try:
        job = TrainingOrchestrator.cancel_job(db=db, job_id=job_id, farm_id=effective_farm_id, requested_by=current_user.username)
        return {"status": job.status, "job_id": job.job_id, "cancel_requested": job.cancel_requested}
    except LookupError as le:
        raise HTTPException(status_code=404, detail=str(le))
    except ValueError as ve:
        raise HTTPException(status_code=400, detail=str(ve))


@router.get("/training/jobs/{job_id}/trials")
def list_training_job_trials(
    job_id: str,
    farm_id: Optional[int] = Query(None),
    db: Session = Depends(get_db),
    current_user: User = Depends(get_current_active_user),
):
    if is_demo_identity(current_user):
        raise HTTPException(status_code=403, detail="Demo viewer cannot access commercial training job trials.")
    job = db.query(TrainingJobRecord).filter(TrainingJobRecord.job_id == job_id).first()
    if not job:
        raise HTTPException(status_code=404, detail="Training job not found.")
    try:
        effective_farm_id = resolve_mlops_farm(
            current_user, db, requested_farm_id=farm_id if farm_id is not None else job.farm_id, require_explicit_farm_for_admin=True
        )
    except HTTPException as he:
        if he.status_code == 403 and not has_platform_admin_authority(current_user):
            raise HTTPException(status_code=404, detail="Training job not found.")
        raise
    if job.farm_id != effective_farm_id:
        raise HTTPException(status_code=404, detail="Training job not found.")
    trials = db.query(TrainingTrialRecord).filter(TrainingTrialRecord.job_id == job_id).order_by(TrainingTrialRecord.trial_number.asc()).all()
    return {
        "status": "SUCCESS",
        "job_id": job_id,
        "trials": [
            {
                "trial_id": t.trial_id,
                "trial_number": t.trial_number,
                "hyperparameters": t.hyperparameters,
                "metric_name": t.validation_metric_name,
                "metric_value": t.validation_metric_value,
                "status": t.status,
                "runtime_seconds": t.runtime_seconds,
            }
            for t in trials
        ],
    }


# ==============================================================================
# Model Evaluation & Champion-Challenger Endpoints
# ==============================================================================

@router.post("/evaluations/run")
def run_independent_evaluation(
    req: EvaluationRunRequest,
    db: Session = Depends(get_db),
    current_user: User = Depends(require_roles(["ADMIN", "FARM_MANAGER"])),
):
    _block_demo_mutation(current_user, "run model evaluations")
    effective_farm_id = resolve_mlops_farm(current_user, db, req.farm_id)
    try:
        ev = IndependentModelEvaluator.evaluate_candidate(
            db=db,
            model_id=req.model_id,
            model_version=req.model_version,
            dataset_version_id=req.dataset_version_id,
            target_column=req.target_column,
            evaluated_by=current_user.username,
            farm_id=effective_farm_id,
            allow_synthetic=req.allow_synthetic,
            min_samples=req.min_samples,
            allow_global_artifact=has_platform_admin_authority(current_user),
        )
        return {
            "status": "EVALUATED",
            "evaluation_id": ev.evaluation_id,
            "model_id": ev.model_id,
            "model_version": ev.model_version,
            "metrics": ev.metrics,
            "safety_metrics": ev.safety_metrics,
            "calibration_status": ev.calibration_status,
            "known_limitations": ev.known_limitations,
        }
    except LookupError as le:
        raise HTTPException(status_code=404, detail=str(le))
    except PermissionError as pe:
        raise HTTPException(status_code=403, detail=sanitize_for_log(str(pe)))
    except (ValueError, ArtifactIntegrityError, DatasetIntegrityError) as e:
        raise HTTPException(status_code=400, detail=sanitize_for_log(str(e)))


@router.get("/evaluations")
def list_evaluations(
    farm_id: Optional[int] = Query(None),
    domain: Optional[str] = Query(None),
    skip: int = Query(0, ge=0),
    limit: int = Query(50, ge=1, le=100),
    db: Session = Depends(get_db),
    current_user: User = Depends(get_current_active_user),
):
    if is_demo_identity(current_user):
        _reject_demo_commercial_scope(current_user, farm_id, "evaluations")
        return {"status": "SUCCESS", "is_demo_sandbox": True, "evaluations": []}

    effective_farm_id = resolve_mlops_farm(current_user, db, farm_id, require_explicit_farm_for_admin=True)
    q = db.query(ModelEvaluationRecord).filter(
        (ModelEvaluationRecord.farm_id == effective_farm_id) | (ModelEvaluationRecord.farm_id.is_(None))
    )
    if domain:
        q = q.filter(ModelEvaluationRecord.domain == domain.upper())
    items = q.order_by(desc(ModelEvaluationRecord.evaluated_at)).offset(skip).limit(limit).all()
    return {
        "status": "SUCCESS",
        "evaluations": [
            {
                "evaluation_id": e.evaluation_id,
                "model_id": e.model_id,
                "model_version": e.model_version,
                "domain": e.domain,
                "dataset_version_id": e.dataset_version_id,
                "sample_count": e.sample_count,
                "is_synthetic": e.is_synthetic,
                "metrics": e.metrics,
                "safety_metrics": e.safety_metrics,
                "calibration_status": e.calibration_status,
                "known_limitations": e.known_limitations,
                "evaluated_at": e.evaluated_at.isoformat() if e.evaluated_at else None,
            }
            for e in items
        ],
    }


@router.post("/evaluations/compare")
def compare_champion_challenger(
    req: ChampionChallengerCompareRequest,
    db: Session = Depends(get_db),
    current_user: User = Depends(require_roles(["ADMIN", "FARM_MANAGER"])),
):
    _block_demo_mutation(current_user, "compare candidate models")
    effective_farm_id = resolve_mlops_farm(current_user, db, req.farm_id)
    try:
        return ChampionChallengerEvaluator.compare(
            db=db,
            domain=req.domain,
            challenger_evaluation_id=req.challenger_evaluation_id,
            champion_evaluation_id=req.champion_evaluation_id,
            farm_id=effective_farm_id,
        )
    except LookupError as le:
        raise HTTPException(status_code=404, detail=str(le))
    except PermissionError as pe:
        raise HTTPException(status_code=403, detail=sanitize_for_log(str(pe)))
    except ValueError as e:
        raise HTTPException(status_code=400, detail=sanitize_for_log(str(e)))


# ==============================================================================
# Model Governance, Promotion, Rollback & Shadow Endpoints
# ==============================================================================

@router.post("/governance/models/{model_id}/request-approval")
def request_model_approval(
    model_id: str,
    req: GovernanceApprovalRequest,
    farm_id: Optional[int] = Query(None),
    db: Session = Depends(get_db),
    current_user: User = Depends(require_roles(["ADMIN", "FARM_MANAGER"])),
):
    _block_demo_mutation(current_user, "request model approval")
    art = ModelArtifactManager.get_artifact_record(db, model_id, req.model_version, farm_id=farm_id)
    if not art:
        raise HTTPException(status_code=404, detail=f"Model artifact '{model_id}:{req.model_version}' not found.")
    if art.farm_id is None:
        if not has_platform_admin_authority(current_user):
            raise HTTPException(status_code=403, detail="Platform administrator authority required for global model approvals.")
    else:
        resolve_mlops_farm(current_user, db, art.farm_id)
    try:
        rec = ModelGovernanceService.request_approval(
            db=db,
            model_id=model_id,
            model_version=req.model_version,
            requested_by=current_user.username,
            rationale=req.rationale,
            evaluation_id=req.evaluation_id,
            farm_id=art.farm_id,
        )
        return {"status": rec.decision, "approval_id": rec.approval_id, "model_id": rec.model_id}
    except LookupError as le:
        raise HTTPException(status_code=404, detail=str(le))
    except GovernanceViolationError as ge:
        raise HTTPException(status_code=400, detail=str(ge))


@router.post("/governance/models/{model_id}/decide")
def decide_model_approval(
    model_id: str,
    req: GovernanceDecisionRequest,
    farm_id: Optional[int] = Query(None),
    db: Session = Depends(get_db),
    current_user: User = Depends(require_platform_admin),
):
    """Platform ADMIN only endpoint to APPROVE, REJECT, or REVOKE a model candidate."""
    try:
        rec = ModelGovernanceService.decide_approval(
            db=db,
            model_id=model_id,
            model_version=req.model_version,
            decision=req.decision,
            decider_username=current_user.username,
            decider_role=current_user.role,
            rationale=req.rationale,
            evaluation_id=req.evaluation_id,
            farm_id=farm_id,
            decider_is_platform_admin=has_platform_admin_authority(current_user),
        )
        _log_mlops("model_governance_decision", model_id=model_id, decision=rec.decision, decider=current_user.username)
        return {"status": rec.decision, "approval_id": rec.approval_id, "decided_by": rec.decided_by}
    except LookupError as le:
        raise HTTPException(status_code=404, detail=str(le))
    except GovernanceViolationError as ge:
        raise HTTPException(status_code=403, detail=str(ge))
    except (ValueError, ArtifactIntegrityError) as ve:
        raise HTTPException(status_code=400, detail=sanitize_for_log(str(ve)))


@router.post("/governance/promote")
def promote_model_to_environment(
    req: PromotionRequest,
    db: Session = Depends(get_db),
    current_user: User = Depends(require_platform_admin),
):
    try:
        rec = ModelGovernanceService.promote_to_environment(
            db=db,
            domain=req.domain,
            target_model_id=req.target_model_id,
            target_model_version=req.target_model_version,
            environment=req.environment,
            authorized_by=current_user.username,
            authorized_role=current_user.role,
            reason=req.reason,
            expected_feature_schema_version=req.expected_feature_schema_version,
            farm_id=req.farm_id,
            authorized_is_platform_admin=has_platform_admin_authority(current_user),
        )
        _log_mlops("model_promotion", promotion_id=rec.promotion_id, model_id=rec.target_model_id, env=rec.environment)
        return {
            "status": rec.status,
            "promotion_id": rec.promotion_id,
            "action": rec.action,
            "environment": rec.environment,
            "target_model_id": rec.target_model_id,
            "target_model_version": rec.target_model_version,
        }
    except LookupError as le:
        raise HTTPException(status_code=404, detail=str(le))
    except GovernanceViolationError as ge:
        raise HTTPException(status_code=403, detail=str(ge))
    except ArtifactIntegrityError as ae:
        raise HTTPException(status_code=400, detail=sanitize_for_log(str(ae)))


@router.post("/governance/rollback")
def rollback_model_environment(
    req: RollbackRequest,
    db: Session = Depends(get_db),
    current_user: User = Depends(require_platform_admin),
):
    try:
        rec = ModelGovernanceService.rollback_environment(
            db=db,
            domain=req.domain,
            environment=req.environment,
            authorized_by=current_user.username,
            authorized_role=current_user.role,
            reason=req.reason,
            farm_id=req.farm_id,
            authorized_is_platform_admin=has_platform_admin_authority(current_user),
        )
        return {
            "status": rec.status,
            "promotion_id": rec.promotion_id,
            "action": rec.action,
            "target_model_id": rec.target_model_id,
            "target_model_version": rec.target_model_version,
            "previous_model_id": rec.previous_model_id,
        }
    except LookupError as le:
        raise HTTPException(status_code=404, detail=str(le))
    except GovernanceViolationError as ge:
        raise HTTPException(status_code=403, detail=str(ge))
    except ArtifactIntegrityError as ae:
        raise HTTPException(status_code=400, detail=sanitize_for_log(str(ae)))


@router.get("/governance/history")
def get_governance_history(
    farm_id: Optional[int] = Query(None),
    scope: str = Query("tenant", description="tenant or global (platform admin only)"),
    domain: Optional[str] = Query(None),
    skip: int = Query(0, ge=0),
    limit: int = Query(50, ge=1, le=100),
    db: Session = Depends(get_db),
    current_user: User = Depends(get_current_active_user),
):
    if is_demo_identity(current_user):
        raise HTTPException(
            status_code=status.HTTP_403_FORBIDDEN,
            detail="Demo viewer is not authorized to view commercial model governance history.",
        )

    is_plat = has_platform_admin_authority(current_user)
    req_scope = (scope or "tenant").lower().strip()
    if req_scope not in {"tenant", "global"}:
        raise HTTPException(status_code=400, detail="scope must be 'tenant' or 'global'.")

    app_q = db.query(ModelApprovalRecord)
    prom_q = db.query(ModelPromotionRecord)
    scoped_farm_id: Optional[int] = None

    if req_scope == "global":
        if not is_plat:
            raise HTTPException(
                status_code=status.HTTP_403_FORBIDDEN,
                detail="Platform administrator authority required to access global governance history.",
            )
        if farm_id is not None:
            if not db.query(Farm).filter(Farm.id == farm_id).first():
                raise HTTPException(status_code=404, detail=f"Farm {farm_id} not found.")
            scoped_farm_id = farm_id
            app_q = app_q.filter(ModelApprovalRecord.farm_id == farm_id)
            prom_q = prom_q.filter(ModelPromotionRecord.farm_id == farm_id)
    else:
        if is_plat and farm_id is None and current_user.farm_id is None:
            # Default platform-admin tenantless view shows platform-global records only (never leaks specific commercial farm rows unintentionally)
            app_q = app_q.filter(ModelApprovalRecord.farm_id.is_(None))
            prom_q = prom_q.filter(ModelPromotionRecord.farm_id.is_(None))
        else:
            scoped_farm_id = resolve_mlops_farm(
                current_user, db, requested_farm_id=farm_id, require_explicit_farm_for_admin=False
            )
            app_q = app_q.filter(ModelApprovalRecord.farm_id == scoped_farm_id)
            prom_q = prom_q.filter(ModelPromotionRecord.farm_id == scoped_farm_id)

    if domain:
        app_q = app_q.filter(ModelApprovalRecord.domain == domain.upper())
        prom_q = prom_q.filter(ModelPromotionRecord.domain == domain.upper())

    total_approvals = app_q.count()
    total_promotions = prom_q.count()
    approvals = app_q.order_by(desc(ModelApprovalRecord.created_at)).offset(skip).limit(limit).all()
    promotions = prom_q.order_by(desc(ModelPromotionRecord.created_at)).offset(skip).limit(limit).all()

    return {
        "status": "SUCCESS",
        "scope": req_scope,
        "farm_id": scoped_farm_id,
        "total_approvals": total_approvals,
        "total_promotions": total_promotions,
        "approvals": [
            {
                "approval_id": a.approval_id,
                "farm_id": a.farm_id,
                "model_id": a.model_id,
                "model_version": a.model_version,
                "domain": a.domain,
                "decision": a.decision,
                "requested_by": a.requested_by,
                "decided_by": a.decided_by if is_plat else None,
                "rationale": a.rationale,
                "created_at": a.created_at.isoformat() if a.created_at else None,
            }
            for a in approvals
        ],
        "promotions": [
            {
                "promotion_id": p.promotion_id,
                "farm_id": p.farm_id,
                "domain": p.domain,
                "environment": p.environment,
                "action": p.action,
                "target_model_id": p.target_model_id,
                "target_model_version": p.target_model_version,
                "previous_model_id": p.previous_model_id,
                "previous_model_version": p.previous_model_version,
                "authorized_by": p.authorized_by if is_plat else None,
                "reason": p.reason,
                "created_at": p.created_at.isoformat() if p.created_at else None,
            }
            for p in promotions
        ],
    }


@router.post("/shadow/predict")
def execute_shadow_prediction(
    req: ShadowInferenceRequest,
    db: Session = Depends(get_db),
    current_user: User = Depends(require_roles(["ADMIN", "FARM_MANAGER"])),
):
    _block_demo_mutation(current_user, "execute shadow predictions")
    effective_farm_id = resolve_mlops_farm(current_user, db, req.farm_id, req.pond_id)
    try:
        return ShadowInferenceService.run_shadow_prediction(
            db=db,
            model_id=req.model_id,
            model_version=req.model_version,
            farm_id=effective_farm_id,
            pond_id=req.pond_id,
            input_features=req.input_features,
            shadow_enabled=req.shadow_enabled,
        )
    except LookupError as le:
        raise HTTPException(status_code=404, detail=str(le))
    except PermissionError as pe:
        raise HTTPException(status_code=403, detail=str(pe))
    except (ValueError, ArtifactIntegrityError) as e:
        raise HTTPException(status_code=400, detail=sanitize_for_log(str(e)))
