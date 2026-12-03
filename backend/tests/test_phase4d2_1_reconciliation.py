"""
AquaIntel — Phase 4D.2.1: Scientific Findings Reconciliation & Model Governance Tests
Comprehensive validation of:
1. Critical Feeding DO Policy Reconciliation (Harmonized 4.5 mg/L safety gate vs 3.2 mg/L biological cutoff).
2. Benson-Krause DO Saturation monotonicity and boundary values across [0, 45]°C and [0, 45] ppt.
3. Temperature and salinity extreme physical boundary handling.
4. Growth model parameter units and biological consistency (Von Bertalanffy, exponential survival, FCR).
5. Disease classifier deployment restrictions (Synthetic governance & production locks).
6. Model lifecycle state machine restrictions and auditability.
7. Actuator safety fail-safe behavior on missing/stale telemetry.
"""

import math
import pytest
from datetime import datetime, timezone, timedelta
from typing import Dict, Any

from app.core.predictive_models import PondPredictiveEngine
from app.core.actuator_safety import ActuatorSafetyGate, ActuatorSafetyDecision
from app.core.feeding_engine import SmartFeedingEngine
from ai.domains.feeding import SmartFeedingIntelligenceService
from ai.domains.growth import GrowthBiomassAnalyticsService
from ai.registry.model_registry import (
    ModelRegistry,
    ModelMetadata,
    ModelLifecycleStatus,
    ModelDeploymentStatus,
)


# ==============================================================================
# 1. CRITICAL FEEDING DO POLICY RECONCILIATION
# ==============================================================================

def test_feeding_threshold_consistency_across_layers():
    """
    Verify the three-tier feeding DO architecture:
    - Layer 1 (Biological Ingestion Cessation): AI feeding models enforce 100% feed stop below 3.2 mg/L.
    - Layer 2 (Biological Curtailment): AI feeding models scale rations down in suboptimal bands (3.2 - 5.0 mg/L).
    - Layer 3 (Authoritative Actuator Safety Gate): Physical feeder dispense is strictly locked out below 4.5 mg/L.
    """
    # 1. Biological Cessation in AI Engine
    ai_cutoff_rec = SmartFeedingIntelligenceService.calculate_recommendation(
        biomass_kg=1000.0,
        doc=60,
        temp_c=28.5,
        do_mg_l=3.19,  # Below 3.2 mg/L biological cutoff
        ammonia_mg_l=0.02
    )
    assert ai_cutoff_rec["prediction_value"]["is_critical_cutoff"] is True
    assert ai_cutoff_rec["prediction_value"]["recommended_feed_kg"] == 0.0
    assert ai_cutoff_rec["prediction_value"]["reduction_percentage"] == 100.0
    assert ai_cutoff_rec["safety_interlock_status"] == "ADVISORY_ONLY_NOT_ACTUATED"

    # 2. Suboptimal advisory reduction between 3.2 and 4.5 mg/L
    ai_suboptimal_rec = SmartFeedingIntelligenceService.calculate_recommendation(
        biomass_kg=1000.0,
        doc=60,
        temp_c=28.5,
        do_mg_l=3.8,  # Suboptimal band
        ammonia_mg_l=0.02
    )
    assert ai_suboptimal_rec["prediction_value"]["is_critical_cutoff"] is False
    assert ai_suboptimal_rec["prediction_value"]["recommended_feed_kg"] > 0.0
    assert ai_suboptimal_rec["prediction_value"]["reduction_percentage"] >= 60.0

    # 3. Authoritative Cloud Actuator Safety Gate strictly rejects dispense at DO < 4.5 mg/L
    assert ActuatorSafetyGate.MIN_FEEDING_DO_THRESHOLD == 4.5

    # At DO = 4.2 mg/L, AI recommends curtailed feed, but Actuator Safety Gate MUST REJECT dispense!
    from app.database import SessionLocal
    from app.models import Sensor
    db = SessionLocal()
    try:
        do_sensor = db.query(Sensor).filter(Sensor.pond_id == 1, Sensor.sensor_type == "do").first()
        do_sensor.current_value = 4.2
        do_sensor.last_reading_at = datetime.now(timezone.utc)
        db.commit()

        decision = ActuatorSafetyGate.evaluate_actuator_action(
            db=db,
            pond_id=1,
            equipment_type="FEEDER",
            equipment_code="FEEDER-P01",
            action="DISPENSE",
            parameters={"amount_kg": 2.0}
        )
        assert decision.is_authorized is False
        assert decision.decision_status == "REJECTED_HYPOXIA_LOCKOUT"
        assert "4.5" in decision.rejection_reason

        # At DO = 5.0 mg/L (above 4.5 mg/L), Actuator Safety Gate authorizes dispense if other params valid
        do_sensor.current_value = 5.0
        do_sensor.last_reading_at = datetime.now(timezone.utc)
        temp_sensor = db.query(Sensor).filter(Sensor.pond_id == 1, Sensor.sensor_type == "temperature").first()
        temp_sensor.current_value = 28.5
        temp_sensor.last_reading_at = datetime.now(timezone.utc)
        tan_sensor = db.query(Sensor).filter(Sensor.pond_id == 1, Sensor.sensor_type == "ammonia").first()
        tan_sensor.current_value = 0.02
        tan_sensor.last_reading_at = datetime.now(timezone.utc)
        db.commit()

        decision_safe = ActuatorSafetyGate.evaluate_actuator_action(
            db=db,
            pond_id=1,
            equipment_type="FEEDER",
            equipment_code="FEEDER-P01",
            action="DISPENSE",
            parameters={"amount_kg": 2.0}
        )
        assert decision_safe.is_authorized is True
    finally:
        db.close()


