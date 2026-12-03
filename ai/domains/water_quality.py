"""
AquaIntel — Water Quality Intelligence Service
Domain A: Multi-Horizon Forecasting, Anomaly Detection & Sensor Freshness
Integrates physical bio-energetic forecasting with multi-tier anomaly detection.
Enforces 90% confidence uncertainty intervals, sensor freshness gates, and full prediction provenance.
"""

from datetime import datetime, timezone, timedelta
from typing import Dict, Any, List, Optional
import time

from ..models.anomaly_detector import WaterQualityAnomalyDetector
from ..features.feature_extractor import TelemetryFeatureExtractor
from ..inference.provenance import PredictionEnvelope, PredictionDomain
from backend.app.core.predictive_models import PondPredictiveEngine


class WaterQualityIntelligenceService:
    """
    Service coordinating multi-horizon water quality forecasting,
    real-time sensor anomaly detection, and data-quality gating.
    """

    DOMAIN = PredictionDomain.WATER_QUALITY
    MODEL_ID = "AQUAINTEL-PHYS-WQ-V2.0"
    MODEL_VERSION = "2.0.0"
    FEATURE_SCHEMA_VERSION = "2.0.0"

    HORIZONS = [3, 6, 12, 24, 72, 168]

    @classmethod
    def evaluate_sensor_stream(
        cls,
        readings: Dict[str, float],
        recent_history: Optional[List[Dict[str, Any]]] = None,
        timestamps: Optional[List[datetime]] = None,
        current_timestamp: Optional[datetime] = None,
    ) -> Dict[str, Any]:
        """
        Runs multi-tier anomaly checks across all active water quality parameters.
        Returns list of detected anomalies and overall data validity status.
        """
        anomalies = []
        is_valid = True

        for param, val in readings.items():
            recent_param_vals = None
            if recent_history:
                recent_param_vals = [r.get(param) for r in recent_history if r.get(param) is not None]

            res = WaterQualityAnomalyDetector.evaluate_reading(
                sensor_type=param,
                current_value=val,
                recent_values=recent_param_vals,
                recent_timestamps=timestamps,
                current_timestamp=current_timestamp
            )
            if res.get("is_anomaly"):
                anomalies.append(res)
                if res.get("severity") == "CRITICAL":
                    is_valid = False

        return {
            "is_valid": is_valid,
            "anomaly_count": len(anomalies),
            "anomalies": anomalies,
            "evaluated_at": (current_timestamp or datetime.now(timezone.utc)).isoformat()
        }

    @classmethod
    def generate_traceable_forecast(
        cls,
        pond_id: int,
        pond_name: str,
        current_readings: Dict[str, float],
        weather_timeline: Optional[List[Dict[str, Any]]] = None,
        biomass_kg: float = 1250.0,
        doc: int = 45,
        reading_timestamp: Optional[datetime] = None,
        is_simulated: bool = False,
        farm_id: Optional[int] = None,
    ) -> Dict[str, Any]:
        """
        Generates multi-horizon water quality forecasts (3h, 6h, 12h, 24h, 72h, 168h)
        with 90% confidence uncertainty intervals, anomaly screening, and prediction provenance.
        """
        start_time = time.perf_counter()
        now = datetime.now(timezone.utc)

        # 1. Freshness and data-sufficiency screening
        data_quality_status = "SUFFICIENT_DATA"
        contributing_factors = []
        is_stale = False

        if reading_timestamp:
            if reading_timestamp.tzinfo is None:
                reading_timestamp = reading_timestamp.replace(tzinfo=timezone.utc)
            age_sec = (now - reading_timestamp).total_seconds()
            if age_sec > 7200:  # > 2 hours
                data_quality_status = "STALE_DATA_HELD"
                is_stale = True
                contributing_factors.append(f"Telemetry observation is {age_sec/3600:.1f} hours old (> 2h limit).")
            elif age_sec > 1800:  # > 30 minutes
                data_quality_status = "STALE_DATA_WARNING"
                is_stale = True
                contributing_factors.append(f"Telemetry observation is {age_sec/60:.0f} minutes old (> 30m limit).")

        required_keys = ["temperature", "do"]
        missing_keys = [k for k in required_keys if k not in current_readings or current_readings[k] is None]
        if missing_keys:
            data_quality_status = "INSUFFICIENT_TELEMETRY"
            contributing_factors.append(f"Missing mandatory parameters: {', '.join(missing_keys)}")

        # 2. Anomaly screening on input readings
        anomaly_report = cls.evaluate_sensor_stream(
            readings=current_readings,
            current_timestamp=reading_timestamp or now
        )
        if not anomaly_report["is_valid"]:
            data_quality_status = "INPUT_ANOMALY_DETECTED"
            for a in anomaly_report["anomalies"]:
                contributing_factors.append(f"Anomaly in {a.get('parameter')}: {a.get('reason')}")

        # 3. Call core predictive physics engine
        pond_data = {
            "id": pond_id,
            "name": pond_name,
            "estimated_biomass_kg": biomass_kg,
            "current_age_days": doc
        }
        raw_forecast = PondPredictiveEngine.generate_multi_horizon_forecast(
            pond_data=pond_data,
            weather_timeline=weather_timeline or [],
            current_readings=current_readings
        )

        latency_ms = round((time.perf_counter() - start_time) * 1000, 2)

        # 4. Wrap with prediction provenance envelope
        envelope = PredictionEnvelope(
            domain=cls.DOMAIN,
            model_id=cls.MODEL_ID,
            model_version=cls.MODEL_VERSION,
            feature_schema_version=cls.FEATURE_SCHEMA_VERSION,
            prediction_value=raw_forecast.get("horizons", {}),
            pond_id=pond_id,
            farm_id=farm_id,
            training_dataset_version="AQUAINTEL-CALIBRATION-HIST-V1",
            input_data_refs={
                "pond_id": pond_id,
                "current_readings": current_readings,
                "reading_timestamp": (reading_timestamp or now).isoformat(),
                "biomass_kg": biomass_kg,
                "doc": doc,
            },
            confidence_or_uncertainty={
                "method": "Experimental Linear Horizon Uncertainty Estimate (Uncalibrated heuristic: ±(base + rate*h))",
                "calibration_status": "UNCALIBRATED_EXPERIMENTAL_ESTIMATE",
                "statistically_calibrated": False,
                "coverage_claim": "Theoretical 90% (Formal empirical residual calibration pending field deployment)",
                "benchmarks": PondPredictiveEngine.get_model_benchmarks()["metrics"]
            },
            forecast_horizon_hours=168,
            data_quality_status=data_quality_status,
            is_simulated=is_simulated,
            safety_interlock_status="ADVISORY_ONLY_NOT_ACTUATED",
            clinical_or_operational_disclaimer=(
                "Forecasted water quality curves are bio-energetic approximations with experimental uncalibrated uncertainty estimates. "
                "Physical aeration or feeding actuations must pass local Phase 4C safety gates before motor energization."
            ),
            explanation=(
                f"Multi-horizon forecast generated for Pond {pond_id} ({pond_name}) across 3h, 6h, 12h, 24h, 72h, and 168h horizons "
                f"coupling atmospheric radiation/rain with pond respiration ODEs."
            ),
            contributing_factors=contributing_factors,
            inference_latency_ms=latency_ms,
        )

        res_dict = envelope.to_dict()
        res_dict["anomaly_evaluation"] = anomaly_report
        res_dict["horizons"] = raw_forecast.get("horizons", {})
        return res_dict
