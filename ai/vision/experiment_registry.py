"""
AquaIntel — Phase 4D.5.2 Isolated Experiment & Governance Registry Integration
Reuses SQLAlchemy ORM models (DatasetVersionRecord, ModelArtifactRecord, ModelEvaluationRecord)
+ ModelRegistry inside an ISOLATED research SQLite DB so ./aquaintel.db is NEVER altered
and production deployment gates remain locked (can_deploy_production() == False).
"""

from __future__ import annotations

import uuid
from datetime import datetime, timezone
from pathlib import Path
from typing import Any, Dict

from sqlalchemy import create_engine
from sqlalchemy.orm import sessionmaker

from ai.registry.model_registry import (
    ModelDeploymentStatus,
    ModelLifecycleStatus,
    ModelMetadata,
    ModelRegistry,
)
from backend.app.database import Base
from backend.app.models.models import (
    DatasetVersionRecord,
    ModelArtifactRecord,
    ModelEvaluationRecord,
)

from .config import CANONICAL_CLASSES, GOVERNANCE_CLASSIFICATIONS, RESEARCH_DISCLAIMER


def register_cv_experiment_in_isolated_registry(
    *,
    db_path: Path,
    model_id: str,
    model_version: str,
    architecture: str,
    artifact_path: str,
    artifact_checksum: str,
    dataset_version_id: str,
    preprocessing_config: Dict[str, Any],
    training_config: Dict[str, Any],
    dependency_versions: Dict[str, str],
    validation_metrics: Dict[str, Any],
    dataset_checksum: str = "4e23027060c29e09ff3cf4ddf02d5bec7231915cbba97c38bbd435325686b5ab",
) -> Dict[str, Any]:
    """
    Registers the experimental CV research model cleanly into an isolated SQLite DB AND
    in-memory ModelRegistry with status=EXPERIMENTAL / OFFLINE and
    validation_statuses=RESEARCH_PROTOTYPE + INSUFFICIENT_EVIDENCE so
    ModelRegistry.can_deploy_production() strictly blocks deployment.
    """
    db_path = Path(db_path).resolve()
    db_path.parent.mkdir(parents=True, exist_ok=True)
    engine = create_engine(f"sqlite:///{db_path}", connect_args={"check_same_thread": False})
    Base.metadata.create_all(bind=engine)
    SessionLocal = sessionmaker(autocommit=False, autoflush=False, bind=engine)

    with SessionLocal() as db:
        # Ensure referenced immutable DatasetVersionRecord exists in isolated DB
        ds_rec = db.query(DatasetVersionRecord).filter(
            DatasetVersionRecord.version_id == dataset_version_id
        ).first()
        if ds_rec is None:
            ds_rec = DatasetVersionRecord(
                version_id=dataset_version_id,
                scope_key="global",
                dataset_id="AQUAINTEL-DS-DISEASE-IMAGES-V1",
                dataset_name="AquaIntel Curated Real Prawn Disease Image Foundation v1",
                domain="DISEASE_IMAGE_CV",
                version="1.0.0",
                source="Mendeley Data (TigerShrimpBD v1 + ShrimpDiseaseImageBD v3)",
                source_reference="10.17632/9dj4sk5d55.1; 10.17632/jhrtdj9txm.3",
                license="CC BY 4.0",
                species="Penaeus monodon; UNKNOWN_SPECIES",
                collection_methodology="Smartphone RGB visual-sign dataset (non-PCR)",
                feature_schema_version="1.0.0",
                label_schema_version="1.0.0",
                sample_count=2148,
                provenance_classification="RESEARCH_DATA",
                is_synthetic=False,
                source_checksum=dataset_checksum,
                output_checksum=dataset_checksum,
                data_quality_status="VALIDATED_WITH_DOMAIN_GAPS",
                approval_status="APPROVED_RESEARCH_FOUNDATION",
                training_eligible=True,
                is_immutable=True,
                creator_identity="phase_4d5_1_pipeline",
            )
            db.add(ds_rec)
            db.flush()

        eval_id = f"EV-CV-{uuid.uuid4().hex[:10].upper()}"
        ev_rec = ModelEvaluationRecord(
            evaluation_id=eval_id,
            model_id=model_id,
            model_version=model_version,
            domain="DISEASE_IMAGE_CV",
            farm_id=None,
            dataset_version_id=dataset_version_id,
            feature_schema_version="1.0.0-cv-rgb-224",
            sample_count=int(validation_metrics.get("sample_count", 0)),
            provenance="RESEARCH_DATA",
            is_synthetic=False,
            metrics=validation_metrics,
            baseline_comparison={"note": "Benchmarked against majority, stratified random, and RGB/HSV histogram baselines"},
            uncertainty_evaluation={"calibration_status": "UNCALIBRATED_EXPERIMENTAL_PROBABILITIES"},
            safety_metrics={"can_control_actuators": False, "can_deploy_production": False},
            known_limitations=[
                "ZERO_VERIFIED_LITOPENAEUS_VANNAMEI_IMAGES",
                "ZERO_PCR_OR_HISTOPATHOLOGY_LAB_CONFIRMATION",
                "BANGLADESH_SOURCE_CONFOUNDING_AND_TRAY_SHORTCUT_RISK",
                *GOVERNANCE_CLASSIFICATIONS,
            ],
            calibration_status="UNCALIBRATED_EXPERIMENTAL_PROBABILITIES",
            evaluated_by="phase_4d5_2_research_pipeline",
        )
        db.add(ev_rec)
        db.flush()

        existing = db.query(ModelArtifactRecord).filter(
            ModelArtifactRecord.scope_key == "global",
            ModelArtifactRecord.model_id == model_id,
            ModelArtifactRecord.model_version == model_version,
        ).first()
        if existing is None:
            art_rec = ModelArtifactRecord(
                artifact_id=f"ART-CV-{uuid.uuid4().hex[:10].upper()}",
                scope_key="global",
                model_id=model_id,
                model_version=model_version,
                domain="DISEASE_IMAGE_CV",
                farm_id=None,
                artifact_location=artifact_path,
                artifact_format="safetensors_vision_research",
                artifact_checksum=artifact_checksum,
                dataset_version_id=dataset_version_id,
                feature_schema_version="1.0.0-cv-rgb-224",
                preprocessing_config=preprocessing_config,
                training_config=training_config,
                evaluation_id=eval_id,
                dependency_versions=dependency_versions,
                training_job_id=None,
                is_synthetic=False,
                approval_status="EXPERIMENTAL",
                created_at=datetime.now(timezone.utc),
            )
            db.add(art_rec)
        db.commit()

        meta = ModelMetadata(
            model_id=model_id,
            model_name="AquaIntel Research Prawn Disease CV Prototype",
            domain="DISEASE_IMAGE_CV",
            version=model_version,
            algorithm=f"{architecture} (PyTorch Transfer Learning Prototype)",
            training_dataset_version=dataset_version_id,
            feature_schema_version="1.0.0-cv-rgb-224",
            lifecycle_status=ModelLifecycleStatus.EXPERIMENTAL,
            deployment_status=ModelDeploymentStatus.OFFLINE,
            evaluation_metrics=validation_metrics,
            validation_strategy="Frozen Phase 4D.5.1 group-aware validation split (n=325); test split untouched",
            artifact_path=artifact_path,
            is_synthetic=False,
            target_species="Penaeus monodon / UNKNOWN_SPECIES (Litopenaeus vannamei UNVALIDATED)",
            input_features=["224x224_RGB_LETTERBOX_IMAGE"],
            output_classes_or_targets=CANONICAL_CLASSES,
            clinical_or_safety_disclaimer=RESEARCH_DISCLAIMER,
            governance_notes="; ".join(GOVERNANCE_CLASSIFICATIONS),
            validation_statuses=["INSUFFICIENT_EVIDENCE", *GOVERNANCE_CLASSIFICATIONS],
        )
        ModelRegistry.register_model(meta)
        can_deploy, reason = ModelRegistry.can_deploy_production(model_id, db=db, model_version=model_version)

    return {
        "registry_db_path": str(db_path),
        "model_id": model_id,
        "model_version": model_version,
        "evaluation_id": eval_id,
        "lifecycle_status": "EXPERIMENTAL",
        "deployment_status": "OFFLINE",
        "can_deploy_production": bool(can_deploy),
        "gate_reason": reason,
    }
