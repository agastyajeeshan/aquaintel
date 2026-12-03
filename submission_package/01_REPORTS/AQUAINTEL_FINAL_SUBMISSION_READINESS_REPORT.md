# AQUAINTEL — FINAL SUBMISSION READINESS REPORT

**Submission Target Date:** December 4, 2026  
**Report Generated:** 2026-12-03  
**Platform Classification:** Academic Software Research Prototype  
**Governance Status:** `RESEARCH_PROTOTYPE` · `NON_CLINICAL` · `TARGET_SPECIES_UNVALIDATED` · `PRODUCTION_DEPLOYMENT_BLOCKED`  
**Isolated Registry Status:** `EXPERIMENTAL` / `OFFLINE` (`can_deploy_production = False`)

---

## 1. Executive Summary

All core software engineering, experimental computer vision training, independent frozen test evaluation, environmental risk pipeline integration, combined rule-based disease intelligence, safety lockouts, and regression verification for tomorrow's AquaIntel submission prototype are complete and verified:

- **Mode A (Image Computer Vision):** Finalized Phase 4D.5.2 ResNet-18 safetensors bundle (`AQUAINTEL-CV-DISEASE-RESEARCH-V1`, `aquaintel_cv_resnet18_v1`) integrated with Grad-CAM attention visualization (`BorderAttn` shortcut telemetry) and uncertainty abstention across 5 classes (`HEALTHY`, `WSSV`, `BLACK_GILL`, `YELLOW_HEAD_DISEASE`, `BLACK_GILL_AND_WSSV`).
- **Mode B (Sensor/Environmental Disease Risk):** Reuses verified `ai/artifacts/disease_risk_pipeline.joblib` (explicitly labeled **synthetic-data-trained & experimental**) alongside persisted pond telemetry (`SUFFICIENT_DATA` / `STALE_DATA` / `INSUFFICIENT_DATA` fail-closed audit) and manual/simulated parameter sliders.
- **Mode C (Combined Disease Intelligence):** `POST /api/disease/combined-intelligence` reconciles Mode A + Mode B side-by-side through transparent rule-based advisory (`NO_PROBABILITY_FUSION_SIDE_BY_SIDE_RULE_ADVISORY`, `combined_disease_probability = null`), enforcing DO **< 4.5 mg/L authoritative actuator lockout**, DO **< 3.2 mg/L AI advisory feed stop**, **zero physical actuator dispatch**, and **zero automatic chemical dosing**.
- **Automated Regression Verification:** **568 automated tests passed, 0 failed** (plus 1 C++ ESP32 firmware host compilation verification + web & mobile TypeScript/Vite build checks = **571 total checks**).

---

## 2. Verified AI & Computer Vision Model Metrics

### 2.1 Mode A — Frozen ResNet-18 Computer Vision Model (`aquaintel_cv_resnet18_v1`)

| Evaluation Split | Sample Count | Accuracy | Macro F1 | Balanced Accuracy | Group Macro F1 | Median CPU Latency (B=1) |
| :--- | :---: | :---: | :---: | :---: | :---: | :---: |
| Validation (`EXP_IMB2_GROUP_BALANCED`) | 325 | **0.8215** | **0.7712** | **0.7858** | 0.7645 | 8.683 ms |
| **Frozen Independent Test (Evaluated Once)** | **325** | **0.8154** | **0.7655** | **0.7549** | **0.7925** | **7.842 ms** |

- **Per-Class Test Metrics (`n=325`):**
  - `HEALTHY` (n=124): Precision `0.9725`, Recall `0.8548`, F1 `0.9099`
  - `WSSV` (n=122): Precision `0.8231`, Recall `0.8770`, F1 `0.8492`
  - `BLACK_GILL` (n=36): Precision `0.5510`, Recall `0.7500`, F1 `0.6353`
  - `YELLOW_HEAD_DISEASE` (n=8): Precision `1.0000`, Recall `0.7500`, F1 `0.8571`
  - `BLACK_GILL_AND_WSSV` (n=35): Precision `0.6129`, Recall `0.5429`, F1 `0.5758`

