"""
AquaIntel — Active Learning Candidate Selection & Review Queue Engine
Selects high-value predictions and observations for human expert / laboratory review.

Strict Scientific Rules:
- Uses ONLY real model outputs (actual predicted probabilities, observed errors,
  conformal uncertainty bounds, drift indicators, or feature diversity).
- NEVER fabricates confidence or uncertainty metrics when absent from predictions.
- Explicitly labels confidence-based selection from uncalibrated models as HEURISTIC_UNCALIBRATED.
- Active learning NEVER automatically assigns clinical disease diagnoses.
- Enforces duplicate prevention, configurable budgets, class diversity, and tenant isolation.
"""

import math
import uuid
from datetime import datetime, timezone
from enum import Enum
from typing import Dict, Any, List, Optional, Tuple

import numpy as np
from sqlalchemy.orm import Session
from sqlalchemy import desc

try:
    from app.models import (
        ActiveLearningCandidateRecord,
        PredictionRecord,
        PredictionObservationMatch,
        ModelDriftLog,
    )
except ImportError:
    from backend.app.models.models import (
        ActiveLearningCandidateRecord,
        PredictionRecord,
        PredictionObservationMatch,
        ModelDriftLog,
    )

from .feedback import VerifiedFeedbackService, FeedbackType, VerificationStatus


class SelectionStrategy(str, Enum):
    LOW_CONFIDENCE = "LOW_CONFIDENCE"
    PREDICTIVE_ENTROPY = "PREDICTIVE_ENTROPY"
    MARGIN_SAMPLING = "MARGIN_SAMPLING"
    HIGH_PREDICTION_ERROR = "HIGH_PREDICTION_ERROR"
    HIGH_UNCERTAINTY = "HIGH_UNCERTAINTY"
    RARE_CLASS = "RARE_CLASS"
    FEATURE_DIVERSITY = "FEATURE_DIVERSITY"
    DRIFT_RELATED = "DRIFT_RELATED"


