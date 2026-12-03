"""
AquaIntel — Phase 4B Scientific Ammonia Speciation & Water Quality Verification Suite
Independent reference cases from Emerson et al. (1975) & Bower & Bidwell (1978).
"""

import math
import pytest
from fastapi.testclient import TestClient

from app.main import app
from app.core.water_chemistry import (
    calculate_pka,
    calculate_nh3_fraction,
    calculate_unionized_nh3,
    calculate_ammonia_speciation,
    classify_ammonia_risk,
    TEMP_MIN_C,
    TEMP_MAX_C,
    PH_MIN,
    PH_MAX,
    AMMONIA_NORMAL_THRESHOLD,
    AMMONIA_CRITICAL_THRESHOLD,
)
from app.core.predictive_models import PondPredictiveEngine
from app.core.autonomous_engine import autonomous_engine

client = TestClient(app)


# ==============================================================================
# 1. SCIENTIFIC REFERENCE BENCHMARK TESTS (Emerson et al., 1975 Table 1)
# ==============================================================================

def test_emerson_1975_reference_table_at_20c():
    """
    Validates freshwater un-ionized ammonia fraction against Emerson et al. (1975) Table 1 at 20°C.
    Published benchmarks:
      pH 7.0: 0.00397 (0.40%)
      pH 8.0: 0.03830 (3.83%)
      pH 8.5: 0.11180 (11.18%)
      pH 9.0: 0.28400 (28.40%)
    """
    benchmarks_20c = [
        (7.0, 0.00397),
        (8.0, 0.03830),
        (8.5, 0.11180),
        (9.0, 0.28400),
    ]
    for ph, expected_frac in benchmarks_20c:
        calculated_frac = calculate_nh3_fraction(ph=ph, temp_c=20.0, salinity_ppt=0.0)
        assert abs(calculated_frac - expected_frac) < 0.001, (
            f"Emerson 20°C benchmark mismatch at pH {ph}: calculated {calculated_frac:.5f}, expected {expected_frac:.5f}"
        )


def test_emerson_1975_reference_table_at_25c():
    """
    Validates freshwater un-ionized ammonia fraction against Emerson et al. (1975) Table 1 at 25°C.
    Published benchmarks:
      pH 7.5: 0.0177
      pH 8.0: 0.0538
      pH 8.5: 0.1520
    """
    benchmarks_25c = [
        (7.5, 0.0177),
        (8.0, 0.0538),
        (8.5, 0.1520),
    ]
    for ph, expected_frac in benchmarks_25c:
        calculated_frac = calculate_nh3_fraction(ph=ph, temp_c=25.0, salinity_ppt=0.0)
        assert abs(calculated_frac - expected_frac) < 0.001, (
            f"Emerson 25°C benchmark mismatch at pH {ph}: calculated {calculated_frac:.5f}, expected {expected_frac:.5f}"
        )


def test_emerson_1975_reference_table_at_30c():
    """
    Validates freshwater un-ionized ammonia fraction against Emerson et al. (1975) Table 1 at 30°C.
    Published benchmarks:
      pH 7.5: 0.0248
      pH 8.0: 0.0746
      pH 8.5: 0.2030
    """
    benchmarks_30c = [
        (7.5, 0.0248),
        (8.0, 0.0746),
        (8.5, 0.2030),
    ]
    for ph, expected_frac in benchmarks_30c:
        calculated_frac = calculate_nh3_fraction(ph=ph, temp_c=30.0, salinity_ppt=0.0)
        assert abs(calculated_frac - expected_frac) < 0.0015, (
            f"Emerson 30°C benchmark mismatch at pH {ph}: calculated {calculated_frac:.5f}, expected {expected_frac:.5f}"
        )


# ==============================================================================
# 2. SALINITY EFFECT BENCHMARK TESTS (Bower & Bidwell, 1978 Table 1)
# ==============================================================================

def test_salinity_effect_bower_bidwell_1978():
    """
    Validates saline ammonia dissociation against Bower & Bidwell (1978) Table 1 at 25°C, pH 8.0.
    Published benchmarks:
      Salinity  0 ppt: 5.38% (0.0538)
      Salinity 20 ppt: 4.71% (0.0471)
      Salinity 30 ppt: 4.40% (0.0440)
      Salinity 35 ppt: 4.25% (0.0425)
    """
    salinity_cases = [
        (0.0, 0.0538),
        (20.0, 0.0471),
        (30.0, 0.0440),
        (35.0, 0.0425),
    ]
    for sal_ppt, expected_frac in salinity_cases:
        calculated_frac = calculate_nh3_fraction(ph=8.0, temp_c=25.0, salinity_ppt=sal_ppt)
        assert abs(calculated_frac - expected_frac) < 0.001, (
            f"Bower & Bidwell salinity mismatch at {sal_ppt} ppt: calculated {calculated_frac:.5f}, expected {expected_frac:.5f}"
        )


