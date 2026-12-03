"""
AquaIntel — Disease Risk Intelligence Service
Domain B: Multi-Pathogen Epidemiological Screening & Stressor Decomposition
Enforces explicit disease class taxonomies, prevents missing data from becoming pseudo-healthy,
provides explainable stressor attribution, uncertainty assessment, and mandatory PCR disclaimers.
"""

import time
from datetime import datetime, timezone
from typing import Dict, Any, List, Optional

from ..inference.disease_classifier import DiseaseRiskInferenceEngine
from ..models.disease_model import ExplainableDiseaseRiskModel
from ..inference.provenance import PredictionEnvelope, PredictionDomain


DIAGNOSTIC_DISCLAIMER = (
    "CRITICAL NOTICE: Sensor telemetry provides early-warning environmental vulnerability risk estimation only. "
    "It is NOT a definitive clinical diagnosis. Laboratory RT-qPCR molecular testing and veterinarian pathology "
    "examination are mandatory before administering therapeutic treatments or farm interventions."
)

TARGET_CLASSES = [
    "AHPND_EMS",
    "BLACK_GILL",
    "EHP",
    "HEALTHY",
    "MIXED_OR_UNRESOLVED",
    "VIBRIOSIS",
    "WSSV"
]


class DiseaseIntelligenceService:
    """
    Service coordinating multi-pathogen vulnerability screening,
    stressor attribution, and missing-feature protection.
    """

    DOMAIN = PredictionDomain.DISEASE_RISK
    MODEL_ID = "AQUAINTEL-RF-DISEASE-V1.0-SYNTHETIC"
    MODEL_VERSION = "1.0.0-synthetic"
    FEATURE_SCHEMA_VERSION = "1.0.0"

    @classmethod
    def evaluate_disease_risk(
        cls,
        culture_day: int,
        temperature_c: Optional[float] = None,
        do_mg_l: Optional[float] = None,
        ph: Optional[float] = None,
        salinity_ppt: Optional[float] = None,
        tan_mg_l: Optional[float] = None,
        unionized_nh3_mg_l: Optional[float] = None,
        turbidity_ntu: Optional[float] = None,
        water_level_m: Optional[float] = None,
        estimated_biomass_kg: Optional[float] = None,
        feed_kg_last_24h: Optional[float] = None,
        mortality_count_24h: Optional[float] = None,
        abnormal_behavior_observed: Optional[int] = None,
        feeding_response: Optional[str] = "NORMAL",
        pond_id: Optional[int] = None,
        is_simulated: bool = False,
        farm_id: Optional[int] = None,
    ) -> Dict[str, Any]:
        """
        Evaluates multi-pathogen vulnerability.
        Guarantees that missing essential telemetry does NOT silently produce a healthy diagnosis.
        """
        start_time = time.perf_counter()
        now = datetime.now(timezone.utc)

        # 1. Missing telemetry guard
        missing_critical = []
        if temperature_c is None:
            missing_critical.append("temperature_c")
        if do_mg_l is None:
            missing_critical.append("do_mg_l")
        if ph is None:
            missing_critical.append("ph")
        if tan_mg_l is None and unionized_nh3_mg_l is None:
            missing_critical.append("ammonia/tan")

        if missing_critical:
            latency_ms = round((time.perf_counter() - start_time) * 1000, 2)
            envelope = PredictionEnvelope(
                domain=cls.DOMAIN,
                model_id=cls.MODEL_ID,
                model_version=cls.MODEL_VERSION,
                feature_schema_version=cls.FEATURE_SCHEMA_VERSION,
                prediction_value={
                    "risk_category": "UNKNOWN",
                    "top_predicted_condition": "INSUFFICIENT_TELEMETRY",
                    "confidence_score": 0.0,
                    "is_assessed": False,
                    "pathogen_probability_distribution": {},
                },
                pond_id=pond_id,
                farm_id=farm_id,
                training_dataset_version="AQUAINTEL-DS-SYNTH-DISEASE-V1",
                input_data_refs={"missing_critical": missing_critical, "culture_day": culture_day},
                confidence_or_uncertainty={"uncertainty_category": "MAXIMAL", "confidence": 0.0},
                data_quality_status="INSUFFICIENT_DATA_HOLD",
                is_simulated=is_simulated,
                safety_interlock_status="BLOCKED_BY_INSUFFICIENT_DATA",
                clinical_or_operational_disclaimer=DIAGNOSTIC_DISCLAIMER,
                explanation="Inference aborted: critical telemetry parameters are missing. Cannot confirm safe health status.",
                contributing_factors=[f"Missing critical parameters: {', '.join(missing_critical)}"],
                inference_latency_ms=latency_ms,
            )
            res = envelope.to_dict()
            res["target_classes"] = TARGET_CLASSES
            res["clinical_confirmation_required"] = True
            return res

        # 2. Execute inference pipeline
        raw_result = DiseaseRiskInferenceEngine.predict_risk(
            culture_day=culture_day,
            temperature_c=temperature_c,
            do_mg_l=do_mg_l,
            ph=ph,
            salinity_ppt=salinity_ppt if salinity_ppt is not None else 20.0,
            tan_mg_l=tan_mg_l if tan_mg_l is not None else 0.05,
            unionized_nh3_mg_l=unionized_nh3_mg_l if unionized_nh3_mg_l is not None else 0.015,
            turbidity_ntu=turbidity_ntu if turbidity_ntu is not None else 25.0,
            water_level_m=water_level_m if water_level_m is not None else 1.2,
            estimated_biomass_kg=estimated_biomass_kg if estimated_biomass_kg is not None else 850.0,
            feed_kg_last_24h=feed_kg_last_24h if feed_kg_last_24h is not None else 22.0,
            mortality_count_24h=mortality_count_24h if mortality_count_24h is not None else 0.0,
            abnormal_behavior_observed=abnormal_behavior_observed if abnormal_behavior_observed is not None else 0,
            feeding_response=feeding_response or "NORMAL"
        )

        latency_ms = round((time.perf_counter() - start_time) * 1000, 2)

        # 3. Wrap in provenance envelope
        envelope = PredictionEnvelope(
            domain=cls.DOMAIN,
            model_id=cls.MODEL_ID,
            model_version=cls.MODEL_VERSION,
            feature_schema_version=cls.FEATURE_SCHEMA_VERSION,
            prediction_value={
                "top_predicted_condition": raw_result.get("top_predicted_condition"),
                "risk_category": raw_result.get("risk_category"),
                "confidence_score": raw_result.get("confidence_score"),
                "pathogen_probability_distribution": raw_result.get("pathogen_probability_distribution", {}),
            },
            pond_id=pond_id,
            farm_id=farm_id,
            training_dataset_version="AQUAINTEL-DS-SYNTH-DISEASE-V1",
            input_data_refs={
                "culture_day": culture_day,
                "temperature_c": temperature_c,
                "do_mg_l": do_mg_l,
                "ph": ph,
                "salinity_ppt": salinity_ppt,
                "tan_mg_l": tan_mg_l,
                "mortality_count_24h": mortality_count_24h,
                "feeding_response": feeding_response,
            },
            confidence_or_uncertainty={
                "top_probability": raw_result.get("confidence_score"),
                "model_synthetic": True,
                "evaluation_f1": 0.2314,
            },
            data_quality_status="SUFFICIENT_DATA",
            is_simulated=is_simulated,
            safety_interlock_status="ADVISORY_ONLY_NOT_ACTUATED",
            clinical_or_operational_disclaimer=DIAGNOSTIC_DISCLAIMER,
            explanation=raw_result.get("explanation"),
            contributing_factors=raw_result.get("contributing_stressors", []),
            inference_latency_ms=latency_ms,
        )

        res = envelope.to_dict()
        res["target_classes"] = TARGET_CLASSES
        res["recommended_actions"] = raw_result.get("recommended_actions", [])
        res["clinical_confirmation_required"] = True
        return res
