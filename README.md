# AQUAINTEL

### AI-Powered Prawn Farming Decision Support, Safety Engineering & Experimental Disease Intelligence System

**Target Species:** *Litopenaeus vannamei* (Pacific White Shrimp) · **Design Reference:** 10-Hectare Coastal Farm Estate  
**Classification:** Academic Software Research Prototype (`RESEARCH_PROTOTYPE` · `NON_CLINICAL` · `TARGET_SPECIES_UNVALIDATED` · `PRODUCTION_DEPLOYMENT_BLOCKED`)

> [!WARNING]
> AquaIntel is an **academic software research prototype**. It must **not** be used for clinical pathogen diagnosis, veterinary prescription, automated chemical/medication dosing, or unattended physical pond actuator control. Laboratory RT-qPCR testing and qualified veterinary examination remain mandatory.

---

## 1. Project Overview & System Architecture

AquaIntel integrates deterministic aquaculture water-chemistry and safety interlocks, multi-horizon environmental forecasting, synthetic environmental vulnerability scoring, and real-image experimental computer vision disease screening under strict tenant isolation and audit governance.

```mermaid
flowchart LR
    UI["React 19 Web UI & Expo Mobile Client"] -->|"HTTPS / REST + JWT + WS"| API["FastAPI Backend & Tenant Guard (resolve_and_verify_farm)"]
    API --> TELEM["Persisted Telemetry Audit (Freshness / Quality Gating)"]
    API --> SAFETY["Deterministic Safety Interlocks (DO < 4.5 Lockout | DO < 3.2 Stop)"]
    API --> MODE_A["Mode A: Frozen ResNet-18 CV (aquaintel_cv_resnet18_v1)"]
    API --> MODE_B["Mode B: Synthetic RF Disease Risk (disease_risk_pipeline.joblib)"]
    MODE_A --> MODE_C["Mode C: Rule-Based Combined Advisory (No Probability Fusion)"]
    MODE_B --> MODE_C
    TELEM --> DB["Isolated Demo SQLite / PostgreSQL"]
```

### Implemented Software vs. Proposed Physical Hardware

- **Implemented & Verified Software:** FastAPI backend, SQLAlchemy ORM & Alembic migrations, React 19 Vite dashboard, React Native Expo mobile app, telemetry freshness & ammonia ($\text{NH}_3$) speciation checks, C++ portable hardware safety engine (`22/22` unit tests passing), ESP32 firmware host compilation verification, MLOps registry/drift monitoring, and PyTorch ResNet-18 CV training/inference pipeline.
- **Proposed Physical Hardware Architecture (Deferred Beyond Software Prototype):** Field deployment targets ESP32 pond master controllers running local C++ hypoxia/ammonia interlocks over RS-485/ADC electrochemical/optical probes, LoRa 865.2 MHz (IN865) links with AEAD cryptography and persistent NVS nonces, Raspberry Pi edge gateways with offline SQLite spooling, and smart feeder/aerator relays. Hardware chemical dosing remains permanently disabled (`test_chemical_dosing_hard_lock`).

---

## 2. Core Features & Safety Controls

- **Command Center & Fleet Monitoring:** 10-pond overview (`GREEN`, `YELLOW`, `RED`, `STALE`), real-time WebSocket stream simulation (`/ws/telemetry`), and strict distinction between `PERSISTED_OBSERVATIONS` and `EXPLICIT_SIMULATION_MODE`.
- **Water Quality & Climate Forecasting:** Direct vs. calculated chemistry (`Benson & Krause` DO saturation, `Emerson-Trussell` unionized $\text{NH}_3$), multi-horizon forecasting (`3h`–`7d`), and open-meteo weather adapter.
- **Safety Interlocks:**
  - **Authoritative Actuator Lockout (`DO < 4.5 mg/L`):** Automatically blocks remote aerator shutdown / automated feeder dispatch when hypoxia exists or telemetry is stale/missing.
  - **AI Advisory Feed Stop (`DO < 3.2 mg/L`):** Halts AI feeding recommendations on critical hypoxia.
- **Three-Mode Disease Intelligence:**
  - **Mode A — Image-Based Computer Vision (`POST /api/cv/disease-classify`):** Uses frozen Phase 4D.5.2 ResNet-18 (`safetensors`) across 5 classes (`HEALTHY`, `WSSV`, `BLACK_GILL`, `YELLOW_HEAD_DISEASE`, `BLACK_GILL_AND_WSSV`), Layer-4 Grad-CAM overlays with border-attention warnings (`BorderAttn`), and quality/confidence abstention (`< 0.60`).
  - **Mode B — Sensor Data-Based Disease Risk (`POST /api/ai/disease-risk/evaluate`):** Uses `ai/artifacts/disease_risk_pipeline.joblib` (explicitly marked synthetic-data-trained & experimental) over a 17-feature vector built from persisted pond telemetry or explicit simulation sliders.
  - **Mode C — Combined Disease Intelligence (`POST /api/disease/combined-intelligence`):** Reconciles Mode A and Mode B side-by-side through transparent rule-based logic (`NO_PROBABILITY_FUSION_SIDE_BY_SIDE_RULE_ADVISORY`, `combined_disease_probability = null`) without blending incompatible scores into a synthetic probability.
- **Feeding, Growth, Alerts, IoT & MLOps:** Ration calculation, ADG/FCR growth analytics, alarm lifecycle (`Acknowledge`/`Resolve`/`Ignore`), node heartbeat & non-replay nonce verification, and isolated governance model registry.

---

## 3. Computer Vision Benchmark & Independent Evaluation Results

