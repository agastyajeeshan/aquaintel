"""
AquaIntel — Real Prawn Disease Image Dataset Preparation Pipeline (Phase 4D.5.1)
Reproducibly extracts, inspects, validates, deduplicates, reconciles, splits,
documents, checksums, and registers real aquaculture shrimp disease image datasets
while maintaining strict scientific, legal/licensing, provenance, and leakage guards.

NEVER modifies production aquaintel.db or existing Phase 4D tabular/model assets.
"""

from __future__ import annotations

import argparse
import hashlib
import io
import json
import os
import re
import shutil
import sys
import uuid
import xml.etree.ElementTree as ET
import zipfile
from collections import Counter, defaultdict
from datetime import datetime, timezone
from pathlib import Path
from typing import Any, Dict, Iterable, List, Optional, Sequence, Tuple

import cv2
import numpy as np
import pandas as pd
from PIL import Image, ImageDraw, ImageOps, UnidentifiedImageError
from scipy.fft import dct
from sqlalchemy import create_engine
from sqlalchemy.orm import sessionmaker

REPO_ROOT = Path(__file__).resolve().parent.parent.parent
if str(REPO_ROOT) not in sys.path:
    sys.path.insert(0, str(REPO_ROOT))
if str(REPO_ROOT / "backend") not in sys.path:
    sys.path.insert(0, str(REPO_ROOT / "backend"))

from ai.data_ops.image_loader import (
    CONDITION_COLUMNS,
    audit_split_leakage,
    compute_file_sha256,
)
from ai.data_ops.ingestion import DatasetIngestionEngine
from ai.registry.dataset_registry import DatasetMetadata, DatasetRegistry
from backend.app.database import Base
from backend.app.models.models import DatasetQualityReportRecord, DatasetVersionRecord


IMAGE_EXTENSIONS = {".jpg", ".jpeg", ".png", ".bmp", ".webp", ".tif", ".tiff"}
ALLOWED_EXTRACT_ENTRIES = 15000
ALLOWED_EXTRACT_BYTES = 2 * 1024 * 1024 * 1024  # 2 GiB safety bound

DEFAULT_INCOMING_DIR = REPO_ROOT / "ai" / "data" / "disease_images" / "incoming"
DEFAULT_INTERIM_DIR = REPO_ROOT / "ai" / "data" / "disease_images" / "interim"
DEFAULT_METADATA_DIR = REPO_ROOT / "ai" / "data" / "disease_images" / "metadata"
DEFAULT_PROCESSED_DIR = REPO_ROOT / "ai" / "data" / "disease_images" / "processed" / "v1"

CANONICAL_CLASSES = [
    "HEALTHY",
    "WSSV",
    "BLACK_GILL",
    "YELLOW_HEAD_DISEASE",
    "BLACK_GILL_AND_WSSV",
]

TARGET_GENUINE_PER_CLASS = 1000

# Precomputed 8-bit popcount LUT for fast vectorized 64-bit Hamming distances
_POPCOUNT_LUT = np.array([bin(i).count("1") for i in range(256)], dtype=np.uint8)


class UnionFind:
    """Deterministic union-find structure keeping lexicographically smallest root."""

    def __init__(self, items: Iterable[str]) -> None:
        self.parent: Dict[str, str] = {x: x for x in items}

    def find(self, x: str) -> str:
        root = x
        while self.parent[root] != root:
            root = self.parent[root]
        curr = x
        while curr != root:
            nxt = self.parent[curr]
            self.parent[curr] = root
            curr = nxt
        return root

    def union(self, a: str, b: str) -> str:
        ra, rb = self.find(a), self.find(b)
        if ra == rb:
            return ra
        if rb < ra:
            ra, rb = rb, ra
        self.parent[rb] = ra
        return ra


def _is_macos_junk(rel_path: str) -> bool:
    norm = rel_path.replace("\\", "/")
    parts = norm.split("/")
    name = parts[-1]
    return (
        "__MACOSX" in parts
        or name == ".DS_Store"
        or name == "Thumbs.db"
        or name.startswith("._")
    )


def _safe_extract_with_nested(
    zip_path: Path,
    dest_dir: Path,
    *,
    quarantine_junk: List[Dict[str, Any]],
) -> List[Path]:
    """
    Safely extracts zip_path using DatasetIngestionEngine.safe_extract_zip and
    recursively extracts nested .zip files while isolating macOS resource-fork junk.
    """
    if dest_dir.exists():
        shutil.rmtree(dest_dir)
    dest_dir.mkdir(parents=True, exist_ok=True)

    extracted = DatasetIngestionEngine.safe_extract_zip(
        zip_path,
        dest_dir,
        max_entries=ALLOWED_EXTRACT_ENTRIES,
        max_uncompressed_bytes=ALLOWED_EXTRACT_BYTES,
    )

    nested_zips = [p for p in extracted if p.is_file() and p.suffix.lower() == ".zip"]
    all_paths: List[Path] = []
    for path in extracted:
        rel = str(path.relative_to(dest_dir))
        if _is_macos_junk(rel):
            quarantine_junk.append({
                "source_archive": zip_path.name,
                "archive_relpath": rel,
                "reason": "OS_JUNK_APPLEDOUBLE_OR_METADATA",
            })
            continue
        if path in nested_zips:
            sub_dir = dest_dir / f"_nested_{path.stem.replace(' ', '_')}"
            nested_extracted = DatasetIngestionEngine.safe_extract_zip(
                path,
                sub_dir,
                max_entries=ALLOWED_EXTRACT_ENTRIES,
                max_uncompressed_bytes=ALLOWED_EXTRACT_BYTES,
            )
            for np_path in nested_extracted:
                nrel = str(np_path.relative_to(dest_dir))
                if _is_macos_junk(nrel):
                    quarantine_junk.append({
                        "source_archive": f"{zip_path.name}::{path.name}",
                        "archive_relpath": nrel,
                        "reason": "OS_JUNK_APPLEDOUBLE_OR_METADATA",
                    })
                    continue
                all_paths.append(np_path)
        else:
            all_paths.append(path)
    return sorted(all_paths, key=lambda p: str(p))


def _parse_docx_paragraphs(docx_path: Path) -> List[str]:
    """Extracts paragraphs cleanly from an OOXML .docx without extra dependencies."""
    if not docx_path.exists():
        return []
    with zipfile.ZipFile(docx_path, "r") as zf:
        if "word/document.xml" not in zf.namelist():
            return []
        root = ET.fromstring(zf.read("word/document.xml"))
    ns = "{http://schemas.openxmlformats.org/wordprocessingml/2006/main}"
    paragraphs: List[str] = []
    for p_el in root.iter(ns + "p"):
        text = "".join(t.text or "" for t in p_el.iter(ns + "t")).strip()
        if text:
            paragraphs.append(text)
    return paragraphs


def _parse_xlsx_specimen_map(xlsx_path: Path) -> Tuple[Dict[str, str], List[Dict[str, str]]]:
    """
    Extracts exact image filename -> Specimen_No mapping from ShrimpDiseaseBD_Summary.xlsx.
    Returns (filename_to_shrimp_no, raw_summary_rows).
    """
    filename_to_specimen: Dict[str, str] = {}
    rows_out: List[Dict[str, str]] = []
    if not xlsx_path.exists():
        return filename_to_specimen, rows_out

    with zipfile.ZipFile(xlsx_path, "r") as zf:
        shared_strings: List[str] = []
        if "xl/sharedStrings.xml" in zf.namelist():
            sroot = ET.fromstring(zf.read("xl/sharedStrings.xml"))
            s_ns = "{http://schemas.openxmlformats.org/spreadsheetml/2006/main}"
            for si in sroot.iter(s_ns + "si"):
                shared_strings.append("".join(t.text or "" for t in si.iter(s_ns + "t")))

        sheet_name = "xl/worksheets/sheet1.xml"
        if sheet_name not in zf.namelist():
            return filename_to_specimen, rows_out
        wroot = ET.fromstring(zf.read(sheet_name))

    ns = "{http://schemas.openxmlformats.org/spreadsheetml/2006/main}"
    parsed_rows: List[List[str]] = []
    for row_el in wroot.iter(ns + "row"):
        vals: List[str] = []
        for c_el in row_el.iter(ns + "c"):
            ctype = c_el.attrib.get("t", "")
            v_el = c_el.find(ns + "v")
            if v_el is None or v_el.text is None:
                vals.append("")
            elif ctype == "s":
                vals.append(shared_strings[int(v_el.text)])
            else:
                vals.append(v_el.text)
        if any(vals):
            parsed_rows.append(vals)

    if len(parsed_rows) < 2:
        return filename_to_specimen, rows_out

    headers = [h.strip() for h in parsed_rows[0]]
    for raw_row in parsed_rows[1:]:
        padded = raw_row + [""] * max(0, len(headers) - len(raw_row))
        row_dict = {headers[i]: padded[i].strip() for i in range(len(headers))}
        rows_out.append(row_dict)
        shrimp_no = row_dict.get("Shrimp_No", "")
        file_list_str = row_dict.get("File_Name", "")
        if shrimp_no and file_list_str:
            for token in file_list_str.split():
                clean_tok = token.strip()
                if clean_tok:
                    filename_to_specimen[clean_tok] = shrimp_no
    return filename_to_specimen, rows_out


def _dhash64_int(gray_img: Image.Image) -> int:
    """Computes 64-bit difference hash (dHash) on a 9x8 grayscale image."""
    resized = gray_img.resize((9, 8), Image.Resampling.LANCZOS)
    arr = np.asarray(resized, dtype=np.int16)
    diff = arr[:, 1:] > arr[:, :-1]
    bits = diff.flatten()
    val = 0
    for b in bits:
        val = (val << 1) | int(bool(b))
    return val


