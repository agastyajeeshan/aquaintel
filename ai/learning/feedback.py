"""
AquaIntel — Verified Ground-Truth Feedback Engine
Integrates sensor measurements, laboratory PCR assays, veterinarian reviews,
measured shrimp ABW/biomass, harvest outcomes, and feeding observations.

Scientific & Governance Guarantees:
- Lifecycle: PENDING -> UNDER_REVIEW -> VERIFIED / REJECTED -> SUPERSEDED
- Preserves full revision history for every edit or superseding entry
- User agreement with an AI prediction is NOT scientific ground truth
- Dispensed feed (FeedingLog) is NOT biological metabolic consumption
- Only eligible VERIFIED non-simulated records enter real-world supervised training
"""

import uuid
from datetime import datetime, timezone
from enum import Enum
from typing import Dict, Any, List, Optional, Tuple

from sqlalchemy.orm import Session
from sqlalchemy import desc

try:
    from app.models import VerifiedFeedbackRecord, PredictionRecord, Pond
except ImportError:
    from backend.app.models.models import VerifiedFeedbackRecord, PredictionRecord, Pond


class FeedbackType(str, Enum):
    SENSOR_MEASUREMENT = "SENSOR_MEASUREMENT"
    LAB_PCR_DISEASE = "LAB_PCR_DISEASE"
    EXPERT_DISEASE_REVIEW = "EXPERT_DISEASE_REVIEW"
    MEASURED_ABW = "MEASURED_ABW"
    VERIFIED_BIOMASS = "VERIFIED_BIOMASS"
    HARVEST_MEASUREMENT = "HARVEST_MEASUREMENT"
    FEEDING_OBSERVATION = "FEEDING_OBSERVATION"


class VerificationStatus(str, Enum):
    PENDING = "PENDING"
    UNDER_REVIEW = "UNDER_REVIEW"
    VERIFIED = "VERIFIED"
    REJECTED = "REJECTED"
    SUPERSEDED = "SUPERSEDED"


ALLOWED_FEEDBACK_TRANSITIONS = {
    VerificationStatus.PENDING: {VerificationStatus.UNDER_REVIEW, VerificationStatus.VERIFIED, VerificationStatus.REJECTED},
    VerificationStatus.UNDER_REVIEW: {VerificationStatus.VERIFIED, VerificationStatus.REJECTED, VerificationStatus.PENDING},
    VerificationStatus.VERIFIED: {VerificationStatus.SUPERSEDED, VerificationStatus.REJECTED},
    VerificationStatus.REJECTED: {VerificationStatus.UNDER_REVIEW, VerificationStatus.SUPERSEDED},
    VerificationStatus.SUPERSEDED: set(),
}


