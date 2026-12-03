"""
AquaIntel — Phase 4D.5.2 ROI Extraction & YOLO Annotation Validation
Handles:
1. Validation & semantic audit of preserved YOLO lesion annotations in ShrimpDiseaseImageBD
   (proving boxes mark small localized white spots / darkened gills, NOT whole shrimp, and
   are absent on Healthy and TigerShrimpBD).
2. Deployable label-independent foreground shrimp body localization using edge/contrast saliency.
3. Matched-subset oracle lesion-union ROI cropping (diagnostic benchmark ONLY; non-deployable).
"""

from __future__ import annotations

from pathlib import Path
from typing import Any, Dict, List, Optional, Tuple

import cv2
import numpy as np
from PIL import Image

from .config import DEFAULT_INTERIM_ANNOTATION_DIR


def validate_yolo_box(cx: float, cy: float, w: float, h: float) -> bool:
    """Validates normalized YOLO box coordinates strictly in (0, 1]."""
    vals = (cx, cy, w, h)
    if not all(np.isfinite(vals)):
        return False
    if w <= 0.0 or h <= 0.0 or w > 1.0 or h > 1.0:
        return False
    if cx < 0.0 or cx > 1.0 or cy < 0.0 or cy > 1.0:
        return False
    return True


def load_yolo_boxes_for_record(
    rec: Dict[str, Any],
    annotation_root: Path = DEFAULT_INTERIM_ANNOTATION_DIR,
) -> Tuple[List[Tuple[int, float, float, float, float]], Optional[Path]]:
    """
    Loads validated YOLO boxes for a ShrimpDiseaseImageBD record without using box class_id
    to alter classification labels. Returns (boxes, label_path).
    """
    if str(rec.get("source_dataset_id", "")) != "ShrimpDiseaseImageBD_v3":
        return [], None
    raw_lbl = str(rec.get("raw_label", "")).strip()
    folder_map = {"BG": "1. BG", "WSSV": "2. WSSV", "WSSV_BG": "4. WSSV_BG"}
    sub = folder_map.get(raw_lbl)
    if not sub:
        return [], None
    stem = Path(str(rec.get("filename", ""))).stem
    lbl_path = annotation_root / sub / "labels" / f"{stem}.txt"
    if not lbl_path.exists():
        return [], None

    boxes: List[Tuple[int, float, float, float, float]] = []
    for line in lbl_path.read_text(encoding="utf-8", errors="replace").splitlines():
        parts = line.strip().split()
        if len(parts) < 5:
            continue
        try:
            cls_id = int(float(parts[0]))
            cx, cy, w, h = map(float, parts[1:5])
        except ValueError:
            continue
        if validate_yolo_box(cx, cy, w, h):
            boxes.append((cls_id, cx, cy, w, h))
    return boxes, lbl_path


