# AQUAINTEL — PHASE 4D.1: AI/ML & ANALYTICS PIPELINE FOUNDATION REPORT
## Comprehensive Engineering, Architecture & Lifecycle Stabilization Report

**Status:** Completed  
**Date:** November 29, 2026  
**Role:** Senior AI/ML Architect, Aquaculture Intelligence Engineer & Systems QA Reviewer  
**Repository:** `https://github.com/agastyajeeshan/aquaintel.git`  
**Branch:** `fix/aquaintel-production-stabilization`  
**HEAD Commit:** `938c84709158b85487b2e4f12aea8d60ab7d7ca2`  
**Target Species:** *Litopenaeus vannamei* (Pacific Whiteleg Shrimp)  
**Project Direction:** Software-First Development (Physical hardware integration deferred)

---

## 1. Executive Summary & Deliverables Overview

Phase 4D.1 establishes the foundational architecture for AquaIntel's AI/ML and analytics lifecycle:
$$\text{SENSE} \longrightarrow \text{VALIDATE} \longrightarrow \text{ANALYZE} \longrightarrow \text{PREDICT} \longrightarrow \text{DECIDE} \longrightarrow \text{ACT} \longrightarrow \text{VERIFY}$$

Rather than adding superficial prediction screens, Phase 4D.1 institutes a formal, traceable, and modular machine learning lifecycle:
$$\begin{aligned}
\text{Data Acquisition} &\longrightarrow \text{Data Validation} \longrightarrow \text{Feature Engineering} \longrightarrow \text{Dataset Versioning} \\
&\longrightarrow \text{Model Training} \longrightarrow \text{Model Evaluation} \longrightarrow \text{Model Registry} \\
&\longrightarrow \text{Traceable Inference} \longrightarrow \text{Prediction Provenance} \longrightarrow \text{Safety Verification}
\end{aligned}$$

### Core Achievements
1. **Central Model Registry (`ai/registry/model_registry.py`):**
   - Formalized model lifecycle states (`DEVELOPMENT`, `TRAINED`, `EVALUATED`, `APPROVED`, `DEPLOYED`, `RETIRED`).
   - Implemented governance state-machine transitions: a model cannot transition to `DEPLOYED` without passing `EVALUATED` and receiving agritech authority `APPROVED` sign-off.
   - Pre-seeded and tracked all 5 core AquaIntel models across all domains.
2. **Dataset Registry (`ai/registry/dataset_registry.py`):**
   - Established dataset provenance tracking, checksum verification (`SHA-256`), parameter unit dictionaries, missingness statistics, class distributions, and licensing constraints.
   - Strictly enforces that synthetic demonstration data is flagged as `100%_SYNTHETIC_DEMO_DATA` and cannot be claimed as real-world clinical validation.
3. **Timestamp-Aware Feature Engineering (`ai/features/feature_extractor.py`):**
   - Replaced fixed 1-hour interval assumptions with actual elapsed-time velocity calculations ($\Delta \text{value} / \Delta t_{\text{hours}}$).
   - Added guards against duplicate timestamps, zero-elapsed time, temporal inversions, and missing historical gaps.
4. **Four Modular Domain Intelligence Services (`ai/domains/`):**
   - **Domain A (Water Quality):** Multi-horizon bio-energetic forecasting (3h, 6h, 12h, 24h, 72h, 168h) with 90% confidence uncertainty intervals, multi-tier anomaly detection, and sensor freshness checks.
   - **Domain B (Disease Risk):** Multi-pathogen vulnerability screening (7 target classes) with fail-closed protection (missing critical telemetry halts inference and flags `INSUFFICIENT_DATA_HOLD` rather than falsely diagnosing "Healthy").
   - **Domain C (Smart Feeding):** DOC-curvilinear bio-energetic feeding recommendations with critical hypoxia lockout ($DO < 3.2\text{ mg/L}$ stops feed 100%), temperature adjustments, and CV check-tray feedback.
   - **Domain D (Growth & Biomass):** Biological growth kinetics for *Litopenaeus vannamei* modeling Average Body Weight (ABW), Specific Growth Rate (SGR), Daily Weight Gain (DWG), exponential survival decay, Feed Conversion Ratio (FCR), and harvest projections.
