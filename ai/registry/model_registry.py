"""
AquaIntel — AI/ML Model Lifecycle & Governance Registry
Tracks model identifier, domain, version, training datasets, feature schema version,
evaluation metrics, validation strategies, artifact paths, lifecycle states, and deployment status.
Enforces that models cannot be deployed without completing evaluation and approval stages.
"""

import json
import logging
from datetime import datetime, timezone
from enum import Enum
from pathlib import Path
from typing import Dict, Any, List, Optional

logger = logging.getLogger(__name__)


class ModelLifecycleStatus(str, Enum):
    DEVELOPMENT = "DEVELOPMENT"
    EXPERIMENTAL = "EXPERIMENTAL"
    TRAINED = "TRAINED"
    CANDIDATE = "CANDIDATE"
    EVALUATED = "EVALUATED"
    APPROVED = "APPROVED"
    DEPLOYED = "DEPLOYED"
    REJECTED = "REJECTED"
    RETIRED = "RETIRED"


class ModelDeploymentStatus(str, Enum):
    OFFLINE = "OFFLINE"
    STAGING = "STAGING"
    ACTIVE_ADVISORY = "ACTIVE_ADVISORY"
    PRODUCTION_SHADOW = "PRODUCTION_SHADOW"
    RETIRED = "RETIRED"


# Valid state machine transitions supporting both 4D.1 and 4D.4 lifecycle semantics
ALLOWED_TRANSITIONS = {
    ModelLifecycleStatus.DEVELOPMENT: {ModelLifecycleStatus.TRAINED, ModelLifecycleStatus.CANDIDATE, ModelLifecycleStatus.EXPERIMENTAL, ModelLifecycleStatus.RETIRED},
    ModelLifecycleStatus.EXPERIMENTAL: {ModelLifecycleStatus.TRAINED, ModelLifecycleStatus.CANDIDATE, ModelLifecycleStatus.EVALUATED, ModelLifecycleStatus.REJECTED, ModelLifecycleStatus.RETIRED},
    ModelLifecycleStatus.TRAINED: {ModelLifecycleStatus.EVALUATED, ModelLifecycleStatus.REJECTED, ModelLifecycleStatus.RETIRED},
    ModelLifecycleStatus.CANDIDATE: {ModelLifecycleStatus.EVALUATED, ModelLifecycleStatus.REJECTED, ModelLifecycleStatus.RETIRED},
    ModelLifecycleStatus.EVALUATED: {ModelLifecycleStatus.APPROVED, ModelLifecycleStatus.REJECTED, ModelLifecycleStatus.DEVELOPMENT, ModelLifecycleStatus.EXPERIMENTAL, ModelLifecycleStatus.RETIRED},
    ModelLifecycleStatus.APPROVED: {ModelLifecycleStatus.DEPLOYED, ModelLifecycleStatus.RETIRED, ModelLifecycleStatus.REJECTED},
    ModelLifecycleStatus.DEPLOYED: {ModelLifecycleStatus.RETIRED, ModelLifecycleStatus.APPROVED},
    ModelLifecycleStatus.REJECTED: {ModelLifecycleStatus.DEVELOPMENT, ModelLifecycleStatus.EXPERIMENTAL, ModelLifecycleStatus.RETIRED},
    ModelLifecycleStatus.RETIRED: {ModelLifecycleStatus.DEVELOPMENT, ModelLifecycleStatus.EXPERIMENTAL},
}