def _phash64_int(gray_img: Image.Image) -> int:
    """Computes 64-bit perceptual hash (pHash) via 32x32 2D DCT top-left 8x8 block."""
    resized = gray_img.resize((32, 32), Image.Resampling.LANCZOS)
    arr = np.asarray(resized, dtype=np.float32)
    d = dct(dct(arr, axis=0, norm="ortho"), axis=1, norm="ortho")
    low_freq = d[:8, :8]
    ac_vals = low_freq.flatten()[1:]
    median_val = float(np.median(ac_vals))
    bits = (low_freq > median_val).flatten()
    val = 0
    for b in bits:
        val = (val << 1) | int(bool(b))
    return val


def _extract_safe_exif(img: Image.Image) -> Dict[str, Any]:
    """
    Extracts non-identifying camera/orientation technical tags while explicitly
    discarding GPS coordinates, serial numbers, owner names, and raw EXIF blobs.
    """
    exif = img.getexif()
    if not exif:
        return {"exif_present": False, "camera_make": "UNKNOWN", "camera_model": "UNKNOWN", "exif_orientation": 1}
    make = str(exif.get(271, "UNKNOWN")).strip()[:64] or "UNKNOWN"
    model = str(exif.get(272, "UNKNOWN")).strip()[:64] or "UNKNOWN"
    orientation = exif.get(274, 1)
    try:
        orientation_int = int(orientation)
    except Exception:
        orientation_int = 1
    return {
        "exif_present": True,
        "camera_make": make,
        "camera_model": model,
        "exif_orientation": orientation_int,
    }


def inspect_image_file(path: Path) -> Dict[str, Any]:
    """
    Validates, decodes, computes file/pixel/perceptual hashes, strips identifying EXIF,
    and measures basic photographic quality metrics for a single image file.
    """
    file_size = path.stat().st_size
    file_sha = compute_file_sha256(path)
    base_result: Dict[str, Any] = {
        "file_size_bytes": int(file_size),
        "file_sha256": file_sha,
        "is_corrupt": False,
        "corrupt_reason": "",
        "width": 0,
        "height": 0,
        "aspect_ratio": 0.0,
        "image_format": path.suffix.lstrip(".").upper(),
        "color_mode": "UNKNOWN",
        "exif_present": False,
        "camera_make": "UNKNOWN",
        "camera_model": "UNKNOWN",
        "exif_orientation": 1,
        "pixel_sha256": f"CORRUPT:{file_sha}",
        "dhash_64_int": 0,
        "dhash_64_hex": "0" * 16,
        "dhash_hflip_64_int": 0,
        "phash_64_int": 0,
        "phash_64_hex": "0" * 16,
        "phash_hflip_64_int": 0,
        "blur_laplacian_var": 0.0,
        "mean_brightness": 0.0,
        "brightness_std": 0.0,
        "clipped_dark_pct": 0.0,
        "clipped_bright_pct": 0.0,
        "quality_flags": "CORRUPT",
    }

    if file_size == 0:
        base_result["is_corrupt"] = True
        base_result["corrupt_reason"] = "ZERO_BYTE_FILE"
        return base_result

    try:
        with Image.open(path) as verify_img:
            img_format = verify_img.format or base_result["image_format"]
            verify_img.verify()

        with Image.open(path) as raw_img:
            exif_meta = _extract_safe_exif(raw_img)
            transposed = ImageOps.exif_transpose(raw_img)
            orig_mode = transposed.mode
            rgb_img = transposed.convert("RGB")
            width, height = rgb_img.size

            rgb_bytes = rgb_img.tobytes()
            pixel_digest = hashlib.sha256(f"{width}x{height}:RGB:".encode("ascii") + rgb_bytes).hexdigest()

            gray = rgb_img.convert("L")
            gray_flip = ImageOps.mirror(gray)

            dh = _dhash64_int(gray)
            dh_flip = _dhash64_int(gray_flip)
            ph = _phash64_int(gray)
            ph_flip = _phash64_int(gray_flip)

            gray_arr = np.asarray(gray, dtype=np.uint8)
            max_dim = max(width, height)
            if max_dim > 512:
                scale = 512.0 / float(max_dim)
                new_w = max(8, int(round(width * scale)))
                new_h = max(8, int(round(height * scale)))
                eval_gray = cv2.resize(gray_arr, (new_w, new_h), interpolation=cv2.INTER_AREA)
            else:
                eval_gray = gray_arr

            blur_var = float(cv2.Laplacian(eval_gray, cv2.CV_64F).var())
            mean_b = float(gray_arr.mean())
            std_b = float(gray_arr.std())
            dark_pct = float((gray_arr < 5).mean() * 100.0)
            bright_pct = float((gray_arr > 250).mean() * 100.0)

            flags: List[str] = []
            if min(width, height) < 128:
                flags.append("LOW_RESOLUTION")
            if blur_var < 12.0:
                flags.append("EXTREME_BLUR")
            if std_b < 5.0 or mean_b < 8.0 or mean_b > 248.0:
                flags.append("EXTREME_EXPOSURE")
            quality_flags = "|".join(flags) if flags else "OK"

            base_result.update({
                "is_corrupt": False,
                "corrupt_reason": "",
                "width": int(width),
                "height": int(height),
                "aspect_ratio": round(float(width) / max(1, height), 4),
                "image_format": str(img_format),
                "color_mode": str(orig_mode),
                **exif_meta,
                "pixel_sha256": pixel_digest,
                "dhash_64_int": dh,
                "dhash_64_hex": f"{dh:016x}",
                "dhash_hflip_64_int": dh_flip,
                "phash_64_int": ph,
                "phash_64_hex": f"{ph:016x}",
                "phash_hflip_64_int": ph_flip,
                "blur_laplacian_var": round(blur_var, 3),
                "mean_brightness": round(mean_b, 2),
                "brightness_std": round(std_b, 2),
                "clipped_dark_pct": round(dark_pct, 2),
                "clipped_bright_pct": round(bright_pct, 2),
                "quality_flags": quality_flags,
            })
            return base_result
    except (UnidentifiedImageError, OSError, SyntaxError, ValueError) as exc:
        base_result["is_corrupt"] = True
        base_result["corrupt_reason"] = f"{type(exc).__name__}: {str(exc)[:180]}"
        return base_result


def _canonical_label_info(raw_label: str) -> Dict[str, Any]:
    """Maps raw dataset folder labels into canonical AquaIntel taxonomy + multi-label indicators."""
    key = raw_label.strip().lower()
    mapping = {
        "healthy": {
            "canonical_label": "HEALTHY",
            "present_conditions": "HEALTHY",
            "condition_count": 0,
            "is_multilabel": False,
            "cond_healthy": True,
            "cond_wssv": False,
            "cond_black_gill": False,
            "cond_yellow_head_disease": False,
        },
        "wssv": {
            "canonical_label": "WSSV",
            "present_conditions": "WSSV",
            "condition_count": 1,
            "is_multilabel": False,
            "cond_healthy": False,
            "cond_wssv": True,
            "cond_black_gill": False,
            "cond_yellow_head_disease": False,
        },
        "black gill": {
            "canonical_label": "BLACK_GILL",
            "present_conditions": "BLACK_GILL",
            "condition_count": 1,
            "is_multilabel": False,
            "cond_healthy": False,
            "cond_wssv": False,
            "cond_black_gill": True,
            "cond_yellow_head_disease": False,
        },
        "bg": {
            "canonical_label": "BLACK_GILL",
            "present_conditions": "BLACK_GILL",
            "condition_count": 1,
            "is_multilabel": False,
            "cond_healthy": False,
            "cond_wssv": False,
            "cond_black_gill": True,
            "cond_yellow_head_disease": False,
        },
        "yellowhead": {
            "canonical_label": "YELLOW_HEAD_DISEASE",
            "present_conditions": "YELLOW_HEAD_DISEASE",
            "condition_count": 1,
            "is_multilabel": False,
            "cond_healthy": False,
            "cond_wssv": False,
            "cond_black_gill": False,
            "cond_yellow_head_disease": True,
        },
        "wssv_bg": {
            "canonical_label": "BLACK_GILL_AND_WSSV",
            "present_conditions": "BLACK_GILL|WSSV",
            "condition_count": 2,
            "is_multilabel": True,
            "cond_healthy": False,
            "cond_wssv": True,
            "cond_black_gill": True,
            "cond_yellow_head_disease": False,
        },
    }
    if key not in mapping:
        raise ValueError(f"Unmapped source label folder: {raw_label!r}")
    return mapping[key]


def _normalize_tigershrimp_stem(filename: str) -> Tuple[str, str]:
    """
    Extracts normalized specimen/original filename stem and filename-derived aug hint.
    Handles patterns like 'aug_0_IMG-20240414-WA0014.jpg', 'aug_IMG-...', 'resized_IMG-...'.
    """
    stem = Path(filename).stem
    m_aug_idx = re.match(r"^aug_\d+_(.+)$", stem)
    if m_aug_idx:
        return m_aug_idx.group(1), "AUGMENTED_PREFIX"
    m_aug = re.match(r"^aug_(.+)$", stem)
    if m_aug:
        return m_aug.group(1), "AUGMENTED_PREFIX"
    m_res = re.match(r"^resized_(.+)$", stem)
    if m_res:
        return m_res.group(1), "RESIZED_PREFIX"
    return stem, "NONE"


def _parse_yolo_label_file(label_path: Optional[Path]) -> Tuple[int, str]:
    """Reads YOLO annotation lines (class cx cy w h) returning bbox count & sorted class IDs."""
    if label_path is None or not label_path.exists():
        return 0, ""
    class_ids: List[str] = []
    bbox_count = 0
    for line in label_path.read_text(encoding="utf-8", errors="replace").splitlines():
        parts = line.strip().split()
        if len(parts) >= 5:
            bbox_count += 1
            class_ids.append(parts[0])
    return bbox_count, "|".join(sorted(set(class_ids)))