def test_salinity_monotonicity():
    """
    Verify that increasing salinity at constant temperature and pH increases pKa
    and decreases the toxic un-ionized ammonia fraction (due to ionic strength activity coefficients).
    """
    pka_0 = calculate_pka(temp_c=28.0, salinity_ppt=0.0)
    pka_15 = calculate_pka(temp_c=28.0, salinity_ppt=15.0)
    pka_30 = calculate_pka(temp_c=28.0, salinity_ppt=30.0)

    assert pka_0 < pka_15 < pka_30, "pKa must strictly increase with salinity"

    f_0 = calculate_nh3_fraction(ph=8.2, temp_c=28.0, salinity_ppt=0.0)
    f_15 = calculate_nh3_fraction(ph=8.2, temp_c=28.0, salinity_ppt=15.0)
    f_30 = calculate_nh3_fraction(ph=8.2, temp_c=28.0, salinity_ppt=30.0)

    assert f_0 > f_15 > f_30, "NH3 fraction must strictly decrease as salinity increases at fixed pH/temp"


# ==============================================================================
# 3. MONOTONICITY & LINEARITY CHECKS
# ==============================================================================

def test_ph_monotonicity():
    """
    Under otherwise identical conditions (T=28°C, S=20 ppt, TAN=1.0 mg/L),
    increasing pH must strictly increase un-ionized ammonia.
    """
    ph_series = [7.0, 7.5, 7.8, 8.0, 8.3, 8.6, 9.0]
    nh3_results = [
        calculate_unionized_nh3(tan_mg_l=1.0, ph=ph, temp_c=28.0, salinity_ppt=20.0)
        for ph in ph_series
    ]
    for i in range(len(nh3_results) - 1):
        assert nh3_results[i] < nh3_results[i + 1], (
            f"Monotonicity failed between pH {ph_series[i]} ({nh3_results[i]}) and {ph_series[i+1]} ({nh3_results[i+1]})"
        )


def test_temperature_monotonicity():
    """
    Under otherwise identical conditions (pH=8.2, S=20 ppt, TAN=1.0 mg/L),
    increasing temperature must strictly increase un-ionized ammonia.
    """
    temp_series = [22.0, 26.0, 28.0, 30.0, 34.0]
    nh3_results = [
        calculate_unionized_nh3(tan_mg_l=1.0, ph=8.2, temp_c=t, salinity_ppt=20.0)
        for t in temp_series
    ]
    for i in range(len(nh3_results) - 1):
        assert nh3_results[i] < nh3_results[i + 1], (
            f"Monotonicity failed between T={temp_series[i]} ({nh3_results[i]}) and T={temp_series[i+1]} ({nh3_results[i+1]})"
        )


def test_tan_linearity():
    """
    Verify that calculated NH3 scales linearly with TAN concentration.
    """
    f = calculate_nh3_fraction(ph=8.0, temp_c=28.0, salinity_ppt=20.0)
    for tan in [0.05, 0.10, 0.25, 0.50, 1.0, 2.5]:
        nh3 = calculate_unionized_nh3(tan_mg_l=tan, ph=8.0, temp_c=28.0, salinity_ppt=20.0)
        expected = round(tan * f, 4)
        assert abs(nh3 - expected) < 1e-4


# ==============================================================================
# 4. BOUNDARY CONDITIONS & ERROR HANDLING
# ==============================================================================

def test_zero_tan_returns_zero():
    """When TAN is 0.0, calculated un-ionized NH3 must be exactly 0.0."""
    assert calculate_unionized_nh3(tan_mg_l=0.0, ph=8.5, temp_c=30.0, salinity_ppt=20.0) == 0.0


def test_negative_tan_rejected():
    """Negative TAN is physically impossible and must return None."""
    assert calculate_unionized_nh3(tan_mg_l=-0.1, ph=8.0, temp_c=28.0, salinity_ppt=20.0) is None