### Dataset Foundation (Phase 4D.5.1)
- **Merged Genuine Dataset (`dsimg_v1_4e23027060c2`):** **2,148 genuine non-augmented images** across `1,326` groups (`train = 1,498`, `validation = 325`, `test = 325`, zero `group_id` leakage across splits).
- **Citations & Attribution (CC BY 4.0):**
  - **TigerShrimpBD v1:** Mendeley Data DOI [`10.17632/9dj4sk5d55.1`](https://data.mendeley.com/datasets/9dj4sk5d55/1) (`1,001` genuine photos; `HEALTHY`, `WSSV`, `BLACK_GILL`, `YELLOW_HEAD_DISEASE`).
  - **ShrimpDiseaseImageBD v3:** Mendeley Data DOI [`10.17632/jhrtdj9txm.3`](https://data.mendeley.com/datasets/jhrtdj9txm.3) & publication [`PMC12048804`](https://pmc.ncbi.nlm.nih.gov/articles/PMC12048804/) (`1,147` valid canonicals; `HEALTHY`, `WSSV`, `BLACK_GILL`, `BLACK_GILL_AND_WSSV`).

### Selected ResNet-18 Performance (`EXP_IMB2_GROUP_BALANCED`)
Frozen model artifact: `ai/artifacts/vision/phase4d5_2/models/aquaintel_cv_resnet18_v1/` (`ResNet18_Weights.IMAGENET1K_V1`, `weights_sha256: f85582db09b2659e67472a33c23ce0b1c7e6babef8d39673963404eb60311be5`).

| Evaluation Partition | Samples | Accuracy | Macro F1 | Balanced Accuracy | Group Macro F1 | CPU Latency (Batch 1) |
| :--- | :---: | :---: | :---: | :---: | :---: | :---: |
| **Validation** | 325 | **82.15%** | **77.12%** | **78.58%** | 76.45% | 8.683 ms |
| **Frozen Independent Test (Evaluated Once)** | **325** | **81.54%** | **76.55%** | **75.49%** | **79.25%** | **7.842 ms** |

---

## 4. Scientific Limitations & Governance

1. **Zero Target-Species & Clinical Validation:** Public image datasets contain **0 verified *Litopenaeus vannamei* images** and **0 laboratory RT-qPCR-confirmed labels**.
2. **Background & Source Confounding Remains Active:** Source-vs-class coupling is strong (`Cramer's V = 0.4304`), empty-border diagnostic training (`DIAG_BG_ONLY_BORDER`) reached `0.7723` accuracy (`0.6430` Macro F1), dataset source prediction reached `0.9969` (full) / `0.9631` (ROI), and cross-source transfer dropped to `0.3907–0.4193` Macro F1. Background shortcut learning has **not** been eliminated.
3. **Synthetic Tabular Baseline:** Mode B Random Forest weights (`ai/artifacts/disease_risk_pipeline.joblib`) are trained strictly on `1,200` synthetic rows for environmental vulnerability estimation.
4. **Governance Enforcement:** Isolated model registry classifies the vision bundle as `EXPERIMENTAL` / `OFFLINE` (`can_deploy_production = False`).

---

## 5. Technology Stack

- **Backend:** Python 3.12+ (tested on Python 3.15.1), FastAPI, Pydantic v2, SQLAlchemy 2.0, Alembic, ReportLab
- **AI / CV:** PyTorch `2.15.0`, Torchvision `0.29.2`, SafeTensors `0.8.0`, Scikit-learn, NumPy, Pandas, SciPy, Pillow, OpenCV, Matplotlib
- **Web Frontend:** React 19, TypeScript, Vite, Tailwind CSS, Recharts, Lucide Icons
- **Mobile App:** Expo / React Native, TypeScript, Jest
- **IoT / Embedded:** C++ host safety engine (`safety_engine.cpp`), Arduino/ESP32 sketch (`esp32_pond_master.ino`), Python LoRa gateway simulator

---

## 6. Installation & Isolated Startup

```bash
# 1. Configure safe isolated demonstration environment
cp .env.demo.example .env

# 2. Install backend + computer vision Python dependencies
python3 -m venv backend/venv
source backend/venv/bin/activate
pip install -r backend/requirements.txt -r ai/vision/requirements-cv.txt

# 3. Install frontend dependencies & build production bundle
npm --prefix frontend install
npm --prefix frontend run build

# 4. Initialize isolated demo database (/tmp/aquaintel_submission_demo.db) & launch UI + API
./scripts/start_submission_demo.sh
```

- Open `http://127.0.0.1:5173` (frontend UI) and `http://127.0.0.1:8000/docs` (FastAPI OpenAPI docs).
- Click the top-right user profile pill in the navigation bar to sign in via the local seeded operator accounts created by `backend/app/seed_data.py` during isolated database initialization (literal credentials omitted from repository docs).
- Raw/processed training image datasets (`ai/data/disease_images/`) are excluded from Git tracking; image uploads work out of the box using the included `model.safetensors`, while curated validation samples require downloading the two Mendeley datasets listed above.

---

## 7. Engineering Documentation Index

- [Submission Readiness Report](AQUAINTEL_FINAL_SUBMISSION_READINESS_REPORT.md)
- [Computer Vision Training & Independent Test Report](AQUAINTEL_PHASE_4D_5_2_COMPUTER_VISION_TRAINING_REPORT.md)
- [Runnable Software Startup & Acquisition Guide](RUNNABLE_SOFTWARE_STARTUP.md)
- [System, AI & Proposed Hardware Architecture](submission_package/02_ARCHITECTURE_AND_HARDWARE/SYSTEM_AND_AI_ARCHITECTURE.md)
- [Core Architecture Notes](docs/architecture.md) · [API Reference](docs/api.md) · [Safety Interlocks](docs/safety.md) · [IoT Integration](docs/iot-integration.md)