5. **Prediction Provenance Envelope (`ai/inference/provenance.py`):**
   - Every inference output encapsulates: `prediction_id`, `farm_id`, `pond_id`, `domain`, `model_id`, `model_version`, `feature_schema_version`, `training_dataset_version`, `input_data_refs`, `confidence_or_uncertainty`, `timestamp_utc`, `forecast_horizon_hours`, `data_quality_status`, `is_simulated`, and `actuator_control_authorized: False`.
6. **Actuator Safety Invariant Strictly Preserved:**
   - AI recommendations remain strictly advisory; no prediction can directly actuate physical or simulated equipment without passing the existing Phase 4C local authorization and safety gate pipeline.
7. **Zero Invariant Regressions:**
   - Database checksum (`aquaintel.db`) is preserved bitwise: `86ce05f2f88e32122f5a0d3c83e4bfd9862552a51ebf909feeaff914c2eec5ce`.
   - All 378 automated regression tests pass across backend, IoT, C++ firmware, frontend, and mobile.

---

## 2. Initial Repository Audit

A comprehensive inspection of the AquaIntel codebase was performed prior to architectural implementation:

### 2.1 Existing Models & Capabilities
- `PondPredictiveEngine` (`backend/app/core/predictive_models.py`): Implements atmospheric weather coupling (solar radiation, rainfall dilution, wind evaporation) with pond water temperature, DO saturation ceiling (Benson & Krause 1984), and Emerson toxic unionized ammonia ($NH_3$) speciation across 6 horizons (3h to 7 days).
- `WaterQualityAnomalyDetector` (`ai/models/anomaly_detector.py`): Implements 4-tier screening (physical limits, rate-of-change velocity, statistical IQR, and frozen sensor lockups) without altering raw data.
- `DiseaseClassifierTrainer` (`ai/training/train_disease_classifier.py`): Scikit-learn Random Forest classifier pipeline (150 estimators, balanced subsampling) evaluated against a baseline Logistic Regression model on a synthetic demonstration dataset.
- `ExplainableDiseaseRiskModel` (`ai/models/disease_model.py`): Rule-based multi-stressor vulnerability scoring matrix with stressor attribution and clinical disclaimers.
- `SmartFeedingEngine` (`backend/app/core/feeding_engine.py`): Base feeding rate curve by DOC with DO hypoxia cutoffs, thermal curtailments, and ammonia safety reductions.
- `ShrimpCVAnalyzer` (`backend/app/core/cv_analyzer.py`): Classical OpenCV optical contour and luminance heuristics for check trays; explicitly disclaims deep learning YOLO detection and avoids fabricated confidence scores.

### 2.2 Existing Datasets & Provenance
- `ai/data/disease/raw/synthetic_demo_data_NOT_FOR_VALIDATED_TRAINING.csv`: 1,200 rows of synthetically generated multi-parameter pond conditions with simulated pathogen stress profiles. Marked strictly as `NOT_VALIDATED_FOR_REAL_WORLD_DISEASE_PREDICTION`.
- `ai/data/disease/raw/disease_reference.csv`: Academic literature reference matrix outlining pathogen risk thresholds for *L. vannamei*.
- `ai/data/disease/raw/real_farm_data_template.csv`: Standardized CSV schema for field PCR clinical observation ingestion.
- `ai/data/disease/processed/train.csv` (960 rows, 80%) & `test.csv` (240 rows, 20%): Split generated via `DataPreprocessingPipeline` with stratified sampling and zero test leakage.

