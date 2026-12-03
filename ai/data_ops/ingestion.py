"""
AquaIntel — Secure Multi-Format Dataset Ingestion Engine
Supports CSV, JSON, JSONL, optional Parquet, and Image Dataset Manifests
(including TigerShrimpBD & ShrimpDiseaseImageBD readiness).

Enforces strict security controls:
- Extension & MIME/format validation
- Configurable file-size & decompression limits
- Path traversal & symlink prevention
- Zero untrusted deserialization (blocks pickle/joblib/YAML-unsafe/executable files)
- Strict farm/tenant scoping and provenance separation
"""

import csv
import hashlib
import hmac
import io
import json
import os
import re
import tempfile
import uuid
import zipfile
from datetime import datetime, timezone
from enum import Enum
from pathlib import Path
from typing import Dict, Any, List, Optional, Tuple, Union

import pandas as pd

try:
    from PIL import Image
    PIL_AVAILABLE = True
except ImportError:
    PIL_AVAILABLE = False

try:
    from app.models import DatasetVersionRecord
except ImportError:
    from backend.app.models.models import DatasetVersionRecord

from ai.registry.dataset_registry import DatasetRegistry, DatasetMetadata

REPO_ROOT = Path(__file__).resolve().parent.parent.parent
DEFAULT_MANAGED_DATA_DIR = REPO_ROOT / "ai" / "data" / "managed"


class DatasetIngestionError(ValueError):
    """Raised when dataset ingestion fails validation or format requirements."""


class DatasetIntegrityError(RuntimeError):
    """Raised when stored dataset file checksum or path integrity fails verification."""


class UnsafeFileError(PermissionError):
    """Raised when a security hazard (traversal, oversized payload, unsafe format) is detected."""


class SupportedFormat(str, Enum):
    CSV = "csv"
    JSON = "json"
    JSONL = "jsonl"
    PARQUET = "parquet"
    IMAGE_MANIFEST = "image_manifest"


class ProvenanceClassification(str, Enum):
    REAL_MEASURED = "REAL_MEASURED"
    RESEARCH_DATA = "RESEARCH_DATA"
    EXPERT_ANNOTATED = "EXPERT_ANNOTATED"
    LAB_CONFIRMED = "LAB_CONFIRMED"
    SIMULATED_DATA = "SIMULATED_DATA"
    SYNTHETIC_DATA = "SYNTHETIC_DATA"
    AUGMENTED_DATA = "AUGMENTED_DATA"


VALID_DOMAINS = {
    "WATER_QUALITY",
    "DISEASE_RISK",
    "SMART_FEEDING",
    "GROWTH_BIOMASS",
    "BIOMASS_ESTIMATION",
    "DISEASE_IMAGE_CLASSIFICATION",
    "ANOMALY_DETECTION",
}

FORBIDDEN_UNSAFE_EXTENSIONS = {
    ".pkl", ".pickle", ".joblib", ".pt", ".pth", ".h5", ".pb",
    ".py", ".sh", ".exe", ".dll", ".so", ".bat", ".cmd", ".ps1",
}