- **One-Shot Frozen Independent Test Protocol Attestation:**
  - Verified model bundle checksums (`ai/artifacts/vision/phase4d5_2/models/aquaintel_cv_resnet18_v1/checksums.sha256`: all 9 files `OK`, `weights_sha256: f85582db09b2659e67472a33c23ce0b1c7e6babef8d39673963404eb60311be5`).
  - Verified exact preprocessing (`224×224` letterbox pad, RGB `[114, 114, 114]`, ImageNet normalization, `hue_jitter = 0.0`) and 5-class mapping (`0: HEALTHY .. 4: BLACK_GILL_AND_WSSV`).
  - Two prior dry invocation errors in [test_evaluation.py](file:///Users/jeeshan/Documents/projects/aquaintel/ai/vision/test_evaluation.py) failed cleanly *before* accessing `splits/test.csv`: first at import line 24 (`evaluate_risk_coverage` import path), second at line 86 (`AttributeError` on attribute name before line 90 dataset check and line 91 `load_partition_manifest("test", ...)`). Neither exposed predictions or metrics.
  - All test outputs (`independent_test_evaluation.json`, `test_predictions.csv`, `test_confusion_matrix.png`) were generated once at `2026-12-03 15:49:50` with zero subsequent tuning or retraining.

### 2.2 Mode B — Tabular Disease Risk Pipeline (`ai/artifacts/disease_risk_pipeline.joblib`)

- **Model ID:** `AQUAINTEL-RF-DISEASE-V1.0-SYNTHETIC`
- **Provenance:** Synthetic-data-trained (1,200 rows; 17-feature physiological/management vector covering `culture_day`, `temperature_c`, `do_mg_l`, `ph`, `salinity_ppt`, `tan_mg_l`, `unionized_nh3_mg_l`, `turbidity_ntu`, `water_level_m`, `estimated_biomass_kg`, `feed_kg_last_24h`, `mortality_count_24h`, `abnormal_behavior_observed`, one-hot `feeding_response`).
- **Classification Status:** Experimental / Non-Clinical (`NOT_VALIDATED_FOR_REAL_WORLD_DISEASE_PREDICTION`).

---

## 3. Integrated Software & Safety Architecture

### Key Implemented Components

1. **Vision Inference & Combined Rule Service:** [ai/vision/inference_service.py](file:///Users/jeeshan/Documents/projects/aquaintel/ai/vision/inference_service.py)
2. **One-Shot Frozen Test Evaluator:** [ai/vision/test_evaluation.py](file:///Users/jeeshan/Documents/projects/aquaintel/ai/vision/test_evaluation.py)
3. **Backend Computer Vision API:** [backend/app/api/cv.py](file:///Users/jeeshan/Documents/projects/aquaintel/backend/app/api/cv.py)
   - `GET /api/cv/disease-model-status` — Verified ResNet-18 metadata, test metrics, and governance flags
   - `GET /api/cv/disease-samples` & `GET /api/cv/disease-samples/{sample_id}/image` — 5 curated validation-split specimens (never frozen test split)
   - `POST /api/cv/disease-classify` — Real uploaded or validation sample inference + Grad-CAM + uncertainty abstention
   - `POST /api/cv/analyze` & `GET /api/cv/samples` — Preserved OpenCV check-tray preview
4. **Backend Disease Intelligence API:** [backend/app/api/disease.py](file:///Users/jeeshan/Documents/projects/aquaintel/backend/app/api/disease.py)
   - `POST /api/disease/combined-intelligence` — Tenant-verified Mode A + Mode B + Mode C combined evaluation enforcing auth, `resolve_and_verify_farm`, zero probability fusion, DO `4.5 mg/L` actuator lockout, DO `3.2 mg/L` feed stop advisory, and mandatory RT-qPCR notices
5. **Frontend Web Pages:**
   - [frontend/src/pages/ComputerVision.tsx](file:///Users/jeeshan/Documents/projects/aquaintel/frontend/src/pages/ComputerVision.tsx) — Mode A 5-class ResNet-18 specimen inspector + Grad-CAM viewer + OpenCV check-tray preview
   - [frontend/src/pages/DiseaseIntelligence.tsx](file:///Users/jeeshan/Documents/projects/aquaintel/frontend/src/pages/DiseaseIntelligence.tsx) — Mode C / Mode A / Mode B interactive selector, upload & curated specimens, telemetry vs simulated toggle, `pH`/`Salinity`/`DO`/`Temp`/`TAN`/`Mortality` controls, and rule advisory display
   - [frontend/src/pages/Auth.tsx](file:///Users/jeeshan/Documents/projects/aquaintel/frontend/src/pages/Auth.tsx) & [frontend/src/services/api.ts](file:///Users/jeeshan/Documents/projects/aquaintel/frontend/src/services/api.ts) — Real JWT Bearer token storage via `/api/auth/login`
   - [frontend/vite.config.ts](file:///Users/jeeshan/Documents/projects/aquaintel/frontend/vite.config.ts) — Local `/api` & `/ws` proxy routing for both `dev` and `preview`

---

## 4. Exact Startup Commands & Isolated Demonstration Walkthrough

### 4.1 One-Command Startup (Uses Isolated `/tmp/aquaintel_submission_demo.db`)

```bash
./scripts/start_submission_demo.sh
```

Or run step-by-step in separate terminals:

```bash
# 1. Seed fresh isolated demo SQLite DB (never modifies protected ./aquaintel.db)
backend/venv/bin/python scripts/prepare_isolated_demo_db.py --reset

# 2. Build frontend production bundle
npm --prefix frontend run build

# 3. Start FastAPI backend on port 8000
MPLCONFIGDIR=/tmp/aquaintel_mplconfig \
TORCH_HOME=ai/artifacts/vision/phase4d5_2/pretrained_cache \
DATABASE_URL=sqlite:////tmp/aquaintel_submission_demo.db \
DEMO_MODE=True \
ENVIRONMENT=development \
backend/venv/bin/uvicorn app.main:app --app-dir backend --host 127.0.0.1 --port 8000

# 4. Start Vite frontend on port 5173 (or 5174 if 5173 is occupied)
npm --prefix frontend run preview -- --host 127.0.0.1 --port 5173
```

Open `http://127.0.0.1:5173`, click the top-right user profile pill to open Login (`Auth`), and sign in with your local seeded farm account (see `backend/app/seed_data.py`; literal passwords omitted from documentation).

### 4.2 Eight-Step Demonstration Script

1. **Normal Pond Monitoring:** On **Dashboard** & **Ponds**, inspect Pond 01–03 (`GREEN`, DO ~6.4 mg/L, TAN ~0.02 mg/L, Temp ~29.2 °C).
2. **Simulated Water Quality Deterioration:** Inspect **Pond 08** (`RED`, hypoxic DO 3.4 mg/L, elevated TAN 0.16 mg/L) or adjust telemetry sliders on **Disease Intelligence** (`[SIMULATED / WHAT-IF]` badge clearly visible).
3. **Sensor Data-Based Disease Risk Prediction (Mode B):** On **Disease Intelligence**, select Mode B and adjust `DO = 3.0 mg/L`, `Temp = 25.5 °C`, `TAN = 0.16 mg/L`, `Mortality = 18` to observe `disease_risk_pipeline.joblib` multi-class output tagged **SYNTHETIC-DATA-TRAINED / EXPERIMENTAL**.
4. **Actual Shrimp Image Classification (Mode A):** On **Computer Vision** (`ResNet-18 Disease Pathology` tab), upload a shrimp photo or select validation specimens (`HEALTHY`, `WSSV`, `BLACK_GILL`, `YELLOW_HEAD_DISEASE`, `BLACK_GILL_AND_WSSV`); verify 5-class probabilities, CPU latency, Grad-CAM heatmap (`BorderAttn`), abstention threshold (`0.60`), and `RESEARCH_PROTOTYPE / PRODUCTION_DEPLOYMENT_BLOCKED` tags.
5. **Combined Disease Intelligence (Mode C):** On **Disease Intelligence** (`MODE C — Combined Intelligence`), observe side-by-side Mode A image classification + Mode B environmental risk + transparent Mode C rule advisory (`NO_PROBABILITY_FUSION_SIDE_BY_SIDE_RULE_ADVISORY`).
6. **Feeding Safety Lockout:** Lower DO below `4.5 mg/L` (`Actuator Lockout Active`) and below `3.2 mg/L` (`AI Feed Stop Advisory Active`) on **Feeding** & **Disease Intelligence**, confirming automated physical actuator/chemical dispatch remains blocked.
7. **AI Recommendations:** Review prioritized non-destructive recommendations (RT-qPCR laboratory confirmation, check-tray physical inspection, dissolved oxygen stabilization).
8. **Alerts and Historical Trends:** Inspect **Water Quality** (24h diurnal DO/Temp/Ammonia curves), **Alerts**, **IoT Devices**, and **MLOps Studio**.

---

## 5. Final Regression & Integrity Verification Results

All automated checks executed after final edits (zero failures, zero skipped assertions, zero double-counting):

| Verification Tier | Command / Target | Result |
| :--- | :--- | :---: |
| **Backend + AI + CV + Combined Mode API** | `backend/venv/bin/python -m pytest backend/tests` | **441 passed** (`52.07s`) |
| **IoT Gateway & Firmware Security Tests** | `backend/venv/bin/python -m pytest iot/tests` | **58 passed** (`0.13s`) |
| **C++ Portable Safety Engine** | `./iot/tests/test_safety_engine` | **22 passed** (`0 failed`) |
| **ESP32 Firmware Compilation Link** | `./iot/tests/test_firmware_compilation` | **1 compiled & linked** |
| **Web Frontend Tests + Prod Build** | `npm --prefix frontend test && npm --prefix frontend run build` | **9 passed** + clean `tsc -b` & `vite build` |
| **Mobile App Tests + Typecheck** | `npm --prefix mobile test && (cd mobile && npx tsc --noEmit)` | **38 passed** (8 suites) + clean `tsc` |
| **Automated Test Case Total** | `441 + 58 + 22 + 9 + 38` | **568 passing tests** (**571 total checks** w/ firmware & builds) |

### Protected Baseline Checksums Verified Intact

- `aquaintel.db`: `86ce05f2f88e32122f5a0d3c83e4bfd9862552a51ebf909feeaff914c2eec5ce`
- `ai/artifacts/disease_risk_pipeline.joblib`: `9fe2f8caef0a20ee0d99b6083e966baa3499ad9edc6d935a78ec3836715557ba`
- `ai/data/disease_images/processed/v1/checksums.sha256`: `4e23027060c29e09ff3cf4ddf02d5bec7231915cbba97c38bbd435325686b5ab`
- Git HEAD: `938c84709158b85487b2e4f12aea8d60ab7d7ca2` (`fix/aquaintel-production-stabilization`)

---

## 6. Known Limitations, Live UI Capture Status & Deferred Research Work

1. **Zero Field *Litopenaeus vannamei* / RT-qPCR Ground Truth:** Mode A CV weights are trained strictly on public Bangladesh prawn photographs (`0` verified *L. vannamei*, `0` laboratory PCR confirmation); Mode B RF weights (`disease_risk_pipeline.joblib`) are trained strictly on synthetic tabular data (`1,200` rows).
2. **Background & Source Confounding:** Not eliminated (`DIAG_BG_ONLY_BORDER` 0.7723 acc; cross-source transfer drops to `0.3907–0.4193` Macro F1). Must not be used in production or autonomous actuator/chemical pipelines.
3. **Live Chrome UI Screenshot Capture Requires Manual Capture:** Background demo servers (`http://127.0.0.1:8000/` API on `/tmp/aquaintel_submission_demo.db` and `http://127.0.0.1:5174/` frontend preview) are up and verified healthy, while automated screenshot capture hit two environment constraints without modifying user security settings: (a) Chrome `DevToolsActivePort` ENOENT (`chrome://inspect/#remote-debugging` disabled), and (b) no Playwright/Puppeteer installation present and headless Chrome blocked inside macOS terminal sandbox. Exact manual instructions for all 14 views (`01_login_and_auth.png` .. `14_mlops_studio.png`) are documented in [SCREENSHOT_CAPTURE_STATUS.md](file:///Users/jeeshan/Documents/projects/aquaintel/submission_package/05_SCREENSHOTS/SCREENSHOT_CAPTURE_STATUS.md).
4. **Submission Package Archive Scope (`AQUAINTEL_FINAL_SUBMISSION.zip`):** Contains the sanitized `submission_package/` directory (**documentation, architecture/hardware Mermaid specs, Model Performance & Grad-CAM charts, 21-experiment benchmark CSV, frozen test JSON, dataset citations, 5-minute demo script, and startup manual**). Excludes passwords, tokens, private keys, `aquaintel.db`, `venv/`, `node_modules/`, raw source code, and large binary model weights (runnable codebase & weights remain verified in the workspace).
5. **Deferred Beyond Submission:**
   - Collection of authenticated, RT-qPCR-confirmed *Litopenaeus vannamei* pond photography for prospective external validation.
   - Alembic migration `P3` (`sensor_readings` composite index adoption) deferred to Phase 4E post-submission.
