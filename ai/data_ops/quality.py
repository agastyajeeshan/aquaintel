"""
AquaIntel — Structural & Scientific Data Quality Engine
Validates schema compatibility, types, missingness, timestamps, duplicates, units,
and aquaculture scientific bounds for Litopenaeus vannamei.

Critically distinguishes physically impossible sensor faults from genuine
dangerous environmental stress conditions (hypoxia, toxic ammonia spikes, thermal shock),
preserving extreme true stress events rather than stripping them as outliers.
"""

import uuid
from datetime import datetime, timezone
from pathlib import Path
from typing import Dict, Any, List, Optional, Tuple

import numpy as np
import pandas as pd

try:
    from app.models import DatasetVersionRecord, DatasetQualityReportRecord
    from app.core.water_chemistry import (
        TEMP_MIN_C, TEMP_MAX_C, PH_MIN, PH_MAX, SALINITY_MIN_PPT, SALINITY_MAX_PPT, TAN_MIN_MG_L, TAN_MAX_MG_L,
        AMMONIA_CRITICAL_THRESHOLD,
    )
    from app.core.actuator_safety import ActuatorSafetyGate
except ImportError:
    from backend.app.models.models import DatasetVersionRecord, DatasetQualityReportRecord
    from backend.app.core.water_chemistry import (
        TEMP_MIN_C, TEMP_MAX_C, PH_MIN, PH_MAX, SALINITY_MIN_PPT, SALINITY_MAX_PPT, TAN_MIN_MG_L, TAN_MAX_MG_L,
        AMMONIA_CRITICAL_THRESHOLD,
    )
    from backend.app.core.actuator_safety import ActuatorSafetyGate

from .ingestion import DatasetIngestionEngine, REPO_ROOT


# Physically possible measurement limits (beyond these -> sensor malfunction / corrupt entry)
PHYSICAL_POSSIBLE_BOUNDS: Dict[str, Tuple[float, float]] = {
    "do_mg_l": (0.0, 25.0),
    "do": (0.0, 25.0),
    "dissolved_oxygen": (0.0, 25.0),
    "temperature_c": (TEMP_MIN_C, TEMP_MAX_C),
    "temperature": (TEMP_MIN_C, TEMP_MAX_C),
    "water_temp_c": (TEMP_MIN_C, TEMP_MAX_C),
    "ph": (PH_MIN, PH_MAX),
    "salinity_ppt": (SALINITY_MIN_PPT, SALINITY_MAX_PPT),
    "salinity": (SALINITY_MIN_PPT, SALINITY_MAX_PPT),
    "tan_mg_l": (TAN_MIN_MG_L, TAN_MAX_MG_L),
    "ammonia": (TAN_MIN_MG_L, TAN_MAX_MG_L),
    "unionized_nh3_mg_l": (0.0, 5.0),
    "nitrite_mg_l": (0.0, 20.0),
    "alkalinity_mg_l": (10.0, 500.0),
    "turbidity_ntu": (0.0, 500.0),
    "turbidity": (0.0, 500.0),
    "water_level_m": (0.05, 4.0),
    "water_level": (0.05, 4.0),
    "abw_g": (0.001, 120.0),
    "observed_abw_g": (0.001, 120.0),
    "biomass_kg": (0.0, 50000.0),
    "estimated_biomass_kg": (0.0, 50000.0),
    "survival_rate_pct": (0.0, 100.0),
    "stocking_density": (1.0, 500.0),
    "feed_kg": (0.0, 5000.0),
    "feed_kg_last_24h": (0.0, 5000.0),
    "recommended_feed_kg": (0.0, 5000.0),
    "mortality_count_24h": (0.0, 500000.0),
    "culture_day": (0.0, 365.0),
    "doc": (0.0, 365.0),
}

# Genuine hazardous biological stress ranges (must be PRESERVED as valid crisis data!)
DANGEROUS_STRESS_ZONES: Dict[str, Dict[str, float]] = {
    "do_mg_l": {"low_critical": 3.2, "high_warning": 14.0},
    "do": {"low_critical": 3.2, "high_warning": 14.0},
    "temperature_c": {"low_critical": 22.0, "high_critical": 34.0},
    "temperature": {"low_critical": 22.0, "high_critical": 34.0},
    "ph": {"low_critical": 6.8, "high_critical": 9.2},
    "unionized_nh3_mg_l": {"high_critical": AMMONIA_CRITICAL_THRESHOLD},
    "tan_mg_l": {"high_critical": 0.5},
}

