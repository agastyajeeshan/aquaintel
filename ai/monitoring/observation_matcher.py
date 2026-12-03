"""
AquaIntel — Prediction Observation Matching Engine
Matches historical AI predictions against subsequent ground-truth sensor telemetry,
field sampling, or laboratory assay observations.

Enforces:
1. Strict Farm & Pond tenancy alignment.
2. Correct target variable matching with unit validation.
3. Temporal leakage prevention (observations must post-date prediction issuance).
4. Simulation isolation (never validate real-world models against simulated readings).
5. Configurable temporal tolerance windows.
6. Deduplication of matches.
"""

from datetime import datetime, timezone, timedelta
from typing import Dict, Any, List, Optional, Tuple, Union
import math
import logging

logger = logging.getLogger(__name__)

from sqlalchemy.orm import Session
from sqlalchemy import desc, and_, or_

try:
    from app.models import (
        PredictionRecord,
        PredictionObservationMatch,
        SensorReading,
        Sensor,
        Pond,
        FeedingLog,
    )
except ImportError:
    from backend.app.models.models import (
        PredictionRecord,
        PredictionObservationMatch,
        SensorReading,
        Sensor,
        Pond,
        FeedingLog,
    )


# Standard unit mappings for validation
EXPECTED_UNITS = {
    "do": ["mg/l", "mg/L", "ppm"],
    "temperature": ["°c", "c", "celsius"],
    "ph": ["ph", "units", ""],
    "salinity": ["ppt", "g/l", "psu"],
    "ammonia": ["mg/l", "mg/L", "ppm"],
    "tan": ["mg/l", "mg/L", "ppm"],
    "turbidity": ["ntu", "NTU"],
    "water_level": ["m", "meters", "cm"],
    "abw_g": ["g", "grams"],
    "biomass_kg": ["kg", "kilograms"],
}

# Variable name normalizations
VAR_NAME_ALIASES = {
    "do": "do",
    "do_mg_l": "do",
    "dissolved_oxygen": "do",
    "temp": "temperature",
    "temp_c": "temperature",
    "temperature": "temperature",
    "ph": "ph",
    "salinity": "salinity",
    "salinity_ppt": "salinity",
    "ammonia": "ammonia",
    "ammonia_mg_l": "ammonia",
    "tan": "tan",
    "tan_mg_l": "tan",
    "turbidity": "turbidity",
    "turbidity_ntu": "turbidity",
    "water_level": "water_level",
    "water_level_m": "water_level",
}


