"""
AquaIntel — Optional Shadow Inference Runner
Disabled by default (`shadow_enabled=False`).
Runs candidate models asynchronously/read-only alongside baseline advisory inference,
persists predictions with isolated shadow provenance, enforces resource/latency limits,
and strictly prohibits influencing authoritative recommendations or actuator decisions.
"""

import time
import uuid
from datetime import datetime, timezone
from typing import Dict, Any, Optional

import numpy as np
import pandas as pd

try:
    from app.models import PredictionRecord
except ImportError:
    from backend.app.models.models import PredictionRecord

from ai.training.artifact_manager import ModelArtifactManager
from ai.evaluation.evaluator import IndependentModelEvaluator


class ShadowInferenceService:
    """
    Isolated candidate shadow runner with default-off safety switch.
    """

    DEFAULT_ENABLED = False
    MAX_LATENCY_MS = 250.0

    @classmethod
    def run_shadow_prediction(
        cls,
        db: Any,
        model_id: str,
        model_version: str,
        farm_id: int,
        pond_id: int,
        input_features: Dict[str, Any],
        shadow_enabled: bool = DEFAULT_ENABLED,
        max_latency_ms: float = MAX_LATENCY_MS,
        persist_shadow_record: bool = True,
    ) -> Dict[str, Any]:
        """
        Executes candidate shadow inference ONLY when explicitly enabled.
        Returns clear shadow provenance and zero authoritative/actuator authority.
        """
        if not shadow_enabled:
            return {
                "executed": False,
                "status": "SHADOW_DISABLED",
                "reason": "Shadow inference is disabled by default.",
                "authoritative_recommendation_modified": False,
                "actuator_control_authorized": False,
            }

        t0 = time.perf_counter()
        artifact_bundle, art_rec = ModelArtifactManager.verify_and_load_artifact(
            db, model_id, model_version, farm_id=farm_id
        )

        if art_rec.farm_id is not None and art_rec.farm_id != farm_id:
            raise PermissionError("Tenant isolation: Shadow model artifact belongs to a different farm.")

        if art_rec.domain == "GROWTH_BIOMASS" and art_rec.artifact_format == "json_params":
            doc = float(input_features.get("doc") or input_features.get("culture_day") or 45.0)
            w_inf = float(artifact_bundle["W_inf_g"])
            k_val = float(artifact_bundle["k_daily"])
            t0_val = float(artifact_bundle["t0_days"])
            val = float(w_inf * (max(1e-4, 1.0 - np.exp(-k_val * (doc - t0_val))) ** 3))
            pred_payload: Dict[str, Any] = {"shadow_abw_g": round(val, 2)}
        else:
            est = artifact_bundle["estimator"]
            df_one = pd.DataFrame([input_features])
            X = IndependentModelEvaluator.prepare_inference_features(df_one, artifact_bundle)
            pred_raw = est.predict(X)[0]
            if hasattr(est, "predict_proba"):
                probs = est.predict_proba(X)[0]
                prob_dict = {str(c): round(float(p), 4) for c, p in zip(est.classes_, probs)}
                pred_payload = {"shadow_predicted_class": str(pred_raw), "probabilities": prob_dict}
            else:
                val = float(pred_raw)
                if art_rec.domain == "SMART_FEEDING":
                    val = max(float(artifact_bundle.get("post_clip_min", 0.0)), val)
                pred_payload = {"shadow_numeric_value": round(val, 4)}

        elapsed_ms = round((time.perf_counter() - t0) * 1000.0, 2)
        if elapsed_ms > max_latency_ms:
            return {
                "executed": False,
                "status": "RESOURCE_LIMIT_EXCEEDED",
                "latency_ms": elapsed_ms,
                "authoritative_recommendation_modified": False,
                "actuator_control_authorized": False,
            }

        shadow_pred_id = f"SHAD-{uuid.uuid4().hex[:12].upper()}"
        if persist_shadow_record:
            rec = PredictionRecord(
                prediction_id=shadow_pred_id,
                farm_id=farm_id,
                pond_id=pond_id,
                domain=art_rec.domain,
                prediction_type=f"SHADOW_{art_rec.domain}",
                model_id=model_id,
                model_version=model_version,
                training_dataset_version=art_rec.dataset_version_id,
                feature_schema_version=art_rec.feature_schema_version,
                prediction_timestamp=datetime.now(timezone.utc),
                predicted_value=pred_payload,
                confidence_or_uncertainty={"calibration_status": "SHADOW_CANDIDATE_EVALUATION"},
                data_quality_status="SHADOW_INFERENCE",
                data_provenance="SHADOW_CANDIDATE_EVALUATION",
                is_simulated=bool(art_rec.is_synthetic),
                safety_interlock_status="SHADOW_ONLY_NO_AUTHORITATIVE_INFLUENCE",
                input_data_refs=input_features,
                metadata_payload={"is_shadow": True, "authoritative_influence": False},
            )
            db.add(rec)
            db.commit()

        return {
            "executed": True,
            "status": "SHADOW_RECORDED",
            "shadow_prediction_id": shadow_pred_id,
            "is_shadow": True,
            "shadow_provenance": "SHADOW_CANDIDATE_EVALUATION",
            "model_id": model_id,
            "model_version": model_version,
            "farm_id": farm_id,
            "pond_id": pond_id,
            "prediction": pred_payload,
            "latency_ms": elapsed_ms,
            "authoritative_recommendation_modified": False,
            "actuator_control_authorized": False,
        }
