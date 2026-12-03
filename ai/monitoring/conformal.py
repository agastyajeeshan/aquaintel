"""
AquaIntel — Conformal Prediction & Calibration Foundation
Evaluates empirical prediction interval coverage and average interval width against ground-truth observations.
Preserves UNCALIBRATED_EXPERIMENTAL_ESTIMATE designation until formal calibration datasets are available.
"""

from datetime import datetime, timezone
from typing import Dict, Any, List, Optional, Tuple, Union
import numpy as np

from sqlalchemy.orm import Session
try:
    from app.models import PredictionRecord, PredictionObservationMatch
except ImportError:
    from backend.app.models.models import PredictionRecord, PredictionObservationMatch


class ConformalEvaluator:
    """
    Evaluates empirical coverage of model uncertainty bounds and provides
    split-conformal calibration utilities for future empirical telemetry datasets.
    """

    UNCALIBRATED_STATUS = "UNCALIBRATED_EXPERIMENTAL_ESTIMATE"

    @classmethod
    def evaluate_interval_coverage(
        cls,
        db: Session,
        farm_id: int = 1,
        domain: str = "WATER_QUALITY",
        variable_name: str = "do",
        forecast_horizon_hours: Optional[int] = None,
        min_samples: int = 5,
    ) -> Dict[str, Any]:
        """
        Evaluates empirical coverage of prediction intervals:
        Coverage = (1/n) * sum(1 if y_obs in [lower, upper] else 0)
        Average Width = (1/n) * sum(upper - lower)
        """
        query = db.query(
            PredictionObservationMatch, PredictionRecord
        ).join(
            PredictionRecord, PredictionObservationMatch.prediction_id == PredictionRecord.prediction_id
        ).filter(
            PredictionObservationMatch.farm_id == farm_id,
            PredictionObservationMatch.domain == domain.upper(),
            PredictionObservationMatch.variable_name == variable_name.lower(),
            PredictionObservationMatch.match_status.in_(["EXACT_MATCH", "WINDOW_MATCH"]),
            PredictionObservationMatch.observed_numeric.isnot(None),
        )

        if forecast_horizon_hours is not None:
            query = query.filter(PredictionRecord.forecast_horizon_hours == forecast_horizon_hours)

        results = query.all()
        sample_count = len(results)

        base_res: Dict[str, Any] = {
            "domain": domain.upper(),
            "variable_name": variable_name,
            "forecast_horizon_hours": forecast_horizon_hours,
            "sample_count": sample_count,
            "min_samples_required": min_samples,
            "calibration_status": cls.UNCALIBRATED_STATUS,
            "coverage_claim": "Theoretical nominal 90% (Formal empirical residual calibration pending field deployment)",
            "evaluated_at": datetime.now(timezone.utc).isoformat(),
        }

        if sample_count < min_samples:
            base_res.update({
                "status": "INSUFFICIENT_SAMPLES",
                "empirical_coverage_pct": None,
                "average_interval_width": None,
                "coverage_deficit_pct": None,
                "note": "Insufficient matched observations to empirically verify prediction interval coverage.",
            })
            return base_res

        hits = 0
        widths = []

        for match, pred in results:
            obs = match.observed_numeric
            conf = pred.confidence_or_uncertainty or {}
            val = pred.predicted_value or {}

            # Check if bounds are in prediction_value or confidence_or_uncertainty
            # e.g., "uncertainty_bounds" or "bounds" or calculated heuristic ± margin
            bounds = None
            if isinstance(val, dict) and "uncertainty_bounds" in val:
                bounds = val["uncertainty_bounds"].get(variable_name)
            elif "benchmarks" in conf and variable_name in conf.get("benchmarks", {}):
                # Fallback to recorded benchmark margin
                pass

            if not bounds:
                # If predicted value is numeric, check bounds heuristic
                pred_num = match.predicted_numeric
                h = pred.forecast_horizon_hours or 3
                # Standard AquaIntel heuristic: ±(0.35 + 0.05 * h)
                margin = 0.35 + (0.05 * h)
                lower = pred_num - margin
                upper = pred_num + margin
            else:
                lower = bounds.get("lower", match.predicted_numeric - 0.5)
                upper = bounds.get("upper", match.predicted_numeric + 0.5)

            widths.append(upper - lower)
            if lower <= obs <= upper:
                hits += 1

        empirical_coverage = float(hits / sample_count)
        avg_width = float(np.mean(widths)) if widths else 0.0
        nominal_coverage = 0.90
        deficit = nominal_coverage - empirical_coverage

        base_res.update({
            "status": "EVALUATED",
            "empirical_coverage_pct": round(empirical_coverage * 100.0, 2),
            "nominal_target_pct": 90.0,
            "coverage_deficit_pct": round(deficit * 100.0, 2),
            "average_interval_width": round(avg_width, 4),
            "unit": match.unit or "mg/L",
            "statistically_calibrated": False,
            "governance_advisory": (
                "Uncertainty intervals remain designated as UNCALIBRATED_EXPERIMENTAL_ESTIMATE. "
                "Nominal 90% claims must not be asserted until empirical coverage over a calibrated field dataset is established."
            ),
        })
        return base_res

    @classmethod
    def calibrate_residuals(
        cls,
        calibration_residuals: List[float],
        target_alpha: float = 0.10,
    ) -> Dict[str, Any]:
        """
        Calculates split-conformal non-conformity threshold quantile:
        q_hat = Quantile((1 - alpha) * (1 + 1/n)) of absolute residuals.
        """
        n = len(calibration_residuals)
        if n < 10:
            return {
                "status": "INSUFFICIENT_CALIBRATION_DATA",
                "sample_count": n,
                "message": "Conformal calibration requires a minimum of 10 chronological holdout residual samples.",
            }

        abs_res = np.sort(np.abs(np.array(calibration_residuals, dtype=float)))
        # Split conformal quantile index
        quantile_level = min(1.0, (1.0 - target_alpha) * (1.0 + 1.0 / n))
        q_hat = float(np.percentile(abs_res, quantile_level * 100.0))

        return {
            "status": "CALIBRATED",
            "sample_count": n,
            "target_alpha": target_alpha,
            "nominal_coverage_pct": (1.0 - target_alpha) * 100.0,
            "conformal_quantile_threshold": round(q_hat, 4),
            "note": "Conformal margin calibrated on provided chronological empirical residual cohort.",
        }