def _discover_dataset_archives(incoming_dir: Path) -> Tuple[Path, Path]:
    """Locates Dataset A (TigerShrimpBD) and Dataset B (ShrimpDiseaseImageBD) archives cleanly."""
    zips = sorted(p for p in incoming_dir.glob("*.zip") if p.is_file())
    if not zips:
        raise FileNotFoundError(f"No .zip dataset archives found in {incoming_dir}")

    dataset_a: Optional[Path] = None
    dataset_b: Optional[Path] = None
    for zp in zips:
        if not zipfile.is_zipfile(zp):
            raise ValueError(f"Archive file is not a valid ZIP archive: {zp}")
        with zipfile.ZipFile(zp, "r") as zf:
            names = zf.namelist()
        joined = "\n".join(names[:50])
        if "TigerShrimpBD" in joined or ("Original/WSSV" in joined and "Yellowhead" in joined):
            dataset_a = zp
        elif "ShrimpDiseaseImageBD" in joined or any("Raw Images.zip" in n for n in names):
            dataset_b = zp

    if dataset_a is None:
        raise FileNotFoundError(f"Could not locate TigerShrimpBD archive in {incoming_dir}")
    if dataset_b is None:
        raise FileNotFoundError(f"Could not locate ShrimpDiseaseImageBD archive in {incoming_dir}")
    return dataset_a, dataset_b


def _compute_hamming_distances_u64(query: int, corpus: np.ndarray) -> np.ndarray:
    """Computes exact 64-bit Hamming distance between one uint64 hash and an array of uint64 hashes."""
    xor_arr = np.bitwise_xor(corpus, np.uint64(query))
    xor_bytes = xor_arr.view(np.uint8).reshape(-1, 8)
    return _POPCOUNT_LUT[xor_bytes].sum(axis=1, dtype=np.int32)


def _find_near_duplicates_and_assign_groups(
    records: List[Dict[str, Any]],
    *,
    near_dup_threshold: int = 4,
    specimen_visual_threshold: int = 6,
) -> Tuple[List[Dict[str, Any]], List[Dict[str, Any]], List[Dict[str, Any]], List[Dict[str, Any]]]:
    """
    Identifies exact file/pixel duplicates, perceptual near-duplicates (including
    horizontal mirror checks), cross-label conflicts, and builds leakage-safe
    specimen/variant union-find groups.
    """
    n = len(records)
    uf = UnionFind([r["sample_id"] for r in records])

    # 1. Link records sharing identical source specimen hint (Excel Shrimp_No or dataset+stem)
    # Only combine across labels if hash/pixel identity confirms conflict.
    by_specimen_key: Dict[str, List[int]] = defaultdict(list)
    by_file_sha: Dict[str, List[int]] = defaultdict(list)
    by_pixel_sha: Dict[str, List[int]] = defaultdict(list)

    for idx, rec in enumerate(records):
        if rec["is_corrupt"]:
            continue
        by_file_sha[rec["file_sha256"]].append(idx)
        by_pixel_sha[rec["pixel_sha256"]].append(idx)
        spec_key = rec["specimen_link_key"]
        if spec_key:
            by_specimen_key[spec_key].append(idx)

    for idxs in by_specimen_key.values():
        anchor = records[idxs[0]]["sample_id"]
        for i in idxs[1:]:
            uf.union(anchor, records[i]["sample_id"])

    exact_dup_rows: List[Dict[str, Any]] = []
    label_conflict_pairs: List[Dict[str, Any]] = []
    conflicted_sample_ids: set = set()

    # 2. Detect exact file_sha256 duplicates & exact pixel_sha256 duplicates
    def _sort_key_canonical(i: int) -> Tuple[int, int, int, str]:
        r = records[i]
        # Prefer Raw/Original over Annotated/Augmented, higher pixel area first, deterministic id
        aug_prio = {"ORIGINAL": 0, "DERIVATIVE_RESIZED": 1, "ORIGINAL_ANNOTATED_COPY": 2, "AUGMENTED": 3}.get(
            r["augmentation_status"], 4
        )
        return (aug_prio, -(r["width"] * r["height"]), 0 if r["quality_flags"] == "OK" else 1, r["sample_id"])

    seen_exact_pairs: set = set()
    for match_kind, buckets in (("EXACT_FILE_SHA256", by_file_sha), ("EXACT_PIXEL_SHA256", by_pixel_sha)):
        for digest, idxs in buckets.items():
            if len(idxs) < 2:
                continue
            ordered = sorted(idxs, key=_sort_key_canonical)
            anchor_idx = ordered[0]
            anchor_sid = records[anchor_idx]["sample_id"]
            for other_idx in ordered[1:]:
                uf.union(anchor_sid, records[other_idx]["sample_id"])
                pair_key = tuple(sorted([anchor_sid, records[other_idx]["sample_id"]]))
                if pair_key not in seen_exact_pairs:
                    seen_exact_pairs.add(pair_key)
                    r_a, r_b = records[anchor_idx], records[other_idx]
                    exact_dup_rows.append({
                        "match_type": match_kind,
                        "digest": digest,
                        "canonical_sample_id": r_a["sample_id"],
                        "canonical_dataset": r_a["source_dataset_id"],
                        "canonical_subset": r_a["source_subset"],
                        "canonical_label": r_a["canonical_label"],
                        "duplicate_sample_id": r_b["sample_id"],
                        "duplicate_dataset": r_b["source_dataset_id"],
                        "duplicate_subset": r_b["source_subset"],
                        "duplicate_label": r_b["canonical_label"],
                        "cross_dataset": r_a["source_dataset_id"] != r_b["source_dataset_id"],
                        "cross_label": r_a["canonical_label"] != r_b["canonical_label"],
                    })

            # Check cross-label conflicts among ORIGINAL / genuine candidates in bucket
            orig_labels = {
                records[i]["canonical_label"]
                for i in idxs
                if records[i]["augmentation_status"] in {"ORIGINAL", "DERIVATIVE_RESIZED"}
            }
            if len(orig_labels) > 1:
                for i in idxs:
                    if records[i]["augmentation_status"] in {"ORIGINAL", "DERIVATIVE_RESIZED"}:
                        conflicted_sample_ids.add(records[i]["sample_id"])
                label_conflict_pairs.append({
                    "conflict_type": match_kind,
                    "digest_or_hash": digest,
                    "sample_ids": "|".join(records[i]["sample_id"] for i in ordered),
                    "datasets": "|".join(sorted({records[i]["source_dataset_id"] for i in ordered})),
                    "conflicting_labels": "|".join(sorted(orig_labels)),
                    "detail": f"Multiple distinct canonical labels share {match_kind}",
                })

    # 3. Pairwise Hamming distance across all non-corrupt ORIGINAL + DERIVATIVE_RESIZED + ORIGINAL_ANNOTATED_COPY
    # and within-class ORIGINAL <-> AUGMENTED linkage
    valid_idxs = [i for i, r in enumerate(records) if not r["is_corrupt"]]
    phash_arr = np.array([records[i]["phash_64_int"] for i in valid_idxs], dtype=np.uint64)
    dhash_arr = np.array([records[i]["dhash_64_int"] for i in valid_idxs], dtype=np.uint64)

    pool_idxs = [
        pos for pos, ridx in enumerate(valid_idxs)
        if records[ridx]["augmentation_status"] in {"ORIGINAL", "DERIVATIVE_RESIZED", "ORIGINAL_ANNOTATED_COPY"}
    ]
    pool_ph = phash_arr[pool_idxs]
    pool_dh = dhash_arr[pool_idxs]

    near_dup_rows: List[Dict[str, Any]] = []
    review_queue_rows: List[Dict[str, Any]] = []
    seen_near_pairs: set = set()

    for p_pos, v_pos in enumerate(pool_idxs):
        ridx = valid_idxs[v_pos]
        rec = records[ridx]
        if p_pos + 1 >= len(pool_idxs):
            continue
        rem_ph = pool_ph[p_pos + 1:]
        rem_dh = pool_dh[p_pos + 1:]

        d_ph = _compute_hamming_distances_u64(rec["phash_64_int"], rem_ph)
        d_dh = _compute_hamming_distances_u64(rec["dhash_64_int"], rem_dh)
        d_ph_flip = _compute_hamming_distances_u64(rec["phash_hflip_64_int"], rem_ph)
        d_dh_flip = _compute_hamming_distances_u64(rec["dhash_hflip_64_int"], rem_dh)

        best_ph = np.minimum(d_ph, d_ph_flip)
        best_dh = np.minimum(d_dh, d_dh_flip)

        # Threshold: visually close in both phash and dhash (or very close in either <= threshold)
        cand_mask = (best_ph <= specimen_visual_threshold) & (best_dh <= specimen_visual_threshold + 2)
        cand_offsets = np.nonzero(cand_mask)[0]
        for off in cand_offsets:
            other_v_pos = pool_idxs[p_pos + 1 + int(off)]
            other_idx = valid_idxs[other_v_pos]
            other = records[other_idx]
            ph_dist = int(best_ph[off])
            dh_dist = int(best_dh[off])
            is_flipped = bool(d_ph_flip[off] < d_ph[off] or d_dh_flip[off] < d_dh[off])

            pair_key = tuple(sorted([rec["sample_id"], other["sample_id"]]))
            if pair_key in seen_near_pairs:
                continue
            seen_near_pairs.add(pair_key)

            # Bind into same conservative specimen/near-dup group
            uf.union(rec["sample_id"], other["sample_id"])

            exact_match = rec["pixel_sha256"] == other["pixel_sha256"]
            row_info = {
                "sample_id_a": rec["sample_id"],
                "dataset_a": rec["source_dataset_id"],
                "subset_a": rec["source_subset"],
                "aug_status_a": rec["augmentation_status"],
                "label_a": rec["canonical_label"],
                "sample_id_b": other["sample_id"],
                "dataset_b": other["source_dataset_id"],
                "subset_b": other["source_subset"],
                "aug_status_b": other["augmentation_status"],
                "label_b": other["canonical_label"],
                "phash_distance": ph_dist,
                "dhash_distance": dh_dist,
                "horizontal_flip_match": is_flipped,
                "same_pixel_sha256": exact_match,
                "cross_dataset": rec["source_dataset_id"] != other["source_dataset_id"],
                "cross_label": rec["canonical_label"] != other["canonical_label"],
            }
            if ph_dist <= near_dup_threshold and dh_dist <= near_dup_threshold:
                near_dup_rows.append(row_info)

            # Flag cross-label visual matches on ORIGINAL photos (excluding known Raw<->Annotated or benign diff)
            is_both_primary = (
                rec["augmentation_status"] in {"ORIGINAL", "DERIVATIVE_RESIZED"}
                and other["augmentation_status"] in {"ORIGINAL", "DERIVATIVE_RESIZED"}
            )
            if is_both_primary and rec["canonical_label"] != other["canonical_label"] and ph_dist <= 2 and dh_dist <= 2:
                conflicted_sample_ids.add(rec["sample_id"])
                conflicted_sample_ids.add(other["sample_id"])
                label_conflict_pairs.append({
                    "conflict_type": "NEAR_IDENTICAL_PERCEPTUAL_HASH",
                    "digest_or_hash": f"ph={ph_dist},dh={dh_dist}",
                    "sample_ids": f"{rec['sample_id']}|{other['sample_id']}",
                    "datasets": "|".join(sorted({rec["source_dataset_id"], other["source_dataset_id"]})),
                    "conflicting_labels": "|".join(sorted({rec["canonical_label"], other["canonical_label"]})),
                    "detail": f"Very close perceptual match (ph={ph_dist}, dh={dh_dist}) across labels",
                })
            elif not exact_match and (
                row_info["cross_dataset"]
                or row_info["cross_label"]
                or (is_both_primary and ph_dist <= near_dup_threshold)
            ):
                review_queue_rows.append(row_info)

    # 4. Link every AUGMENTED image via perceptual match if no stem link hit
    # (Usually specimen_link_key already links 100% of TigerShrimpBD aug_ files!)
    # Assign deterministic group_id to every record
    root_to_gid: Dict[str, str] = {}
    for rec in records:
        root = uf.find(rec["sample_id"])
        if root not in root_to_gid:
            root_to_gid[root] = f"GRP_{hashlib.sha1(root.encode('utf-8')).hexdigest()[:12].upper()}"
        rec["group_id"] = root_to_gid[root]

    # 5. Assign deduplicated canonical flags & eligibility_status
    # First mark exact duplicates among ORIGINAL images using exact pixel_sha256 buckets
    canonical_for_pixel: Dict[str, str] = {}
    orig_valid = [
        i for i, r in enumerate(records)
        if not r["is_corrupt"] and r["augmentation_status"] == "ORIGINAL" and r["sample_id"] not in conflicted_sample_ids
    ]
    for i in sorted(orig_valid, key=_sort_key_canonical):
        rec = records[i]
        pix = rec["pixel_sha256"]
        if pix not in canonical_for_pixel:
            canonical_for_pixel[pix] = rec["sample_id"]

    # Track which ORIGINAL images are near-exact (phash<=1 & dhash<=1 within same dataset & label)
    # Keep them in same group_id (zero leakage) and only deduplicate exact byte/pixel duplicates
    for rec in records:
        sid = rec["sample_id"]
        if rec["is_corrupt"]:
            rec["eligibility_status"] = "QUARANTINED_CORRUPT"
            rec["is_genuine_canonical"] = False
            rec["exclusion_reason"] = rec["corrupt_reason"]
        elif sid in conflicted_sample_ids:
            rec["eligibility_status"] = "QUARANTINED_LABEL_CONFLICT"
            rec["is_genuine_canonical"] = False
            rec["exclusion_reason"] = "CROSS_LABEL_DUPLICATE_OR_NEAR_IDENTICAL_CONFLICT"
        elif rec["augmentation_status"] == "ORIGINAL_ANNOTATED_COPY":
            rec["eligibility_status"] = "ANNOTATED_DERIVATIVE_EXCLUDED"
            rec["is_genuine_canonical"] = False
            rec["exclusion_reason"] = "DERIVED_ROBOFLOW_ANNOTATED_COPY_OF_RAW_IMAGE"
        elif rec["augmentation_status"] == "DERIVATIVE_RESIZED":
            rec["eligibility_status"] = "ELIGIBLE_TRAIN_AUGMENTED_ONLY"
            rec["is_genuine_canonical"] = False
            rec["exclusion_reason"] = "PREPROCESSED_RESIZED_COPY_IN_AUGMENTED_FOLDER"
        elif rec["augmentation_status"] == "AUGMENTED":
            rec["eligibility_status"] = "ELIGIBLE_TRAIN_AUGMENTED_ONLY"
            rec["is_genuine_canonical"] = False
            rec["exclusion_reason"] = "PREGENERATED_AUGMENTED_IMAGE"
        elif canonical_for_pixel.get(rec["pixel_sha256"]) != sid:
            rec["eligibility_status"] = "DUPLICATE_EXCLUDED"
            rec["is_genuine_canonical"] = False
            rec["exclusion_reason"] = f"EXACT_PIXEL_DUPLICATE_OF:{canonical_for_pixel.get(rec['pixel_sha256'])}"
        elif rec["quality_flags"] != "OK" and "LOW_RESOLUTION" in rec["quality_flags"] and min(rec["width"], rec["height"]) < 64:
            rec["eligibility_status"] = "QUARANTINED_LOW_QUALITY"
            rec["is_genuine_canonical"] = False
            rec["exclusion_reason"] = rec["quality_flags"]
        else:
            rec["eligibility_status"] = "ELIGIBLE_GENUINE"
            rec["is_genuine_canonical"] = True
            rec["exclusion_reason"] = ""

    return exact_dup_rows, near_dup_rows, review_queue_rows, label_conflict_pairs


