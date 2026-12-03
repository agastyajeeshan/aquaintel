"""
AquaIntel — Durable Automated Retraining Orchestrator
Manages durable training job lifecycle, idempotent submission, atomic claiming,
concurrency protection, cancellation, bounded retries, restart recovery,
measurable step progress, and safe candidate registration.

Strict Safety Invariant:
- Training jobs register CANDIDATE / EVALUATED models only.
- Training jobs NEVER approve themselves or deploy to production.
"""

import logging
import subprocess
import sys
import threading
import time
import uuid
from datetime import datetime, timezone
from pathlib import Path
from typing import Dict, Any, List, Optional

import sklearn
import numpy as np
import pandas as pd
import scipy
from sqlalchemy.orm import Session
from sqlalchemy import desc, text

try:
    from app.models import (
        TrainingJobRecord,
        DatasetVersionRecord,
        ModelEvaluationRecord,
    )
    from app.core.datetime_utils import sanitize_for_log
except ImportError:
    from backend.app.models.models import (
        TrainingJobRecord,
        DatasetVersionRecord,
        ModelEvaluationRecord,
    )
    from backend.app.core.datetime_utils import sanitize_for_log

from ai.learning.dataset_builder import TrainingDatasetBuilder, SplitStrategy
from ai.registry.model_registry import (
    ModelRegistry,
    ModelMetadata,
    ModelLifecycleStatus,
    ModelDeploymentStatus,
)
from .artifact_manager import ModelArtifactManager
from .domain_trainers import DomainTrainerFactory

logger = logging.getLogger(__name__)
REPO_ROOT = Path(__file__).resolve().parent.parent.parent


class TrainingJobCancelledError(RuntimeError):
    """Raised cleanly when user cancels an active training job."""


class ConcurrencyLimitExceededError(ValueError):
    """Raised when per-farm concurrent training job admission quota is exhausted."""