# ==============================================================================
# 2. BENSON-KRAUSE DO SATURATION MONOTONICITY & BOUNDARY CHECKS
# ==============================================================================

def test_benson_krause_do_saturation_monotonicity_and_bounds():
    """
    Verify Benson & Krause (1984) formulation:
    - Temperature range 0°C to 45°C.
    - Salinity range 0 to 45 ppt.
    - Monotonically decreases with temperature (thermal solubility reduction).
    - Monotonically decreases with salinity (salting-out effect).
    """
    # Test temperatures across operational and boundary conditions
    temps = [0.0, 10.0, 20.0, 25.0, 28.0, 30.0, 35.0, 40.0, 45.0]
    salinities = [0.0, 10.0, 20.0, 30.0, 35.0, 40.0, 45.0]

    # 1. Temperature Monotonicity
    for s in [0.0, 15.0, 25.0, 35.0]:
        vals = [PondPredictiveEngine.calculate_do_saturation(temp_c=t, salinity_ppt=s) for t in temps]
        for i in range(len(vals) - 1):
            assert vals[i] > vals[i+1], f"DO saturation failed monotonicity with Temp at S={s}: {vals[i]} <= {vals[i+1]}"

    # 2. Salinity Monotonicity (Salting-Out Effect)
    for t in [20.0, 25.0, 30.0, 35.0]:
        vals = [PondPredictiveEngine.calculate_do_saturation(temp_c=t, salinity_ppt=s) for s in salinities]
        for i in range(len(vals) - 1):
            assert vals[i] > vals[i+1], f"DO saturation failed salting-out monotonicity at T={t}: {vals[i]} <= {vals[i+1]}"

    # 3. Authoritative Literature Benchmark Values (1 atm)
    # 25°C, 0 ppt (Freshwater Henry's law): 8.26 mg/L
    sat_25_fresh = PondPredictiveEngine.calculate_do_saturation(temp_c=25.0, salinity_ppt=0.0)
    assert 8.20 <= sat_25_fresh <= 8.35

    # 30°C, 20 ppt (Brackish Aquaculture Standard): 6.77 mg/L
    sat_30_brackish = PondPredictiveEngine.calculate_do_saturation(temp_c=30.0, salinity_ppt=20.0)
    assert 6.70 <= sat_30_brackish <= 6.85

    # 30°C, 35 ppt (Oceanic Seawater): 6.24 mg/L
    sat_30_marine = PondPredictiveEngine.calculate_do_saturation(temp_c=30.0, salinity_ppt=35.0)
    assert 6.18 <= sat_30_marine <= 6.30

    # 0°C, 0 ppt: 14.62 mg/L
    sat_0_fresh = PondPredictiveEngine.calculate_do_saturation(temp_c=0.0, salinity_ppt=0.0)
    assert 14.50 <= sat_0_fresh <= 14.75


