"""
AquaIntel — Phase 4D.2 Scientific & Statistical Model Validation Test Suite
Tests:
1. Domain A: Benson & Krause DO saturation, Emerson ammonia speciation, and horizon damping
2. Domain B: Disease class taxonomy, synthetic evaluation metrics, and fail-closed missing data
3. Domain C: Curvilinear feeding tables, hypoxia safety lockout, and multi-stressor curtailments
4. Domain D: Von Bertalanffy growth trajectory, exponential mortality, and FCR mathematical boundaries
5. Cross-domain prediction provenance, actuator safety preservation, and validation classification statuses
"""

import pytest
import math
from datetime import datetime, timezone, timedelta

from backend.app.core.predictive_models import PondPredictiveEngine
from backend.app.core.water_chemistry import calculate_unionized_nh3, calculate_ammonia_speciation
from ai.domains.water_quality import WaterQualityIntelligenceService
from ai.domains.disease import DiseaseIntelligenceService
from ai.domains.feeding import SmartFeedingIntelligenceService
from ai.domains.growth import GrowthBiomassAnalyticsService
from ai.registry.model_registry import ModelRegistry, ModelLifecycleStatus


# ==============================================================================
# 1. DOMAIN A: SCIENTIFIC EQUATIONS & CALIBRATION AUDIT
# ==============================================================================

def test_benson_krause_do_saturation_equation():
    """
    Verify Benson & Krause (1984) formulation against independently calculated reference values.
    Reference:
    - 25°C freshwater (0 ppt): Saturation ~ 8.26 mg/L
    - 30°C brackish (20 ppt): Saturation ~ 6.78 mg/L
    """
    sat_fresh = PondPredictiveEngine.calculate_do_saturation(temp_c=25.0, salinity_ppt=0.0)
    assert 8.1 <= sat_fresh <= 8.4

    sat_brackish = PondPredictiveEngine.calculate_do_saturation(temp_c=30.0, salinity_ppt=20.0)
    assert 6.6 <= sat_brackish <= 6.9


def test_emerson_ammonia_speciation_equation():
    """
    Verify Emerson et al. (1975) & Bower & Bidwell (1978) unionized ammonia fraction.
    At 30°C, pH 8.2, 20 ppt, TAN 1.0 mg/L:
    Calculates pKa ~ 9.12, un-ionized fraction ~ 10.7%, yielding ~ 0.107 mg/L toxic NH3.
    """
    spec = calculate_ammonia_speciation(tan_mg_l=1.0, ph=8.2, temp_c=30.0, salinity_ppt=20.0)
    assert spec["status"] == "VALID"
    nh3 = spec["unionized_nh3_mg_l"]
    assert 0.09 <= nh3 <= 0.12
    assert spec["fraction_nh3"] > 0


def test_water_quality_uncertainty_is_explicitly_uncalibrated():
    """Verify that water quality forecasting exposes its uncertainty intervals as uncalibrated estimates."""
    readings = {"temperature": 29.0, "do": 6.2, "salinity": 20.0, "ph": 8.0, "ammonia": 0.04}
    res = WaterQualityIntelligenceService.generate_traceable_forecast(
        pond_id=1,
        pond_name="Pond 01",
        current_readings=readings
    )

    unc = res["confidence_or_uncertainty"]
    assert unc["statistically_calibrated"] is False
    assert unc["calibration_status"] == "UNCALIBRATED_EXPERIMENTAL_ESTIMATE"
    assert "Uncalibrated" in unc["method"]


def test_water_quality_horizons_numerical_stability():
    """Verify all 6 horizons (3h, 6h, 12h, 24h, 72h, 168h) produce bounded, non-NaN values."""
    readings = {"temperature": 31.0, "do": 5.5, "salinity": 22.0, "ph": 8.1, "ammonia": 0.05}
    res = WaterQualityIntelligenceService.generate_traceable_forecast(
        pond_id=1,
        pond_name="Pond 01",
        current_readings=readings
    )

    horizons = res["horizons"]
    assert len(horizons) == 6
    for h_key in ["3h", "6h", "12h", "24h", "72h", "168h"]:
        h_pred = horizons[h_key]["predictions"]
        for param in ["water_temperature", "dissolved_oxygen", "salinity", "ph", "unionized_nh3"]:
            val = h_pred[param]["value"]
            assert val is not None
            assert not math.isnan(val)
            assert not math.isinf(val)


