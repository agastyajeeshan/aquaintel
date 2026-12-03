# AQUAINTEL — PHASE 4D.4
# AUTOMATED MODEL RETRAINING, FEEDBACK LOOPS & ACTIVE LEARNING — COMPLETION REPORT

**Project:** AquaIntel — Intelligent Prawn Aquaculture Management  
**Target Species:** *Litopenaeus vannamei* (Whiteleg shrimp)  
**Repository:** `https://github.com/agastyajeeshan/aquaintel.git`  
**Branch:** `fix/aquaintel-production-stabilization`  
**Git HEAD Commit:** `938c84709158b85487b2e4f12aea8d60ab7d7ca2`  
**Protected Production Database:** `./aquaintel.db` (`SHA-256: 86ce05f2f88e32122f5a0d3c83e4bfd9862552a51ebf909feeaff914c2eec5ce`)  
**Phase Status:** **COMPLETE (STAGES 4D.4-A THROUGH 4D.4-F VERIFIED)**  
**Final Verdict:** **VALIDATED FOR SOFTWARE-ONLY DEVELOPMENT**

---

## 1. Executive Summary

AquaIntel Phase 4D.4 transforms the platform's existing AI/ML foundation (`ModelRegistry`, `DatasetRegistry`, `TelemetryFeatureExtractor`, `PredictionStore`, `ObservationMatcher`, `PerformanceEvaluator`, `DriftDetector`, and `ConformalEvaluator`) into a governed continuous learning and active learning platform across backend, MLOps services, web frontend, and React Native mobile interfaces.

All six stages (4D.4-A through 4D.4-F) were implemented incrementally, tested in isolated temporary databases and artifact directories, and audited against AquaIntel's strict safety, security, and scientific boundaries:
- **Zero Auto-Deployment:** Automated retraining triggers and training jobs register evaluated `CANDIDATE` / `EXPERIMENTAL` artifacts only. Platform `ADMIN` human approval and compatibility verification are mandatory prior to isolated staging/test promotion; live production promotion remains locked.
- **Zero Actuator Control:** AI training, feedback verification, active learning, evaluation, and shadow inference never energize physical hardware or bypass `ActuatorSafetyGate` (3.2 mg/L feeding advisory stop, 4.5 mg/L feeding actuator gate, 3.8 mg/L hypoxia aeration lockout).
- **Honest Scientific Provenance:** Real farm, laboratory PCR, and shrimp disease image datasets (*TigerShrimpBD*, *ShrimpDiseaseImageBD*) are not yet present in the repository; the software infrastructure is ready and verified with explicitly labeled test fixtures, while field clinical/calibration validation remains explicitly pending genuine field observations.
- **Full Regression & Quality Verification:** **494 unique automated tests** + **3 build/compile/typecheck gates** (**497 / 497 total checks passed**, 0 failures). Protected `./aquaintel.db` remained bitwise invariant (`86ce05f2...c5ce`).

---

## 2. Baseline Verification

| Parameter | Expected Baseline | Observed at Start & Finish | Status |
|---|---|---|---|
| Git Branch | `fix/aquaintel-production-stabilization` | `fix/aquaintel-production-stabilization` | MATCH |
| Git HEAD | `938c84709158b85487b2e4f12aea8d60ab7d7ca2` | `938c84709158b85487b2e4f12aea8d60ab7d7ca2` | MATCH |
| Production DB | `./aquaintel.db` (4,317,184 bytes) | `./aquaintel.db` (4,317,184 bytes) | INVARIANT |
| Production DB SHA-256 | `86ce05f2...c5ce` | `86ce05f2...c5ce` | BITWISE INVARIANT |
| WAL / SHM / Journal | None present | None present | CLEAN |
| Primary Artifact (`disease_risk_pipeline.joblib`) | `9fe2f8caef0a...7ba` | `9fe2f8caef0a...7ba` | INVARIANT |
| Primary Fixture (`synthetic_demo_data_...csv`) | `5803133fd390...e69` | `5803133fd390...e69` | INVARIANT |

*(Note: Existing timestamped reports `metadata.json`, `model_card.md`, `data_quality_report.json`, `data_quality_report.md`, and `evaluation_report.json` refresh timestamps during execution of pre-existing `backend/tests/test_ai_dataset_pipeline.py`.)*

---

## 3. Architecture Audit

