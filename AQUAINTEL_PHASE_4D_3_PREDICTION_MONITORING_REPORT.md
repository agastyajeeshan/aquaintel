# AQUAINTEL — PHASE 4D.3: PREDICTION PERSISTENCE, MODEL MONITORING & DRIFT DETECTION REPORT

**Project:** AquaIntel — Intelligent Prawn Aquaculture Management Platform  
**Target Species:** *Litopenaeus vannamei* (Pacific Whiteleg shrimp)  
**Branch:** `fix/aquaintel-production-stabilization`  
**Git HEAD:** `938c84709158b85487b2e4f12aea8d60ab7d7ca2`  
**Production Database SHA-256:** `86ce05f2f88e32122f5a0d3c83e4bfd9862552a51ebf909feeaff914c2eec5ce` (Verified bitwise invariant)  
**Development Strategy:** Software-Only Stabilization (Zero Physical Hardware Required)  
**Date:** November 29, 2026  

---

## 1. INITIAL AUDIT

Before implementing Phase 4D.3, a full repository audit was conducted across the AI/ML pipeline, backend models and endpoints, database schemas, frontend pages, mobile screens, and test suites.

### Existing Capabilities Identified
- **AI Domain Intelligence Foundation (`ai/domains/`):** Domain services (`water_quality.py`, `disease.py`, `feeding.py`, `growth.py`) generate structured predictions wrapped in `PredictionEnvelope` objects with metadata fields (`prediction_id`, `domain`, `model_id`, `model_version`, `training_dataset_version`, `confidence_or_uncertainty`, `is_simulated`, `safety_interlock_status`).
- **Model & Dataset Registries (`ai/registry/`):** Central `ModelRegistry` and `DatasetRegistry` enforcing lifecycle states (`DEVELOPMENT`, `TRAINED`, `EVALUATED`, `APPROVED`, `DEPLOYED`, `RETIRED`) and blocking synthetic demo models from automated production deployment via `can_deploy_production()`.
- **Authoritative Safety Gates (`backend/app/core/actuator_safety.py` & IoT Firmware):** Hard fail-closed checks enforcing the 4.5 mg/L DO auto-feeder lockout, 3.8 mg/L emergency aeration, and sensor freshness validation.
- **Test Database Isolation (`backend/tests/conftest.py`):** Dynamic session proxy directing all pytest executions to isolated SQLite instances in temporary directories, preventing any writes to `aquaintel.db`.

### Missing Capabilities Prior to Phase 4D.3
- **Unified Prediction Persistence:** The existing database had specialized legacy tables (`disease_predictions`, `pond_forecast_records`), but lacked a unified schema to persist predictions across all four intelligence domains with complete input data references, forecast horizons, and multi-tenant tenancy tracking.
- **Empirical Observation Matching:** No automated engine existed to link forecast target timestamps to subsequent ground-truth sensor telemetry or laboratory sampling observations, leaving predictions unevaluated over time.
- **Performance Evaluation Engine:** Metrics such as MAE, RMSE, Mean Bias, Error Percentiles, and Confusion Matrices were not computed across forecast horizons (3h, 6h, 12h, 24h, 72h, 168h) against persistence baselines.
- **Statistical Drift Detection:** No quantitative screening existed for covariate shift in sensor features or prediction distribution drift using Population Stability Index (PSI) or two-sample Kolmogorov-Smirnov (KS) tests.
- **MLOps Dashboard Integration:** The web frontend and mobile applications lacked unified views displaying model accuracy degradation by horizon, active drift alerts, and governance disclaimers.

---

## 2. ARCHITECTURE DECISIONS

1. **Separation of Concerns between Modeling and Monitoring:**
   - Intelligence domains (`ai/domains/`) remain pure computational services.
   - Persistence and monitoring logic resides in `ai/monitoring/`:
     - `PredictionStore`: Responsible for storing and querying prediction envelopes.
     - `ObservationMatcher`: Reusable engine for ground-truth matching.
     - `PerformanceEvaluator`: Calculates regression metrics, persistence baselines, and classification matrices.
     - `DriftDetector`: Computes PSI, KS statistics, moment shifts, and logs advisory alerts.
     - `ConformalEvaluator`: Evaluates uncertainty interval coverage and provides conformal calibration utilities.
