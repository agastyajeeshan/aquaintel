"""
AquaIntel — Phase 4D.1 AI/ML & Analytics Pipeline Foundation Test Suite
Validates:
1. Model Registry and Lifecycle State Machine transitions
2. Dataset Registry, checksums, and metadata schemas
3. Timestamp-normalized Feature Extraction and gap detection
4. Water Quality Multi-Horizon Forecasting and uncertainty intervals
5. Disease Risk Screening and missing-telemetry fail-closed protection
6. Smart Feeding Bio-Energetic Recommendations and hypoxia safety stops
7. Growth, SGR, FCR, and Harvest Projections with data provenance
8. REST API endpoints, backward compatibility, and actuator safety invariants
"""

import pytest
from datetime import datetime, timezone, timedelta
from fastapi.testclient import TestClient

from app.main import app
from ai.registry.model_registry import (
    ModelRegistry,
    ModelMetadata,
    ModelLifecycleStatus,
    ModelDeploymentStatus,
)
from ai.registry.dataset_registry import DatasetRegistry, DatasetMetadata
from ai.features.feature_extractor import TelemetryFeatureExtractor
from ai.domains.water_quality import WaterQualityIntelligenceService
from ai.domains.disease import DiseaseIntelligenceService
from ai.domains.feeding import SmartFeedingIntelligenceService
from ai.domains.growth import GrowthBiomassAnalyticsService

client = TestClient(app)


# ==============================================================================
# 1. MODEL REGISTRY & LIFECYCLE TESTS
# ==============================================================================

def test_model_registry_defaults_and_listing():
    """Verify pre-seeded models across all 5 domains are present in registry."""
    models = ModelRegistry.list_models()
    assert len(models) >= 5

    domains = {m["domain"] for m in models}
    assert "DISEASE_RISK" in domains
    assert "WATER_QUALITY" in domains
    assert "SMART_FEEDING" in domains
    assert "GROWTH_BIOMASS" in domains
    assert "ANOMALY_DETECTION" in domains

    # Retrieve specific model
    rf_model = ModelRegistry.get_model("AQUAINTEL-RF-DISEASE-V1.0-SYNTHETIC")
    assert rf_model is not None
    assert rf_model.is_synthetic is True
    assert rf_model.lifecycle_status == ModelLifecycleStatus.APPROVED
    assert rf_model.deployment_status == ModelDeploymentStatus.ACTIVE_ADVISORY
    assert "PCR" in rf_model.clinical_or_safety_disclaimer


def test_model_registry_lifecycle_transitions():
    """Verify lifecycle state machine transitions, governance rules, and audit logging."""
    test_model = ModelMetadata(
        model_id="TEST-MODEL-LIFECYCLE-V1",
        model_name="Experimental Test Model",
        domain="WATER_QUALITY",
        version="0.1.0",
        algorithm="LinearTest",
        training_dataset_version="TEST-DS-V1",
        feature_schema_version="1.0.0",
        lifecycle_status=ModelLifecycleStatus.DEVELOPMENT,
    )
    ModelRegistry.register_model(test_model)

    # 1. DEVELOPMENT -> TRAINED (Valid)
    m = ModelRegistry.update_lifecycle_status(
        model_id="TEST-MODEL-LIFECYCLE-V1",
        new_status=ModelLifecycleStatus.TRAINED,
        changed_by="test_engineer",
        reason="Training run completed on synthetic fixture."
    )
    assert m.lifecycle_status == ModelLifecycleStatus.TRAINED
    assert len(m.audit_history) == 1

    # 2. TRAINED -> DEPLOYED (Invalid: Cannot bypass EVALUATED and APPROVED)
    with pytest.raises(ValueError):
        ModelRegistry.update_lifecycle_status(
            model_id="TEST-MODEL-LIFECYCLE-V1",
            new_status=ModelLifecycleStatus.DEPLOYED,
            changed_by="bad_actor",
            reason="Attempting to deploy without evaluation or approval."
        )

    # 3. TRAINED -> EVALUATED (Valid)
    m = ModelRegistry.update_lifecycle_status(
        model_id="TEST-MODEL-LIFECYCLE-V1",
        new_status=ModelLifecycleStatus.EVALUATED,
        changed_by="qa_engineer",
        reason="Calculated MAE and RMSE metrics on held-out split."
    )
    assert m.lifecycle_status == ModelLifecycleStatus.EVALUATED

    # 4. EVALUATED -> APPROVED (Valid)
    m = ModelRegistry.update_lifecycle_status(
        model_id="TEST-MODEL-LIFECYCLE-V1",
        new_status=ModelLifecycleStatus.APPROVED,
        changed_by="farm_director",
        reason="Agritech validation approved.",
        approved_by="Dr. K. Srinivas"
    )
    assert m.lifecycle_status == ModelLifecycleStatus.APPROVED
    assert m.approved_by == "Dr. K. Srinivas"

    # 5. APPROVED -> DEPLOYED (Valid)
    m = ModelRegistry.update_lifecycle_status(
        model_id="TEST-MODEL-LIFECYCLE-V1",
        new_status=ModelLifecycleStatus.DEPLOYED,
        changed_by="ops_lead",
        reason="Promoted to active advisory."
    )
    assert m.lifecycle_status == ModelLifecycleStatus.DEPLOYED
    assert m.deployment_status == ModelDeploymentStatus.ACTIVE_ADVISORY