Existing AquaIntel components inspected and directly reused without creating duplicate systems:
- `ai/registry/model_registry.py` (`ModelRegistry`, `ModelMetadata`, `ModelLifecycleStatus`, `can_deploy_production`)
- `ai/registry/dataset_registry.py` (`DatasetRegistry`, `DatasetMetadata`)
- `ai/monitoring/prediction_store.py`, `observation_matcher.py`, `performance_evaluator.py`, `drift_detector.py`, `conformal.py`
- `ai/features/feature_extractor.py` (`TelemetryFeatureExtractor`)
- `ai/training/train_disease_classifier.py`, `ai/preprocessing/validator.py`, `pipeline.py`
- `backend/app/core/water_chemistry.py` (Emerson ammonia equilibrium), `actuator_safety.py`, `predictive_models.py` (Benson-Krause DO saturation), `security.py`, `datetime_utils.py`
- `backend/app/models/models.py` & `backend/app/database.py` (SQLite isolation guard + additive indexes)
- `frontend/src/App.tsx`, `Sidebar.tsx`, `AppContext.tsx`, `services/api.ts`
- `mobile/app/(tabs)/intelligence.tsx`, `mobile/src/services/api/client.ts`

---

## 4. Security Prerequisite Verification

1. **Demo Mode Isolation:** Verified `DEMO_VIEWER` (`farm_id=999`) is barred from commercial farm data and receives HTTP `403` on all MLOps mutations (dataset ingestion, training launch, feedback verification, active learning selection/review, governance decisions). `DatasetRegistry.list_dataset_versions` also excludes `farm_id IS NULL` commercial entries when queried by `farm_id=999`.
2. **Global Governance Separation:** Platform-level `ADMIN` authority is enforced on `POST /api/v1/ai/mlops/datasets/{version_id}/approve`, `POST /api/v1/ai/mlops/governance/models/{model_id}/decide`, `promote`, and `rollback`; `FARM_MANAGER` receives HTTP `403`.
3. **Existing AI Route Hardening:** Added `get_current_user_optional` + non-demo `ADMIN`/`FARM_MANAGER` and `DEMO_VIEWER` block on `POST /api/v1/ai/data/validate` in `backend/app/api/ai.py`.
4. **Cross-Farm Isolation:** Verified `resolve_and_verify_farm` and explicit record `farm_id` checks prevent Farm B from reading or mutating Farm A datasets, feedback, candidates, jobs, or evaluations.
5. **Credential & Path Sanitization:** All MLOps logs and exception messages pass through `sanitize_for_log(...)`.
6. **Actuator Safety Preservation:** All `ActuatorSafetyGate` constants (`MIN_FEEDING_DO_THRESHOLD = 4.5`, `EMERGENCY_DO_HYPOXIA_THRESHOLD = 3.8`) remain untouched; MLOps flows create zero `DeviceCommand` entries.

---

## 5. Architecture Decisions

1. **Extend Existing Registries:** Extended `DatasetRegistry` with immutable version tracking (`_versions`, `register_versioned_dataset`, `list_dataset_versions`) and `ModelRegistry` with `EXPERIMENTAL`, `CANDIDATE`, and `REJECTED` states alongside `DEVELOPMENT`, `TRAINED`, `EVALUATED`, `APPROVED`, `DEPLOYED`, and `RETIRED`.
2. **SQLite-Compatible Durable Job Queue:** Implemented `TrainingOrchestrator` with optimistic atomic claiming (`UPDATE ... WHERE status='QUEUED'`), retry recovery, and cancellation checkpoints inside SQLite/SQLAlchemy without introducing Redis/Celery distributed broker overhead.
3. **JSON/CSV + Sklearn Pipeline Persistence:** Stored parametric growth models as pure `json_params` and internal HPO-trained sklearn estimators as SHA-256 verified `joblib_sklearn_verified`, strictly prohibiting ingestion of external untrusted `.pkl`/`.joblib` uploads.
4. **Isolated Test Storage:** API tests route managed datasets and artifacts into OS temporary directories when `AQUAINTEL_TEST_MODE=1`.

---

## 6. Files Created