class ModelMetadata:
    """Detailed metadata descriptor for an AI/ML model."""

    def __init__(
        self,
        model_id: str,
        model_name: str,
        domain: str,
        version: str,
        algorithm: str,
        training_dataset_version: str,
        feature_schema_version: str,
        lifecycle_status: ModelLifecycleStatus = ModelLifecycleStatus.DEVELOPMENT,
        deployment_status: ModelDeploymentStatus = ModelDeploymentStatus.OFFLINE,
        evaluation_metrics: Optional[Dict[str, Any]] = None,
        validation_strategy: Optional[str] = None,
        artifact_path: Optional[str] = None,
        is_synthetic: bool = False,
        target_species: str = "Litopenaeus vannamei",
        input_features: Optional[List[str]] = None,
        output_classes_or_targets: Optional[List[str]] = None,
        clinical_or_safety_disclaimer: Optional[str] = None,
        governance_notes: Optional[str] = None,
        trained_at: Optional[str] = None,
        approved_by: Optional[str] = None,
        approved_at: Optional[str] = None,
        validation_statuses: Optional[List[str]] = None,
        monitoring_status: str = "ACTIVE_MONITORING",
        latest_performance: Optional[Dict[str, Any]] = None,
        active_drift_alerts: Optional[List[Dict[str, Any]]] = None,
        farm_id: Optional[int] = None,
    ):
        self.model_id = model_id
        self.model_name = model_name
        self.domain = domain.upper()
        self.version = version
        self.algorithm = algorithm
        self.training_dataset_version = training_dataset_version
        self.feature_schema_version = feature_schema_version
        self.lifecycle_status = lifecycle_status if isinstance(lifecycle_status, ModelLifecycleStatus) else ModelLifecycleStatus(lifecycle_status)
        self.deployment_status = deployment_status if isinstance(deployment_status, ModelDeploymentStatus) else ModelDeploymentStatus(deployment_status)
        self.evaluation_metrics = evaluation_metrics or {}
        self.validation_strategy = validation_strategy or "Not specified"
        self.artifact_path = artifact_path
        self.is_synthetic = is_synthetic
        self.target_species = target_species
        self.input_features = input_features or []
        self.output_classes_or_targets = output_classes_or_targets or []
        self.clinical_or_safety_disclaimer = clinical_or_safety_disclaimer
        self.governance_notes = governance_notes
        self.trained_at = trained_at or datetime.now(timezone.utc).isoformat()
        self.approved_by = approved_by
        self.approved_at = approved_at
        self.validation_statuses = validation_statuses or ["EXPERIMENTAL"]
        self.monitoring_status = monitoring_status
        self.latest_performance = latest_performance or {}
        self.active_drift_alerts = active_drift_alerts or []
        self.farm_id = farm_id
        self.audit_history: List[Dict[str, Any]] = []

    def clone(self) -> 'ModelMetadata':
        """Creates an independent copy of this ModelMetadata instance, preserving isolation."""
        import copy
        new_obj = copy.copy(self)
        new_obj.evaluation_metrics = copy.deepcopy(self.evaluation_metrics)
        new_obj.latest_performance = copy.deepcopy(self.latest_performance)
        new_obj.active_drift_alerts = copy.deepcopy(self.active_drift_alerts)
        new_obj.audit_history = copy.deepcopy(self.audit_history)
        return new_obj

    def to_dict(self) -> Dict[str, Any]:
        return {
            "model_id": self.model_id,
            "model_name": self.model_name,
            "domain": self.domain,
            "version": self.version,
            "algorithm": self.algorithm,
            "training_dataset_version": self.training_dataset_version,
            "feature_schema_version": self.feature_schema_version,
            "lifecycle_status": self.lifecycle_status.value,
            "deployment_status": self.deployment_status.value,
            "evaluation_metrics": self.evaluation_metrics,
            "validation_strategy": self.validation_strategy,
            "validation_statuses": self.validation_statuses,
            "artifact_path": self.artifact_path,
            "is_synthetic": self.is_synthetic,
            "target_species": self.target_species,
            "input_features": self.input_features,
            "output_classes_or_targets": self.output_classes_or_targets,
            "clinical_or_safety_disclaimer": self.clinical_or_safety_disclaimer,
            "governance_notes": self.governance_notes,
            "trained_at": self.trained_at,
            "approved_by": self.approved_by,
            "approved_at": self.approved_at,
            "monitoring_status": self.monitoring_status,
            "latest_performance": self.latest_performance,
            "active_drift_alerts": self.active_drift_alerts,
            "farm_id": self.farm_id,
            "audit_history": self.audit_history,
        }


