"""
AquaIntel — Model Governance, Controlled Promotion & Rollback Service
Enforces strict separation between candidate training, human ADMIN approval,
isolated test-environment promotion, and governance-checked rollback.
"""

import threading
import uuid
from datetime import datetime, timezone
from typing import Dict, Any, Optional, List

from sqlalchemy.orm import Session
from sqlalchemy import desc

try:
    from app.models import (
        ModelArtifactRecord,
        ModelEvaluationRecord,
        ModelApprovalRecord,
        ModelPromotionRecord,
        AuditLog,
    )
except ImportError:
    from backend.app.models.models import (
        ModelArtifactRecord,
        ModelEvaluationRecord,
        ModelApprovalRecord,
        ModelPromotionRecord,
        AuditLog,
    )

from ai.registry.model_registry import ModelRegistry, ModelLifecycleStatus, ModelDeploymentStatus
from ai.training.artifact_manager import ModelArtifactManager


class GovernanceViolationError(PermissionError):
    """Raised when an operation attempts to bypass model governance or role requirements."""


class ModelGovernanceService:
    """
    Authoritative platform-level model governance & promotion workflow.
    - Farm managers cannot override platform-level ADMIN approval.
    - Synthetic & insufficient-evidence candidates cannot be promoted to live production.
    - Promotion concurrency lock prevents partial/raced active-model state transitions.
    - Phase 4D.4 restricts promotions strictly to TEST_ISOLATED, STAGING, or SHADOW.
    """

    _promotion_lock = threading.Lock()
    ALLOWED_TEST_ENVIRONMENTS = {"TEST_ISOLATED", "STAGING", "SHADOW"}

    @staticmethod
    def _validate_bundle_preprocessing(bundle: Any, art_rec: ModelArtifactRecord) -> None:
        """Blocks legacy or malformed joblib_sklearn_verified bundles lacking fitted training preprocessing."""
        if art_rec.artifact_format == "joblib_sklearn_verified":
            if not isinstance(bundle, dict):
                raise GovernanceViolationError("Invalid artifact payload: expected dict bundle.")
            prep = bundle.get("preprocessing")
            if not isinstance(prep, dict) or not prep.get("scaler_means") or not prep.get("scaler_scales"):
                raise GovernanceViolationError(
                    f"Governance Lock: Artifact '{art_rec.model_id}:{art_rec.model_version}' lacks saved fitted training preprocessing "
                    "parameters (legacy unscaled artifact; retraining required)."
                )

    @classmethod
    def invalidate_legacy_unscaled_artifacts(cls, db: Session) -> List[str]:
        """
        Audits stored candidate artifacts without modifying/destroying historical evidence:
        marks unscaled legacy joblib artifacts as LEGACY_INCOMPATIBLE and marks their
        evaluations with a known limitation notice so they cannot pass governance.
        """
        invalidated: List[str] = []
        arts = db.query(ModelArtifactRecord).filter(
            ModelArtifactRecord.artifact_format == "joblib_sklearn_verified"
        ).all()
        for art in arts:
            try:
                bundle, _ = ModelArtifactManager.verify_and_load_artifact(db, art.model_id, art.model_version, farm_id=art.farm_id)
                cls._validate_bundle_preprocessing(bundle, art)
            except GovernanceViolationError:
                art.approval_status = "LEGACY_INCOMPATIBLE"
                evs = db.query(ModelEvaluationRecord).filter(
                    ModelEvaluationRecord.model_id == art.model_id,
                    ModelEvaluationRecord.model_version == art.model_version,
                ).all()
                for ev in evs:
                    lims = list(ev.known_limitations or [])
                    msg = "SUPERSEDED_LEGACY_PREPROCESSING: Artifact lacks fitted training scaling parameters; metrics invalidated."
                    if msg not in lims:
                        lims.append(msg)
                        ev.known_limitations = lims
                    m_copy = dict(ev.metrics or {})
                    m_copy["status"] = "INVALID_LEGACY_PREPROCESSING"
                    ev.metrics = m_copy
                invalidated.append(f"{art.model_id}:{art.model_version}")
            except Exception:
                continue
        if invalidated:
            db.commit()
        return invalidated

    @classmethod
    def request_approval(
        cls,
        db: Session,
        model_id: str,
        model_version: str,
        requested_by: str,
        rationale: str,
        evaluation_id: Optional[str] = None,
        farm_id: Optional[int] = None,
    ) -> ModelApprovalRecord:
        art = ModelArtifactManager.get_artifact_record(db, model_id, model_version, farm_id=farm_id)
        if not art:
            raise LookupError(f"Model artifact '{model_id}:{model_version}' not found.")

        ev = None
        if evaluation_id:
            ev = db.query(ModelEvaluationRecord).filter(
                ModelEvaluationRecord.evaluation_id == evaluation_id
            ).first()
            if ev and art.farm_id is not None and ev.farm_id is not None and ev.farm_id != art.farm_id:
                raise GovernanceViolationError("Evaluation record farm_id does not match artifact farm ownership.")
        else:
            ev = db.query(ModelEvaluationRecord).filter(
                ModelEvaluationRecord.model_id == model_id,
                ModelEvaluationRecord.model_version == model_version,
            ).order_by(desc(ModelEvaluationRecord.evaluated_at)).first()

        if not ev:
            raise GovernanceViolationError("Cannot request approval without an independent ModelEvaluationRecord.")

        rec = ModelApprovalRecord(
            approval_id=f"APPR-{uuid.uuid4().hex[:12].upper()}",
            farm_id=art.farm_id,
            model_id=model_id,
            model_version=model_version,
            domain=art.domain,
            decision="REQUESTED",
            requested_by=requested_by,
            rationale=rationale,
            evidence_summary={"evaluation_id": ev.evaluation_id, "metrics": ev.metrics, "is_synthetic": art.is_synthetic},
            evaluation_id=ev.evaluation_id,
            created_at=datetime.now(timezone.utc),
        )
        db.add(rec)
        db.commit()
        db.refresh(rec)
        return rec

    @classmethod
    def decide_approval(
        cls,
        db: Session,
        model_id: str,
        model_version: str,
        decision: str,
        decider_username: str,
        decider_role: str,
        rationale: str,
        evaluation_id: Optional[str] = None,
        farm_id: Optional[int] = None,
        decider_is_platform_admin: Optional[bool] = None,
    ) -> ModelApprovalRecord:
        """
        Approves or rejects a candidate model.
        Requires platform ADMIN privileges; Farm Managers, Operators, Demo Viewers, and non-platform ADMINs (when flag explicit) are blocked.
        """
        if decider_role not in {"ADMIN", "PLATFORM_ADMIN"} or decider_is_platform_admin is False:
            raise GovernanceViolationError(
                f"Platform ADMIN privileges required for model governance decision (got '{decider_role}')."
            )
        dec = decision.upper().strip()
        if dec not in {"APPROVED", "REJECTED", "REVOKED"}:
            raise ValueError(f"Decision must be APPROVED, REJECTED, or REVOKED (got '{decision}').")

        art = ModelArtifactManager.get_artifact_record(db, model_id, model_version, farm_id=farm_id)
        if not art:
            raise LookupError(f"Model artifact '{model_id}:{model_version}' not found.")

        ev_query = db.query(ModelEvaluationRecord).filter(
            ModelEvaluationRecord.model_id == model_id,
            ModelEvaluationRecord.model_version == model_version,
        )
        if evaluation_id:
            ev = ev_query.filter(ModelEvaluationRecord.evaluation_id == evaluation_id).first()
        else:
            ev = ev_query.order_by(desc(ModelEvaluationRecord.evaluated_at)).first()

        if dec == "APPROVED":
            if art.is_synthetic:
                raise GovernanceViolationError(
                    f"Governance Lock: Synthetic model '{model_id}:{model_version}' cannot be APPROVED for commercial deployment."
                )
            if not ev or ev.is_synthetic or ev.sample_count < 20:
                raise GovernanceViolationError(
                    f"Governance Lock: Model '{model_id}:{model_version}' lacks minimum independent empirical evaluation evidence (>= 20 non-synthetic samples)."
                )
            if (ev.metrics or {}).get("status") == "INVALID_LEGACY_PREPROCESSING":
                raise GovernanceViolationError("Governance Lock: Evaluation metrics were invalidated due to legacy missing preprocessing.")
            # Verify SHA-256 artifact integrity & fitted preprocessing contract prior to approval
            bundle, _ = ModelArtifactManager.verify_and_load_artifact(db, model_id, model_version, farm_id=art.farm_id)
            cls._validate_bundle_preprocessing(bundle, art)

        art.approval_status = dec
        if dec == "APPROVED" and ev and getattr(ev, "evaluation_id", None):
            art.evaluation_id = ev.evaluation_id
        # Sync exact version entry in ModelRegistry if present
        reg_model = (
            ModelRegistry._versions.get((art.farm_id, model_id, model_version))
            or ModelRegistry.get_model(model_id, db=db, farm_id=art.farm_id, model_version=model_version)
        )
        if reg_model:
            if dec == "APPROVED" and ev:
                reg_model.evaluation_metrics = dict(ev.metrics or reg_model.evaluation_metrics)
                reg_model.validation_statuses = [
                    s for s in (reg_model.validation_statuses or []) if s != "INSUFFICIENT_EVIDENCE"
                ]
                if "STATISTICALLY_EVALUATED" not in reg_model.validation_statuses:
                    reg_model.validation_statuses.append("STATISTICALLY_EVALUATED")
            target_lc = ModelLifecycleStatus.APPROVED if dec == "APPROVED" else (
                ModelLifecycleStatus.REJECTED if dec == "REJECTED" else ModelLifecycleStatus.RETIRED
            )
            ModelRegistry.update_lifecycle_status(
                model_id=model_id,
                new_status=target_lc,
                changed_by=decider_username,
                reason=rationale,
                approved_by=decider_username if dec == "APPROVED" else None,
                model_version=model_version,
                farm_id=art.farm_id,
            )

        rec = ModelApprovalRecord(
            approval_id=f"APPR-{uuid.uuid4().hex[:12].upper()}",
            farm_id=art.farm_id,
            model_id=model_id,
            model_version=model_version,
            domain=art.domain,
            decision=dec,
            requested_by=art.training_job_id or decider_username,
            decided_by=decider_username,
            decider_role=decider_role,
            rationale=rationale,
            evidence_summary={"evaluation_id": ev.evaluation_id if ev else None, "artifact_checksum": art.artifact_checksum},
            evaluation_id=evaluation_id or (ev.evaluation_id if ev else None),
            created_at=datetime.now(timezone.utc),
        )
        db.add(rec)
        db.add(AuditLog(
            username=decider_username,
            action=f"MODEL_GOVERNANCE_{dec}",
            resource_type="MODEL_ARTIFACT",
            resource_id=f"{model_id}:{model_version}",
            details={"decision": dec, "rationale": rationale, "checksum": art.artifact_checksum, "farm_id": art.farm_id},
        ))
        db.commit()
        db.refresh(rec)
        return rec

    @classmethod
    def promote_to_environment(
        cls,
        db: Session,
        domain: str,
        target_model_id: str,
        target_model_version: str,
        environment: str,
        authorized_by: str,
        authorized_role: str,
        reason: str,
        expected_feature_schema_version: Optional[str] = None,
        farm_id: Optional[int] = None,
        authorized_is_platform_admin: Optional[bool] = None,
    ) -> ModelPromotionRecord:
        """
        Controlled promotion inside isolated test/staging/shadow environments only.
        Blocks live production promotion during Phase 4D.4 and enforces all durable governance checks.
        """
        if authorized_role not in {"ADMIN", "PLATFORM_ADMIN"} or authorized_is_platform_admin is False:
            raise GovernanceViolationError("Platform ADMIN authorization required to promote models.")

        env = environment.upper().strip()
        if env not in cls.ALLOWED_TEST_ENVIRONMENTS:
            raise GovernanceViolationError(
                f"Live production promotion is locked in Phase 4D.4. Allowed environments: {sorted(cls.ALLOWED_TEST_ENVIRONMENTS)}"
            )

        with cls._promotion_lock:
            q = db.query(ModelArtifactRecord).filter(
                ModelArtifactRecord.model_id == target_model_id,
                ModelArtifactRecord.model_version == target_model_version,
                ModelArtifactRecord.domain == domain.upper(),
            )
            if farm_id is not None:
                art = q.filter((ModelArtifactRecord.farm_id == farm_id) | (ModelArtifactRecord.farm_id.is_(None))).first()
            else:
                art = q.first()
            if not art:
                raise LookupError(f"Artifact '{target_model_id}:{target_model_version}' not found for domain '{domain}'.")

            effective_farm_id = farm_id if farm_id is not None else art.farm_id
            if art.farm_id is not None and effective_farm_id is not None and art.farm_id != effective_farm_id:
                raise GovernanceViolationError("Tenant isolation: promotion farm_id does not match artifact farm ownership.")

            if art.approval_status != "APPROVED":
                raise GovernanceViolationError(
                    f"Promotion blocked: Artifact approval_status is '{art.approval_status}' (requires APPROVED)."
                )
            if art.is_synthetic:
                raise GovernanceViolationError("Promotion blocked: Synthetic artifacts cannot be promoted.")

            # Verify durable ModelRegistry gate for the EXACT target version (survives restarts!)
            reg_ok, reg_reason = ModelRegistry.can_deploy_production(
                target_model_id,
                db=db,
                model_version=target_model_version,
                farm_id=art.farm_id,
            )
            if not reg_ok:
                raise GovernanceViolationError(f"Promotion blocked by ModelRegistry gate: {reg_reason}")

            # Verify artifact SHA-256 integrity and preprocessing contract
            bundle, _ = ModelArtifactManager.verify_and_load_artifact(
                db, target_model_id, target_model_version, farm_id=art.farm_id
            )
            cls._validate_bundle_preprocessing(bundle, art)

            # Verify feature schema compatibility
            if expected_feature_schema_version and art.feature_schema_version != expected_feature_schema_version:
                raise GovernanceViolationError(
                    f"Feature schema mismatch: expected '{expected_feature_schema_version}', artifact has '{art.feature_schema_version}'."
                )

            # Find previous active promoted record in this environment & tenant scope
            prev_q = db.query(ModelPromotionRecord).filter(
                ModelPromotionRecord.domain == domain.upper(),
                ModelPromotionRecord.environment == env,
                ModelPromotionRecord.status == "COMPLETED",
            )
            if effective_farm_id is not None:
                prev_q = prev_q.filter(ModelPromotionRecord.farm_id == effective_farm_id)
            else:
                prev_q = prev_q.filter(ModelPromotionRecord.farm_id.is_(None))
            prev = prev_q.order_by(desc(ModelPromotionRecord.created_at)).first()

            rec = ModelPromotionRecord(
                promotion_id=f"PROM-{uuid.uuid4().hex[:12].upper()}",
                domain=domain.upper(),
                farm_id=effective_farm_id,
                environment=env,
                target_model_id=target_model_id,
                target_model_version=target_model_version,
                previous_model_id=prev.target_model_id if prev else None,
                previous_model_version=prev.target_model_version if prev else None,
                action="PROMOTE",
                authorized_by=authorized_by,
                reason=reason,
                artifact_checksum_verified=True,
                feature_schema_compatible=True,
                status="COMPLETED",
                created_at=datetime.now(timezone.utc),
            )
            db.add(rec)
            db.commit()
            db.refresh(rec)
            return rec

    @classmethod
    def rollback_environment(
        cls,
        db: Session,
        domain: str,
        environment: str,
        authorized_by: str,
        authorized_role: str,
        reason: str,
        farm_id: Optional[int] = None,
        authorized_is_platform_admin: Optional[bool] = None,
    ) -> ModelPromotionRecord:
        """
        Rolls back active model in TEST_ISOLATED / STAGING / SHADOW to the previous approved version.
        Still verifies artifact integrity, preprocessing contract, and APPROVED governance state before restoring.
        """
        if authorized_role not in {"ADMIN", "PLATFORM_ADMIN"} or authorized_is_platform_admin is False:
            raise GovernanceViolationError("Platform ADMIN authorization required to execute rollback.")

        env = environment.upper().strip()
        if env not in cls.ALLOWED_TEST_ENVIRONMENTS:
            raise GovernanceViolationError(f"Unsupported environment '{environment}' for rollback.")

        with cls._promotion_lock:
            cur_q = db.query(ModelPromotionRecord).filter(
                ModelPromotionRecord.domain == domain.upper(),
                ModelPromotionRecord.environment == env,
                ModelPromotionRecord.status == "COMPLETED",
            )
            if farm_id is not None:
                cur_q = cur_q.filter(ModelPromotionRecord.farm_id == farm_id)
            current = cur_q.order_by(desc(ModelPromotionRecord.created_at)).first()

            if not current or not current.previous_model_id or not current.previous_model_version:
                raise LookupError(f"No previous promoted version recorded for domain '{domain}' in '{env}'.")

            prev_id = current.previous_model_id
            prev_ver = current.previous_model_version

            # Rollback must NOT bypass governance checks!
            prev_art = ModelArtifactManager.get_artifact_record(db, prev_id, prev_ver, farm_id=current.farm_id)
            if not prev_art or prev_art.approval_status != "APPROVED":
                raise GovernanceViolationError(
                    f"Rollback blocked: Target previous model '{prev_id}:{prev_ver}' is no longer in APPROVED state."
                )

            bundle, _ = ModelArtifactManager.verify_and_load_artifact(db, prev_id, prev_ver, farm_id=prev_art.farm_id)
            cls._validate_bundle_preprocessing(bundle, prev_art)

            rec = ModelPromotionRecord(
                promotion_id=f"RBACK-{uuid.uuid4().hex[:12].upper()}",
                domain=domain.upper(),
                farm_id=farm_id if farm_id is not None else current.farm_id,
                environment=env,
                target_model_id=prev_id,
                target_model_version=prev_ver,
                previous_model_id=current.target_model_id,
                previous_model_version=current.target_model_version,
                action="ROLLBACK",
                authorized_by=authorized_by,
                reason=reason,
                artifact_checksum_verified=True,
                feature_schema_compatible=True,
                status="COMPLETED",
                created_at=datetime.now(timezone.utc),
            )
            db.add(rec)
            db.commit()
            db.refresh(rec)
            return rec