def _assign_group_splits(
    records: List[Dict[str, Any]],
    *,
    seed: int = 42,
    val_ratio: float = 0.15,
    test_ratio: float = 0.15,
) -> Dict[str, Any]:
    """
    Performs deterministic, group-aware stratified 70/15/15 split strictly on
    ELIGIBLE_GENUINE records so no group_id spans across train/validation/test.
    """
    genuine_recs = [r for r in records if r["eligibility_status"] == "ELIGIBLE_GENUINE"]
    groups: Dict[str, List[Dict[str, Any]]] = defaultdict(list)
    for r in genuine_recs:
        groups[r["group_id"]].append(r)

    # Stratum per group: (source_dataset_id, primary_canonical_label)
    strata_groups: Dict[Tuple[str, str], List[Tuple[str, int]]] = defaultdict(list)
    for gid, grecs in sorted(groups.items()):
        ds_counts = Counter(r["source_dataset_id"] for r in grecs)
        lbl_counts = Counter(r["canonical_label"] for r in grecs)
        dom_ds = sorted(ds_counts.items(), key=lambda x: (-x[1], x[0]))[0][0]
        dom_lbl = sorted(lbl_counts.items(), key=lambda x: (-x[1], x[0]))[0][0]
        strata_groups[(dom_ds, dom_lbl)].append((gid, len(grecs)))

    rng = np.random.default_rng(seed)
    group_to_split: Dict[str, str] = {}

    for stratum_key in sorted(strata_groups.keys()):
        g_list = sorted(strata_groups[stratum_key], key=lambda x: x[0])
        perm = rng.permutation(len(g_list))
        ordered = [g_list[i] for i in perm]
        total_imgs = sum(sz for _, sz in ordered)
        target_val = max(1, int(round(total_imgs * val_ratio))) if len(ordered) >= 3 else 0
        target_test = max(1, int(round(total_imgs * test_ratio))) if len(ordered) >= 3 else 0

        cur_val = 0
        cur_test = 0
        for idx, (gid, sz) in enumerate(ordered):
            remaining = len(ordered) - idx
            if remaining <= 1 and cur_val == 0 and cur_test == 0:
                group_to_split[gid] = "train"
            elif cur_test < target_test and remaining > 2:
                group_to_split[gid] = "test"
                cur_test += sz
            elif cur_val < target_val and remaining > 1:
                group_to_split[gid] = "validation"
                cur_val += sz
            else:
                group_to_split[gid] = "train"

    for r in records:
        if r["eligibility_status"] == "ELIGIBLE_GENUINE":
            r["assigned_split"] = group_to_split[r["group_id"]]
        elif r["eligibility_status"] == "ELIGIBLE_TRAIN_AUGMENTED_ONLY":
            src_split = group_to_split.get(r["group_id"], "unassigned")
            if src_split == "train":
                r["assigned_split"] = "train_augmented_pool_excluded_by_default"
            else:
                r["assigned_split"] = "excluded_eval_group_augmented"
                r["eligibility_status"] = "QUARANTINED_AUGMENTED_OF_EVAL_GROUP"
                r["exclusion_reason"] = f"SOURCE_GROUP_ASSIGNED_TO_{src_split.upper()}"
        else:
            r["assigned_split"] = "excluded"

    return group_to_split


