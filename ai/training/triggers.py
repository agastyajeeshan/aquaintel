"""
AquaIntel — Automated Retraining Eligibility & Trigger Policy Engine
Evaluates retraining triggers (new verified data, approved dataset version, drift,
performance degradation, authorized manual request) while preventing infinite loops,
redundant retraining on unchanged datasets, and unauthorized deployment.
"""

from datetime import datetime, timezone, timedelta
from enum import Enum
from typing import Dict, Any, List, Optional

from sqlalchemy.orm import Session
from sqlalchemy import desc

try:
    from app.models import (
        DatasetVersionRecord,
        VerifiedFeedbackRecord,
        ModelDriftLog,
        TrainingJobRecord,
        PredictionObservationMatch,
    )
except ImportError:
    from backend.app.models.models import (
        DatasetVersionRecord,
        VerifiedFeedbackRecord,
        ModelDriftLog,
        TrainingJobRecord,
        PredictionObservationMatch,
    )


class RetrainingTriggerType(str, Enum):
    SUFFICIENT_NEW_VERIFIED_OBS = "SUFFICIENT_NEW_VERIFIED_OBS"
    NEW_APPROVED_DATASET = "NEW_APPROVED_DATASET"
    FEATURE_DRIFT = "FEATURE_DRIFT"
    PREDICTION_DRIFT = "PREDICTION_DRIFT"
    PERFORMANCE_DEGRADATION = "PERFORMANCE_DEGRADATION"
    SCHEDULED_EVALUATION = "SCHEDULED_EVALUATION"
    MANUAL_AUTHORIZED = "MANUAL_AUTHORIZED"


