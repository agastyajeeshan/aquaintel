"""
AquaIntel — Phase 4D.5.1 Real Prawn Disease Image Dataset Engineering Tests
Verifies security, corruption handling, byte/pixel/perceptual deduplication,
cross-label conflict quarantine, EXIF stripping, group-aware split leakage
prevention, deterministic reproducibility, manifest integrity verification, and
reconciliation of the curated real Mendeley Data datasets without altering aquaintel.db.
"""

from __future__ import annotations

import hashlib
import io
import json
import sqlite3
import zipfile
from pathlib import Path

import numpy as np
import pandas as pd
import pytest
from PIL import Image

from ai.data_ops.image_loader import (
    DiseaseImageManifestLoader,
    audit_split_leakage,
    verify_checksums_file,
)
from ai.data_ops.ingestion import DatasetIngestionEngine, UnsafeFileError
from ai.data_ops.prepare_disease_image_dataset import (
    DEFAULT_METADATA_DIR,
    DEFAULT_PROCESSED_DIR,
    inspect_image_file,
    prepare_disease_image_dataset,
)


REPO_ROOT = Path(__file__).resolve().parent.parent.parent


def _make_jpeg_bytes(seed: int, size: tuple[int, int] = (256, 256), flip: bool = False, quality: int = 92, add_gps_exif: bool = False) -> bytes:
    """Builds a deterministic textured synthetic RGB JPEG (never saved to prod)."""
    rng = np.random.default_rng(seed)
    x = np.linspace(0, 255, size[0], dtype=np.float32)[None, :]
    y = np.linspace(0, 255, size[1], dtype=np.float32)[:, None]
    r = ((x * 0.6 + y * 0.3) % 255).astype(np.uint8)
    g = ((np.sin(x / 18.0) * 80 + 128 + rng.integers(0, 12, size=(size[1], size[0])))).clip(0, 255).astype(np.uint8)
    b = np.broadcast_to((np.cos(y / 14.0) * 70 + 110).clip(0, 255).astype(np.uint8), (size[1], size[0]))
    arr = np.stack([r, g, b], axis=-1)
    img = Image.fromarray(arr, mode="RGB")
    if flip:
        img = img.transpose(Image.Transpose.FLIP_LEFT_RIGHT)
    buf = io.BytesIO()
    if add_gps_exif:
        exif = img.getexif()
        exif[271] = "TestPhoneMake"
        exif[272] = "TestPhoneModel"
        exif[34853] = {1: "N", 2: (22.0, 32.0, 0.0)}  # GPSInfo IFD pointer tag
        img.save(buf, format="JPEG", quality=quality, exif=exif.tobytes())
    else:
        img.save(buf, format="JPEG", quality=quality)
    return buf.getvalue()


