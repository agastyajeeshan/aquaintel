"""
AquaIntel — Prediction Provenance & Traceability Foundation
Standard envelope capturing data acquisition references, feature schema versions,
model lifecycle versions, timestamps, uncertainty intervals, and data-quality status.
"""

import uuid
from datetime import datetime, timezone
from enum import Enum
from typing import Dict, Any, Optional, List


class PredictionDomain(str, Enum):
    WATER_QUALITY = "WATER_QUALITY"
    DISEASE_RISK = "DISEASE_RISK"
    SMART_FEEDING = "SMART_FEEDING"
    GROWTH_BIOMASS = "GROWTH_BIOMASS"
    ANOMALY_DETECTION = "ANOMALY_DETECTION"


class PredictionEnvelope:
    """
    Unified prediction envelope ensuring full provenance and auditability.
    Every prediction must record:
    - Farm ID & Pond ID
    - Prediction Domain
    - Input Data References
    - Feature Schema Version
    - Model Identifier and Version
    - Prediction Value
    - Confidence / Uncertainty Metrics
    - Prediction Timestamp (UTC)
    - Forecast Horizon (if applicable)
    - Data Quality Status
    - Simulation / Provenance Status
    - Actuator Safety Interlock Status
    """

    def __init__(
        self,
        domain: PredictionDomain,
        model_id: str,
        model_version: str,
        feature_schema_version: str,
        prediction_value: Any,
        pond_id: Optional[int] = None,
        farm_id: Optional[int] = 1,
        training_dataset_version: Optional[str] = None,
        input_data_refs: Optional[Dict[str, Any]] = None,
        confidence_or_uncertainty: Optional[Dict[str, Any]] = None,
        forecast_horizon_hours: Optional[int] = None,
        data_quality_status: str = "SUFFICIENT_DATA",
        is_simulated: bool = False,
        safety_interlock_status: str = "ADVISORY_ONLY_NOT_ACTUATED",
        clinical_or_operational_disclaimer: Optional[str] = None,
        explanation: Optional[str] = None,
        contributing_factors: Optional[List[str]] = None,
        inference_latency_ms: Optional[float] = None,
    ):
        self.prediction_id = f"PRED-{uuid.uuid4().hex[:12].upper()}"
        self.farm_id = farm_id
        self.pond_id = pond_id
        self.domain = domain if isinstance(domain, PredictionDomain) else PredictionDomain(domain)
        self.model_id = model_id
        self.model_version = model_version
        self.feature_schema_version = feature_schema_version
        self.training_dataset_version = training_dataset_version or "N/A"
        self.prediction_value = prediction_value
        self.timestamp_utc = datetime.now(timezone.utc).isoformat()
        self.input_data_refs = input_data_refs or {}
        self.confidence_or_uncertainty = confidence_or_uncertainty or {}
        self.forecast_horizon_hours = forecast_horizon_hours
        self.data_quality_status = data_quality_status
        self.is_simulated = is_simulated
        self.safety_interlock_status = safety_interlock_status
        self.clinical_or_operational_disclaimer = clinical_or_operational_disclaimer
        self.explanation = explanation
        self.contributing_factors = contributing_factors or []
        self.inference_latency_ms = inference_latency_ms

    def to_dict(self) -> Dict[str, Any]:
        """Returns JSON-serializable dictionary with complete provenance."""
        return {
            "prediction_id": self.prediction_id,
            "farm_id": self.farm_id,
            "pond_id": self.pond_id,
            "domain": self.domain.value,
            "model_id": self.model_id,
            "model_version": self.model_version,
            "feature_schema_version": self.feature_schema_version,
            "training_dataset_version": self.training_dataset_version,
            "prediction_value": self.prediction_value,
            "timestamp_utc": self.timestamp_utc,
            "forecast_horizon_hours": self.forecast_horizon_hours,
            "confidence_or_uncertainty": self.confidence_or_uncertainty,
            "data_quality_status": self.data_quality_status,
            "is_simulated": self.is_simulated,
            "safety_interlock_status": self.safety_interlock_status,
            "actuator_control_authorized": False,  # Strict invariant: AI predictions never directly actuate
            "clinical_or_operational_disclaimer": self.clinical_or_operational_disclaimer,
            "explanation": self.explanation,
            "contributing_factors": self.contributing_factors,
            "inference_latency_ms": self.inference_latency_ms,
            "input_data_refs": self.input_data_refs,
        }