| File | Purpose |
|---|---|
| `ai/data_ops/__init__.py` | Package exports for Stage 4D.4-A data ingestion & quality |
| `ai/data_ops/ingestion.py` | `DatasetIngestionEngine` (CSV, JSON, JSONL, optional Parquet, image manifests, ZIP safety) |
| `ai/data_ops/quality.py` | `DataQualityEngine` (structural checks, scientific range validation, stress preservation) |
| `ai/learning/__init__.py` | Package exports for Stage 4D.4-B feedback, splitting & active learning |
| `ai/learning/feedback.py` | `VerifiedFeedbackService` (lifecycle, ground-truth rules, superseding revisions) |
| `ai/learning/dataset_builder.py` | `TrainingDatasetBuilder` (temporal/group/duplicate leakage prevention, train-only preprocessing) |
| `ai/learning/active_learning.py` | `ActiveLearningEngine` (entropy/margin/error/diversity/drift selection, budgets, uncalibrated tags) |
| `ai/training/triggers.py` | `RetrainingTriggerEngine` (cooldown, unchanged-dataset lock, disabled default schedule) |
| `ai/training/hpo.py` | `HyperparameterOptimizer` (bounded deterministic grid & random search on val split only) |
| `ai/training/artifact_manager.py` | `ModelArtifactManager` (atomic write, SHA-256 integrity checks, safe loading) |
| `ai/training/domain_trainers.py` | `DomainTrainerFactory` (Water Quality, Disease Risk, Feeding Schedule, Von Bertalanffy Growth) |
| `ai/training/orchestrator.py` | `TrainingOrchestrator` (idempotent jobs, atomic claiming, cancel, retries, restart recovery) |
| `ai/evaluation/__init__.py` | Package exports for Stage 4D.4-D evaluation & champion-challenger |
| `ai/evaluation/evaluator.py` | `IndependentModelEvaluator` (independent held-out evaluation + safety metrics + conformal check) |
| `ai/evaluation/champion_challenger.py` | `ChampionChallengerEvaluator` (safety-gated comparison; never auto-promotes) |
| `ai/governance/__init__.py` | Package exports for Stage 4D.4-D governance |
| `ai/governance/lifecycle_service.py` | `ModelGovernanceService` (admin approvals, isolated test promotion & rollback) |
| `ai/inference/shadow_runner.py` | `ShadowInferenceService` (default-off shadow evaluation with zero authoritative influence) |
| `backend/app/api/mlops.py` | 31 authenticated MLOps REST endpoints mounted under `/api/v1/ai/mlops` and `/api/ai/mlops` |
| `frontend/src/pages/MLOpsStudio.tsx` | 6-tab MLOps & Continuous Learning web dashboard |
| `mobile/src/services/api/mlops.api.ts` | Authenticated React Native MLOps API client |
| `mobile/app/mlops/index.tsx` | Lightweight mobile MLOps status, training jobs, AL review & governance screen |
| `backend/tests/test_phase4d4_continuous_learning.py` | 15 comprehensive multi-stage unit, integration, security & safety tests |
| `AQUAINTEL_PHASE_4D_4_CONTINUOUS_LEARNING_REPORT.md` | This completion report |

---

## 7. Files Modified

| File | Modification |
|---|---|
| `backend/app/models/models.py` | Added 10 ORM models (`DatasetVersionRecord`, `DatasetQualityReportRecord`, `VerifiedFeedbackRecord`, `ActiveLearningCandidateRecord`, `TrainingJobRecord`, `TrainingTrialRecord`, `ModelEvaluationRecord`, `ModelArtifactRecord`, `ModelApprovalRecord`, `ModelPromotionRecord`) |
| `backend/app/models/__init__.py` | Exported all 10 new Phase 4D.4 ORM models |
| `backend/app/database.py` | Added additive indexes for `training_jobs` and `verified_feedback` |
| `ai/registry/dataset_registry.py` | Added immutable version map (`_versions`), `register_versioned_dataset`, and tenant-scoped `list_dataset_versions` |
| `ai/registry/model_registry.py` | Added `EXPERIMENTAL`, `CANDIDATE`, `REJECTED` statuses and extended `can_deploy_production` |
| `backend/app/api/ai.py` | Added auth & demo guard on `POST /api/v1/ai/data/validate` |
| `backend/app/main.py` | Mounted `mlops_router` under `/api/v1` and `/api` |
| `frontend/src/context/AppContext.tsx` | Added `"mlops"` `PageId` |
| `frontend/src/services/api.ts` | Added MLOps API client methods |
| `frontend/src/components/Sidebar.tsx` | Added `"MLOps & Retraining"` sidebar item |
| `frontend/src/App.tsx` | Added lazy-loaded `<MLOpsStudio />` route |
| `mobile/src/services/api/index.ts` | Exported `mlops.api` |
| `mobile/app/(tabs)/intelligence.tsx` | Added navigation button to `/mlops` |

---

## 8. Dataset Ingestion Implementation

Implemented in `ai/data_ops/ingestion.py`:
- Parses **CSV**, **JSON**, **JSONL**, **Image Manifests** (`image_manifest`), and optional **Parquet** (returns clean informative error when `pyarrow` is absent rather than adding heavy dependencies).
- Rejects executable/pickle extensions (`.pkl`, `.pickle`, `.joblib`, `.py`, `.sh`, `.exe`, etc.), oversized payloads (`DEFAULT_MAX_FILE_BYTES = 25 MB`), ZIP archive entry explosions (`DEFAULT_MAX_ZIP_ENTRIES = 500`), decompression bombs (`DEFAULT_MAX_UNCOMPRESSED_BYTES = 100 MB`), symlinks, and path traversal (`..`, absolute paths).
- Preserves unknown metadata explicitly as `"UNKNOWN"`; computes `source_checksum` and `output_checksum` (SHA-256).
- **Planned Image Datasets (`TigerShrimpBD` & `ShrimpDiseaseImageBD`):** `inspect_image_manifest` tracks genuine vs augmented image counts separately against the 1,000 genuine images/class target, validates relative image paths, flags corrupted/duplicate images when files exist locally, and attaches an explicit cross-species warning when *Penaeus monodon* is detected so it is never conflated with validated *Litopenaeus vannamei* diagnostic evidence.