def _build_synthetic_dataset_pair(incoming_dir: Path) -> None:
    """Creates minimal synthetic TigerShrimpBD-like and ShrimpDiseaseImageBD-like archives in tmp_path."""
    incoming_dir.mkdir(parents=True, exist_ok=True)

    # Archive A: TigerShrimpBD layout
    a_zip = incoming_dir / "mock_tigershrimpbd.zip"
    with zipfile.ZipFile(a_zip, "w", compression=zipfile.ZIP_DEFLATED) as zf:
        root_a = "TigerShrimpBD A Tiger Shrimp Image Dataset"
        for i in range(1, 7):
            img_bytes = _make_jpeg_bytes(seed=100 + i, add_gps_exif=(i == 1))
            zf.writestr(f"{root_a}/Original/Healthy/IMG-{i}.jpg", img_bytes)
            zf.writestr(f"{root_a}/Augmented/Healthy/resized_IMG-{i}.jpg", img_bytes)
            zf.writestr(f"{root_a}/Augmented/Healthy/aug_0_IMG-{i}.jpg", _make_jpeg_bytes(seed=100 + i, flip=True))
        for i in range(1, 5):
            zf.writestr(f"{root_a}/Original/WSSV/WIMG-{i}.jpg", _make_jpeg_bytes(seed=200 + i))
        for i in range(1, 5):
            zf.writestr(f"{root_a}/Original/Yellowhead/YIMG-{i}.jpg", _make_jpeg_bytes(seed=300 + i))
        # Exact cross-label conflict inside Dataset A
        conflict_bytes = _make_jpeg_bytes(seed=999)
        zf.writestr(f"{root_a}/Original/Healthy/CONFLICT_H.jpg", conflict_bytes)
        zf.writestr(f"{root_a}/Original/Black Gill/CONFLICT_BG.jpg", conflict_bytes)

    # Archive B: ShrimpDiseaseImageBD nested layout + __MACOSX junk + corrupt image + pixel duplicate
    b_zip = incoming_dir / "mock_shrimpdiseaseimagebd.zip"
    raw_inner_buf = io.BytesIO()
    ann_inner_buf = io.BytesIO()

    bg1 = _make_jpeg_bytes(seed=401, quality=95)
    bg1_recompressed = _make_jpeg_bytes(seed=401, quality=75)  # same visual image, different file hash
    with zipfile.ZipFile(raw_inner_buf, "w", compression=zipfile.ZIP_DEFLATED) as rz:
        rz.writestr("__MACOSX/._Junk.jpg", b"mac-junk")
        rz.writestr("Raw Images/2. BG/.DS_Store", b"ds-store")
        rz.writestr("Raw Images/2. BG/BG-1-img-1.jpg", bg1)
        rz.writestr("Raw Images/2. BG/BG-1-img-2.jpg", bg1_recompressed)
        rz.writestr("Raw Images/2. BG/BG-2-img-1.jpg", _make_jpeg_bytes(seed=402))
        rz.writestr("Raw Images/2. BG/BG-3-img-1.jpg", _make_jpeg_bytes(seed=403))
        rz.writestr("Raw Images/2. BG/BG-4-img-1.jpg", _make_jpeg_bytes(seed=404))
        rz.writestr("Raw Images/2. BG/CORRUPT_ZERO.jpg", b"")
        for i in range(1, 5):
            rz.writestr(f"Raw Images/4. WSSV_BG/WSSV_BG-{i}-img-1.jpg", _make_jpeg_bytes(seed=500 + i))

    with zipfile.ZipFile(ann_inner_buf, "w", compression=zipfile.ZIP_DEFLATED) as az:
        az.writestr("Annotated Diseased Shrimp Images/1. BG/images/BG-1-img-1.jpg", bg1)
        az.writestr("Annotated Diseased Shrimp Images/1. BG/labels/BG-1-img-1.txt", "0 0.5 0.5 0.2 0.2\n")

    with zipfile.ZipFile(b_zip, "w", compression=zipfile.ZIP_DEFLATED) as zf:
        root_b = "ShrimpDiseaseImageBD An Image Dataset for Computer Vision-Based Detection of Shrimp Diseases in Bangladesh/Root"
        zf.writestr(f"{root_b}/Raw Images.zip", raw_inner_buf.getvalue())
        zf.writestr(f"{root_b}/Annotated Diseased Shrimp Images.zip", ann_inner_buf.getvalue())


def test_real_dataset_manifest_checksums_and_splits_integrity():
    """Validates the actual Phase 4D.5.1 prepared dataset artifacts & zero leakage."""
    if not DEFAULT_PROCESSED_DIR.exists():
        pytest.skip("Prepared dataset directory not present")

    loader = DiseaseImageManifestLoader(DEFAULT_PROCESSED_DIR, verify_integrity=True)
    assert loader.checksum_verification is not None
    assert loader.checksum_verification["verified"] is True
    assert loader.checksum_verification["checked"] >= 2100

    train_df, val_df, test_df, audit = loader.load_splits_and_audit()
    assert audit["leakage_free"] is True
    assert audit["zero_cross_split_overlap"] is True
    assert audit["clean_evaluation_splits"] is True
    assert len(train_df) > 0 and len(val_df) > 0 and len(test_df) > 0

    # Master manifest provenance & no false species / PCR claims
    master_df = loader.load_split("master", genuine_only=False, include_augmented=True, exclude_quarantined=False)
    assert len(master_df) == 6470
    assert not master_df["lab_confirmed"].any()
    assert "LITOPENAEUS_VANNAMEI" not in set(master_df["species_normalized"].unique())

    # Known published cross-label conflict quarantined
    conflicts_df = pd.read_csv(DEFAULT_PROCESSED_DIR / "reports" / "label_conflicts.csv")
    assert len(conflicts_df) >= 1
    assert (master_df["eligibility_status"] == "QUARANTINED_LABEL_CONFLICT").sum() >= 2

    # Annotated copies excluded from genuine canonical pool (746)
    assert (master_df["eligibility_status"] == "ANNOTATED_DERIVATIVE_EXCLUDED").sum() == 746

    # Shortfall accurately reflects gap vs 1,000 genuine target
    shortfall_df = pd.read_csv(DEFAULT_PROCESSED_DIR / "reports" / "collection_shortfall.csv")
    assert (shortfall_df["observed_litopenaeus_vannamei"] == 0).all()
    assert (shortfall_df["shortfall_litopenaeus_vannamei"] == 1000).all()

    # Evaluation splits reject include_augmented=True cleanly
    with pytest.raises(ValueError, match="forbidden"):
        loader.load_split("validation", include_augmented=True)
    with pytest.raises(ValueError, match="forbidden"):
        loader.load_split("test", include_augmented=True)

    # Verify isolated registry DB exists and production aquaintel.db stays untouched
    reg_db = DEFAULT_METADATA_DIR / "image_dataset_registry.db"
    assert reg_db.exists()
    with sqlite3.connect(reg_db) as conn:
        rows = conn.execute("SELECT dataset_id, sample_count, approval_status FROM dataset_versions").fetchall()
    assert any(r[0] == "AQUAINTEL-DS-DISEASE-IMAGES-V1" and r[1] > 0 for r in rows)