class TrainingOrchestrator:
    """
    Durable, restart-recoverable training orchestration engine.
    """

    VALID_DOMAINS = {"WATER_QUALITY", "DISEASE_RISK", "SMART_FEEDING", "GROWTH_BIOMASS"}
    ACTIVE_JOB_STATUSES = (
        "CREATED",
        "QUEUED",
        "VALIDATING_DATA",
        "PREPARING_FEATURES",
        "TRAINING",
        "EVALUATING",
        "REGISTERING_CANDIDATE",
    )
    TERMINAL_STATES = {"COMPLETED", "FAILED", "CANCELLED"}
    MAX_CONCURRENT_JOBS_PER_FARM = 2
    _submit_lock = threading.Lock()

    @staticmethod
    def _capture_environment_fingerprint() -> Dict[str, Any]:
        deps = {
            "python": sys.version.split()[0],
            "scikit_learn": sklearn.__version__,
            "numpy": np.__version__,
            "pandas": pd.__version__,
            "scipy": scipy.__version__,
        }
        code_rev = "UNKNOWN"
        snapshot_id = "UNKNOWN"
        try:
            res = subprocess.run(
                ["git", "rev-parse", "HEAD"],
                cwd=str(REPO_ROOT),
                capture_output=True,
                text=True,
                timeout=2,
            )
            if res.returncode == 0:
                code_rev = res.stdout.strip()
            st = subprocess.run(
                ["git", "status", "--porcelain"],
                cwd=str(REPO_ROOT),
                capture_output=True,
                text=True,
                timeout=2,
            )
            snapshot_id = "DIRTY_WORKING_TREE" if (st.returncode == 0 and st.stdout.strip()) else "CLEAN_TREE"
        except Exception:
            pass
        return {
            "dependency_versions": deps,
            "code_revision": code_rev,
            "source_snapshot_id": snapshot_id,
        }

    @classmethod
    def submit_job(
        cls,
        db: Session,
        farm_id: int,
        domain: str,
        dataset_version_id: str,
        requested_by: str,
        training_config: Dict[str, Any],
        hpo_config: Optional[Dict[str, Any]] = None,
        base_model_id: Optional[str] = None,
        base_model_version: Optional[str] = None,
        pond_id: Optional[int] = None,
        trigger_type: str = "MANUAL_AUTHORIZED",
        feature_schema_version: str = "1.0.0",
        random_seed: int = 42,
        idempotency_key: Optional[str] = None,
        max_retries: int = 1,
        max_concurrent_per_farm: Optional[int] = None,
    ) -> TrainingJobRecord:
        """
        Idempotently creates and queues a durable training job.
        Atomically enforces per-farm concurrent job capacity (default 2) and
        rejects duplicate active jobs for the same farm/domain/dataset.
        """
        dom = domain.upper().strip()
        if dom not in cls.VALID_DOMAINS:
            raise ValueError(f"Unsupported training domain '{domain}'. Supported: {sorted(cls.VALID_DOMAINS)}")

        cap = max_concurrent_per_farm if max_concurrent_per_farm is not None else cls.MAX_CONCURRENT_JOBS_PER_FARM
        with cls._submit_lock:
            if db.bind and getattr(db.bind.dialect, "name", None) == "sqlite" and not db.in_transaction():
                db.execute(text("BEGIN IMMEDIATE"))

            if idempotency_key:
                existing_idem = db.query(TrainingJobRecord).filter(
                    TrainingJobRecord.idempotency_key == idempotency_key,
                    TrainingJobRecord.farm_id == farm_id,
                ).first()
                if existing_idem:
                    return existing_idem

            ds_rec = db.query(DatasetVersionRecord).filter(
                DatasetVersionRecord.version_id == dataset_version_id
            ).first()
            if not ds_rec:
                raise LookupError(f"Dataset version '{dataset_version_id}' not found.")
            if ds_rec.farm_id is not None and ds_rec.farm_id != farm_id:
                raise PermissionError(f"Dataset '{dataset_version_id}' does not belong to farm {farm_id}.")

            # Authoritative concurrency limit check across ALL active statuses on this farm (F06c)
            active_count = db.query(TrainingJobRecord).filter(
                TrainingJobRecord.farm_id == farm_id,
                TrainingJobRecord.status.in_(cls.ACTIVE_JOB_STATUSES),
            ).count()
            if active_count >= cap:
                raise ConcurrencyLimitExceededError(
                    f"CONCURRENCY_LIMIT_EXCEEDED: Farm {farm_id} reached max concurrent training jobs ({active_count}/{cap})."
                )

            # Duplicate active job check
            dup = db.query(TrainingJobRecord).filter(
                TrainingJobRecord.farm_id == farm_id,
                TrainingJobRecord.domain == dom,
                TrainingJobRecord.dataset_version_id == dataset_version_id,
                TrainingJobRecord.status.in_(cls.ACTIVE_JOB_STATUSES),
            ).first()
            if dup:
                raise ValueError(f"Active training job '{dup.job_id}' already queued/running for dataset '{dataset_version_id}'.")

            env = cls._capture_environment_fingerprint()
            now = datetime.now(timezone.utc)
            job = TrainingJobRecord(
                job_id=f"TJOB-{uuid.uuid4().hex[:12].upper()}",
                idempotency_key=idempotency_key,
                requested_by=requested_by,
                farm_id=farm_id,
                pond_id=pond_id,
                domain=dom,
                trigger_type=trigger_type,
                base_model_id=base_model_id,
                base_model_version=base_model_version,
                dataset_version_id=dataset_version_id,
                feature_schema_version=feature_schema_version,
                status="QUEUED",
                progress_pct=0.0,
                current_stage="QUEUED",
                training_config=training_config,
                hpo_config=hpo_config or {"method": "grid", "max_trials": 4, "max_runtime_seconds": 30.0},
                random_seed=int(random_seed),
                dependency_versions=env["dependency_versions"],
                code_revision=env["code_revision"],
                source_snapshot_id=env["source_snapshot_id"],
                max_retries=max(0, min(int(max_retries), 3)),
                created_at=now,
            )
            db.add(job)
            db.commit()
            db.refresh(job)
            return job

    @classmethod
    def claim_job(cls, db: Session, job_id: str, worker_id: str) -> bool:
        """
        Atomically claims a QUEUED job using optimistic conditional UPDATE.
        Returns True iff this worker won the atomic lock.
        """
        now = datetime.now(timezone.utc)
        rows_updated = db.query(TrainingJobRecord).filter(
            TrainingJobRecord.job_id == job_id,
            TrainingJobRecord.status == "QUEUED",
            TrainingJobRecord.cancel_requested.is_(False),
        ).update({
            TrainingJobRecord.status: "VALIDATING_DATA",
            TrainingJobRecord.current_stage: "VALIDATING_DATA",
            TrainingJobRecord.worker_lock_id: worker_id,
            TrainingJobRecord.claimed_at: now,
            TrainingJobRecord.started_at: now,
        }, synchronize_session=False)
        db.commit()
        return rows_updated == 1

    @classmethod
    def cancel_job(cls, db: Session, job_id: str, farm_id: int, requested_by: str) -> TrainingJobRecord:
        job = db.query(TrainingJobRecord).filter(
            TrainingJobRecord.job_id == job_id,
            TrainingJobRecord.farm_id == farm_id,
        ).first()
        if not job:
            raise LookupError(f"Training job '{job_id}' not found on farm {farm_id}.")
        if job.status in cls.TERMINAL_STATES:
            raise ValueError(f"Cannot cancel job in terminal state '{job.status}'.")

        job.cancel_requested = True
        if job.status in {"CREATED", "QUEUED"}:
            job.status = "CANCELLED"
            job.current_stage = "CANCELLED"
            job.completed_at = datetime.now(timezone.utc)
        db.commit()
        db.refresh(job)
        return job

    @classmethod
    def recover_stalled_jobs(cls, db: Session) -> int:
        """
        Recovers jobs left mid-flight during a sudden restart.
        Re-queues if retry_count < max_retries, otherwise marks FAILED.
        """
        in_flight = ["VALIDATING_DATA", "PREPARING_FEATURES", "TRAINING", "EVALUATING", "REGISTERING_CANDIDATE"]
        stalled = db.query(TrainingJobRecord).filter(
            TrainingJobRecord.status.in_(in_flight)
        ).all()
        recovered = 0
        now = datetime.now(timezone.utc)
        for job in stalled:
            if job.retry_count < job.max_retries and not job.cancel_requested:
                job.retry_count += 1
                job.status = "QUEUED"
                job.current_stage = "REQUEUED_AFTER_RESTART"
                job.worker_lock_id = None
                job.progress_pct = 0.0
            else:
                job.status = "FAILED"
                job.current_stage = "FAILED"
                job.failure_category = "WORKER_RESTART_INTERRUPTED"
                job.error_message = "Job interrupted by process restart and retry limit reached."
                job.completed_at = now
            recovered += 1
        if recovered:
            db.commit()
        return recovered

    @classmethod
    def _check_cancel(cls, db: Session, job: TrainingJobRecord) -> None:
        db.refresh(job)
        if job.cancel_requested:
            raise TrainingJobCancelledError(f"Training job '{job.job_id}' cancelled by operator.")

    @classmethod
    def execute_job(
        cls,
        db: Session,
        job_id: str,
        worker_id: Optional[str] = None,
        artifacts_root: Optional[Path] = None,
    ) -> TrainingJobRecord:
        """
        Executes a queued training job end-to-end with atomic locking, stage progress,
        leakage-free data prep, HPO, independent test evaluation, and artifact registration.
        Never approves or deploys models.
        """
        wid = worker_id or f"worker-{uuid.uuid4().hex[:8]}"
        claimed = cls.claim_job(db, job_id=job_id, worker_id=wid)
        job = db.query(TrainingJobRecord).filter(TrainingJobRecord.job_id == job_id).first()
        if not job:
            raise LookupError(f"Training job '{job_id}' not found.")
        if not claimed:
            if job.status == "CANCELLED":
                return job
            raise RuntimeError(f"Job '{job_id}' could not be claimed (current status: {job.status}).")

        t0 = time.perf_counter()
        try:
            # Stage 1: VALIDATING_DATA (15%)
            cls._check_cancel(db, job)
            ds_rec = db.query(DatasetVersionRecord).filter(
                DatasetVersionRecord.version_id == job.dataset_version_id
            ).first()
            cfg = job.training_config or {}
            allow_synthetic = bool(cfg.get("allow_synthetic", False))

            if ds_rec.is_synthetic and not allow_synthetic:
                raise PermissionError(
                    "Training rejected: dataset is synthetic and allow_synthetic is False."
                )

            job.progress_pct = 15.0
            job.status = "PREPARING_FEATURES"
            job.current_stage = "PREPARING_FEATURES"
            db.commit()

            # Stage 2: PREPARING_FEATURES (35%)
            cls._check_cancel(db, job)
            feature_cols = cfg.get("feature_columns")
            target_col = cfg.get("target_column")
            if not feature_cols or not target_col:
                raise ValueError("training_config must explicitly specify 'feature_columns' and 'target_column'.")

            split_strat = SplitStrategy(cfg.get("split_strategy", SplitStrategy.CHRONOLOGICAL.value))
            cohort = TrainingDatasetBuilder.build_from_dataset_version(
                db=db,
                dataset_version_id=job.dataset_version_id,
                feature_columns=feature_cols,
                target_column=target_col,
                farm_id=job.farm_id,
                pond_id=job.pond_id,
                split_strategy=split_strat,
                allow_synthetic=allow_synthetic,
                random_seed=job.random_seed,
            )

            job.progress_pct = 35.0
            job.status = "TRAINING"
            job.current_stage = "TRAINING"
            db.commit()

            # Stage 3: TRAINING + HPO (70%)
            cancel_cb = lambda: cls._check_cancel(db, job)
            cancel_cb()
            if job.domain == "WATER_QUALITY":
                train_out = DomainTrainerFactory.train_water_quality(cohort, job.hpo_config, db, job.job_id, job.random_seed, cancel_check_fn=cancel_cb)
            elif job.domain == "DISEASE_RISK":
                train_out = DomainTrainerFactory.train_disease_risk(cohort, job.hpo_config, db, job.job_id, job.random_seed, cancel_check_fn=cancel_cb)
            elif job.domain == "SMART_FEEDING":
                train_out = DomainTrainerFactory.train_feeding_optimization(cohort, job.hpo_config, db, job.job_id, job.random_seed, cancel_check_fn=cancel_cb)
            elif job.domain == "GROWTH_BIOMASS":
                train_out = DomainTrainerFactory.train_growth_biomass(cohort, job.hpo_config, db, job.job_id, job.random_seed, cancel_check_fn=cancel_cb)
            else:
                raise ValueError(f"No trainer registered for domain '{job.domain}'.")

            job.progress_pct = 70.0
            job.status = "EVALUATING"
            job.current_stage = "EVALUATING"
            db.commit()

            # Stage 4: EVALUATING & PERSISTING INDEPENDENT EVALUATION EVIDENCE (85%)
            cls._check_cancel(db, job)
            candidate_model_id = cfg.get("candidate_model_id") or f"AQUAINTEL-CAND-{job.domain[:3]}-{job.job_id[-6:]}"
            candidate_version = cfg.get("candidate_version") or (
                f"cand-{datetime.now(timezone.utc).strftime('%Y%m%d%H%M%S')}-{'synth' if ds_rec.is_synthetic else 'field'}"
            )
            eval_id = f"EVAL-{uuid.uuid4().hex[:12].upper()}"

            eval_rec = ModelEvaluationRecord(
                evaluation_id=eval_id,
                model_id=candidate_model_id,
                model_version=candidate_version,
                domain=job.domain,
                farm_id=job.farm_id,
                dataset_version_id=job.dataset_version_id,
                feature_schema_version=job.feature_schema_version,
                sample_count=train_out["evaluation_metrics"]["sample_count"],
                provenance=ds_rec.provenance_classification,
                is_synthetic=ds_rec.is_synthetic,
                metrics=train_out["evaluation_metrics"],
                baseline_comparison={"best_hyperparameters": train_out["best_hyperparameters"], "validation_score": train_out["validation_score"]},
                uncertainty_evaluation={"calibration_status": train_out["calibration_status"]},
                safety_metrics={"actuator_control_authorized": False},
                known_limitations=train_out["known_limitations"],
                calibration_status=train_out["calibration_status"],
                evaluated_by=job.requested_by,
                evaluated_at=datetime.now(timezone.utc),
            )
            db.add(eval_rec)
            db.commit()

            job.progress_pct = 85.0
            job.status = "REGISTERING_CANDIDATE"
            job.current_stage = "REGISTERING_CANDIDATE"
            db.commit()

            # Stage 5: REGISTERING_CANDIDATE (100%)
            cls._check_cancel(db, job)
            artifact_rec = ModelArtifactManager.publish_artifact(
                db=db,
                model_id=candidate_model_id,
                model_version=candidate_version,
                domain=job.domain,
                artifact_obj=train_out["artifact_obj"],
                artifact_format=train_out["artifact_format"],
                dataset_version_id=job.dataset_version_id,
                feature_schema_version=job.feature_schema_version,
                preprocessing_config=cohort["preprocessing_fitted_on_train_only"],
                training_config=cfg,
                dependency_versions=job.dependency_versions,
                training_job_id=job.job_id,
                evaluation_id=eval_id,
                farm_id=job.farm_id,
                is_synthetic=ds_rec.is_synthetic,
                artifacts_root=artifacts_root,
            )

            # Re-verify cancellation immediately after publication; retract draft if cancelled in-flight
            try:
                cls._check_cancel(db, job)
            except TrainingJobCancelledError:
                db.delete(artifact_rec)
                db.commit()
                raise

            # Register candidate in ModelRegistry as EVALUATED / OFFLINE (NEVER APPROVED or DEPLOYED!)
            val_statuses = ["IMPLEMENTATION_VERIFIED", "STATISTICALLY_EVALUATED", "EXPERIMENTAL"]
            if ds_rec.is_synthetic or train_out["evaluation_metrics"]["sample_count"] < 50:
                val_statuses.append("INSUFFICIENT_EVIDENCE")

            cand_meta = ModelMetadata(
                model_id=candidate_model_id,
                model_name=f"Candidate {train_out['algorithm']}",
                domain=job.domain,
                version=candidate_version,
                algorithm=train_out["algorithm"],
                training_dataset_version=job.dataset_version_id,
                feature_schema_version=job.feature_schema_version,
                lifecycle_status=ModelLifecycleStatus.EVALUATED,
                deployment_status=ModelDeploymentStatus.OFFLINE,
                evaluation_metrics=train_out["evaluation_metrics"],
                validation_strategy=f"{split_strat.value} (Train/Val HPO + Independent Test Split)",
                artifact_path=artifact_rec.artifact_location,
                is_synthetic=ds_rec.is_synthetic,
                input_features=feature_cols,
                validation_statuses=val_statuses,
                governance_notes="Candidate registered by automated retraining job. Human governance review required; auto-deployment prohibited.",
                farm_id=job.farm_id,
            )
            ModelRegistry.register_model(cand_meta)

            now = datetime.now(timezone.utc)
            job.status = "COMPLETED"
            job.current_stage = "COMPLETED"
            job.progress_pct = 100.0
            job.completed_at = now
            job.runtime_seconds = round(time.perf_counter() - t0, 3)
            job.evaluation_results = {
                "evaluation_id": eval_id,
                "metrics": train_out["evaluation_metrics"],
                "best_hyperparameters": train_out["best_hyperparameters"],
                "trials_executed": len(train_out["trials"]),
            }
            job.artifact_id = artifact_rec.artifact_id
            job.artifact_checksum = artifact_rec.artifact_checksum
            job.candidate_model_id = candidate_model_id
            job.candidate_model_version = candidate_version
            db.commit()
            db.refresh(job)
            return job

        except TrainingJobCancelledError as ce:
            job.status = "CANCELLED"
            job.current_stage = "CANCELLED"
            job.completed_at = datetime.now(timezone.utc)
            job.runtime_seconds = round(time.perf_counter() - t0, 3)
            job.error_message = sanitize_for_log(str(ce))
            db.commit()
            db.refresh(job)
            return job

        except Exception as e:
            logger.error("Training job %s failed: %s", job_id, sanitize_for_log(str(e)), exc_info=True)
            job.status = "FAILED"
            job.current_stage = "FAILED"
            job.completed_at = datetime.now(timezone.utc)
            job.runtime_seconds = round(time.perf_counter() - t0, 3)
            job.failure_category = type(e).__name__
            job.error_message = f"TRAINING_ERROR: {type(e).__name__} — {sanitize_for_log(str(e))[:240]}"
            db.commit()
            db.refresh(job)
            return job