---

## 9. Data Quality Implementation

Implemented in `ai/data_ops/quality.py` (`DataQualityEngine`):
- **Structural validation:** Domain-required columns, type coercions, null rates, invalid/future timestamps, exact duplicates & duplicate `record_id`s, missing labels, unsupported disease categories, and deterministic unit conversion summaries (`cm -> m`, `ug/L -> mg/L`).
- **Scientific validation:** Uses `backend/app/core/water_chemistry.py` and physical bounds (`PHYSICAL_POSSIBLE_BOUNDS`) to reject physically impossible measurements (e.g., `DO = 95 mg/L`) while **explicitly preserving** genuine dangerous biological stress (`do <= 3.2 mg/L`, `nh3 >= 0.05 mg/L`, `temp >= 34°C`) counted in `scientific_stress_preserved_count`.
- **Clean Version Emission:** Original dataset bytes are never altered; cleaning produces a child `DatasetVersionRecord` linked via `parent_version`.

---

## 10. Dataset Versioning

Extended `ai/registry/dataset_registry.py` backed by `DatasetVersionRecord` (unique constraint `uq_dataset_id_version`) and `DatasetQualityReportRecord`:
- Records `version_id`, `parent_version`, `source_checksum`, `output_checksum`, `transformation_config`, `feature_schema_version`, `label_schema_version`, `creator_identity`, `created_at`, quality status, provenance classification, and `training_eligible`.
- Re-ingesting an existing `(dataset_id, version)` raises `DatasetIngestionError` / `ValueError`.
- Synthetic/simulated/augmented datasets are automatically marked `is_synthetic=True`, `approval_status="QUARANTINED"`, and `training_eligible=False`.

---

## 11. Real Dataset Availability

Inspection of the workspace confirms **only synthetic demonstration fixtures and template/reference CSVs exist**:
- `ai/data/disease/raw/synthetic_demo_data_NOT_FOR_VALIDATED_TRAINING.csv` (1,200 synthetic tabular rows)
- `ai/data/disease/raw/disease_reference.csv` (7 literature pathology reference profiles)
- `ai/data/disease/raw/real_farm_data_template.csv` (0 rows; header schema only)
- **Absent:** Genuine real farm pond telemetry cohorts, RT-qPCR laboratory outcome cohorts, *TigerShrimpBD*, and *ShrimpDiseaseImageBD* image collections.

All training/evaluation tests executed in Phase 4D.4 use explicitly labeled temporary test fixtures; **no real-world field accuracy or clinical efficacy claims are made**.

---

## 12. Verified Feedback Implementation

Implemented in `ai/learning/feedback.py` (`VerifiedFeedbackService` + `VerifiedFeedbackRecord`):
- Supports `SENSOR_MEASUREMENT`, `LAB_PCR_DISEASE`, `EXPERT_DISEASE_REVIEW`, `MEASURED_ABW`, `VERIFIED_BIOMASS`, `HARVEST_MEASUREMENT`, and `FEEDING_OBSERVATION`.
- Enforces lifecycle state machine `PENDING -> UNDER_REVIEW -> VERIFIED / REJECTED -> SUPERSEDED` with immutable JSON `revision_history`.
- **Scientific exclusions:** `USER_AGREEMENT` / `UI_THUMBS_UP` verification fails `training_eligible`; clinical disease truth requires `LAB_PCR_ASSAY` / `CERTIFIED_VET_PATHOLOGY` / `HISTOPATHOLOGY` / `EXPERT_CHECK_TRAY_NECROPSY`; `DISPENSED_FEED_ADHERENCE` feeding logs are barred from biological consumption training.

---

## 13. Active Learning Implementation

