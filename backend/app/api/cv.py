from pathlib import Path
from typing import Optional
from io import BytesIO
import sys

from fastapi import APIRouter, Depends, File, Form, HTTPException, UploadFile
from fastapi.responses import FileResponse
from PIL import Image

from ..core.cv_analyzer import shrimp_cv_analyzer
from ..core.security import get_current_active_user
from ..models import User

REPO_ROOT = Path(__file__).resolve().parent.parent.parent.parent
if str(REPO_ROOT) not in sys.path:
    sys.path.insert(0, str(REPO_ROOT))

from ai.vision.inference_service import (
    MAX_UPLOAD_IMAGE_BYTES,
    VisionDiseaseInferenceService,
)

router = APIRouter(prefix="/cv", tags=["Computer Vision"])


@router.post("/analyze")
async def analyze_visual(
    file: Optional[UploadFile] = File(None),
    sample_type: str = Form("tray_check"),
):
    image_bytes = b""
    filename = "sample_tray.jpg"

    if file:
        image_bytes = await file.read(MAX_UPLOAD_IMAGE_BYTES + 1)
        if len(image_bytes) > MAX_UPLOAD_IMAGE_BYTES:
            raise HTTPException(status_code=413, detail="Image exceeds the upload limit.")
        try:
            with Image.open(BytesIO(image_bytes)) as image:
                accepted = image.format in {"JPEG", "PNG", "WEBP"} and image.width * image.height <= 12_000_000
        except (OSError, Image.DecompressionBombError):
            accepted = False
        if not accepted:
            raise HTTPException(status_code=415, detail="Use a JPEG, PNG or WebP image of at most 12 megapixels.")
        filename = file.filename
    else:
        # Generate representative sample image bytes (synthetic minimal JPEG or dummy bytes)
        image_bytes = b"aquaintel_sample_shrimp_frame"

    analysis = shrimp_cv_analyzer.analyze_image_bytes(image_bytes, filename=filename)
    analysis["sample_type"] = sample_type
    return analysis


@router.get("/samples")
def get_sample_cases():
    return [
        {
            "id": "sample-1",
            "title": "Pond 03 - Check Tray Morning Feed Inspection",
            "type": "tray_inspection",
            "thumbnail_label": "High Activity / Clean Tray",
            "description": "DOC 50 feeding tray hauled after 2 hours. Active ingestion, 95% feed cleared.",
            "metrics": {
                "shrimp_count": 38,
                "uneaten_pellets": 3,
                "tray_consumption": "96%",
                "activity": "VIGOROUS",
                "dead_count": 0,
            },
        },
        {
            "id": "sample-2",
            "title": "Pond 08 - Uneaten Feed & Lethargy Alert",
            "type": "tray_inspection",
            "thumbnail_label": "Residual Feed / Warning",
            "description": "DOC 65 check tray showing sluggish shrimp and excessive residual pellets.",
            "metrics": {
                "shrimp_count": 18,
                "uneaten_pellets": 26,
                "tray_consumption": "55%",
                "activity": "LETHARGIC",
                "dead_count": 1,
            },
        },
        {
            "id": "sample-3",
            "title": "Pond 01 - Underwater Bio-Optical Probe Frame",
            "type": "water_column",
            "thumbnail_label": "Water Column Swimming",
            "description": "Night-time infrared camera monitoring vertical migration and pleopod motion.",
            "metrics": {
                "shrimp_count": 52,
                "uneaten_pellets": 0,
                "tray_consumption": "100%",
                "activity": "NORMAL",
                "dead_count": 0,
            },
        },
    ]


@router.get("/disease-model-status")
def get_vision_disease_model_status(
    current_user: User = Depends(get_current_active_user),
):
    """Returns verified metadata, metrics, and governance restrictions for the Phase 4D.5.2 ResNet-18 model."""
    return VisionDiseaseInferenceService.get_model_status()


@router.get("/disease-samples")
def get_vision_disease_samples(
    current_user: User = Depends(get_current_active_user),
):
    """Returns curated validation-split shrimp specimens across all 5 canonical classes (excludes frozen test split)."""
    return VisionDiseaseInferenceService.list_curated_validation_samples()


@router.get("/disease-samples/{sample_id}/image")
def get_vision_disease_sample_image(
    sample_id: str,
    current_user: User = Depends(get_current_active_user),
):
    """Serves raw specimen image bytes strictly for whitelisted validation-split demo samples."""
    img_path = VisionDiseaseInferenceService.get_curated_sample_image_path(sample_id)
    if img_path is None:
        raise HTTPException(status_code=404, detail=f"Curated validation specimen '{sample_id}' not found")
    return FileResponse(path=str(img_path))


@router.post("/disease-classify")
async def classify_shrimp_disease_image(
    file: Optional[UploadFile] = File(None),
    sample_id: Optional[str] = Form(None),
    confidence_threshold: float = Form(0.60),
    include_gradcam: bool = Form(True),
    current_user: User = Depends(get_current_active_user),
):
    """
    Mode A — Runs real Phase 4D.5.2 ResNet-18 safetensors inference across the 5 canonical classes
    (HEALTHY, WSSV, BLACK_GILL, YELLOW_HEAD_DISEASE, BLACK_GILL_AND_WSSV) with uncertainty abstention
    and Grad-CAM attention visualization. Never claims clinical or L. vannamei validation.
    """
    if not (0.0 <= confidence_threshold <= 0.99):
        raise HTTPException(status_code=400, detail="confidence_threshold must be between 0.0 and 0.99")

    source_meta = None
    if file is not None and file.filename:
        image_bytes = await file.read(MAX_UPLOAD_IMAGE_BYTES + 1)
        if len(image_bytes) > MAX_UPLOAD_IMAGE_BYTES:
            raise HTTPException(status_code=413, detail="Uploaded image exceeds 10 MB maximum size limit")
        filename = Path(file.filename).name
    elif sample_id:
        sample_path = VisionDiseaseInferenceService.get_curated_sample_image_path(sample_id)
        if sample_path is None:
            raise HTTPException(status_code=404, detail=f"Curated validation specimen '{sample_id}' not found")
        image_bytes = sample_path.read_bytes()
        filename = sample_path.name
        samples = VisionDiseaseInferenceService.list_curated_validation_samples()
        source_meta = next((s for s in samples if s["sample_id"] == sample_id), None)
    else:
        raise HTTPException(status_code=400, detail="Provide an uploaded image file or a valid validation sample_id")

    return VisionDiseaseInferenceService.classify_image_bytes(
        image_bytes,
        filename=filename,
        confidence_threshold=confidence_threshold,
        include_gradcam=include_gradcam,
        source_sample_meta=source_meta,
    )