# ==============================================================================
# 2. DOMAIN B: STATISTICAL EVALUATION & PATHOGEN TAXONOMY
# ==============================================================================

def test_disease_seven_pathogens_explicitly_screened():
    """Verify that the 7 target classes are explicitly documented and returned in inference."""
    res = DiseaseIntelligenceService.evaluate_disease_risk(
        culture_day=45,
        temperature_c=28.5,
        do_mg_l=5.5,
        ph=7.9,
        tan_mg_l=0.04
    )

    classes = res["target_classes"]
    assert len(classes) == 7
    expected = {"AHPND_EMS", "BLACK_GILL", "EHP", "HEALTHY", "MIXED_OR_UNRESOLVED", "VIBRIOSIS", "WSSV"}
    assert set(classes) == expected


def test_disease_risk_missing_data_fail_closed():
    """Verify that omitting DO and temperature causes fail-closed UNKNOWN risk, not HEALTHY."""
    res = DiseaseIntelligenceService.evaluate_disease_risk(
        culture_day=45,
        temperature_c=None,
        do_mg_l=None,
        ph=8.0,
        tan_mg_l=0.04
    )

    assert res["data_quality_status"] == "INSUFFICIENT_DATA_HOLD"
    assert res["prediction_value"]["risk_category"] == "UNKNOWN"
    assert res["prediction_value"]["is_assessed"] is False
    assert res["prediction_value"]["top_predicted_condition"] == "INSUFFICIENT_TELEMETRY"
    assert "PCR" in res["clinical_or_operational_disclaimer"]


# ==============================================================================
# 3. DOMAIN C: SMART FEEDING EQUATIONS & SAFETY LOCKOUT
# ==============================================================================

def test_feeding_curvilinear_doc_decay():
    """Verify base feeding percentage declines hyperbolically with shrimp age (DOC)."""
    rate_10 = SmartFeedingIntelligenceService.calculate_recommendation(1000.0, doc=10, temp_c=29.0, do_mg_l=6.0)["base_feed_kg"]
    rate_40 = SmartFeedingIntelligenceService.calculate_recommendation(1000.0, doc=40, temp_c=29.0, do_mg_l=6.0)["base_feed_kg"]
    rate_70 = SmartFeedingIntelligenceService.calculate_recommendation(1000.0, doc=70, temp_c=29.0, do_mg_l=6.0)["base_feed_kg"]
    rate_100 = SmartFeedingIntelligenceService.calculate_recommendation(1000.0, doc=100, temp_c=29.0, do_mg_l=6.0)["base_feed_kg"]

    # 8.0% > 4.8% > 3.0% > 2.0%
    assert rate_10 > rate_40 > rate_70 > rate_100
    assert rate_10 == 80.0   # 1000 * 8%
    assert rate_100 == 20.0  # 1000 * 2%


def test_feeding_hypoxia_safety_lockout():
    """Verify DO < 3.2 mg/L enforces 100% feed stop (CRITICAL_STOP)."""
    res = SmartFeedingIntelligenceService.calculate_recommendation(
        biomass_kg=1250.0,
        doc=45,
        temp_c=29.0,
        do_mg_l=3.19  # Below critical 3.2 mg/L threshold
    )

    assert res["is_critical_cutoff"] is True
    assert res["reduction_percentage"] == 100.0
    assert res["recommended_feed_kg"] == 0.0
    assert res["status"] == "CRITICAL_STOP"


def test_feeding_multi_stressor_additive_penalties():
    """Verify additive penalties for temperature and ammonia stress."""
    res = SmartFeedingIntelligenceService.calculate_recommendation(
        biomass_kg=1000.0,
        doc=45,
        temp_c=34.0,       # High temp (+35%)
        do_mg_l=4.2,       # Sub-optimal DO (+25%)
        ammonia_mg_l=0.10  # Warning TAN (+20%)
    )

    # 35% + 25% + 20% = 80% reduction
    assert res["reduction_percentage"] == 80.0
    base_feed = res["base_feed_kg"]
    assert res["recommended_feed_kg"] == round(base_feed * 0.20, 2)


# ==============================================================================
# 4. DOMAIN D: GROWTH KINETICS & FCR MATHEMATICAL BOUNDARIES
# ==============================================================================