class ActiveLearningEngine:
    """
    Human-in-the-loop active learning candidate prioritization service.
    """

    RARE_OR_CRITICAL_DISEASE_CLASSES = {"WSSV", "AHPND_EMS", "YHV", "BLACK_GILL", "EHP"}

    @staticmethod
    def _extract_class_probs(pred_value: Dict[str, Any]) -> Optional[Dict[str, float]]:
        """Extracts genuine class probability distribution if present; returns None if absent."""
        if not isinstance(pred_value, dict):
            return None
        for key in ["pathogen_probability_distribution", "pathogen_risks", "probabilities"]:
            dist = pred_value.get(key)
            if isinstance(dist, dict) and len(dist) >= 2:
                clean = {}
                for k, v in dist.items():
                    if isinstance(v, (int, float)) and 0.0 <= float(v) <= 1.0:
                        clean[str(k)] = float(v)
                    elif isinstance(v, dict) and isinstance(v.get("probability"), (int, float)):
                        clean[str(k)] = float(v["probability"])
                if len(clean) >= 2 and sum(clean.values()) > 0:
                    return clean
        return None

    @staticmethod
    def _compute_classification_scores(probs: Dict[str, float]) -> Dict[str, float]:
        vals = sorted([max(1e-12, float(v)) for v in probs.values()], reverse=True)
        total = sum(vals)
        norm = [v / total for v in vals]
        top_p = norm[0]
        second_p = norm[1] if len(norm) > 1 else 0.0
        low_conf = 1.0 - top_p
        margin_unc = 1.0 - (top_p - second_p)
        entropy = -sum(p * math.log(p) for p in norm if p > 0)
        max_entropy = math.log(len(norm)) if len(norm) > 1 else 1.0
        norm_entropy = entropy / max_entropy if max_entropy > 0 else 0.0
        return {
            "low_confidence_score": round(low_conf, 4),
            "margin_uncertainty_score": round(margin_unc, 4),
            "predictive_entropy_score": round(norm_entropy, 4),
        }

    @classmethod
    def select_candidates(
        cls,
        db: Session,
        farm_id: int,
        domain: str,
        strategies: Optional[List[str]] = None,
        review_budget: int = 10,
        max_per_class: int = 4,
        allow_simulated: bool = False,
    ) -> List[ActiveLearningCandidateRecord]:
        """
        Screens persisted predictions, matched errors, and drift windows for farm_id,
        ranks candidates by active learning strategy score while enforcing class diversity,
        prevents duplicate observation queueing, and persists new review items.
        """
        dom = domain.upper()
        req_strategies = [SelectionStrategy(s.upper()) for s in (strategies or [
            SelectionStrategy.LOW_CONFIDENCE.value,
            SelectionStrategy.PREDICTIVE_ENTROPY.value,
            SelectionStrategy.MARGIN_SAMPLING.value,
            SelectionStrategy.HIGH_PREDICTION_ERROR.value,
            SelectionStrategy.RARE_CLASS.value,
            SelectionStrategy.FEATURE_DIVERSITY.value,
            SelectionStrategy.DRIFT_RELATED.value,
        ])]

        # Fetch existing observation_refs to prevent duplicates
        existing_refs = {
            r[0]
            for r in db.query(ActiveLearningCandidateRecord.observation_ref).filter(
                ActiveLearningCandidateRecord.farm_id == farm_id,
                ActiveLearningCandidateRecord.domain == dom,
            ).all()
        }

        # Check recent active drift logs for farm
        drift_active = db.query(ModelDriftLog).filter(
            ModelDriftLog.farm_id == farm_id,
            ModelDriftLog.alert_level.in_(["WARNING", "CRITICAL"]),
        ).order_by(desc(ModelDriftLog.evaluated_at)).limit(5).all()
        has_active_drift = len(drift_active) > 0

        # Query predictions scoped cleanly to tenant
        pq = db.query(PredictionRecord).filter(
            PredictionRecord.farm_id == farm_id,
            PredictionRecord.domain == dom,
        )
        if not allow_simulated:
            pq = pq.filter(PredictionRecord.is_simulated.is_(False))
        preds = pq.order_by(desc(PredictionRecord.prediction_timestamp)).limit(150).all()

        # Precompute numeric feature centroid for diversity scoring
        feature_vectors: Dict[str, List[float]] = {}
        for p in preds:
            refs = p.input_data_refs or {}
            cur = refs.get("current_readings") if isinstance(refs.get("current_readings"), dict) else refs
            if isinstance(cur, dict):
                vec = []
                for k in ["temperature_c", "temperature", "do_mg_l", "do", "ph", "salinity_ppt", "salinity", "tan_mg_l", "ammonia"]:
                    if isinstance(cur.get(k), (int, float)):
                        vec.append(float(cur[k]))
                if len(vec) >= 2:
                    feature_vectors[p.prediction_id] = vec

        centroid = None
        if len(feature_vectors) >= 3:
            min_len = min(len(v) for v in feature_vectors.values())
            mat = np.array([v[:min_len] for v in feature_vectors.values()], dtype=float)
            centroid = np.mean(mat, axis=0)
            stds = np.std(mat, axis=0)
            stds[stds < 1e-6] = 1.0

        scored_pool: List[Dict[str, Any]] = []

        for p in preds:
            obs_ref = f"PRED:{p.prediction_id}"
            if obs_ref in existing_refs:
                continue

            conf_meta = p.confidence_or_uncertainty or {}
            cal_status = str(conf_meta.get("calibration_status", "UNCALIBRATED_EXPERIMENTAL_ESTIMATE"))
            is_uncalibrated = ("UNCALIBRATED" in cal_status.upper()) or (not conf_meta.get("statistically_calibrated", False))
            unc_label = "HEURISTIC_UNCALIBRATED" if is_uncalibrated else "CALIBRATED_CONFORMAL"

            pred_val = p.predicted_value if isinstance(p.predicted_value, dict) else {}
            probs = cls._extract_class_probs(pred_val)
            best_strategy: Optional[SelectionStrategy] = None
            best_score = -1.0
            reason = ""
            top_class_key = str(pred_val.get("top_predicted_condition") or pred_val.get("risk_category") or "UNKNOWN")

            # 1. Probability-based strategies (only when real probabilities exist — NEVER fabricated!)
            if probs is not None:
                c_scores = cls._compute_classification_scores(probs)
                if SelectionStrategy.PREDICTIVE_ENTROPY in req_strategies and c_scores["predictive_entropy_score"] > best_score:
                    best_score = c_scores["predictive_entropy_score"]
                    best_strategy = SelectionStrategy.PREDICTIVE_ENTROPY
                    reason = (
                        f"High predictive entropy ({best_score:.3f}) across pathogen classes "
                        f"({'heuristic uncalibrated model output' if is_uncalibrated else 'calibrated'})."
                    )
                if SelectionStrategy.LOW_CONFIDENCE in req_strategies and c_scores["low_confidence_score"] > best_score:
                    best_score = c_scores["low_confidence_score"]
                    best_strategy = SelectionStrategy.LOW_CONFIDENCE
                    reason = (
                        f"Low top-class confidence (1 - max_p = {best_score:.3f}; "
                        f"{'uncalibrated heuristic probability' if is_uncalibrated else 'calibrated'})."
                    )
                if SelectionStrategy.MARGIN_SAMPLING in req_strategies and c_scores["margin_uncertainty_score"] > best_score:
                    best_score = c_scores["margin_uncertainty_score"]
                    best_strategy = SelectionStrategy.MARGIN_SAMPLING
                    reason = f"Small classification probability margin (score={best_score:.3f})."

            # 2. Rare / underrepresented critical class
            if SelectionStrategy.RARE_CLASS in req_strategies:
                if top_class_key.upper() in cls.RARE_OR_CRITICAL_DISEASE_CLASSES:
                    rare_score = 0.88
                    if rare_score > best_score:
                        best_score = rare_score
                        best_strategy = SelectionStrategy.RARE_CLASS
                        reason = f"Critical/rare pathology class '{top_class_key}' requires laboratory/veterinary verification."

            # 3. High observed error from PredictionObservationMatch
            if SelectionStrategy.HIGH_PREDICTION_ERROR in req_strategies:
                err_match = db.query(PredictionObservationMatch).filter(
                    PredictionObservationMatch.prediction_id == p.prediction_id,
                    PredictionObservationMatch.error_absolute.isnot(None),
                ).order_by(desc(PredictionObservationMatch.error_absolute)).first()
                if err_match and err_match.error_absolute is not None:
                    err_score = min(1.0, float(err_match.error_absolute) / 2.0)
                    if err_score > best_score:
                        best_score = err_score
                        best_strategy = SelectionStrategy.HIGH_PREDICTION_ERROR
                        reason = (
                            f"High empirical prediction error ({err_match.error_absolute:.3f} on {err_match.variable_name})."
                        )

            # 4. High explicit uncertainty interval width
            if SelectionStrategy.HIGH_UNCERTAINTY in req_strategies:
                margin_val = conf_meta.get("interval_width") or conf_meta.get("conformal_quantile_threshold")
                if isinstance(margin_val, (int, float)) and float(margin_val) > 0:
                    unc_score = min(1.0, float(margin_val) / 3.0)
                    if unc_score > best_score:
                        best_score = unc_score
                        best_strategy = SelectionStrategy.HIGH_UNCERTAINTY
                        reason = f"Wide prediction uncertainty interval ({float(margin_val):.3f}, {unc_label})."

            # 5. Drift-related sampling
            if SelectionStrategy.DRIFT_RELATED in req_strategies and has_active_drift:
                d_score = 0.78
                if d_score > best_score:
                    best_score = d_score
                    best_strategy = SelectionStrategy.DRIFT_RELATED
                    reason = f"Prediction issued during active telemetry/prediction drift alert ({drift_active[0].metric_name}={drift_active[0].drift_score})."

            # 6. Feature diversity sampling
            if SelectionStrategy.FEATURE_DIVERSITY in req_strategies and centroid is not None and p.prediction_id in feature_vectors:
                v = np.array(feature_vectors[p.prediction_id][:len(centroid)], dtype=float)
                z_dist = float(np.linalg.norm((v - centroid) / stds))
                div_score = min(1.0, z_dist / 5.0)
                if div_score > 0.35 and div_score > best_score:
                    best_score = div_score
                    best_strategy = SelectionStrategy.FEATURE_DIVERSITY
                    reason = f"High feature-space novelty (standardized distance {z_dist:.2f} from cohort centroid)."

            if best_strategy is None or best_score < 0.0:
                continue

            scored_pool.append({
                "pred": p,
                "obs_ref": obs_ref,
                "strategy": best_strategy.value,
                "score": round(float(best_score), 4),
                "priority": int(min(100, max(1, round(best_score * 100)))),
                "reason": reason,
                "uncertainty_classification": unc_label,
                "class_key": top_class_key,
                "predicted_summary": pred_val,
                "feature_snapshot": p.input_data_refs or {},
            })

        # Rank descending by score & enforce class diversity cap + review budget
        scored_pool.sort(key=lambda x: x["score"], reverse=True)
        selected: List[ActiveLearningCandidateRecord] = []
        class_counts: Dict[str, int] = {}
        now = datetime.now(timezone.utc)

        for item in scored_pool:
            if len(selected) >= review_budget:
                break
            ckey = item["class_key"]
            if class_counts.get(ckey, 0) >= max_per_class:
                continue

            p = item["pred"]
            cand = ActiveLearningCandidateRecord(
                candidate_id=f"ALC-{uuid.uuid4().hex[:12].upper()}",
                domain=dom,
                model_id=p.model_id,
                model_version=p.model_version,
                dataset_ref=p.training_dataset_version,
                observation_ref=item["obs_ref"],
                prediction_id=p.prediction_id,
                farm_id=farm_id,
                pond_id=p.pond_id,
                selection_strategy=item["strategy"],
                selection_score=item["score"],
                selection_reason=item["reason"],
                uncertainty_classification=item["uncertainty_classification"],
                predicted_summary=item["predicted_summary"],
                feature_snapshot=item["feature_snapshot"],
                review_priority=item["priority"],
                review_status="PENDING",
                created_at=now,
            )
            db.add(cand)
            selected.append(cand)
            class_counts[ckey] = class_counts.get(ckey, 0) + 1

        if selected:
            db.commit()
            for c in selected:
                db.refresh(c)

        return selected

    @classmethod
    def submit_human_review(
        cls,
        db: Session,
        candidate_id: str,
        farm_id: int,
        reviewer_identity: str,
        verified_label: Dict[str, Any],
        verification_method: str,
        label_source: str,
        provenance: str = "EXPERT_ANNOTATED",
        dismiss: bool = False,
        notes: Optional[str] = None,
    ) -> Tuple[ActiveLearningCandidateRecord, Optional[Any]]:
        """
        Records a human expert / lab technician review on an active learning candidate.
        Active learning NEVER auto-diagnoses clinical disease: clinical disease verification
        requires LAB_PCR_ASSAY or CERTIFIED_VET_PATHOLOGY method and routes through VerifiedFeedbackService.
        """
        cand = db.query(ActiveLearningCandidateRecord).filter(
            ActiveLearningCandidateRecord.candidate_id == candidate_id,
            ActiveLearningCandidateRecord.farm_id == farm_id,
        ).first()
        if not cand:
            raise LookupError(f"Active learning candidate '{candidate_id}' not found on farm {farm_id}.")

        now = datetime.now(timezone.utc)
        if dismiss:
            cand.review_status = "DISMISSED"
            cand.reviewer_identity = reviewer_identity
            cand.reviewed_at = now
            db.commit()
            db.refresh(cand)
            return cand, None

        fb_type = (
            FeedbackType.LAB_PCR_DISEASE.value
            if verification_method.upper() == "LAB_PCR_ASSAY"
            else (
                FeedbackType.EXPERT_DISEASE_REVIEW.value
                if cand.domain == "DISEASE_RISK"
                else (
                    FeedbackType.MEASURED_ABW.value
                    if cand.domain == "GROWTH_BIOMASS"
                    else FeedbackType.SENSOR_MEASUREMENT.value
                )
            )
        )

        # Create & transition verified feedback record (preserves provenance & audit trail)
        fb = VerifiedFeedbackService.submit_feedback(
            db=db,
            farm_id=farm_id,
            feedback_type=fb_type,
            label_value=verified_label,
            observation_timestamp=now,
            verification_method=verification_method,
            label_source=label_source,
            provenance=provenance,
            submitted_by=reviewer_identity,
            pond_id=cand.pond_id,
            prediction_id=cand.prediction_id,
            observation_ref=cand.observation_ref,
            domain=cand.domain,
            is_simulated=False,
            notes=notes or f"Active learning review for {cand.candidate_id}",
        )
        fb = VerifiedFeedbackService.transition_feedback(
            db=db,
            feedback_id=fb.feedback_id,
            farm_id=farm_id,
            target_status=VerificationStatus.VERIFIED.value,
            reviewer_identity=reviewer_identity,
            notes=notes,
        )

        cand.review_status = "REVIEWED_VERIFIED"
        cand.reviewer_identity = reviewer_identity
        cand.verified_label = verified_label
        cand.feedback_id = fb.feedback_id
        cand.reviewed_at = now
        db.commit()
        db.refresh(cand)
        return cand, fb
