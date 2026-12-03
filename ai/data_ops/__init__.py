"""
AquaIntel — Phase 4D.4 Data Operations Package
Provides secure multi-format dataset ingestion, image manifest inspection,
structural & scientific data quality auditing, and immutable dataset versioning.
"""

from .ingestion import (
    DatasetIngestionEngine,
    DatasetIngestionError,
    DatasetIntegrityError,
    UnsafeFileError,
    ProvenanceClassification,
    SupportedFormat,
)
from .quality import DataQualityEngine

__all__ = [
    "DatasetIngestionEngine",
    "DatasetIngestionError",
    "DatasetIntegrityError",
    "UnsafeFileError",
    "ProvenanceClassification",
    "SupportedFormat",
    "DataQualityEngine",
]
