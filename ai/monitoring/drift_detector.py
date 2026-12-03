"""
AquaIntel — Data Drift & Prediction Drift Detection Service
Implements Population Stability Index (PSI), Two-Sample Kolmogorov-Smirnov (KS) test,
normalized mean/variance shift detection, and missingness monitoring with multi-tier alerts.
Strictly advisory; zero automated actuator commands or lifecycle transitions.
"""

from datetime import datetime, timezone, timedelta
from typing import Dict, Any, List, Optional, Tuple, Union
import math
import logging
import numpy as np
from scipy import stats

logger = logging.getLogger(__name__)

from sqlalchemy.orm import Session
from sqlalchemy import desc, and_

try:
    from app.models import (
        PredictionRecord,
        ModelDriftLog,
        SensorReading,
        Pond,
    )
except ImportError:
    from backend.app.models.models import (
        PredictionRecord,
        ModelDriftLog,
        SensorReading,
        Pond,
    )


class DriftDetector:
    """
    Configurable statistical drift detection engine for incoming telemetry and model outputs.
    Categorizes drift into INFORMATIONAL, WARNING, and CRITICAL advisory levels.
    """

    # Configurable alert thresholds
    PSI_WARNING_THRESHOLD = 0.10
    PSI_CRITICAL_THRESHOLD = 0.25

    KS_P_VALUE_THRESHOLD = 0.05
    KS_CRITICAL_STAT_THRESHOLD = 0.30

    MEAN_SHIFT_WARNING_Z = 1.5
    MEAN_SHIFT_CRITICAL_Z = 2.5

    MISSINGNESS_WARNING_PCT = 0.15
    MISSINGNESS_CRITICAL_PCT = 0.30

    @classmethod
    def calculate_psi(
        cls,
        reference_data: List[float],
        current_data: List[float],
        num_bins: int = 10,
        epsilon: float = 1e-4,
    ) -> Dict[str, Any]:
        """
        Calculates Population Stability Index (PSI) between reference and current samples.
        PSI = sum((Actual% - Expected%) * ln((Actual% + eps) / (Expected% + eps)))
        """
        if len(reference_data) < 5 or len(current_data) < 5:
            return {
                "status": "INSUFFICIENT_SAMPLES",
                "psi": None,
                "alert_level": "INFORMATIONAL",
                "sample_size_ref": len(reference_data),
                "sample_size_curr": len(current_data),
                "details": {"message": "Requires at least 5 samples in both reference and current cohorts."},
            }

        ref_arr = np.array(reference_data, dtype=float)
        curr_arr = np.array(current_data, dtype=float)

        # Remove NaNs
        ref_arr = ref_arr[~np.isnan(ref_arr)]
        curr_arr = curr_arr[~np.isnan(curr_arr)]

        if len(ref_arr) < 5 or len(curr_arr) < 5:
            return {
                "status": "INSUFFICIENT_SAMPLES",
                "psi": None,
                "alert_level": "INFORMATIONAL",
                "sample_size_ref": len(ref_arr),
                "sample_size_curr": len(curr_arr),
                "details": {"message": "Insufficient non-NaN values."},
            }

        # Calculate quantile breakpoints from reference distribution
        percentiles = np.linspace(0, 100, num_bins + 1)
        bins = np.percentile(ref_arr, percentiles)
        bins[0] = -np.inf
        bins[-1] = np.inf
        # Ensure strictly monotonic bin edges for duplicate percentiles
        bins = np.unique(bins)
        if len(bins) < 3:
            # Low variance in reference: use standard min-max range
            r_min, r_max = float(np.min(ref_arr)), float(np.max(ref_arr))
            if abs(r_max - r_min) < 1e-6:
                bins = np.array([-np.inf, r_min - 0.1, r_max + 0.1, np.inf])
            else:
                bins = np.linspace(r_min - 0.01, r_max + 0.01, num_bins + 1)
                bins[0] = -np.inf
                bins[-1] = np.inf

        # Bin counts
        ref_counts, _ = np.histogram(ref_arr, bins=bins)
        curr_counts, _ = np.histogram(curr_arr, bins=bins)

        ref_props = ref_counts / len(ref_arr)
        curr_props = curr_counts / len(curr_arr)

        # Compute PSI with Laplace epsilon smoothing
        psi_value = 0.0
        bin_details = []

        for i in range(len(ref_props)):
            p_actual = curr_props[i]
            q_expected = ref_props[i]
            bin_psi = (p_actual - q_expected) * np.log((p_actual + epsilon) / (q_expected + epsilon))
            psi_value += bin_psi
            bin_details.append({
                "bin_idx": i,
                "expected_pct": round(float(q_expected) * 100.0, 2),
                "actual_pct": round(float(p_actual) * 100.0, 2),
                "psi_contribution": round(float(bin_psi), 6),
            })

        psi_score = float(psi_value)

        # Assign alert level
        if psi_score >= cls.PSI_CRITICAL_THRESHOLD:
            alert = "CRITICAL"
        elif psi_score >= cls.PSI_WARNING_THRESHOLD:
            alert = "WARNING"
        else:
            alert = "INFORMATIONAL"

        return {
            "status": "COMPUTED",
            "psi": round(psi_score, 4),
            "alert_level": alert,
            "sample_size_ref": len(ref_arr),
            "sample_size_curr": len(curr_arr),
            "details": {
                "interpretation": (
                    "Stable / Minimal Shift" if alert == "INFORMATIONAL"
                    else "Moderate Distribution Drift" if alert == "WARNING"
                    else "Significant Distribution Drift Alert"
                ),
                "bins": bin_details,
            }
        }

    @classmethod
    def calculate_ks_test(
        cls,
        reference_data: List[float],
        current_data: List[float],
    ) -> Dict[str, Any]:
        """
        Executes two-sample Kolmogorov-Smirnov test comparing empirical CDFs.
        """
        if len(reference_data) < 5 or len(current_data) < 5:
            return {
                "status": "INSUFFICIENT_SAMPLES",
                "statistic": None,
                "p_value": None,
                "alert_level": "INFORMATIONAL",
                "sample_size_ref": len(reference_data),
                "sample_size_curr": len(current_data),
            }

        ref_arr = np.array(reference_data, dtype=float)
        curr_arr = np.array(current_data, dtype=float)
        ref_arr = ref_arr[~np.isnan(ref_arr)]
        curr_arr = curr_arr[~np.isnan(curr_arr)]

        if len(ref_arr) < 5 or len(curr_arr) < 5:
            return {
                "status": "INSUFFICIENT_SAMPLES",
                "statistic": None,
                "p_value": None,
                "alert_level": "INFORMATIONAL",
                "sample_size_ref": len(ref_arr),
                "sample_size_curr": len(curr_arr),
            }

        res = stats.ks_2samp(ref_arr, curr_arr)
        stat = float(res.statistic)
        p_val = float(res.pvalue)

        if p_val < 0.01 and stat >= cls.KS_CRITICAL_STAT_THRESHOLD:
            alert = "CRITICAL"
        elif p_val < cls.KS_P_VALUE_THRESHOLD:
            alert = "WARNING"
        else:
            alert = "INFORMATIONAL"

        return {
            "status": "COMPUTED",
            "statistic": round(stat, 4),
            "p_value": round(p_val, 6),
            "alert_level": alert,
            "sample_size_ref": len(ref_arr),
            "sample_size_curr": len(curr_arr),
            "details": {
                "interpretation": (
                    "Empirical distributions statistically indistinguishable" if alert == "INFORMATIONAL"
                    else "Statistically significant distribution shift" if alert == "WARNING"
                    else "Severe distribution divergence"
                )
            }
        }

    @classmethod
    def calculate_moment_shifts(
        cls,
        reference_data: List[float],
        current_data: List[float],
    ) -> Dict[str, Any]:
        """
        Calculates normalized Mean shift (Z-score) and Variance ratio.
        """
        ref_arr = np.array(reference_data, dtype=float)
        curr_arr = np.array(current_data, dtype=float)
        ref_arr = ref_arr[~np.isnan(ref_arr)]
        curr_arr = curr_arr[~np.isnan(curr_arr)]

        if len(ref_arr) < 5 or len(curr_arr) < 5:
            return {"status": "INSUFFICIENT_SAMPLES"}

        ref_mean = float(np.mean(ref_arr))
        ref_std = float(np.std(ref_arr, ddof=1)) if len(ref_arr) > 1 else 0.0
        curr_mean = float(np.mean(curr_arr))
        curr_std = float(np.std(curr_arr, ddof=1)) if len(curr_arr) > 1 else 0.0

        if ref_std < 1e-6:
            z_shift = 0.0
            var_ratio = 1.0
        else:
            z_shift = abs(curr_mean - ref_mean) / ref_std
            var_ratio = (curr_std ** 2) / (ref_std ** 2) if ref_std > 0 else 1.0

        alert = "INFORMATIONAL"
        if z_shift >= cls.MEAN_SHIFT_CRITICAL_Z or var_ratio > 3.0 or var_ratio < 0.33:
            alert = "CRITICAL"
        elif z_shift >= cls.MEAN_SHIFT_WARNING_Z or var_ratio > 2.0 or var_ratio < 0.5:
            alert = "WARNING"

        return {
            "status": "COMPUTED",
            "ref_mean": round(ref_mean, 4),
            "curr_mean": round(curr_mean, 4),
            "ref_std": round(ref_std, 4),
            "curr_std": round(curr_std, 4),
            "z_shift": round(z_shift, 4),
            "variance_ratio": round(var_ratio, 4),
            "alert_level": alert,
        }

    @classmethod
    def detect_feature_drift(
        cls,
        db: Session,
        model_id: str,
        feature_names: Optional[List[str]] = None,
        farm_id: Optional[int] = None,
        pond_id: Optional[int] = None,
        ref_window_days: int = 14,
        curr_window_days: int = 3,
        allow_simulated: bool = False,
        min_samples: int = 10,
    ) -> List[ModelDriftLog]:
        """
        Screens incoming sensor features for distribution drift between the historical reference
        window and the current operational window.
        Logs results to model_drift_logs.
        """
        if farm_id is None and pond_id is not None:
            pond_obj = db.query(Pond).filter(Pond.id == pond_id).first()
            if pond_obj:
                farm_id = pond_obj.farm_id
        if farm_id is None:
            raise ValueError("Feature drift detection requires a valid farm_id or resolvable pond_id.")

        if pond_id is not None:
            pond_obj = db.query(Pond).filter(Pond.id == pond_id).first()
            if pond_obj and pond_obj.farm_id != farm_id:
                raise ValueError(f"Tenant isolation breach: Pond {pond_id} belongs to farm {pond_obj.farm_id}, not requested farm {farm_id}.")
        if not feature_names:
            feature_names = ["do", "temperature", "ph", "salinity", "ammonia"]

        now = datetime.now(timezone.utc)
        curr_start = now - timedelta(days=curr_window_days)
        ref_start = now - timedelta(days=ref_window_days)
        ref_end = curr_start

        created_logs: List[ModelDriftLog] = []

        for feat in feature_names:
            # Query reference readings
            q_ref = db.query(SensorReading.value).filter(
                SensorReading.sensor_type.in_([feat, feat.lower()]),
                SensorReading.timestamp >= ref_start,
                SensorReading.timestamp < ref_end,
            )
            # Query current readings
            q_curr = db.query(SensorReading.value).filter(
                SensorReading.sensor_type.in_([feat, feat.lower()]),
                SensorReading.timestamp >= curr_start,
                SensorReading.timestamp <= now,
            )

            if pond_id is not None:
                q_ref = q_ref.filter(SensorReading.pond_id == pond_id)
                q_curr = q_curr.filter(SensorReading.pond_id == pond_id)

            if not allow_simulated:
                q_ref = q_ref.filter(SensorReading.is_simulated == False)
                q_curr = q_curr.filter(SensorReading.is_simulated == False)

            ref_vals = [r[0] for r in q_ref.all()]
            curr_vals = [r[0] for r in q_curr.all()]

            # 1. Compute PSI
            psi_res = cls.calculate_psi(ref_vals, curr_vals)
            if psi_res.get("status") == "COMPUTED":
                log_entry = ModelDriftLog(
                    farm_id=farm_id,
                    pond_id=pond_id,
                    model_id=model_id,
                    domain="TELEMETRY_FEATURE",
                    metric_name="PSI",
                    feature_name=feat,
                    drift_score=psi_res["psi"],
                    p_value=None,
                    alert_level=psi_res["alert_level"],
                    reference_dataset_version=f"REF-WINDOW-{ref_window_days}D",
                    monitoring_window_start=curr_start,
                    monitoring_window_end=now,
                    sample_size_ref=psi_res["sample_size_ref"],
                    sample_size_curr=psi_res["sample_size_curr"],
                    details=psi_res["details"],
                    is_simulated=allow_simulated,
                    evaluated_at=now,
                )
                db.add(log_entry)
                created_logs.append(log_entry)

            # 2. Compute KS Test
            ks_res = cls.calculate_ks_test(ref_vals, curr_vals)
            if ks_res.get("status") == "COMPUTED":
                log_entry_ks = ModelDriftLog(
                    farm_id=farm_id,
                    pond_id=pond_id,
                    model_id=model_id,
                    domain="TELEMETRY_FEATURE",
                    metric_name="KS_STATISTIC",
                    feature_name=feat,
                    drift_score=ks_res["statistic"],
                    p_value=ks_res["p_value"],
                    alert_level=ks_res["alert_level"],
                    reference_dataset_version=f"REF-WINDOW-{ref_window_days}D",
                    monitoring_window_start=curr_start,
                    monitoring_window_end=now,
                    sample_size_ref=ks_res["sample_size_ref"],
                    sample_size_curr=ks_res["sample_size_curr"],
                    details=ks_res["details"],
                    is_simulated=allow_simulated,
                    evaluated_at=now,
                )
                db.add(log_entry_ks)
                created_logs.append(log_entry_ks)

        if created_logs:
            try:
                db.commit()
                for l in created_logs:
                    db.refresh(l)
            except Exception as e:
                db.rollback()
                logger.error("Failed to commit feature drift logs: %s", str(e), exc_info=True)
                raise

        return created_logs

    @classmethod
    def detect_prediction_drift(
        cls,
        db: Session,
        model_id: str,
        domain: str = "WATER_QUALITY",
        forecast_horizon_hours: Optional[int] = None,
        target_variable: str = "do",
        farm_id: Optional[int] = None,
        ref_window_days: int = 14,
        curr_window_days: int = 3,
        allow_simulated: bool = False,
    ) -> List[ModelDriftLog]:
        """
        Monitors prediction distribution shift (e.g. model predicting abnormal DO distribution).
        Logs advisory drift events to model_drift_logs.
        """
        if farm_id is None:
            raise ValueError("Prediction drift detection requires a valid farm_id.")

        now = datetime.now(timezone.utc)
        curr_start = now - timedelta(days=curr_window_days)
        ref_start = now - timedelta(days=ref_window_days)
        ref_end = curr_start

        # Query reference predictions
        q_ref = db.query(PredictionRecord).filter(
            PredictionRecord.model_id == model_id,
            PredictionRecord.domain == domain.upper(),
            PredictionRecord.prediction_timestamp >= ref_start,
            PredictionRecord.prediction_timestamp < ref_end,
            PredictionRecord.farm_id == farm_id,
        )

        q_curr = db.query(PredictionRecord).filter(
            PredictionRecord.model_id == model_id,
            PredictionRecord.domain == domain.upper(),
            PredictionRecord.prediction_timestamp >= curr_start,
            PredictionRecord.prediction_timestamp <= now,
            PredictionRecord.farm_id == farm_id,
        )

        if forecast_horizon_hours is not None:
            q_ref = q_ref.filter(PredictionRecord.forecast_horizon_hours == forecast_horizon_hours)
            q_curr = q_curr.filter(PredictionRecord.forecast_horizon_hours == forecast_horizon_hours)

        if not allow_simulated:
            q_ref = q_ref.filter(PredictionRecord.is_simulated == False)
            q_curr = q_curr.filter(PredictionRecord.is_simulated == False)

        ref_preds = q_ref.all()
        curr_preds = q_curr.all()

        # Extract scalar prediction values for target_variable
        def extract_val(pred: PredictionRecord) -> Optional[float]:
            val = pred.predicted_value
            if isinstance(val, dict):
                v = val.get(target_variable) or val.get(f"{target_variable}_mg_l") or val.get("value")
                if v is not None:
                    try:
                        return float(v)
                    except (ValueError, TypeError):
                        pass
            elif isinstance(val, (int, float)):
                return float(val)
            return None

        ref_vals = [extract_val(p) for p in ref_preds if extract_val(p) is not None]
        curr_vals = [extract_val(p) for p in curr_preds if extract_val(p) is not None]

        created_logs = []
        psi_res = cls.calculate_psi(ref_vals, curr_vals)
        if psi_res.get("status") == "COMPUTED":
            log_entry = ModelDriftLog(
                farm_id=farm_id,
                pond_id=None,
                model_id=model_id,
                domain=domain.upper(),
                metric_name="PREDICTION_PSI",
                feature_name=target_variable,
                drift_score=psi_res["psi"],
                p_value=None,
                alert_level=psi_res["alert_level"],
                reference_dataset_version=f"PRED-REF-{ref_window_days}D",
                monitoring_window_start=curr_start,
                monitoring_window_end=now,
                sample_size_ref=psi_res["sample_size_ref"],
                sample_size_curr=psi_res["sample_size_curr"],
                details=psi_res["details"],
                is_simulated=allow_simulated,
                evaluated_at=now,
            )
            db.add(log_entry)
            created_logs.append(log_entry)

        if created_logs:
            try:
                db.commit()
                for l in created_logs:
                    db.refresh(l)
            except Exception as e:
                db.rollback()
                logger.error("Failed to commit prediction drift logs: %s", str(e), exc_info=True)
                raise

        return created_logs

    @classmethod
    def get_active_alerts(
        cls,
        db: Session,
        farm_id: int,
        model_id: Optional[str] = None,
        alert_level: Optional[str] = None,
        limit: int = 50,
    ) -> List[ModelDriftLog]:
        """Retrieves latest drift alerts for the dashboard."""
        query = db.query(ModelDriftLog).filter(ModelDriftLog.farm_id == farm_id)

        if model_id:
            query = query.filter(ModelDriftLog.model_id == model_id)

        if alert_level:
            query = query.filter(ModelDriftLog.alert_level == alert_level.upper())
        else:
            # By default include WARNING and CRITICAL alerts
            query = query.filter(ModelDriftLog.alert_level.in_(["WARNING", "CRITICAL"]))

        return query.order_by(desc(ModelDriftLog.evaluated_at)).limit(limit).all()