# ==============================================================================
# 2. DATASET REGISTRY TESTS
# ==============================================================================

def test_dataset_registry_listing_and_metadata():
    """Verify dataset registry tracks provenance, units, missingness, and checksums."""
    datasets = DatasetRegistry.list_datasets()
    assert len(datasets) >= 3

    synth_ds = DatasetRegistry.get_dataset("AQUAINTEL-DS-SYNTH-DISEASE-V1")
    assert synth_ds is not None
    assert synth_ds.is_synthetic is True
    assert synth_ds.total_samples == 1200
    assert synth_ds.target_species == "Litopenaeus vannamei"
    assert "temperature_c" in synth_ds.parameter_units
    assert "do_mg_l" in synth_ds.missing_value_stats
    assert synth_ds.sha256_checksum not in ["FILE_NOT_FOUND", "N/A"]
    assert len(synth_ds.compatibility_constraints) >= 2


# ==============================================================================
# 3. FEATURE EXTRACTOR TESTS (TIME NORMALIZATION & GAP DETECTION)
# ==============================================================================

def test_feature_extractor_time_delta_normalization():
    """Verify feature extractor uses actual elapsed hours for rate of change."""
    t0 = datetime(2026, 11, 29, 10, 0, 0, tzinfo=timezone.utc)
    t1 = t0 + timedelta(hours=2) # 2 hours later
    t2 = t1 + timedelta(hours=2) # 4 hours total

    # DO dropped from 7.0 to 5.0 over 2 hours -> drop velocity = 1.0 mg/L/hr
    readings = [
        {"timestamp": t0.isoformat(), "do": 7.5, "temperature": 28.0, "ph": 8.0, "ammonia": 0.02},
        {"timestamp": t1.isoformat(), "do": 7.0, "temperature": 28.5, "ph": 8.1, "ammonia": 0.03},
        {"timestamp": t2.isoformat(), "do": 5.0, "temperature": 29.0, "ph": 8.2, "ammonia": 0.04},
    ]

    features = TelemetryFeatureExtractor.extract_features(readings)
    assert features["sample_count"] == 3
    assert features["time_span_hours"] == 4.0
    # Drop velocity: (7.0 - 5.0) / 2 hours = 1.0 mg/L/hr
    assert features["do_drop_velocity_per_hr"] == 1.0
    assert features["data_quality_status"] == "SUFFICIENT_DATA"


def test_feature_extractor_zero_elapsed_time_safety():
    """Verify feature extractor handles duplicate timestamps without division by zero."""
    t0 = datetime(2026, 11, 29, 12, 0, 0, tzinfo=timezone.utc)
    readings = [
        {"timestamp": t0.isoformat(), "do": 6.5, "temperature": 29.0, "ph": 8.0, "ammonia": 0.02},
        {"timestamp": t0.isoformat(), "do": 6.0, "temperature": 29.0, "ph": 8.0, "ammonia": 0.02},
    ]

    features = TelemetryFeatureExtractor.extract_features(readings)
    assert features["sample_count"] == 2
    assert features["do_drop_velocity_per_hr"] == 0.0
    assert not (features["mean_do"] != features["mean_do"]) # Not NaN


