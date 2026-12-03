"""
AquaIntel — Phase 4D.5.2 Image Preprocessing & Conservative Training Augmentation
Enforces aspect-ratio-preserving letterbox resize, ImageNet normalization, deterministic
validation preprocessing, and training-only lesion-preserving transformations (zero hue
jitter, zero random erasing over shrimp tissue, optional background robustness).
"""

from __future__ import annotations

from typing import Any, Callable, Dict, Optional, Tuple

import cv2
import numpy as np
from PIL import Image, ImageFilter
import torch
from torchvision import transforms as T


IMAGENET_MEAN = (0.485, 0.456, 0.406)
IMAGENET_STD = (0.229, 0.224, 0.225)


class LetterboxPadResize:
    """
    Resizes an RGB image preserving aspect ratio so longest edge equals target_size,
    then symmetrically pads onto a neutral square canvas (target_size x target_size).
    Prevents destructive cropping of rostrum, gills, uropods, or edge lesions.
    """

    def __init__(self, target_size: int = 224, fill: Tuple[int, int, int] = (114, 114, 114)) -> None:
        self.target_size = int(target_size)
        self.fill = fill

    def __call__(self, img: Image.Image) -> Image.Image:
        rgb = img.convert("RGB")
        w, h = rgb.size
        if w <= 0 or h <= 0:
            raise ValueError(f"Invalid image dimensions: {w}x{h}")
        scale = float(self.target_size) / float(max(w, h))
        new_w = max(1, int(round(w * scale)))
        new_h = max(1, int(round(h * scale)))
        resized = rgb.resize((new_w, new_h), Image.Resampling.BILINEAR)
        canvas = Image.new("RGB", (self.target_size, self.target_size), self.fill)
        paste_x = (self.target_size - new_w) // 2
        paste_y = (self.target_size - new_h) // 2
        canvas.paste(resized, (paste_x, paste_y))
        return canvas


class TrainingBackgroundRobustness:
    """
    Training-only controlled background robustness transform (Experiment C):
    estimates a label-independent foreground region enclosing the shrimp body and applies
    mild neutral replacement or Gaussian blur STRICTLY outside the foreground box, leaving
    all interior shrimp anatomy & disease signs untouched. Never fabricates segmentation masks.
    """

    def __init__(self, p_replace: float = 0.35, p_blur: float = 0.35, min_keep_frac: float = 0.45) -> None:
        self.p_replace = p_replace
        self.p_blur = p_blur
        self.min_keep_frac = min_keep_frac

    def __call__(self, img: Image.Image, rec: Optional[Dict[str, Any]] = None) -> Image.Image:
        from .roi import compute_label_independent_body_roi

        rng = np.random.default_rng()
        prob = float(rng.random())
        if prob > (self.p_replace + self.p_blur):
            return img

        x0, y0, x1, y1, roi_info = compute_label_independent_body_roi(img, margin_frac=0.14)
        w, h = img.size
        area_frac = ((x1 - x0) * (y1 - y0)) / max(1.0, float(w * h))
        if not roi_info.get("reliable", False) or area_frac < 0.08 or area_frac > 0.90:
            # Conservative fallback: do not alter unknown layout
            return img

        arr = np.asarray(img.convert("RGB"), dtype=np.uint8)
        fg_patch = arr[y0:y1, x0:x1].copy()

        if prob <= self.p_replace:
            # Neutral gray/sand/slate background tone without affecting interior box
            neutral_val = int(rng.integers(95, 165))
            noise = rng.integers(-8, 9, size=arr.shape, dtype=np.int16)
            bg = np.clip(neutral_val + noise, 0, 255).astype(np.uint8)
        else:
            # Soft Gaussian blur on background borders only
            blurred = img.filter(ImageFilter.GaussianBlur(radius=6.0))
            bg = np.array(blurred.convert("RGB"), dtype=np.uint8, copy=True)

        bg[y0:y1, x0:x1] = fg_patch
        return Image.fromarray(bg, mode="RGB")


def build_preprocessing_config_dict(
    *,
    target_size: int = 224,
    roi_mode: str = "full_image",
    augmentation_mode: str = "conservative",
) -> Dict[str, Any]:
    """Serializes exact preprocessing contract for reproducibility and inference validation."""
    return {
        "schema_version": "1.0.0",
        "target_size": int(target_size),
        "resize_policy": "aspect_preserving_letterbox_pad",
        "pad_rgb": [114, 114, 114],
        "normalization_mean": list(IMAGENET_MEAN),
        "normalization_std": list(IMAGENET_STD),
        "roi_mode": roi_mode,
        "training_augmentation_mode": augmentation_mode,
        "validation_deterministic": True,
        "hue_jitter": 0.0,
    }


def build_eval_transform(target_size: int = 224) -> Callable[[Image.Image], torch.Tensor]:
    """Deterministic validation preprocessing transform (never random, never augments)."""
    return T.Compose([
        LetterboxPadResize(target_size=target_size),
        T.ToTensor(),
        T.Normalize(mean=IMAGENET_MEAN, std=IMAGENET_STD),
    ])


def build_train_transform(
    target_size: int = 224,
    augmentation_mode: str = "conservative",
) -> Callable[[Image.Image, Optional[Dict[str, Any]]], torch.Tensor]:
    """
    Training-only transform preserving lesion appearance (hue=0.0, mild geometric affine).
    """
    eval_tail = build_eval_transform(target_size=target_size)
    if augmentation_mode == "none":
        return lambda img, rec=None: eval_tail(img)

    aug_ops = T.Compose([
        T.RandomHorizontalFlip(p=0.5),
        T.RandomVerticalFlip(p=0.2),
        T.RandomAffine(degrees=15, translate=(0.05, 0.05), scale=(0.92, 1.08), fill=(114, 114, 114)),
        # Preserve hue strictly (hue=0.0) so yellow/black discoloration and white spots stay intact
        T.ColorJitter(brightness=0.10, contrast=0.10, saturation=0.05, hue=0.0),
    ])
    bg_rob = TrainingBackgroundRobustness() if augmentation_mode == "bg_robust" else None

    def _apply(img: Image.Image, rec: Optional[Dict[str, Any]] = None) -> torch.Tensor:
        out = img
        if bg_rob is not None:
            out = bg_rob(out, rec)
        out = aug_ops(out)
        return eval_tail(out)

    return _apply