class RetrainingTriggerEngine:
    """
    Policy gate determining whether a candidate retraining job is eligible to run.
    Automated scheduling is disabled by default and a retraining trigger NEVER authorizes deployment.
    """

    DEFAULT_POLICY = {
        "automated_scheduling_enabled": False,   # Disabled by default per governance rules
        "min_new_verified_observations": 10,
        "cooldown_hours": 6,
        "allow_synthetic_in_tests": False,
        "require_approved_dataset": True,
        "max_concurrent_jobs_per_farm": 2,
    }

    @classmethod
    def evaluate_trigger_eligibility(
        cls,
        db: Session,
        farm_id: int,
        domain: str,
        dataset_version_id: str,
        trigger_type: str = RetrainingTriggerType.MANUAL_AUTHORIZED.value,
        feature_schema_version: str = "1.0.0",
        policy_overrides: Optional[Dict[str, Any]] = None,
        force_retrain: bool = False,
    ) -> Dict[str, Any]:
        dom = domain.upper().strip()
        t_enum = RetrainingTriggerType(trigger_type.upper())
        policy = {**cls.DEFAULT_POLICY, **(policy_overrides or {})}
        reasons: List[str] = []
        eligible = True

        # 1. Automated schedule guard
        if t_enum == RetrainingTriggerType.SCHEDULED_EVALUATION and not policy["automated_scheduling_enabled"]:
            eligible = False
            reasons.append("Automated scheduled retraining is disabled by default policy.")

        # 2. Dataset existence, tenant ownership, quality, schema & approval check
        ds_rec = db.query(DatasetVersionRecord).filter(
            DatasetVersionRecord.version_id == dataset_version_id
        ).first()
        if not ds_rec:
            return {
                "eligible": False,
                "trigger_type": t_enum.value,
                "domain": dom,
                "farm_id": farm_id,
                "dataset_version_id": dataset_version_id,
                "reasons": [f"Dataset version '{dataset_version_id}' does not exist."],
                "auto_deploy_authorized": False,
            }

        if ds_rec.farm_id is not None and ds_rec.farm_id != farm_id:
            return {
                "eligible": False,
                "trigger_type": t_enum.value,
                "domain": dom,
                "farm_id": farm_id,
                "dataset_version_id": dataset_version_id,
                "reasons": [f"Tenant authorization failed: dataset belongs to farm {ds_rec.farm_id}."],
                "auto_deploy_authorized": False,
            }

        if ds_rec.feature_schema_version != feature_schema_version:
            eligible = False
            reasons.append(
                f"Feature schema mismatch: dataset has '{ds_rec.feature_schema_version}', "
                f"job expects '{feature_schema_version}'."
            )

        if ds_rec.is_synthetic and not policy["allow_synthetic_in_tests"]:
            eligible = False
            reasons.append("Dataset is synthetic/simulated and not eligible for commercial retraining policy.")

        if policy["require_approved_dataset"] and ds_rec.approval_status != "APPROVED" and not policy["allow_synthetic_in_tests"]:
            eligible = False
            reasons.append(f"Dataset approval_status is '{ds_rec.approval_status}' (requires APPROVED).")

        if ds_rec.sample_count < 6:
            eligible = False
            reasons.append(f"Insufficient eligible samples ({ds_rec.sample_count} < 6 minimum).")

        # 3. Active / concurrent job limit check
        active_statuses = ["CREATED", "QUEUED", "VALIDATING_DATA", "PREPARING_FEATURES", "TRAINING", "EVALUATING", "REGISTERING_CANDIDATE"]
        active_jobs_farm = db.query(TrainingJobRecord).filter(
            TrainingJobRecord.farm_id == farm_id,
            TrainingJobRecord.status.in_(active_statuses),
        ).count()
        if active_jobs_farm >= policy["max_concurrent_jobs_per_farm"]:
            eligible = False
            reasons.append(
                f"Compute concurrency cap reached ({active_jobs_farm}/{policy['max_concurrent_jobs_per_farm']} active jobs on farm {farm_id})."
            )

        same_dataset_active = db.query(TrainingJobRecord).filter(
            TrainingJobRecord.farm_id == farm_id,
            TrainingJobRecord.domain == dom,
            TrainingJobRecord.dataset_version_id == dataset_version_id,
            TrainingJobRecord.status.in_(active_statuses),
        ).first()
        if same_dataset_active:
            eligible = False
            reasons.append(f"Active job '{same_dataset_active.job_id}' already running for this dataset version.")

        # 4. Prevent repeated retraining on unchanged dataset & cooldown loop protection
        last_completed = db.query(TrainingJobRecord).filter(
            TrainingJobRecord.farm_id == farm_id,
            TrainingJobRecord.domain == dom,
            TrainingJobRecord.status == "COMPLETED",
        ).order_by(desc(TrainingJobRecord.completed_at)).first()

        if last_completed and not force_retrain:
            if last_completed.dataset_version_id == dataset_version_id:
                eligible = False
                reasons.append(
                    f"Redundant retraining blocked: dataset version '{dataset_version_id}' is unchanged since completed job '{last_completed.job_id}'."
                )
            elif last_completed.completed_at:
                last_dt = last_completed.completed_at
                if last_dt.tzinfo is None:
                    last_dt = last_dt.replace(tzinfo=timezone.utc)
                elapsed_hrs = (datetime.now(timezone.utc) - last_dt).total_seconds() / 3600.0
                if elapsed_hrs < policy["cooldown_hours"]:
                    eligible = False
                    reasons.append(
                        f"Cooldown active ({elapsed_hrs:.1f}h elapsed < {policy['cooldown_hours']}h limit) to prevent retraining loops."
                    )

        # 5. Check trigger-specific evidence when automated
        drift_count = db.query(ModelDriftLog).filter(
            ModelDriftLog.farm_id == farm_id,
            ModelDriftLog.alert_level.in_(["WARNING", "CRITICAL"]),
        ).count()
        verified_fb_count = db.query(VerifiedFeedbackRecord).filter(
            VerifiedFeedbackRecord.farm_id == farm_id,
            VerifiedFeedbackRecord.domain == dom,
            VerifiedFeedbackRecord.verification_status == "VERIFIED",
            VerifiedFeedbackRecord.training_eligible.is_(True),
        ).count()

        if t_enum == RetrainingTriggerType.SUFFICIENT_NEW_VERIFIED_OBS:
            if verified_fb_count < policy["min_new_verified_observations"]:
                eligible = False
                reasons.append(
                    f"Insufficient verified observations ({verified_fb_count} < {policy['min_new_verified_observations']})."
                )
        elif t_enum in {RetrainingTriggerType.FEATURE_DRIFT, RetrainingTriggerType.PREDICTION_DRIFT}:
            if drift_count == 0:
                eligible = False
                reasons.append("No active WARNING/CRITICAL drift alerts detected for farm.")
            reasons.append("Note: Drift detection indicates distribution shift only; it does not prove retraining will improve performance.")

        return {
            "eligible": eligible,
            "trigger_type": t_enum.value,
            "domain": dom,
            "farm_id": farm_id,
            "dataset_version_id": dataset_version_id,
            "dataset_checksum": ds_rec.output_checksum,
            "drift_alerts_active": drift_count,
            "verified_feedback_available": verified_fb_count,
            "reasons": reasons or ["All retraining eligibility checks passed."],
            "auto_deploy_authorized": False,  # Strict invariant: trigger NEVER authorizes deployment
            "evaluated_at": datetime.now(timezone.utc).isoformat(),
        }