2. **Strict Advisory Monitoring & Actuator Isolation:**
   - Monitoring services and drift detection can **never** issue actuator commands or authorize motor energization.
   - Actuator control is exclusively mediated by the authoritative software safety gates (`ActuatorSafetyGate`) and firmware (`safety_engine.cpp`).
   - Drift alerts are categorized as `INFORMATIONAL`, `WARNING`, or `CRITICAL`, but remain strictly advisory; no automatic model retraining, deployment, or retirement is permitted.
3. **Temporal Leakage & Simulation Isolation:**
   - Matching rules require observation timestamps to be strictly within $[t_{\text{target}} - \Delta t, t_{\text{target}} + \Delta t]$ and $\ge t_{\text{prediction}}$.
   - Observations recorded prior to forecast issuance cannot be matched.
   - Simulated telemetry is rejected when evaluating real predictions (`is_simulated == False`). Real models are evaluated exclusively against real sensor readings.
4. **Relational Schema Design & Additive Migrations:**
   - Created three relational tables: `prediction_records`, `prediction_observation_matches`, and `model_drift_logs`.
   - Structured columns for common attributes (`farm_id`, `pond_id`, `domain`, `model_id`, `prediction_timestamp`, `target_timestamp`, `forecast_horizon_hours`, `error_absolute`, `alert_level`).
   - JSON reserved for variable domain payloads.
   - Full migration compatibility via `Base.metadata.create_all()` and SQLite additive migrations in `ensure_schema_migrations()`.

---

## 3. FILES CREATED AND MODIFIED

### Created Files
| Path | Purpose |
| :--- | :--- |
| `ai/monitoring/__init__.py` | Package exports for prediction persistence, matching, evaluation, and drift detection. |
| `ai/monitoring/prediction_store.py` | Multi-domain prediction persistence service with complete provenance and tenancy isolation. |
| `ai/monitoring/observation_matcher.py` | Ground-truth observation matching engine with unit validation and temporal leakage guards. |
| `ai/monitoring/performance_evaluator.py` | Regression metrics (MAE, RMSE, Bias), horizon analysis, and persistence baseline comparison. |
| `ai/monitoring/drift_detector.py` | Statistical drift detector implementing PSI, two-sample KS tests, moment shifts, and alerts. |
| `ai/monitoring/conformal.py` | Conformal prediction interval coverage evaluator and residual calibration utilities. |
| `backend/tests/test_phase4d3_monitoring.py` | Comprehensive isolated test suite (20 tests) verifying all Phase 4D.3 capabilities. |

### Modified Files
| Path | Modifications Made |
| :--- | :--- |
| `backend/app/models/models.py` | Added SQLAlchemy ORM models: `PredictionRecord`, `PredictionObservationMatch`, `ModelDriftLog`. |
| `backend/app/models/__init__.py` | Exported new ORM models. |
| `backend/app/database.py` | Added additive index migrations for `prediction_records`, `prediction_observation_matches`, and `model_drift_logs`. |
| `ai/registry/model_registry.py` | Enhanced `ModelMetadata` with monitoring status, performance tracking, drift alerts, and `update_monitoring()`. |
| `backend/app/api/ai.py` | Integrated prediction persistence into existing endpoints; added 7 new MLOps monitoring endpoints. |
| `frontend/src/services/api.ts` | Added API client methods for predictions, performance, drift, alerts, and observation matching. |
| `frontend/src/pages/Analytics.tsx` | Added tabbed view with "AI Prediction Lifecycle & Model Monitoring" dashboard and horizon error curves. |
| `mobile/app/(tabs)/intelligence.tsx` | Added AI Model Monitoring & Governance Card with strict advisory notices and real/simulated isolation badges. |

---

## 4. DATABASE SCHEMA