Implemented in `ai/learning/active_learning.py` (`ActiveLearningEngine` + `ActiveLearningCandidateRecord`):
- Computes selection scores solely from **real model outputs**: `PREDICTIVE_ENTROPY`, `LOW_CONFIDENCE`, `MARGIN_SAMPLING` (only when real class probabilities exist), `HIGH_PREDICTION_ERROR` (from `PredictionObservationMatch`), `HIGH_UNCERTAINTY`, `RARE_CLASS`, `FEATURE_DIVERSITY`, and `DRIFT_RELATED`.
- Uncalibrated probabilities/intervals are tagged `HEURISTIC_UNCALIBRATED`.
- Prevents duplicate observation queueing (`uq_al_candidate_obs`), enforces configurable `review_budget` and per-class `max_per_class` diversity caps, isolates by `farm_id`, and routes human reviews through `VerifiedFeedbackService` (never auto-assigning clinical disease labels).

---

## 14. Training Dataset Construction & 15. Leakage Prevention

Implemented in `ai/learning/dataset_builder.py` (`TrainingDatasetBuilder`):
- Supports selection by domain, farm, pond, time range, dataset version, and verified feedback records.
- **Leakage prevention checks:**
  1. `check_temporal_leakage`: Rejects `observation_timestamp < issuance_timestamp` and any feature timestamp `> issuance_timestamp`.
  2. Rejects `AI_PREDICTION` / `MODEL_OUTPUT` as `label_source`.
  3. Removes exact cross-split feature+target duplicates before splitting.
  4. Supports `CHRONOLOGICAL`, `GROUP_BY_FARM`, `GROUP_BY_POND`, `GROUP_BY_SESSION`, and `IMAGE_GROUP_BY_ORIGINAL` (guaranteeing original and augmented image derivatives remain in the exact same split).
  5. Fits `SimpleImputer(strategy="median")` and `StandardScaler()` strictly on `train_df` only and locks away `test_df` from HPO.

---

## 16. Training Orchestration & Triggers

Implemented in `ai/training/orchestrator.py` and `ai/training/triggers.py`:
- **RetrainingTriggerEngine:** Evaluates `SUFFICIENT_NEW_VERIFIED_OBS`, `NEW_APPROVED_DATASET`, `FEATURE_DRIFT`, `PREDICTION_DRIFT`, `PERFORMANCE_DEGRADATION`, `SCHEDULED_EVALUATION` (disabled by default), and `MANUAL_AUTHORIZED`. Blocks unchanged dataset checksums and active cooldown windows; never authorizes deployment.
- **TrainingOrchestrator:** Supports durable states (`CREATED`, `QUEUED`, `VALIDATING_DATA`, `PREPARING_FEATURES`, `TRAINING`, `EVALUATING`, `REGISTERING_CANDIDATE`, `COMPLETED`, `FAILED`, `CANCELLED`), `idempotency_key` deduplication, optimistic atomic `claim_job`, worker lock checks, `cancel_requested` checkpoints, bounded retries, `recover_stalled_jobs` restart recovery, dependency/Git commit fingerprinting, measurable milestone progress, and sanitized failure reporting.

---

## 17. Domain Trainer Implementation & 18. Hyperparameter Optimization

Implemented in `ai/training/domain_trainers.py` and `ai/training/hpo.py`:
- **HyperparameterOptimizer:** Deterministic bounded Grid and Random search within `MAX_ALLOWED_TRIALS=25` and `MAX_ALLOWED_RUNTIME_SEC=120`, logging `TrainingTrialRecord` entries over `val_df` only.
- **Water Quality (`train_water_quality`):** Ridge & GradientBoostingRegressor evaluated across independent horizons (`3h`, `6h`, `12h`, `24h`) vs naive persistence (`persistence_mae`, `skill_score`), keeping Benson-Krause DO and Emerson NH3 physics formulas intact.
- **Disease Risk (`train_disease_risk`):** Balanced Random Forest vs Logistic Regression baseline with precision, recall, macro/weighted F1, PR-AUC, per-class metrics, confusion matrix, and mandatory synthetic/insufficient-evidence quarantine.
- **Feeding Optimization (`train_feeding_optimization`):** Advisory ration schedule Ridge regression preserving `3.2 mg/L` cessation & `4.5 mg/L` actuator lockout; explicitly blocks training biological FCR claims from dispensed feed adherence logs.
- **Growth & Biomass (`train_growth_biomass`):** Bounded nonlinear least-squares (`scipy.optimize.least_squares`) calibration of Von Bertalanffy parameters (`W_inf`, `k`, `t0`) with growth-stage error breakdown.

---

## 19. Model Evaluation & 20. Champion-Challenger Comparison