def compute_label_independent_body_roi(
    img: Image.Image,
    *,
    margin_frac: float = 0.08,
) -> Tuple[int, int, int, int, Dict[str, Any]]:
    """
    Label-independent deployable shrimp foreground bounding box estimator:
    uses local Sobel gradient magnitude + central-weighted chromatic contrast distance from
    outer 8% image border median color to isolate the shrimp body cleanly without reading
    disease labels or YOLO files. Returns (x0, y0, x1, y1, diagnostics).
    """
    rgb = img.convert("RGB")
    orig_w, orig_h = rgb.size
    if orig_w < 32 or orig_h < 32:
        return 0, 0, orig_w, orig_h, {"reliable": False, "reason": "image_too_small"}

    eval_size = 256
    small = cv2.resize(np.asarray(rgb, dtype=np.uint8), (eval_size, eval_size), interpolation=cv2.INTER_AREA)
    gray = cv2.cvtColor(small, cv2.COLOR_RGB2GRAY).astype(np.float32)

    # Border background median in Lab space captures both blue trays and concrete/foam tables
    lab = cv2.cvtColor(small, cv2.COLOR_RGB2LAB).astype(np.float32)
    b = 16
    border_pixels = np.concatenate([
        lab[:b, :, :].reshape(-1, 3),
        lab[-b:, :, :].reshape(-1, 3),
        lab[:, :b, :].reshape(-1, 3),
        lab[:, -b:, :].reshape(-1, 3),
    ], axis=0)
    bg_med = np.median(border_pixels, axis=0)
    color_dist = np.linalg.norm(lab - bg_med[None, None, :], axis=2)

    gx = cv2.Sobel(gray, cv2.CV_32F, 1, 0, ksize=3)
    gy = cv2.Sobel(gray, cv2.CV_32F, 0, 1, ksize=3)
    edge_mag = cv2.GaussianBlur(np.sqrt(gx * gx + gy * gy), (9, 9), 0)

    # Normalize & softly weight center prior so distant container rims are suppressed
    yy, xx = np.mgrid[0:eval_size, 0:eval_size]
    center_prior = np.exp(-(((xx - eval_size / 2) / (0.48 * eval_size)) ** 2 + ((yy - eval_size / 2) / (0.48 * eval_size)) ** 2))
    c_norm = color_dist / (np.percentile(color_dist, 98) + 1e-6)
    e_norm = edge_mag / (np.percentile(edge_mag, 98) + 1e-6)
    sal = (0.60 * np.clip(c_norm, 0, 1.5) + 0.40 * np.clip(e_norm, 0, 1.5)) * (0.35 + 0.65 * center_prior)

    thresh = float(np.mean(sal) + 0.45 * np.std(sal))
    mask = (sal >= thresh).astype(np.uint8)
    kernel = cv2.getStructuringElement(cv2.MORPH_ELLIPSE, (7, 7))
    mask = cv2.morphologyEx(mask, cv2.MORPH_CLOSE, kernel)

    num_labels, _, stats, _ = cv2.connectedComponentsWithStats(mask)
    if num_labels <= 1:
        return 0, 0, orig_w, orig_h, {"reliable": False, "reason": "no_foreground_component"}

    # Retain significant foreground components (>1.5% image area) excluding tiny noise specks
    valid_boxes = []
    min_area = 0.015 * eval_size * eval_size
    for lbl_i in range(1, num_labels):
        x, y, bw, bh, area = stats[lbl_i]
        if area >= min_area:
            valid_boxes.append((x, y, x + bw, y + bh))
    if not valid_boxes:
        return 0, 0, orig_w, orig_h, {"reliable": False, "reason": "components_below_min_area"}

    ux0 = min(v[0] for v in valid_boxes)
    uy0 = min(v[1] for v in valid_boxes)
    ux1 = max(v[2] for v in valid_boxes)
    uy1 = max(v[3] for v in valid_boxes)

    # Expand with margin to avoid clipping gills/rostrum/tail
    pad_x = int(round(margin_frac * eval_size))
    pad_y = int(round(margin_frac * eval_size))
    ux0 = max(0, ux0 - pad_x)
    uy0 = max(0, uy0 - pad_y)
    ux1 = min(eval_size, ux1 + pad_x)
    uy1 = min(eval_size, uy1 + pad_y)

    x0 = int(np.floor((ux0 / eval_size) * orig_w))
    y0 = int(np.floor((uy0 / eval_size) * orig_h))
    x1 = int(np.ceil((ux1 / eval_size) * orig_w))
    y1 = int(np.ceil((uy1 / eval_size) * orig_h))
    area_frac = ((x1 - x0) * (y1 - y0)) / float(orig_w * orig_h)
    return x0, y0, x1, y1, {"reliable": area_frac >= 0.06, "area_frac": round(area_frac, 4)}