### 4.1 `prediction_records`
```sql
CREATE TABLE prediction_records (
    id INTEGER PRIMARY KEY AUTOINCREMENT,
    prediction_id VARCHAR(64) UNIQUE NOT NULL,
    farm_id INTEGER NOT NULL REFERENCES farms(id) DEFAULT 1,
    pond_id INTEGER REFERENCES ponds(id),
    domain VARCHAR(40) NOT NULL,            -- WATER_QUALITY, DISEASE_RISK, SMART_FEEDING, GROWTH_BIOMASS
    prediction_type VARCHAR(64) NOT NULL,   -- MULTI_HORIZON_WQ, DISEASE_RISK_ASSESSMENT, etc.
    model_id VARCHAR(64) NOT NULL,
    model_version VARCHAR(32) NOT NULL,
    training_dataset_version VARCHAR(64),
    feature_schema_version VARCHAR(32),
    prediction_timestamp DATETIME NOT NULL,
    target_timestamp DATETIME,
    forecast_horizon_hours INTEGER,         -- 3, 6, 12, 24, 72, 168
    predicted_value JSON NOT NULL,
    unit VARCHAR(32),
    confidence_or_uncertainty JSON,
    uncertainty_type VARCHAR(64),
    data_quality_status VARCHAR(40) NOT NULL DEFAULT 'SUFFICIENT_DATA',
    data_provenance VARCHAR(40),
    is_simulated BOOLEAN NOT NULL DEFAULT 0,
    safety_interlock_status VARCHAR(64) NOT NULL DEFAULT 'ADVISORY_ONLY_NOT_ACTUATED',
    input_data_refs JSON,
    input_observation_window JSON,
    metadata_payload JSON,
    created_at DATETIME NOT NULL DEFAULT CURRENT_TIMESTAMP
);

CREATE INDEX ix_prediction_records_farm_pond ON prediction_records (farm_id, pond_id);
CREATE INDEX ix_prediction_records_domain_horizon ON prediction_records (domain, forecast_horizon_hours);
CREATE INDEX ix_prediction_records_prediction_timestamp ON prediction_records (prediction_timestamp);
CREATE INDEX ix_prediction_records_target_timestamp ON prediction_records (target_timestamp);
```

### 4.2 `prediction_observation_matches`
```sql
CREATE TABLE prediction_observation_matches (
    id INTEGER PRIMARY KEY AUTOINCREMENT,
    prediction_id VARCHAR(64) NOT NULL REFERENCES prediction_records(prediction_id),
    farm_id INTEGER NOT NULL REFERENCES farms(id) DEFAULT 1,
    pond_id INTEGER REFERENCES ponds(id),
    domain VARCHAR(40) NOT NULL,
    variable_name VARCHAR(40) NOT NULL,      -- do, temperature, ph, salinity, tan, abw_g, disease_risk
    predicted_numeric FLOAT,
    predicted_value_json JSON,
    observed_numeric FLOAT,
    observed_value_json JSON,
    unit VARCHAR(32) NOT NULL,
    target_timestamp DATETIME NOT NULL,
    observed_timestamp DATETIME NOT NULL,
    time_difference_seconds FLOAT NOT NULL,
    error_absolute FLOAT,
    error_signed FLOAT,
    error_squared FLOAT,
    match_status VARCHAR(40) NOT NULL DEFAULT 'MATCHED', -- EXACT_MATCH, WINDOW_MATCH, UNIT_MISMATCH, REJECTED
    is_simulated BOOLEAN NOT NULL DEFAULT 0,
    observation_ref VARCHAR(128),            -- sensor_readings:1234
    created_at DATETIME NOT NULL DEFAULT CURRENT_TIMESTAMP
);

CREATE INDEX ix_pred_obs_matches_var_time ON prediction_observation_matches (variable_name, target_timestamp);
CREATE INDEX ix_pred_obs_matches_prediction_id ON prediction_observation_matches (prediction_id);
```

### 4.3 `model_drift_logs`
```sql
CREATE TABLE model_drift_logs (
    id INTEGER PRIMARY KEY AUTOINCREMENT,
    farm_id INTEGER REFERENCES farms(id) DEFAULT 1,
    pond_id INTEGER REFERENCES ponds(id),
    model_id VARCHAR(64) NOT NULL,
    domain VARCHAR(40) NOT NULL,
    metric_name VARCHAR(64) NOT NULL,        -- PSI, KS_STATISTIC, MEAN_SHIFT, VARIANCE_SHIFT, PREDICTION_PSI
    feature_name VARCHAR(64),
    drift_score FLOAT NOT NULL,
    p_value FLOAT,
    alert_level VARCHAR(20) NOT NULL DEFAULT 'INFORMATIONAL', -- INFORMATIONAL, WARNING, CRITICAL
    reference_dataset_version VARCHAR(64),
    monitoring_window_start DATETIME,
    monitoring_window_end DATETIME,
    sample_size_ref INTEGER,
    sample_size_curr INTEGER,
    details JSON,
    is_simulated BOOLEAN NOT NULL DEFAULT 0,
    evaluated_at DATETIME NOT NULL DEFAULT CURRENT_TIMESTAMP
);

CREATE INDEX ix_model_drift_logs_model_metric ON model_drift_logs (model_id, metric_name);
CREATE INDEX ix_model_drift_logs_evaluated_at ON model_drift_logs (evaluated_at);
```