class DatasetIngestionEngine:
    """
    Secure, multi-domain, tenant-scoped dataset ingestion service.
    Never fabricates unknown metadata and strictly enforces file/archive safety limits.
    """

    DEFAULT_MAX_FILE_BYTES = 25 * 1024 * 1024        # 25 MB
    DEFAULT_MAX_ZIP_ENTRIES = 500
    DEFAULT_MAX_UNCOMPRESSED_BYTES = 100 * 1024 * 1024  # 100 MB
    TARGET_GENUINE_IMAGES_PER_CLASS = 1000

    _FORMAT_RULES: Dict[str, Dict[str, Any]] = {
        SupportedFormat.CSV.value: {
            "allowed_exts": {".csv"},
            "default_filename": "dataset.csv",
            "serialization": "csv",
        },
        SupportedFormat.JSON.value: {
            "allowed_exts": {".json"},
            "default_filename": "dataset.json",
            "serialization": "json",
        },
        SupportedFormat.JSONL.value: {
            "allowed_exts": {".jsonl", ".ndjson"},
            "default_filename": "dataset.jsonl",
            "serialization": "jsonl",
        },
        SupportedFormat.PARQUET.value: {
            "allowed_exts": {".parquet", ".pq"},
            "default_filename": "dataset.parquet",
            "serialization": "parquet",
        },
        SupportedFormat.IMAGE_MANIFEST.value: {
            "allowed_exts": {".json", ".jsonl", ".csv"},
            "default_filename": "image_manifest.json",
            "serialization": "json",
        },
    }

    _VERIFIED_ROW_PROVENANCE = {
        "GENUINE_FIELD_PHOTO",
        "REAL_MEASURED",
        "RESEARCH_DATA",
        "LAB_CONFIRMED",
        "EXPERT_ANNOTATED",
        "ORIGINAL_PHOTO",
        "VERIFIED_GENUINE",
    }
    _VERIFIED_DATASET_PROVENANCE = {
        "REAL_MEASURED",
        "RESEARCH_DATA",
        "LAB_CONFIRMED",
        "EXPERT_ANNOTATED",
    }
    _CURATED_IMAGE_COLLECTIONS = ("tigershrimpbd", "shrimpdiseaseimagebd")

    @classmethod
    def resolve_format_and_filename(
        cls,
        file_format: Optional[str],
        filename: Optional[str] = None,
    ) -> Tuple[str, str, str]:
        """
        Authoritatively resolves declared format, underlying serialization format,
        and sanitized storage filename. Rejects unsupported formats, unsafe extensions,
        path traversals, and explicit format/extension contradictions.
        """
        if file_format is None or not str(file_format).strip():
            raise DatasetIngestionError("Declared file_format is required.")
        fmt = str(file_format).lower().strip()
        if fmt not in cls._FORMAT_RULES:
            raise DatasetIngestionError(
                f"Unsupported dataset format '{file_format}'. Supported: {[f.value for f in SupportedFormat]}"
            )
        rule = cls._FORMAT_RULES[fmt]
        default_name = rule["default_filename"]
        default_ext = Path(default_name).suffix.lower()

        if filename is None or (isinstance(filename, str) and not filename.strip()):
            return fmt, rule["serialization"], default_name

        if not isinstance(filename, str):
            raise DatasetIngestionError("Filename must be a string when provided.")

        fname_raw = filename.strip()
        if (
            "/" in fname_raw
            or "\\" in fname_raw
            or ".." in Path(fname_raw).parts
            or ":" in fname_raw.split("/")[0]
        ):
            raise UnsafeFileError(f"Unsafe path or traversal sequence prohibited in filename: '{filename}'")

        raw_ext = Path(fname_raw).suffix.lower()
        if raw_ext in FORBIDDEN_UNSAFE_EXTENSIONS:
            raise UnsafeFileError(f"Serialized/executable extension '{raw_ext}' is strictly prohibited.")

        if raw_ext == "":
            safe_stem = cls._sanitize_slug(fname_raw, Path(default_name).stem)
            resolved_name = f"{safe_stem}{default_ext}"
            return fmt, rule["serialization"], resolved_name

        if raw_ext not in rule["allowed_exts"]:
            raise DatasetIngestionError(
                f"Format conflict: declared file_format='{fmt}' conflicts with filename extension '{raw_ext}'. "
                f"Allowed extensions: {sorted(rule['allowed_exts'])}."
            )

        safe_stem = cls._sanitize_slug(Path(fname_raw).stem, Path(default_name).stem)
        resolved_name = f"{safe_stem}{raw_ext}"
        if fmt == SupportedFormat.IMAGE_MANIFEST.value:
            ser_fmt = {".csv": "csv", ".jsonl": "jsonl", ".json": "json"}.get(raw_ext, "json")
        else:
            ser_fmt = rule["serialization"]
        return fmt, ser_fmt, resolved_name

    @classmethod
    def resolve_stored_dataset_format(cls, ds_rec: DatasetVersionRecord) -> Tuple[str, str]:
        """
        Resolves authoritative format and filename for a persisted DatasetVersionRecord,
        preferring recorded metadata and verifying consistency with stored file extension.
        """
        if not ds_rec or not ds_rec.storage_path:
            raise DatasetIntegrityError("Dataset version record or storage_path is missing.")
        file_path = Path(ds_rec.storage_path)
        ext = file_path.suffix.lstrip(".").lower()
        ext_map = {"ndjson": "jsonl", "pq": "parquet"}
        ext_fmt = ext_map.get(ext, ext) if ext else "csv"

        cfg = ds_rec.transformation_config if isinstance(ds_rec.transformation_config, dict) else {}
        recorded_fmt = cfg.get("resolved_format") or cfg.get("file_format")
        if recorded_fmt:
            fmt = str(recorded_fmt).lower().strip()
            if fmt not in cls._FORMAT_RULES:
                raise DatasetIngestionError(f"Unsupported recorded dataset format '{recorded_fmt}'.")
            allowed_dot_exts = cls._FORMAT_RULES[fmt]["allowed_exts"]
            if file_path.suffix.lower() and file_path.suffix.lower() not in allowed_dot_exts:
                raise DatasetIntegrityError(
                    f"Stored file '{file_path.name}' extension conflicts with persisted format '{fmt}'."
                )
            return fmt, file_path.name

        if ds_rec.domain == "DISEASE_IMAGE_CLASSIFICATION":
            return SupportedFormat.IMAGE_MANIFEST.value, file_path.name

        if ext_fmt in cls._FORMAT_RULES:
            return ext_fmt, file_path.name
        return SupportedFormat.CSV.value, file_path.name

    @classmethod
    def read_and_parse_dataset(
        cls,
        ds_rec: DatasetVersionRecord,
        authorized_farm_id: Optional[int] = None,
        allow_global: bool = True,
    ) -> Tuple[pd.DataFrame, str]:
        """Verifies integrity/tenant scope and parses stored dataset bytes using resolved format."""
        raw_bytes = cls.verify_and_read_dataset_bytes(
            ds_rec,
            authorized_farm_id=authorized_farm_id,
            allow_global=allow_global,
        )
        fmt, fname = cls.resolve_stored_dataset_format(ds_rec)
        df = cls.parse_tabular_bytes(raw_bytes, file_format=fmt, filename=fname)
        return df, fmt

    @staticmethod
    def compute_sha256_bytes(data: bytes) -> str:
        return hashlib.sha256(data).hexdigest()

    @staticmethod
    def compute_sha256_file(path: Path) -> str:
        sha = hashlib.sha256()
        with open(path, "rb") as f:
            for chunk in iter(lambda: f.read(65536), b""):
                sha.update(chunk)
        return sha.hexdigest()

    @staticmethod
    def _sanitize_slug(raw: str, fallback: str = "dataset") -> str:
        cleaned = re.sub(r"[^a-zA-Z0-9_\-\.]", "_", str(raw or fallback))
        cleaned = cleaned.strip("._")
        if not cleaned or ".." in cleaned:
            return fallback
        return cleaned[:80]

    @classmethod
    def validate_safe_relative_path(cls, rel_path: str, base_dir: Path) -> Path:
        """Prevents directory traversal (../, absolute paths, symlink escapes)."""
        if not rel_path or not isinstance(rel_path, str):
            raise UnsafeFileError("Invalid empty or non-string file path.")
        if rel_path.startswith("/") or rel_path.startswith("\\") or ":" in rel_path.split("/")[0]:
            raise UnsafeFileError(f"Absolute paths are prohibited: '{rel_path}'")
        if ".." in Path(rel_path).parts:
            raise UnsafeFileError(f"Path traversal sequence ('..') prohibited: '{rel_path}'")
        resolved_base = base_dir.resolve()
        candidate = (resolved_base / rel_path).resolve()
        try:
            candidate.relative_to(resolved_base)
        except ValueError:
            raise UnsafeFileError(f"Path escapes authorized storage root: '{rel_path}'")
        return candidate

    @classmethod
    def safe_extract_zip(
        cls,
        zip_path: Path,
        dest_dir: Path,
        max_entries: int = DEFAULT_MAX_ZIP_ENTRIES,
        max_uncompressed_bytes: int = DEFAULT_MAX_UNCOMPRESSED_BYTES,
    ) -> List[Path]:
        """Safely extracts a dataset ZIP archive after enforcing size, count, and traversal checks."""
        if not zip_path.exists():
            raise DatasetIngestionError(f"Archive not found: {zip_path.name}")
        if not zipfile.is_zipfile(zip_path):
            raise UnsafeFileError(f"Malformed or invalid ZIP archive: {zip_path.name}")

        dest_dir.mkdir(parents=True, exist_ok=True)
        extracted: List[Path] = []
        total_uncompressed = 0

        with zipfile.ZipFile(zip_path, "r") as zf:
            infos = zf.infolist()
            if len(infos) > max_entries:
                raise UnsafeFileError(
                    f"Archive entry count ({len(infos)}) exceeds maximum allowed ({max_entries})."
                )

            for info in infos:
                if info.is_dir():
                    continue
                # Check symlink Unix mode bits (0o120000)
                if (info.external_attr >> 16) & 0o170000 == 0o120000:
                    raise UnsafeFileError(f"Symlink entries prohibited in archive: {info.filename}")

                ext = Path(info.filename).suffix.lower()
                if ext in FORBIDDEN_UNSAFE_EXTENSIONS:
                    raise UnsafeFileError(f"Unsafe executable/serialized file type '{ext}' in archive.")

                total_uncompressed += info.file_size
                if total_uncompressed > max_uncompressed_bytes:
                    raise UnsafeFileError(
                        f"Archive uncompressed size exceeds limit ({max_uncompressed_bytes} bytes)."
                    )

                target_path = cls.validate_safe_relative_path(info.filename, dest_dir)
                target_path.parent.mkdir(parents=True, exist_ok=True)
                with zf.open(info, "r") as src, open(target_path, "wb") as dst:
                    written = 0
                    while True:
                        chunk = src.read(65536)
                        if not chunk:
                            break
                        written += len(chunk)
                        if written > max_uncompressed_bytes:
                            raise UnsafeFileError("Decompression limit exceeded while reading entry.")
                        dst.write(chunk)
                extracted.append(target_path)

        return extracted

    @classmethod
    def parse_tabular_bytes(
        cls,
        raw_bytes: bytes,
        file_format: str,
        filename: Optional[str] = None,
        max_file_bytes: int = DEFAULT_MAX_FILE_BYTES,
    ) -> pd.DataFrame:
        """
        Safely parses tabular payload bytes (CSV, JSON, JSONL, optional Parquet, image_manifest)
        into a DataFrame using authoritative format resolution.
        Rejects oversized payloads, unsafe extensions, format conflicts, and malformed inputs.
        """
        if len(raw_bytes) == 0:
            raise DatasetIngestionError("Uploaded dataset payload is empty.")
        if len(raw_bytes) > max_file_bytes:
            raise UnsafeFileError(
                f"Dataset size ({len(raw_bytes)} bytes) exceeds maximum limit ({max_file_bytes} bytes)."
            )

        fmt, ser_fmt, safe_fname = cls.resolve_format_and_filename(file_format, filename)
        ext = Path(safe_fname).suffix.lower()

        if fmt == SupportedFormat.CSV.value:
            try:
                text = raw_bytes.decode("utf-8")
                stripped = text.lstrip()
                if stripped.startswith("{") or stripped.startswith("[{"):
                    raise DatasetIngestionError("CSV payload appears to be JSON; declared file_format='csv' does not match content.")
                df = pd.read_csv(io.StringIO(text))
            except DatasetIngestionError:
                raise
            except Exception as e:
                raise DatasetIngestionError(f"Malformed CSV payload: {str(e)}")
        elif fmt == SupportedFormat.JSON.value:
            try:
                parsed = json.loads(raw_bytes.decode("utf-8"))
                if isinstance(parsed, dict) and "records" in parsed and isinstance(parsed["records"], list):
                    parsed = parsed["records"]
                if not isinstance(parsed, list) or not all(isinstance(item, dict) for item in parsed):
                    raise DatasetIngestionError("JSON dataset must be a list of JSON objects or {'records': [{...}]}.")
                df = pd.DataFrame(parsed)
            except DatasetIngestionError:
                raise
            except Exception as e:
                raise DatasetIngestionError(f"Malformed JSON payload: {str(e)}")
        elif fmt == SupportedFormat.JSONL.value:
            try:
                lines = [ln.strip() for ln in raw_bytes.decode("utf-8").splitlines() if ln.strip()]
                if not lines:
                    raise DatasetIngestionError("JSONL payload contains no non-empty records.")
                records = [json.loads(ln) for ln in lines]
                if not all(isinstance(rec, dict) for rec in records):
                    raise DatasetIngestionError("Each JSONL line must be a valid JSON object.")
                df = pd.DataFrame(records)
            except DatasetIngestionError:
                raise
            except Exception as e:
                raise DatasetIngestionError(f"Malformed JSONL payload: {str(e)}")
        elif fmt == SupportedFormat.PARQUET.value:
            try:
                import pyarrow  # noqa: F401
            except ImportError:
                raise DatasetIngestionError(
                    "Parquet format requested, but optional 'pyarrow' dependency is not installed. Use CSV, JSON, or JSONL."
                )
            try:
                df = pd.read_parquet(io.BytesIO(raw_bytes))
            except Exception as e:
                raise DatasetIngestionError(f"Malformed Parquet payload: {str(e)}")
        elif fmt == SupportedFormat.IMAGE_MANIFEST.value:
            try:
                stripped = raw_bytes.lstrip()
                is_json_payload = stripped.startswith(b"{") or stripped.startswith(b"[")
                if ext == ".csv":
                    if is_json_payload:
                        raise DatasetIngestionError("Image manifest with '.csv' extension contains JSON payload.")
                    df = pd.read_csv(io.StringIO(raw_bytes.decode("utf-8")))
                elif ext == ".jsonl":
                    lines = [ln.strip() for ln in raw_bytes.decode("utf-8").splitlines() if ln.strip()]
                    records = [json.loads(ln) for ln in lines]
                    if not records or not all(isinstance(rec, dict) for rec in records):
                        raise DatasetIngestionError("Image manifest JSONL lines must be JSON objects.")
                    df = pd.DataFrame(records)
                else:
                    if is_json_payload:
                        parsed = json.loads(raw_bytes.decode("utf-8"))
                        if isinstance(parsed, dict):
                            if "images" not in parsed or not isinstance(parsed["images"], list):
                                raise DatasetIngestionError("Image manifest JSON object must contain an 'images' list.")
                            parsed = parsed["images"]
                        if not isinstance(parsed, list) or not all(isinstance(item, dict) for item in parsed):
                            raise DatasetIngestionError("Image manifest JSON must be a list of image metadata objects or {'images': [...]}.")
                        df = pd.DataFrame(parsed)
                    elif filename is None or not str(filename).strip():
                        # Unspecified filename with non-JSON image manifest CSV fallback only if valid header+rows exist
                        text = raw_bytes.decode("utf-8")
                        if not ("," in text and "\n" in text):
                            raise DatasetIngestionError("Image manifest must be valid JSON list/object or CSV with image_path,disease_label.")
                        df = pd.read_csv(io.StringIO(text))
                    else:
                        raise DatasetIngestionError("Image manifest '.json' file must contain valid JSON list or {'images': [...]}.")
            except DatasetIngestionError:
                raise
            except Exception as e:
                raise DatasetIngestionError(f"Malformed image manifest payload: {str(e)}")
        else:
            raise DatasetIngestionError(f"Unsupported dataset format '{file_format}'. Supported: {[f.value for f in SupportedFormat]}")

        if df.empty:
            raise DatasetIngestionError("Parsed dataset contains zero sample rows.")
        return df

    @staticmethod
    def _opt_row_str(row: Any, *keys: str) -> Optional[str]:
        """Safely extracts a non-empty stripped string from the first populated key, returning None for NaN/None/empty."""
        for k in keys:
            val = row.get(k)
            if val is None:
                continue
            try:
                if pd.isna(val):
                    continue
            except (TypeError, ValueError):
                pass
            s = str(val).strip()
            if s:
                return s
        return None

    @classmethod
    def normalize_augmentation_flag(
        cls,
        raw_value: Any,
        *,
        raise_on_invalid: bool = True,
    ) -> str:
        """
        Explicitly normalizes an image manifest augmentation flag into one of:
        'ORIGINAL', 'AUGMENTED', 'UNKNOWN', or 'INVALID' (raises DatasetIngestionError if raise_on_invalid=True).
        Never uses Python truthiness (e.g., bool(NaN) -> True).
        """
        if raw_value is None:
            return "UNKNOWN"
        if isinstance(raw_value, (list, dict, tuple, set)):
            if raise_on_invalid:
                raise DatasetIngestionError(f"Invalid augmentation flag type: {type(raw_value).__name__}")
            return "INVALID"
        try:
            if pd.isna(raw_value):
                return "UNKNOWN"
        except (TypeError, ValueError):
            pass

        # Check bool BEFORE int because bool subclasses int in Python
        if isinstance(raw_value, bool) or type(raw_value).__name__ == "bool_":
            return "AUGMENTED" if bool(raw_value) else "ORIGINAL"

        if isinstance(raw_value, (int, float)):
            # Pandas converts mixed [0, 1, None] columns to float64 (0.0, 1.0, nan)
            if isinstance(raw_value, float) and not raw_value.is_integer():
                if raise_on_invalid:
                    raise DatasetIngestionError(f"Unsupported numeric augmentation flag '{raw_value}'. Expected 0 or 1.")
                return "INVALID"
            int_val = int(raw_value)
            if int_val == 1:
                return "AUGMENTED"
            if int_val == 0:
                return "ORIGINAL"
            if raise_on_invalid:
                raise DatasetIngestionError(f"Unsupported numeric augmentation flag '{raw_value}'. Expected 0 or 1.")
            return "INVALID"

        # Handle numpy integer types safely without importing numpy directly
        if hasattr(raw_value, "item") and callable(raw_value.item):
            return cls.normalize_augmentation_flag(raw_value.item(), raise_on_invalid=raise_on_invalid)

        if isinstance(raw_value, str):
            cleaned = raw_value.strip().lower()
            if cleaned == "":
                return "UNKNOWN"
            if cleaned in {"true", "1", "yes", "y"}:
                return "AUGMENTED"
            if cleaned in {"false", "0", "no", "n"}:
                return "ORIGINAL"
            if raise_on_invalid:
                raise DatasetIngestionError(
                    f"Invalid augmentation flag string '{raw_value}'. Expected boolean or supported string ('true'/'false', '1'/'0', 'yes'/'no')."
                )
            return "INVALID"

        if raise_on_invalid:
            raise DatasetIngestionError(f"Unsupported augmentation flag value '{raw_value}'.")
        return "INVALID"

    @classmethod
    def inspect_image_manifest(
        cls,
        df: pd.DataFrame,
        image_root_dir: Optional[Path] = None,
        dataset_name: str = "ShrimpImageDataset",
        provenance_classification: Optional[str] = None,
        source: Optional[str] = None,
        source_reference: Optional[str] = None,
        collection_methodology: Optional[str] = None,
        license_name: Optional[str] = None,
    ) -> Dict[str, Any]:
        """
        Audits image dataset manifests (e.g., TigerShrimpBD, ShrimpDiseaseImageBD).
        Enforces strict augmentation flag normalization, distinguishes declared original from
        provenance-verified genuine photographs, detects contradictions and duplicate photos,
        validates path safety, checks species compatibility, and verifies local files when available.
        """
        required = {"image_path", "disease_label"}
        missing_cols = sorted(list(required - set(df.columns)))
        if missing_cols:
            raise DatasetIngestionError(f"Image manifest missing required columns: {missing_cols}")

        ds_prov_upper = (provenance_classification or "").strip().upper()
        is_dataset_synthetic = ds_prov_upper in {"SYNTHETIC_DATA", "SIMULATED_DATA", "AUGMENTED_DATA"}
        source_clean = (source or "").strip()
        source_ref_clean = (source_reference or "").strip()
        has_source_level_evidence = (
            ds_prov_upper in cls._VERIFIED_DATASET_PROVENANCE
            and (
                (bool(source_clean) and source_clean.upper() != "UNKNOWN")
                or (bool(source_ref_clean) and source_ref_clean.upper() != "UNKNOWN")
                or any(tok in (dataset_name or "").lower() for tok in cls._CURATED_IMAGE_COLLECTIONS)
            )
        )

        verified_genuine_by_class: Dict[str, int] = {}
        declared_original_by_class: Dict[str, int] = {}
        unverified_original_by_class: Dict[str, int] = {}
        augmented_counts: Dict[str, int] = {}
        unknown_provenance_by_class: Dict[str, int] = {}
        invalid_provenance_by_class: Dict[str, int] = {}

        declared_original_count = 0
        verified_genuine_count = 0
        unverified_original_count = 0
        augmented_count = 0
        unknown_provenance_count = 0
        invalid_provenance_count = 0

        corrupted_images: List[str] = []
        duplicate_image_hashes: int = 0
        duplicate_original_records: int = 0
        seen_disk_hashes: set = set()
        seen_genuine_keys: set = set()
        checksum_registry: Dict[str, Dict[str, Any]] = {}
        checksum_provenance_conflicts: List[Dict[str, Any]] = []
        contradictory_provenance_records: List[Dict[str, Any]] = []
        provenance_warnings: List[Dict[str, Any]] = []
        dimensions: List[Tuple[int, int]] = []
        species_set: set = set()
        species_provenance_breakdown: Dict[str, Dict[str, int]] = {}
        path_errors: List[str] = []

        has_is_aug_col = "is_augmented" in df.columns
        has_is_orig_col = "is_original" in df.columns

        for idx, row in df.iterrows():
            rel_path_val = cls._opt_row_str(row, "image_path")
            if not rel_path_val:
                raise DatasetIngestionError(f"Image manifest row {idx} has empty image_path.")
            rel_path = rel_path_val

            # Check path traversal even for manifest-only inspections
            if rel_path.startswith("/") or rel_path.startswith("\\") or ".." in Path(rel_path).parts:
                raise UnsafeFileError(f"Unsafe image path in manifest row {idx}: '{rel_path}'")

            raw_label = cls._opt_row_str(row, "disease_label")
            label = (raw_label or "UNKNOWN").upper()
            sp = cls._opt_row_str(row, "species") or "UNKNOWN"
            species_set.add(sp)
            sp_bucket = species_provenance_breakdown.setdefault(
                sp,
                {"declared_original": 0, "verified_genuine": 0, "augmented": 0, "unknown": 0, "invalid": 0},
            )

            raw_aug = row.get("is_augmented") if has_is_aug_col else None
            aug_status = cls.normalize_augmentation_flag(raw_aug, raise_on_invalid=False)
            row_provenance = cls._opt_row_str(row, "provenance", "provenance_classification", "origin")
            row_prov_upper = row_provenance.upper() if row_provenance else ""
            row_source = cls._opt_row_str(row, "original_source", "source")
            source_image_id = cls._opt_row_str(row, "source_image_id", "original_image_id")
            image_id = cls._opt_row_str(row, "image_id", "id")
            parent_image_id = cls._opt_row_str(row, "parent_image_id", "parent_id")
            row_checksum = cls._opt_row_str(row, "original_image_checksum", "image_checksum", "sha256", "checksum")
            aug_method = cls._opt_row_str(row, "augmentation_method", "augmentation_transform", "transform")
            collection_session = cls._opt_row_str(row, "collection_session", "session_id")
            specimen_id = cls._opt_row_str(row, "specimen_id")
            verif_status = cls._opt_row_str(row, "provenance_verification_status", "verification_status")
            verif_upper = verif_status.upper() if verif_status else ""

            disk_verified = False
            disk_hash: Optional[str] = None
            row_corrupted_or_missing = False
            if image_root_dir is not None and image_root_dir.exists():
                resolved = cls.validate_safe_relative_path(rel_path, image_root_dir)
                if not resolved.exists():
                    path_errors.append(rel_path)
                    row_corrupted_or_missing = True
                else:
                    disk_hash = cls.compute_sha256_file(resolved)
                    if disk_hash in seen_disk_hashes:
                        duplicate_image_hashes += 1
                    seen_disk_hashes.add(disk_hash)
                    if PIL_AVAILABLE:
                        try:
                            with Image.open(resolved) as img:
                                img.verify()
                            with Image.open(resolved) as img2:
                                dimensions.append(img2.size)
                            disk_verified = True
                        except Exception:
                            corrupted_images.append(rel_path)
                            row_corrupted_or_missing = True
                    else:
                        disk_verified = True

            contradictions: List[str] = []
            if not raw_label:
                contradictions.append("missing_disease_label")
            if aug_status == "INVALID":
                contradictions.append(f"invalid_is_augmented_value:{raw_aug!r}")

            if has_is_orig_col:
                orig_flag_norm = cls.normalize_augmentation_flag(row.get("is_original"), raise_on_invalid=False)
                if orig_flag_norm == "INVALID":
                    contradictions.append(f"invalid_is_original_value:{row.get('is_original')!r}")
                elif aug_status == "ORIGINAL" and orig_flag_norm == "ORIGINAL":
                    # Wait: for is_original, False ("ORIGINAL" under aug normalizer? No: False means 0 -> is_original=False!)
                    contradictions.append("conflicting_is_augmented_false_with_is_original_false")
                elif aug_status == "AUGMENTED" and orig_flag_norm == "AUGMENTED":
                    # is_original=True conflicts with is_augmented=True
                    contradictions.append("conflicting_is_augmented_true_with_is_original_true")

            if aug_status == "ORIGINAL" and aug_method:
                contradictions.append(f"declared_original_with_augmentation_method:{aug_method}")

            if aug_status == "ORIGINAL" and any(
                tok in row_prov_upper for tok in ("AUGMENTED", "SYNTHETIC", "SIMULATED", "AI_GENERATED")
            ):
                contradictions.append(f"declared_original_conflicts_with_row_provenance:{row_provenance}")

            if is_dataset_synthetic and (
                aug_status == "ORIGINAL"
                or "GENUINE" in row_prov_upper
                or "VERIFIED" in verif_upper
            ):
                contradictions.append(f"synthetic_dataset_row_labeled_original_or_genuine:{ds_prov_upper}")

            if parent_image_id and (
                (image_id and parent_image_id == image_id)
                or (parent_image_id == rel_path)
                or (source_image_id and parent_image_id == source_image_id and aug_status == "AUGMENTED" and image_id == source_image_id)
            ):
                contradictions.append(f"self_referencing_parent_image_id:{parent_image_id}")
            elif aug_status == "AUGMENTED" and source_image_id and image_id and source_image_id == image_id:
                contradictions.append(f"self_referencing_source_image_id:{source_image_id}")

            effective_chk = (disk_hash or (row_checksum.lower() if row_checksum else None))
            if effective_chk:
                prior = checksum_registry.get(effective_chk)
                if prior is None:
                    checksum_registry[effective_chk] = {
                        "aug_status": aug_status,
                        "row_prov": row_prov_upper,
                        "label": label,
                        "row_idx": int(idx),
                    }
                else:
                    # Flag explicit provenance/label conflicts across identical image checksums
                    label_conflict = prior["label"] != label
                    synthetic_conflict = (
                        ("SYNTHETIC" in row_prov_upper and "GENUINE" in prior["row_prov"])
                        or ("GENUINE" in row_prov_upper and "SYNTHETIC" in prior["row_prov"])
                        or (prior["aug_status"] == "ORIGINAL" and aug_status == "UNKNOWN" and bool(row_prov_upper))
                    )
                    if label_conflict or synthetic_conflict:
                        contradictions.append(f"duplicate_checksum_conflicting_provenance_or_label:{effective_chk[:12]}")
                        checksum_provenance_conflicts.append({
                            "row_index": int(idx),
                            "first_row_index": prior["row_idx"],
                            "checksum": effective_chk,
                            "image_path": rel_path,
                            "reason": "label_or_provenance_conflict",
                        })

            if contradictions:
                invalid_provenance_count += 1
                invalid_provenance_by_class[label] = invalid_provenance_by_class.get(label, 0) + 1
                sp_bucket["invalid"] += 1
                contradictory_provenance_records.append({
                    "row_index": int(idx),
                    "image_path": rel_path,
                    "disease_label": label,
                    "reasons": contradictions,
                })
                continue

            if aug_status == "AUGMENTED":
                augmented_count += 1
                augmented_counts[label] = augmented_counts.get(label, 0) + 1
                sp_bucket["augmented"] += 1
                if not parent_image_id and not source_image_id:
                    provenance_warnings.append({
                        "row_index": int(idx),
                        "image_path": rel_path,
                        "warning": "augmented_without_identifiable_original_source",
                    })
            elif aug_status == "UNKNOWN":
                unknown_provenance_count += 1
                unknown_provenance_by_class[label] = unknown_provenance_by_class.get(label, 0) + 1
                sp_bucket["unknown"] += 1
                provenance_warnings.append({
                    "row_index": int(idx),
                    "image_path": rel_path,
                    "warning": "missing_or_unknown_augmentation_metadata",
                })
            else:
                # aug_status == "ORIGINAL"
                declared_original_count += 1
                declared_original_by_class[label] = declared_original_by_class.get(label, 0) + 1
                sp_bucket["declared_original"] += 1

                row_has_evidence = (
                    row_prov_upper in cls._VERIFIED_ROW_PROVENANCE
                    or (bool(row_source) and row_source.upper() != "UNKNOWN")
                    or bool(source_image_id)
                    or bool(row_checksum)
                    or bool(collection_session)
                    or bool(specimen_id)
                    or disk_verified
                )
                explicitly_unverified = verif_upper in {"UNVERIFIED", "PENDING", "REJECTED", "UNKNOWN"}
                is_verified = (
                    not row_corrupted_or_missing
                    and not is_dataset_synthetic
                    and not explicitly_unverified
                    and (row_has_evidence or has_source_level_evidence)
                )

                if not is_verified:
                    unverified_original_count += 1
                    unverified_original_by_class[label] = unverified_original_by_class.get(label, 0) + 1
                    provenance_warnings.append({
                        "row_index": int(idx),
                        "image_path": rel_path,
                        "warning": "declared_original_lacks_verified_source_provenance",
                    })
                else:
                    if disk_hash:
                        dedupe_key = f"sha:{disk_hash}"
                    elif row_checksum:
                        dedupe_key = f"chk:{row_checksum.lower()}"
                    elif source_image_id:
                        dedupe_key = f"src:{source_image_id}"
                    else:
                        dedupe_key = f"path:{rel_path}"

                    if dedupe_key in seen_genuine_keys:
                        duplicate_original_records += 1
                        if not disk_hash:
                            duplicate_image_hashes += 1
                    else:
                        seen_genuine_keys.add(dedupe_key)
                        verified_genuine_count += 1
                        verified_genuine_by_class[label] = verified_genuine_by_class.get(label, 0) + 1
                        sp_bucket["verified_genuine"] += 1

        # Evaluate 1,000 genuine images/class readiness strictly from verified unique genuine counts
        all_labels = sorted(
            set(verified_genuine_by_class.keys())
            | set(declared_original_by_class.keys())
            | set(augmented_counts.keys())
            | set(unknown_provenance_by_class.keys())
            | set(invalid_provenance_by_class.keys())
        )
        class_readiness = {}
        for lbl in all_labels:
            g_cnt = verified_genuine_by_class.get(lbl, 0)
            class_readiness[lbl] = {
                "genuine_count": g_cnt,
                "verified_genuine_count": g_cnt,
                "declared_original_count": declared_original_by_class.get(lbl, 0),
                "unverified_original_count": unverified_original_by_class.get(lbl, 0),
                "augmented_count": augmented_counts.get(lbl, 0),
                "unknown_provenance_count": unknown_provenance_by_class.get(lbl, 0),
                "invalid_provenance_count": invalid_provenance_by_class.get(lbl, 0),
                "target_genuine_count": cls.TARGET_GENUINE_IMAGES_PER_CLASS,
                "deficit_to_target": max(0, cls.TARGET_GENUINE_IMAGES_PER_CLASS - g_cnt),
                "meets_target": g_cnt >= cls.TARGET_GENUINE_IMAGES_PER_CLASS,
            }

        cross_species_warning = None
        lowered_species = " ".join(species_set).lower()
        if "monodon" in lowered_species or "tiger" in dataset_name.lower():
            cross_species_warning = (
                "CROSS-SPECIES NOTICE: Dataset references Penaeus monodon (TigerShrimpBD). "
                "Cannot be treated as scientifically validated Litopenaeus vannamei clinical evidence without cross-species validation."
            )

        reconciled = (
            len(df)
            == declared_original_count
            + augmented_count
            + unknown_provenance_count
            + invalid_provenance_count
        )

        return {
            "total_manifest_rows": len(df),
            "total_manifest_records": len(df),
            "declared_original_count": declared_original_count,
            "verified_genuine_count": verified_genuine_count,
            "unverified_original_count": unverified_original_count,
            "augmented_count": augmented_count,
            "unknown_provenance_count": unknown_provenance_count,
            "invalid_provenance_count": invalid_provenance_count,
            "reconciliation_check": reconciled,
            "verified_genuine_images_by_class": dict(verified_genuine_by_class),
            "unique_eligible_genuine_images_by_class": dict(verified_genuine_by_class),
            "genuine_images_by_class": dict(verified_genuine_by_class),
            "declared_original_images_by_class": declared_original_by_class,
            "unverified_original_images_by_class": unverified_original_by_class,
            "augmented_images_by_class": augmented_counts,
            "unknown_provenance_by_class": unknown_provenance_by_class,
            "invalid_provenance_by_class": invalid_provenance_by_class,
            "class_readiness_vs_1000_target": class_readiness,
            "species_detected": sorted(list(species_set)),
            "species_provenance_breakdown": species_provenance_breakdown,
            "cross_species_warning": cross_species_warning,
            "corrupted_images": corrupted_images,
            "missing_image_files": path_errors,
            "duplicate_image_hashes": duplicate_image_hashes,
            "duplicate_original_records": duplicate_original_records,
            "contradictory_provenance_records": contradictory_provenance_records,
            "checksum_provenance_conflicts": checksum_provenance_conflicts,
            "provenance_warnings": provenance_warnings,
            "observed_dimensions_sample": dimensions[:10],
            "provenance_policy": (
                "Missing/blank augmentation metadata is classified UNKNOWN (never AUGMENTED or ORIGINAL); "
                "DECLARED_ORIGINAL requires row-level or auditable source-level evidence to count as VERIFIED_GENUINE; "
                "invalid, contradictory, synthetic, and duplicate original records never inflate verified genuine counts."
            ),
            "note": "Augmented, unknown, unverified, contradictory, and duplicate records never inflate verified genuine counts.",
        }

    @classmethod
    def verify_and_read_dataset_bytes(
        cls,
        ds_rec: DatasetVersionRecord,
        authorized_farm_id: Optional[int] = None,
        allow_global: bool = True,
    ) -> bytes:
        """
        Verifies tenant ownership, storage path safety, and stored SHA-256 `output_checksum`
        before consuming immutable dataset contents. Returns verified bytes directly to
        prevent TOCTOU races between checksum validation and parsing.

        Trust boundary note: Unkeyed SHA-256 detects corruption and tampering against
        the persisted DB checksum; if an attacker controls both disk storage and the DB
        checksum column, external HMAC/signing is required.
        """
        if not ds_rec:
            raise DatasetIngestionError("Dataset version record is missing.")

        if ds_rec.farm_id is None and not allow_global:
            raise PermissionError("Global dataset access is not authorized for this operation.")
        if ds_rec.farm_id is not None and authorized_farm_id is not None and ds_rec.farm_id != authorized_farm_id:
            raise PermissionError(
                f"Tenant isolation: Dataset '{ds_rec.version_id}' belongs to farm {ds_rec.farm_id}."
            )

        expected = (ds_rec.output_checksum or "").strip().lower()
        if not re.fullmatch(r"[0-9a-f]{64}", expected):
            raise DatasetIntegrityError(
                f"Dataset '{ds_rec.version_id}' has missing or invalid stored SHA-256 checksum."
            )

        if not ds_rec.storage_path:
            raise DatasetIntegrityError(f"Dataset '{ds_rec.version_id}' has no storage_path recorded.")

        raw_path = Path(ds_rec.storage_path)
        if not raw_path.is_absolute():
            resolved = (REPO_ROOT / raw_path).resolve()
            allowed_roots = [REPO_ROOT.resolve(), DEFAULT_MANAGED_DATA_DIR.resolve(), Path(tempfile.gettempdir()).resolve()]
        else:
            resolved = raw_path.resolve()
            allowed_roots = [REPO_ROOT.resolve(), DEFAULT_MANAGED_DATA_DIR.resolve(), Path(tempfile.gettempdir()).resolve()]

        # Ensure path stays within trusted storage roots (no symlink escape)
        in_trusted_root = False
        for root in allowed_roots:
            try:
                resolved.relative_to(root)
                in_trusted_root = True
                break
            except ValueError:
                continue
        if not in_trusted_root:
            raise UnsafeFileError(f"Dataset path escapes authorized storage roots: '{ds_rec.storage_path}'")

        if not resolved.exists() or not resolved.is_file():
            raise FileNotFoundError(f"Dataset file missing at '{ds_rec.storage_path}'.")

        raw_bytes = resolved.read_bytes()
        actual = cls.compute_sha256_bytes(raw_bytes).lower()
        if not hmac.compare_digest(actual, expected):
            raise DatasetIntegrityError(
                f"Dataset checksum mismatch for '{ds_rec.version_id}': "
                f"expected {expected[:12]}..., computed {actual[:12]}.... Original file tampered or corrupted."
            )
        return raw_bytes

    @classmethod
    def ingest_dataset(
        cls,
        db: Any,
        dataset_id: str,
        dataset_name: str,
        domain: str,
        version: str,
        raw_bytes: bytes,
        file_format: str,
        provenance_classification: Union[str, ProvenanceClassification],
        creator_identity: str,
        farm_id: Optional[int] = None,
        pond_id: Optional[int] = None,
        source: Optional[str] = None,
        source_reference: Optional[str] = None,
        license_name: Optional[str] = None,
        acquisition_date: Optional[str] = None,
        species: Optional[str] = "Litopenaeus vannamei",
        geographic_region: Optional[str] = None,
        collection_methodology: Optional[str] = None,
        measurement_units: Optional[Dict[str, str]] = None,
        feature_schema: Optional[Dict[str, str]] = None,
        label_schema: Optional[Dict[str, str]] = None,
        feature_schema_version: str = "1.0.0",
        label_schema_version: str = "1.0.0",
        parent_version: Optional[str] = None,
        transformation_config: Optional[Dict[str, Any]] = None,
        storage_root: Optional[Path] = None,
        filename: Optional[str] = None,
        max_file_bytes: int = DEFAULT_MAX_FILE_BYTES,
        image_root_dir: Optional[Path] = None,
    ) -> Tuple[DatasetVersionRecord, pd.DataFrame, Optional[Dict[str, Any]]]:
        """
        Ingests a dataset, verifies immutability and provenance, writes to safe tenant-scoped
        storage, persists a DatasetVersionRecord in DB, and registers with DatasetRegistry.
        """
        dom = domain.upper().strip()
        if dom not in VALID_DOMAINS:
            raise DatasetIngestionError(f"Unsupported domain '{domain}'. Allowed: {sorted(VALID_DOMAINS)}")

        prov_enum = (
            provenance_classification
            if isinstance(provenance_classification, ProvenanceClassification)
            else ProvenanceClassification(str(provenance_classification).upper())
        )
        is_synthetic = prov_enum in {
            ProvenanceClassification.SYNTHETIC_DATA,
            ProvenanceClassification.SIMULATED_DATA,
            ProvenanceClassification.AUGMENTED_DATA,
        }

        safe_ds_id = cls._sanitize_slug(dataset_id, "DS-CUSTOM")
        safe_ver = cls._sanitize_slug(version, "1.0.0")
        scope_key = f"farm:{farm_id}" if farm_id is not None else "global"
        scope_prefix = f"F{farm_id}" if farm_id is not None else "GLOBAL"
        version_id = f"{scope_prefix}::{safe_ds_id}::{safe_ver}"[:96]

        # Enforce tenant-scoped dataset version immutability (Farm A and Farm B never collide)
        existing = db.query(DatasetVersionRecord).filter(
            DatasetVersionRecord.scope_key == scope_key,
            DatasetVersionRecord.dataset_id == safe_ds_id,
            DatasetVersionRecord.version == safe_ver,
        ).first()
        if existing:
            raise DatasetIngestionError(
                f"Immutability violation: Dataset version '{safe_ds_id}::{safe_ver}' already exists in scope '{scope_key}' and cannot be overwritten."
            )

        # Resolve format, serialization format, and safe matching filename authoritatively
        fmt_lower, ser_fmt, resolved_filename = cls.resolve_format_and_filename(file_format, filename)

        # Parse & inspect payload safely
        df = cls.parse_tabular_bytes(
            raw_bytes=raw_bytes,
            file_format=fmt_lower,
            filename=resolved_filename,
            max_file_bytes=max_file_bytes,
        )

        image_audit = None
        if fmt_lower == SupportedFormat.IMAGE_MANIFEST.value:
            image_audit = cls.inspect_image_manifest(
                df=df,
                image_root_dir=image_root_dir,
                dataset_name=dataset_name,
                provenance_classification=prov_enum.value,
                source=source,
                source_reference=source_reference,
                collection_methodology=collection_methodology,
                license_name=license_name,
            )

        source_checksum = cls.compute_sha256_bytes(raw_bytes)

        # Infer basic schemas ONLY from actual columns without fabricating descriptions
        inferred_feature_schema = feature_schema or {col: str(df[col].dtype) for col in df.columns}
        inferred_label_schema = label_schema or {}

        # Safe storage destination isolated by tenant directory
        root = storage_root or DEFAULT_MANAGED_DATA_DIR
        tenant_dir = f"farm_{farm_id}" if farm_id is not None else "global"
        stored_ext = Path(resolved_filename).suffix.lstrip(".").lower() or ser_fmt
        safe_fname = cls._sanitize_slug(f"{safe_ds_id}_{safe_ver}.{stored_ext}", f"data.{stored_ext}")
        dest_dir = root / tenant_dir / safe_ds_id / safe_ver
        dest_dir.mkdir(parents=True, exist_ok=True)
        dest_path = cls.validate_safe_relative_path(safe_fname, dest_dir)
        dest_path.write_bytes(raw_bytes)
        output_checksum = cls.compute_sha256_file(dest_path)

        try:
            rel_storage = str(dest_path.relative_to(REPO_ROOT))
        except ValueError:
            rel_storage = str(dest_path)

        # Quarantine synthetic datasets automatically and hold datasets with contradictory provenance
        if is_synthetic:
            approval_status = "QUARANTINED"
        elif image_audit and image_audit.get("invalid_provenance_count", 0) > 0:
            approval_status = "QUARANTINED"
        else:
            approval_status = "PENDING_REVIEW"

        persisted_transformation_cfg = dict(transformation_config) if isinstance(transformation_config, dict) else {}
        persisted_transformation_cfg.update({
            "resolved_format": fmt_lower,
            "serialization_format": ser_fmt,
            "stored_filename": safe_fname,
        })
        if image_audit is not None:
            persisted_transformation_cfg["image_manifest_audit"] = image_audit

        record = DatasetVersionRecord(
            version_id=version_id,
            scope_key=scope_key,
            dataset_id=safe_ds_id,
            dataset_name=dataset_name,
            domain=dom,
            version=safe_ver,
            parent_version=parent_version,
            farm_id=farm_id,
            pond_id=pond_id,
            source=source or "UNKNOWN",
            source_reference=source_reference or "UNKNOWN",
            license=license_name or "UNKNOWN",
            acquisition_date=acquisition_date or "UNKNOWN",
            species=species or "UNKNOWN",
            geographic_region=geographic_region or "UNKNOWN",
            collection_methodology=collection_methodology or "UNKNOWN",
            measurement_units=measurement_units or {},
            feature_schema=inferred_feature_schema,
            label_schema=inferred_label_schema,
            feature_schema_version=feature_schema_version,
            label_schema_version=label_schema_version,
            transformation_config=persisted_transformation_cfg,
            sample_count=int(len(df)),
            provenance_classification=prov_enum.value,
            is_synthetic=is_synthetic,
            source_checksum=source_checksum,
            output_checksum=output_checksum,
            storage_path=rel_storage,
            data_quality_status="PENDING_VALIDATION",
            approval_status=approval_status,
            training_eligible=False,
            is_immutable=True,
            creator_identity=creator_identity,
            created_at=datetime.now(timezone.utc),
        )
        db.add(record)
        db.commit()
        db.refresh(record)

        # Mirror metadata into DatasetRegistry without overwriting global defaults for conflicting IDs
        DatasetRegistry.register_versioned_dataset(
            DatasetMetadata(
                dataset_id=safe_ds_id,
                dataset_name=dataset_name,
                domain=dom,
                version=safe_ver,
                source_and_provenance=f"{prov_enum.value}: {source or 'UNKNOWN'}",
                license_or_usage=license_name or "UNKNOWN",
                collection_method=collection_methodology or "UNKNOWN",
                is_synthetic=is_synthetic,
                file_path=rel_storage,
                total_samples=int(len(df)),
                feature_definitions=inferred_feature_schema,
                label_definitions=inferred_label_schema,
                parameter_units=measurement_units or {},
                sha256_checksum=output_checksum,
                target_species=species or "UNKNOWN",
            ),
            version_record=record,
        )

        return record, df, image_audit