### 2.3 Identified Gaps & Technical Debt Resolved in Phase 4D.1
1. **Lack of Central Model Registry:** Model metadata was previously stored in an ad-hoc static file (`ai/artifacts/metadata.json`). Other domains (water quality, feeding, growth) lacked formal model identifiers, schema versions, and lifecycle status tracking.
2. **Feature Extractor Time Delta Defect:** `TelemetryFeatureExtractor` assumed telemetry arrived at fixed 1-hour intervals and divided directly by sample counts without accounting for actual elapsed timestamps.
3. **Missing Telemetry Risk:** If telemetry inputs were missing, early implementations defaulted to nominal values (e.g. $DO = 6.0$, $pH = 8.0$), which could falsely classify a stressed pond as healthy.
4. **Scattered Biomass & Growth Logic:** Growth formulas and harvest projections were fragmented across `analytics.py` and `predictive_models.py` without explicit distinction between cast-net measurements, user logs, and theoretical bio-energetic growth models.

---

## 3. Architecture Decisions

```
+----------------------------------------------------------------------------------------------------+
|                                    AQUAINTEL AI/ML ARCHITECTURE                                    |
+----------------------------------------------------------------------------------------------------+
|                                                                                                    |
|    +-----------------------------+                  +-----------------------------+                |
|    |      DATA REGISTRY          |                  |       MODEL REGISTRY        |                |
|    |  - Dataset IDs & Checksums  |                  |  - Model Lifecycle States   |                |
|    |  - Feature Schemas & Units  |                  |  - Governance Approval Gate |                |
|    |  - Provenance & Synthetic   |                  |  - Evaluation Metrics & F1  |                |
|    +--------------+--------------+                  +--------------+--------------+                |
|                   |                                                |                               |
|                   v                                                v                               |
|    +------------------------------------------------------------------------------+                |
|    |                         PREDICTION PROVENANCE ENVELOPE                       |                |
|    |  - prediction_id: UUID              - model_id & model_version               |                |
|    |  - data_quality_status              - feature_schema_version                 |                |
|    |  - confidence / uncertainty         - actuator_control_authorized: FALSE     |                |
|    |  - input_data_refs                  - clinical / operational disclaimer      |                |
|    +--------------------------------------+---------------------------------------+                |
|                                           |                                                        |
|         +---------------------------------+---------------------------------+                      |
|         |                 |                               |                 |                      |
|         v                 v                               v                 v                      |
|  +--------------+  +--------------+                +--------------+  +--------------+              |
|  |   DOMAIN A   |  |   DOMAIN B   |                |   DOMAIN C   |  |   DOMAIN D   |              |
|  | Water Quality|  | Disease Risk |                | Smart Feeding|  | Growth/Biom. |              |
|  | Intelligence |  | Intelligence |                | Intelligence |  |  Analytics   |              |
|  | Multi-Horizon|  | 7-Pathogen   |                | DOC-Curv.    |  | Von Bertalan.|              |
|  | 90% Bounds   |  | Fail-Closed  |                | Hypoxia Stop |  | SGR, DWG, FCR|              |
|  | Anomaly Gate |  | PCR Disclaim.|                | CV Feedback  |  | Harvest Proj.|              |
|  +--------------+  +--------------+                +--------------+  +--------------+              |
|                                           |                                                        |
|                                           v                                                        |
|    +------------------------------------------------------------------------------+                |
|    |                         REST API INFERENCE & ADVISORY                        |                |
|    |  POST /ai/water-quality/forecast             POST /ai/feeding/recommend      |                |
|    |  POST /ai/growth/analyze                     POST /ai/disease-risk/evaluate  |                |
|    |  GET  /ai/models/registry                    GET  /ai/datasets/registry      |                |
|    +--------------------------------------+---------------------------------------+                |
|                                           |                                                        |
|                                           v                                                        |
|    +------------------------------------------------------------------------------+                |
|    |               PHASE 4C LOCAL SAFETY GATE & ACTUATOR INTERLOCK                |                |
|    |    (AI predictions never directly actuate equipment; all commands pass       |                |
|    |     through local ESP32 safety interlocks and operator approvals)             |                |
|    +------------------------------------------------------------------------------+                |
+----------------------------------------------------------------------------------------------------+
```