def test_missing_inputs_return_none():
    """Missing essential inputs (None) must not become zero or defaults; return None."""
    assert calculate_unionized_nh3(tan_mg_l=None, ph=8.0, temp_c=28.0) is None
    assert calculate_unionized_nh3(tan_mg_l=0.5, ph=None, temp_c=28.0) is None
    assert calculate_unionized_nh3(tan_mg_l=0.5, ph=8.0, temp_c=None) is None


def test_nan_and_inf_handling():
    """NaN or Infinite floating-point values must return None safely."""
    assert calculate_unionized_nh3(tan_mg_l=float("nan"), ph=8.0, temp_c=28.0) is None
    assert calculate_unionized_nh3(tan_mg_l=1.0, ph=float("nan"), temp_c=28.0) is None
    assert calculate_unionized_nh3(tan_mg_l=1.0, ph=8.0, temp_c=float("nan")) is None
    assert calculate_unionized_nh3(tan_mg_l=float("inf"), ph=8.0, temp_c=28.0) is None
    assert calculate_unionized_nh3(tan_mg_l=1.0, ph=float("inf"), temp_c=28.0) is None


def test_physical_limits_enforced():
    """Out-of-bounds inputs outside valid liquid aquatic range must return None."""
    # Temperature below freezing or boiling
    assert calculate_unionized_nh3(tan_mg_l=1.0, ph=8.0, temp_c=-2.0) is None
    assert calculate_unionized_nh3(tan_mg_l=1.0, ph=8.0, temp_c=48.0) is None

    # pH outside extreme aquatic range [4.0, 11.0]
    assert calculate_unionized_nh3(tan_mg_l=1.0, ph=3.5, temp_c=28.0) is None
    assert calculate_unionized_nh3(tan_mg_l=1.0, ph=11.5, temp_c=28.0) is None

    # Salinity outside range [0.0, 50.0]
    assert calculate_unionized_nh3(tan_mg_l=1.0, ph=8.0, temp_c=28.0, salinity_ppt=-1.0) is None
    assert calculate_unionized_nh3(tan_mg_l=1.0, ph=8.0, temp_c=28.0, salinity_ppt=55.0) is None


# ==============================================================================
# 5. SPECIATION ANALYSIS & BIOLOGICAL RISK CLASSIFICATION
# ==============================================================================

def test_speciation_analysis_mass_balance():
    """
    Verify that speciation mass balance holds: NH3-N + NH4+-N == TAN.
    """
    spec = calculate_ammonia_speciation(tan_mg_l=1.5, ph=8.3, temp_c=29.0, salinity_ppt=18.0)
    assert spec["status"] == "VALID"
    assert spec["unit"] == "mg/L NH3-N"
    total_recovered = spec["unionized_nh3_mg_l"] + spec["ionized_nh4_mg_l"]
    assert abs(total_recovered - 1.5) < 0.001


def test_speciation_missing_inputs_metadata():
    """
    Verify that incomplete inputs return UNAVAILABLE status with clear error description.
    """
    spec = calculate_ammonia_speciation(tan_mg_l=None, ph=8.0, temp_c=None)
    assert spec["status"] == "UNAVAILABLE"
    assert spec["unionized_nh3_mg_l"] is None
    assert "TAN missing" in spec["validation_error"]
    assert "Temperature missing" in spec["validation_error"]
    assert spec["toxicity_classification"] == "UNKNOWN"


def test_biological_risk_classification():
    """
    Verify biological risk thresholds:
      <= 0.025 mg/L -> NORMAL
      0.025 - 0.050 mg/L -> WARNING
      > 0.050 mg/L -> CRITICAL
    """
    assert classify_ammonia_risk(0.015) == "NORMAL"
    assert classify_ammonia_risk(0.025) == "NORMAL"
    assert classify_ammonia_risk(0.035) == "WARNING"
    assert classify_ammonia_risk(0.050) == "WARNING"
    assert classify_ammonia_risk(0.065) == "CRITICAL"
    assert classify_ammonia_risk(None) == "UNKNOWN"


# ==============================================================================
# 6. BACKEND SUBSYSTEM DELEGATION CONSISTENCY
# ==============================================================================