def test_feature_extractor_insufficient_history_flag():
    """Verify feature extractor flags insufficient history when len < 2."""
    features = TelemetryFeatureExtractor.extract_features([{"do": 6.2}])
    assert features["data_quality_status"] == "INSUFFICIENT_HISTORY"
    assert features["sample_count"] == 1


# ==============================================================================
# 4. WATER QUALITY INTELLIGENCE TESTS
# ==============================================================================

def test_water_quality_forecast_provenance_and_uncertainty():
    """Verify multi-horizon water quality forecasting returns 90% uncertainty bounds and provenance."""
    readings = {
        "temperature": 29.2,
        "do": 6.1,
        "salinity": 20.0,
        "ph": 8.0,
        "ammonia": 0.04,
        "turbidity": 35.0,
        "water_level": 1.25,
    }

    res = WaterQualityIntelligenceService.generate_traceable_forecast(
        pond_id=1,
        pond_name="Pond 01",
        current_readings=readings,
        biomass_kg=1250.0,
        doc=45
    )

    assert res["domain"] == "WATER_QUALITY"
    assert res["model_id"] == "AQUAINTEL-PHYS-WQ-V2.0"
    assert res["model_version"] == "2.0.0"
    assert res["actuator_control_authorized"] is False  # AI never directly actuates
    assert "horizons" in res
    assert "3h" in res["horizons"]
    assert "24h" in res["horizons"]
    assert "168h" in res["horizons"]

    # Verify 90% confidence uncertainty intervals exist
    h24 = res["horizons"]["24h"]["predictions"]
    assert "lower_90" in h24["dissolved_oxygen"]
    assert "upper_90" in h24["dissolved_oxygen"]
    assert h24["dissolved_oxygen"]["lower_90"] <= h24["dissolved_oxygen"]["value"] <= h24["dissolved_oxygen"]["upper_90"]


def test_water_quality_sensor_freshness_warning():
    """Verify stale sensor readings trigger freshness warnings and data quality flags."""
    readings = {"temperature": 29.0, "do": 6.0}
    stale_ts = datetime.now(timezone.utc) - timedelta(minutes=45)

    res = WaterQualityIntelligenceService.generate_traceable_forecast(
        pond_id=2,
        pond_name="Pond 02",
        current_readings=readings,
        reading_timestamp=stale_ts
    )

    assert res["data_quality_status"] == "STALE_DATA_WARNING"
    assert any("30m limit" in f or "minutes old" in f for f in res["contributing_factors"])


# ==============================================================================
# 5. DISEASE RISK INTELLIGENCE TESTS (FAIL-CLOSED ON MISSING SENSORS)
# ==============================================================================

def test_disease_risk_missing_telemetry_fails_closed():
    """Verify that missing critical telemetry parameters halts inference rather than diagnosing healthy."""
    # Omit DO and Temperature
    res = DiseaseIntelligenceService.evaluate_disease_risk(
        culture_day=45,
        temperature_c=None,
        do_mg_l=None,
        ph=8.0,
        tan_mg_l=0.04
    )

    assert res["data_quality_status"] == "INSUFFICIENT_DATA_HOLD"
    assert res["prediction_value"]["top_predicted_condition"] == "INSUFFICIENT_TELEMETRY"
    assert res["prediction_value"]["risk_category"] == "UNKNOWN"
    assert res["prediction_value"]["is_assessed"] is False
    assert res["safety_interlock_status"] == "BLOCKED_BY_INSUFFICIENT_DATA"
    assert "PCR" in res["clinical_or_operational_disclaimer"]