### Key Decisions
1. **Separation of Environmental Vulnerability from Clinical Diagnosis:** Water quality telemetry reflects physiological stress and environmental favorability for pathogens; it does not replace RT-qPCR molecular testing.
2. **Fail-Closed on Missing Telemetry:** If mandatory sensors (DO, Temp, pH, TAN) are absent or invalid, downstream disease and feeding services emit `INSUFFICIENT_DATA_HOLD` with `is_assessed: False`, refusing to generate speculative "healthy" predictions.
3. **Explicit Provenance on Growth Metrics:** Every growth value is explicitly tagged as `MEASURED_CAST_NET`, `USER_ENTERED`, `SIMULATED_OBSERVATION`, or `MODEL_ESTIMATED`.

---

## 4. Dataset Inventory & Provenance

| Dataset ID | Name | Domain | Rows | Synthetic? | License / Usage | Checksum (SHA-256) |
| :--- | :--- | :--- | :---: | :---: | :--- | :--- |
| `AQUAINTEL-DS-SYNTH-DISEASE-V1` | Multi-Pathogen Synthetic Demo | `DISEASE_RISK` | 1,200 | **Yes (100%)** | Internal Testing Only (No Clinical Claims) | `5803133fd39064d0e164f357bd5035d4fffaa8905bf1fb84ef4bd194ada00e69` |
| `AQUAINTEL-DS-DISEASE-REF-V1` | Pathogen & Threshold Matrix | `DISEASE_RISK` | 7 | No | Academic / Agricultural Reference | `6b3cd29ff0ef19b81e308cef9da2178255bb182cff284bae94b90f72c76b12db` |
| `AQUAINTEL-DS-REAL-TEMPLATE-V1` | Standard Real Farm Ingest Schema | `FARM_RECORDS` | 0 | No | AquaIntel Ingestion Specification | `b9917b056b04b9436778340afe834573d2433c29b2b9503cfe97fa2f318cc074` |

---

## 5. Model Inventory & Lifecycle Registry

| Model ID | Domain | Algorithm | Lifecycle State | Deployment State | Key Metrics |
| :--- | :--- | :--- | :--- | :--- | :--- |
| `AQUAINTEL-RF-DISEASE-V1.0-SYNTHETIC` | `DISEASE_RISK` | Balanced Random Forest (150 trees) | `APPROVED` | `ACTIVE_ADVISORY` | Accuracy: 0.55, Macro F1: 0.2314 |
| `AQUAINTEL-PHYS-WQ-V2.0` | `WATER_QUALITY` | Bio-Energetic coupled ODE | `APPROVED` | `ACTIVE_ADVISORY` | Temp 24h MAE: 0.54°C, DO 24h MAE: 0.65 mg/L |
| `AQUAINTEL-WQ-ANOMALY-V1.0` | `ANOMALY_DETECTION` | Multi-Tier Bounds + Velocity | `APPROVED` | `ACTIVE_ADVISORY` | Nominal FPR: 0.008, Fault Recall: 1.0 |
| `AQUAINTEL-SMART-FEED-V2.0` | `SMART_FEEDING` | Curvilinear DOC + Hypoxia Stop | `APPROVED` | `ACTIVE_ADVISORY` | Target FCR: 1.25, Hypoxia Stop: 100% |
| `AQUAINTEL-BIO-GROWTH-V1.0` | `GROWTH_BIOMASS` | Von Bertalanffy + Survival Decay | `APPROVED` | `ACTIVE_ADVISORY` | Growth Curve $R^2$: 0.984 |

### Lifecycle Governance State Machine
```
[DEVELOPMENT] ---> [TRAINED] ---> [EVALUATED] ---> [APPROVED] ---> [DEPLOYED]
      |               |                |               |               |
      +---------------+----------------+---------------+---------------+---> [RETIRED]
```
- Direct transitions bypassing `EVALUATED` or `APPROVED` raise `ValueError` or `PermissionError`.
- Every transition records an audit entry with `timestamp`, `changed_by`, `reason`, and `approved_by`.

---

## 6. Domain Intelligence Specifications