---

## 5. MIGRATION AND ROLLBACK RESULTS

- **Migration Safety:** All migrations are non-destructive and additive. When tables do not exist, they are created without dropping or modifying existing tables.
- **Rollback Behavior:** In isolated test databases, dropping `prediction_observation_matches`, `model_drift_logs`, and `prediction_records` leaves legacy tables (`ponds`, `sensors`, `sensor_readings`, `feeding_logs`, `disease_predictions`) fully intact and functional.
- **Production Database Invariant:** The production SQLite database `aquaintel.db` was protected throughout the phase; all tests and validation scripts operated strictly against isolated temporary copies.

---

## 6. PREDICTION PERSISTENCE

The `PredictionStore` service provides unified persistence across all four intelligence domains:

1. **Water Quality Domain:**
   - Multi-horizon forecasts (3h, 6h, 12h, 24h, 72h, 168h) create both a parent summary record and individual horizon records.
   - Each horizon record computes its exact `target_timestamp = prediction_timestamp + timedelta(hours=h)`.
   - Captures `confidence_or_uncertainty` with explicit `UNCALIBRATED_EXPERIMENTAL_ESTIMATE` metadata.
2. **Disease Intelligence Domain:**
   - Persists categorical risk levels (`LOW`, `MEDIUM`, `HIGH`, `CRITICAL`), numerical risk scores (0–100), and individual pathogen risks.
   - Enforces the synthetic model disclaimer: "Baseline model trained strictly on synthetic demo data for pipeline verification. Clinical diagnosis requires PCR laboratory assays."
3. **Smart Feeding Domain:**
   - Persists recommended feed quantities (kg/day), meals per day, and biological adjustment factors.
   - Explicitly records `safety_interlock_status = "ADVISORY_ONLY_NOT_ACTUATED"` to prevent confusing recommendations with executed dispensing actions.
4. **Growth & Biomass Domain:**
   - Persists Average Body Weight (ABW in g), estimated biomass (kg), Specific Growth Rate (SGR), survival decay, and target harvest projections.
   - Clearly distinguishes bio-energetic model estimates from measured pond sampling.

---

## 7. OBSERVATION MATCHING

The `ObservationMatcher` evaluates past predictions against ground-truth observations while preventing data contamination:

- **Tenancy Enforcement:** Predictions are strictly matched with sensor readings from the exact same `farm_id` and `pond_id`.
- **Temporal Window Matching:** Configurable tolerance window (default $\pm 30$ minutes) around the forecast `target_timestamp`. The closest reading within the window is selected.
- **Temporal Leakage Prevention:** Observations recorded prior to the forecast issuance timestamp are rejected ($t_{\text{obs}} \ge t_{\text{pred}}$).
- **Unit Verification:** Validates measurement units against expected standards (`mg/L` for DO and ammonia, `°C` for temperature, `ppt` for salinity). Incompatible units are flagged as `UNIT_MISMATCH` with null error metrics.
- **Simulation Isolation:** If `allow_simulated` is False, simulated telemetry (`is_simulated == True`) is strictly rejected from validating real predictions.
- **Deduplication:** A unique combination of `(prediction_id, variable_name)` can only be matched once.

---

## 8. MODEL PERFORMANCE EVALUATION METHODOLOGY

The `PerformanceEvaluator` calculates empirical performance metrics with strict sample-size gating:

