# AquaIntel — Final Project Report (Academic Software Research Prototype)

**Submission Target:** December 4, 2026  
**Target Organism:** *Litopenaeus vannamei* (Pacific White Shrimp)  
**Classification:** Academic Software Research Prototype (`RESEARCH_PROTOTYPE`, `NON_CLINICAL`, `TARGET_SPECIES_UNVALIDATED`, `PRODUCTION_DEPLOYMENT_BLOCKED`)

---

## 1. Problem Statement & Motivation

Intensive *Litopenaeus vannamei* aquaculture ponds face rapid hypoxia events, unionized ammonia ($\text{NH}_3$) toxicity spikes, and infectious outbreaks such as White Spot Syndrome Virus (WSSV), Yellow Head Disease (YHD), and Black Gill syndrome. Manual periodic check-tray checks often miss sub-hour oxygen drops and early visual lesions, while automated feeding during hypoxic episodes accelerates pond mortality.

AquaIntel addresses this gap as a multi-tier decision-support software platform unifying:
1. Deterministic water chemistry & actuator safety engineering (`DO < 4.5 mg/L` lockout, `DO < 3.2 mg/L` AI feeding stop advisory),
2. Physics-informed water quality prediction & environmental disease vulnerability estimation, and
3. Experimental computer vision prawn lesion screening with uncertainty abstention and explainable Grad-CAM diagnostics.

---

## 2. Implemented Capabilities

1. **Multi-Tenant Backend (`FastAPI` + `SQLAlchemy`):** Farm/pond CRUD, RBAC JWT authentication, tenant boundary checks (`resolve_and_verify_farm`), sensor telemetry ingestion with freshness/completeness gating (`SUFFICIENT_DATA` / `STALE_DATA` / `INSUFFICIENT_DATA`), alert engine, feeding/aeration advisories, and MLOps model/drift monitoring.
2. **Computer Vision Disease Screening (`ai/vision/` — Phase 4D.5.1 & 4D.5.2):**
   - Verified 2,148-image, 1,326-group dataset foundation (`dsimg_v1_4e23027060c2`) split cleanly with zero group leakage (`1,498 / 325 / 325`).
   - Trained and benchmarked 21 controlled configurations across 4 ImageNet-1K CNN backbones, class-imbalance methods, label-independent ROI cropping, background-robustness augmentation, and shortcut diagnostics.
   - Selected `EXP_IMB2_GROUP_BALANCED` (`resnet18`) purely on validation metrics (`82.15%` acc, `0.7712` Macro F1) and evaluated **once** on the 325 frozen test images (**81.54% accuracy**, **0.7655 Macro F1**, **0.7925 Group Macro F1**, **7.842 ms** median CPU inference latency).
3. **Hybrid Combined Disease Intelligence (`Mode A` + `Mode B` + `Mode C`):**
   - `Mode A`: Frozen ResNet-18 5-class screening (`HEALTHY`, `WSSV`, `BLACK_GILL`, `YELLOW_HEAD_DISEASE`, `BLACK_GILL_AND_WSSV`), Grad-CAM saliency + outer-border shortcut metric (`BorderAttn`), and quality/confidence abstention.
   - `Mode B`: Tabular environmental risk estimation (`disease_risk_pipeline.joblib`, clearly labeled synthetic-data-trained/experimental) paired with unionized ammonia ($\text{NH}_3$) speciation and persisted pond telemetry checks.
   - `Mode C`: Side-by-side rule-based advisory reconciling visual lesions with environmental water stress **without fusing incompatible probabilities**.
4. **Edge Firmware & Safety Verification (`iot/`):** C++ safety engine with AEAD verification, monotonic NVS nonce protection, hypoxia/ammonia interlocks, and hard chemical dosing lock.

---

## 3. Summary of Verified Software Quality

| Subsystem | Verification Result |
| :--- | :--- |
| Backend, AI & Integrated Mode A/B/C Suite (`backend/tests`) | **441 passed, 0 failed** (`52.07s`) |
| IoT Security & Firmware Simulation (`iot/tests`) | **58 passed, 0 failed** (`0.13s`) |
| Native C++ Safety Engine (`test_safety_engine`) | **22 passed, 0 failed** |
| ESP32 Host Firmware Compilation (`test_firmware_compilation`) | **1 compiled & linked** |
| React Web Frontend (`npm test && npm run build`) | **9 passed** + clean TypeScript/Vite build |
| React Native Mobile App (`npm test && tsc --noEmit`) | **38 passed** (8 suites) + clean TypeScript check |
| **Total Verified Suite** | **568 automated tests / 571 verification checks (0 failures)** |

---

## 4. Scientific Limitations & Scope Boundaries

1. **Zero Target-Species & Lab Confirmation:** Public vision training data contains `0` verified *L. vannamei* photographs and `0` RT-qPCR laboratory confirmations.
2. **Unresolved Domain & Background Shortcuts:** Center-occluded border-only diagnostics achieved `0.7723` validation accuracy (`0.6430` Macro F1), and cross-dataset transfer dropped to `0.3907–0.4193` Macro F1.
3. **Synthetic Tabular Baseline:** Mode B Random Forest weights are trained on 1,200 synthetic tabular records and serve only as an environmental vulnerability prototype.
4. **Academic Demonstration Only:** Production clinical deployment, physical field actuator switching, and chemical dosing are strictly blocked.