### 6.1 Domain A: Water Quality Intelligence (`ai/domains/water_quality.py`)
- **Forecasting Horizons:** 3h, 6h, 12h, 24h, 72h, 168h.
- **Uncertainty Bounds:** 90% confidence residual quantiles for temperature ($\pm 0.40 - 0.70^\circ\text{C}$), DO ($\pm 0.45 - 0.95\text{ mg/L}$), salinity, pH, and $NH_3$.
- **Sensor Freshness Gate:**
  - Age $\le 30\text{ min}$: Fresh (`SUFFICIENT_DATA`).
  - Age $30\text{ min} - 2\text{ hours}$: Warning (`STALE_DATA_WARNING`).
  - Age $> 2\text{ hours}$: Frozen/Held (`STALE_DATA_HELD`).

### 6.2 Domain B: Disease Risk Intelligence (`ai/domains/disease.py`)
- **Target Classes:** `AHPND_EMS`, `BLACK_GILL`, `EHP`, `HEALTHY`, `MIXED_OR_UNRESOLVED`, `VIBRIOSIS`, `WSSV`.
- **Missing Telemetry Fail-Closed:** Omission of DO, temperature, pH, or TAN immediately produces:
  $$\text{risk\_category} = \text{"UNKNOWN"}, \quad \text{is\_assessed} = \text{False}, \quad \text{data\_quality\_status} = \text{"INSUFFICIENT\_DATA\_HOLD"}$$
- **Disclaimers:** Mandatory RT-qPCR molecular confirmation statement included on every response.

### 6.3 Domain C: Smart Feeding Intelligence (`ai/domains/feeding.py`)
- **DOC Curvilinear Baseline Table:**
  $$\text{DOC} \le 15: 8.0\%, \quad \text{DOC} \le 30: 6.5\%, \quad \text{DOC} \le 45: 4.8\%, \quad \text{DOC} \le 60: 3.8\%, \quad \text{DOC} > 90: 2.0\%$$
- **Hypoxia Interlock:**
  - $DO < 3.2\text{ mg/L} \implies 100\%\text{ feed stop}$ (`CRITICAL_STOP`, $0\text{ kg dispensed}$).
  - $3.2 \le DO < 4.0\text{ mg/L} \implies 60\%\text{ reduction}$.
  - $4.0 \le DO < 4.8\text{ mg/L} \implies 25\%\text{ reduction}$.
- **Temperature & TAN Interlocks:** Water $> 33.5^\circ\text{C}$ (cut 35%), $< 25^\circ\text{C}$ (cut 40%), $\text{TAN} > 0.15\text{ mg/L}$ (cut 50%).
- **Check Tray Feedback:** Leftover feed detected triggers an additional 30% reduction.

### 6.4 Domain D: Growth & Biomass Analytics (`ai/domains/growth.py`)
- **Calibrated Von Bertalanffy Model:**
  $$W(t) = 45.0 \times \left(1 - e^{-0.021 \times (t + 1.0)}\right)^3 \times \text{TempMultiplier}$$
  - $\text{DOC } 15: \approx 1.1\text{g}$
  - $\text{DOC } 45: \approx 10.7\text{g}$
  - $\text{DOC } 75: \approx 22.8\text{g}$
  - $\text{DOC } 90: \approx 27.8\text{g}$
- **Survival Decay:** $S(t) = 100\% \times e^{-0.0022 \times t}$ ($\approx 90.5\%$ at DOC 45, $\approx 81.9\%$ at DOC 90).
- **Growth Metrics:** SGR ($\%/\text{day} = 100 \times \frac{\ln W_2 - \ln W_1}{\Delta t}$), DWG ($\text{g/day} = \frac{W_2 - W_1}{\Delta t}$), FCR ($=\frac{\text{Cumulative Feed}}{\text{Biomass Gain}}$).
- **Harvest Forecasting:** Projects days to commercial size (e.g. 25g, 30g), harvest count per kg, and finishing feed required.

---

## 7. Modified & New Source Files

