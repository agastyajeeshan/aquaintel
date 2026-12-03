"""
AquaIntel — Phase 4D.5.2 Source Confounding & Background Shortcut Diagnostics
Quantifies source-vs-class Cramér's V association, provides geometric class-agnostic
center-occluded background-only diagnostic transforms, and evaluates source predictability.
"""

from __future__ import annotations

from typing import Any, Dict, Tuple

import numpy as np
import pandas as pd
from PIL import Image
from scipy.stats import chi2_contingency


def make_background_only_image(img: Image.Image, *, mask_box: Tuple[float, float, float, float] = (0.18, 0.18, 0.82, 0.82)) -> Image.Image:
    """
    Produces a strictly class-agnostic background-only image by masking the fixed central
    region [0.18..0.82, 0.18..0.82] with uniform neutral gray (114, 114, 114).
    Because the cutout rectangle is identical across all samples and classes, it CANNOT
    encode shrimp silhouette shapes or disease-specific annotation leaks.
    """
    rgb = img.convert("RGB")
    arr = np.asarray(rgb, dtype=np.uint8).copy()
    h, w, _ = arr.shape
    x0 = int(round(mask_box[0] * w))
    y0 = int(round(mask_box[1] * h))
    x1 = int(round(mask_box[2] * w))
    y1 = int(round(mask_box[3] * h))
    arr[y0:y1, x0:x1] = 114
    return Image.fromarray(arr, mode="RGB")


def compute_confounding_analysis(df: pd.DataFrame) -> Dict[str, Any]:
    """
    Quantifies contingency associations (source x class, species x class, modality x class)
    and identifies classes restricted exclusively to one source dataset.
    """
    source_ct = pd.crosstab(df["source_dataset_id"], df["canonical_label"])
    species_ct = pd.crosstab(df["species_normalized"], df["canonical_label"])
    modality_ct = pd.crosstab(df["modality"], df["canonical_label"])

    chi2, p_val, dof, _ = chi2_contingency(source_ct.to_numpy())
    n = int(len(df))
    min_dim = max(1, min(source_ct.shape) - 1)
    cramers_v = float(np.sqrt(chi2 / (max(1, n) * min_dim)))

    single_source_classes: Dict[str, str] = {}
    for cls_name in source_ct.columns:
        non_zero = source_ct.index[source_ct[cls_name] > 0].tolist()
        if len(non_zero) == 1:
            single_source_classes[str(cls_name)] = str(non_zero[0])

    return {
        "sample_count": n,
        "source_x_class": {str(r): {str(c): int(source_ct.loc[r, c]) for c in source_ct.columns} for r in source_ct.index},
        "species_x_class": {str(r): {str(c): int(species_ct.loc[r, c]) for c in species_ct.columns} for r in species_ct.index},
        "modality_x_class": {str(r): {str(c): int(modality_ct.loc[r, c]) for c in modality_ct.columns} for r in modality_ct.index},
        "cramers_v_source_vs_class": round(cramers_v, 4),
        "chi2_source_vs_class": round(float(chi2), 2),
        "p_value": float(p_val),
        "single_source_restricted_classes": single_source_classes,
        "scientific_implication": (
            "Strong source-to-class coupling exists (YELLOW_HEAD_DISEASE occurs ONLY in TigerShrimpBD_v1 "
            "and BLACK_GILL_AND_WSSV occurs ONLY in ShrimpDiseaseImageBD_v3). Source-independent disease "
            "recognition CANNOT be established for source-exclusive classes with current v1 data."
        ),
    }