def test_von_bertalanffy_species_calibration():
    """Verify Von Bertalanffy parameters accurately trace Litopenaeus vannamei culture trajectory."""
    abw_15 = GrowthBiomassAnalyticsService.estimate_theoretical_abw(doc=15)
    abw_45 = GrowthBiomassAnalyticsService.estimate_theoretical_abw(doc=45)
    abw_75 = GrowthBiomassAnalyticsService.estimate_theoretical_abw(doc=75)
    abw_90 = GrowthBiomassAnalyticsService.estimate_theoretical_abw(doc=90)

    assert 0.9 <= abw_15 <= 1.4    # ~ 1.1g
    assert 9.5 <= abw_45 <= 12.0   # ~ 10.7g
    assert 20.0 <= abw_75 <= 25.0  # ~ 22.8g
    assert 25.5 <= abw_90 <= 30.0  # ~ 27.8g


def test_fcr_mathematical_boundary_guards():
    """Verify FCR division by zero or negative biomass gain returns None without crashing."""
    # Negative gain: current biomass <= stocked biomass
    fcr_neg = GrowthBiomassAnalyticsService.calculate_fcr(
        cumulative_feed_kg=100.0,
        current_biomass_kg=2.0,
        initial_stocked_biomass_kg=2.5
    )
    assert fcr_neg is None

    # Zero gain:
    fcr_zero = GrowthBiomassAnalyticsService.calculate_fcr(
        cumulative_feed_kg=100.0,
        current_biomass_kg=2.5,
        initial_stocked_biomass_kg=2.5
    )
    assert fcr_zero is None

    # Valid gain: 1250 kg feed / 1000 kg gain = 1.25 FCR
    fcr_valid = GrowthBiomassAnalyticsService.calculate_fcr(
        cumulative_feed_kg=1250.0,
        current_biomass_kg=1002.5,
        initial_stocked_biomass_kg=2.5
    )
    assert fcr_valid == 1.25


def test_harvest_projection_reaches_target():
    """Verify harvest projections estimate positive days when target > current, and 0 days when reached."""
    # Current ABW = 15g, target = 25g
    proj = GrowthBiomassAnalyticsService.project_harvest(
        current_doc=60,
        current_abw_g=15.0,
        current_biomass_kg=2000.0,
        target_abw_g=25.0
    )
    assert proj["target_reached"] is False
    assert proj["days_to_target"] > 0
    assert proj["projected_harvest_doc"] > 60
    assert proj["projected_harvest_biomass_kg"] > 2000.0
    assert proj["additional_feed_required_kg"] > 0.0

    # Target already reached:
    proj_done = GrowthBiomassAnalyticsService.project_harvest(
        current_doc=95,
        current_abw_g=28.0,
        current_biomass_kg=3500.0,
        target_abw_g=25.0
    )
    assert proj_done["target_reached"] is True
    assert proj_done["days_to_target"] == 0
    assert proj_done["additional_feed_required_kg"] == 0.0


# ==============================================================================
# 5. CROSS-DOMAIN INTEGRITY & VALIDATION CLASSIFICATION
# ==============================================================================

def test_model_registry_formal_validation_statuses():
    """Verify that registered models expose Section 10 validation classifications."""
    models = ModelRegistry.list_models()
    for m in models:
        assert "validation_statuses" in m
        statuses = m["validation_statuses"]
        assert isinstance(statuses, list)
        assert len(statuses) >= 1
        # In strict read-only audit: no model may be PRODUCTION_APPROVED or FARM_CALIBRATED yet
        assert "PRODUCTION_APPROVED" not in statuses
        assert "FARM_CALIBRATED" not in statuses


def test_ai_predictions_strictly_prohibit_direct_actuation():
    """Verify actuator_control_authorized is False across all 4 domain intelligence services."""
    res_wq = WaterQualityIntelligenceService.generate_traceable_forecast(
        pond_id=1, pond_name="Pond 01",
        current_readings={"temperature": 29.0, "do": 6.0}
    )
    assert res_wq["actuator_control_authorized"] is False

    res_dis = DiseaseIntelligenceService.evaluate_disease_risk(
        culture_day=45, temperature_c=29.0, do_mg_l=6.0, ph=8.0, tan_mg_l=0.03
    )
    assert res_dis["actuator_control_authorized"] is False

    res_feed = SmartFeedingIntelligenceService.calculate_recommendation(
        biomass_kg=1000.0, doc=45, temp_c=29.0, do_mg_l=6.0
    )
    assert res_feed["actuator_control_authorized"] is False

    res_growth = GrowthBiomassAnalyticsService.analyze_growth_and_biomass(doc=45)
    assert res_growth["actuator_control_authorized"] is False
