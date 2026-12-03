# AquaIntel — Installation & Isolated Demonstration Startup Guide

## 1. Prerequisites

- Python 3.12+ (verified on Python 3.15.1 in `backend/venv`)
- Node.js 20+ & npm (verified for `frontend/`)
- Pre-trained cache directory `ai/artifacts/vision/phase4d5_2/pretrained_cache` & published bundle `ai/artifacts/vision/phase4d5_2/models/aquaintel_cv_resnet18_v1`

## 2. Environment Setup (Fresh Host)

```bash
# Backend Python environment
python3 -m venv backend/venv
source backend/venv/bin/activate
pip install -r backend/requirements.txt
pip install -r ai/vision/requirements-cv.txt

# Frontend dependencies & build
npm --prefix frontend install
npm --prefix frontend run build
```

## 3. Running the Isolated Demonstration Environment

> [!IMPORTANT]
> Always use an isolated demo database path (such as `/tmp/aquaintel_submission_demo.db`) for live demonstrations so protected baseline databases (`aquaintel.db`) remain byte-identical. Configure or rotate authentication secrets (`SECRET_KEY`) via environment variables when deploying outside local demos.

### Option A — Single-Script Launch

```bash
./scripts/start_submission_demo.sh
```

### Option B — Manual Step-by-Step Launch

```bash
# 1. Seed isolated demonstration SQLite DB
backend/venv/bin/python scripts/prepare_isolated_demo_db.py --reset

# 2. Start Backend API (Port 8000)
MPLCONFIGDIR=/tmp/aquaintel_mplconfig \
TORCH_HOME=ai/artifacts/vision/phase4d5_2/pretrained_cache \
DATABASE_URL=sqlite:////tmp/aquaintel_submission_demo.db \
DEMO_MODE=True \
ENVIRONMENT=development \
backend/venv/bin/uvicorn app.main:app --app-dir backend --host 127.0.0.1 --port 8000

# 3. Start Frontend Preview Server (Port 5173 or 5174)
npm --prefix frontend run preview -- --host 127.0.0.1 --port 5173
```

Open `http://127.0.0.1:5173` in a modern browser. Click the top-right profile pill in the navigation bar to open the Login / Operator Profile Switcher and sign in with your local seeded operator account (defined locally during isolated seeding; do not expose real credentials in public packages).

## 4. Verification Commands

```bash
# Full Backend + AI + CV + Combined Mode Pytest (441 tests)
MPLCONFIGDIR=/tmp/aquaintel_mplconfig \
TORCH_HOME=ai/artifacts/vision/phase4d5_2/pretrained_cache \
backend/venv/bin/python -m pytest backend/tests -q

# IoT Gateway & Firmware Security Tests (58 tests)
backend/venv/bin/python -m pytest iot/tests -q

# Native C++ Safety Engine & ESP32 Compilation Check
./iot/tests/test_safety_engine
./iot/tests/test_firmware_compilation

# Frontend Tests & Production Build
npm --prefix frontend test && npm --prefix frontend run build

# Mobile Tests & Typecheck
npm --prefix mobile test && (cd mobile && npx tsc --noEmit)
```