def test_temperature_and_salinity_extreme_boundary_conditions():
    """Verify numerical stability at physiological extremes without overflows or NaNs."""
    # Cold extreme: 0°C
    val_cold = PondPredictiveEngine.calculate_do_saturation(temp_c=0.0, salinity_ppt=0.0)
    assert not math.isnan(val_cold) and not math.isinf(val_cold) and val_cold > 0.0

    # Heat extreme: 45°C
    val_hot = PondPredictiveEngine.calculate_do_saturation(temp_c=45.0, salinity_ppt=45.0)
    assert not math.isnan(val_hot) and not math.isinf(val_hot) and val_hot > 0.0

    # Hyper-saline condition: 50 ppt
    val_hypersaline = PondPredictiveEngine.calculate_do_saturation(temp_c=30.0, salinity_ppt=50.0)
    assert val_hypersaline < PondPredictiveEngine.calculate_do_saturation(temp_c=30.0, salinity_ppt=35.0)


# ==============================================================================
# 3. GROWTH MODEL PARAMETER VERIFICATION & CONSISTENCY
# ==============================================================================

def test_growth_parameter_units_and_biological_consistency():
    """
    Verify Von Bertalanffy parameters for Litopenaeus vannamei:
    - W_inf in grams (45.0 g)
    - curvature k in 1/day (0.021)
    - t0 in days (-1.0)
    - Daily natural mortality Z = 0.0022 / day
    """
    assert GrowthBiomassAnalyticsService.ASYMPTOTIC_WEIGHT_G == 45.0
    assert GrowthBiomassAnalyticsService.GROWTH_COEFFICIENT_K == 0.021
    assert GrowthBiomassAnalyticsService.T0_DAYS == -1.0
    assert GrowthBiomassAnalyticsService.BASE_DAILY_MORTALITY_Z == 0.0022

    # DOC 0: Stocking PL (weight must be negligible ~ 5 mg)
    pl_weight = GrowthBiomassAnalyticsService.estimate_theoretical_abw(doc=0)
    assert 0.001 <= pl_weight <= 0.01

    # DOC 45: Juvenile grow-out (expected ~ 10-12 g)
    abw_45 = GrowthBiomassAnalyticsService.estimate_theoretical_abw(doc=45)
    assert 9.5 <= abw_45 <= 12.0

    # DOC 90: Commercial harvest window (expected ~ 26-30 g)
    abw_90 = GrowthBiomassAnalyticsService.estimate_theoretical_abw(doc=90)
    assert 26.0 <= abw_90 <= 30.0

    # Survival decay at DOC 90: ~ 82% survival
    surv_90 = GrowthBiomassAnalyticsService.estimate_survival_rate(doc=90)
    assert 80.0 <= surv_90 <= 84.0

    # Negative DOC guard
    assert GrowthBiomassAnalyticsService.estimate_theoretical_abw(doc=-5) == 0.005
    assert GrowthBiomassAnalyticsService.estimate_survival_rate(doc=-5) == 100.0


def test_fcr_boundary_guards():
    """Verify Feed Conversion Ratio (FCR) calculation handles zero and negative biomass gains."""
    # Normal FCR: 1500 kg feed for 1000 kg gain = 1.50
    fcr_normal = GrowthBiomassAnalyticsService.calculate_fcr(
        cumulative_feed_kg=1500.0,
        current_biomass_kg=1002.5,
        initial_stocked_biomass_kg=2.5
    )
    assert fcr_normal == 1.50

    # Zero gain: Must return None safely without division by zero
    fcr_zero = GrowthBiomassAnalyticsService.calculate_fcr(
        cumulative_feed_kg=100.0,
        current_biomass_kg=2.5,
        initial_stocked_biomass_kg=2.5
    )
    assert fcr_zero is None

    # Negative gain (biomass loss due to mortality): Must return None safely
    fcr_neg = GrowthBiomassAnalyticsService.calculate_fcr(
        cumulative_feed_kg=100.0,
        current_biomass_kg=1.5,
        initial_stocked_biomass_kg=2.5
    )
    assert fcr_neg is None


