"""
AquaIntel — Phase 4D.5.2 Transfer-Learning Architectures & Layer Staging
Constructs MobileNetV3-Small, MobileNetV3-Large, EfficientNet-B0, ResNet-18, and
lightweight diagnostic CNN models with clean staged freeze/unfreeze controls.
"""

from __future__ import annotations

from pathlib import Path
from typing import Any, Dict, List, Optional, Tuple

import torch
import torch.nn as nn
from torchvision import models

from .config import DEFAULT_PRETRAINED_CACHE


SUPPORTED_ARCHITECTURES = {
    "mobilenet_v3_small",
    "mobilenet_v3_large",
    "efficientnet_b0",
    "resnet18",
    "tiny_cnn_diag",
}


def get_weight_enum(arch_name: str):
    mapping = {
        "mobilenet_v3_small": models.MobileNet_V3_Small_Weights.IMAGENET1K_V1,
        "mobilenet_v3_large": models.MobileNet_V3_Large_Weights.IMAGENET1K_V2,
        "efficientnet_b0": models.EfficientNet_B0_Weights.IMAGENET1K_V1,
        "resnet18": models.ResNet18_Weights.IMAGENET1K_V1,
    }
    return mapping.get(arch_name)


class TinyDiagnosticCNN(nn.Module):
    """Lightweight scratch CNN strictly for background-only & source-prediction diagnostics."""

    def __init__(self, num_classes: int = 5, dropout: float = 0.25) -> None:
        super().__init__()
        self.features = nn.Sequential(
            nn.Conv2d(3, 16, 3, stride=2, padding=1),
            nn.BatchNorm2d(16),
            nn.ReLU(inplace=True),
            nn.Conv2d(16, 32, 3, stride=2, padding=1),
            nn.BatchNorm2d(32),
            nn.ReLU(inplace=True),
            nn.Conv2d(32, 64, 3, stride=2, padding=1),
            nn.BatchNorm2d(64),
            nn.ReLU(inplace=True),
            nn.AdaptiveAvgPool2d((1, 1)),
        )
        self.classifier = nn.Sequential(
            nn.Flatten(),
            nn.Dropout(p=dropout),
            nn.Linear(64, num_classes),
        )

    def forward(self, x: torch.Tensor) -> torch.Tensor:
        return self.classifier(self.features(x))


def build_classifier(
    arch_name: str,
    *,
    num_classes: int = 5,
    pretrained: bool = True,
    dropout: float = 0.25,
    torch_home: Optional[Path] = None,
) -> Tuple[nn.Module, Dict[str, Any]]:
    """Builds model architecture with clean head replacement for num_classes."""
    arch = arch_name.lower().strip()
    if arch not in SUPPORTED_ARCHITECTURES:
        raise ValueError(f"Unsupported architecture '{arch_name}'. Supported: {sorted(SUPPORTED_ARCHITECTURES)}")

    if torch_home is not None:
        torch.hub.set_dir(str(Path(torch_home).resolve() / "hub"))
    elif DEFAULT_PRETRAINED_CACHE.exists():
        torch.hub.set_dir(str((DEFAULT_PRETRAINED_CACHE / "hub").resolve()))

    weight_enum = get_weight_enum(arch) if pretrained else None
    weight_id = str(weight_enum) if weight_enum is not None else "NONE_RANDOM_INIT"

    if arch == "mobilenet_v3_small":
        model = models.mobilenet_v3_small(weights=weight_enum)
        in_features = model.classifier[3].in_features
        model.classifier[2] = nn.Dropout(p=dropout, inplace=True)
        model.classifier[3] = nn.Linear(in_features, num_classes)
        target_layer = model.features[-1]
    elif arch == "mobilenet_v3_large":
        model = models.mobilenet_v3_large(weights=weight_enum)
        in_features = model.classifier[3].in_features
        model.classifier[2] = nn.Dropout(p=dropout, inplace=True)
        model.classifier[3] = nn.Linear(in_features, num_classes)
        target_layer = model.features[-1]
    elif arch == "efficientnet_b0":
        model = models.efficientnet_b0(weights=weight_enum)
        in_features = model.classifier[1].in_features
        model.classifier = nn.Sequential(
            nn.Dropout(p=dropout, inplace=True),
            nn.Linear(in_features, num_classes),
        )
        target_layer = model.features[-1]
    elif arch == "resnet18":
        model = models.resnet18(weights=weight_enum)
        in_features = model.fc.in_features
        model.fc = nn.Sequential(
            nn.Dropout(p=dropout),
            nn.Linear(in_features, num_classes),
        )
        target_layer = model.layer4[-1]
    else:
        model = TinyDiagnosticCNN(num_classes=num_classes, dropout=dropout)
        weight_id = "NONE_SCRATCH_DIAGNOSTIC"
        target_layer = model.features[-2]

    info = {
        "architecture": arch,
        "num_classes": int(num_classes),
        "pretrained": bool(pretrained and arch != "tiny_cnn_diag"),
        "weight_identifier": weight_id,
        "total_params": int(sum(p.numel() for p in model.parameters())),
        "gradcam_target_layer": str(type(target_layer).__name__),
    }
    return model, info


def get_gradcam_target_layer(model: nn.Module, arch_name: str) -> nn.Module:
    arch = arch_name.lower().strip()
    if arch in {"mobilenet_v3_small", "mobilenet_v3_large", "efficientnet_b0"}:
        return model.features[-1]
    if arch == "resnet18":
        return model.layer4[-1]
    return model.features[6]


def set_trainable_stage(model: nn.Module, arch_name: str, stage: str) -> Dict[str, Any]:
    """
    Configures staged parameter freezing/unfreezing:
    - stage1_head: freeze backbone, train classification head only
    - stage2_upper: unfreeze top feature blocks + head (backbone lower layers frozen!)
    - stage3_full: unfreeze all parameters
    """
    arch = arch_name.lower().strip()
    st = stage.lower().strip()
    if arch == "tiny_cnn_diag" or st == "stage3_full":
        for p in model.parameters():
            p.requires_grad = True
    elif st == "stage1_head":
        for p in model.parameters():
            p.requires_grad = False
        head = model.fc if arch == "resnet18" else model.classifier
        for p in head.parameters():
            p.requires_grad = True
    elif st == "stage2_upper":
        for p in model.parameters():
            p.requires_grad = False
        if arch == "resnet18":
            for mod in (model.layer4, model.fc):
                for p in mod.parameters():
                    p.requires_grad = True
        elif arch == "mobilenet_v3_small":
            for mod in (model.features[9:], model.classifier):
                for p in mod.parameters():
                    p.requires_grad = True
        elif arch == "mobilenet_v3_large":
            for mod in (model.features[13:], model.classifier):
                for p in mod.parameters():
                    p.requires_grad = True
        elif arch == "efficientnet_b0":
            for mod in (model.features[6:], model.classifier):
                for p in mod.parameters():
                    p.requires_grad = True
    else:
        raise ValueError(f"Unsupported stage '{stage}'")

    trainable_params = int(sum(p.numel() for p in model.parameters() if p.requires_grad))
    frozen_params = int(sum(p.numel() for p in model.parameters() if not p.requires_grad))
    trainable_names = [n for n, p in model.named_parameters() if p.requires_grad]
    return {
        "stage": st,
        "trainable_params": trainable_params,
        "frozen_params": frozen_params,
        "total_params": trainable_params + frozen_params,
        "trainable_layer_sample": trainable_names[:6] + (["..."] if len(trainable_names) > 6 else []),
    }