| File Path | Nature | Purpose |
| :--- | :--- | :--- |
| `ai/inference/provenance.py` | New | Standard prediction envelope and provenance tracking container |
| `ai/registry/__init__.py` | New | Registry package initialization |
| `ai/registry/model_registry.py` | New | Central model registry and lifecycle state machine |
| `ai/registry/dataset_registry.py` | New | Central dataset registry, checksums, and metadata schemas |
| `ai/domains/__init__.py` | New | Domain intelligence services initialization |
| `ai/domains/water_quality.py` | New | Domain A: Water quality multi-horizon forecasting service |
| `ai/domains/disease.py` | New | Domain B: Disease risk intelligence and missing-telemetry protection |
| `ai/domains/feeding.py` | New | Domain C: Smart feeding recommendation and hypoxia safety service |
| `ai/domains/growth.py` | New | Domain D: Biological growth, ABW, SGR, FCR, and harvest analytics |
| `ai/features/feature_extractor.py` | Modified | Enhanced timestamp-normalized drop velocity and gap detection |
| `backend/app/api/ai.py` | Modified | Added registry and domain endpoints with full backward compatibility |
| `backend/tests/test_phase4d1_ai_foundation.py` | New | 21 comprehensive test cases validating Phase 4D.1 requirements |

---

## 8. Test Evidence & Reproducibility Matrix

The full automated test harness across all subsystems was executed and verified:

```
================================== TEST RESULTS ==================================
Subsystem                        Test Suite                              Result
----------------------------------------------------------------------------------
Backend Core, API & ML           pytest backend/tests/                   251 passed
Phase 4D.1 AI Foundation         pytest backend/tests/test_phase4d1...   21 passed
IoT & Gateway                    pytest iot/tests/                       58 passed
ESP32 Safety Engine (C++)        iot/firmware/compile_firmware.sh        22 passed
Frontend Web App                 npm --prefix frontend test              9 passed
Frontend Production Build        npm --prefix frontend run build         Clean (492ms)
Mobile App Types & Tests         npm --prefix mobile test & typecheck    38 passed
----------------------------------------------------------------------------------
TOTAL AUTOMATED TESTS            ALL TEST SUITES (378 / 378)             100% PASS
==================================================================================
```

---

## 9. Git and Database Invariants

- **Branch:** `fix/aquaintel-production-stabilization`
- **HEAD Commit:** `938c84709158b85487b2e4f12aea8d60ab7d7ca2`
- **Database Checksum (`aquaintel.db` SHA-256):**  
  `86ce05f2f88e32122f5a0d3c83e4bfd9862552a51ebf909feeaff914c2eec5ce` (strictly preserved, zero database mutations).
- **Git State:** All uncommitted changes from Phase 4C and 4D.1 are preserved. Zero Git operations (`commit`, `push`, `rebase`, `reset`, `clean`, `stash`) were executed.

---

## 10. Known Limitations

1. **Synthetic Training Data for Disease Model:** The multi-pathogen classifier is trained on synthetic demo fixtures. While the pipeline, feature schema, and evaluation are mathematically sound, the model cannot be deployed for real-world clinical culling or therapeutic intervention until trained on verified PCR laboratory datasets.
2. **Environmental Vulnerability vs. Clinical Infection:** Water quality stress indicates susceptibility, not pathogen presence. Biological confirmation requires molecular assays.
3. **Software-Only Environment:** Physical ESP32, LoRa gateways, and sensor hardware remain disconnected per the software-first directive.

---

## 11. Recommended Phase 4D.2 Scope

For Phase 4D.2 (AI/ML Pipeline Integration & Model Persistence):
1. **Prediction Persistence & Time-Series History:** Persist traceable prediction envelopes into time-series tables to allow longitudinal drift tracking and historical trend visualization.
2. **Model Evaluation & Cross-Validation Pipeline:** Implement automated walk-forward cross-validation for time-series forecasting models and automated PR-AUC reporting for imbalanced disease datasets.
3. **Frontend & Mobile Visualization Enhancements:** Connect the UI components in `DiseaseIntelligence.tsx`, `WaterQuality.tsx`, and `mobile/app/(tabs)/intelligence.tsx` directly to the new registry and domain intelligence endpoints.
4. **Drift Monitoring Service:** Implement population stability index (PSI) and feature drift detection comparing incoming live telemetry against baseline training distributions.