Implemented in `ai/evaluation/evaluator.py` and `ai/evaluation/champion_challenger.py`:
- **IndependentModelEvaluator:** Computes regression (`MAE`, `RMSE`, `mean_bias`, `R²`, persistence skill), classification (`precision`, `recall`, `macro_f1`, `weighted_f1`, `PR-AUC`, `ROC-AUC`, `confusion_matrix`), and uncertainty metrics (`ConformalEvaluator`), preserving missing metrics as `None` and retaining `UNCALIBRATED_EXPERIMENTAL_ESTIMATE`.
- **ChampionChallengerEvaluator:** Compares Champion vs Challenger on identical dataset versions. Enforces safety gating: critical pathogen recall regression (`DISEASE_RISK`) or hypoxia false-safe rate regression (`WATER_QUALITY`) produces `SAFETY_REGRESSION_REJECTED` regardless of aggregate accuracy. Explicitly returns `NO_APPROVED_CHAMPION` or `INSUFFICIENT_EVIDENCE` when applicable and sets `auto_promoted=False`.

---

## 21. Artifact Management, 22. Model Governance, 23. Promotion/Rollback & 24. Shadow Inference

- **ModelArtifactManager (`ai/training/artifact_manager.py`):** Atomic write (`tmp -> os.replace`), SHA-256 verification on store and load (`ArtifactIntegrityError` on tampering), immutable `(model_id, model_version)` constraint, safe formats (`json_params`, `joblib_sklearn_verified`).
- **ModelGovernanceService (`ai/governance/lifecycle_service.py`):** Enforces platform `ADMIN` role on `decide_approval`, `promote_to_environment`, and `rollback_environment`; blocks synthetic and `< 20`-sample candidates from approval; locks out live `PRODUCTION` promotion in Phase 4D.4 (permits `TEST_ISOLATED`, `STAGING`, `SHADOW` only); verifies artifact SHA-256 and schema compatibility under `_promotion_lock` concurrency protection; rollback checks governance approval on the previous version before restoring.
- **ShadowInferenceService (`ai/inference/shadow_runner.py`):** Disabled by default (`DEFAULT_ENABLED=False`). When enabled, executes within latency caps (`MAX_LATENCY_MS=250.0`), tags persisted records `SHADOW_CANDIDATE_EVALUATION` / `SHADOW_ONLY_NO_AUTHORITATIVE_INFLUENCE`, and sets `authoritative_recommendation_modified=False` and `actuator_control_authorized=False`.

---

## 25. API Authorization Matrix (`backend/app/api/mlops.py` & `ai.py`)

| Endpoint Prefix (`/api/v1/ai/...`) | Methods | Auth Dependency | Allowed Roles | Demo Mode (`DEMO_VIEWER`) | Tenant Isolation |
|---|---|---|---|---|---|
| `/ai/data/validate` | `POST` | `get_current_user_optional` | `ADMIN`, `FARM_MANAGER` | Rejected (403) when auth'd | System dataset dir |
| `/ai/mlops/overview` | `GET` | `get_current_active_user` | Active user | Scoped to Farm 999 only | `resolve_and_verify_farm` |
| `/ai/mlops/datasets`, `/versions`, `/quality-report` | `GET` | `get_current_active_user` | Active user | Commercial reports 403 | `farm_id` ownership check |
| `/ai/mlops/datasets/ingest`, `/{vid}/validate` | `POST` | `require_roles` | `ADMIN`, `FARM_MANAGER` | Rejected (403) | `resolve_and_verify_farm` |
| `/ai/mlops/datasets/{vid}/approve` | `POST` | `require_roles` | `ADMIN` only | Rejected (403) | Platform governance |
| `/ai/mlops/feedback` | `POST` | `require_roles` | `ADMIN`, `FARM_MANAGER`, `OPERATOR` | Rejected (403) | `resolve_and_verify_farm` |
| `/ai/mlops/feedback/{fid}/review`, `/verify`, `/reject` | `POST` | `require_roles` | `ADMIN`, `FARM_MANAGER` | Rejected (403) | Farm ownership verified |
| `/ai/mlops/active-learning/select`, `/review` | `POST` | `require_roles` | `ADMIN`, `FARM_MANAGER` | Rejected (403) | Farm ownership verified |
| `/ai/mlops/training/jobs`, `/run`, `/cancel`, `/triggers/evaluate` | `POST` | `require_roles` | `ADMIN`, `FARM_MANAGER` | Rejected (403) | `farm_id` ownership verified |
| `/ai/mlops/evaluations/run`, `/compare` | `POST` | `require_roles` | `ADMIN`, `FARM_MANAGER` | Rejected (403) | `farm_id` ownership verified |
| `/ai/mlops/governance/models/{id}/request-approval` | `POST` | `require_roles` | `ADMIN`, `FARM_MANAGER` | Rejected (403) | Artifact `farm_id` verified |
| `/ai/mlops/governance/models/{id}/decide`, `/promote`, `/rollback` | `POST` | `require_roles` | `ADMIN` only | Rejected (403) | Platform governance |
| `/ai/mlops/shadow/predict` | `POST` | `require_roles` | `ADMIN`, `FARM_MANAGER` | Rejected (403) | `resolve_and_verify_farm` |

