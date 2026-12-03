"""
AquaIntel — Dataset Versioning, Provenance & Data-Quality Registry
Tracks dataset identifier, provenance, licensing, collection methods, feature schemas,
missingness statistics, class balances, checksums, and quality auditing reports.
Prevents unreviewed combination of disparate datasets and flags synthetic fixtures.
"""

import hashlib
import json
from datetime import datetime, timezone
from pathlib import Path
from typing import Dict, Any, List, Optional


REPO_ROOT = Path(__file__).resolve().parent.parent.parent


class DatasetMetadata:
    """Metadata container for managed datasets."""

    def __init__(
        self,
        dataset_id: str,
        dataset_name: str,
        domain: str,
        version: str,
        source_and_provenance: str,
        license_or_usage: str,
        collection_method: str,
        is_synthetic: bool,
        file_path: Optional[str] = None,
        total_samples: int = 0,
        feature_definitions: Optional[Dict[str, str]] = None,
        label_definitions: Optional[Dict[str, str]] = None,
        parameter_units: Optional[Dict[str, str]] = None,
        missing_value_stats: Optional[Dict[str, Any]] = None,
        duplicate_stats: Optional[Dict[str, Any]] = None,
        class_distribution: Optional[Dict[str, int]] = None,
        sha256_checksum: Optional[str] = None,
        quality_report_ref: Optional[str] = None,
        compatibility_constraints: Optional[List[str]] = None,
        target_species: str = "Litopenaeus vannamei",
    ):
        self.dataset_id = dataset_id
        self.dataset_name = dataset_name
        self.domain = domain.upper()
        self.version = version
        self.source_and_provenance = source_and_provenance
        self.license_or_usage = license_or_usage
        self.collection_method = collection_method
        self.is_synthetic = is_synthetic
        self.file_path = file_path
        self.total_samples = total_samples
        self.feature_definitions = feature_definitions or {}
        self.label_definitions = label_definitions or {}
        self.parameter_units = parameter_units or {}
        self.missing_value_stats = missing_value_stats or {}
        self.duplicate_stats = duplicate_stats or {}
        self.class_distribution = class_distribution or {}
        self.sha256_checksum = sha256_checksum or self._compute_checksum(file_path)
        self.quality_report_ref = quality_report_ref
        self.compatibility_constraints = compatibility_constraints or []
        self.target_species = target_species
        self.registered_at = datetime.now(timezone.utc).isoformat()

    @staticmethod
    def _compute_checksum(path_str: Optional[str]) -> str:
        if not path_str:
            return "N/A"
        full_path = REPO_ROOT / path_str
        if not full_path.exists():
            return "FILE_NOT_FOUND"
        sha256 = hashlib.sha256()
        with open(full_path, "rb") as f:
            for chunk in iter(lambda: f.read(65536), b""):
                sha256.update(chunk)
        return sha256.hexdigest()

    def to_dict(self) -> Dict[str, Any]:
        return {
            "dataset_id": self.dataset_id,
            "dataset_name": self.dataset_name,
            "domain": self.domain,
            "version": self.version,
            "source_and_provenance": self.source_and_provenance,
            "license_or_usage": self.license_or_usage,
            "collection_method": self.collection_method,
            "is_synthetic": self.is_synthetic,
            "file_path": self.file_path,
            "total_samples": self.total_samples,
            "sha256_checksum": self.sha256_checksum,
            "parameter_units": self.parameter_units,
            "feature_definitions": self.feature_definitions,
            "label_definitions": self.label_definitions,
            "missing_value_stats": self.missing_value_stats,
            "duplicate_stats": self.duplicate_stats,
            "class_distribution": self.class_distribution,
            "quality_report_ref": self.quality_report_ref,
            "compatibility_constraints": self.compatibility_constraints,
            "target_species": self.target_species,
            "registered_at": self.registered_at,
        }