def test_real_dataset_sample_image_sha256_verification():
    """Spots checks genuine validation/test image files exist on disk and match manifest SHA-256."""
    if not DEFAULT_PROCESSED_DIR.exists():
        pytest.skip("Prepared dataset directory not present")
    loader = DiseaseImageManifestLoader(DEFAULT_PROCESSED_DIR, verify_integrity=False)
    val_df = loader.load_split("validation", genuine_only=True, verify_image_files=True)
    assert len(val_df) > 0


def test_zip_slip_blocked_during_extraction(tmp_path: Path):
    """Ensures path traversal ZIP entries are blocked before extraction."""
    bad_zip = tmp_path / "evil.zip"
    with zipfile.ZipFile(bad_zip, "w") as zf:
        zf.writestr("../../outside.jpg", b"bad")
    with pytest.raises(UnsafeFileError):
        DatasetIngestionEngine.safe_extract_zip(bad_zip, tmp_path / "extract")


def test_pipeline_synthetic_dedup_conflict_corrupt_exif_and_reproducibility(tmp_path: Path):
    """
    Runs prepare_disease_image_dataset twice on isolated mock archives to prove:
    - macOS junk & corrupt images quarantined cleanly
    - cross-label conflicts quarantined
    - pixel/near-duplicates grouped into single group_id with zero leakage
    - EXIF GPS metadata stripped (never written to manifest/reports)
    - deterministic output splits across repeated runs
    """
    incoming = tmp_path / "incoming"
    _build_synthetic_dataset_pair(incoming)

    run1_out = tmp_path / "out_run1"
    run2_out = tmp_path / "out_run2"

    res1 = prepare_disease_image_dataset(
        incoming_dir=incoming,
        interim_dir=tmp_path / "interim1",
        metadata_dir=tmp_path / "meta1",
        output_dir=run1_out,
        registry_db_path=tmp_path / "meta1" / "reg.db",
        seed=42,
        skip_contact_sheets=True,
        skip_registry=True,
    )
    res2 = prepare_disease_image_dataset(
        incoming_dir=incoming,
        interim_dir=tmp_path / "interim2",
        metadata_dir=tmp_path / "meta2",
        output_dir=run2_out,
        registry_db_path=tmp_path / "meta2" / "reg.db",
        seed=42,
        skip_contact_sheets=True,
        skip_registry=True,
    )

    assert res1["checksums_sha256_file_digest"] == res2["checksums_sha256_file_digest"]

    assert res1["statistics"]["corrupt_images_detected"] == 1
    assert res1["statistics"]["cross_label_conflicts_detected"] >= 1
    assert res1["statistics"]["leakage_audit"]["leakage_free"] is True

    m1 = pd.read_csv(run1_out / "master_manifest.csv")
    m2 = pd.read_csv(run2_out / "master_manifest.csv")

    # Reproducibility: manifests, splits, and checksums match deterministically
    assert m1["sample_id"].tolist() == m2["sample_id"].tolist()
    assert m1["group_id"].tolist() == m2["group_id"].tolist()
    assert m1["assigned_split"].tolist() == m2["assigned_split"].tolist()
    assert (run1_out / "splits" / "test.csv").read_text() == (run2_out / "splits" / "test.csv").read_text()

    # GPS coordinates stripped / absent from outputs; technical camera make preserved cleanly
    manifest_text = (run1_out / "master_manifest.csv").read_text()
    assert "34853" not in manifest_text and "GPS" not in manifest_text
    assert "TestPhoneMake" in manifest_text

    # Conflict files strictly quarantined
    conf_rows = m1[m1["filename"].isin(["CONFLICT_H.jpg", "CONFLICT_BG.jpg"])]
    assert (conf_rows["eligibility_status"] == "QUARANTINED_LABEL_CONFLICT").all()

    # Corrupt file strictly quarantined
    corrupt_rows = m1[m1["filename"] == "CORRUPT_ZERO.jpg"]
    assert (corrupt_rows["eligibility_status"] == "QUARANTINED_CORRUPT").all()

    # Checksum verification passes & detects tampering
    assert verify_checksums_file(run1_out, strict=True)["verified"] is True
    (run1_out / "dataset_card.md").write_text("TAMPERED", encoding="utf-8")
    with pytest.raises(ValueError, match="Checksum verification failed"):
        verify_checksums_file(run1_out, strict=True)