### 8.1 Regression Metrics
- **Mean Absolute Error (MAE):** $\text{MAE} = \frac{1}{n} \sum |y_i - \hat{y}_i|$
- **Root Mean Squared Error (RMSE):** $\text{RMSE} = \sqrt{\frac{1}{n} \sum (y_i - \hat{y}_i)^2}$
- **Mean Signed Bias:** $\text{Mean Bias} = \frac{1}{n} \sum (\hat{y}_i - y_i)$
- **Error Distribution:** Exact minimum, 10th, 25th, 50th (median), 75th, 90th percentiles, and maximum absolute errors.
- **Sample Size Gating:** Requires a minimum sample threshold (default $n \ge 5$); cohorts with fewer samples return `status: "INSUFFICIENT_SAMPLES"`.

### 8.2 Baseline Comparison (Naive Persistence)
Time-series forecasts are evaluated against the persistence baseline (assuming conditions remain identical to issuance time $t_0$):
$$\text{Skill Score} = 1.0 - \frac{\text{MAE}_{\text{model}}}{\text{MAE}_{\text{persistence}}}$$
A positive skill score confirms that the model outperforms naive persistence, while a negative score flags that persistence is superior.

### 8.3 Horizon Degradation Analysis
Evaluates prediction accuracy degradation across 3h, 6h, 12h, 24h, 72h, and 168h horizons to determine the reliable operational forecast window.

### 8.4 Classification Metrics
For discrete disease risk categories:
- Multi-class Confusion Matrix ($4 \times 4$ for LOW, MEDIUM, HIGH, CRITICAL).
- Precision, Recall, and Macro F1 score.
- Reports clinical disclaimer: "Real-world clinical validation requires PCR laboratory confirmation."

---

## 9. DATA DRIFT ALGORITHMS AND THRESHOLDS

The `DriftDetector` screens telemetry features and prediction distributions for covariate and prediction drift:

### 9.1 Population Stability Index (PSI)
Bins reference and current cohorts into quantile bins with Laplace smoothing ($\epsilon = 10^{-4}$):
$$\text{PSI} = \sum_{b=1}^{B} (P_b - Q_b) \times \ln\left(\frac{P_b + \epsilon}{Q_b + \epsilon}\right)$$
- $\text{PSI} < 0.10$: `INFORMATIONAL` (Stable / minimal shift)
- $0.10 \le \text{PSI} < 0.25$: `WARNING` (Moderate distribution shift)
- $\text{PSI} \ge 0.25$: `CRITICAL` (Significant distribution drift alert)

### 9.2 Two-Sample Kolmogorov-Smirnov (KS) Test
Compares empirical cumulative distribution functions (eCDFs) $F_{\text{ref}}(x)$ and $F_{\text{curr}}(x)$ using the supremum statistic $D$:
- $p \ge 0.05$: `INFORMATIONAL` (Distributions statistically indistinguishable)
- $p < 0.05$ and $D < 0.30$: `WARNING` (Statistically significant moderate shift)
- $p < 0.01$ and $D \ge 0.30$: `CRITICAL` (Severe empirical distribution divergence)

### 9.3 Normalized Moment Shifts
- **Z-Score Mean Shift:** $\Delta_{\mu} = \frac{|\mu_{\text{curr}} - \mu_{\text{ref}}|}{\sigma_{\text{ref}}}$ (Alerts triggered at $Z \ge 1.5$ and $Z \ge 2.5$).
- **Variance Ratio:** $\frac{\sigma_{\text{curr}}^2}{\sigma_{\text{ref}}^2}$ (Alerts triggered if ratio $> 2.0$ or $< 0.5$).

---

## 10. UNCERTAINTY CALIBRATION LIMITATIONS

- **Status Maintained:** All model uncertainty intervals remain designated as `UNCALIBRATED_EXPERIMENTAL_ESTIMATE`.
- **Empirical Coverage Verification:** The `ConformalEvaluator` computes empirical coverage:
  $$\text{Coverage} = \frac{1}{n} \sum_{i=1}^{n} \mathbb{I}[y_i \in [\hat{y}_i^{\text{lower}}, \hat{y}_i^{\text{upper}}]]$$
  along with average prediction interval width $\bar{W}$.
- **Conformal Calibration Utility:** Implemented split-conformal residual calibration to calculate the non-conformity threshold quantile $\hat{q}_{1-\alpha}$ once empirical holdout telemetry datasets are acquired.
- **Governance Constraint:** Nominal 90% claims are explicitly documented as theoretical benchmarks until verified by empirical coverage over calibrated field datasets.

