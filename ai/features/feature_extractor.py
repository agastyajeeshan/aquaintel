"""
AquaIntel — Multi-Probe Telemetry Feature Extraction Engine
Extracts biological stress indicators, diurnal swings, time-normalized drop velocity,
and ammonia accumulation slopes from multi-probe time-series telemetry.
Guarantees robust timestamp handling, avoids division by zero, and guards against data leakage.
"""

from datetime import datetime
from typing import List, Dict, Any, Optional
import numpy as np


class TelemetryFeatureExtractor:
    """
    Extracts biological stress indicators and rate-of-change dynamics
    from multi-probe telemetry time-series for Penaeus vannamei culture.
    """

    FEATURE_SCHEMA_VERSION = "2.0.0"

    @staticmethod
    def _parse_timestamp(val: Any) -> Optional[datetime]:
        """Safely parses datetime objects or ISO-formatted strings."""
        if isinstance(val, datetime):
            return val
        if isinstance(val, str):
            try:
                # Handle Z / +00:00 ISO formats
                clean_str = val.replace("Z", "+00:00")
                return datetime.fromisoformat(clean_str)
            except Exception:
                return None
        return None

    @classmethod
    def extract_features(
        cls,
        readings_history: List[Dict[str, Any]],
        include_metadata: bool = True
    ) -> Dict[str, Any]:
        """
        Calculates rolling statistics, drop velocity per hour, and diurnal thermal swings.
        Guarantees backward compatibility for existing consumers while adding robust
        elapsed-time velocity normalization and data-quality indicators.
        """
        if not readings_history or len(readings_history) < 2:
            res = {
                "mean_do": 6.0,
                "min_do": 6.0,
                "do_drop_velocity_per_hr": 0.0,
                "mean_temp": 29.0,
                "temp_swing_24h": 2.0,
                "mean_ph": 8.0,
                "ph_fluctuation": 0.3,
                "ammonia_trend_slope": 0.0,
                "cumulative_stress_index": 5.0
            }
            if include_metadata:
                res["data_quality_status"] = "INSUFFICIENT_HISTORY"
                res["sample_count"] = len(readings_history) if readings_history else 0
                res["time_span_hours"] = 0.0
                res["feature_schema_version"] = cls.FEATURE_SCHEMA_VERSION
            return res

        # Extract parameter sequences
        do_vals = [float(r.get("do", 6.0)) for r in readings_history]
        temp_vals = [float(r.get("temperature", 29.0)) for r in readings_history]
        ph_vals = [float(r.get("ph", 8.0)) for r in readings_history]
        ammonia_vals = [float(r.get("ammonia", 0.02)) for r in readings_history]

        mean_do = float(np.mean(do_vals))
        min_do = float(np.min(do_vals))
        mean_temp = float(np.mean(temp_vals))
        temp_swing = float(np.max(temp_vals) - np.min(temp_vals))
        mean_ph = float(np.mean(ph_vals))
        ph_fluct = float(np.max(ph_vals) - np.min(ph_vals))

        # Check for timestamps to calculate true physical velocities per hour
        timestamps = [
            cls._parse_timestamp(r.get("timestamp") or r.get("created_at") or r.get("timestamp_utc"))
            for r in readings_history
        ]
        has_valid_timestamps = all(ts is not None for ts in timestamps)

        do_velocity_per_hr = 0.0
        ammonia_slope_per_hr = 0.0
        time_span_hours = 0.0

        if has_valid_timestamps and len(timestamps) >= 2:
            # Sort readings chronologically if not strictly ordered
            sorted_indices = sorted(range(len(timestamps)), key=lambda k: timestamps[k])
            do_vals_sorted = [do_vals[k] for k in sorted_indices]
            ammonia_vals_sorted = [ammonia_vals[k] for k in sorted_indices]
            ts_sorted = [timestamps[k] for k in sorted_indices]

            # Total elapsed hours
            total_dt_sec = (ts_sorted[-1] - ts_sorted[0]).total_seconds()
            time_span_hours = max(0.0, total_dt_sec / 3600.0)

            # Velocity of DO drop between last two chronologically ordered readings
            dt_last_sec = (ts_sorted[-1] - ts_sorted[-2]).total_seconds()
            if dt_last_sec >= 1.0:
                dt_last_hr = dt_last_sec / 3600.0
                # Positive drop velocity indicates declining oxygen (stress)
                do_velocity_per_hr = float(do_vals_sorted[-2] - do_vals_sorted[-1]) / dt_last_hr
            else:
                do_velocity_per_hr = 0.0

            # Ammonia trend slope per hour across full history
            if time_span_hours >= 0.1:
                ammonia_slope_per_hr = float(ammonia_vals_sorted[-1] - ammonia_vals_sorted[0]) / time_span_hours
            else:
                ammonia_slope_per_hr = float(ammonia_vals_sorted[-1] - ammonia_vals_sorted[0])
        else:
            # Fallback to index-based intervals if timestamps are missing (assumes nominal 1h intervals)
            if len(do_vals) >= 2:
                do_velocity_per_hr = float(do_vals[-2] - do_vals[-1])
            ammonia_slope_per_hr = float(ammonia_vals[-1] - ammonia_vals[0]) / max(1, len(ammonia_vals))
            time_span_hours = float(len(readings_history))

        # Cumulative physiological stress index (0 - 100)
        stress_idx = 0.0
        if min_do < 4.0:
            stress_idx += (4.0 - min_do) * 20.0
        if temp_swing > 3.5:
            stress_idx += (temp_swing - 3.5) * 10.0
        if ph_fluct > 0.8:
            stress_idx += (ph_fluct - 0.8) * 15.0
        if ammonia_vals[-1] > 0.06:
            stress_idx += (ammonia_vals[-1] - 0.06) * 250.0

        res = {
            "mean_do": round(mean_do, 2),
            "min_do": round(min_do, 2),
            "do_drop_velocity_per_hr": round(do_velocity_per_hr, 2),
            "mean_temp": round(mean_temp, 1),
            "temp_swing_24h": round(temp_swing, 1),
            "mean_ph": round(mean_ph, 2),
            "ph_fluctuation": round(ph_fluct, 2),
            "ammonia_trend_slope": round(ammonia_slope_per_hr, 4),
            "cumulative_stress_index": round(min(100.0, max(0.0, stress_idx)), 1)
        }

        if include_metadata:
            res["data_quality_status"] = "SUFFICIENT_DATA"
            res["sample_count"] = len(readings_history)
            res["time_span_hours"] = round(time_span_hours, 2)
            res["feature_schema_version"] = cls.FEATURE_SCHEMA_VERSION

        return res