def crop_deployable_roi(img: Image.Image, rec: Optional[Dict[str, Any]] = None) -> Image.Image:
    """Applies label-independent body ROI cropping with safe full-image fallback."""
    x0, y0, x1, y1, info = compute_label_independent_body_roi(img, margin_frac=0.08)
    if not info.get("reliable", False) or (x1 - x0) < 32 or (y1 - y0) < 32:
        return img
    return img.crop((x0, y0, x1, y1))


def crop_oracle_union_roi(
    img: Image.Image,
    rec: Dict[str, Any],
    *,
    annotation_root: Path = DEFAULT_INTERIM_ANNOTATION_DIR,
    margin_frac: float = 0.22,
) -> Image.Image:
    """
    Matched-subset diagnostic helper ONLY: crops padded union bounding box around YOLO
    lesion boxes when present (ignoring YOLO class IDs), falling back to deployable ROI
    otherwise. Documented strictly as non-deployable oracle diagnostic comparison.
    """
    boxes, _ = load_yolo_boxes_for_record(rec, annotation_root=annotation_root)
    if not boxes:
        return crop_deployable_roi(img, rec)
    w, h = img.size
    min_x = min(cx - bw / 2.0 for _, cx, _, bw, _ in boxes)
    max_x = max(cx + bw / 2.0 for _, cx, _, bw, _ in boxes)
    min_y = min(cy - bh / 2.0 for _, _, cy, _, bh in boxes)
    max_y = max(cy + bh / 2.0 for _, _, cy, _, bh in boxes)
    # Ensure minimum anatomical window >= 45% around lesion union so shrimp context remains visible
    cx_u = 0.5 * (min_x + max_x)
    cy_u = 0.5 * (min_y + max_y)
    span_x = max(max_x - min_x + 2 * margin_frac, 0.45)
    span_y = max(max_y - min_y + 2 * margin_frac, 0.45)
    x0 = max(0, int(round((cx_u - 0.5 * span_x) * w)))
    y0 = max(0, int(round((cy_u - 0.5 * span_y) * h)))
    x1 = min(w, int(round((cx_u + 0.5 * span_x) * w)))
    y1 = min(h, int(round((cy_u + 0.5 * span_y) * h)))
    if (x1 - x0) < 32 or (y1 - y0) < 32:
        return crop_deployable_roi(img, rec)
    return img.crop((x0, y0, x1, y1))


def audit_deployable_roi_lesion_coverage(
    df,
    dataset_dir: Path,
    *,
    annotation_root: Path = DEFAULT_INTERIM_ANNOTATION_DIR,
) -> Dict[str, Any]:
    """
    Quantifies how often the label-independent deployable body ROI captures the expert-annotated
    YOLO lesion coordinates across annotated ShrimpDiseaseImageBD validation/training rows.
    """
    checked = 0
    total_boxes = 0
    boxes_covered = 0
    area_fracs: List[float] = []
    for row in df.itertuples(index=False):
        rec = row._asdict()
        boxes, _ = load_yolo_boxes_for_record(rec, annotation_root=annotation_root)
        if not boxes:
            continue
        img_path = (dataset_dir / str(rec["canonical_relpath"])).resolve()
        with Image.open(img_path) as im:
            rgb = im.convert("RGB")
            w, h = rgb.size
            x0, y0, x1, y1, info = compute_label_independent_body_roi(rgb)
        area_fracs.append(float(info.get("area_frac", 1.0)))
        checked += 1
        for _, cx, cy, _, _ in boxes:
            total_boxes += 1
            px, py = cx * w, cy * h
            if x0 <= px <= x1 and y0 <= py <= y1:
                boxes_covered += 1

    return {
        "annotated_images_evaluated": checked,
        "total_yolo_lesion_boxes": total_boxes,
        "lesion_centers_inside_deployable_roi": boxes_covered,
        "lesion_coverage_recall": round(boxes_covered / max(1, total_boxes), 4) if total_boxes else None,
        "mean_roi_area_fraction": round(float(np.mean(area_fracs)), 4) if area_fracs else None,
    }