class DatasetRegistry:
    """Central dataset registry tracking all verified, demonstration, and immutable versioned datasets."""

    _registry: Dict[str, DatasetMetadata] = {}
    _versions: Dict[str, Dict[str, DatasetMetadata]] = {}
    _initialized = False

    @classmethod
    def _initialize_defaults(cls):
        if cls._initialized:
            return

        # 1. Synthetic Disease Demonstration Fixture (1,200 rows)
        cls.register_dataset(
            DatasetMetadata(
                dataset_id="AQUAINTEL-DS-SYNTH-DISEASE-V1",
                dataset_name="Multi-Pathogen Synthetic Demonstration Dataset",
                domain="DISEASE_RISK",
                version="1.0.0-synthetic",
                source_and_provenance="Procedural generator modeling 7 pathology stress profiles for Litopenaeus vannamei",
                license_or_usage="Internal Testing & Synthetic Demo Use Only (NOT VALIDATED FOR CLINICAL DECISION-MAKING)",
                collection_method="Synthetic mathematical simulation of stressor interactions",
                is_synthetic=True,
                file_path="ai/data/disease/raw/synthetic_demo_data_NOT_FOR_VALIDATED_TRAINING.csv",
                total_samples=1200,
                parameter_units={
                    "temperature_c": "°C",
                    "do_mg_l": "mg/L",
                    "ph": "pH units",
                    "salinity_ppt": "ppt",
                    "tan_mg_l": "mg/L",
                    "unionized_nh3_mg_l": "mg/L",
                    "turbidity_ntu": "NTU",
                    "water_level_m": "m",
                    "estimated_biomass_kg": "kg",
                    "feed_kg_last_24h": "kg",
                    "mortality_count_24h": "shrimp/24h",
                },
                feature_definitions={
                    "culture_day": "Days since post-larvae stocking (DOC)",
                    "temperature_c": "Pond water temperature",
                    "do_mg_l": "Dissolved oxygen concentration",
                    "ph": "Water acidity/alkalinity balance",
                    "salinity_ppt": "Brackish salt concentration",
                    "tan_mg_l": "Total Ammonia Nitrogen",
                    "unionized_nh3_mg_l": "Toxic un-ionized ammonia fraction",
                    "turbidity_ntu": "Nephelometric Turbidity Units (optical clarity)",
                    "water_level_m": "Pond water column depth",
                    "estimated_biomass_kg": "Standing shrimp biomass",
                    "feed_kg_last_24h": "Total feed dispensed in prior 24 hours",
                    "mortality_count_24h": "Observed dead shrimp in check trays / pond perimeter",
                    "abnormal_behavior_observed": "Binary flag (1=lethargy/crawling on dyke, 0=normal)",
                    "feeding_response": "Qualitative check tray response (NORMAL, REDUCED, ABNORMAL, UNKNOWN)",
                },
                label_definitions={
                    "HEALTHY": "Nominal physiological balance, normal gut fullness, active feeding",
                    "WSSV": "White Spot Syndrome Virus vulnerability / thermal drop stress profile",
                    "VIBRIOSIS": "Vibrio harveyi / parahaemolyticus bacterial proliferation profile",
                    "AHPND_EMS": "Acute Hepatopancreatic Necrosis Disease / PirA/PirB toxin profile",
                    "BLACK_GILL": "Melanized gill necrosis from organic sludge / chronic ammonia stress",
                    "EHP": "Enterocytozoon hepatopenaei microsporidian chronic growth retardation",
                    "MIXED_OR_UNRESOLVED": "Multiple conflicting stress indicators without single dominant pathology",
                },
                missing_value_stats={
                    "do_mg_l": {"missing_count": 149, "missing_pct": 12.4},
                    "ph": {"missing_count": 84, "missing_pct": 7.0},
                    "tan_mg_l": {"missing_count": 120, "missing_pct": 10.0},
                },
                duplicate_stats={"exact_duplicates": 0, "duplicate_timestamps_per_pond": 0},
                class_distribution={
                    "HEALTHY": 615,
                    "WSSV": 175,
                    "AHPND_EMS": 120,
                    "VIBRIOSIS": 120,
                    "BLACK_GILL": 75,
                    "MIXED_OR_UNRESOLVED": 50,
                    "EHP": 45,
                },
                quality_report_ref="ai/data/disease/reports/data_quality_report.json",
                compatibility_constraints=[
                    "MUST NOT be combined with real PCR laboratory datasets without explicit synthetic indicator columns.",
                    "MUST NOT be cited as evidence of commercial field diagnostic efficacy.",
                ]
            )
        )

        # 2. Disease Pathology Reference Table
        cls.register_dataset(
            DatasetMetadata(
                dataset_id="AQUAINTEL-DS-DISEASE-REF-V1",
                dataset_name="Shrimp Pathology & Environmental Threshold Reference Matrix",
                domain="DISEASE_RISK",
                version="1.0.0",
                source_and_provenance="Peer-reviewed aquaculture pathology literature (FAO, NACA, OIE diagnostic manuals)",
                license_or_usage="Open Academic / Agricultural Reference",
                collection_method="Literature synthesis and physiological threshold curation",
                is_synthetic=False,
                file_path="ai/data/disease/raw/disease_reference.csv",
                total_samples=7,
                target_species="Litopenaeus vannamei",
                compatibility_constraints=["Universal reference table for environmental stress correlation."]
            )
        )

        # 3. Real Farm Data Collection Template
        cls.register_dataset(
            DatasetMetadata(
                dataset_id="AQUAINTEL-DS-REAL-TEMPLATE-V1",
                dataset_name="Standardized Real Farm Observation & PCR Ingestion Schema",
                domain="FARM_RECORDS",
                version="1.0.0",
                source_and_provenance="AquaIntel Standard Data Architecture for Field Partner Ingestion",
                license_or_usage="AquaIntel Proprietary Schema Specification",
                collection_method="Standardized CSV template for partner farm field technicians",
                is_synthetic=False,
                file_path="ai/data/disease/raw/real_farm_data_template.csv",
                total_samples=0,
                compatibility_constraints=["Template schema for Phase 5 real-world clinical data collection."]
            )
        )

        cls._initialized = True

    @classmethod
    def register_dataset(cls, dataset: DatasetMetadata) -> DatasetMetadata:
        """Registers a dataset in the registry."""
        cls._registry[dataset.dataset_id] = dataset
        cls._versions.setdefault(dataset.dataset_id, {})[dataset.version] = dataset
        return dataset

    @classmethod
    def register_versioned_dataset(
        cls,
        dataset: DatasetMetadata,
        version_record: Optional[Any] = None,
    ) -> DatasetMetadata:
        """
        Registers an immutable dataset version in the registry with tenant-aware scoping.
        Refuses silent overwriting if the exact (scope, dataset_id, version) already exists
        with a different checksum.
        """
        cls._initialize_defaults()
        farm_scope = getattr(version_record, "farm_id", None) if version_record is not None else None
        scope_key = getattr(version_record, "scope_key", None) or (f"farm:{farm_scope}" if farm_scope is not None else "global")
        scoped_ds_key = f"{scope_key}::{dataset.dataset_id}"
        existing_versions = cls._versions.setdefault(scoped_ds_key, {})
        if dataset.version in existing_versions:
            prev = existing_versions[dataset.version]
            if prev.sha256_checksum != dataset.sha256_checksum:
                raise ValueError(
                    f"Immutability violation: Dataset '{dataset.dataset_id}' version '{dataset.version}' "
                    f"already exists in scope '{scope_key}' with checksum {prev.sha256_checksum}."
                )
            return prev

        existing_versions[dataset.version] = dataset
        # Update pointer to latest registered global dataset unless synthetic trying to shadow real dataset
        if scope_key == "global" and (
            dataset.dataset_id not in cls._registry
            or (not dataset.is_synthetic or cls._registry[dataset.dataset_id].is_synthetic)
        ):
            cls._registry[dataset.dataset_id] = dataset
        return dataset

    @classmethod
    def list_dataset_versions(
        cls,
        dataset_id: str,
        db: Optional[Any] = None,
        farm_id: Optional[int] = None,
        is_demo_user: bool = False,
    ) -> List[Dict[str, Any]]:
        """Lists immutable versions of a dataset from DB (tenant-scoped) and in-memory registry."""
        cls._initialize_defaults()
        results: List[Dict[str, Any]] = []
        seen_keys = set()

        if db is not None and not is_demo_user:
            try:
                try:
                    from app.models import DatasetVersionRecord
                except ImportError:
                    from backend.app.models.models import DatasetVersionRecord
                query = db.query(DatasetVersionRecord).filter(DatasetVersionRecord.dataset_id == dataset_id)
                if farm_id is not None:
                    query = query.filter(
                        (DatasetVersionRecord.farm_id == farm_id) | (DatasetVersionRecord.farm_id.is_(None))
                    )
                for rec in query.order_by(DatasetVersionRecord.created_at.desc()).all():
                    seen_keys.add(f"{rec.scope_key}:{rec.version}")
                    results.append({
                        "version_id": rec.version_id,
                        "scope_key": rec.scope_key,
                        "dataset_id": rec.dataset_id,
                        "dataset_name": rec.dataset_name,
                        "domain": rec.domain,
                        "version": rec.version,
                        "parent_version": rec.parent_version,
                        "farm_id": rec.farm_id,
                        "pond_id": rec.pond_id,
                        "source": rec.source,
                        "license": rec.license,
                        "species": rec.species,
                        "sample_count": rec.sample_count,
                        "provenance_classification": rec.provenance_classification,
                        "is_synthetic": rec.is_synthetic,
                        "source_checksum": rec.source_checksum,
                        "output_checksum": rec.output_checksum,
                        "feature_schema_version": rec.feature_schema_version,
                        "label_schema_version": rec.label_schema_version,
                        "data_quality_status": rec.data_quality_status,
                        "approval_status": rec.approval_status,
                        "training_eligible": rec.training_eligible,
                        "is_immutable": rec.is_immutable,
                        "creator_identity": rec.creator_identity,
                        "created_at": rec.created_at.isoformat() if rec.created_at else None,
                    })
            except Exception:
                pass

        for ver, meta in cls._versions.get(dataset_id, {}).items():
            if f"global:{ver}" not in seen_keys:
                results.append(meta.to_dict())
        return results

    @classmethod
    def get_dataset(cls, dataset_id: str) -> Optional[DatasetMetadata]:
        """Retrieves a dataset by ID."""
        cls._initialize_defaults()
        return cls._registry.get(dataset_id)

    @classmethod
    def list_datasets(
        cls,
        domain: Optional[str] = None,
        is_synthetic: Optional[bool] = None
    ) -> List[Dict[str, Any]]:
        """Lists registered datasets with optional domain and synthetic filters."""
        cls._initialize_defaults()
        results = []
        for ds in cls._registry.values():
            if domain and ds.domain != domain.upper():
                continue
            if is_synthetic is not None and ds.is_synthetic != is_synthetic:
                continue
            results.append(ds.to_dict())
        return results