UNIT_CANONICAL_MAP: Dict[str, Tuple[str, float]] = {
    # unit_lowercase: (canonical_unit, multiplier)
    "mg/l": ("mg/L", 1.0),
    "ppm": ("mg/L", 1.0),
    "ug/l": ("mg/L", 0.001),
    "c": ("°C", 1.0),
    "°c": ("°C", 1.0),
    "celsius": ("°C", 1.0),
    "ppt": ("ppt", 1.0),
    "g/kg": ("ppt", 1.0),
    "psu": ("ppt", 1.0),
    "g/l": ("ppt", 1.0),
    "ph": ("pH", 1.0),
    "ph units": ("pH", 1.0),
    "ntu": ("NTU", 1.0),
    "m": ("m", 1.0),
    "cm": ("m", 0.01),
    "g": ("g", 1.0),
    "kg": ("kg", 1.0),
}

UNIT_CONVERSION_METADATA: Dict[str, Dict[str, Any]] = {
    "ppt": {"method": "identity_mass_fraction", "assumptions": "Mass-based parts per thousand (‰).", "exact_mass_fraction": True},
    "g/kg": {"method": "exact_mass_fraction", "assumptions": "1 g/kg equals 1 part per thousand (ppt) by mass exactly.", "exact_mass_fraction": True},
    "psu": {"method": "pss78_to_ppt_convention", "assumptions": "PSS-78 practical salinity treated numerically equivalent (~1:1) to ppt in aquaculture pond brackets (0-45 ppt); density difference omitted.", "exact_mass_fraction": False},
    "g/l": {"method": "volumetric_to_mass_approx", "assumptions": "Assumes brackish pond water density ~1.0 kg/L; volumetric g/L differs slightly from mass-based g/kg at higher salinity/temperature.", "exact_mass_fraction": False},
    "ug/l": {"method": "metric_prefix_scale", "assumptions": "1 ug/L = 0.001 mg/L.", "exact_mass_fraction": True},
}

DOMAIN_REQUIRED_COLUMNS: Dict[str, List[str]] = {
    "WATER_QUALITY": ["timestamp_utc"],
    "DISEASE_RISK": ["disease_label"],
    "SMART_FEEDING": ["doc"],
    "GROWTH_BIOMASS": ["doc"],
    "BIOMASS_ESTIMATION": ["biomass_kg"],
    "DISEASE_IMAGE_CLASSIFICATION": ["image_path", "disease_label"],
    "ANOMALY_DETECTION": [],
}

VALID_DISEASE_CATEGORIES = {
    "HEALTHY", "WSSV", "VIBRIOSIS", "AHPND_EMS", "BLACK_GILL",
    "EHP", "MIXED_OR_UNRESOLVED", "YHV", "TSV", "IHHNV", "IMNV",
    "WHITE_FECES", "LOOSE_SHELL",
}


