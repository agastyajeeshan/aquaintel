"""
AquaIntel — Smart Feeding Intelligence Service
Domain C: Bio-Energetic Feeding Recommendations & Hypoxia Safeguards
Calculates stage-specific feeding rates with multi-parameter water quality modulation,
CV uneaten feed feedback, and configurable biological thresholds.
Preserves existing operational logic while adding provenance tracking and safety gates.
"""

import time
from datetime import datetime, timezone
from typing import Dict, Any, List, Optional

from ..inference.provenance import PredictionEnvelope, PredictionDomain
from backend.app.core.feeding_engine import SmartFeedingEngine


class SmartFeedingIntelligenceService:
    """
    Service coordinating feeding recommendations, stage-based baseline rates,
    hypoxia safety interlocks, and explainable feed curtailment factors.
    """

    DOMAIN = PredictionDomain.SMART_FEEDING
    MODEL_ID = "AQUAINTEL-SMART-FEED-V2.0"
    MODEL_VERSION = "2.0.0"
    FEATURE_SCHEMA_VERSION = "2.0.0"

    # Default configurable biological parameters (Litopenaeus vannamei)
    DEFAULT_CONFIG = {
        "critical_do_cutoff_mg_l": 3.2,     # 100% feed stop below this
        "suboptimal_do_curtail_mg_l": 4.0,  # 60% feed reduction
        "mild_do_curtail_mg_l": 4.8,        # 25% feed reduction
        "max_safe_temp_c": 33.5,            # 35% reduction due to metabolic stress
        "elevated_temp_c": 32.0,            # 15% reduction
        "min_safe_temp_c": 25.0,            # 40% reduction (lethargy/low digestion)
        "suboptimal_temp_c": 27.0,          # 15% reduction
        "tan_critical_mg_l": 0.15,          # 50% reduction
        "tan_warning_mg_l": 0.08,           # 20% reduction
        "uneaten_feed_curtail_pct": 30.0,   # Reduction if check tray shows leftover feed
        "default_fcr_target": 1.25,
    }

    @classmethod
    def calculate_recommendation(
        cls,
        biomass_kg: float,
        doc: int,
        temp_c: float,
        do_mg_l: float,
        ammonia_mg_l: float = 0.02,
        uneaten_feed_detected: bool = False,
        feeding_response_score: float = 8.5,
        pond_id: Optional[int] = None,
        custom_config: Optional[Dict[str, float]] = None,
        is_simulated: bool = False,
        farm_id: Optional[int] = None,
    ) -> Dict[str, Any]:
        """
        Calculates daily recommended feed (kg) and per-batch allocation with explainable adjustments.
        Strictly enforces that feed recommendations cannot directly activate physical feeder hardware.
        """
        start_time = time.perf_counter()
        now = datetime.now(timezone.utc)
        cfg = {**cls.DEFAULT_CONFIG, **(custom_config or {})}

        # 1. Base feeding percentage by Days of Culture (DOC)
        base_rate_pct = SmartFeedingEngine.get_base_feeding_rate_pct(doc)
        base_feed_kg = round(biomass_kg * (base_rate_pct / 100.0), 2)

        reduction_percentage = 0.0
        reasons: List[str] = []
        is_cutoff = False
        status = "NORMAL"

        # 2. Dissolved Oxygen Safety Interlocks
        if do_mg_l < cfg["critical_do_cutoff_mg_l"]:
            is_cutoff = True
            reduction_percentage = 100.0
            status = "CRITICAL_STOP"
            reasons.append(
                f"CRITICAL SAFETY STOP: DO is {do_mg_l:.1f} mg/L (< {cfg['critical_do_cutoff_mg_l']:.1f} mg/L). "
                f"Feeding during severe hypoxia induces fatal respiratory failure and bottom sludge accumulation."
            )
        elif do_mg_l < cfg["suboptimal_do_curtail_mg_l"]:
            reduction_percentage += 60.0
            status = "REDUCED"
            reasons.append(
                f"DO below safe limit ({do_mg_l:.1f} mg/L < {cfg['suboptimal_do_curtail_mg_l']:.1f} mg/L): Feed reduced by 60%."
            )
        elif do_mg_l < cfg["mild_do_curtail_mg_l"]:
            reduction_percentage += 25.0
            status = "REDUCED"
            reasons.append(
                f"DO slightly sub-optimal ({do_mg_l:.1f} mg/L < {cfg['mild_do_curtail_mg_l']:.1f} mg/L): Feed reduced by 25%."
            )

        # 3. Water Temperature Adjustments
        if not is_cutoff:
            if temp_c > cfg["max_safe_temp_c"]:
                reduction_percentage += 35.0
                status = "REDUCED"
                reasons.append(f"Elevated temperature ({temp_c:.1f}°C > {cfg['max_safe_temp_c']}°C): Feed cut 35% due to thermal stress.")
            elif temp_c > cfg["elevated_temp_c"]:
                reduction_percentage += 15.0
                status = "REDUCED"
                reasons.append(f"Warm water ({temp_c:.1f}°C > {cfg['elevated_temp_c']}°C): Feed adjusted down 15%.")
            elif temp_c < cfg["min_safe_temp_c"]:
                reduction_percentage += 40.0
                status = "REDUCED"
                reasons.append(f"Cold water ({temp_c:.1f}°C < {cfg['min_safe_temp_c']}°C): Digestion slowed, feed cut 40%.")
            elif temp_c < cfg["suboptimal_temp_c"]:
                reduction_percentage += 15.0
                status = "REDUCED"
                reasons.append(f"Cool water ({temp_c:.1f}°C < {cfg['suboptimal_temp_c']}°C): Feed adjusted down 15%.")

        # 4. Total Ammonia Nitrogen (TAN) Interlocks
        if not is_cutoff:
            if ammonia_mg_l > cfg["tan_critical_mg_l"]:
                reduction_percentage += 50.0
                status = "REDUCED"
                reasons.append(f"High Ammonia TAN ({ammonia_mg_l:.3f} mg/L > {cfg['tan_critical_mg_l']:.3f} mg/L): Feed reduced 50%.")
            elif ammonia_mg_l > cfg["tan_warning_mg_l"]:
                reduction_percentage += 20.0
                status = "REDUCED"
                reasons.append(f"Elevated Ammonia TAN ({ammonia_mg_l:.3f} mg/L > {cfg['tan_warning_mg_l']:.3f} mg/L): Feed reduced 20%.")

        # 5. Check Tray Uneaten Feed Adjustment
        if not is_cutoff and uneaten_feed_detected:
            reduction_percentage += cfg["uneaten_feed_curtail_pct"]
            status = "REDUCED"
            reasons.append(f"Uneaten feed in check tray: Feed reduced {cfg['uneaten_feed_curtail_pct']:.0f}% to prevent bottom fouling.")

        # 6. Feeding Response / Tray Consumption Adjustment
        if not is_cutoff:
            if feeding_response_score < 5.0:
                reduction_percentage += 20.0
                status = "REDUCED"
                reasons.append(f"Poor feeding tray response ({feeding_response_score:.1f}/10): Feed reduced 20%.")
            elif feeding_response_score >= 9.0 and reduction_percentage == 0:
                reasons.append("Optimal shrimp appetite and water conditions confirmed.")

        reduction_percentage = min(100.0, max(0.0, reduction_percentage))
        actual_feed_kg = 0.0 if is_cutoff else round(base_feed_kg * (1.0 - (reduction_percentage / 100.0)), 2)
        batch_count = 4
        batch_feed_kg = round(actual_feed_kg / batch_count, 2)

        latency_ms = round((time.perf_counter() - start_time) * 1000, 2)

        envelope = PredictionEnvelope(
            domain=cls.DOMAIN,
            model_id=cls.MODEL_ID,
            model_version=cls.MODEL_VERSION,
            feature_schema_version=cls.FEATURE_SCHEMA_VERSION,
            prediction_value={
                "status": status,
                "base_feed_kg": base_feed_kg,
                "recommended_feed_kg": actual_feed_kg,
                "batch_feed_kg": batch_feed_kg,
                "batch_count": batch_count,
                "reduction_percentage": reduction_percentage,
                "is_critical_cutoff": is_cutoff,
            },
            pond_id=pond_id,
            farm_id=farm_id,
            training_dataset_version="AQUAINTEL-FEEDING-STANDARDS-V1",
            input_data_refs={
                "biomass_kg": biomass_kg,
                "doc": doc,
                "temp_c": temp_c,
                "do_mg_l": do_mg_l,
                "ammonia_mg_l": ammonia_mg_l,
                "uneaten_feed_detected": uneaten_feed_detected,
                "feeding_response_score": feeding_response_score,
            },
            confidence_or_uncertainty={
                "fcr_target": cfg["default_fcr_target"],
                "base_rate_pct": base_rate_pct,
            },
            data_quality_status="SUFFICIENT_DATA",
            is_simulated=is_simulated,
            safety_interlock_status="ADVISORY_ONLY_NOT_ACTUATED",
            clinical_or_operational_disclaimer=(
                "Smart feeding recommendations are advisory. Feeder activation commands require authorization "
                "through the Phase 4C local safety interlock and operator approval."
            ),
            explanation=(
                f"Recommended {actual_feed_kg} kg/day ({batch_feed_kg} kg/batch across {batch_count} cycles) "
                f"based on {biomass_kg} kg biomass at DOC {doc} with {reduction_percentage:.0f}% curtailment."
            ),
            contributing_factors=reasons,
            inference_latency_ms=latency_ms,
        )

        res = envelope.to_dict()
        res["reasons"] = reasons
        res["status"] = status
        res["base_feed_kg"] = base_feed_kg
        res["recommended_feed_kg"] = actual_feed_kg
        res["batch_feed_kg"] = batch_feed_kg
        res["reduction_percentage"] = reduction_percentage
        res["is_critical_cutoff"] = is_cutoff
        return res