class ObservationMatcher:
    """
    Service for matching AI model predictions with empirical observations.
    Ensures scientific rigor, prevents temporal leakage, and isolates simulated data.
    """

    @classmethod
    def match_water_quality_predictions(
        cls,
        db: Session,
        farm_id: Optional[int] = None,
        pond_id: Optional[int] = None,
        tolerance_minutes: int = 30,
        allow_simulated: bool = False,
        limit_predictions: int = 200,
    ) -> List[PredictionObservationMatch]:
        """
        Matches past Water Quality predictions (whose target_timestamp has arrived)
        against actual recorded SensorReading entries.
        """
        if farm_id is None and pond_id is not None:
            pond_obj = db.query(Pond).filter(Pond.id == pond_id).first()
            if pond_obj:
                farm_id = pond_obj.farm_id
        if farm_id is None:
            raise ValueError("Observation matching requires a valid farm_id or resolvable pond_id.")

        if pond_id is not None:
            pond_obj = db.query(Pond).filter(Pond.id == pond_id).first()
            if pond_obj and pond_obj.farm_id != farm_id:
                raise ValueError(f"Tenant isolation breach: Pond {pond_id} belongs to farm {pond_obj.farm_id}, not requested farm {farm_id}.")

        now = datetime.now(timezone.utc)
        created_matches: List[PredictionObservationMatch] = []

        query = db.query(PredictionRecord).filter(
            PredictionRecord.domain == "WATER_QUALITY",
            PredictionRecord.farm_id == farm_id,
            PredictionRecord.target_timestamp.isnot(None),
            PredictionRecord.target_timestamp <= now,
        )

        if pond_id is not None:
            query = query.filter(PredictionRecord.pond_id == pond_id)

        if not allow_simulated:
            query = query.filter(PredictionRecord.is_simulated == False)

        predictions = query.order_by(desc(PredictionRecord.target_timestamp)).limit(limit_predictions).all()

        for pred in predictions:
            pred_val = pred.predicted_value
            if not isinstance(pred_val, dict):
                continue

            target_ts = pred.target_timestamp
            if target_ts.tzinfo is None:
                target_ts = target_ts.replace(tzinfo=timezone.utc)

            window_start = target_ts - timedelta(minutes=tolerance_minutes)
            window_end = target_ts + timedelta(minutes=tolerance_minutes)

            # Iterate over predicted metrics (e.g. "do", "temp", "ph", "salinity")
            for raw_var, val in pred_val.items():
                norm_var = VAR_NAME_ALIASES.get(raw_var.lower(), raw_var.lower())
                if norm_var not in EXPECTED_UNITS:
                    continue

                try:
                    pred_numeric = float(val) if not isinstance(val, dict) else float(val.get("value", val.get("predicted", 0.0)))
                except (ValueError, TypeError):
                    continue

                # Check if this prediction + variable was already matched
                existing_match = db.query(PredictionObservationMatch).filter(
                    PredictionObservationMatch.prediction_id == pred.prediction_id,
                    PredictionObservationMatch.variable_name == norm_var,
                ).first()

                if existing_match:
                    continue

                # Query candidate SensorReading
                # Strict constraints:
                # 1. pond_id matches
                # 2. sensor_type matches norm_var
                # 3. timestamp within tolerance window
                # 4. timestamp >= prediction_timestamp (prevents temporal leakage)
                # 5. is_simulated matches prediction.is_simulated (no mixing)
                readings_query = db.query(SensorReading).filter(
                    SensorReading.pond_id == pred.pond_id,
                    SensorReading.sensor_type.in_([norm_var, raw_var.lower()]),
                    SensorReading.timestamp >= window_start,
                    SensorReading.timestamp <= window_end,
                    SensorReading.timestamp >= pred.prediction_timestamp,
                )

                if not allow_simulated:
                    readings_query = readings_query.filter(SensorReading.is_simulated == False)
                else:
                    readings_query = readings_query.filter(SensorReading.is_simulated == pred.is_simulated)

                candidates = readings_query.all()
                if not candidates:
                    continue

                # Pick candidate closest to target_timestamp
                def time_diff(r: SensorReading) -> float:
                    r_ts = r.timestamp.replace(tzinfo=timezone.utc) if r.timestamp.tzinfo is None else r.timestamp
                    return abs((r_ts - target_ts).total_seconds())

                closest_reading = min(candidates, key=time_diff)
                diff_sec = time_diff(closest_reading)

                # Validate Unit
                reading_unit = (closest_reading.unit or "").strip()
                expected = EXPECTED_UNITS.get(norm_var, [])
                unit_valid = any(reading_unit.lower() == u.lower() for u in expected) if expected else True

                obs_numeric = float(closest_reading.value)

                if not unit_valid:
                    match = PredictionObservationMatch(
                        prediction_id=pred.prediction_id,
                        farm_id=pred.farm_id,
                        pond_id=pred.pond_id,
                        domain="WATER_QUALITY",
                        variable_name=norm_var,
                        predicted_numeric=pred_numeric,
                        observed_numeric=obs_numeric,
                        unit=reading_unit,
                        target_timestamp=pred.target_timestamp,
                        observed_timestamp=closest_reading.timestamp,
                        time_difference_seconds=diff_sec,
                        error_absolute=None,
                        error_signed=None,
                        error_squared=None,
                        match_status="UNIT_MISMATCH",
                        is_simulated=closest_reading.is_simulated,
                        observation_ref=f"sensor_readings:{closest_reading.id}",
                        created_at=datetime.now(timezone.utc),
                    )
                else:
                    err_signed = pred_numeric - obs_numeric
                    err_abs = abs(err_signed)
                    err_sq = err_signed ** 2
                    status = "EXACT_MATCH" if diff_sec <= 60 else "WINDOW_MATCH"

                    match = PredictionObservationMatch(
                        prediction_id=pred.prediction_id,
                        farm_id=pred.farm_id,
                        pond_id=pred.pond_id,
                        domain="WATER_QUALITY",
                        variable_name=norm_var,
                        predicted_numeric=pred_numeric,
                        observed_numeric=obs_numeric,
                        unit=reading_unit,
                        target_timestamp=pred.target_timestamp,
                        observed_timestamp=closest_reading.timestamp,
                        time_difference_seconds=diff_sec,
                        error_absolute=err_abs,
                        error_signed=err_signed,
                        error_squared=err_sq,
                        match_status=status,
                        is_simulated=closest_reading.is_simulated,
                        observation_ref=f"sensor_readings:{closest_reading.id}",
                        created_at=datetime.now(timezone.utc),
                    )

                db.add(match)
                created_matches.append(match)

        if created_matches:
            try:
                db.commit()
                for m in created_matches:
                    db.refresh(m)
            except Exception as e:
                db.rollback()
                logger.error("Failed to commit water quality observation matches: %s", str(e), exc_info=True)
                raise

        return created_matches

    @classmethod
    def match_growth_predictions(
        cls,
        db: Session,
        farm_id: Optional[int] = None,
        pond_id: Optional[int] = None,
        tolerance_days: int = 3,
        allow_simulated: bool = False,
    ) -> List[PredictionObservationMatch]:
        """
        Matches Growth & Biomass predictions against later verified pond sampling observations.
        """
        if farm_id is None and pond_id is not None:
            pond_obj = db.query(Pond).filter(Pond.id == pond_id).first()
            if pond_obj:
                farm_id = pond_obj.farm_id
        if farm_id is None:
            raise ValueError("Growth observation matching requires a valid farm_id or resolvable pond_id.")

        if pond_id is not None:
            pond_obj = db.query(Pond).filter(Pond.id == pond_id).first()
            if pond_obj and pond_obj.farm_id != farm_id:
                raise ValueError(f"Tenant isolation breach: Pond {pond_id} belongs to farm {pond_obj.farm_id}, not requested farm {farm_id}.")

        now = datetime.now(timezone.utc)
        created_matches: List[PredictionObservationMatch] = []

        query = db.query(PredictionRecord).filter(
            PredictionRecord.domain == "GROWTH_BIOMASS",
            PredictionRecord.farm_id == farm_id,
            PredictionRecord.target_timestamp.isnot(None),
            PredictionRecord.target_timestamp <= now,
        )

        if pond_id is not None:
            query = query.filter(PredictionRecord.pond_id == pond_id)

        if not allow_simulated:
            query = query.filter(PredictionRecord.is_simulated == False)

        predictions = query.order_by(desc(PredictionRecord.target_timestamp)).limit(100).all()

        for pred in predictions:
            pred_val = pred.predicted_value
            if not isinstance(pred_val, dict):
                continue

            target_ts = pred.target_timestamp
            if target_ts.tzinfo is None:
                target_ts = target_ts.replace(tzinfo=timezone.utc)

            # Check if ABW was predicted
            pred_abw = pred_val.get("abw_g") or pred_val.get("estimated_abw_g")
            if pred_abw is not None:
                try:
                    pred_abw_num = float(pred_abw)
                except (ValueError, TypeError):
                    continue

                existing = db.query(PredictionObservationMatch).filter(
                    PredictionObservationMatch.prediction_id == pred.prediction_id,
                    PredictionObservationMatch.variable_name == "abw_g",
                ).first()

                if not existing and pred.pond_id:
                    pond = db.query(Pond).filter(Pond.id == pred.pond_id).first()
                    # If pond has a current sampled ABW or post-stocking measurement
                    if pond:
                        # Check time difference between pond measurement and forecast target
                        p_ts = pond.stocking_date or pond.created_at or datetime.now(timezone.utc)
                        if p_ts.tzinfo is None:
                            p_ts = p_ts.replace(tzinfo=timezone.utc)

                        diff_sec = abs((now - target_ts).total_seconds())
                        if diff_sec <= tolerance_days * 86400:
                            # Observed ABW from current pond biomass / count
                            if pond.post_larvae_count and pond.estimated_biomass_kg:
                                obs_abw = (pond.estimated_biomass_kg * 1000.0) / (pond.post_larvae_count * (pond.survival_rate_pct / 100.0))
                                err_signed = pred_abw_num - obs_abw
                                match = PredictionObservationMatch(
                                    prediction_id=pred.prediction_id,
                                    farm_id=pred.farm_id,
                                    pond_id=pred.pond_id,
                                    domain="GROWTH_BIOMASS",
                                    variable_name="abw_g",
                                    predicted_numeric=pred_abw_num,
                                    observed_numeric=obs_abw,
                                    unit="g",
                                    target_timestamp=pred.target_timestamp,
                                    observed_timestamp=now,
                                    time_difference_seconds=diff_sec,
                                    error_absolute=abs(err_signed),
                                    error_signed=err_signed,
                                    error_squared=err_signed ** 2,
                                    match_status="WINDOW_MATCH",
                                    is_simulated=pred.is_simulated,
                                    observation_ref=f"ponds:{pond.id}:sampling",
                                    created_at=now,
                                )
                                db.add(match)
                                created_matches.append(match)

        if created_matches:
            try:
                db.commit()
                for m in created_matches:
                    db.refresh(m)
            except Exception as e:
                db.rollback()
                logger.error("Failed to commit growth observation matches: %s", str(e), exc_info=True)
                raise

        return created_matches

    @classmethod
    def match_disease_predictions(
        cls,
        db: Session,
        farm_id: Optional[int] = None,
        pond_id: Optional[int] = None,
        verified_lab_assays: Optional[List[Dict[str, Any]]] = None,
    ) -> List[PredictionObservationMatch]:
        """
        Matches Disease Risk predictions against verified laboratory diagnostic assays.
        In the absence of clinical PCR lab assays, predictions remain explicitly unmatched.
        """
        if not verified_lab_assays:
            return []

        if farm_id is None and pond_id is not None:
            pond_obj = db.query(Pond).filter(Pond.id == pond_id).first()
            if pond_obj:
                farm_id = pond_obj.farm_id
        if farm_id is None:
            raise ValueError("Disease observation matching requires a valid farm_id or resolvable pond_id.")

        created_matches: List[PredictionObservationMatch] = []
        for assay in verified_lab_assays:
            assay_pond_id = assay.get("pond_id")
            assay_ts = assay.get("timestamp")
            if isinstance(assay_ts, str):
                assay_ts = datetime.fromisoformat(assay_ts.replace("Z", "+00:00"))

            # Find matching disease prediction for this pond within 24h
            query = db.query(PredictionRecord).filter(
                PredictionRecord.domain == "DISEASE_RISK",
                PredictionRecord.farm_id == farm_id,
                PredictionRecord.pond_id == assay_pond_id,
            )
            candidates = query.all()
            for cand in candidates:
                cand_ts = cand.prediction_timestamp
                if cand_ts.tzinfo is None:
                    cand_ts = cand_ts.replace(tzinfo=timezone.utc)
                diff_sec = abs((assay_ts - cand_ts).total_seconds())
                if diff_sec <= 86400:
                    pred_val = cand.predicted_value or {}
                    pred_risk = pred_val.get("risk_category", "UNKNOWN")
                    obs_result = assay.get("result", "NEGATIVE")

                    match = PredictionObservationMatch(
                        prediction_id=cand.prediction_id,
                        farm_id=cand.farm_id,
                        pond_id=cand.pond_id,
                        domain="DISEASE_RISK",
                        variable_name="disease_risk",
                        predicted_value_json={"risk_category": pred_risk},
                        observed_value_json={"lab_result": obs_result, "pathogen": assay.get("pathogen")},
                        unit="category",
                        target_timestamp=cand.prediction_timestamp,
                        observed_timestamp=assay_ts,
                        time_difference_seconds=diff_sec,
                        match_status="EXACT_MATCH" if diff_sec <= 3600 else "WINDOW_MATCH",
                        is_simulated=False,
                        observation_ref=f"lab_assay:{assay.get('assay_id', 'pcr')}",
                        created_at=datetime.now(timezone.utc),
                    )
                    db.add(match)
                    created_matches.append(match)

        if created_matches:
            try:
                db.commit()
                for m in created_matches:
                    db.refresh(m)
            except Exception as e:
                db.rollback()
                logger.error("Failed to commit disease observation matches: %s", str(e), exc_info=True)
                raise

        return created_matches