class DataQualityEngine:
    """
    Executes structural and scientific validation on DatasetVersionRecord artifacts
    and optionally persists a cleaned immutable child version.
    """

    @classmethod
    def validate_dataframe(
        cls,
        df: pd.DataFrame,
        domain: str,
        measurement_units: Optional[Dict[str, str]] = None,
        label_column: Optional[str] = None,
        timestamp_column: Optional[str] = None,
        id_column: Optional[str] = None,
        is_synthetic: bool = False,
        metadata_fields: Optional[Dict[str, Any]] = None,
    ) -> Tuple[Dict[str, Any], pd.DataFrame]:
        """
        Audits structural and scientific quality of a DataFrame.
        Returns (report_dict, cleaned_df_copy). Never mutates caller's DataFrame.
        """
        dom = domain.upper().strip()
        work_df = df.copy()
        total_samples = int(len(work_df))
        rejection_reasons: List[str] = []
        leakage_warnings: List[str] = []

        # 1. Required columns check
        required_cols = DOMAIN_REQUIRED_COLUMNS.get(dom, [])
        missing_req = [c for c in required_cols if c not in work_df.columns]
        if missing_req:
            rejection_reasons.append(f"Missing required columns for {dom}: {missing_req}")

        # 2. Label column validation
        lbl_col = label_column
        if not lbl_col:
            for cand in ["disease_label", "target", "label", "observed_abw_g", "do_mg_l", "do"]:
                if cand in work_df.columns:
                    lbl_col = cand
                    break

        missing_label_count = 0
        unsupported_cat_count = 0
        class_distribution: Dict[str, int] = {}
        if lbl_col and lbl_col in work_df.columns:
            missing_label_count = int(work_df[lbl_col].isnull().sum())
            if missing_label_count > 0:
                rejection_reasons.append(f"Label column '{lbl_col}' has {missing_label_count} missing values.")

            if dom in {"DISEASE_RISK", "DISEASE_IMAGE_CLASSIFICATION"}:
                non_null_lbls = work_df[lbl_col].dropna().astype(str).str.upper().str.strip()
                class_distribution = non_null_lbls.value_counts().to_dict()
                unsupported = [c for c in class_distribution.keys() if c not in VALID_DISEASE_CATEGORIES]
                if unsupported:
                    unsupported_cat_count = sum(class_distribution[c] for c in unsupported)
                    rejection_reasons.append(f"Unsupported disease categories found: {unsupported}")

        # 3. Timestamp validation
        ts_col = timestamp_column
        if not ts_col:
            for cand in ["timestamp_utc", "timestamp", "observed_at", "created_at"]:
                if cand in work_df.columns:
                    ts_col = cand
                    break
        invalid_timestamps = 0
        if ts_col and ts_col in work_df.columns:
            parsed_ts = pd.to_datetime(work_df[ts_col], errors="coerce", utc=True)
            invalid_timestamps = int(parsed_ts.isnull().sum() - work_df[ts_col].isnull().sum())
            # Also count nulls in timestamp if timestamp is required
            if ts_col in required_cols:
                invalid_timestamps += int(work_df[ts_col].isnull().sum())
            if invalid_timestamps > 0:
                rejection_reasons.append(f"Invalid or unparseable timestamps in '{ts_col}': {invalid_timestamps} rows.")

        # 4. Duplicate records & ID checks
        exact_duplicates = int(work_df.duplicated().sum())
        id_col = id_column or ("record_id" if "record_id" in work_df.columns else None)
        duplicate_ids = 0
        invalid_ids = 0
        if id_col and id_col in work_df.columns:
            invalid_ids = int(work_df[id_col].isnull().sum() + (work_df[id_col].astype(str).str.strip() == "").sum())
            duplicate_ids = int(work_df[id_col].dropna().duplicated().sum())
        if exact_duplicates > 0:
            rejection_reasons.append(f"Duplicate rows detected: {exact_duplicates}")
        if duplicate_ids > 0:
            rejection_reasons.append(f"Duplicate identifiers in '{id_col}': {duplicate_ids}")
        if invalid_ids > 0:
            rejection_reasons.append(f"Null/empty identifiers in '{id_col}': {invalid_ids}")

        # 5. Missingness statistics
        missing_value_stats: Dict[str, Any] = {}
        for col in work_df.columns:
            n_miss = int(work_df[col].isnull().sum())
            if n_miss > 0:
                missing_value_stats[col] = {
                    "missing_count": n_miss,
                    "missing_pct": round((n_miss / max(1, total_samples)) * 100.0, 2),
                }

        # 6. Unit conversions & summaries (preserving original values & conversion provenance)
        unit_conversion_summary: Dict[str, Any] = {}
        if measurement_units:
            for param, unit_str in measurement_units.items():
                u_norm = str(unit_str).strip().lower()
                if u_norm in UNIT_CANONICAL_MAP:
                    canon_unit, mult = UNIT_CANONICAL_MAP[u_norm]
                    meta_info = UNIT_CONVERSION_METADATA.get(
                        u_norm,
                        {"method": "identity_or_metric_scale", "assumptions": "Standard SI equivalence.", "exact_mass_fraction": True},
                    )
                    orig_samples = (
                        work_df[param].dropna().head(3).tolist()
                        if param in work_df.columns
                        else []
                    )
                    if mult != 1.0 and param in work_df.columns:
                        numeric_s = pd.to_numeric(work_df[param], errors="coerce")
                        work_df[param] = numeric_s * mult
                    unit_conversion_summary[param] = {
                        "original_unit": unit_str,
                        "from_unit": unit_str,
                        "original_sample_values": orig_samples,
                        "normalized_unit": canon_unit,
                        "to_unit": canon_unit,
                        "multiplier": mult,
                        "converted": bool(mult != 1.0 or u_norm != canon_unit.lower()),
                        "conversion_method": meta_info["method"],
                        "assumptions": meta_info["assumptions"],
                        "exact_mass_fraction": meta_info["exact_mass_fraction"],
                    }
                else:
                    rejection_reasons.append(f"Unsupported measurement unit '{unit_str}' for parameter '{param}'.")
                    unit_conversion_summary[param] = {
                        "original_unit": unit_str,
                        "from_unit": unit_str,
                        "normalized_unit": "UNSUPPORTED",
                        "to_unit": "UNSUPPORTED",
                        "converted": False,
                        "conversion_method": "UNSUPPORTED_UNIT",
                        "assumptions": "Unit not in verified AquaIntel unit map; rejected safely.",
                    }

        # 7. Scientific & Physical Bound Validation + Preserving Genuine Extreme Stress
        row_invalid_mask = pd.Series(False, index=work_df.index)
        if missing_req:
            row_invalid_mask[:] = True

        feature_distribution: Dict[str, Any] = {}
        impossible_violations: Dict[str, Any] = {}
        scientific_stress_mask = pd.Series(False, index=work_df.index)

        for col in work_df.columns:
            col_key = col.lower().strip()
            if col_key in PHYSICAL_POSSIBLE_BOUNDS:
                lo, hi = PHYSICAL_POSSIBLE_BOUNDS[col_key]
                num_series = pd.to_numeric(work_df[col], errors="coerce")
                # Non-numeric entries where numeric expected
                non_null_raw = work_df[col].notnull()
                bad_type = non_null_raw & num_series.isnull()
                bad_range = num_series.notnull() & ((num_series < lo) | (num_series > hi))
                bad_col_mask = bad_type | bad_range

                if bad_col_mask.any():
                    row_invalid_mask = row_invalid_mask | bad_col_mask
                    impossible_violations[col] = {
                        "invalid_count": int(bad_col_mask.sum()),
                        "physical_bounds": [lo, hi],
                        "sample_values": [str(x) for x in work_df.loc[bad_col_mask, col].head(3).tolist()],
                    }

                valid_nums = num_series[~bad_col_mask].dropna()
                if len(valid_nums) > 0:
                    feature_distribution[col] = {
                        "count": int(len(valid_nums)),
                        "min": round(float(valid_nums.min()), 4),
                        "mean": round(float(valid_nums.mean()), 4),
                        "std": round(float(valid_nums.std(ddof=1)), 4) if len(valid_nums) > 1 else 0.0,
                        "median": round(float(valid_nums.median()), 4),
                        "max": round(float(valid_nums.max()), 4),
                    }

                # Check genuine stress zones (VALID records, NOT flagged as outliers/invalid!)
                if col_key in DANGEROUS_STRESS_ZONES:
                    sz = DANGEROUS_STRESS_ZONES[col_key]
                    if "low_critical" in sz:
                        scientific_stress_mask = scientific_stress_mask | (~bad_col_mask & num_series.notnull() & (num_series <= sz["low_critical"]))
                    if "high_critical" in sz:
                        scientific_stress_mask = scientific_stress_mask | (~bad_col_mask & num_series.notnull() & (num_series >= sz["high_critical"]))

        if impossible_violations:
            rejection_reasons.append(f"Physically impossible or non-numeric values detected in columns: {list(impossible_violations.keys())}")

        if ts_col and ts_col in work_df.columns and ts_col in required_cols:
            parsed_ts = pd.to_datetime(work_df[ts_col], errors="coerce", utc=True)
            row_invalid_mask = row_invalid_mask | parsed_ts.isnull()

        if lbl_col and lbl_col in work_df.columns:
            row_invalid_mask = row_invalid_mask | work_df[lbl_col].isnull()
            if dom in {"DISEASE_RISK", "DISEASE_IMAGE_CLASSIFICATION"}:
                row_invalid_mask = row_invalid_mask | ~work_df[lbl_col].fillna("").astype(str).str.upper().str.strip().isin(VALID_DISEASE_CATEGORIES)

        # Also check future timestamps relative to ingestion as potential leakage warning
        if ts_col and ts_col in work_df.columns:
            parsed_ts = pd.to_datetime(work_df[ts_col], errors="coerce", utc=True)
            now_pd = pd.Timestamp.now("UTC")
            future_cnt = int((parsed_ts > now_pd + pd.Timedelta(minutes=5)).sum())
            if future_cnt > 0:
                leakage_warnings.append(f"{future_cnt} rows contain future timestamps relative to UTC now.")

        # Check provenance completeness
        prov_fields = ["source", "license", "species", "collection_methodology"]
        if metadata_fields:
            known_cnt = sum(1 for k in prov_fields if metadata_fields.get(k) and str(metadata_fields.get(k)).upper() != "UNKNOWN")
            provenance_completeness = round(known_cnt / len(prov_fields), 2)
        else:
            provenance_completeness = 0.0

        invalid_samples = int(row_invalid_mask.sum())
        valid_samples = int(total_samples - invalid_samples)
        scientific_stress_preserved_count = int((scientific_stress_mask & ~row_invalid_mask).sum())

        # Training eligibility rules
        has_structural_failure = bool(missing_req) or (valid_samples == 0) or (unsupported_cat_count > 0)
        training_eligible = (not has_structural_failure) and (valid_samples > 0) and (not is_synthetic)
        if is_synthetic:
            leakage_warnings.append("Dataset provenance is SYNTHETIC/SIMULATED: ineligible for real-world production validation.")

        cleaned_df = work_df.loc[~row_invalid_mask].drop_duplicates().reset_index(drop=True)

        report = {
            "total_samples": total_samples,
            "valid_samples": valid_samples,
            "invalid_samples": invalid_samples,
            "missing_value_stats": missing_value_stats,
            "duplicate_stats": {
                "exact_duplicate_rows": exact_duplicates,
                "duplicate_identifiers": duplicate_ids,
                "invalid_identifiers": invalid_ids,
            },
            "class_distribution": class_distribution,
            "feature_distribution": feature_distribution,
            "unit_conversion_summary": unit_conversion_summary,
            "physical_bound_violations": impossible_violations,
            "scientific_stress_preserved_count": scientific_stress_preserved_count,
            "rejection_reasons": rejection_reasons,
            "provenance_completeness": provenance_completeness,
            "data_leakage_warnings": leakage_warnings,
            "training_eligible": training_eligible,
            "synthetic_quarantine": is_synthetic,
            "evaluated_at": datetime.now(timezone.utc).isoformat(),
        }
        return report, cleaned_df

    @classmethod
    def validate_and_record(
        cls,
        db: Any,
        version_id: str,
        create_clean_version: bool = False,
        creator_identity: str = "system",
        storage_root: Optional[Path] = None,
    ) -> Tuple[DatasetQualityReportRecord, Optional[DatasetVersionRecord]]:
        """
        Loads a persisted DatasetVersionRecord's file, runs structural & scientific validation,
        saves a DatasetQualityReportRecord, updates quality status, and optionally emits
        a cleaned child version while preserving the original dataset untouched.
        """
        ds_rec = db.query(DatasetVersionRecord).filter(
            DatasetVersionRecord.version_id == version_id
        ).first()
        if not ds_rec:
            raise ValueError(f"Dataset version '{version_id}' not found.")

        df, fmt = DatasetIngestionEngine.read_and_parse_dataset(ds_rec)

        report_dict, cleaned_df = cls.validate_dataframe(
            df=df,
            domain=ds_rec.domain,
            measurement_units=ds_rec.measurement_units,
            is_synthetic=ds_rec.is_synthetic,
            metadata_fields={
                "source": ds_rec.source,
                "license": ds_rec.license,
                "species": ds_rec.species,
                "collection_methodology": ds_rec.collection_methodology,
            },
        )
        if fmt == "image_manifest" or ds_rec.domain == "DISEASE_IMAGE_CLASSIFICATION":
            img_audit = DatasetIngestionEngine.inspect_image_manifest(
                df=df,
                dataset_name=ds_rec.dataset_name,
                provenance_classification=ds_rec.provenance_classification,
                source=ds_rec.source,
                source_reference=ds_rec.source_reference,
                collection_methodology=ds_rec.collection_methodology,
                license_name=ds_rec.license,
            )
            report_dict["image_manifest_audit"] = img_audit
            if img_audit.get("invalid_provenance_count", 0) > 0:
                report_dict["rejection_reasons"].append(
                    f"Image manifest contains {img_audit['invalid_provenance_count']} contradictory or invalid provenance record(s)."
                )
                report_dict["training_eligible"] = False

        report_rec = DatasetQualityReportRecord(
            report_id=f"DQR-{uuid.uuid4().hex[:12].upper()}",
            version_id=ds_rec.version_id,
            farm_id=ds_rec.farm_id,
            total_samples=report_dict["total_samples"],
            valid_samples=report_dict["valid_samples"],
            invalid_samples=report_dict["invalid_samples"],
            missing_value_stats=report_dict["missing_value_stats"],
            duplicate_stats=report_dict["duplicate_stats"],
            class_distribution=report_dict["class_distribution"],
            feature_distribution=report_dict["feature_distribution"],
            unit_conversion_summary=report_dict["unit_conversion_summary"],
            rejection_reasons=report_dict["rejection_reasons"],
            scientific_stress_preserved_count=report_dict["scientific_stress_preserved_count"],
            provenance_completeness=report_dict["provenance_completeness"],
            data_leakage_warnings=report_dict["data_leakage_warnings"],
            training_eligible=report_dict["training_eligible"],
            report_payload=report_dict,
            created_at=datetime.now(timezone.utc),
        )
        db.add(report_rec)

        ds_rec.data_quality_status = (
            "PASSED" if (report_dict["invalid_samples"] == 0 and not report_dict["rejection_reasons"])
            else ("PASSED_WITH_WARNINGS" if report_dict["valid_samples"] > 0 else "FAILED")
        )
        ds_rec.training_eligible = bool(report_dict["training_eligible"])

        clean_child = None
        if create_clean_version and len(cleaned_df) > 0:
            clean_ver = f"{ds_rec.version}-clean"
            existing_child = db.query(DatasetVersionRecord).filter(
                DatasetVersionRecord.scope_key == ds_rec.scope_key,
                DatasetVersionRecord.dataset_id == ds_rec.dataset_id,
                DatasetVersionRecord.version == clean_ver,
            ).first()
            if not existing_child:
                csv_bytes = cleaned_df.to_csv(index=False).encode("utf-8")
                clean_child, _, _ = DatasetIngestionEngine.ingest_dataset(
                    db=db,
                    dataset_id=ds_rec.dataset_id,
                    dataset_name=f"{ds_rec.dataset_name} (Cleaned)",
                    domain=ds_rec.domain,
                    version=clean_ver,
                    raw_bytes=csv_bytes,
                    file_format="csv",
                    provenance_classification=ds_rec.provenance_classification,
                    creator_identity=creator_identity,
                    farm_id=ds_rec.farm_id,
                    pond_id=ds_rec.pond_id,
                    source=ds_rec.source,
                    source_reference=ds_rec.source_reference,
                    license_name=ds_rec.license,
                    acquisition_date=ds_rec.acquisition_date,
                    species=ds_rec.species,
                    geographic_region=ds_rec.geographic_region,
                    collection_methodology=ds_rec.collection_methodology,
                    measurement_units=ds_rec.measurement_units,
                    feature_schema=ds_rec.feature_schema,
                    label_schema=ds_rec.label_schema,
                    feature_schema_version=ds_rec.feature_schema_version,
                    label_schema_version=ds_rec.label_schema_version,
                    parent_version=ds_rec.version,
                    transformation_config={"cleaned_from": ds_rec.version_id, "dropped_invalid_rows": report_dict["invalid_samples"]},
                    storage_root=storage_root,
                    filename=f"{ds_rec.dataset_id}_{clean_ver}.csv",
                )
                clean_child.data_quality_status = "PASSED"
                clean_child.training_eligible = not ds_rec.is_synthetic
                db.commit()
                db.refresh(clean_child)

        db.commit()
        db.refresh(report_rec)
        return report_rec, clean_child