---

## 11. MODEL REGISTRY INTEGRATION

Integrated monitoring metadata into `ModelRegistry`:
- **Monitoring Attributes:** Added `monitoring_status`, `latest_performance`, and `active_drift_alerts` to `ModelMetadata`.
- **Non-Destructive Update Method:** Implemented `ModelRegistry.update_monitoring()` to record performance and drift without mutating lifecycle states.
- **Deployment Gate Invariant:** Preserved `ModelRegistry.can_deploy_production()`. Synthetic models (`AQUAINTEL-RF-DISEASE-V1.0-SYNTHETIC`) and models with `INSUFFICIENT_EVIDENCE` remain strictly prohibited from autonomous production deployment.

---

## 12. BACKEND API CHANGES

Added and updated routes under prefix `/api/v1/ai` (and `/api/ai`):

| Method | Endpoint | Description |
| :--- | :--- | :--- |
| `POST` | `/api/v1/ai/water-quality/forecast` | Added `persist: true` option; automatically stores forecast envelope and sub-horizons. |
| `POST` | `/api/v1/ai/feeding/recommend` | Added `persist: true` option; stores smart feeding recommendation envelope. |
| `POST` | `/api/v1/ai/growth/analyze` | Added `persist: true` option; stores biological growth analysis envelope. |
| `POST` | `/api/v1/ai/disease-risk/evaluate` | Added `persist: true` option; stores disease vulnerability prediction envelope. |
| `GET` | `/api/v1/ai/predictions` | Retrieves paginated historical predictions with domain, horizon, and simulated filters. |
| `GET` | `/api/v1/ai/predictions/{id}` | Retrieves single prediction with matched observations and full provenance audit trail. |
| `POST` | `/api/v1/ai/monitoring/match-observations` | Triggers observation matching engine for water quality and growth predictions. |
| `GET` | `/api/v1/ai/monitoring/performance` | Returns regression metrics (MAE, RMSE, bias), horizon analysis, and persistence baselines. |
| `GET` | `/api/v1/ai/monitoring/drift` | Screens incoming telemetry and model outputs for PSI and KS distribution drift. |
| `GET` | `/api/v1/ai/monitoring/alerts` | Retrieves active advisory drift and model degradation alerts (`WARNING`, `CRITICAL`). |
| `GET` | `/api/v1/ai/monitoring/summary` | Returns comprehensive MLOps overview for web and mobile dashboards. |

---

## 13. FRONTEND AND MOBILE CHANGES

### Web Frontend (`frontend/src/pages/Analytics.tsx` & `api.ts`)
- Added two top-level view modes: **Farm Analytics** and **AI Monitoring & Drift**.
- **AI Monitoring Dashboard Features:**
  - Metric summary cards: Total Persisted Predictions (Real vs Simulated), Matched Ground-Truth observations, Active Drift Alerts.
  - Interactive "Match Observations" button to trigger ground-truth matching.
  - Horizon Error Degradation Card displaying MAE, RMSE, sample counts ($n$), and Skill Score across 3h, 6h, 12h, 24h, 72h, and 168h horizons with variable selector (DO, Temp, pH, Salinity).
  - Data & Feature Drift Monitoring Card displaying PSI scores, KS statistics, $p$-values, and alert severity badges.
  - Model Registry Governance Card displaying deployment states, algorithm descriptors, and synthetic demo indicators.
  - Audit table displaying the latest 10 traceable predictions with full provenance and safety status.
  - Prominent safety disclaimer banner.

### Mobile Application (`mobile/app/(tabs)/intelligence.tsx`)
- Added **AI Model Governance & Monitoring Card** below forecast charts.
- Displays:
  - Active Advisory Governance Notice.
  - Disclaimer regarding authoritative Phase 4C safety gates (4.5 mg/L DO feeding lockout).
  - Metadata badges: `Uncertainty: UNCALIBRATED`, `Drift: STABLE (PSI < 0.10)`, and `Real vs Sim: ISOLATED`.

---

## 14. SECURITY AND SAFETY VERIFICATION