def test_disease_risk_evaluates_with_full_telemetry():
    """Verify disease risk evaluation with complete telemetry generates probability distribution."""
    res = DiseaseIntelligenceService.evaluate_disease_risk(
        culture_day=50,
        temperature_c=25.0,  # Cold stress
        do_mg_l=3.2,        # Hypoxic stress
        ph=7.8,
        salinity_ppt=20.0,
        tan_mg_l=0.08,
        mortality_count_24h=25,
        feeding_response="REDUCED"
    )

    assert res["data_quality_status"] == "SUFFICIENT_DATA"
    assert res["prediction_value"]["risk_category"] in ["HIGH", "CRITICAL"]
    assert "pathogen_probability_distribution" in res["prediction_value"]
    assert len(res["target_classes"]) == 7
    assert res["actuator_control_authorized"] is False


# ==============================================================================
# 6. SMART FEEDING INTELLIGENCE TESTS (HYPOXIA CUTOFF & SAFETY)
# ==============================================================================

def test_smart_feeding_critical_hypoxia_cutoff():
    """Verify feeding is 100% suspended when DO < 3.2 mg/L."""
    res = SmartFeedingIntelligenceService.calculate_recommendation(
        biomass_kg=1250.0,
        doc=45,
        temp_c=29.0,
        do_mg_l=2.8,  # Critical hypoxia (< 3.2 mg/L)
        ammonia_mg_l=0.03
    )

    assert res["is_critical_cutoff"] is True
    assert res["reduction_percentage"] == 100.0
    assert res["recommended_feed_kg"] == 0.0
    assert res["status"] == "CRITICAL_STOP"
    assert any("CRITICAL SAFETY STOP" in r for r in res["reasons"])
    assert res["actuator_control_authorized"] is False


def test_smart_feeding_multi_parameter_reductions():
    """Verify feeding reductions for sub-optimal DO, high temperature, ammonia, and uneaten feed."""
    res = SmartFeedingIntelligenceService.calculate_recommendation(
        biomass_kg=1000.0,
        doc=30,
        temp_c=34.0,           # High temp: +35%
        do_mg_l=3.8,           # Sub-optimal DO: +60%
        ammonia_mg_l=0.18,     # High TAN: +50%
        uneaten_feed_detected=True # Uneaten: +30%
    )

    assert res["is_critical_cutoff"] is False
    assert res["reduction_percentage"] == 100.0  # Capped at 100%
    assert res["recommended_feed_kg"] == 0.0
    assert len(res["reasons"]) >= 4


def test_smart_feeding_nominal_optimal_conditions():
    """Verify normal feeding dispensing in optimal environmental parameters."""
    res = SmartFeedingIntelligenceService.calculate_recommendation(
        biomass_kg=1000.0,
        doc=45,
        temp_c=29.5,
        do_mg_l=6.2,
        ammonia_mg_l=0.02,
        uneaten_feed_detected=False,
        feeding_response_score=9.5
    )

    assert res["is_critical_cutoff"] is False
    assert res["reduction_percentage"] == 0.0
    assert res["recommended_feed_kg"] == res["base_feed_kg"]
    assert res["recommended_feed_kg"] > 0.0
    assert res["batch_feed_kg"] == round(res["recommended_feed_kg"] / 4.0, 2)


# ==============================================================================
# 7. GROWTH & BIOMASS ANALYTICS TESTS
# ==============================================================================

def test_growth_analytics_von_bertalanffy_trajectory():
    """Verify theoretical ABW trajectory for Litopenaeus vannamei increases with DOC."""
    abw_doc15 = GrowthBiomassAnalyticsService.estimate_theoretical_abw(15)
    abw_doc45 = GrowthBiomassAnalyticsService.estimate_theoretical_abw(45)
    abw_doc75 = GrowthBiomassAnalyticsService.estimate_theoretical_abw(75)

    assert 1.0 <= abw_doc15 <= 3.0
    assert 8.0 <= abw_doc45 <= 14.0
    assert 18.0 <= abw_doc75 <= 26.0
    assert abw_doc15 < abw_doc45 < abw_doc75


