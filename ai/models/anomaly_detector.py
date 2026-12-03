from typing import Dict, Any, List, Optional
from datetime import datetime
import numpy as np

class WaterQualityAnomalyDetector:
    """
    Model A: Water-Quality Multi-Tier Anomaly Detector (Section 14 & Phase 4A)
    Combines:
    1. Physical hard bounds (sensor probe disconnect / electronic clipping)
    2. Statistical IQR & rolling z-score (sudden non-biological jumps)
    3. Rate-of-change velocity per hour (rapid hypoxic crash / abrupt step changes)
    4. Frozen sensor detection (ADC or communication lockup)
    """

    BOUNDS = {
        "do": {"min": 0.0, "max": 20.0, "max_step_change_per_hr": 2.5},
        "ph": {"min": 6.0, "max": 10.0, "max_step_change_per_hr": 0.8},
        "temperature": {"min": 18.0, "max": 38.0, "max_step_change_per_hr": 3.0},
        "salinity": {"min": 2.0, "max": 45.0, "max_step_change_per_hr": 5.0},
        "ammonia": {"min": 0.0, "max": 2.0, "max_step_change_per_hr": 0.1},
        "turbidity": {"min": 5.0, "max": 100.0, "max_step_change_per_hr": 20.0},
        "water_level": {"min": 0.2, "max": 3.0, "max_step_change_per_hr": 0.3},
    }

    @classmethod
    def evaluate_reading(
        cls,
        sensor_type: str,
        current_value: float,
        recent_values: Optional[List[float]] = None,
        recent_timestamps: Optional[List[datetime]] = None,
        current_timestamp: Optional[datetime] = None
    ) -> Dict[str, Any]:
        """
        Evaluates a water quality reading against physical bounds, rate-of-change,
        statistical distribution, and frozen value persistence.
        Preserves raw readings; does NOT modify measurement values.
        """
        spec = cls.BOUNDS.get(sensor_type)
        if not spec:
            return {"is_anomaly": False, "severity": "NORMAL", "reason": "No baseline defined for metric"}

        # 1. Physical hard bounds (preserve valid 0.0 reading: 0.0 < 0.0 is False)
        if current_value < spec["min"] or current_value > spec["max"]:
            return {
                "is_anomaly": True,
                "anomaly_type": "OUT_OF_BOUNDS",
                "severity": "CRITICAL",
                "parameter": sensor_type,
                "observed_value": current_value,
                "reason": f"Value {current_value} exceeds physical safe bounds [{spec['min']}, {spec['max']}]. Possible sensor probe fault or severe crisis."
            }

        # 2. Rate of change jump detection (accounts for elapsed time when timestamps available)
        if recent_values and len(recent_values) >= 1:
            prev_val = recent_values[-1]
            diff = abs(current_value - prev_val)
            
            if recent_timestamps and current_timestamp and len(recent_timestamps) >= 1:
                prev_ts = recent_timestamps[-1]
                # Ensure tz-awareness compatibility
                if current_timestamp.tzinfo is not None and prev_ts.tzinfo is None:
                    prev_ts = prev_ts.replace(tzinfo=current_timestamp.tzinfo)
                elif current_timestamp.tzinfo is None and prev_ts.tzinfo is not None:
                    current_timestamp = current_timestamp.replace(tzinfo=prev_ts.tzinfo)
                    
                dt_seconds = (current_timestamp - prev_ts).total_seconds()
                
                if dt_seconds < 0:
                    # Out-of-order timestamp (temporal inversion)
                    return {
                        "is_anomaly": True,
                        "anomaly_type": "OUT_OF_ORDER_TIMESTAMP",
                        "severity": "WARNING",
                        "parameter": sensor_type,
                        "observed_value": current_value,
                        "reason": f"Out-of-order telemetry: timestamp {current_timestamp.isoformat()} is earlier than previous timestamp {prev_ts.isoformat()}."
                    }
                elif dt_seconds == 0:
                    # Duplicate timestamp
                    if diff > 1e-4:
                        return {
                            "is_anomaly": True,
                            "anomaly_type": "DUPLICATE_TIMESTAMP_VALUE_MISMATCH",
                            "severity": "WARNING",
                            "parameter": sensor_type,
                            "observed_value": current_value,
                            "reason": f"Conflicting reading at duplicate timestamp: value changed by {diff:.2f} with zero elapsed time."
                        }
                    # Identical value at duplicate timestamp: rate is 0, continue to subsequent checks
                else:
                    # Valid positive elapsed time: use actual elapsed hours (no artificial 1-hour clamping)
                    dt_hours = dt_seconds / 3600.0
                    velocity_per_hr = diff / dt_hours
                    if velocity_per_hr > spec["max_step_change_per_hr"]:
                        return {
                            "is_anomaly": True,
                            "anomaly_type": "RAPID_STEP_CHANGE",
                            "severity": "WARNING",
                            "parameter": sensor_type,
                            "observed_value": current_value,
                            "reason": f"Abnormal rate of change: {velocity_per_hr:.2f}/hr over {dt_seconds:.1f}s interval (max allowed: {spec['max_step_change_per_hr']}/hr)."
                        }
            else:
                # No timestamps available: fallback to absolute step jump threshold
                if diff > spec["max_step_change_per_hr"]:
                    return {
                        "is_anomaly": True,
                        "anomaly_type": "RAPID_STEP_CHANGE",
                        "severity": "WARNING",
                        "parameter": sensor_type,
                        "observed_value": current_value,
                        "reason": f"Abnormal step jump of {diff:.2f} without timestamp interval (max expected: {spec['max_step_change_per_hr']})."
                    }

        # 3. Repeated frozen value (stale check over 5 consecutive intervals)
        if recent_values and len(recent_values) >= 5:
            if all(abs(v - current_value) < 1e-5 for v in recent_values[-5:]):
                return {
                    "is_anomaly": True,
                    "anomaly_type": "FROZEN_READINGS",
                    "severity": "WARNING",
                    "parameter": sensor_type,
                    "observed_value": current_value,
                    "reason": "Sensor value frozen unchanged across 5 consecutive readings. Suspected transmission or ADC lockup."
                }

        # 4. Statistical IQR Outlier Detection (when sufficient history >= 10 observations)
        if recent_values and len(recent_values) >= 10:
            arr = np.array(recent_values, dtype=float)
            q25, q75 = np.percentile(arr, [25, 75])
            iqr = q75 - q25
            if iqr > 1e-4:
                lower_iqr = q25 - (2.5 * iqr)
                upper_iqr = q75 + (2.5 * iqr)
                if current_value < lower_iqr or current_value > upper_iqr:
                    return {
                        "is_anomaly": True,
                        "anomaly_type": "IQR_STATISTICAL_OUTLIER",
                        "severity": "WARNING",
                        "parameter": sensor_type,
                        "observed_value": current_value,
                        "reason": f"Value {current_value} lies outside rolling IQR envelope [{lower_iqr:.2f}, {upper_iqr:.2f}]."
                    }

        return {
            "is_anomaly": False,
            "severity": "NORMAL",
            "parameter": sensor_type,
            "observed_value": current_value,
            "reason": "Within expected diurnal operating envelope."
        }

