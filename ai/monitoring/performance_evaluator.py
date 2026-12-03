"""
AquaIntel — Model Performance Evaluation Service
Calculates empirical regression, classification, feeding compliance, and baseline comparison metrics
across forecast horizons, ponds, and temporal windows with rigorous sample-size gating.
"""

from datetime import datetime, timezone, timedelta
from typing import Dict, Any, List, Optional, Tuple, Union
import math
import numpy as np

from sqlalchemy.orm import Session
from sqlalchemy import desc, and_

try:
    from app.models import (
        PredictionRecord,
        PredictionObservationMatch,
        FeedingLog,
        Pond,
    )
except ImportError:
    from backend.app.models.models import (
        PredictionRecord,
        PredictionObservationMatch,
        FeedingLog,
        Pond,
    )


class PerformanceEvaluator:
    """
    Evaluates AI model performance against empirical observations.
    Calculates MAE, RMSE, Mean Bias, Skill Scores against Persistence Baselines,
    and Classification metrics (Precision, Recall, F1).
    """

    @classmethod
    def evaluate_regression(
        cls,
        db: Session,
        farm_id: int,
        domain: str = "WATER_QUALITY",
        variable_name: Optional[str] = None,
        forecast_horizon_hours: Optional[int] = None,
        pond_id: Optional[int] = None,
        is_simulated: Optional[bool] = None,
        min_samples: int = 5,
        start_time: Optional[datetime] = None,
        end_time: Optional[datetime] = None,
    ) -> Dict[str, Any]:
        """
        Calculates regression metrics (MAE, RMSE, Mean Bias, Percentiles) for matched observations.
        Includes comparison against persistence baseline.
        """
        query = db.query(
            PredictionObservationMatch, PredictionRecord
        ).join(
            PredictionRecord, PredictionObservationMatch.prediction_id == PredictionRecord.prediction_id
        ).filter(
            PredictionObservationMatch.farm_id == farm_id,
            PredictionObservationMatch.domain == domain.upper(),
            PredictionObservationMatch.match_status.in_(["EXACT_MATCH", "WINDOW_MATCH"]),
            PredictionObservationMatch.error_absolute.isnot(None),
        )

        if variable_name:
            query = query.filter(PredictionObservationMatch.variable_name == variable_name.lower())

        if forecast_horizon_hours is not None:
            query = query.filter(PredictionRecord.forecast_horizon_hours == forecast_horizon_hours)

        if pond_id is not None:
            query = query.filter(PredictionObservationMatch.pond_id == pond_id)

        if is_simulated is not None:
            query = query.filter(PredictionObservationMatch.is_simulated == is_simulated)

        if start_time is not None:
            query = query.filter(PredictionObservationMatch.target_timestamp >= start_time)

        if end_time is not None:
            query = query.filter(PredictionObservationMatch.target_timestamp <= end_time)

        results = query.all()
        sample_count = len(results)

        base_res: Dict[str, Any] = {
            "domain": domain.upper(),
            "variable_name": variable_name,
            "forecast_horizon_hours": forecast_horizon_hours,
            "pond_id": pond_id,
            "is_simulated": is_simulated,
            "sample_count": sample_count,
            "min_samples_required": min_samples,
            "evaluated_at": datetime.now(timezone.utc).isoformat(),
        }

        if sample_count < min_samples:
            base_res.update({
                "status": "INSUFFICIENT_SAMPLES",
                "mae": None,
                "rmse": None,
                "mean_bias": None,
                "median_error": None,
                "error_distribution": {},
                "persistence_baseline": {
                    "mae_persistence": None,
                    "skill_score": None,
                    "description": "Insufficient verified matched observations to compute statistically valid metrics."
                }
            })
            return base_res

        errors_abs = [m.error_absolute for m, _ in results if m.error_absolute is not None]
        errors_signed = [m.error_signed for m, _ in results if m.error_signed is not None]
        errors_sq = [m.error_squared for m, _ in results if m.error_squared is not None]

        mae = float(np.mean(errors_abs))
        rmse = float(np.sqrt(np.mean(errors_sq)))
        mean_bias = float(np.mean(errors_signed))
        median_err = float(np.median(errors_abs))

        p10 = float(np.percentile(errors_abs, 10))
        p25 = float(np.percentile(errors_abs, 25))
        p50 = float(np.percentile(errors_abs, 50))
        p75 = float(np.percentile(errors_abs, 75))
        p90 = float(np.percentile(errors_abs, 90))

        # Calculate Persistence Baseline Errors
        # Persistence assumes value at target time equals value at forecast issuance (t0)
        persist_errors = []
        for match, pred in results:
            t0_reading = None
            if pred.input_data_refs and isinstance(pred.input_data_refs, dict):
                cur_readings = pred.input_data_refs.get("current_readings") or {}
                if isinstance(cur_readings, dict):
                    t0_reading = cur_readings.get(match.variable_name)

            if t0_reading is not None and match.observed_numeric is not None:
                try:
                    t0_val = float(t0_reading)
                    persist_errors.append(abs(t0_val - match.observed_numeric))
                except (ValueError, TypeError):
                    pass

        persist_mae = float(np.mean(persist_errors)) if len(persist_errors) >= min_samples else None
        skill_score = None
        if persist_mae is not None and persist_mae > 1e-6:
            # Skill Score: 1 - (MAE_model / MAE_persistence)
            # Positive value indicates outperformance over naive persistence
            skill_score = float(1.0 - (mae / persist_mae))

        base_res.update({
            "status": "EVALUATED",
            "mae": round(mae, 4),
            "rmse": round(rmse, 4),
            "mean_bias": round(mean_bias, 4),
            "median_error": round(median_err, 4),
            "error_distribution": {
                "min": round(float(np.min(errors_abs)), 4),
                "p10": round(p10, 4),
                "p25": round(p25, 4),
                "p50": round(p50, 4),
                "p75": round(p75, 4),
                "p90": round(p90, 4),
                "max": round(float(np.max(errors_abs)), 4),
            },
            "persistence_baseline": {
                "mae_persistence": round(persist_mae, 4) if persist_mae is not None else None,
                "skill_score": round(skill_score, 4) if skill_score is not None else None,
                "skill_score_interpretation": (
                    "Model outperforms naive persistence" if skill_score and skill_score > 0
                    else "Persistence baseline competitive or outperforming model"
                ) if skill_score is not None else "Insufficient baseline data"
            }
        })
        return base_res

    @classmethod
    def evaluate_multi_horizon(
        cls,
        db: Session,
        farm_id: int,
        domain: str = "WATER_QUALITY",
        variable_name: str = "do",
        is_simulated: Optional[bool] = None,
        min_samples: int = 3,
    ) -> Dict[str, Any]:
        """
        Evaluates prediction error degradation across forecast horizons (3h, 6h, 12h, 24h, 72h, 168h).
        """
        horizons = [3, 6, 12, 24, 72, 168]
        horizon_metrics = {}

        for h in horizons:
            res = cls.evaluate_regression(
                db=db,
                farm_id=farm_id,
                domain=domain,
                variable_name=variable_name,
                forecast_horizon_hours=h,
                is_simulated=is_simulated,
                min_samples=min_samples,
            )
            horizon_metrics[f"{h}h"] = res

        return {
            "domain": domain.upper(),
            "variable_name": variable_name,
            "horizons": horizon_metrics,
            "evaluated_at": datetime.now(timezone.utc).isoformat(),
        }

    @classmethod
    def evaluate_by_pond(
        cls,
        db: Session,
        farm_id: int,
        domain: str = "WATER_QUALITY",
        variable_name: str = "do",
        min_samples: int = 3,
    ) -> Dict[str, Any]:
        """
        Breaks down model accuracy across individual ponds to detect pond-specific sensor bias or micro-climate drift.
        """
        ponds = db.query(Pond).filter(Pond.farm_id == farm_id).all()
        pond_breakdown = {}

        for pond in ponds:
            metrics = cls.evaluate_regression(
                db=db,
                farm_id=farm_id,
                domain=domain,
                variable_name=variable_name,
                pond_id=pond.id,
                min_samples=min_samples,
            )
            pond_breakdown[f"pond_{pond.id}"] = {
                "pond_number": pond.pond_number,
                "name": pond.name,
                "metrics": metrics,
            }

        return {
            "domain": domain.upper(),
            "variable_name": variable_name,
            "pond_breakdown": pond_breakdown,
            "evaluated_at": datetime.now(timezone.utc).isoformat(),
        }

    @classmethod
    def evaluate_classification(
        cls,
        matches: List[PredictionObservationMatch],
        categories: Optional[List[str]] = None,
        min_samples: int = 5,
    ) -> Dict[str, Any]:
        """
        Computes Confusion Matrix, Precision, Recall, and Macro F1 for categorical disease predictions.
        """
        if not categories:
            categories = ["LOW", "MEDIUM", "HIGH", "CRITICAL"]

        sample_count = len(matches)
        if sample_count < min_samples:
            return {
                "status": "INSUFFICIENT_SAMPLES",
                "sample_count": sample_count,
                "min_samples_required": min_samples,
                "macro_f1": None,
                "precision": None,
                "recall": None,
                "confusion_matrix": {},
                "clinical_disclaimer": "Clinical disease validation requires verified laboratory diagnostic PCR confirmation.",
                "evaluated_at": datetime.now(timezone.utc).isoformat(),
            }

        matrix: Dict[str, Dict[str, int]] = {c: {c2: 0 for c2 in categories} for c in categories}
        y_true = []
        y_pred = []

        for m in matches:
            pred_json = m.predicted_value_json or {}
            obs_json = m.observed_value_json or {}

            pred_cat = str(pred_json.get("risk_category", "LOW")).upper()
            obs_cat = str(obs_json.get("lab_result", "NEGATIVE")).upper()

            # Map lab negative/positive to risk categories if needed
            if obs_cat in ["NEGATIVE", "NORMAL"]:
                obs_cat = "LOW"
            elif obs_cat in ["POSITIVE", "CONFIRMED_PATHOGEN"]:
                obs_cat = "HIGH"

            if pred_cat in matrix and obs_cat in matrix:
                matrix[obs_cat][pred_cat] += 1
                y_true.append(obs_cat)
                y_pred.append(pred_cat)

        # Calculate per-class Precision and Recall
        precisions = []
        recalls = []
        f1s = []

        for cat in categories:
            tp = matrix[cat][cat]
            fp = sum(matrix[other][cat] for other in categories if other != cat)
            fn = sum(matrix[cat][other] for other in categories if other != cat)

            prec = tp / (tp + fp) if (tp + fp) > 0 else 0.0
            rec = tp / (tp + fn) if (tp + fn) > 0 else 0.0
            f1 = (2 * prec * rec) / (prec + rec) if (prec + rec) > 0 else 0.0

            precisions.append(prec)
            recalls.append(rec)
            f1s.append(f1)

        macro_precision = float(np.mean(precisions))
        macro_recall = float(np.mean(recalls))
        macro_f1 = float(np.mean(f1s))

        return {
            "status": "EVALUATED",
            "sample_count": sample_count,
            "macro_precision": round(macro_precision, 4),
            "macro_recall": round(macro_recall, 4),
            "macro_f1": round(macro_f1, 4),
            "confusion_matrix": matrix,
            "clinical_disclaimer": (
                "Advisory risk classification only. Confirmatory PCR laboratory diagnostic assay required "
                "prior to pharmacological or biological intervention."
            ),
            "evaluated_at": datetime.now(timezone.utc).isoformat(),
        }

    @classmethod
    def evaluate_feeding_consumption(
        cls,
        db: Session,
        farm_id: int,
        pond_id: Optional[int] = None,
        is_simulated: Optional[bool] = None,
        min_samples: int = 3,
        start_time: Optional[datetime] = None,
        end_time: Optional[datetime] = None,
    ) -> Dict[str, Any]:
        """
        Evaluates feeding recommendations against actual recorded feed consumption logs.
        Strictly distinguishes recommendations from executed actions.
        Eliminates N+1 queries by executing a single bulk query for feeding logs in the window.
        """
        query = db.query(PredictionRecord).filter(
            PredictionRecord.domain == "SMART_FEEDING",
            PredictionRecord.farm_id == farm_id,
        )
        if pond_id is not None:
            query = query.filter(PredictionRecord.pond_id == pond_id)
        if is_simulated is not None:
            query = query.filter(PredictionRecord.is_simulated == is_simulated)
        if start_time is not None:
            query = query.filter(PredictionRecord.prediction_timestamp >= start_time)
        if end_time is not None:
            query = query.filter(PredictionRecord.prediction_timestamp <= end_time)

        recommendations = query.order_by(desc(PredictionRecord.prediction_timestamp)).limit(100).all()

        if not recommendations:
            return {
                "status": "INSUFFICIENT_SAMPLES",
                "sample_count": 0,
                "min_samples_required": min_samples,
                "comparisons": [],
                "notice": "Recommended feed quantities represent advisory guidelines. Actuator safety gates or operator interventions govern actual feeding.",
                "evaluated_at": datetime.now(timezone.utc).isoformat(),
            }

        # Step 1: parse valid recommendations, group by (pond_id, date) to pick authoritative revision
        from collections import defaultdict
        recs_by_pond_date: Dict[Tuple[int, Any], Tuple[PredictionRecord, float, Any]] = {}
        rec_pond_ids = set()
        rec_dates = []

        for rec in recommendations:
            rec_val = rec.predicted_value or {}
            rec_kg = rec_val.get("recommended_feed_kg")
            if rec_kg is None:
                continue

            try:
                rec_kg_float = float(rec_kg)
            except (ValueError, TypeError):
                continue

            rec_date = rec.prediction_timestamp.date() if isinstance(rec.prediction_timestamp, datetime) else rec.prediction_timestamp
            k = (rec.pond_id, rec_date)
            # Authoritative revision: pick the most recent prediction timestamp for this pond and date
            if k not in recs_by_pond_date:
                recs_by_pond_date[k] = (rec, rec_kg_float, rec_date)
            else:
                existing_rec = recs_by_pond_date[k][0]
                if rec.prediction_timestamp > existing_rec.prediction_timestamp:
                    recs_by_pond_date[k] = (rec, rec_kg_float, rec_date)

            if rec.pond_id is not None:
                rec_pond_ids.add(rec.pond_id)
            rec_dates.append(rec_date)

        valid_recs = list(recs_by_pond_date.values())

        if not valid_recs or not rec_dates:
            return {
                "status": "INSUFFICIENT_SAMPLES",
                "sample_count": 0,
                "min_samples_required": min_samples,
                "comparisons": [],
                "notice": "Recommended feed quantities represent advisory guidelines. Actuator safety gates or operator interventions govern actual feeding.",
                "evaluated_at": datetime.now(timezone.utc).isoformat(),
            }

        # Step 2: Single bulk query for all feeding logs matching pond_ids and date window
        min_date = min(rec_dates)
        max_date = max(rec_dates)
        min_dt = datetime.combine(min_date, datetime.min.time(), tzinfo=timezone.utc)
        max_dt = datetime.combine(max_date + timedelta(days=1), datetime.min.time(), tzinfo=timezone.utc)

        feeding_logs = db.query(FeedingLog).filter(
            FeedingLog.pond_id.in_(list(rec_pond_ids)),
            FeedingLog.timestamp >= min_dt,
            FeedingLog.timestamp <= max_dt,
            FeedingLog.status.in_(["COMPLETED", "REDUCED"]),
            FeedingLog.amount_kg > 0.0,
        ).all()

        # Aggregate eligible completed batches by (pond_id, date)
        daily_dispensed: Dict[Tuple[int, Any], Dict[str, Any]] = defaultdict(lambda: {
            "total_kg": 0.0,
            "batch_count": 0,
            "statuses": set(),
            "reduction_reasons": set(),
        })

        for flog in feeding_logs:
            flog_date = flog.timestamp.date() if isinstance(flog.timestamp, datetime) else flog.timestamp
            k = (flog.pond_id, flog_date)
            data = daily_dispensed[k]
            data["total_kg"] += float(flog.amount_kg)
            data["batch_count"] += 1
            data["statuses"].add(flog.status)
            if flog.reduction_reason:
                data["reduction_reasons"].add(flog.reduction_reason)

        # Step 3: Match comparisons in-memory O(1)
        comparisons = []
        for rec, rec_kg, rec_date in valid_recs:
            daily_data = daily_dispensed.get((rec.pond_id, rec_date))
            if daily_data and daily_data["batch_count"] > 0:
                actual_dispensed_kg = round(daily_data["total_kg"], 2)
                dev_kg = round(actual_dispensed_kg - rec_kg, 2)
                batch_status = "COMPLETED" if daily_data["statuses"] == {"COMPLETED"} else "REDUCED"
                comparisons.append({
                    "prediction_id": rec.prediction_id,
                    "pond_id": rec.pond_id,
                    "date": rec_date.isoformat(),
                    "recommended_feed_kg": rec_kg,
                    "actual_feed_kg": actual_dispensed_kg,  # preserved for backward compatibility
                    "dispensed_feed_kg": actual_dispensed_kg,
                    "batch_count": daily_data["batch_count"],
                    "deviation_kg": dev_kg,
                    "dispensing_deviation_kg": dev_kg,
                    "deviation_pct": round((dev_kg / rec_kg) * 100.0, 1) if rec_kg > 0 else 0.0,
                    "status": batch_status,
                    "reduction_reason": "; ".join(daily_data["reduction_reasons"]) if daily_data["reduction_reasons"] else None,
                })

        sample_count = len(comparisons)
        if sample_count < min_samples:
            return {
                "status": "INSUFFICIENT_SAMPLES",
                "sample_count": sample_count,
                "min_samples_required": min_samples,
                "comparisons": comparisons,
                "notice": "Recommended feed quantities represent advisory guidelines. Actuator safety gates or operator interventions govern actual feeding.",
                "evaluated_at": datetime.now(timezone.utc).isoformat(),
            }

        devs = [c["deviation_kg"] for c in comparisons]
        mean_dev = float(np.mean(devs))
        mae_feeding = float(np.mean([abs(d) for d in devs]))

        return {
            "status": "EVALUATED",
            "sample_count": sample_count,
            "mean_deviation_kg": round(mean_dev, 2),
            "mae_kg": round(mae_feeding, 2),
            "comparisons": comparisons[:20],
            "advisory_governance_notice": (
                "Recommended feed quantities represent advisory daily guidelines. Actual quantities reflect automated "
                "feeder dispensed logs across all completed batches on that date. Discrepancies reflect authoritative "
                "safety lockouts (e.g., DO < 4.5 mg/L), weather adjustments, or acoustic tray feedback rather than shrimp metabolic intake."
            ),
            "evaluated_at": datetime.now(timezone.utc).isoformat(),
        }
