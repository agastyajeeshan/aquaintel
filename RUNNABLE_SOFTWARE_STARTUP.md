# AquaIntel — Runnable Software Package Startup & Acquisition Guide

**Package:** `AQUAINTEL_RUNNABLE_SOFTWARE.zip`  
**Status:** Academic Research Prototype (`RESEARCH_PROTOTYPE` · `NON_CLINICAL` · `TARGET_SPECIES_UNVALIDATED` · `PRODUCTION_DEPLOYMENT_BLOCKED`)

---

## 1. Included Runtime Source & Verified Model Artifacts

- **Application Code:** `backend/`, `frontend/`, `mobile/`, `ai/`, `iot/`, `scripts/`, `docs/`, `infrastructure/`
- **Dependency Manifests:**
  - `backend/requirements.txt` (FastAPI, Uvicorn, SQLAlchemy, Pydantic, scikit-learn, OpenCV, ReportLab, Alembic, etc.)
  - `ai/vision/requirements-cv.txt` (PyTorch `2.15.0`, Torchvision `0.29.2`, SafeTensors `0.8.0`, Matplotlib `3.11.2`, SciPy, Pillow)
  - `frontend/package.json` & `frontend/package-lock.json`
  - `mobile/package.json` & `mobile/package-lock.json`
- **Verified Trained Model Artifacts Included Directly:**
  - **Mode A (Frozen ResNet-18 CV Bundle):** `ai/artifacts/vision/phase4d5_2/models/aquaintel_cv_resnet18_v1/` (`model.safetensors`, `checksums.sha256`, `model_config.json`, `preprocessing_config.json`, `class_mapping.json`, `governance_status.json`, plus `validation_metrics.json` and `reports/independent_test_evaluation.json`).
  - **Mode B (Synthetic Environmental Risk Pipeline):** `ai/artifacts/disease_risk_pipeline.joblib`, `ai/artifacts/metadata.json`, `ai/artifacts/model_card.md`.

### External Acquisitions Intentionally Excluded from Archive
1. **Curated Research Datasets (`ai/data/disease_images/`):** Raw/processed training images (>1 GB) are excluded. Uploading your own shrimp image via **Computer Vision (`POST /api/cv/disease-classify`)** works immediately without datasets. If you also want curated validation demo samples preloaded or want to re-run dataset integrity tests:
   - *TigerShrimpBD v1* (`DOI: 10.17632/9dj4sk5d55.1`, CC BY 4.0): https://data.mendeley.com/datasets/9dj4sk5d55/1
   - *ShrimpDiseaseImageBD v3* (`DOI: 10.17632/jhrtdj9txm.3`, CC BY 4.0): https://data.mendeley.com/datasets/jhrtdj9txm/3
2. **ImageNet Pretrained Base Weights (`ai/artifacts/vision/phase4d5_2/pretrained_cache/`):** Not required for Mode A inference (`model.safetensors` is included directly). Only needed if executing transfer-learning scripts (`ai/vision/train.py`).

---

## 2. Clean-Environment Installation & Isolated Demo Startup

```bash
# 1. Unzip into clean directory & enter repo
unzip AQUAINTEL_RUNNABLE_SOFTWARE.zip -d aquaintel_eval && cd aquaintel_eval

# 2. Configure safe isolated environment template
cp .env.demo.example .env

# 3. Install Python backend + CV dependencies into fresh virtualenv
python3 -m venv backend/venv
source backend/venv/bin/activate
pip install -r backend/requirements.txt -r ai/vision/requirements-cv.txt

# 4. Install frontend packages & build UI
npm --prefix frontend install
npm --prefix frontend run build

# 5. Initialize isolated demonstration SQLite DB (/tmp/aquaintel_submission_demo.db)
backend/venv/bin/python scripts/prepare_isolated_demo_db.py --reset

# 6. Start backend API (127.0.0.1:8000) & frontend preview (127.0.0.1:5173)
./scripts/start_submission_demo.sh
```

> [!NOTE]
> **Archive Verification vs. Clean-Host Verification:** Automated packaging verifies ZIP CRC integrity, zero leaked secrets/protected databases, required model artifact presence, `checksums.sha256` verification, and offline extraction smoke loading against `backend/venv`. Cold-installing `pip` / `npm` packages from scratch on a blank VM requires internet access to PyPI/npm registries and should be run via Steps 3–4 above.