# ==============================================================================
# 4. DISEASE CLASSIFIER GOVERNANCE & MODEL REGISTRY
# ==============================================================================

def test_disease_classifier_governance_and_deployment_restriction():
    """
    Verify governance guards on AQUAINTEL-RF-DISEASE-V1.0-SYNTHETIC:
    - Must be flagged as is_synthetic=True.
    - Must NOT be eligible for production autonomous deployment.
    - Must enforce mandatory clinical disclaimer.
    """
    model = ModelRegistry.get_model("AQUAINTEL-RF-DISEASE-V1.0-SYNTHETIC")
    assert model is not None
    assert model.is_synthetic is True
    assert "INSUFFICIENT_EVIDENCE" in model.validation_statuses
    assert "EXPERIMENTAL" in model.validation_statuses
    assert "RT-qPCR" in model.clinical_or_safety_disclaimer or "PCR" in model.clinical_or_safety_disclaimer

    # Verify deployment governance check
    can_deploy, reason = ModelRegistry.can_deploy_production("AQUAINTEL-RF-DISEASE-V1.0-SYNTHETIC")
    assert can_deploy is False
    assert "synthetic" in reason.lower() or "insufficient" in reason.lower()


def test_model_registry_governance_state_machine():
    """Verify registry rejects unauthorized lifecycle transitions."""
    # Test model in DEVELOPMENT
    meta = ModelMetadata(
        model_id="TEST-GOVERNANCE-SYNTH-V1",
        model_name="Governance Test Synthetic Model",
        domain="DISEASE_RISK",
        version="0.1.0",
        algorithm="RandomForestClassifier",
        training_dataset_version="SYNTH-V1",
        feature_schema_version="1.0.0",
        lifecycle_status=ModelLifecycleStatus.DEVELOPMENT,
        is_synthetic=True,
        validation_statuses=["EXPERIMENTAL", "INSUFFICIENT_EVIDENCE"]
    )
    ModelRegistry.register_model(meta)

    # 1. DEVELOPMENT -> DEPLOYED (Direct transition forbidden)
    with pytest.raises(ValueError):
        ModelRegistry.update_lifecycle_status(
            model_id="TEST-GOVERNANCE-SYNTH-V1",
            new_status=ModelLifecycleStatus.DEPLOYED,
            changed_by="unauthorized_actor",
            reason="Illegal jump to deployed"
        )

    # 2. Synthetic model blocked from production deployment check
    can_deploy, reason = ModelRegistry.can_deploy_production("TEST-GOVERNANCE-SYNTH-V1")
    assert can_deploy is False
    assert "synthetic" in reason.lower()


# ==============================================================================
# 5. ACTUATOR SAFETY STALE & MISSING TELEMETRY LOCKOUTS
# ==============================================================================

def test_feeder_actuator_stale_and_missing_telemetry_lockout():
    """Verify feeder dispense is rejected if required telemetry is stale, missing, or simulated."""
    from app.database import SessionLocal
    from app.models import Sensor

    db = SessionLocal()
    try:
        do_sensor = db.query(Sensor).filter(Sensor.pond_id == 1, Sensor.sensor_type == "do").first()

        # 1. Stale DO reading (> 900s max age for feeding)
        do_sensor.current_value = 6.5
        do_sensor.last_reading_at = datetime.now(timezone.utc) - timedelta(seconds=1200)
        db.commit()

        decision_stale = ActuatorSafetyGate.evaluate_actuator_action(
            db=db,
            pond_id=1,
            equipment_type="FEEDER",
            equipment_code="FEEDER-P01",
            action="DISPENSE",
            parameters={"amount_kg": 2.0}
        )
        assert decision_stale.is_authorized is False
        assert "STALE" in decision_stale.decision_status or "STALE" in decision_stale.rejection_reason

        # 2. Missing DO reading
        do_sensor.current_value = None
        db.commit()

        decision_missing = ActuatorSafetyGate.evaluate_actuator_action(
            db=db,
            pond_id=1,
            equipment_type="FEEDER",
            equipment_code="FEEDER-P01",
            action="DISPENSE",
            parameters={"amount_kg": 2.0}
        )
        assert decision_missing.is_authorized is False
        assert decision_missing.decision_status == "REJECTED_MISSING_TELEMETRY"
    finally:
        db.close()