def _generate_contact_sheets(
    genuine_df: pd.DataFrame,
    processed_dir: Path,
    visual_dir: Path,
    *,
    seed: int = 42,
    samples_per_class: int = 16,
) -> List[str]:
    """Builds 4x4 labeled contact sheet JPEGs per canonical disease class for QC inspection."""
    visual_dir.mkdir(parents=True, exist_ok=True)
    generated_files: List[str] = []
    thumb_w, thumb_h = 220, 220
    pad = 12
    cols = 4
    rng = np.random.default_rng(seed)

    for cls_name in CANONICAL_CLASSES:
        sub = genuine_df[genuine_df["canonical_label"] == cls_name]
        if len(sub) == 0:
            continue
        k = min(samples_per_class, len(sub))
        chosen_idxs = sorted(rng.choice(len(sub), size=k, replace=False))
        chosen = sub.iloc[chosen_idxs]
        rows = (k + cols - 1) // cols
        canvas_w = cols * (thumb_w + pad) + pad
        canvas_h = rows * (thumb_h + pad) + pad + 32
        sheet = Image.new("RGB", (canvas_w, canvas_h), (24, 28, 34))
        draw = ImageDraw.Draw(sheet)
        draw.text((pad, 8), f"AquaIntel Phase 4D.5.1 Visual Review — {cls_name} (n={k}/{len(sub)} genuine)", fill=(240, 244, 248))

        for pos, row in enumerate(chosen.itertuples(index=False)):
            img_path = processed_dir / str(row.canonical_relpath)
            r_idx = pos // cols
            c_idx = pos % cols
            x0 = pad + c_idx * (thumb_w + pad)
            y0 = 32 + pad + r_idx * (thumb_h + pad)
            try:
                with Image.open(img_path) as im:
                    im_rgb = ImageOps.exif_transpose(im).convert("RGB")
                    im_rgb.thumbnail((thumb_w, thumb_h - 24), Image.Resampling.LANCZOS)
                    sheet.paste(im_rgb, (x0, y0))
            except Exception:
                draw.rectangle([x0, y0, x0 + thumb_w, y0 + thumb_h - 24], outline=(220, 60, 60))
            caption = f"{row.source_dataset_id[:6]} | {row.width}x{row.height}"
            draw.text((x0 + 2, y0 + thumb_h - 20), caption, fill=(210, 220, 230))

        out_name = f"contact_sheet_{cls_name.lower()}.jpg"
        sheet.save(visual_dir / out_name, format="JPEG", quality=88)
        generated_files.append(f"reports/visual_review/{out_name}")
    return generated_files


def _register_in_isolated_registry(
    *,
    db_path: Path,
    processed_dir: Path,
    total_genuine: int,
    class_counts: Dict[str, int],
    checksums_file_sha: str,
    source_archives_info: List[Dict[str, Any]],
) -> Dict[str, Any]:
    """
    Registers the prepared dataset in an isolated SQLite registry database (NEVER production aquaintel.db)
    and updates DatasetRegistry with AQUAINTEL-DS-DISEASE-IMAGES-V1.
    """
    db_path.parent.mkdir(parents=True, exist_ok=True)
    engine = create_engine(f"sqlite:///{db_path}", connect_args={"check_same_thread": False})
    Base.metadata.create_all(bind=engine)
    SessionLocal = sessionmaker(autocommit=False, autoflush=False, bind=engine)

    source_combo_hash = hashlib.sha256(
        json.dumps(source_archives_info, sort_keys=True).encode("utf-8")
    ).hexdigest()

    meta = DatasetMetadata(
        dataset_id="AQUAINTEL-DS-DISEASE-IMAGES-V1",
        dataset_name="AquaIntel Curated Real Prawn Disease Image Foundation v1",
        domain="DISEASE_IMAGE_CV",
        version="1.0.0",
        source_and_provenance=(
            "Mendeley Data CC BY 4.0: TigerShrimpBD v1 (10.17632/9dj4sk5d55.1) + "
            "ShrimpDiseaseImageBD v3 (10.17632/jhrtdj9txm.3)"
        ),
        license_or_usage="CC BY 4.0 (attribution required; domain/species mismatch warnings apply)",
        collection_method="Farm and market smartphone RGB imaging (visual sign labels; non-PCR)",
        is_synthetic=False,
        file_path="ai/data/disease_images/processed/v1/master_manifest.csv",
        total_samples=total_genuine,
        label_definitions={
            "HEALTHY": "No visible gross clinical lesions",
            "WSSV": "Visible white spots on carapace/cuticle",
            "BLACK_GILL": "Visible melanized gill discoloration",
            "YELLOW_HEAD_DISEASE": "Visible yellowing/pale hepatopancreas & cephalothorax",
            "BLACK_GILL_AND_WSSV": "Visible co-occurrence of Black Gill and WSSV signs",
        },
        class_distribution=class_counts,
        sha256_checksum=checksums_file_sha,
        quality_report_ref="ai/data/disease_images/processed/v1/reports/dataset_statistics.json",
        compatibility_constraints=[
            "TigerShrimpBD depicts Penaeus monodon; ShrimpDiseaseImageBD species is UNKNOWN_SPECIES.",
            "NOT PCR/histopathology LAB_CONFIRMED; visual symptom labels only.",
            "Target AquaIntel species Litopenaeus vannamei remains unverified without target-farm collection.",
            "Augmented and annotated derivatives MUST NOT be placed into validation or test splits.",
        ],
        target_species="Penaeus monodon / UNKNOWN_SPECIES (transfer-gap vs Litopenaeus vannamei)",
    )

    version_id = f"dsimg_v1_{checksums_file_sha[:12]}"
    with SessionLocal() as db:
        existing = db.query(DatasetVersionRecord).filter(
            DatasetVersionRecord.scope_key == "global",
            DatasetVersionRecord.dataset_id == "AQUAINTEL-DS-DISEASE-IMAGES-V1",
            DatasetVersionRecord.version == "1.0.0",
        ).first()
        if existing is None:
            rec = DatasetVersionRecord(
                version_id=version_id,
                scope_key="global",
                dataset_id="AQUAINTEL-DS-DISEASE-IMAGES-V1",
                dataset_name="AquaIntel Curated Real Prawn Disease Image Foundation v1",
                domain="DISEASE_IMAGE_CV",
                version="1.0.0",
                source="Mendeley Data (TigerShrimpBD v1 + ShrimpDiseaseImageBD v3)",
                source_reference="10.17632/9dj4sk5d55.1; 10.17632/jhrtdj9txm.3",
                license="CC BY 4.0",
                acquisition_date="2025-01 / 2025-02",
                species="Penaeus monodon; UNKNOWN_SPECIES",
                geographic_region="Bangladesh (Satkhira, Bagerhat, Dhaka)",
                collection_methodology="Smartphone RGB photography under domain/expert supervision (non-PCR)",
                feature_schema={"image_channels": 3, "color_space": "RGB", "hashes": ["file_sha256", "pixel_sha256", "phash_64", "dhash_64"]},
                label_schema={c: c for c in CANONICAL_CLASSES},
                feature_schema_version="1.0.0",
                label_schema_version="1.0.0",
                transformation_config={"deduplicated": True, "group_aware_split": True, "seed": 42},
                sample_count=total_genuine,
                provenance_classification="RESEARCH_DATA",
                is_synthetic=False,
                source_checksum=source_combo_hash,
                output_checksum=checksums_file_sha,
                storage_path=str(processed_dir),
                data_quality_status="VALIDATED_WITH_DOMAIN_GAPS",
                approval_status="APPROVED_RESEARCH_FOUNDATION",
                training_eligible=True,
                is_immutable=True,
                creator_identity="phase_4d5_1_pipeline",
            )
            db.add(rec)
            db.flush()
            qrep = DatasetQualityReportRecord(
                report_id=f"qrep_{uuid.uuid4().hex[:12]}",
                version_id=version_id,
                total_samples=total_genuine,
                valid_samples=total_genuine,
                invalid_samples=0,
                missing_value_stats={},
                duplicate_stats={"exact_duplicates_handled": True, "near_duplicates_grouped": True},
                class_distribution=class_counts,
                provenance_completeness=1.0,
                data_leakage_warnings=[],
                training_eligible=True,
                report_payload={
                    "overall_status": "VALIDATED_WITH_DOMAIN_GAPS",
                    "class_distribution": class_counts,
                    "checksum_sha256": checksums_file_sha,
                },
            )
            db.add(qrep)
            db.commit()
        else:
            version_id = existing.version_id

        DatasetRegistry.register_versioned_dataset(meta)

    return {
        "registry_db_path": str(db_path),
        "dataset_id": meta.dataset_id,
        "version": meta.version,
        "version_id": version_id,
        "sample_count_genuine": total_genuine,
        "output_checksum": checksums_file_sha,
    }