---

## 26. Frontend & 27. Mobile Implementation

- **Web (`frontend/src/pages/MLOpsStudio.tsx`):** Added 6-tab MLOps & Retraining workspace under Intelligence sidebar displaying Overview KPIs, Managed Dataset Versions, Verified Feedback & Active Learning Queue, Training Jobs & Runtime, Champion-Challenger Comparison, and Governance Approval/Promotion/Rollback History. Permission-aware (`ADMIN` / `FARM_MANAGER`), explicitly badging synthetic/experimental evidence, with zero fabricated metrics.
- **Mobile (`mobile/app/mlops/index.tsx` & `mobile/src/services/api/mlops.api.ts`):** Added lightweight status screen accessible from the Intelligence tab (`router.push('/mlops' as any)`) displaying governance notice, model versions, training job statuses, pending active learning review candidates, and dataset quality warnings. Handles HTTP `401`/`403` cleanly with zero on-device training or unauthorized admin controls.

---

## 28. Observability

`backend/app/api/mlops.py` logs structured sanitized events under `aquaintel.mlops` via `_log_mlops` using `sanitize_for_log(...)` across `dataset_ingestion`, `dataset_validation_failed`, `feedback_verified`, `active_learning_selected`, `training_job_created`, `model_governance_decision`, `model_promotion`, and `resource_limit_or_safety_violation`. Raw dataset rows and credentials are never logged.

---

## 29. Exact Test Commands & 30. Reconciled Test Results

| Verification Tier | Exact Command | Unique Automated Tests | Repeated / Subset Executions | Build / Compile / Typechecks | Failed / Skipped | Outcome |
|---|---|---|---|---|---|---|
| Full Backend Suite | `backend/venv/bin/pytest backend/tests/ -q` | **367** | — | — | 0 fail / 0 skip | **PASSED** (7.63s, 6 deprecation warnings) |
| Phase 4D.4 Targeted Subset | `backend/venv/bin/pytest backend/tests/test_phase4d4_continuous_learning.py -v` | *(included in 367 above)* | 15 | — | 0 fail | **PASSED** (0.93s) |
| Prior AI/Validation/Monitoring/Sec Subset | `backend/venv/bin/pytest backend/tests/test_phase4d1_ai_foundation.py backend/tests/test_phase4d2_scientific_validation.py backend/tests/test_phase4d3_monitoring.py backend/tests/test_phase4d3_6_security.py -q` | *(included in 367 above)* | 73 | — | 0 fail | **PASSED** (0.46s) |
| IoT Python Safety Suite | `PYTHONPATH=. backend/venv/bin/pytest iot/tests/test_esp32_firmware_safety.py -q` | **58** | — | — | 0 fail | **PASSED** (0.11s) |
| C++ Firmware Safety Engine | `iot/tests/test_safety_engine` | **22** | — | — | 0 fail | **PASSED** |
| ESP32 Host Firmware Compile | `iot/tests/test_firmware_compilation` | — | — | **1** | 0 fail | **PASSED** (host syntax/link only; no physical ESP32 board) |
| Frontend Web Unit Tests | `npm test --prefix frontend -- --watchAll=false` | **9** | — | — | 0 fail | **PASSED** |
| Frontend Vite Production Build | `npm run build --prefix frontend` | — | — | **1** | 0 fail | **PASSED** (449ms) |
| Mobile React Native Tests | `npm test --prefix mobile` | **38** | — | — | 0 fail | **PASSED** (1.42s) |
| Mobile TypeScript Check | `npm run typecheck --prefix mobile` | — | — | **1** | 0 fail | **PASSED** |
| **TOTAL UNIQUE VERIFICATION GATES** | — | **494 Unique** | *(88 subset re-runs excluded from total)* | **3 Checks** | **0 Failed** | **497 / 497 PASSED (100%)** |

---

## 31. Scientific Limitations & 32. Security Limitations

- **Scientific Limitations:**
  - Trained disease risk models in the repository currently rely on synthetic 1,200-row fixtures (`NOT_VALIDATED_FOR_REAL_WORLD_DISEASE_PREDICTION`).
  - Water quality uncertainty intervals remain `UNCALIBRATED_EXPERIMENTAL_ESTIMATE` pending longitudinal paired field sensor residuals.
  - Biological feeding efficiency (FCR) cannot be claimed from `FeedingLog.amount_kg` (dispensed feed adherence only) without measured consumption / check-tray biomass trials.
  - Cross-species *Penaeus monodon* image data (*TigerShrimpBD*) cannot establish clinical efficacy on *Litopenaeus vannamei* without external cross-species validation.