1. **Phase 4C Actuator Safety Gate Invariance:**
   - Predictions and drift monitoring remain strictly advisory.
   - All physical actuator motor energization paths require validation through `ActuatorSafetyGate` in the backend and `safety_engine.cpp` in firmware.
   - The authoritative 4.5 mg/L DO feeding lockout and 3.8 mg/L emergency aeration threshold cannot be bypassed.
2. **Fail-Closed Stale Telemetry Protection:**
   - Missing, stale (> 2h), or simulated sensor readings fail closed and cannot authorize physical feeding or aeration stop commands.
3. **Multi-Tenant Tenancy Isolation:**
   - Every prediction, observation match, and drift log is scoped to `farm_id` and `pond_id`. Cross-farm queries are prohibited.

---

## 15. TEST COMMANDS AND RESULTS

### 15.1 Targeted Phase 4D.3 Tests
```bash
PYTHONPATH=. ./backend/venv/bin/pytest backend/tests/test_phase4d3_monitoring.py -v
```
**Result:** `20 passed in 0.14s` (100% pass rate)

### 15.2 Phase 4D Test Suites
```bash
PYTHONPATH=. ./backend/venv/bin/pytest backend/tests/test_phase4d3_monitoring.py \
  backend/tests/test_phase4d2_1_reconciliation.py \
  backend/tests/test_phase4d2_scientific_validation.py \
  backend/tests/test_phase4d1_ai_foundation.py
```
**Result:** `63 passed in 0.92s` (100% pass rate)

### 15.3 Full Backend Regression Suite
```bash
PYTHONPATH=. ./backend/venv/bin/pytest backend/tests/
```
**Result:** `293 passed in 6.64s` (100% pass rate)

### 15.4 IoT & Firmware Regression Suites
```bash
PYTHONPATH=. ./backend/venv/bin/pytest iot/tests && ./iot/firmware/compile_firmware.sh
```
**Result:**
- `58 passed in 0.12s` (Python IoT tests)
- `22 passed in 0.05s` (C++ Firmware Safety Engine tests)
- Firmware host syntax and linking: `[+] SUCCESS: esp32_pond_master.ino successfully compiled and linked!`

### 15.5 Frontend Tests and Build
```bash
npm --prefix frontend test && npm --prefix frontend run build
```
**Result:**
- `9 passed in 58.48ms`
- `tsc -b && vite build` built in 457ms (`dist/index.html` created)

### 15.6 Mobile Tests and Typecheck
```bash
npm --prefix mobile test && npm --prefix mobile run typecheck
```
**Result:**
- `8 passed, 38 total passed in 1.418s`
- `tsc --noEmit`: 0 errors

---

## 16. DATABASE INTEGRITY

```bash
shasum -a 256 aquaintel.db
```
**Result:** `86ce05f2f88e32122f5a0d3c83e4bfd9862552a51ebf909feeaff914c2eec5ce  aquaintel.db`  
The production database checksum is bit-for-bit invariant. No production tables were modified, deleted, or corrupted.

---

## 17. GIT STATUS AND HEAD

- **Current Branch:** `fix/aquaintel-production-stabilization`
- **Current HEAD:** `938c84709158b85487b2e4f12aea8d60ab7d7ca2`
- **Git Invariant:** Zero commits, zero pushes, zero merges, zero resets, zero stashes, zero cleans. All changes remain preserved in the working tree.

---

## 18. KNOWN LIMITATIONS

1. **Uncertainty Calibration Pending Field Telemetry:** While conformal prediction math and coverage evaluators are in place, actual empirical residual calibration requires continuous multi-month commercial field telemetry datasets.
2. **Clinical Disease Diagnosis Limitation:** Disease risk evaluations provide environmental vulnerability indicators based on telemetry stressors; formal disease confirmation requires PCR laboratory assays.
3. **Software-Only Environment:** All physical IoT transceivers, RS485 sensors, and motor relays remain simulated in software; physical hardware integration is deferred.

---

## 19. RECOMMENDED NEXT PHASE

**Phase 4D.4: Real Telemetry Collection, Automated Residual Calibration & Operator Workflow Optimization**
- Connect authenticated historical commercial telemetry streams to evaluate multi-month drift patterns.
- Perform empirical conformal calibration on holdout commercial datasets to establish true nominal 90% prediction intervals.
- Refine operator acknowledgment workflows for advisory drift alerts.
