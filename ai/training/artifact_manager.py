"""
AquaIntel — Safe Immutable Model Artifact Manager
Handles atomic artifact publication, SHA-256 verification, safe deserialization,
and immutable version storage without overwriting approved production artifacts.
"""

import hashlib
import hmac
import json
import os
import tempfile
import uuid
from datetime import datetime, timezone
from pathlib import Path
from typing import Dict, Any, Optional, Tuple

import joblib

try:
    from app.models import ModelArtifactRecord
except ImportError:
    from backend.app.models.models import ModelArtifactRecord

REPO_ROOT = Path(__file__).resolve().parent.parent.parent
DEFAULT_CANDIDATES_DIR = REPO_ROOT / "ai" / "artifacts" / "candidates"


class ArtifactIntegrityError(RuntimeError):
    """Raised when artifact checksum verification or safe loading checks fail."""


class ModelArtifactManager:
    """
    Publishes, verifies, and safely loads immutable versioned model artifacts.
    Strictly forbids loading untrusted serialized blobs or overwriting approved artifacts.
    """

    ALLOWED_FORMATS = {"json_params", "joblib_sklearn_verified"}

    @staticmethod
    def compute_sha256(path: Path) -> str:
        sha = hashlib.sha256()
        with open(path, "rb") as f:
            for chunk in iter(lambda: f.read(65536), b""):
                sha.update(chunk)
        return sha.hexdigest()

    @classmethod
    def publish_artifact(
        cls,
        db: Any,
        model_id: str,
        model_version: str,
        domain: str,
        artifact_obj: Any,
        artifact_format: str,
        dataset_version_id: str,
        feature_schema_version: str,
        preprocessing_config: Dict[str, Any],
        training_config: Dict[str, Any],
        dependency_versions: Dict[str, str],
        training_job_id: Optional[str] = None,
        evaluation_id: Optional[str] = None,
        farm_id: Optional[int] = None,
        is_synthetic: bool = False,
        artifacts_root: Optional[Path] = None,
    ) -> ModelArtifactRecord:
        """
        Atomically writes a model artifact to versioned storage and persists ModelArtifactRecord.
        Refuses to overwrite an existing artifact version.
        """
        fmt = artifact_format.lower().strip()
        if fmt not in cls.ALLOWED_FORMATS:
            raise ValueError(f"Unsupported/unsafe artifact format '{artifact_format}'. Allowed: {sorted(cls.ALLOWED_FORMATS)}")

        scope_key = f"farm:{farm_id}" if farm_id is not None else "global"
        existing = db.query(ModelArtifactRecord).filter(
            ModelArtifactRecord.scope_key == scope_key,
            ModelArtifactRecord.model_id == model_id,
            ModelArtifactRecord.model_version == model_version,
        ).first()
        if existing:
            raise ArtifactIntegrityError(
                f"Immutability violation: Artifact '{model_id}:{model_version}' already exists in scope '{scope_key}'."
            )

        safe_id = "".join(c if c.isalnum() or c in "-_." else "_" for c in model_id)
        safe_ver = "".join(c if c.isalnum() or c in "-_." else "_" for c in model_version)
        tenant_dir = f"farm_{farm_id}" if farm_id is not None else "global"

        root = (artifacts_root or DEFAULT_CANDIDATES_DIR).resolve()
        dest_dir = (root / tenant_dir / safe_id / safe_ver).resolve()
        dest_dir.mkdir(parents=True, exist_ok=True)

        ext = "json" if fmt == "json_params" else "joblib"
        final_path = dest_dir / f"model.{ext}"
        if final_path.exists():
            raise ArtifactIntegrityError(f"Artifact file already exists at '{final_path}'.")

        tmp_path = dest_dir / f".tmp_{uuid.uuid4().hex}.{ext}"
        try:
            if fmt == "json_params":
                tmp_path.write_text(json.dumps(artifact_obj, indent=2, default=str), encoding="utf-8")
            else:
                joblib.dump(artifact_obj, tmp_path, compress=3)
            os.replace(tmp_path, final_path)
        except Exception:
            if tmp_path.exists():
                tmp_path.unlink(missing_ok=True)
            raise

        checksum = cls.compute_sha256(final_path)
        try:
            rel_loc = str(final_path.relative_to(REPO_ROOT))
        except ValueError:
            rel_loc = str(final_path)

        rec = ModelArtifactRecord(
            artifact_id=f"ART-{uuid.uuid4().hex[:12].upper()}",
            scope_key=scope_key,
            model_id=model_id,
            model_version=model_version,
            domain=domain.upper(),
            farm_id=farm_id,
            artifact_location=rel_loc,
            artifact_format=fmt,
            artifact_checksum=checksum,
            dataset_version_id=dataset_version_id,
            feature_schema_version=feature_schema_version,
            preprocessing_config=preprocessing_config,
            training_config=training_config,
            evaluation_id=evaluation_id,
            dependency_versions=dependency_versions,
            training_job_id=training_job_id,
            is_synthetic=is_synthetic,
            approval_status="EXPERIMENTAL" if is_synthetic else "CANDIDATE",
            created_at=datetime.now(timezone.utc),
        )
        db.add(rec)
        db.commit()
        db.refresh(rec)
        return rec

    @classmethod
    def get_artifact_record(
        cls,
        db: Any,
        model_id: str,
        model_version: str,
        farm_id: Optional[int] = None,
    ) -> Optional[ModelArtifactRecord]:
        q = db.query(ModelArtifactRecord).filter(
            ModelArtifactRecord.model_id == model_id,
            ModelArtifactRecord.model_version == model_version,
        )
        if farm_id is not None:
            # Prefer exact tenant-owned artifact; only fall back to global artifact when unambiguous
            rec = q.filter(ModelArtifactRecord.farm_id == farm_id).first()
            if rec:
                return rec
        return q.order_by(ModelArtifactRecord.created_at.desc()).first()

    @classmethod
    def verify_and_load_artifact(
        cls,
        db: Any,
        model_id: str,
        model_version: str,
        farm_id: Optional[int] = None,
        allow_global: bool = True,
    ) -> Tuple[Any, ModelArtifactRecord]:
        """
        Verifies tenant ownership, trusted artifact format, and SHA-256 integrity
        against DB metadata BEFORE deserializing from disk.
        Raises ArtifactIntegrityError or PermissionError on tamper or unauthorized access.
        """
        rec = cls.get_artifact_record(db, model_id, model_version, farm_id=farm_id)
        if not rec:
            raise LookupError(f"Artifact metadata not found for '{model_id}:{model_version}'.")

        if rec.farm_id is None and not allow_global:
            raise PermissionError(f"Global model artifact '{model_id}:{model_version}' requires platform authorization.")
        if rec.farm_id is not None and farm_id is not None and rec.farm_id != farm_id:
            raise PermissionError(
                f"Tenant isolation: Model artifact '{model_id}:{model_version}' belongs to farm {rec.farm_id}."
            )

        if rec.artifact_format not in cls.ALLOWED_FORMATS:
            raise ArtifactIntegrityError(f"Blocked unsafe artifact format '{rec.artifact_format}'.")

        path = Path(rec.artifact_location)
        resolved = (REPO_ROOT / path).resolve() if not path.is_absolute() else path.resolve()
        allowed_roots = [REPO_ROOT.resolve(), DEFAULT_CANDIDATES_DIR.resolve(), Path(tempfile.gettempdir()).resolve()]
        if not any(self_rel(resolved, r) for r in allowed_roots):
            raise ArtifactIntegrityError(f"Artifact path escapes trusted roots: '{rec.artifact_location}'.")
        if not resolved.exists() or not resolved.is_file():
            raise FileNotFoundError(f"Artifact file missing at '{rec.artifact_location}'.")

        actual_checksum = cls.compute_sha256(resolved)
        if not hmac.compare_digest(actual_checksum.lower(), (rec.artifact_checksum or "").lower()):
            raise ArtifactIntegrityError(
                f"Checksum mismatch for '{model_id}:{model_version}': "
                f"expected {rec.artifact_checksum}, computed {actual_checksum}."
            )

        if rec.artifact_format == "json_params":
            obj = json.loads(resolved.read_text(encoding="utf-8"))
        else:
            obj = joblib.load(resolved)
        return obj, rec


def self_rel(path: Path, root: Path) -> bool:
    try:
        path.relative_to(root)
        return True
    except ValueError:
        return False