class VerifiedFeedbackService:
    """
    Manages submission, expert/lab review, lifecycle transitions, revision history,
    and training-eligibility screening for feedback records.
    """

    DOMAIN_MAPPING = {
        FeedbackType.SENSOR_MEASUREMENT: "WATER_QUALITY",
        FeedbackType.LAB_PCR_DISEASE: "DISEASE_RISK",
        FeedbackType.EXPERT_DISEASE_REVIEW: "DISEASE_RISK",
        FeedbackType.MEASURED_ABW: "GROWTH_BIOMASS",
        FeedbackType.VERIFIED_BIOMASS: "GROWTH_BIOMASS",
        FeedbackType.HARVEST_MEASUREMENT: "GROWTH_BIOMASS",
        FeedbackType.FEEDING_OBSERVATION: "SMART_FEEDING",
    }

    @classmethod
    def _evaluate_training_eligibility(
        cls,
        fb_type: FeedbackType,
        verification_method: str,
        label_source: str,
        provenance: str,
        is_simulated: bool,
        verification_status: VerificationStatus,
    ) -> Tuple[bool, str]:
        """
        Determines whether a feedback record can legally enter supervised training.
        Strictly enforces:
        - Must be VERIFIED and non-simulated
        - User agreement ('USER_AGREEMENT') never qualifies as ground truth
        - Disease labels require LAB_PCR or CERTIFIED_EXPERT review
        - Feeding observations tagged as dispensed adherence cannot train biological consumption models
        """
        if verification_status != VerificationStatus.VERIFIED:
            return False, f"Verification status is {verification_status.value} (requires VERIFIED)."
        if is_simulated or provenance.upper() in {"SIMULATED_DATA", "SYNTHETIC_DATA"}:
            return False, "Simulated/synthetic provenance excluded from verified field training."
        if verification_method.upper() in {"USER_AGREEMENT", "UI_THUMBS_UP", "AI_PREDICTION_ECHO"}:
            return False, "User agreement with an AI prediction does not establish scientific ground truth."
        if fb_type in {FeedbackType.LAB_PCR_DISEASE, FeedbackType.EXPERT_DISEASE_REVIEW}:
            if verification_method.upper() not in {"LAB_PCR_ASSAY", "CERTIFIED_VET_PATHOLOGY", "HISTOPATHOLOGY", "EXPERT_CHECK_TRAY_NECROPSY"}:
                return False, "Disease ground truth requires laboratory PCR or certified specialist verification."
        if fb_type == FeedbackType.FEEDING_OBSERVATION and provenance.upper() == "DISPENSED_FEED_ADHERENCE":
            return False, "Dispensed feed logs measure adherence only, not measured biological consumption."
        return True, "ELIGIBLE"

    @classmethod
    def submit_feedback(
        cls,
        db: Session,
        farm_id: int,
        feedback_type: str,
        label_value: Dict[str, Any],
        observation_timestamp: datetime,
        verification_method: str,
        label_source: str,
        provenance: str,
        submitted_by: str,
        pond_id: Optional[int] = None,
        prediction_id: Optional[str] = None,
        observation_ref: Optional[str] = None,
        domain: Optional[str] = None,
        data_quality_status: str = "SUFFICIENT_DATA",
        is_simulated: bool = False,
        notes: Optional[str] = None,
    ) -> VerifiedFeedbackRecord:
        fb_enum = FeedbackType(feedback_type.upper())
        resolved_domain = (domain or cls.DOMAIN_MAPPING[fb_enum]).upper()

        if pond_id is not None:
            pond = db.query(Pond).filter(Pond.id == pond_id).first()
            if not pond or pond.farm_id != farm_id:
                raise PermissionError(f"Pond {pond_id} does not belong to authorized farm {farm_id}.")

        if prediction_id is not None:
            pred = db.query(PredictionRecord).filter(PredictionRecord.prediction_id == prediction_id).first()
            if not pred or pred.farm_id != farm_id:
                raise PermissionError(f"Prediction '{prediction_id}' not found on authorized farm {farm_id}.")
            if pond_id is not None and pred.pond_id is not None and pred.pond_id != pond_id:
                raise ValueError("Prediction pond_id does not match feedback pond_id.")
            if obs_ts := observation_timestamp:
                if obs_ts.tzinfo is None:
                    obs_ts = obs_ts.replace(tzinfo=timezone.utc)
                pred_ts = pred.prediction_timestamp
                if pred_ts and pred_ts.tzinfo is None:
                    pred_ts = pred_ts.replace(tzinfo=timezone.utc)
                if pred_ts and obs_ts < pred_ts:
                    raise ValueError(
                        "Temporal leakage check failed: Observation timestamp precedes prediction issuance timestamp."
                    )

        now = datetime.now(timezone.utc)
        fb_id = f"FB-{uuid.uuid4().hex[:12].upper()}"
        init_revision = {
            "revision": 1,
            "status": VerificationStatus.PENDING.value,
            "label_value": label_value,
            "changed_by": submitted_by,
            "notes": notes or "Initial submission",
            "timestamp": now.isoformat(),
        }

        rec = VerifiedFeedbackRecord(
            feedback_id=fb_id,
            prediction_id=prediction_id,
            farm_id=farm_id,
            pond_id=pond_id,
            domain=resolved_domain,
            feedback_type=fb_enum.value,
            observation_ref=observation_ref,
            observation_timestamp=observation_timestamp,
            label_value=label_value,
            verification_method=verification_method,
            verification_status=VerificationStatus.PENDING.value,
            reviewer_identity=None,
            reviewer_notes=notes,
            label_source=label_source,
            data_quality_status=data_quality_status,
            provenance=provenance,
            is_simulated=bool(is_simulated),
            training_eligible=False,
            revision_number=1,
            revision_history=[init_revision],
            created_at=now,
            updated_at=now,
        )
        db.add(rec)
        db.commit()
        db.refresh(rec)
        return rec

    @classmethod
    def transition_feedback(
        cls,
        db: Session,
        feedback_id: str,
        farm_id: int,
        target_status: str,
        reviewer_identity: str,
        notes: Optional[str] = None,
        updated_label_value: Optional[Dict[str, Any]] = None,
        verification_method: Optional[str] = None,
    ) -> VerifiedFeedbackRecord:
        rec = db.query(VerifiedFeedbackRecord).filter(
            VerifiedFeedbackRecord.feedback_id == feedback_id,
            VerifiedFeedbackRecord.farm_id == farm_id,
        ).first()
        if not rec:
            raise LookupError(f"Feedback '{feedback_id}' not found on authorized farm {farm_id}.")

        curr_enum = VerificationStatus(rec.verification_status)
        tgt_enum = VerificationStatus(target_status.upper())

        if tgt_enum not in ALLOWED_FEEDBACK_TRANSITIONS.get(curr_enum, set()):
            raise ValueError(
                f"Invalid feedback transition from {curr_enum.value} to {tgt_enum.value}."
            )

        now = datetime.now(timezone.utc)
        if updated_label_value is not None:
            rec.label_value = updated_label_value
        if verification_method is not None:
            rec.verification_method = verification_method

        eligible, eligibility_note = cls._evaluate_training_eligibility(
            fb_type=FeedbackType(rec.feedback_type),
            verification_method=rec.verification_method,
            label_source=rec.label_source,
            provenance=rec.provenance,
            is_simulated=rec.is_simulated,
            verification_status=tgt_enum,
        )

        rec.verification_status = tgt_enum.value
        rec.reviewer_identity = reviewer_identity
        if notes:
            rec.reviewer_notes = notes
        rec.training_eligible = eligible
        rec.revision_number = int(rec.revision_number) + 1
        history = list(rec.revision_history or [])
        history.append({
            "revision": rec.revision_number,
            "previous_status": curr_enum.value,
            "new_status": tgt_enum.value,
            "label_value": rec.label_value,
            "changed_by": reviewer_identity,
            "notes": notes or eligibility_note,
            "training_eligible": eligible,
            "timestamp": now.isoformat(),
        })
        rec.revision_history = history
        rec.updated_at = now

        db.commit()
        db.refresh(rec)
        return rec

    @classmethod
    def supersede_feedback(
        cls,
        db: Session,
        old_feedback_id: str,
        farm_id: int,
        new_label_value: Dict[str, Any],
        reviewer_identity: str,
        verification_method: str,
        provenance: str,
        notes: Optional[str] = None,
    ) -> Tuple[VerifiedFeedbackRecord, VerifiedFeedbackRecord]:
        """Marks an existing feedback entry SUPERSEDED and creates a linked verified successor."""
        old_rec = db.query(VerifiedFeedbackRecord).filter(
            VerifiedFeedbackRecord.feedback_id == old_feedback_id,
            VerifiedFeedbackRecord.farm_id == farm_id,
        ).first()
        if not old_rec:
            raise LookupError(f"Feedback '{old_feedback_id}' not found on authorized farm {farm_id}.")

        cls.transition_feedback(
            db=db,
            feedback_id=old_feedback_id,
            farm_id=farm_id,
            target_status=VerificationStatus.SUPERSEDED.value,
            reviewer_identity=reviewer_identity,
            notes=notes or "Superseded by updated laboratory/expert record",
        )
        new_rec = cls.submit_feedback(
            db=db,
            farm_id=farm_id,
            feedback_type=old_rec.feedback_type,
            label_value=new_label_value,
            observation_timestamp=old_rec.observation_timestamp,
            verification_method=verification_method,
            label_source=old_rec.label_source,
            provenance=provenance,
            submitted_by=reviewer_identity,
            pond_id=old_rec.pond_id,
            prediction_id=old_rec.prediction_id,
            observation_ref=old_rec.observation_ref,
            domain=old_rec.domain,
            is_simulated=old_rec.is_simulated,
            notes=f"Supersedes {old_feedback_id}: {notes or ''}",
        )
        new_rec.revision_number = old_rec.revision_number + 1
        new_rec.revision_history = list(old_rec.revision_history or []) + list(new_rec.revision_history or [])
        db.commit()
        db.refresh(new_rec)
        return old_rec, new_rec

    @classmethod
    def list_feedback(
        cls,
        db: Session,
        farm_id: int,
        domain: Optional[str] = None,
        verification_status: Optional[str] = None,
        training_eligible_only: bool = False,
        skip: int = 0,
        limit: int = 50,
    ) -> Tuple[List[VerifiedFeedbackRecord], int]:
        q = db.query(VerifiedFeedbackRecord).filter(VerifiedFeedbackRecord.farm_id == farm_id)
        if domain:
            q = q.filter(VerifiedFeedbackRecord.domain == domain.upper())
        if verification_status:
            q = q.filter(VerifiedFeedbackRecord.verification_status == verification_status.upper())
        if training_eligible_only:
            q = q.filter(VerifiedFeedbackRecord.training_eligible.is_(True))
        total = q.count()
        items = q.order_by(desc(VerifiedFeedbackRecord.created_at)).offset(skip).limit(limit).all()
        return items, total
