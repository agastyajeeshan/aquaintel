"""
AquaIntel — Phase 4D.5.2 Loss Functions & Training-Only Class/Group Balancing
Computes weights strictly from training split counts (never validation/test).
"""

from __future__ import annotations

from collections import Counter
from typing import Any, Dict, List, Optional, Sequence, Tuple

import numpy as np
import pandas as pd
import torch
import torch.nn as nn
import torch.nn.functional as F
from torch.utils.data import WeightedRandomSampler

from .config import CANONICAL_CLASSES


def compute_class_weights_from_labels(
    train_labels: Sequence[int],
    *,
    num_classes: int = 5,
    mode: str = "inverse_sqrt",
) -> torch.Tensor:
    """
    Computes normalized per-class loss weights strictly from training label counts.
    `inverse_sqrt` avoids extreme instability on rare YHD (n=34) while aiding recall.
    """
    counts = Counter(int(y) for y in train_labels)
    raw = np.zeros(num_classes, dtype=np.float32)
    for c in range(num_classes):
        cnt = max(1, counts.get(c, 0))
        raw[c] = (1.0 / float(cnt)) if mode == "inverse" else (1.0 / float(np.sqrt(cnt)))
    raw = raw / float(np.mean(raw))
    return torch.tensor(raw, dtype=torch.float32)


def build_training_sampler(
    train_df: pd.DataFrame,
    labels: Sequence[int],
    *,
    sampler_type: str = "standard",
    seed: int = 42,
) -> Tuple[Optional[WeightedRandomSampler], Dict[str, float]]:
    """
    Builds a deterministic training-only sampler:
    - standard: regular shuffled batches (returns None)
    - class_balanced: inverse-sqrt class sampling
    - group_balanced: inversely weights both class count and multi-photo specimen group_size
      so specimens photographed multiple times do not dominate gradient updates.
    """
    if sampler_type == "standard":
        exp_counts = Counter(int(y) for y in labels)
        return None, {str(k): float(v) for k, v in sorted(exp_counts.items())}

    group_sizes = train_df["group_id"].astype(str).value_counts().to_dict()
    class_counts = Counter(int(y) for y in labels)
    weights = np.zeros(len(labels), dtype=np.float64)

    for i, y in enumerate(labels):
        cls_w = 1.0 / float(np.sqrt(max(1, class_counts[int(y)])))
        if sampler_type == "group_balanced":
            gid = str(train_df.iloc[i]["group_id"])
            g_w = 1.0 / float(max(1, group_sizes.get(gid, 1)))
            weights[i] = cls_w * np.sqrt(g_w)
        else:
            weights[i] = cls_w

    probs = weights / float(weights.sum())
    expected_exposure: Dict[str, float] = {}
    for cls_idx in sorted(class_counts.keys()):
        cls_mass = float(sum(probs[i] for i, y in enumerate(labels) if int(y) == cls_idx))
        expected_exposure[str(cls_idx)] = round(cls_mass * len(labels), 2)

    gen = torch.Generator()
    gen.manual_seed(seed)
    sampler = WeightedRandomSampler(
        weights=torch.tensor(weights, dtype=torch.double),
        num_samples=len(labels),
        replacement=True,
        generator=gen,
    )
    return sampler, expected_exposure


class FocalLoss(nn.Module):
    """Multi-class focal loss with optional per-class alpha weights."""

    def __init__(self, alpha: Optional[torch.Tensor] = None, gamma: float = 1.5) -> None:
        super().__init__()
        self.register_buffer("alpha", alpha if alpha is not None else None)
        self.gamma = float(gamma)

    def forward(self, logits: torch.Tensor, targets: torch.Tensor) -> torch.Tensor:
        ce = F.cross_entropy(logits, targets, reduction="none")
        pt = torch.exp(-ce)
        loss = ((1.0 - pt) ** self.gamma) * ce
        if self.alpha is not None:
            w = self.alpha.to(logits.device)[targets]
            loss = loss * w
        return loss.mean()


def build_criterion(
    loss_type: str,
    train_labels: Sequence[int],
    *,
    num_classes: int = 5,
    device: torch.device = torch.device("cpu"),
) -> Tuple[nn.Module, Optional[List[float]]]:
    lt = loss_type.lower().strip()
    if lt == "cross_entropy":
        return nn.CrossEntropyLoss(), None
    weights = compute_class_weights_from_labels(train_labels, num_classes=num_classes, mode="inverse_sqrt").to(device)
    if lt == "weighted_ce":
        return nn.CrossEntropyLoss(weight=weights), [round(float(x), 4) for x in weights.cpu().tolist()]
    if lt == "focal":
        return FocalLoss(alpha=weights, gamma=1.5), [round(float(x), 4) for x in weights.cpu().tolist()]
    raise ValueError(f"Unsupported loss_type '{loss_type}'")