def test_growth_analytics_unified_analysis_and_provenance():
    """Verify growth analytics differentiates measured vs model-estimated values."""
    # Case A: Model-estimated ABW (no physical sampling entered)
    res_est = GrowthBiomassAnalyticsService.analyze_growth_and_biomass(
        doc=45,
        stocked_pl=450000,
        observed_abw_g=None,
        cumulative_feed_kg=5400.0
    )
    assert res_est["abw_provenance"] == "MODEL_ESTIMATED"
    assert res_est["survival_provenance"] == "MODEL_ESTIMATED"
    assert res_est["fcr"] is not None
    assert 1.0 <= res_est["fcr"] <= 2.0
    assert "harvest_projection" in res_est
    assert res_est["harvest_projection"]["days_to_target"] > 0

    # Case B: Field-measured cast-net sampling provided
    res_meas = GrowthBiomassAnalyticsService.analyze_growth_and_biomass(
        doc=45,
        stocked_pl=450000,
        observed_abw_g=12.5,
        observed_survival_pct=84.0,
        cumulative_feed_kg=1350.0
    )
    assert res_meas["abw_provenance"] == "MEASURED_CAST_NET"
    assert res_meas["survival_provenance"] == "USER_ENTERED"
    assert res_meas["abw_g"] == 12.5
    assert res_meas["survival_rate_pct"] == 84.0


# ==============================================================================
# 8. REST API INTEGRATION TESTS
# ==============================================================================

def test_api_list_model_registry():
    """Verify GET /api/v1/ai/models/registry."""
    res = client.get("/api/v1/ai/models/registry")
    assert res.status_code == 200
    data = res.json()
    assert data["status"] == "SUCCESS"
    assert data["total_models"] >= 5


def test_api_get_specific_model():
    """Verify GET /api/v1/ai/models/registry/{model_id}."""
    res = client.get("/api/v1/ai/models/registry/AQUAINTEL-PHYS-WQ-V2.0")
    assert res.status_code == 200
    data = res.json()
    assert data["model"]["domain"] == "WATER_QUALITY"
    assert data["model"]["version"] == "2.0.0"


def test_api_list_dataset_registry():
    """Verify GET /api/v1/ai/datasets/registry."""
    res = client.get("/api/v1/ai/datasets/registry")
    assert res.status_code == 200
    data = res.json()
    assert data["status"] == "SUCCESS"
    assert data["total_datasets"] >= 3


def test_api_water_quality_forecast_endpoint():
    """Verify POST /api/v1/ai/water-quality/forecast."""
    from app.core.security import create_access_token
    token = create_access_token(data={"sub": "admin"})
    headers = {"Authorization": f"Bearer {token}"}
    payload = {
        "pond_id": 1,
        "pond_name": "Pond 01",
        "current_readings": {
            "temperature": 29.5,
            "do": 6.2,
            "salinity": 20.0,
            "ph": 8.0,
            "ammonia": 0.04
        },
        "biomass_kg": 1250.0,
        "doc": 45
    }
    res = client.post("/api/v1/ai/water-quality/forecast", json=payload, headers=headers)
    assert res.status_code == 200
    data = res.json()
    assert data["domain"] == "WATER_QUALITY"
    assert data["actuator_control_authorized"] is False
    assert "horizons" in data


def test_api_feeding_recommendation_endpoint():
    """Verify POST /api/v1/ai/feeding/recommend."""
    payload = {
        "biomass_kg": 1000.0,
        "doc": 45,
        "temp_c": 29.0,
        "do_mg_l": 6.0,
        "ammonia_mg_l": 0.03
    }
    res = client.post("/api/v1/ai/feeding/recommend", json=payload)
    assert res.status_code == 200
    data = res.json()
    assert data["domain"] == "SMART_FEEDING"
    assert data["recommended_feed_kg"] > 0
    assert data["actuator_control_authorized"] is False


def test_api_growth_analyze_endpoint():
    """Verify POST /api/v1/ai/growth/analyze."""
    payload = {
        "doc": 45,
        "stocked_pl": 450000,
        "observed_abw_g": 11.2,
        "observed_survival_pct": 82.5,
        "cumulative_feed_kg": 1150.0,
        "target_harvest_abw_g": 25.0
    }
    res = client.post("/api/v1/ai/growth/analyze", json=payload)
    assert res.status_code == 200
    data = res.json()
    assert data["domain"] == "GROWTH_BIOMASS"
    assert data["abw_g"] == 11.2
    assert data["abw_provenance"] == "MEASURED_CAST_NET"
    assert data["actuator_control_authorized"] is False
