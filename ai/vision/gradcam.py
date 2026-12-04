"""CPU-compatible Grad-CAM shared by runtime inference and offline evaluation."""

from typing import Any, Dict, List, Tuple

import cv2
import numpy as np
from PIL import Image
import torch
import torch.nn.functional as F

from .architectures import get_gradcam_target_layer
from .transforms import LetterboxPadResize, build_eval_transform


def compute_gradcam_overlay(
    model: torch.nn.Module,
    arch_name: str,
    pil_img: Image.Image,
    target_class_idx: int,
    *,
    input_size: int = 224,
    device: torch.device = torch.device("cpu"),
) -> Tuple[Image.Image, Dict[str, Any]]:
    """
    Computes validation Grad-CAM heatmap overlay and border-energy fraction
    (fraction of high activation sitting in the outer 15% border vs central 70%).
    """
    model.eval()
    target_layer = get_gradcam_target_layer(model, arch_name)
    activations: List[torch.Tensor] = []

    def fwd_hook(_mod, _inp, out):
        activation = out.detach().requires_grad_(True)
        activations.append(activation)
        return activation

    hook = target_layer.register_forward_hook(fwd_hook)
    try:
        padded = LetterboxPadResize(target_size=input_size)(pil_img)
        eval_t = build_eval_transform(target_size=input_size)(pil_img).unsqueeze(0).to(device)
        logits = model(eval_t)
        score = logits[0, target_class_idx]
        activation = activations[0]
        gradient, = torch.autograd.grad(score, activation)
        act = activation[0].detach()
        grad = gradient[0]
        weights = grad.mean(dim=(1, 2), keepdim=True)
        cam = F.relu((weights * act).sum(dim=0)).cpu().numpy()
        if cam.max() > 1e-8:
            cam = cam / cam.max()
        cam_resized = cv2.resize(cam, (input_size, input_size), interpolation=cv2.INTER_LINEAR)

        # Measure whether focus lands primarily on outer background border vs central body region
        b = int(round(0.15 * input_size))
        total_e = float(cam_resized.sum()) + 1e-8
        center_e = float(cam_resized[b : input_size - b, b : input_size - b].sum())
        border_frac = round(1.0 - (center_e / total_e), 4)

        heat_bgr = cv2.applyColorMap(np.uint8(255 * cam_resized), cv2.COLORMAP_JET)
        heat_rgb = cv2.cvtColor(heat_bgr, cv2.COLOR_BGR2RGB)
        base_rgb = np.asarray(padded, dtype=np.uint8)
        blended = np.clip(0.58 * base_rgb + 0.42 * heat_rgb, 0, 255).astype(np.uint8)
        return Image.fromarray(blended, mode="RGB"), {"border_attention_fraction": border_frac}
    finally:
        hook.remove()