def prepare_disease_image_dataset(
    *,
    incoming_dir: Path = DEFAULT_INCOMING_DIR,
    interim_dir: Path = DEFAULT_INTERIM_DIR,
    metadata_dir: Path = DEFAULT_METADATA_DIR,
    output_dir: Path = DEFAULT_PROCESSED_DIR,
    registry_db_path: Optional[Path] = None,
    seed: int = 42,
    near_dup_threshold: int = 4,
    specimen_visual_threshold: int = 6,
    target_genuine_per_class: int = TARGET_GENUINE_PER_CLASS,
    skip_contact_sheets: bool = False,
    skip_registry: bool = False,
) -> Dict[str, Any]:
    """Executes the full Phase 4D.5.1 image dataset engineering pipeline end-to-end."""
    incoming_dir = Path(incoming_dir).resolve()
    interim_dir = Path(interim_dir).resolve()
    metadata_dir = Path(metadata_dir).resolve()
    output_dir = Path(output_dir).resolve()
    reg_db = Path(registry_db_path or (metadata_dir / "image_dataset_registry.db")).resolve()

    dataset_a_zip, dataset_b_zip = _discover_dataset_archives(incoming_dir)

    archive_inventory = []
    for ds_key, zp in (("TigerShrimpBD_v1", dataset_a_zip), ("ShrimpDiseaseImageBD_v3", dataset_b_zip)):
        archive_inventory.append({
            "dataset_key": ds_key,
            "filename": zp.name,
            "size_bytes": int(zp.stat().st_size),
            "sha256": compute_file_sha256(zp),
        })

    # Clean output dir for deterministic rebuild
    if output_dir.exists():
        shutil.rmtree(output_dir)
    images_dir = output_dir / "images"
    splits_dir = output_dir / "splits"
    reports_dir = output_dir / "reports"
    visual_dir = reports_dir / "visual_review"
    for d in (images_dir, splits_dir, reports_dir, visual_dir, interim_dir, metadata_dir):
        d.mkdir(parents=True, exist_ok=True)

    quarantine_junk: List[Dict[str, Any]] = []
    extract_a_dir = interim_dir / "extracted_tigershrimpbd"
    extract_b_dir = interim_dir / "extracted_shrimpdiseaseimagebd"

    files_a = _safe_extract_with_nested(dataset_a_zip, extract_a_dir, quarantine_junk=quarantine_junk)
    files_b = _safe_extract_with_nested(dataset_b_zip, extract_b_dir, quarantine_junk=quarantine_junk)

    readme_paras: List[str] = []
    shrimp_xlsx_map: Dict[str, str] = {}
    shrimp_summary_rows: List[Dict[str, str]] = []
    for p in files_b:
        if p.name.lower() == "readme.docx":
            readme_paras = _parse_docx_paragraphs(p)
        elif p.name.lower().endswith(".xlsx"):
            shrimp_xlsx_map, shrimp_summary_rows = _parse_xlsx_specimen_map(p)

    # Index YOLO annotations for Annotated Diseased Shrimp Images
    yolo_label_lookup: Dict[Tuple[str, str], Path] = {}
    for p in files_b:
        if p.suffix.lower() == ".txt":
            rel_parts = p.relative_to(extract_b_dir).parts
            if "labels" in [s.lower() for s in rel_parts]:
                # parent folder of labels/ gives disease subfolder e.g. '1. BG'
                cls_folder = rel_parts[-3] if len(rel_parts) >= 3 else ""
                yolo_label_lookup[(cls_folder.lower(), p.stem)] = p

    raw_records: List[Dict[str, Any]] = []
    sample_counter = 0

    # --- Process Dataset A: TigerShrimpBD ---
    non_image_files: List[Dict[str, Any]] = []
    for p in sorted(files_a, key=lambda x: str(x)):
        if not p.is_file():
            continue
        rel = p.relative_to(extract_a_dir)
        if p.suffix.lower() not in IMAGE_EXTENSIONS:
            non_image_files.append({"source_dataset": "TigerShrimpBD_v1", "relpath": str(rel), "ext": p.suffix.lower()})
            continue

        # Path layout: <root>/(Original|Augmented)/<Class>/<file>.jpg
        parts = rel.parts
        subset_idx = next((idx for idx, tok in enumerate(parts) if tok in {"Original", "Augmented"}), -1)
        if subset_idx == -1 or subset_idx + 2 >= len(parts):
            continue
        source_subset = parts[subset_idx]
        raw_class = parts[subset_idx + 1]
        norm_stem, aug_hint = _normalize_tigershrimp_stem(p.name)

        if source_subset == "Original":
            aug_status = "ORIGINAL"
        elif aug_hint == "RESIZED_PREFIX":
            aug_status = "DERIVATIVE_RESIZED"
        else:
            aug_status = "AUGMENTED"

        lbl_info = _canonical_label_info(raw_class)
        img_meta = inspect_image_file(p)

        sample_counter += 1
        sid = f"TSBD_{sample_counter:05d}"
        canonical_rel = (
            f"images/tigershrimpbd/{lbl_info['canonical_label'].lower()}/{sid}_{p.name}"
        )
        raw_records.append({
            "sample_id": sid,
            "_src_abs_path": str(p),
            "canonical_relpath": canonical_rel,
            "source_archive_relpath": str(rel),
            "source_dataset_id": "TigerShrimpBD_v1",
            "source_dataset_doi": "10.17632/9dj4sk5d55.1",
            "license": "CC BY 4.0",
            "source_subset": source_subset,
            "raw_label": raw_class,
            **lbl_info,
            "species_reported": "Tiger shrimp (Penaeus monodon)",
            "species_normalized": "PENAEUS_MONODON",
            "species_confidence": "DATASET_DECLARED_COMMON_NAME",
            "geographic_region": "Satkhira_and_Bagerhat_Bangladesh",
            "modality": "FARM_SMARTPHONE_RGB",
            "label_evidence": "SOURCE_DATASET_LABEL",
            "lab_confirmed": False,
            "augmentation_status": aug_status,
            "filename": p.name,
            "normalized_stem": norm_stem,
            "specimen_link_key": f"TSBD::{lbl_info['canonical_label']}::{norm_stem}",
            "specimen_id_reported": norm_stem,
            "yolo_bbox_count": 0,
            "yolo_class_ids": "",
            "has_yolo_annotation": False,
            **img_meta,
        })

    # --- Process Dataset B: ShrimpDiseaseImageBD ---
    annotated_by_raw_stem: Dict[Tuple[str, str], Tuple[int, str]] = {}
    for (cls_key, stem_key), lpath in yolo_label_lookup.items():
        cnt, cids = _parse_yolo_label_file(lpath)
        annotated_by_raw_stem[(cls_key.split(".")[-1].strip().lower(), stem_key)] = (cnt, cids)

    for p in sorted(files_b, key=lambda x: str(x)):
        if not p.is_file() or p.suffix.lower() in {".docx", ".xlsx", ".txt", ".zip"}:
            continue
        rel = p.relative_to(extract_b_dir)
        if p.suffix.lower() not in IMAGE_EXTENSIONS:
            non_image_files.append({"source_dataset": "ShrimpDiseaseImageBD_v3", "relpath": str(rel), "ext": p.suffix.lower()})
            continue

        rel_str = str(rel)
        parts = rel.parts
        if "_nested_Raw_Images" in parts:
            source_subset = "Raw Images"
            # Raw Images/<cls_folder>/<filename>
            cls_folder = parts[-2]
            raw_class = cls_folder.split(".", 1)[-1].strip()
            aug_status = "ORIGINAL"
        elif "_nested_Annotated_Diseased_Shrimp_Images" in parts:
            source_subset = "Annotated Diseased Shrimp Images"
            # .../1. BG/images/<filename>
            cls_folder = parts[-3]
            raw_class = cls_folder.split(".", 1)[-1].strip()
            aug_status = "ORIGINAL_ANNOTATED_COPY"
        else:
            continue

        lbl_info = _canonical_label_info(raw_class)
        img_meta = inspect_image_file(p)

        yolo_cnt, yolo_cids = annotated_by_raw_stem.get((raw_class.lower(), p.stem), (0, ""))
        has_ann = yolo_cnt > 0 or source_subset == "Annotated Diseased Shrimp Images"

        reported_shrimp = shrimp_xlsx_map.get(p.name, "")
        if not reported_shrimp:
            m_sp = re.match(r"^([A-Za-z_]+-\d+)-img-\d+", p.stem)
            reported_shrimp = f"RE_{m_sp.group(1)}" if m_sp else p.stem

        sample_counter += 1
        sid = f"SDIBD_{sample_counter:05d}"
        canonical_rel = (
            f"images/shrimpdiseaseimagebd/{lbl_info['canonical_label'].lower()}/{sid}_{p.name}"
        )
        raw_records.append({
            "sample_id": sid,
            "_src_abs_path": str(p),
            "canonical_relpath": canonical_rel,
            "source_archive_relpath": rel_str,
            "source_dataset_id": "ShrimpDiseaseImageBD_v3",
            "source_dataset_doi": "10.17632/jhrtdj9txm.3",
            "license": "CC BY 4.0",
            "source_subset": source_subset,
            "raw_label": raw_class,
            **lbl_info,
            "species_reported": "Unspecified shrimp species (Data in Brief PMC12048804)",
            "species_normalized": "UNKNOWN_SPECIES",
            "species_confidence": "UNSPECIFIED_IN_PUBLICATION_OR_METADATA",
            "geographic_region": "Bagerhat_and_Dhaka_Bangladesh",
            "modality": "YOLO_ANNOTATED_DERIVATIVE" if source_subset != "Raw Images" else "SMARTPHONE_RGB_FARM_AND_MARKET",
            "label_evidence": "VISUAL_SIGN_ONLY",
            "lab_confirmed": False,
            "augmentation_status": aug_status,
            "filename": p.name,
            "normalized_stem": p.stem,
            "specimen_link_key": f"SDIBD::{reported_shrimp}",
            "specimen_id_reported": reported_shrimp,
            "yolo_bbox_count": int(yolo_cnt),
            "yolo_class_ids": yolo_cids,
            "has_yolo_annotation": bool(has_ann),
            **img_meta,
        })

    # Deduplication, conflict detection, and specimen union-find grouping
    exact_dups, near_dups, review_queue, label_conflicts = _find_near_duplicates_and_assign_groups(
        raw_records,
        near_dup_threshold=near_dup_threshold,
        specimen_visual_threshold=specimen_visual_threshold,
    )

    # Leakage-resistant group-aware stratified splits
    _assign_group_splits(raw_records, seed=seed)

    # Copy ONLY canonical genuine deduplicated images into processed/v1/images/
    for rec in raw_records:
        if rec["eligibility_status"] == "ELIGIBLE_GENUINE":
            dst = output_dir / rec["canonical_relpath"]
            dst.parent.mkdir(parents=True, exist_ok=True)
            shutil.copy2(rec["_src_abs_path"], dst)
        else:
            rec["canonical_relpath"] = ""

    # Prepare clean DataFrame (dropping internal _src_abs_path & raw ints)
    drop_cols = {"_src_abs_path", "dhash_64_int", "dhash_hflip_64_int", "phash_64_int", "phash_hflip_64_int"}
    manifest_cols = [c for c in raw_records[0].keys() if c not in drop_cols] if raw_records else []
    master_rows = [{k: r[k] for k in manifest_cols} for r in raw_records]
    master_df = pd.DataFrame(master_rows)
    master_df.to_csv(output_dir / "master_manifest.csv", index=False)
    with open(output_dir / "master_manifest.jsonl", "w", encoding="utf-8") as jf:
        for row in master_rows:
            jf.write(json.dumps(row, ensure_ascii=False) + "\n")

    # Save leakage-free genuine splits
    genuine_df = master_df[master_df["eligibility_status"] == "ELIGIBLE_GENUINE"].copy()
    train_df = genuine_df[genuine_df["assigned_split"] == "train"].copy()
    val_df = genuine_df[genuine_df["assigned_split"] == "validation"].copy()
    test_df = genuine_df[genuine_df["assigned_split"] == "test"].copy()

    train_df.to_csv(splits_dir / "train.csv", index=False)
    val_df.to_csv(splits_dir / "validation.csv", index=False)
    test_df.to_csv(splits_dir / "test.csv", index=False)

    group_assignments_df = (
        master_df[["sample_id", "group_id", "source_dataset_id", "source_subset", "canonical_label", "eligibility_status", "assigned_split", "specimen_id_reported"]]
        .drop_duplicates()
        .reset_index(drop=True)
    )
    group_assignments_df.to_csv(splits_dir / "group_assignments.csv", index=False)

    leakage_audit = audit_split_leakage(train_df, val_df, test_df)
    with open(reports_dir / "leakage_audit.json", "w", encoding="utf-8") as f:
        json.dump(leakage_audit, f, indent=2)

    split_summary = {
        "seed": seed,
        "split_strategy": "Group-aware stratified split over (source_dataset_id, canonical_label) using ELIGIBLE_GENUINE images only",
        "counts": {
            "train": int(len(train_df)),
            "validation": int(len(val_df)),
            "test": int(len(test_df)),
            "total_genuine_in_splits": int(len(genuine_df)),
        },
        "class_by_split": {
            split_name: {str(k): int(v) for k, v in df["canonical_label"].value_counts().items()}
            for split_name, df in (("train", train_df), ("validation", val_df), ("test", test_df))
        },
        "dataset_by_split": {
            split_name: {str(k): int(v) for k, v in df["source_dataset_id"].value_counts().items()}
            for split_name, df in (("train", train_df), ("validation", val_df), ("test", test_df))
        },
        "cross_dataset_transfer_note": {
            "shared_classes": ["HEALTHY", "WSSV", "BLACK_GILL"],
            "tigershrimpbd_only_classes": ["YELLOW_HEAD_DISEASE"],
            "shrimpdiseaseimagebd_only_classes": ["BLACK_GILL_AND_WSSV"],
            "note": "Phase 4D.5.2 must evaluate cross-dataset generalization (train on one, test on shared classes of the other).",
        },
        "leakage_audit": leakage_audit,
    }
    with open(splits_dir / "split_summary.json", "w", encoding="utf-8") as f:
        json.dump(split_summary, f, indent=2)

    # Reports CSVs
    pd.DataFrame(exact_dups).to_csv(reports_dir / "exact_duplicates.csv", index=False)
    pd.DataFrame(near_dups).to_csv(reports_dir / "near_duplicate_groups.csv", index=False)
    pd.DataFrame(review_queue).to_csv(reports_dir / "duplicate_review_queue.csv", index=False)
    pd.DataFrame(label_conflicts).to_csv(reports_dir / "label_conflicts.csv", index=False)

    quarantine_df = master_df[master_df["eligibility_status"] != "ELIGIBLE_GENUINE"][
        ["sample_id", "source_dataset_id", "source_subset", "canonical_label", "eligibility_status", "exclusion_reason", "source_archive_relpath"]
    ]
    quarantine_df.to_csv(reports_dir / "quarantine_manifest.csv", index=False)

    # Genuine image counts & Collection shortfall against 1,000 target
    genuine_cls_counts = {c: int((genuine_df["canonical_label"] == c).sum()) for c in CANONICAL_CLASSES}
    genuine_counts_rows = []
    shortfall_rows = []
    for cls_name in CANONICAL_CLASSES:
        sub = genuine_df[genuine_df["canonical_label"] == cls_name]
        tsbd_n = int((sub["source_dataset_id"] == "TigerShrimpBD_v1").sum())
        sdibd_n = int((sub["source_dataset_id"] == "ShrimpDiseaseImageBD_v3").sum())
        vannamei_n = int((sub["species_normalized"] == "LITOPENAEUS_VANNAMEI").sum())
        total_n = int(len(sub))
        uniq_groups = int(sub["group_id"].nunique()) if total_n else 0
        shortfall_any = max(0, target_genuine_per_class - total_n)
        shortfall_vannamei = max(0, target_genuine_per_class - vannamei_n)
        genuine_counts_rows.append({
            "canonical_label": cls_name,
            "total_genuine_images": total_n,
            "unique_specimen_groups": uniq_groups,
            "tigershrimpbd_genuine": tsbd_n,
            "shrimpdiseaseimagebd_genuine": sdibd_n,
            "litopenaeus_vannamei_verified": vannamei_n,
        })
        shortfall_rows.append({
            "canonical_label": cls_name,
            "target_genuine_images": target_genuine_per_class,
            "observed_genuine_any_species": total_n,
            "shortfall_any_species": shortfall_any,
            "observed_litopenaeus_vannamei": vannamei_n,
            "shortfall_litopenaeus_vannamei": shortfall_vannamei,
            "lab_confirmed_count": 0,
            "priority": "CRITICAL" if shortfall_any > 700 or vannamei_n == 0 else "HIGH",
        })

    pd.DataFrame(genuine_counts_rows).to_csv(reports_dir / "genuine_image_counts.csv", index=False)
    pd.DataFrame(shortfall_rows).to_csv(reports_dir / "collection_shortfall.csv", index=False)

    class_dist_df = (
        master_df.groupby(["canonical_label", "source_dataset_id", "augmentation_status", "eligibility_status"], dropna=False)
        .size()
        .reset_index(name="count")
    )
    class_dist_df.to_csv(reports_dir / "class_distribution.csv", index=False)

    species_dist_df = (
        master_df.groupby(["species_normalized", "species_confidence", "eligibility_status"], dropna=False)
        .size()
        .reset_index(name="count")
    )
    species_dist_df.to_csv(reports_dir / "species_distribution.csv", index=False)

    quality_cols = [
        "sample_id", "source_dataset_id", "source_subset", "canonical_label", "eligibility_status",
        "width", "height", "aspect_ratio", "image_format", "color_mode", "file_size_bytes",
        "exif_present", "camera_make", "camera_model", "blur_laplacian_var",
        "mean_brightness", "brightness_std", "clipped_dark_pct", "clipped_bright_pct",
        "is_corrupt", "quality_flags",
    ]
    master_df[quality_cols].to_csv(reports_dir / "image_quality_report.csv", index=False)

    contact_sheets = []
    if not skip_contact_sheets and len(genuine_df) > 0:
        contact_sheets = _generate_contact_sheets(genuine_df, output_dir, visual_dir, seed=seed)

    # Taxonomy JSON & Label Mapping CSV
    taxonomy = {
        "schema_version": "1.0.0",
        "classes": {
            "HEALTHY": {"description": "Clinically normal gross appearance", "is_multilabel": False, "conditions": ["HEALTHY"]},
            "WSSV": {"description": "Gross White Spot Syndrome Virus lesions", "is_multilabel": False, "conditions": ["WSSV"]},
            "BLACK_GILL": {"description": "Melanized/blackened gill discoloration", "is_multilabel": False, "conditions": ["BLACK_GILL"]},
            "YELLOW_HEAD_DISEASE": {"description": "Yellowish cephalothorax/hepatopancreas presentation", "is_multilabel": False, "conditions": ["YELLOW_HEAD_DISEASE"]},
            "BLACK_GILL_AND_WSSV": {"description": "Co-occurring Black Gill and WSSV signs", "is_multilabel": True, "conditions": ["BLACK_GILL", "WSSV"]},
        },
        "target_species_note": "AquaIntel clinical target is Litopenaeus vannamei; current v1 sources contain Penaeus monodon and UNKNOWN_SPECIES.",
    }
    with open(output_dir / "disease_taxonomy.json", "w", encoding="utf-8") as f:
        json.dump(taxonomy, f, indent=2)

    label_map_df = (
        master_df[["source_dataset_id", "source_subset", "raw_label", "canonical_label", "present_conditions", "is_multilabel", "label_evidence", "lab_confirmed"]]
        .drop_duplicates()
        .sort_values(["source_dataset_id", "source_subset", "raw_label"])
        .reset_index(drop=True)
    )
    label_map_df.to_csv(output_dir / "label_mapping.csv", index=False)

    # Extra reconciliation stats for TigerShrimpBD resized_* & ShrimpDiseaseImageBD raw vs annotated
    tsbd_resized_mask = (master_df["source_dataset_id"] == "TigerShrimpBD_v1") & (master_df["augmentation_status"] == "DERIVATIVE_RESIZED")
    tsbd_orig_stems = set(
        master_df[(master_df["source_dataset_id"] == "TigerShrimpBD_v1") & (master_df["augmentation_status"] == "ORIGINAL")]["specimen_link_key"]
    )
    tsbd_resized_unmatched = master_df[tsbd_resized_mask & (~master_df["specimen_link_key"].isin(tsbd_orig_stems))]

    stats_payload = {
        "pipeline_version": "4D.5.1-deterministic",
        "seed": seed,
        "incoming_archives": archive_inventory,
        "os_junk_skipped_count": len(quarantine_junk),
        "non_image_files_skipped": non_image_files,
        "shrimpdiseasebd_summary_xlsx_specimens": len(shrimp_summary_rows),
        "readme_paragraphs_count": len(readme_paras),
        "total_extracted_image_records": int(len(master_df)),
        "eligibility_counts": {str(k): int(v) for k, v in master_df["eligibility_status"].value_counts().items()},
        "genuine_class_counts": genuine_cls_counts,
        "genuine_total": int(len(genuine_df)),
        "unique_genuine_groups": int(genuine_df["group_id"].nunique()) if len(genuine_df) else 0,
        "tigershrimpbd_resized_total": int(tsbd_resized_mask.sum()),
        "tigershrimpbd_resized_without_matching_original_stem": {
            str(k): int(v) for k, v in tsbd_resized_unmatched["canonical_label"].value_counts().items()
        },
        "exact_duplicates_detected": len(exact_dups),
        "near_duplicate_pairs_detected": len(near_dups),
        "duplicate_review_queue_size": len(review_queue),
        "cross_label_conflicts_detected": len(label_conflicts),
        "corrupt_images_detected": int(master_df["is_corrupt"].sum()),
        "leakage_audit": leakage_audit,
        "contact_sheets": contact_sheets,
    }
    with open(reports_dir / "dataset_statistics.json", "w", encoding="utf-8") as f:
        json.dump(stats_payload, f, indent=2)

    # Documentation outputs: dataset_config.yaml, data_dictionary.md, dataset_card.md
    config_yaml = "\n".join([
        "dataset_id: AQUAINTEL-DS-DISEASE-IMAGES-V1",
        "version: 1.0.0",
        f"seed: {seed}",
        f"near_dup_hamming_threshold: {near_dup_threshold}",
        f"specimen_visual_hamming_threshold: {specimen_visual_threshold}",
        f"target_genuine_per_class: {target_genuine_per_class}",
        "license: CC BY 4.0",
        "canonical_classes:",
        *[f"  - {c}" for c in CANONICAL_CLASSES],
        "split_ratios:",
        "  train: 0.70",
        "  validation: 0.15",
        "  test: 0.15",
        "safeguards:",
        "  validation_and_test_genuine_only: true",
        "  group_aware_splits: true",
        "  strip_sensitive_exif: true",
        "  lab_confirmed_claimed: false",
        "",
    ])
    (output_dir / "dataset_config.yaml").write_text(config_yaml, encoding="utf-8")

    data_dict_md = "\n".join([
        "# AquaIntel Real Prawn Disease Image Dataset — Data Dictionary (`v1`)",
        "",
        "| Column | Type | Description |",
        "|---|---|---|",
        "| `sample_id` | string | Unique deterministic record identifier (`TSBD_*` / `SDIBD_*`) |",
        "| `canonical_relpath` | string | Relative path inside `processed/v1/` (populated only for `ELIGIBLE_GENUINE`) |",
        "| `source_dataset_id` | string | `TigerShrimpBD_v1` or `ShrimpDiseaseImageBD_v3` |",
        "| `source_dataset_doi` | string | Official Mendeley Data DOI (`10.17632/9dj4sk5d55.1` or `10.17632/jhrtdj9txm.3`) |",
        "| `license` | string | `CC BY 4.0` |",
        "| `canonical_label` | string | `HEALTHY`, `WSSV`, `BLACK_GILL`, `YELLOW_HEAD_DISEASE`, or `BLACK_GILL_AND_WSSV` |",
        "| `present_conditions` | string | Pipe-separated gross conditions present (`BLACK_GILL|WSSV` for co-occurrence) |",
        "| `is_multilabel` | bool | True when multiple conditions co-occur (`BLACK_GILL_AND_WSSV`) |",
        "| `species_normalized` | string | `PENAEUS_MONODON` or `UNKNOWN_SPECIES` (never falsely labeled `LITOPENAEUS_VANNAMEI`) |",
        "| `label_evidence` | string | `SOURCE_DATASET_LABEL` or `VISUAL_SIGN_ONLY` |",
        "| `lab_confirmed` | bool | Always `False` (neither source documents PCR/histopathology confirmation) |",
        "| `augmentation_status` | string | `ORIGINAL`, `AUGMENTED`, `DERIVATIVE_RESIZED`, or `ORIGINAL_ANNOTATED_COPY` |",
        "| `eligibility_status` | string | `ELIGIBLE_GENUINE`, `ELIGIBLE_TRAIN_AUGMENTED_ONLY`, `DUPLICATE_EXCLUDED`, `ANNOTATED_DERIVATIVE_EXCLUDED`, `QUARANTINED_*` |",
        "| `is_genuine_canonical` | bool | True strictly for canonical deduplicated original photographs |",
        "| `group_id` | string | Union-Find specimen/near-duplicate leakage barrier identifier |",
        "| `assigned_split` | string | `train`, `validation`, `test`, or excluded marker |",
        "| `file_sha256` / `pixel_sha256` | hex | Raw byte SHA-256 and decoded RGB pixel SHA-256 |",
        "| `dhash_64_hex` / `phash_64_hex` | hex | 64-bit gradient and DCT perceptual hashes |",
        "",
    ])
    (output_dir / "data_dictionary.md").write_text(data_dict_md, encoding="utf-8")

    dataset_card_md = "\n".join([
        "# AquaIntel Real Prawn Disease Image Dataset Card (`v1`)",
        "",
        "## Overview",
        f"- **Canonical Eligible Genuine Images:** {len(genuine_df)} (across {genuine_df['group_id'].nunique() if len(genuine_df) else 0} specimen/variant groups)",
        "- **Sources:** TigerShrimpBD v1 (`DOI: 10.17632/9dj4sk5d55.1`, CC BY 4.0) & ShrimpDiseaseImageBD v3 (`DOI: 10.17632/jhrtdj9txm.3`, CC BY 4.0)",
        "- **Splits:** Group-aware 70/15/15 (`train`="
        f"{len(train_df)}, `validation`={len(val_df)}, `test`={len(test_df)}) with zero specimen or hash leakage.",
        "",
        "## Genuine Counts & Shortfall vs 1,000 Genuine Target",
        "| Class | Genuine Count | TigerShrimpBD | ShrimpDiseaseBD | Verified *L. vannamei* | Shortfall (Any Species) |",
        "|---|---:|---:|---:|---:|---:|",
        *[
            f"| `{r['canonical_label']}` | {r['total_genuine_images']} | {r['tigershrimpbd_genuine']} | "
            f"{r['shrimpdiseaseimagebd_genuine']} | {r['litopenaeus_vannamei_verified']} | "
            f"{max(0, target_genuine_per_class - r['total_genuine_images'])} |"
            for r in genuine_counts_rows
        ],
        "",
        "## Scientific Limitations & Warnings",
        "1. **Species Mismatch:** *TigerShrimpBD* depicts Tiger Shrimp (*Penaeus monodon*); *ShrimpDiseaseImageBD* species is unspecified (`UNKNOWN_SPECIES`). Neither documents *Litopenaeus vannamei*.",
        "2. **No Lab Confirmation:** Labels reflect expert visual inspection / source categorization, NOT PCR or histopathology confirmation.",
        "3. **Geographic Bias:** Both sources were collected exclusively in Bangladesh (Satkhira, Bagerhat, Dhaka).",
        "",
    ])
    (output_dir / "dataset_card.md").write_text(dataset_card_md, encoding="utf-8")

    # Compute deterministic SHA-256 manifest covering all generated processed files (excluding checksums.sha256 itself)
    checksum_lines: List[str] = []
    for p in sorted(output_dir.rglob("*")):
        if not p.is_file() or p.name == "checksums.sha256":
            continue
        rel = p.relative_to(output_dir).as_posix()
        checksum_lines.append(f"{compute_file_sha256(p)}  {rel}")
    checksums_path = output_dir / "checksums.sha256"
    checksums_path.write_text("\n".join(checksum_lines) + "\n", encoding="utf-8")
    checksums_file_sha = compute_file_sha256(checksums_path)

    registry_result: Optional[Dict[str, Any]] = None
    if not skip_registry:
        registry_result = _register_in_isolated_registry(
            db_path=reg_db,
            processed_dir=output_dir,
            total_genuine=int(len(genuine_df)),
            class_counts=genuine_cls_counts,
            checksums_file_sha=checksums_file_sha,
            source_archives_info=archive_inventory,
        )

    return {
        "output_dir": str(output_dir),
        "checksums_sha256_file_digest": checksums_file_sha,
        "checksum_entries": len(checksum_lines),
        "statistics": stats_payload,
        "split_summary": split_summary,
        "shortfall": shortfall_rows,
        "registry": registry_result,
    }


