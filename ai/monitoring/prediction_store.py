"""
AquaIntel — AI Prediction Persistence Service
Persists AI inference envelopes across Water Quality, Disease, Feeding, and Growth domains
with full provenance, auditability, temporal integrity, and simulated-data tracking.
"""

from datetime import datetime, timezone, timedelta
from typing import Dict, Any, List, Optional, Tuple, Union
import uuid
import json
import logging

logger = logging.getLogger(__name__)

from sqlalchemy.orm import Session
from sqlalchemy import desc, and_

try:
    from app.models import PredictionRecord, Pond
except ImportError:
    from backend.app.models.models import PredictionRecord, Pond
from ai.inference.provenance import PredictionEnvelope, PredictionDomain


class PredictionStore:
    """
    Central persistence service for AquaIntel AI predictions.
    Ensures complete provenance, immutability, and farm/pond tenancy isolation.
    """

    @staticmethod
    def _parse_timestamp(ts: Any) -> datetime:
        """Parses various timestamp representations into a UTC datetime object."""
        if isinstance(ts, datetime):
            return ts
        if isinstance(ts, str):
            try:
                # Handle ISO strings
                clean_ts = ts.replace("Z", "+00:00")
                return datetime.fromisoformat(clean_ts)
            except Exception:
                pass
        return datetime.now(timezone.utc)

    @classmethod
    def persist_envelope(
        cls,
        db: Session,
        envelope: Union[PredictionEnvelope, Dict[str, Any]],
        prediction_type: Optional[str] = None,
        unit: Optional[str] = None,
        target_timestamp: Optional[datetime] = None,
        forecast_horizon_hours: Optional[int] = None,
        metadata_payload: Optional[Dict[str, Any]] = None,
    ) -> List[PredictionRecord]:
        """
        Persists a PredictionEnvelope into the prediction_records database table.
        If the envelope represents a multi-horizon forecast (e.g. Water Quality with 3h, 6h, etc.),
        creates traceable horizon records with distinct target timestamps.
        
        Returns the list of created PredictionRecord instances.
        """
        if isinstance(envelope, PredictionEnvelope):
            data = envelope.to_dict()
        elif isinstance(envelope, dict):
            data = envelope
        else:
            raise ValueError(f"Unsupported envelope type: {type(envelope)}")

        base_pred_id = data.get("prediction_id") or f"PRED-{uuid.uuid4().hex[:12].upper()}"
        farm_id = data.get("farm_id")
        pond_id = data.get("pond_id")

        # Resolve farm_id from pond if omitted
        if farm_id is None and pond_id is not None:
            pond_obj = db.query(Pond).filter(Pond.id == pond_id).first()
            if pond_obj:
                farm_id = pond_obj.farm_id

        if farm_id is None:
            raise ValueError("Prediction persistence requires a valid farm_id or resolvable pond_id.")

        # If both farm_id and pond_id are provided, verify tenant consistency
        if pond_id is not None:
            pond_obj = db.query(Pond).filter(Pond.id == pond_id).first()
            if pond_obj and pond_obj.farm_id != farm_id:
                raise ValueError(f"Tenant isolation breach: Pond {pond_id} belongs to farm {pond_obj.farm_id}, not requested farm {farm_id}.")

        domain_str = data.get("domain", "WATER_QUALITY").upper()
        model_id = data.get("model_id", "AQUAINTEL-UNKNOWN")
        model_version = data.get("model_version", "1.0.0")
        training_dataset_version = data.get("training_dataset_version")
        feature_schema_version = data.get("feature_schema_version", "1.0.0")
        
        pred_ts = cls._parse_timestamp(data.get("timestamp_utc", datetime.now(timezone.utc)))
        is_simulated = bool(data.get("is_simulated", False))
        data_quality_status = data.get("data_quality_status", "SUFFICIENT_DATA")
        safety_interlock_status = data.get("safety_interlock_status", "ADVISORY_ONLY_NOT_ACTUATED")
        input_data_refs = data.get("input_data_refs") or {}
        confidence_or_uncertainty = data.get("confidence_or_uncertainty") or {}
        uncertainty_type = confidence_or_uncertainty.get("calibration_status") or confidence_or_uncertainty.get("method")
        
        persisted_records: List[PredictionRecord] = []

        # Check if this prediction has sub-horizons (e.g. Water Quality multi-horizon forecast)
        horizons_dict = data.get("horizons")
        if domain_str == "WATER_QUALITY" and isinstance(horizons_dict, dict) and len(horizons_dict) > 0:
            # Multi-horizon forecast: create parent/summary record first
            resolved_pred_type = prediction_type or "MULTI_HORIZON_WQ_FORECAST"
            
            # Check for existing duplicate
            existing = db.query(PredictionRecord).filter(
                PredictionRecord.prediction_id == base_pred_id
            ).first()
            
            if not existing:
                parent_rec = PredictionRecord(
                    prediction_id=base_pred_id,
                    farm_id=farm_id,
                    pond_id=pond_id,
                    domain=domain_str,
                    prediction_type=resolved_pred_type,
                    model_id=model_id,
                    model_version=model_version,
                    training_dataset_version=training_dataset_version,
                    feature_schema_version=feature_schema_version,
                    prediction_timestamp=pred_ts,
                    target_timestamp=None,
                    forecast_horizon_hours=data.get("forecast_horizon_hours", 168),
                    predicted_value=data.get("prediction_value", {}),
                    unit="mg/L, °C, ppt",
                    confidence_or_uncertainty=confidence_or_uncertainty,
                    uncertainty_type=uncertainty_type,
                    data_quality_status=data_quality_status,
                    data_provenance=data.get("data_provenance", "TELEMETRY_ENGINE"),
                    is_simulated=is_simulated,
                    safety_interlock_status=safety_interlock_status,
                    input_data_refs=input_data_refs,
                    input_observation_window=input_data_refs.get("reading_timestamp"),
                    metadata_payload=metadata_payload or {
                        "clinical_disclaimer": data.get("clinical_or_operational_disclaimer"),
                        "explanation": data.get("explanation"),
                        "anomaly_evaluation": data.get("anomaly_evaluation"),
                    },
                    created_at=datetime.now(timezone.utc),
                )
                db.add(parent_rec)
                persisted_records.append(parent_rec)

            # Now create individual horizon records for observation matching
            for h_key, h_metrics in horizons_dict.items():
                try:
                    # h_key like "3h", "6h", "12h", "24h", "72h", "168h" or int
                    h_int = int(str(h_key).lower().replace("h", "").strip())
                except ValueError:
                    continue

                sub_pred_id = f"{base_pred_id}-H{h_int}"
                sub_target_ts = pred_ts + timedelta(hours=h_int)

                existing_sub = db.query(PredictionRecord).filter(
                    PredictionRecord.prediction_id == sub_pred_id
                ).first()

                if not existing_sub:
                    sub_rec = PredictionRecord(
                        prediction_id=sub_pred_id,
                        farm_id=farm_id,
                        pond_id=pond_id,
                        domain=domain_str,
                        prediction_type=f"WQ_FORECAST_{h_int}H",
                        model_id=model_id,
                        model_version=model_version,
                        training_dataset_version=training_dataset_version,
                        feature_schema_version=feature_schema_version,
                        prediction_timestamp=pred_ts,
                        target_timestamp=sub_target_ts,
                        forecast_horizon_hours=h_int,
                        predicted_value=h_metrics,
                        unit="mg/L, °C, ppt",
                        confidence_or_uncertainty=confidence_or_uncertainty,
                        uncertainty_type=uncertainty_type,
                        data_quality_status=data_quality_status,
                        data_provenance=data.get("data_provenance", "TELEMETRY_ENGINE"),
                        is_simulated=is_simulated,
                        safety_interlock_status=safety_interlock_status,
                        input_data_refs=input_data_refs,
                        input_observation_window=input_data_refs.get("reading_timestamp"),
                        metadata_payload={"parent_prediction_id": base_pred_id},
                        created_at=datetime.now(timezone.utc),
                    )
                    db.add(sub_rec)
                    persisted_records.append(sub_rec)

        else:
            # Single domain prediction (Disease, Feeding, Growth, or single WQ)
            resolved_pred_type = prediction_type or f"{domain_str}_INFERENCE"
            resolved_target_ts = target_timestamp
            if resolved_target_ts is None and forecast_horizon_hours:
                resolved_target_ts = pred_ts + timedelta(hours=forecast_horizon_hours)

            resolved_unit = unit
            if not resolved_unit:
                if domain_str == "SMART_FEEDING":
                    resolved_unit = "kg/day"
                elif domain_str == "GROWTH_BIOMASS":
                    resolved_unit = "g (ABW), kg (biomass)"
                elif domain_str == "DISEASE_RISK":
                    resolved_unit = "risk_score (0-100)"
                elif domain_str == "WATER_QUALITY":
                    resolved_unit = "mg/L, °C, ppt"

            existing = db.query(PredictionRecord).filter(
                PredictionRecord.prediction_id == base_pred_id
            ).first()

            if not existing:
                rec = PredictionRecord(
                    prediction_id=base_pred_id,
                    farm_id=farm_id,
                    pond_id=pond_id,
                    domain=domain_str,
                    prediction_type=resolved_pred_type,
                    model_id=model_id,
                    model_version=model_version,
                    training_dataset_version=training_dataset_version,
                    feature_schema_version=feature_schema_version,
                    prediction_timestamp=pred_ts,
                    target_timestamp=resolved_target_ts,
                    forecast_horizon_hours=forecast_horizon_hours,
                    predicted_value=data.get("prediction_value", {}),
                    unit=resolved_unit,
                    confidence_or_uncertainty=confidence_or_uncertainty,
                    uncertainty_type=uncertainty_type,
                    data_quality_status=data_quality_status,
                    data_provenance=data.get("data_provenance", "ANALYTICS_SERVICE"),
                    is_simulated=is_simulated,
                    safety_interlock_status=safety_interlock_status,
                    input_data_refs=input_data_refs,
                    input_observation_window=input_data_refs.get("reading_timestamp"),
                    metadata_payload=metadata_payload or {
                        "clinical_disclaimer": data.get("clinical_or_operational_disclaimer"),
                        "explanation": data.get("explanation"),
                        "contributing_factors": data.get("contributing_factors"),
                        "recommendation": data.get("recommendation"),
                    },
                    created_at=datetime.now(timezone.utc),
                )
                db.add(rec)
                persisted_records.append(rec)

        if persisted_records:
            try:
                db.commit()
                for r in persisted_records:
                    db.refresh(r)
            except Exception as e:
                db.rollback()
                logger.error("Failed to commit persisted prediction records: %s", str(e), exc_info=True)
                raise

        return persisted_records

    @classmethod
    def get_prediction(cls, db: Session, prediction_id: str, farm_id: Optional[int] = None) -> Optional[PredictionRecord]:
        """Retrieves a single prediction by its unique identifier, with optional farm tenancy check."""
        query = db.query(PredictionRecord).filter(PredictionRecord.prediction_id == prediction_id)
        if farm_id is not None:
            query = query.filter(PredictionRecord.farm_id == farm_id)
        return query.first()

    @classmethod
    def query_predictions(
        cls,
        db: Session,
        farm_id: Optional[int] = None,
        pond_id: Optional[int] = None,
        domain: Optional[str] = None,
        horizon_hours: Optional[int] = None,
        is_simulated: Optional[bool] = None,
        start_time: Optional[datetime] = None,
        end_time: Optional[datetime] = None,
        skip: int = 0,
        limit: int = 100,
    ) -> Tuple[List[PredictionRecord], int]:
        """
        Queries persisted predictions with comprehensive filtering, tenancy isolation, and pagination.
        Returns a tuple of (records, total_count).
        """
        query = db.query(PredictionRecord)

        if farm_id is not None:
            query = query.filter(PredictionRecord.farm_id == farm_id)
        if pond_id is not None:
            query = query.filter(PredictionRecord.pond_id == pond_id)
        if domain is not None:
            query = query.filter(PredictionRecord.domain == domain.upper())
        if horizon_hours is not None:
            query = query.filter(PredictionRecord.forecast_horizon_hours == horizon_hours)
        if is_simulated is not None:
            query = query.filter(PredictionRecord.is_simulated == is_simulated)
        if start_time is not None:
            query = query.filter(PredictionRecord.prediction_timestamp >= start_time)
        if end_time is not None:
            query = query.filter(PredictionRecord.prediction_timestamp <= end_time)

        total_count = query.count()
        records = query.order_by(desc(PredictionRecord.prediction_timestamp)).offset(skip).limit(limit).all()
        return records, total_count