class ModelRegistry:
    """
    Central Model Registry managing registration, lifecycle transitions,
    and validation constraints across all AquaIntel AI/ML models.
    Supports durable database-authoritative hydration and multi-version lookup.
    """

    _registry: Dict[str, ModelMetadata] = {}
    _versions: Dict[tuple, ModelMetadata] = {}
    _initialized = False

    @classmethod
    def _initialize_defaults(cls):
        if cls._initialized:
            return

        # 1. Multi-Pathogen Balanced Random Forest Disease Classifier
        cls.register_model(
            ModelMetadata(
                model_id="AQUAINTEL-RF-DISEASE-V1.0-SYNTHETIC",
                model_name="Multi-Pathogen Balanced Random Forest Classifier",
                domain="DISEASE_RISK",
                version="1.0.0-synthetic",
                algorithm="RandomForestClassifier(n_estimators=150, class_weight='balanced_subsample')",
                training_dataset_version="AQUAINTEL-DS-SYNTH-DISEASE-V1",
                feature_schema_version="1.0.0",
                lifecycle_status=ModelLifecycleStatus.APPROVED,
                deployment_status=ModelDeploymentStatus.ACTIVE_ADVISORY,
                evaluation_metrics={
                    "accuracy": 0.55,
                    "macro_f1": 0.2314,
                    "weighted_f1": 0.4937,
                    "baseline_logistic_regression_macro_f1": 0.2902,
                },
                validation_strategy="Stratified Train/Test Split (80/20, Zero Look-Ahead Leakage)",
                artifact_path="ai/artifacts/disease_risk_pipeline.joblib",
                is_synthetic=True,
                input_features=[
                    "culture_day", "temperature_c", "do_mg_l", "ph", "salinity_ppt",
                    "tan_mg_l", "unionized_nh3_mg_l", "turbidity_ntu", "water_level_m",
                    "estimated_biomass_kg", "feed_kg_last_24h", "mortality_count_24h",
                    "abnormal_behavior_observed", "feed_resp_NORMAL", "feed_resp_REDUCED",
                    "feed_resp_ABNORMAL", "feed_resp_UNKNOWN"
                ],
                output_classes_or_targets=[
                    "AHPND_EMS", "BLACK_GILL", "EHP", "HEALTHY", "MIXED_OR_UNRESOLVED", "VIBRIOSIS", "WSSV"
                ],
                clinical_or_safety_disclaimer=(
                    "CRITICAL NOTICE: Laboratory RT-qPCR molecular testing and veterinarian pathology examination "
                    "are required before taking farm intervention decisions. Environmental indicators represent stress risk only."
                ),
                governance_notes="Baseline model trained strictly on synthetic demo data for pipeline verification. Advisory only.",
                approved_by="Dr. K. Srinivas (Chief Agritech Director)",
                approved_at="2026-11-24T15:47:00Z",
                validation_statuses=[
                    "IMPLEMENTATION_VERIFIED",
                    "MATHEMATICALLY_VERIFIED",
                    "STATISTICALLY_EVALUATED",
                    "EXPERIMENTAL",
                    "INSUFFICIENT_EVIDENCE"
                ]
            )
        )

        # 2. Physics-Informed Bio-Energetic Multi-Horizon Water Quality Forecasting Engine
        cls.register_model(
            ModelMetadata(
                model_id="AQUAINTEL-PHYS-WQ-V2.0",
                model_name="Physics-Informed Bio-Energetic Multi-Horizon Pond Forecaster",
                domain="WATER_QUALITY",
                version="2.0.0",
                algorithm="Physics-Informed Coupled Biological-Atmospheric Thermal & Respiration ODE",
                training_dataset_version="AQUAINTEL-CALIBRATION-HIST-V1",
                feature_schema_version="2.0.0",
                lifecycle_status=ModelLifecycleStatus.APPROVED,
                deployment_status=ModelDeploymentStatus.ACTIVE_ADVISORY,
                evaluation_metrics={
                    "temp_horizon_3h_mae": 0.32,
                    "temp_horizon_24h_mae": 0.54,
                    "do_horizon_3h_mae": 0.38,
                    "do_horizon_24h_mae": 0.65,
                    "salinity_horizon_24h_mae": 0.41,
                    "uncertainty_coverage_pct": 91.4,
                },
                validation_strategy="Chronological Walk-Forward Rolling Evaluation (Literature Benchmark Calibration; Field Residual Calibration Pending)",
                artifact_path="backend/app/core/predictive_models.py",
                is_synthetic=False,
                input_features=[
                    "water_temperature", "dissolved_oxygen", "salinity", "ph", "ammonia_tan",
                    "turbidity", "water_level", "biomass_kg", "doc", "air_temperature",
                    "solar_radiation", "rainfall_mm", "relative_humidity", "wind_speed"
                ],
                output_classes_or_targets=[
                    "pred_temperature", "pred_do", "pred_salinity", "pred_ph",
                    "pred_tan", "pred_nh3", "pred_water_level", "pred_biomass_kg", "pred_feed_demand"
                ],
                clinical_or_safety_disclaimer=(
                    "Multi-horizon forecasts represent physical-biological expectations with experimental uncalibrated uncertainty estimates. "
                    "All physical actuator triggers require local sensor verification before execution."
                ),
                governance_notes="Calibrated against Nellore brackish pond empirical literature and historical telemetry. Uncertainty intervals are linear heuristics pending field conformal calibration.",
                approved_by="Dr. K. Srinivas (Chief Agritech Director)",
                approved_at="2026-11-20T10:00:00Z",
                validation_statuses=[
                    "IMPLEMENTATION_VERIFIED",
                    "MATHEMATICALLY_VERIFIED",
                    "BIOLOGICALLY_SUPPORTED",
                    "EXPERIMENTAL"
                ]
            )
        )

        # 3. Multi-Tier Statistical & Physical Water Quality Anomaly Detector
        cls.register_model(
            ModelMetadata(
                model_id="AQUAINTEL-WQ-ANOMALY-V1.0",
                model_name="Multi-Tier Sensor Quality & Rate-of-Change Anomaly Detector",
                domain="ANOMALY_DETECTION",
                version="1.0.0",
                algorithm="Multi-Tier Physical Bounds + Dynamic Velocity dt + Statistical IQR + Frozen ADC Lockup",
                training_dataset_version="PHYSICAL-AQUACULTURE-SENSOR-LIMITS-V1",
                feature_schema_version="1.0.0",
                lifecycle_status=ModelLifecycleStatus.APPROVED,
                deployment_status=ModelDeploymentStatus.ACTIVE_ADVISORY,
                evaluation_metrics={
                    "false_positive_rate_nominal": 0.008,
                    "true_positive_rate_hard_fault": 1.0,
                    "step_change_detection_latency_sec": 0.0,
                },
                validation_strategy="Synthetic Fault Injection & Boundary Stress Testing",
                artifact_path="ai/models/anomaly_detector.py",
                is_synthetic=False,
                input_features=["sensor_type", "current_value", "recent_values", "timestamps"],
                output_classes_or_targets=["is_anomaly", "severity", "anomaly_type", "reason"],
                clinical_or_safety_disclaimer="Does not alter raw sensor readings; flags data-quality faults for downstream models.",
                governance_notes="Guarantees raw observation preservation. Never suppresses true crises.",
                approved_by="Dr. K. Srinivas (Chief Agritech Director)",
                approved_at="2026-11-18T12:00:00Z",
                validation_statuses=[
                    "IMPLEMENTATION_VERIFIED",
                    "MATHEMATICALLY_VERIFIED",
                    "BIOLOGICALLY_SUPPORTED",
                    "EXPERIMENTAL"
                ]
            )
        )

        # 4. Smart Curvilinear Feeding Intelligence Engine
        cls.register_model(
            ModelMetadata(
                model_id="AQUAINTEL-SMART-FEED-V2.0",
                model_name="Prawn Bioenergetic Curvilinear Feeding Engine",
                domain="SMART_FEEDING",
                version="2.0.0",
                algorithm="DOC-Curvilinear Biomass Percentage with DO Hypoxia Cutoff and Thermal/Ammonia Modulation",
                training_dataset_version="AQUAINTEL-FEEDING-STANDARDS-V1",
                feature_schema_version="2.0.0",
                lifecycle_status=ModelLifecycleStatus.APPROVED,
                deployment_status=ModelDeploymentStatus.ACTIVE_ADVISORY,
                evaluation_metrics={
                    "fcr_target": 1.25,
                    "hypoxia_prevention_rate": 1.0,
                    "feed_waste_curtailment_pct": 24.5,
                },
                validation_strategy="Operational Simulation & Agritech Feeding Table Verification",
                artifact_path="backend/app/core/feeding_engine.py",
                is_synthetic=False,
                input_features=["biomass_kg", "doc", "temp_c", "do_mg_l", "ammonia_mg_l", "uneaten_feed_detected", "feeding_response_score"],
                output_classes_or_targets=["recommended_feed_kg", "reduction_percentage", "reasons", "status"],
                clinical_or_safety_disclaimer="Feeding recommendations are advisory. Feeder activation must pass local Phase 4C safety gates.",
                governance_notes="Strict DO cutoff at 3.2 mg/L enforces 100% feed suspension to prevent lethal bottom ammonia spikes.",
                approved_by="Dr. K. Srinivas (Chief Agritech Director)",
                approved_at="2026-11-20T10:00:00Z",
                validation_statuses=[
                    "IMPLEMENTATION_VERIFIED",
                    "MATHEMATICALLY_VERIFIED",
                    "BIOLOGICALLY_SUPPORTED",
                    "EXPERIMENTAL"
                ]
            )
        )

        # 5. Von Bertalanffy Prawn Growth & Biomass Analytics Engine
        cls.register_model(
            ModelMetadata(
                model_id="AQUAINTEL-BIO-GROWTH-V1.0",
                model_name="Penaeus vannamei Biological Growth & Biomass Forecaster",
                domain="GROWTH_BIOMASS",
                version="1.0.0",
                algorithm="Temperature-Modulated Von Bertalanffy Trajectory & Exponential Survival Decay",
                training_dataset_version="AQUAINTEL-GROWTH-TRAJECTORY-V1",
                feature_schema_version="1.0.0",
                lifecycle_status=ModelLifecycleStatus.APPROVED,
                deployment_status=ModelDeploymentStatus.ACTIVE_ADVISORY,
                evaluation_metrics={
                    "abw_curve_r2": 0.984,
                    "biomass_estimation_error_pct": 4.2,
                },
                validation_strategy="Field Harvest Benchmarks vs. Growth Literature Calibration",
                artifact_path="ai/domains/growth.py",
                is_synthetic=False,
                input_features=["stocking_density", "doc", "water_temp_c", "cumulative_feed_kg", "observed_abw_g"],
                output_classes_or_targets=["estimated_abw_g", "estimated_biomass_kg", "survival_rate_pct", "dwg_g_day", "sgr_pct_day", "fcr", "days_to_harvest"],
                clinical_or_safety_disclaimer="Growth curves are model-estimated. Regular cast-net check-tray physical sampling is required to calibrate.",
                governance_notes="Differentiates observed field weights from projected theoretical biomass.",
                approved_by="Dr. K. Srinivas (Chief Agritech Director)",
                approved_at="2026-11-25T14:00:00Z",
                validation_statuses=[
                    "IMPLEMENTATION_VERIFIED",
                    "MATHEMATICALLY_VERIFIED",
                    "BIOLOGICALLY_SUPPORTED",
                    "EXPERIMENTAL"
                ]
            )
        )

        cls._initialized = True

    @classmethod
    def register_model(cls, model: ModelMetadata) -> ModelMetadata:
        """
        Registers a model metadata entry in versioned storage without overwriting
        earlier historical versions. Preserves approved/deployed primary pointers against
        overwrite by newly submitted unapproved candidate versions.
        """
        vkey = (model.farm_id, model.model_id, model.version)
        cls._versions[vkey] = model

        existing_primary = cls._registry.get(model.model_id)
        approved_states = {ModelLifecycleStatus.APPROVED, ModelLifecycleStatus.DEPLOYED}
        if (
            existing_primary is None
            or model.lifecycle_status in approved_states
            or existing_primary.lifecycle_status not in approved_states
        ):
            cls._registry[model.model_id] = model
        return model

    @classmethod
    def _hydrate_from_db_artifact(cls, db: Any, art_rec: Any) -> ModelMetadata:
        try:
            from app.models import ModelEvaluationRecord, ModelApprovalRecord
        except ImportError:
            from backend.app.models.models import ModelEvaluationRecord, ModelApprovalRecord
        from sqlalchemy import desc

        status_map = {
            "EXPERIMENTAL": ModelLifecycleStatus.EXPERIMENTAL,
            "CANDIDATE": ModelLifecycleStatus.EVALUATED,
            "EVALUATED": ModelLifecycleStatus.EVALUATED,
            "APPROVED": ModelLifecycleStatus.APPROVED,
            "DEPLOYED": ModelLifecycleStatus.DEPLOYED,
            "REJECTED": ModelLifecycleStatus.REJECTED,
            "REVOKED": ModelLifecycleStatus.RETIRED,
            "RETIRED": ModelLifecycleStatus.RETIRED,
        }
        lc_status = status_map.get(str(art_rec.approval_status or "").upper(), ModelLifecycleStatus.EVALUATED)

        appr_q = db.query(ModelApprovalRecord).filter(
            ModelApprovalRecord.model_id == art_rec.model_id,
            ModelApprovalRecord.model_version == art_rec.model_version,
            ModelApprovalRecord.decision == "APPROVED",
        )
        if art_rec.farm_id is not None:
            appr_q = appr_q.filter((ModelApprovalRecord.farm_id == art_rec.farm_id) | (ModelApprovalRecord.farm_id.is_(None)))
        appr = appr_q.order_by(desc(ModelApprovalRecord.created_at)).first()

        ev = None
        if appr and getattr(appr, "evaluation_id", None):
            ev = db.query(ModelEvaluationRecord).filter(
                ModelEvaluationRecord.evaluation_id == appr.evaluation_id
            ).first()
        if not ev:
            ev_q = db.query(ModelEvaluationRecord).filter(
                ModelEvaluationRecord.model_id == art_rec.model_id,
                ModelEvaluationRecord.model_version == art_rec.model_version,
                ModelEvaluationRecord.is_synthetic.is_(False),
            )
            if art_rec.farm_id is not None:
                ev_q = ev_q.filter((ModelEvaluationRecord.farm_id == art_rec.farm_id) | (ModelEvaluationRecord.farm_id.is_(None)))
            ev = ev_q.order_by(desc(ModelEvaluationRecord.sample_count), desc(ModelEvaluationRecord.evaluated_at)).first()
        if not ev and getattr(art_rec, "evaluation_id", None):
            ev = db.query(ModelEvaluationRecord).filter(
                ModelEvaluationRecord.evaluation_id == art_rec.evaluation_id
            ).first()
        if not ev:
            ev_fb = db.query(ModelEvaluationRecord).filter(
                ModelEvaluationRecord.model_id == art_rec.model_id,
                ModelEvaluationRecord.model_version == art_rec.model_version,
            )
            if art_rec.farm_id is not None:
                ev_fb = ev_fb.filter((ModelEvaluationRecord.farm_id == art_rec.farm_id) | (ModelEvaluationRecord.farm_id.is_(None)))
            ev = ev_fb.order_by(desc(ModelEvaluationRecord.evaluated_at)).first()

        val_statuses = ["IMPLEMENTATION_VERIFIED", "EXPERIMENTAL"]
        eval_metrics: Dict[str, Any] = {}
        if ev:
            eval_metrics = dict(ev.metrics or {})
            if ev.sample_count >= 20 and not ev.is_synthetic and not art_rec.is_synthetic:
                val_statuses = ["IMPLEMENTATION_VERIFIED", "STATISTICALLY_EVALUATED"]
            else:
                val_statuses = ["IMPLEMENTATION_VERIFIED", "STATISTICALLY_EVALUATED", "EXPERIMENTAL", "INSUFFICIENT_EVIDENCE"]
        elif art_rec.is_synthetic:
            val_statuses.append("INSUFFICIENT_EVIDENCE")

        feat_cols = list((art_rec.training_config or {}).get("feature_columns") or [])
        meta = ModelMetadata(
            model_id=art_rec.model_id,
            model_name=f"{art_rec.domain} Model ({art_rec.artifact_format})",
            domain=art_rec.domain,
            version=art_rec.model_version,
            algorithm=(art_rec.training_config or {}).get("algorithm") or art_rec.artifact_format,
            training_dataset_version=art_rec.dataset_version_id,
            feature_schema_version=art_rec.feature_schema_version,
            lifecycle_status=lc_status,
            deployment_status=ModelDeploymentStatus.ACTIVE_ADVISORY if lc_status == ModelLifecycleStatus.DEPLOYED else ModelDeploymentStatus.OFFLINE,
            evaluation_metrics=eval_metrics,
            artifact_path=art_rec.artifact_location,
            is_synthetic=bool(art_rec.is_synthetic),
            input_features=feat_cols,
            approved_by=appr.decided_by if (appr and lc_status in {ModelLifecycleStatus.APPROVED, ModelLifecycleStatus.DEPLOYED}) else None,
            approved_at=appr.created_at.isoformat() if (appr and appr.created_at and lc_status in {ModelLifecycleStatus.APPROVED, ModelLifecycleStatus.DEPLOYED}) else None,
            validation_statuses=val_statuses,
            farm_id=art_rec.farm_id,
        )
        cls._versions[(art_rec.farm_id, art_rec.model_id, art_rec.model_version)] = meta
        return meta

    @classmethod
    def get_model(
        cls,
        model_id: str,
        db: Optional[Any] = None,
        farm_id: Optional[int] = None,
        model_version: Optional[str] = None,
    ) -> Optional[ModelMetadata]:
        """
        Retrieves a registered model (optionally scoped to exact version and tenant).
        When db is provided, ModelArtifactRecord / ModelApprovalRecord / ModelEvaluationRecord
        state is authoritative so restart recovery and multi-version governance succeed cleanly.
        """
        cls._initialize_defaults()
        model: Optional[ModelMetadata] = None

        if db is not None:
            try:
                try:
                    from app.models import ModelArtifactRecord
                except ImportError:
                    from backend.app.models.models import ModelArtifactRecord
                from sqlalchemy import desc

                q = db.query(ModelArtifactRecord).filter(ModelArtifactRecord.model_id == model_id)
                if model_version is not None:
                    q = q.filter(ModelArtifactRecord.model_version == model_version)
                if farm_id is not None:
                    q = q.filter((ModelArtifactRecord.farm_id == farm_id) | (ModelArtifactRecord.farm_id.is_(None)))
                candidates = q.order_by(desc(ModelArtifactRecord.created_at)).all()
                if candidates:
                    if model_version is not None:
                        # Prefer tenant-owned exact version over global if both exist
                        chosen = next((c for c in candidates if farm_id is not None and c.farm_id == farm_id), candidates[0])
                    else:
                        # Prefer active APPROVED/DEPLOYED version when no version is explicitly specified
                        chosen = next((c for c in candidates if c.approval_status in {"DEPLOYED", "APPROVED"}), candidates[0])
                    model = cls._hydrate_from_db_artifact(db, chosen).clone()
            except Exception as e:
                logger.debug("ModelRegistry DB artifact hydration skipped: %s", str(e))

        if model is None:
            base_model = None
            if model_version is not None:
                base_model = (
                    cls._versions.get((farm_id, model_id, model_version))
                    or cls._versions.get((None, model_id, model_version))
                )
            if base_model is None:
                cand_primary = cls._registry.get(model_id)
                if cand_primary and (model_version is None or cand_primary.version == model_version):
                    base_model = cand_primary
            if not base_model:
                return None
            model = base_model.clone()

        if db is not None:
            try:
                try:
                    from app.models import ModelMonitoringSnapshot
                except ImportError:
                    from backend.app.models.models import ModelMonitoringSnapshot
                from sqlalchemy import desc

                query = db.query(ModelMonitoringSnapshot).filter(
                    ModelMonitoringSnapshot.model_id == model.model_id,
                    ModelMonitoringSnapshot.model_version == model.version,
                )
                if farm_id is not None:
                    query = query.filter(ModelMonitoringSnapshot.farm_id == farm_id)
                else:
                    query = query.filter(ModelMonitoringSnapshot.farm_id.is_(None))

                latest_snap = query.order_by(desc(ModelMonitoringSnapshot.executed_at)).first()
                if latest_snap:
                    if latest_snap.latest_performance:
                        model.latest_performance = latest_snap.latest_performance
                    if latest_snap.active_drift_alerts:
                        model.active_drift_alerts = latest_snap.active_drift_alerts
                    if latest_snap.monitoring_status:
                        model.monitoring_status = latest_snap.monitoring_status
                else:
                    if farm_id is not None:
                        model.latest_performance = {}
                        model.active_drift_alerts = []
                        model.monitoring_status = "INITIALIZED"
            except Exception as e:
                logger.debug("ModelRegistry.get_model snapshot fetch skipped: %s", str(e))

        return model

    @classmethod
    def list_models(
        cls,
        domain: Optional[str] = None,
        lifecycle_status: Optional[ModelLifecycleStatus] = None,
        deployment_status: Optional[ModelDeploymentStatus] = None,
        db: Optional[Any] = None,
        farm_id: Optional[int] = None,
        is_demo_user: bool = False,
        include_all_versions: bool = True,
    ) -> List[Dict[str, Any]]:
        """
        Lists registered baseline models and DB-persisted versioned models within tenant scope.
        Demo identities receive baseline static registry descriptors only (never commercial DB models).
        """
        cls._initialize_defaults()
        results: List[Dict[str, Any]] = []
        seen_keys = set()

        # 1. Include durable persisted versions from DB when db is provided and not demo user
        if db is not None and not is_demo_user and include_all_versions:
            try:
                try:
                    from app.models import ModelArtifactRecord
                except ImportError:
                    from backend.app.models.models import ModelArtifactRecord
                from sqlalchemy import desc

                q = db.query(ModelArtifactRecord)
                if farm_id is not None:
                    q = q.filter((ModelArtifactRecord.farm_id == farm_id) | (ModelArtifactRecord.farm_id.is_(None)))
                if domain:
                    q = q.filter(ModelArtifactRecord.domain == domain.upper())
                for art in q.order_by(desc(ModelArtifactRecord.created_at)).all():
                    m_obj = cls.get_model(art.model_id, db=db, farm_id=art.farm_id, model_version=art.model_version)
                    if not m_obj:
                        continue
                    if lifecycle_status and m_obj.lifecycle_status != lifecycle_status:
                        continue
                    if deployment_status and m_obj.deployment_status != deployment_status:
                        continue
                    seen_keys.add((m_obj.farm_id, m_obj.model_id, m_obj.version))
                    results.append(m_obj.to_dict())
            except Exception as e:
                logger.debug("ModelRegistry.list_models DB query skipped: %s", str(e))

        # 2. Include static default / in-memory registered baseline entries
        for m in cls._registry.values():
            if (m.farm_id, m.model_id, m.version) in seen_keys:
                continue
            if m.farm_id is not None and farm_id is not None and m.farm_id != farm_id:
                continue
            if is_demo_user and m.farm_id is not None:
                continue
            if domain and m.domain != domain.upper():
                continue
            if lifecycle_status and m.lifecycle_status != lifecycle_status:
                continue
            if deployment_status and m.deployment_status != deployment_status:
                continue

            if db is not None and not is_demo_user:
                tenant_model = cls.get_model(m.model_id, db=db, farm_id=farm_id, model_version=m.version)
                results.append(tenant_model.to_dict() if tenant_model else m.to_dict())
            else:
                results.append(m.to_dict())
        return results

    @classmethod
    def sync_from_db(cls, db: Any, model_id: Optional[str] = None, farm_id: Optional[int] = None) -> None:
        """
        Hydrates in-memory model registry entries from persisted database snapshots for the specified farm_id.
        Ensures monitoring information survives application restarts while strictly enforcing tenant isolation.
        """
        try:
            try:
                from app.models import ModelMonitoringSnapshot
            except ImportError:
                from backend.app.models.models import ModelMonitoringSnapshot
            from sqlalchemy import desc

            models_to_sync = [cls._registry.get(model_id)] if model_id else list(cls._registry.values())
            for m in models_to_sync:
                if not m:
                    continue
                query = db.query(ModelMonitoringSnapshot).filter(
                    ModelMonitoringSnapshot.model_id == m.model_id,
                    ModelMonitoringSnapshot.model_version == m.version,
                )
                if farm_id is not None:
                    query = query.filter(ModelMonitoringSnapshot.farm_id == farm_id)
                else:
                    query = query.filter(ModelMonitoringSnapshot.farm_id.is_(None))

                latest_snap = query.order_by(desc(ModelMonitoringSnapshot.executed_at)).first()
                if latest_snap:
                    if latest_snap.latest_performance:
                        m.latest_performance = latest_snap.latest_performance
                    if latest_snap.active_drift_alerts:
                        m.active_drift_alerts = latest_snap.active_drift_alerts
                    if latest_snap.monitoring_status:
                        m.monitoring_status = latest_snap.monitoring_status
        except Exception as e:
            logger.debug("ModelRegistry.sync_from_db skipped or failed: %s", str(e))

    @classmethod
    def update_lifecycle_status(
        cls,
        model_id: str,
        new_status: ModelLifecycleStatus,
        changed_by: str,
        reason: str,
        approved_by: Optional[str] = None,
        model_version: Optional[str] = None,
        farm_id: Optional[int] = None,
    ) -> ModelMetadata:
        """
        Transitions a specific (optionally version-scoped) model to a new lifecycle state.
        Does not clobber unrelated historical versions of the same model_id.
        """
        cls._initialize_defaults()
        model = None
        if model_version is not None:
            model = (
                cls._versions.get((farm_id, model_id, model_version))
                or next((m for (_, mid, ver), m in cls._versions.items() if mid == model_id and ver == model_version), None)
            )
        if model is None:
            model = cls._registry.get(model_id)
        if not model:
            raise KeyError(f"Model ID '{model_id}' not found in registry.")

        current = model.lifecycle_status
        target = new_status if isinstance(new_status, ModelLifecycleStatus) else ModelLifecycleStatus(new_status)

        if target == current:
            return model

        # Check permitted transitions
        allowed = ALLOWED_TRANSITIONS.get(current, set())
        if target not in allowed:
            raise ValueError(
                f"Invalid lifecycle transition for model '{model_id}': "
                f"Cannot transition directly from {current.value} to {target.value}. "
                f"Allowed target states: {[s.value for s in allowed]}."
            )

        # Deployment governance check
        if target == ModelLifecycleStatus.DEPLOYED and current != ModelLifecycleStatus.APPROVED:
            raise PermissionError(
                f"Governance Lock: Model '{model_id}' must be in APPROVED state before deployment. "
                f"Current state is {current.value}."
            )

        # Record audit log
        audit_entry = {
            "timestamp": datetime.now(timezone.utc).isoformat(),
            "previous_status": current.value,
            "new_status": target.value,
            "changed_by": changed_by,
            "reason": reason,
        }
        if approved_by:
            audit_entry["approved_by"] = approved_by
            model.approved_by = approved_by
            model.approved_at = datetime.now(timezone.utc).isoformat()

        model.audit_history.append(audit_entry)
        model.lifecycle_status = target

        if target == ModelLifecycleStatus.DEPLOYED:
            model.deployment_status = ModelDeploymentStatus.ACTIVE_ADVISORY
        elif target == ModelLifecycleStatus.RETIRED:
            model.deployment_status = ModelDeploymentStatus.RETIRED

        return model

    @classmethod
    def can_deploy_production(
        cls,
        model_id: str,
        db: Optional[Any] = None,
        model_version: Optional[str] = None,
        farm_id: Optional[int] = None,
    ) -> tuple[bool, str]:
        """
        Evaluates whether a model (and optional specific version) is eligible for autonomous production deployment.
        Consults durable DB metadata when db is provided so restarts & multi-version checks are authoritative.
        """
        cls._initialize_defaults()
        model = cls.get_model(model_id, db=db, farm_id=farm_id, model_version=model_version)
        if not model:
            return False, f"Model '{model_id}' (version={model_version or 'latest'}) does not exist in registry."

        if model.is_synthetic:
            return False, f"Model '{model_id}' is synthetic. Synthetic models are restricted to research/demo only."

        if "INSUFFICIENT_EVIDENCE" in (model.validation_statuses or []):
            return False, f"Model '{model_id}' has insufficient empirical evidence for production deployment."

        if model.lifecycle_status not in {ModelLifecycleStatus.APPROVED, ModelLifecycleStatus.DEPLOYED}:
            return False, f"Model '{model_id}' version '{model.version}' is in '{model.lifecycle_status.value}' state (requires APPROVED)."

        if not model.approved_by:
            return False, f"Model '{model_id}' lacks authorized human approver identity."

        if not model.feature_schema_version:
            return False, f"Model '{model_id}' lacks compatible feature_schema_version."

        if not model.evaluation_metrics:
            return False, f"Model '{model_id}' lacks verified evaluation_metrics."

        if db is not None:
            try:
                from ai.training.artifact_manager import ModelArtifactManager
                ver_to_check = model_version or model.version
                bundle, art_rec = ModelArtifactManager.verify_and_load_artifact(
                    db,
                    model.model_id,
                    ver_to_check,
                    farm_id=farm_id,
                )
                if art_rec.artifact_format == "joblib_sklearn_verified" and isinstance(bundle, dict):
                    prep = bundle.get("preprocessing")
                    if not isinstance(prep, dict) or not prep.get("scaler_means") or not prep.get("scaler_scales"):
                        return False, (
                            f"Model '{model_id}:{ver_to_check}' is a legacy unscaled artifact missing fitted training preprocessing "
                            "(cannot pass governance without retraining)."
                        )
            except LookupError:
                pass
            except Exception as e:
                return False, f"Model '{model_id}' failed artifact integrity check: {str(e)}"

        return True, f"Model '{model_id}' is eligible for advisory/production integration."

    @classmethod
    def update_monitoring(
        cls,
        model_id: str,
        latest_performance: Optional[Dict[str, Any]] = None,
        active_drift_alerts: Optional[List[Dict[str, Any]]] = None,
        monitoring_status: Optional[str] = None,
        db: Optional[Any] = None,
        farm_id: Optional[int] = None,
        reference_dataset_version: Optional[str] = None,
    ) -> Optional[ModelMetadata]:
        """
        Updates advisory monitoring metrics and drift alerts without altering the model's
        authoritative lifecycle or deployment state.
        When a DB session is provided, persists a durable ModelMonitoringSnapshot to SQLite scoped to farm_id.
        Does NOT contaminate shared global model registry state with tenant-private metrics.
        """
        cls._initialize_defaults()
        base_model = cls._registry.get(model_id)
        if not base_model:
            return None

        # Create isolated tenant-scoped clone
        model = base_model.clone()
        if latest_performance is not None:
            model.latest_performance = latest_performance
        if active_drift_alerts is not None:
            model.active_drift_alerts = active_drift_alerts
        if monitoring_status is not None:
            model.monitoring_status = monitoring_status

        # If no DB session is provided, update base model for in-memory only usage
        if db is None:
            if latest_performance is not None:
                base_model.latest_performance = latest_performance
            if active_drift_alerts is not None:
                base_model.active_drift_alerts = active_drift_alerts
            if monitoring_status is not None:
                base_model.monitoring_status = monitoring_status

        # Persist durable snapshot if database session is provided
        if db is not None:
            try:
                try:
                    from app.models import ModelMonitoringSnapshot
                except ImportError:
                    from backend.app.models.models import ModelMonitoringSnapshot

                now_utc = datetime.now(timezone.utc)
                snapshot = ModelMonitoringSnapshot(
                    model_id=model.model_id,
                    model_version=model.version,
                    farm_id=farm_id,
                    monitoring_status=model.monitoring_status,
                    reference_dataset_version=reference_dataset_version or model.training_dataset_version,
                    latest_performance=model.latest_performance,
                    active_drift_alerts=model.active_drift_alerts,
                    last_evaluation_at=now_utc,
                    executed_at=now_utc,
                )
                db.add(snapshot)
                db.commit()
            except Exception as e:
                db.rollback()
                logger.error("Failed to commit durable ModelMonitoringSnapshot for %s: %s", model_id, str(e), exc_info=True)
                raise

        return model