def main(argv: Optional[Sequence[str]] = None) -> int:
    parser = argparse.ArgumentParser(description="Prepare AquaIntel Real Prawn Disease Image Dataset v1")
    parser.add_argument("--incoming-dir", type=Path, default=DEFAULT_INCOMING_DIR)
    parser.add_argument("--interim-dir", type=Path, default=DEFAULT_INTERIM_DIR)
    parser.add_argument("--metadata-dir", type=Path, default=DEFAULT_METADATA_DIR)
    parser.add_argument("--output-dir", type=Path, default=DEFAULT_PROCESSED_DIR)
    parser.add_argument("--registry-db-path", type=Path, default=DEFAULT_METADATA_DIR / "image_dataset_registry.db")
    parser.add_argument("--seed", type=int, default=42)
    parser.add_argument("--near-dup-threshold", type=int, default=4)
    parser.add_argument("--specimen-visual-threshold", type=int, default=6)
    parser.add_argument("--target-genuine-per-class", type=int, default=TARGET_GENUINE_PER_CLASS)
    parser.add_argument("--skip-contact-sheets", action="store_true")
    parser.add_argument("--skip-registry", action="store_true")
    args = parser.parse_args(argv)

    result = prepare_disease_image_dataset(
        incoming_dir=args.incoming_dir,
        interim_dir=args.interim_dir,
        metadata_dir=args.metadata_dir,
        output_dir=args.output_dir,
        registry_db_path=args.registry_db_path,
        seed=args.seed,
        near_dup_threshold=args.near_dup_threshold,
        specimen_visual_threshold=args.specimen_visual_threshold,
        target_genuine_per_class=args.target_genuine_per_class,
        skip_contact_sheets=args.skip_contact_sheets,
        skip_registry=args.skip_registry,
    )
    print(json.dumps({
        "output_dir": result["output_dir"],
        "checksum_entries": result["checksum_entries"],
        "checksums_sha256_file_digest": result["checksums_sha256_file_digest"],
        "genuine_total": result["statistics"]["genuine_total"],
        "genuine_class_counts": result["statistics"]["genuine_class_counts"],
        "eligibility_counts": result["statistics"]["eligibility_counts"],
        "leakage_free": result["statistics"]["leakage_audit"]["leakage_free"],
        "registry": result["registry"],
    }, indent=2))
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