- **Security Limitations:**
  - Development `conftest.py` runs pytest with `DEMO_MODE=True` for legacy route regression testing; production deployments enforce `ENVIRONMENT=production` interlocking `DEMO_MODE=False` (`RuntimeError` on violation).
  - Pre-existing legacy prototype endpoints noted in Phase 4D.3.5 outside Phase 4D.4 scope were left backwards-compatible in demo mode while hardened in production mode.

---

## 33. Database Integrity & 34. Git Integrity

- `./aquaintel.db` SHA-256 verified before and after all work: `86ce05f2f88e32122f5a0d3c83e4bfd9862552a51ebf909feeaff914c2eec5ce` (**Bitwise Invariant**). No WAL, SHM, or journal sidecars.
- All schema migrations verified reversibly on isolated SQLite test DB (`test_isolated_reversible_schema_migration`).
- Branch remains `fix/aquaintel-production-stabilization` at HEAD `938c84709158b85487b2e4f12aea8d60ab7d7ca2`; zero commits, pushes, merges, resets, cleans, or stashes performed.

---

## 35. Remaining Dataset & 36. Deferred Hardware Requirements

- **Remaining Dataset Requirements:** Real multi-cycle *Litopenaeus vannamei* farm water-quality telemetry matched across horizons; RT-qPCR laboratory confirmed pathology records; measured biological feed consumption & harvest ABW/survival trials; ~1,000 genuine field images per pathogen class (*ShrimpDiseaseImageBD* / field collections).
- **Deferred Hardware Requirements:** Physical ESP32-S3 nodes, RS485 dissolved oxygen / pH / ammonia probes, SX1262 IN865 LoRa gateway provisioning, physical contactor relays, solar auto-feeders, and paddlewheel aerators remain strictly deferred.

---

## 37. Capability Matrix & Final Readiness Assessment

| Capability | Classification | Source Evidence | Verification Evidence |
|---|---|---|---|
| **Water Quality Forecasting** | `IMPLEMENTED BUT FIELD VALIDATION PENDING` | `ai/domains/water_quality.py`, `ai/training/domain_trainers.py`, `ai/evaluation/evaluator.py` | `test_durable_training_all_four_domains_hpo_triggers_and_artifacts`, `test_artifact_integrity_governance_promotion_rollback_and_shadow` |
| **Disease Risk Prediction (Tabular)** | `BLOCKED BY MISSING REAL DATA` *(Pipeline & governance implemented; real clinical PCR data absent)* | `ai/domains/disease.py`, `ai/training/domain_trainers.py`, `ai/learning/feedback.py` | `test_synthetic_dataset_quarantine`, `test_champion_challenger_safety_regression_rejection` |
| **Feeding Optimization** | `IMPLEMENTED BUT FIELD VALIDATION PENDING` *(Schedule advisory only; biological consumption data pending)* | `ai/domains/feeding.py`, `ai/training/domain_trainers.py`, `ai/learning/feedback.py` | `test_feedback_lifecycle_ground_truth_rules_and_revision_history`, `test_durable_training_all_four_domains_hpo_triggers_and_artifacts` |
| **Growth Prediction** | `IMPLEMENTED BUT FIELD VALIDATION PENDING` *(Von Bertalanffy calibration implemented; harvest cohort pending)* | `ai/domains/growth.py`, `ai/training/domain_trainers.py` | `test_durable_training_all_four_domains_hpo_triggers_and_artifacts` |
| **Biomass Estimation** | `IMPLEMENTED BUT FIELD VALIDATION PENDING` | `ai/domains/growth.py`, `ai/learning/feedback.py`, `ai/data_ops/quality.py` | `test_phase4d1_ai_foundation.py`, `test_phase4d4_continuous_learning.py` |
| **Future Disease Image Classification** | `PARTIALLY IMPLEMENTED` *(Manifest ingestion, path safety, genuine vs augmented accounting ready; full CV training deferred per spec)* | `ai/data_ops/ingestion.py::inspect_image_manifest`, `ai/learning/dataset_builder.py::IMAGE_GROUP_BY_ORIGINAL` | `test_image_manifest_tigershrimp_and_genuine_vs_augmented`, `test_training_dataset_builder_leakage_prevention_and_splits` |

---

## 38. Final Acceptance Verdict

### **VERDICT: VALIDATED FOR SOFTWARE-ONLY DEVELOPMENT**

All Phase 4D.4 stages (4D.4-A through 4D.4-F) are complete, verified across **494 unique automated tests + 3 build/compile checks (497/497 passing)**, with bitwise-invariant `./aquaintel.db` integrity and strict human governance controls. Awaiting user review prior to any subsequent phase.