def test_predictive_engine_delegation_identity():
    """PondPredictiveEngine.calculate_unionized_nh3 must match authoritative water_chemistry result."""
    for (tan, ph, temp, sal) in [
        (0.2, 8.0, 28.0, 20.0),
        (0.5, 8.4, 31.0, 15.0),
        (1.0, 7.8, 26.0, 25.0),
    ]:
        v1 = PondPredictiveEngine.calculate_unionized_nh3(tan, ph, temp, sal)
        v2 = calculate_unionized_nh3(tan, ph, temp, sal)
        assert v1 == v2


def test_autonomous_engine_delegation_identity():
    """autonomous_engine.calculate_unionized_ammonia must match authoritative water_chemistry result."""
    for (tan, temp, ph) in [
        (0.22, 32.0, 8.7),
        (0.15, 29.0, 8.2),
        (0.08, 27.0, 7.9),
    ]:
        v1 = autonomous_engine.calculate_unionized_ammonia(tan, temp, ph)
        v2 = calculate_unionized_nh3(tan, ph, temp, 0.0)
        assert v1 == v2


# ==============================================================================
# 7. END-TO-END API INTEGRATION TESTS
# ==============================================================================

def test_disease_risk_evaluate_api_computes_scientific_nh3():
    """
    POST /api/v1/ai/disease-risk/evaluate must calculate authoritative NH3
    instead of the crude TAN * 0.1 approximation.
    """
    # At pH 7.8, 28°C, S=20, TAN=0.25:
    # Crude formula: 0.25 * 0.1 = 0.0250 mg/L
    # Scientific formula: 0.0093 mg/L (approx 62% reduction!)
    payload = {
        "culture_day": 50,
        "temperature_c": 28.0,
        "do_mg_l": 5.5,
        "ph": 7.8,
        "salinity_ppt": 20.0,
        "tan_mg_l": 0.25,
        "mortality_count_24h": 0.0,
        "feeding_response": "NORMAL"
    }
    res = client.post("/api/v1/ai/disease-risk/evaluate", json=payload)
    assert res.status_code == 200
    data = res.json()

    crude_nh3 = 0.25 * 0.1
    expected_nh3 = calculate_unionized_nh3(tan_mg_l=0.25, ph=7.8, temp_c=28.0, salinity_ppt=20.0)
    assert expected_nh3 is not None
    assert expected_nh3 != crude_nh3, f"Must not equal crude TAN * 0.1 ({crude_nh3})"
    assert abs(expected_nh3 - 0.0093) < 0.0005

    # Verify input_summary and top-level response fields
    assert data["input_summary"]["unionized_nh3_mg_l"] == expected_nh3
    assert data["unionized_nh3_mg_l"] == expected_nh3
    assert data["input_summary"]["ammonia_speciation"]["status"] == "VALID"
    assert data["input_summary"]["ammonia_speciation"]["unit"] == "mg/L NH3-N"


def test_disease_risk_evaluate_api_missing_inputs_no_fabricated_zero():
    """
    POST /api/v1/ai/disease-risk/evaluate without TAN or water quality
    must return UNAVAILABLE speciation metadata and not fabricate a safe zero.
    """
    payload = {
        "culture_day": 40,
        "mortality_count_24h": 1.0,
        "feeding_response": "REDUCED"
    }
    res = client.post("/api/v1/ai/disease-risk/evaluate", json=payload)
    assert res.status_code == 200
    data = res.json()

    # In input_summary, unionized_nh3_mg_l must be None when inputs are missing
    assert data["input_summary"]["unionized_nh3_mg_l"] is None
    assert data["unionized_nh3_mg_l"] is None
    assert data["input_summary"]["ammonia_speciation"]["status"] == "UNAVAILABLE"
    # Ensure notice is appended to contributing_stressors
    assert any("Un-ionized toxic ammonia" in s for s in data["contributing_stressors"])


def test_pond_overview_api_reports_authoritative_nh3():
    """
    GET /api/v1/ponds/1 must report estimated_nh3 in live_metrics with authoritative calculation and units.
    """
    res = client.get("/api/v1/ponds/1")
    assert res.status_code == 200
    data = res.json()
    assert "live_metrics" in data
    assert "estimated_nh3" in data["live_metrics"]
    nh3_info = data["live_metrics"]["estimated_nh3"]
    assert nh3_info["calculated"] is True
    assert nh3_info["unit"] == "mg/L NH3-N"
    assert nh3_info["status"] in ["NORMAL", "WARNING", "CRITICAL", "UNAVAILABLE"]
    assert isinstance(nh3_info["value"], float)
