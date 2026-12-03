# AQUAINTEL — PHASE 4D.4.1
# FINAL INDEPENDENT MLOPS, SECURITY & SCIENTIFIC VALIDATION AUDIT

**Audit Date:** 2026-12-01  
**Project:** AquaIntel — Intelligent Prawn Aquaculture Management Platform  
**Target Species:** *Litopenaeus vannamei* (Pacific Whiteleg Shrimp)  
**Repository:** `https://github.com/agastyajeeshan/aquaintel.git`  
**Branch:** `fix/aquaintel-production-stabilization`  
**Git HEAD:** `938c84709158b85487b2e4f12aea8d60ab7d7ca2`  
**Auditor Role:** Independent Principal MLOps Auditor, AI/ML Research Scientist, Application Security Engineer, Backend Architect, Database Auditor & QA Lead  
**Audit Verdict:** **VERDICT B — PARTIALLY VERIFIED — ACCEPTED ONLY AFTER TARGETED REMEDIATION**

---

## Executive Summary

An independent, six-stage read-only verification audit was performed on AquaIntel Phase 4D.4 (Continuous Learning, Verified Feedback, Active Learning, Automated Retraining, Champion-Challenger Evaluation, Model Governance, and Isolated Shadow Inference), without modifying application source code, production datasets, model binaries, configuration, or the protected production database (`./aquaintel.db`).

All baseline hashes, test-suite isolation safeguards, fail-closed `DEMO_MODE` production startup enforcement, feeding safety thresholds (`3.2 mg/L` advisory cessation and `4.5 mg/L` authoritative actuator lockout), artifact SHA-256 tamper rejection, synthetic model quarantine rules, leakage-prevention split logic, and four-domain training pipelines ran and passed verification. **However, direct code inspection and an isolated 23-test independent audit suite (`backend/tests/test_phase4d4_1_independent_audit.py`) exposed 7 verified findings (`4D.4.1-F01` through `4D.4.1-F07`, with 10 reproducible strict `XFAIL` confirmations)** covering cross-tenant governance history leakage, commercial Farm ID `999` collision under Demo Mode, missing scaler preprocessing inside `SMART_FEEDING` candidate `.joblib` bundles, in-memory `ModelRegistry` post-restart promotion deadlock and multi-version key collision, cross-tenant artifact evaluation & unscoped platform-admin endpoints, and dataset checksum/namespace/concurrency enforcement gaps.

Consequently, Phase 4D.4 is **not approved as-is** (`Verdict B`) and requires targeted remediation (**Phase 4D.4.2**) and closure verification before clinical image dataset collection or Phase 4E integration.

---

## Section 1 — Repository & Baseline Integrity

| Check Item | Verified Value (Before & After Audit Runs) | Status |
|---|---|---|
| Git Branch | `fix/aquaintel-production-stabilization` | VERIFIED |
| Git HEAD Commit | `938c84709158b85487b2e4f12aea8d60ab7d7ca2` | VERIFIED |
| Protected Database (`aquaintel.db`) | `4,317,184` bytes (`Nov 23 19:36`), SHA-256 `86ce05f2f88e32122f5a0d3c83e4bfd9862552a51ebf909feeaff914c2eec5ce` | UNMODIFIED |
| WAL / SHM / Journal Sidecars | None present (`ls -la aquaintel.db*` shows only `aquaintel.db` and `aquaintel.db.bak`) | VERIFIED |
| `ai/artifacts/disease_risk_pipeline.joblib` SHA-256 | `9fe2f8caef0a20ee0d99b6083e966baa3499ad9edc6d935a78ec3836715557ba` | UNMODIFIED |
| `ai/data/disease/raw/synthetic_demo_data_NOT_FOR_VALIDATED_TRAINING.csv` | `5803133fd39064d0e164f357bd5035d4fffaa8905bf1fb84ef4bd194ada00e69` | UNMODIFIED |
| `ai/data/disease/processed/train.csv` | `30134da059ea88ce2d1bbfb0012ee2981078ee17709c5b0370bdf8209bf204e6` | UNMODIFIED |
| `ai/data/disease/processed/test.csv` | `5b76b9031ecaa9376469678a9ca11485015c78268f06ee69b7f84b382cfeaa1d` | UNMODIFIED |
| Managed Storage / Candidate Artifacts Polluting Repo | Zero test files written to `ai/artifacts/candidates/` or `ai/data/managed/` (`ls` confirms neither exists in working tree) | VERIFIED |
| Strict Audit Source-Preservation | Zero edits made to existing source code, configs, datasets, artifacts, or prior test suites; only `backend/tests/test_phase4d4_1_independent_audit.py` and this audit report added | VERIFIED |

---

## Section 2 — Reconciliation Against Phase 4D.4 Report

Audit comparison between `AQUAINTEL_PHASE_4D_4_CONTINUOUS_LEARNING_REPORT.md` and actual workspace artifacts:
- **Matches verified:**
  - All reported backend modules (`ai/data_ops/`, `ai/learning/`, `ai/training/`, `ai/evaluation/`, `ai/governance/`, `ai/inference/shadow_runner.py`, `backend/app/api/mlops.py`), 10 new ORM tables in `backend/app/models/models.py`, React page (`frontend/src/pages/MLOpsStudio.tsx`), and Expo screen (`mobile/app/mlops/index.tsx`) genuinely exist and execute without import errors.
  - All 15 tests in `backend/tests/test_phase4d4_continuous_learning.py` pass (`15 PASSED`).
  - Hardware actuator safety constants (`3.2 mg/L` advisory cessation, `4.5 mg/L` authoritative lockout) remain unmodified.
  - Live production model promotion and default scheduled retraining / shadow inference remain disabled (`TEST_ISOLATED`/`STAGING`/`SHADOW` only; `DEFAULT_ENABLED = False`).
- **Discrepancies & Over-Claims Identified:**
  1. **Endpoint count:** Report stated `31` MLOps endpoints; `app.openapi()` actually exposes **33** unique `/api/v1/ai/mlops/*` endpoints (`66` total operations across `/api/ai/mlops/*` and `/api/v1/ai/mlops/*`).
  2. **Complete tenant isolation claimed (`COMPLETE` / `PASS`) — Disproved:** `GET /ai/mlops/governance/history` returns all farms' approval/promotion rows globally (`4D.4.1-F01`), `DEMO_VIEWER` (`farm_id=999`) accesses commercial Farm 999 data (`4D.4.1-F02`), and `IndependentModelEvaluator` allows evaluating another farm's `ModelArtifactRecord` (`4D.4.1-F05a`).
  3. **`SMART_FEEDING` artifact reusability (`PASS`) — Disproved:** `train_feeding_optimization` omits `"preprocessing"` from the saved artifact bundle, breaking downstream `IndependentModelEvaluator` and `ShadowInferenceService` accuracy (`4D.4.1-F03`).
  4. **Post-restart & multi-version model governance (`PASS`) — Disproved:** `ModelRegistry._registry` only caches the latest version per `model_id` in process memory, blocking promotion after restart or version overwrite (`4D.4.1-F04a`, `4D.4.1-F04b`).

---

## Section 3 — Verification-Gap Investigation (F-01 through F-08)

| Historical Gap | Independent Audit Finding |
|---|---|
| Missing `ModelRegistry` version-awareness & restart persistence | **CONFIRMED DEFECT (`4D.4.1-F04a`, `4D.4.1-F04b`):** Reproducible failure after `_registry.clear()` and shared-`model_id` multi-version registration. |
| Tenant scoping on cross-farm artifacts, datasets & governance history | **CONFIRMED DEFECT (`4D.4.1-F01`, `4D.4.1-F05a`, `4D.4.1-F06a`):** Cross-farm governance history read, cross-farm artifact evaluation, and dataset slug collision reproduced. |
| Commercial Farm ID `999` vs `DEMO_VIEWER` collision | **CONFIRMED DEFECT (`4D.4.1-F02`):** Commercial records on `Farm(id=999)` are readable by `DEMO_VIEWER`. |
| Dataset checksum verification on read paths | **CONFIRMED DEFECT (`4D.4.1-F06b`):** Bit-flipping stored CSV files goes undetected by quality/split/evaluation readers. |
| Saved preprocessing consistency across trainers & evaluator | **CONFIRMED DEFECT (`4D.4.1-F03`):** `WATER_QUALITY` and `DISEASE_RISK` save `"preprocessing"`, whereas `SMART_FEEDING` omits it. |
| Direct `submit_job` bypassing trigger concurrency policy | **CONFIRMED DEFECT (`4D.4.1-F06c`):** 3+ queued jobs accepted per farm directly despite `max_concurrent_jobs_per_farm=2`. |
| Platform `ADMIN` (`farm_id=None`) operational parity | **CONFIRMED DEFECT (`4D.4.1-F05b`):** Platform `ADMIN` gets `404` when reviewing Farm 302 feedback/AL candidates via API due to missing `farm_id` parameter. |
| Reversible Alembic schema script | **CONFIRMED GAP (`4D.4.1-F07b`):** Phase 4D.4 tables rely on `Base.metadata.create_all` instead of a versioned script in `backend/alembic/versions/`. |

---

## Section 4 — Production Database Protection Audit

- Inspected `backend/tests/conftest.py` lines `10–92` and ran full pytest regression (`390` collected backend tests).
- Test bootstrap enforces `AQUAINTEL_TEST_MODE=1`, copies a seeded template DB into per-test `tmp_path` (`isolated_test.db`), overrides `get_db`, and redirects MLOps file roots to temporary folders when `AQUAINTEL_TEST_MODE=1` (`mlops.py` lines `352–354`, `430–432`, `903–905`, `1026–1028`).
- `aquaintel.db` SHA-256 before and after every audit run remained byte-for-byte identical: `86ce05f2f88e32122f5a0d3c83e4bfd9862552a51ebf909feeaff914c2eec5ce`.

---

## Section 5 — Demo Mode Safety Verification

- Executed `Settings(ENVIRONMENT="production", DEMO_MODE=True)` in isolation (`backend/app/config.py`): raised `RuntimeError: CRITICAL SECURITY CONFIGURATION ERROR: DEMO_MODE cannot be enabled in a production environment. Deployments must enforce full authentication.`
- Verified `_block_demo_mutation` blocks `DEMO_VIEWER` with HTTP `403` on every mutating `/ai/mlops/*` route (`test_audit_role_and_demo_mutation_guards`), leaving all 10 MLOps table counts invariant.
- Verified legacy `POST /api/v1/ai/data/validate` (`backend/app/api/ai.py` lines `86–112`) blocks `DEMO_VIEWER` tokens (`403`) and enforces `ADMIN`/`FARM_MANAGER` when `DEMO_MODE=False` (note: returns `403` rather than `401` on unauthenticated calls when `DEMO_MODE=False`, and allows unauthenticated `current_user=None` when `DEMO_MODE=True`).

---

## Section 6 — Authentication & Role Matrix Verification

`test_audit_all_33_endpoints_reject_unauthenticated_invalid_expired_inactive` and `test_audit_role_and_demo_mutation_guards` tested all **33** `/api/v1/ai/mlops/*` endpoints across `unauthenticated`, `invalid JWT`, `expired JWT`, `inactive user`, `DEMO_VIEWER`, `VIEWER`, `OPERATOR`, `FARM_MANAGER` (Farm 301 & 302), and `ADMIN`:
- **When `DEMO_MODE=False`:** `33/33` endpoints returned `401 Unauthorized` for missing token, malformed JWT, expired JWT, and deactivated user (`is_active=False`). Before/after DB row counts across all 10 MLOps tables were unchanged.
- **Role boundaries:** `DEMO_VIEWER`, `VIEWER`, and `OPERATOR` received `403` on all manager/admin mutation endpoints (`13/13` manager/admin routes + `DEMO_VIEWER` blocked on `POST /feedback`), while `FARM_MANAGER` received `403` on all `ADMIN`-only routes (`4/4`: dataset approve, governance decide, promote, rollback).

---

## Section 7 — Complete 33-Endpoint API Audit Table

*(All 33 unique routes exist on `/api/v1/ai/mlops/...` and duplicate alias `/api/ai/mlops/...`; plus `POST /api/v1/ai/data/validate` in `ai.py`.)*

| # | Method | Path (`/api/v1/ai/mlops/...`) | Auth (`DEMO=False`) | Role Gate | Tenant / Demo Isolation Verdict |
|---|---|---|---|---|---|
| 1 | `GET` | `/overview` | `401` | Active user | **FAIL (`F02`)**: leaks if commercial Farm 999 exists |
| 2 | `GET` | `/datasets` | `401` | Active user | **PARTIAL (`F02`)**: `DEMO_VIEWER` reads `farm_id==999`; `farm_id IS NULL` shared |
| 3 | `POST` | `/datasets/ingest` | `401` | `ADMIN`, `FARM_MANAGER` | **PARTIAL (`F06a`)**: blocks demo/cross-farm; global `version_id` slug collides |
| 4 | `GET` | `/datasets/{dataset_id}/versions` | `401` | Active user | **FAIL (`F02`)**: `DEMO_VIEWER` sets `effective_farm_id=999` |
| 5 | `POST` | `/datasets/{version_id}/validate` | `401` | `ADMIN`, `FARM_MANAGER` | **PARTIAL (`F05`, `F06b`)**: `FARM_MANAGER` can validate `farm_id=None` dataset; no checksum check |
| 6 | `GET` | `/datasets/{version_id}/quality-report` | `401` | Active user | **PASS** for tenant datasets & demo block on global reports |
| 7 | `POST` | `/datasets/{version_id}/approve` | `401` | `ADMIN` only | **PASS**: blocks synthetic & unvalidated datasets |
| 8 | `POST` | `/feedback` | `401` | `ADMIN`, `FARM_MANAGER`, `OPERATOR` | **PASS**: blocks `DEMO_VIEWER`; checks pond/prediction ownership & time |
| 9 | `GET` | `/feedback` | `401` | Active user | **FAIL (`F02`)**: no guard separating `DEMO_VIEWER` from commercial Farm 999 |
| 10 | `POST` | `/feedback/{feedback_id}/review` | `401` | `ADMIN`, `FARM_MANAGER` | **PARTIAL (`F05b`)**: `farm_id=None` `ADMIN` defaults to first farm |
| 11 | `POST` | `/feedback/{feedback_id}/verify` | `401` | `ADMIN`, `FARM_MANAGER` | **PARTIAL (`F05b`)**: `farm_id=None` `ADMIN` defaults to first farm |
| 12 | `POST` | `/feedback/{feedback_id}/reject` | `401` | `ADMIN`, `FARM_MANAGER` | **PARTIAL (`F05b`)**: `farm_id=None` `ADMIN` defaults to first farm |
| 13 | `POST` | `/active-learning/select` | `401` | `ADMIN`, `FARM_MANAGER` | **PASS**: blocks demo & cross-farm |
| 14 | `GET` | `/active-learning/candidates` | `401` | Active user | **FAIL (`F02`)**: leaks if commercial Farm 999 exists |
| 15 | `GET` | `/active-learning/candidates/{candidate_id}` | `401` | Active user | **FAIL (`F02`)**: leaks if commercial Farm 999 exists |
| 16 | `POST` | `/active-learning/candidates/{candidate_id}/review` | `401` | `ADMIN`, `FARM_MANAGER` | **PARTIAL (`F05b`)**: `farm_id=None` `ADMIN` defaults to first farm |
| 17 | `GET` | `/active-learning/progress` | `401` | Active user | **FAIL (`F02`)**: leaks if commercial Farm 999 exists |
| 18 | `POST` | `/training/triggers/evaluate` | `401` | `ADMIN`, `FARM_MANAGER` | **PASS** (note `farm_id=None` dataset accessible to both farms) |
| 19 | `POST` | `/training/jobs` | `401` | `ADMIN`, `FARM_MANAGER` | **PARTIAL (`F06c`)**: bypasses `max_concurrent_jobs_per_farm=2` |
| 20 | `GET` | `/training/jobs` | `401` | Active user | **FAIL (`F02`)**: leaks if commercial Farm 999 exists |
| 21 | `GET` | `/training/jobs/{job_id}` | `401` | Active user | **FAIL (`F02`)**: leaks if commercial Farm 999 exists |
| 22 | `POST` | `/training/jobs/{job_id}/run` | `401` | `ADMIN`, `FARM_MANAGER` | **PASS** (cross-farm blocked, demo blocked) |
| 23 | `POST` | `/training/jobs/{job_id}/cancel` | `401` | `ADMIN`, `FARM_MANAGER` | **PASS** (returns `404` on cross-farm) |
| 24 | `GET` | `/training/jobs/{job_id}/trials` | `401` | Active user | **FAIL (`F02`)**: returns `404` on cross-farm commercial, leaks on Farm 999 |
| 25 | `POST` | `/evaluations/run` | `401` | `ADMIN`, `FARM_MANAGER` | **FAIL (`F05a`, `F03`)**: evaluates other farm's artifact; `SMART_FEEDING` scaling bug |
| 26 | `GET` | `/evaluations` | `401` | Active user | **FAIL (`F02`)**: leaks if commercial Farm 999 exists |
| 27 | `POST` | `/evaluations/compare` | `401` | `ADMIN`, `FARM_MANAGER` | **PASS** on challenger ownership (`ChampionChallengerEvaluator:58`) |
| 28 | `POST` | `/governance/models/{model_id}/request-approval` | `401` | `ADMIN`, `FARM_MANAGER` | **PARTIAL**: checks `art.farm_id` if non-null; allows `FARM_MANAGER` on `farm_id=None` |
| 29 | `POST` | `/governance/models/{model_id}/decide` | `401` | `ADMIN` only | **PASS** on role lock & synthetic block |
| 30 | `POST` | `/governance/promote` | `401` | `ADMIN` only | **FAIL (`F04a`, `F04b`)**: fails post-restart & multi-version collisions |
| 31 | `POST` | `/governance/rollback` | `401` | `ADMIN` only | **PASS** in-process for distinct `model_id`; inherits `F04a`/`F04b` post-restart |
| 32 | `GET` | `/governance/history` | `401` | Active user | **FAIL (`F01`)**: returns ALL farms' approval & promotion records to any non-demo tenant |
| 33 | `POST` | `/shadow/predict` | `401` | `ADMIN`, `FARM_MANAGER` | **PARTIAL (`F03`)**: tenant-isolated & default-off, but `SMART_FEEDING` predictions unscaled |

---

## Section 8 — Multi-Tenant Isolation Audit

- **Passed controls:** Cross-farm `GET/POST` on `/datasets/{version_id}/quality-report`, `/training/jobs/{id}/run|cancel|trials`, `/feedback/{id}`, `/active-learning/select|candidates`, and `ShadowInferenceService` deny Farm Beta (`302`) access to Farm Alpha (`301`) records via `resolve_and_verify_farm` or explicit `farm_id` filters.
- **Confirmed Cross-Tenant Breaches / Collisions:**
  - **`4D.4.1-F01`:** `GET /api/v1/ai/mlops/governance/history` (`mlops.py:1326-1376`) filters out `DEMO_VIEWER` only, returning all `ModelApprovalRecord` and `ModelPromotionRecord` rows across all commercial tenants to any `VIEWER`/`OPERATOR`/`FARM_MANAGER`.
  - **`4D.4.1-F05a`:** `IndependentModelEvaluator.evaluate_candidate` (`evaluator.py:64-69`) validates `ds_rec.farm_id` but never checks `art_rec.farm_id`, letting Farm 302 run evaluations on Farm 301's private candidate model artifacts.
  - **`4D.4.1-F06a`:** `DatasetIngestionEngine.ingest_dataset` (`ingestion.py:423-433`) enforces global uniqueness on `dataset_id::version`, exposing another tenant's dataset naming and blocking legitimate multi-tenant reuse of common dataset names.

---

## Section 9 — Platform vs Farm Admin Separation

- **Correctly enforced:** Platform `ADMIN` exclusion is strictly upheld on `POST /datasets/{id}/approve`, `POST /governance/models/{id}/decide`, `POST /governance/promote`, and `POST /governance/rollback`. `FARM_MANAGER` escalation attempts fail with HTTP `403`.
- **Gaps identified (`4D.4.1-F05b`):** `POST /feedback/{id}/review`, `/verify`, `/reject` (`mlops.py:593,618,651`) and `POST /active-learning/candidates/{id}/review` (`mlops.py:800`) call `resolve_and_verify_farm(current_user, db)` without accepting a `farm_id` query/body argument. A Platform `ADMIN` (`farm_id=None`) resolves to `first_farm.id` (Farm 301) and receives `404` when attempting to review records on Farm 302. Meanwhile, `FARM_MANAGER` can mutate/request approval on `farm_id=None` datasets/artifacts.

---

## Section 10 — Farm ID 999 Commercial Collision Audit

- Verified reproducibly in `test_audit_f02_commercial_farm_999_collision_with_demo_viewer` (**`4D.4.1-F02`**).
- Because `security.py:97,129` sets `demo_user.farm_id = getattr(settings, "DEMO_FARM_ID", 999)`, when an isolated DB contains a real commercial `Farm(id=999)` with private datasets, feedback, and training jobs, authenticating with a `DEMO_VIEWER` token (`farm_id=999`) leaks those commercial Farm 999 records on `GET /overview`, `/datasets`, `/datasets/{id}/versions`, `/feedback`, `/active-learning/candidates*`, `/training/jobs*`, and `/evaluations`.

---

## Section 11 — Dataset Ingestion Security & Parsing

- Verified directly in `test_audit_ingestion_edge_cases_security_and_formats`:
  - CSV, JSON, and JSONL payloads parse accurately and enforce uniqueness immutability (re-ingesting same `dataset_id + version` raises `DatasetIngestionError`).
  - Parquet gracefully raises clear `DatasetIngestionError` when optional `pyarrow` is absent (verified missing from `backend/venv`).
  - Directory traversal (`../../etc/passwd`), absolute paths (`/abs/secret.csv`), unsafe serialized/executable extensions (`.pkl`, `.joblib`, `.py`, etc.), malformed UTF-8 bytes, ZIP symlink entries (`0o120000`), and ZIP decompression bomb limits (>max uncompressed bytes) all raise `UnsafeFileError`/`DatasetIngestionError` before disk write.
  - **Defect `4D.4.1-F06b`:** Stored `output_checksum` (`SHA-256`) is computed at ingestion, **but not re-verified** by `DataQualityEngine.validate_and_record`, `TrainingDatasetBuilder.build_from_dataset_version`, or `IndependentModelEvaluator.evaluate_candidate`.
  - **Minor defect (`4D.4.1-F07c`):** `DatasetIngestionEngine.ingest_dataset` defaults `filename="dataset.csv"`. In `parse_tabular_bytes`, `file_format="image_manifest"` branches on `Path(filename).suffix.lower() == ".csv"`, causing JSON-encoded image manifests ingested without an explicit `filename="manifest.json"` to fail CSV parsing.

---

## Section 12 — Data Quality & Biological Unit Handling

- Verified directly in `test_audit_data_quality_nan_inf_stress_units_and_image_readiness`:
  - `NaN`, `Inf` (`float("inf")`), physically impossible DO (`-5.0`), and unparseable dates are flagged (`invalid_samples=3` out of `5`).
  - True dangerous hypoxia stress (`do_mg_l=1.9`) is preserved (`scientific_stress_preserved_count >= 1`) rather than discarded as an outlier.
  - Cleaning emits a new child `DatasetVersionRecord` (`1.0.0-clean`, `sample_count=2`) while original parent file SHA-256 remains unmodified.
  - Unit conversion converts `tan_mg_l` in `ug/L` to `mg/L` (`multiplier=0.001`) and recognizes `psu` -> `ppt` (`multiplier=1.0`). **Gap (`4D.4.1-F07d`):** `"g/kg"` is absent from `UNIT_CANONICAL_MAP` (`ai/data_ops/quality.py:82-100`).

---

## Section 13 — Verified Feedback Workflow & Ground-Truth Integrity

- Verified in `test_audit_feedback_state_machine_revisions_and_ground_truth_rules`:
  - State machine enforces `PENDING -> UNDER_REVIEW -> VERIFIED -> SUPERSEDED` and blocks transitions out of terminal `SUPERSEDED`.
  - Complete JSON `revision_history` and incrementing `revision_number` preserved across transitions and `supersede_feedback`.
  - Temporal leakage (`observation_timestamp < prediction_timestamp`), user agreement echo (`verification_method="USER_AGREEMENT"`), and dispensed-feed adherence (`provenance="DISPENSED_FEED_ADHERENCE"`) are all denied training eligibility (`training_eligible=False` or `ValueError`).

---

## Section 14 — Active Learning Queue Integrity & Uncertainty Honesty

- `ai/learning/active_learning.py` extracts probabilities strictly from real model prediction dicts, never fabricates probabilities when absent, tags uncalibrated probabilities as `HEURISTIC_UNCALIBRATED`, supports rare-class prioritization (`WSSV`, `AHPND_EMS`, `YHV`, `BLACK_GILL`, `EHP`), enforces `max_per_class` and `review_budget`, prevents duplicate active candidates, and routes human review into `VerifiedFeedbackService` rather than auto-assigning clinical diagnoses.

---

## Section 15 — Leakage Prevention & Split Verification

- Verified directly in `test_audit_leakage_attacks_on_dataset_builder`:
  - Future feature timestamps (`feature_ts > issuance_timestamp`) and `AI_PREDICTION` label echoes raise `LeakagePreventionError`.
  - Cross-split duplicates on `(features + target)` are stripped prior to splitting (`removed_cross_split_duplicates=9` verified).
  - `SimpleImputer` medians and `StandardScaler` means/scales fit **strictly on `train_df`** only (verified numerical equality to `train_df["feat_x"].mean()` despite extreme values in test rows).
  - `SplitStrategy.IMAGE_GROUP_BY_ORIGINAL` keeps all originals and augmented copies (`original_image_id`) within the exact same split with zero cross-split intersection.

---

## Section 16 — Automated Retraining Triggers & Policy Gates

- Verified in `ai/training/triggers.py`:
  - `automated_scheduling_enabled` defaults to `False` (`SCHEDULED_EVALUATION` returns `eligible=False`).
  - `auto_deploy_authorized` is hardcoded `False`.
  - Blocks synthetic datasets (`is_synthetic=True`), unapproved datasets (`approval_status != "APPROVED"`), feature schema mismatches, redundant retraining on unchanged `dataset_version_id`, cooldown violations (`6h`), insufficient samples (`< 6`), and concurrent active job cap (`max_concurrent_jobs_per_farm=2`) *when routed through `RetrainingTriggerEngine`*.

---

## Section 17 — Durable Job Orchestration & Resource Protection

- Verified in `test_audit_job_atomic_claim_idempotency_cancellation_restart_and_hpo_bounds`:
  - Optimistic conditional SQL `UPDATE` guarantees only `1` of `2` competing workers wins `claim_job()`.
  - `idempotency_key` returns existing active/completed job without duplicating execution.
  - `recover_stalled_jobs()` recovers mid-flight jobs after crash/restart (`QUEUED` while `retry_count < max_retries`, transitioning to `FAILED` / `WORKER_RESTART_INTERRUPTED` once exhausted).
  - `HyperparameterOptimizer.run_search()` enforces hard ceilings (`MAX_ALLOWED_TRIALS = 25`, `MAX_ALLOWED_RUNTIME_SEC = 120.0`).
  - **Defect `4D.4.1-F06c`:** Direct calls to `TrainingOrchestrator.submit_job()` / `POST /training/jobs` only deduplicate identical `(farm_id, domain, dataset_version_id)`, allowing unlimited concurrent jobs per farm in bypass of `max_concurrent_jobs_per_farm=2`.
  - **Observation (`4D.4.1-F07e`):** Mid-flight `cancel_job` sets `cancel_requested=True`, which is checked between pipeline stages in `TrainingOrchestrator.execute_job`, not inside the inner HPO trial loop.

---

## Section 18 — End-to-End 4-Domain Training Audit

- Executed real, non-mocked training jobs end-to-end across all 4 domains (`WATER_QUALITY`, `DISEASE_RISK`, `SMART_FEEDING`, `GROWTH_BIOMASS`) using isolated SQLite DBs and `tmp_path` storage (`test_audit_end_to_end_training_all_4_domains_and_hand_math`):
  - All 4 completed (`status="COMPLETED"`, `progress_pct=100.0`, SHA-256 recorded, `approval_status="CANDIDATE"`, zero auto-approval/deployment).
  - **Critical Scientific Artifact Defect (`4D.4.1-F03`):** `DomainTrainerFactory.train_feeding_optimization` (`domain_trainers.py:373-378`) fits `Ridge` on standardized z-scores (`X_train_scaled`), **but omits `"preprocessing"` from `artifact_bundle`**. Re-loading the saved `SMART_FEEDING` artifact via `IndependentModelEvaluator` or `ShadowInferenceService` passes raw physical values (`biomass_kg=400..1400`, `doc=20..60`) directly into z-score weights, producing severely corrupted predictions (`test_audit_f03_smart_feeding_missing_saved_preprocessing` `XFAIL`).

---

## Section 19 — Scientific & Mathematical Evaluation Verification

- Hand-verified `IndependentModelEvaluator._populate_regression_eval` against direct NumPy calculations (`test_audit_end_to_end_training_all_4_domains_and_hand_math`): `mae`, `rmse`, `mean_bias`, `persistence_mae`, and `skill_score = 1 - mae/persistence_mae` matched to `< 1e-3`.
- Verified conformal calibration label preserves `"UNCALIBRATED_EXPERIMENTAL_ESTIMATE"`.
- **Methodological note (`4D.4.1-F07f`):** `IndependentModelEvaluator._populate_regression_eval` lines `278-285` computes `empirical_interval_coverage_pct` and `prediction_interval_width` on the evaluation cohort's own residuals (in-sample quantile), rather than an external held-out calibration set; keep experimental until out-of-sample residual calibration is wired.

---

## Section 20 — Champion-Challenger Safety Gates

- Verified in `ai/evaluation/champion_challenger.py`:
  - Reports explicit `NO_APPROVED_CHAMPION` when no approved champion evaluation exists on the exact matching `dataset_version_id`.
  - Reports explicit `INSUFFICIENT_EVIDENCE` when synthetic or `< 20` samples.
  - Enforces safety regression veto before metric comparisons (`critical_pathogen_min_recall` for `DISEASE_RISK`, `hypoxia_false_safe_rate` for `WATER_QUALITY`), returning `SAFETY_REGRESSION_REJECTED`.
  - Hardcodes `auto_promoted: False`.

---

## Section 21 — Model Artifact Security & Governance Lifecycle

- `ModelArtifactManager.publish_artifact` atomically writes temp file + `os.replace`, computes SHA-256, rejects overwriting existing `(model_id, model_version)` and disallowed formats (`json_params` and `joblib_sklearn_verified` only).
- `verify_and_load_artifact` detects 1-byte disk corruption (`ArtifactIntegrityError: Checksum mismatch`).
- `ModelGovernanceService` blocks synthetic approval (`GovernanceViolationError`), blocks `< 20` sample approval, blocks `PRODUCTION` promotion, blocks `FARM_MANAGER` from deciding/promoting/rolling back, enforces feature schema checks, and successfully executes `TEST_ISOLATED` promote -> rollback -> prior version restore within the same process.
- **Confirmed Governance Defect (`4D.4.1-F04a`, `4D.4.1-F04b`):** In-memory `ModelRegistry._registry` keyed solely by `model_id` causes `promote_to_environment` to fail after a process restart (DB-approved dynamic artifacts absent from `_registry`) and causes `v2` registration/rejection under the same `model_id` to overwrite `v1`'s registry state.

---

## Section 22 — Shadow Inference & Safety Gate Non-Interference

- `ShadowInferenceService` defaults `shadow_enabled=False` (`DEFAULT_ENABLED=False`), writing zero rows when off.
- When enabled on `WATER_QUALITY`, logs `SHADOW_CANDIDATE_EVALUATION` provenance cleanly (`is_shadow=True`, `authoritative_recommendation_modified=False`, `actuator_control_authorized=False`) and rejects cross-farm artifacts (`PermissionError`).
- Confirmed existing feeding safety invariants untouched (`test_audit_shadow_isolation_actuator_safety_and_log_sanitization`):
  - `SmartFeedingEngine` at `DO=3.1 mg/L` returns `recommended_feed_kg=0.0`, `status="CRITICAL_STOP"`.
  - `ActuatorSafetyGate.evaluate_actuator_action` on `FEEDER` blocks `DO=4.4 mg/L` (`REJECTED_HYPOXIA_LOCKOUT`) and permits `DO=4.6 mg/L` with valid fresh telemetry.
- Inherited impact from `4D.4.1-F03`: shadow inference on `SMART_FEEDING` artifacts suffers the unscaled feature bug.

---

## Section 23 — Schema Migration & Reversible Downgrade Audit

- Verified in `test_audit_migration_upgrade_and_reversible_downgrade_preserves_4d36_data` on an isolated SQLite DB:
  - Creating Phase 4D.3.6 tables + seeding `Farm` and `PredictionRecord` rows -> adding all 10 Phase 4D.4 tables (`dataset_versions`, `dataset_quality_reports`, `verified_feedback`, `active_learning_candidates`, `training_jobs`, `training_trials`, `model_evaluations`, `model_artifacts`, `model_approvals`, `model_promotions`) -> dropping those 10 tables in reverse dependency order left pre-existing Phase 4D.3.6 rows intact (`farm_cnt == 1`, `pred_cnt == 1`).
  - **Gap (`4D.4.1-F07b`):** `backend/alembic/versions/` still contains only `930fec5b847c_create_initial_schema.py`; there is no tracked Alembic revision for Phase 4D.3 or Phase 4D.4 DDL changes.

---

## Section 24 — Frontend, Mobile & Log Sanitization Verification

- **Frontend (`frontend/src/pages/MLOpsStudio.tsx`, `Sidebar.tsx`, `App.tsx`, `api.ts`):** Builds cleanly (`tsc -b && vite build`, `2502` modules, `452ms`, `9` Jest/Node tests pass), gates admin controls with `currentUser?.role === "ADMIN" && !isDemoMode`, surfaces explicit synthetic/uncalibrated notices and `"Auto-Promoted: NO"`, and displays API rejection banners instead of fabricating local data.
- **Mobile (`mobile/app/mlops/index.tsx`, `mlops.api.ts`, `intelligence.tsx`):** `38/38` Jest tests and `tsc --noEmit` exit `0`, renders read-only governance status, explicit `401`/`403` error boxes, synthetic warnings, and performs zero local training or promotion actions.
- **Log Sanitization (`backend/app/core/datetime_utils.py::sanitize_for_log`):** Verified Bearer tokens, JWTs, DB URI passwords (`user:pass`), and local paths (`/Users/jeeshan/.../app.py` -> `[INTERNAL_PATH]/app.py`) are redacted cleanly. *(Minor observation: `\r`/`\n` characters are not stripped from multiline inputs.)*

---

## Section 25 — Computer Vision Dataset Readiness Audit

- Scanned workspace (`find ai/data -maxdepth 3 -type f`): no *TigerShrimpBD* or *ShrimpDiseaseImageBD* image archives are present in the repository yet (only tabular synthetic disease CSVs under `ai/data/disease/`).
- Audited `DatasetIngestionEngine.inspect_image_manifest` with real PIL synthetic test PNG/JPEG files in `tmp_path` (`test_audit_data_quality_nan_inf_stress_units_and_image_readiness`):
  - Separates `genuine_images_by_class` from `augmented_images_by_class` (`WSSV` genuine=1, augmented=1), computes `deficit_to_target=999` vs 1,000 genuine images/class threshold, flags duplicate image SHA-256 hashes, verifies image readability with `PIL.Image.verify()`, and emits cross-species caveat when `Penaeus monodon` (`TigerShrimpBD`) is detected.

---

## Section 26 — Unified Findings Register (`4D.4.1-F01` to `4D.4.1-F07`)

| Finding ID | Severity | Title & Verified Root Cause | Reproducible Proof (`test_phase4d4_1_independent_audit.py`) |
|---|---|---|---|
| **4D.4.1-F01** | **HIGH** | **Cross-Tenant Governance History Leak (`GET /ai/mlops/governance/history`):** `mlops.py:1326-1376` only checks `DEMO_VIEWER` and queries all `ModelApprovalRecord` and `ModelPromotionRecord` rows without filtering by tenant/farm, exposing Farm 301 rationales, usernames, and model versions to Farm 302 `VIEWER`. | `test_audit_f01_cross_tenant_governance_history_isolation` (`XFAIL`) |
| **4D.4.1-F02** | **HIGH** | **Commercial Farm ID `999` Collision with `DEMO_VIEWER`:** `security.py` assigns `demo_user.farm_id=999`. All MLOps `GET` endpoints (`overview`, `datasets`, `datasets/{id}/versions`, `feedback`, `active-learning/candidates*`, `active-learning/progress`, `training/jobs*`, `evaluations`) permit `DEMO_VIEWER` to query `farm_id==999`, leaking data whenever a commercial `Farm(id=999)` exists. | `test_audit_f02_commercial_farm_999_collision_with_demo_viewer` (`XFAIL`) |
| **4D.4.1-F03** | **HIGH** | **`SMART_FEEDING` Artifact Missing Saved `preprocessing` Scaler Stats:** `domain_trainers.py:373-378` fits `Ridge` on standardized `X_train_scaled` but omits `"preprocessing": cohort["preprocessing_fitted_on_train_only"]` in `artifact_bundle`, causing `IndependentModelEvaluator` and `ShadowInferenceService` to feed unscaled raw values (`biomass_kg`, `doc`) to z-score weights. | `test_audit_f03_smart_feeding_missing_saved_preprocessing` (`XFAIL`) |
| **4D.4.1-F04** | **MEDIUM-HIGH** | **In-Memory `ModelRegistry` Post-Restart Promotion Deadlock (`F04a`) & Single-Version Key Collision (`F04b`):** `_registry` keys only by `model_id` in RAM. Server restart clears trained candidates so DB-`APPROVED` artifacts fail `promote_to_environment`; training `v2` under an existing `model_id` overwrites/invalidates `v1`'s registry state. | `test_audit_f04a_model_registry_restart_blocks_approved_promotion` (`XFAIL`), `test_audit_f04b_model_registry_single_version_key_collision` (`XFAIL`) |
| **4D.4.1-F05** | **MEDIUM** | **Cross-Tenant Artifact Evaluation (`F05a`) & Unscoped Platform Admin Review Endpoints (`F05b`):** `IndependentModelEvaluator.evaluate_candidate` checks `ds_rec.farm_id` but not `art_rec.farm_id`, allowing Farm B to evaluate Farm A's artifact. `POST /feedback/{id}/review|verify|reject` & `POST /active-learning/candidates/{id}/review` omit `farm_id`, blocking `ADMIN` (`farm_id=None`) on Farm 302; `datasets/{id}/validate` & `request-approval` allow `FARM_MANAGER` on `farm_id=None` rows. | `test_audit_f05a_cross_tenant_model_artifact_evaluation` (`XFAIL`), `test_audit_f05b_platform_admin_blocked_from_farm302_feedback_verify` (`XFAIL`) |
| **4D.4.1-F06** | **MEDIUM** | **Dataset Version Slug Collision (`F06a`), Missing Read Checksum Check (`F06b`) & Submit Concurrency Bypass (`F06c`):** Global `dataset_id::version` leaks/blocks common names across tenants; dataset readers skip SHA-256 verification against `output_checksum`; `TrainingOrchestrator.submit_job` bypasses `max_concurrent_jobs_per_farm=2`. | `test_audit_f06a_*`, `test_audit_f06b_*`, `test_audit_f06c_*` (`XFAIL`) |
| **4D.4.1-F07** | **LOW** | **Inventory, Migration & Calibration/Parsing Hygiene (`F07a–f`):** (a) 33 MLOps routes vs 31 documented; (b) no Alembic script for Phase 4D.4 schema; (c) `ingest_dataset` default `filename="dataset.csv"` trips JSON `image_manifest` parsing unless filename ends `.json`; (d) `"g/kg"` missing from `UNIT_CANONICAL_MAP`; (e) mid-HPO loop ignores `cancel_requested` until stage end; (f) `IndependentModelEvaluator` computes `empirical_interval_coverage_pct` in-sample; `sanitize_for_log` preserves `\r\n`; legacy `/ai/data/validate` allows unauth in `DEMO_MODE=True`. | Code inspection & targeted checks |

---

## Section 27 — Capability Verification Matrix

| Capability Area | Claimed in 4D.4 | Verified Status in 4D.4.1 | Key Evidence / Notes |
|---|---|---|---|
| Production DB & Artifact Isolation | Protected | **VERIFIED** | `aquaintel.db` SHA-256 unchanged (`86ce05f2...`); `conftest.py` tmp isolation works |
| Fail-Closed Prod `DEMO_MODE` Guard | Enforced | **VERIFIED** | `Settings(ENVIRONMENT="production", DEMO_MODE=True)` raises `RuntimeError` |
| API Auth (`401` on `DEMO_MODE=False`) | Enforced | **VERIFIED** | `33/33` MLOps routes return `401` for unauth/bad/expired/inactive tokens |
| Role-Based Access & Demo Mutation Block | Enforced | **VERIFIED** | All `403` boundaries enforced; zero DB mutations on rejected requests |
| Tenant & Demo-999 Isolation | Enforced | **FAILED (`F01`, `F02`, `F05a`, `F06a`)** | Cross-farm `/governance/history` leak, Farm 999 demo leak, cross-farm artifact eval |
| Secure Multi-Format Dataset Ingestion | Implemented | **PARTIAL (`F06a`, `F06b`, `F07c`)** | Zip bomb/symlink/traversal/unsafe ext blocked; read checksum missing; JSON manifest filename default quirk |
| Data Quality & Stress Preservation | Implemented | **VERIFIED (`F07d` minor)** | Extreme stress (`DO=1.9`) kept, `Inf` rejected, clean child created without altering parent |
| Ground-Truth Feedback & Active Learning | Implemented | **PARTIAL (`F05b`)** | Revision history, temporal/agreement/adherence rejection verified; `ADMIN` (`farm_id=None`) lacks `farm_id` on review/verify endpoints |
| Leakage-Free Splits & Train-Only Scaling | Implemented | **VERIFIED** | Chronological, grouped, `IMAGE_GROUP_BY_ORIGINAL`, dedup & train-only scaler verified |
| Automated Trigger Policies & Concurrency | Implemented | **PARTIAL (`F06c`)** | Trigger engine gates verified; direct `submit_job` bypasses `max_concurrent_jobs_per_farm=2` |
| Durable Job Lifecycle & Crash Recovery | Implemented | **VERIFIED (`F07e` minor)** | Atomic claim, idempotency, requeue/fail on restart, HPO trial/time caps verified |
| 4-Domain Training & Artifact Reuse | Implemented | **PARTIAL (`F03`)** | All 4 domains complete & log metrics; `SMART_FEEDING` drops saved scaler config |
| Champion-Challenger Safety Gates | Implemented | **VERIFIED** | Safety recall/hypoxia vetoes override aggregate scores; auto-promote hardcoded `False` |
| Model Governance, Promotion & Rollback | Implemented | **PARTIAL (`F04a`, `F04b`)** | Synthetic/sample/prod blocks & SHA-256 tamper block work; RAM registry breaks post-restart & multi-version |
| Isolated Shadow Inference & Actuator Lock | Implemented | **VERIFIED (`F03` inherited)** | Default-off, shadow provenance isolated, `3.2/4.5 mg/L` feeding gates untouched |
| Frontend MLOps Studio & Mobile Screen | Implemented | **VERIFIED** | Frontend build (`452ms`, 9 tests), Mobile Jest (`38 tests`) + `tsc` pass |

---

## Section 28 — Scientific Readiness Matrix (*Litopenaeus vannamei*)

| Domain | Algorithm / Model | Independent Evidence Status | Calibration Status | Production Deployment Readiness |
|---|---|---|---|---|
| **Water Quality** | Physics Bio-Energetic ODE (`AQUAINTEL-PHYS-WQ-V2.0`) + Hybrid Ridge/GBR Candidate Trainer | Literature calibrated + synthetic/test pipeline verified; multi-site real farm residual corpus pending | `UNCALIBRATED_EXPERIMENTAL_ESTIMATE` | Advisory only; actuator control prohibited |
| **Disease Risk (Tabular)** | Balanced Random Forest (`AQUAINTEL-RF-DISEASE-V1.0-SYNTHETIC`) + Candidate Trainer | Synthetic fixture verified only (`macro_f1=0.2314`, quarantined); no verified clinical RT-qPCR cohort yet | `UNCALIBRATED_EXPERIMENTAL_ESTIMATE` | **Quarantined (`SYNTHETIC`)** — never clinical diagnosis |
| **Disease Risk (Vision)** | Manifest Audit / Readiness Pipeline (*TigerShrimpBD* / *ShrimpDiseaseImageBD* schema) | Zero real image corpus present in repo; cross-species (`Penaeus monodon`) caveat & 1,000 genuine/class gate enforced | Not trained (`READY_FOR_DATA_INGESTION_ONLY`) | Phase 4E pending external genuine image curation |
| **Smart Feeding** | Curvilinear Engine (`AQUAINTEL-SMART-FEED-V2.0`) + Candidate `AdvisoryFeedingScheduleRidge` | Rule engine verified; **ML candidate evaluator/shadow affected by missing scaler bug (`4D.4.1-F03`)**; biological FCR requires measured consumption weights | `UNCALIBRATED_EXPERIMENTAL_ESTIMATE` | Rule advisory + Phase 4C `4.5 mg/L` lockout active; ML candidate blocked until `F03` fixed |
| **Growth & Biomass** | Temperature-Modulated Von Bertalanffy (`AQUAINTEL-BIO-GROWTH-V1.0`) + Nonlinear Least Squares | Trajectory fit verified mathematically on synthetic test curves; harvest/cast-net biological validation pending | `UNCALIBRATED_EXPERIMENTAL_ESTIMATE` | Advisory only until verified harvest weights ingested |

---

## Sections 29–48 — Consolidated Multi-Tier Verification & Audit Evidence Log

All post-change test executions were run after creating `backend/tests/test_phase4d4_1_independent_audit.py`:

| Suite / Tooling | Command Executed | Exact Observed Result |
|---|---|---|
| **Phase 4D.4.1 Independent Audit Suite** | `backend/venv/bin/pytest backend/tests/test_phase4d4_1_independent_audit.py -v -rx` | `13 passed, 10 xfailed, 1 warning in 3.13s` (`XFAIL` = confirmed `F01`, `F02`, `F03`, `F04a`, `F04b`, `F05a`, `F05b`, `F06a`, `F06b`, `F06c`) |
| **Full Backend Regression Suite** | `backend/venv/bin/pytest backend/tests/ -v -rx` | `380 passed, 10 xfailed, 6 warnings in 11.07s` (`390` collected; zero unexpected failures across all Phase 2, 3, 4A–4D.4.1 tests) |
| **Phase 4D.4 Targeted Suite** | Included in full backend run (`test_phase4d4_continuous_learning.py`) | `15 passed` |
| **Historical Phase 4D Suites** | Included in full backend run (`4D.1`, `4D.2`, `4D.2.1`, `4D.3`, `4D.3.2`, `4D.3.4`, `4D.3.6`) | `21 + 14 + 8 + 20 + 16 + 25 + 18 = 122 passed` |
| **IoT Python Firmware Safety** | `PYTHONPATH=. backend/venv/bin/pytest iot/tests/test_esp32_firmware_safety.py -q` | `58 passed in 0.13s` |
| **C++ Portable Safety Engine** | `./iot/tests/test_safety_engine` | `22 passed, 0 failed` |
| **ESP32 Firmware Host Build** | `./iot/tests/test_firmware_compilation` | Compiled and linked cleanly (`exit 0`) |
| **Frontend Tests & Production Build** | `npm test --prefix frontend -- --watchAll=false && npm run build --prefix frontend` | `9 passed, 0 failed`; Vite production bundle built (`2502 modules`, `452ms`) |
| **Mobile Jest & TypeScript Check** | `npm test --prefix mobile && npm run typecheck --prefix mobile` | `8 suites, 38 passed`; `tsc --noEmit` exit `0` |

---

## Section 49 — Final Audit Verdict & Next Phase Recommendation

### **VERDICT: VERDICT B — PARTIALLY VERIFIED — ACCEPTED ONLY AFTER TARGETED REMEDIATION**

1. **Blocking Remediations Required in Phase 4D.4.2 Before Phase 4D.5 / 4E:**
   - **Fix `4D.4.1-F01`:** Scope `GET /ai/mlops/governance/history` strictly to `farm_id` (derived via `resolve_and_verify_farm` or restricted to platform-wide `farm_id IS NULL` baseline approvals + caller's farm approvals for non-admins).
   - **Fix `4D.4.1-F02`:** Isolate `DEMO_VIEWER` from commercial `Farm(id=999)` across **all** `/ai/mlops/*` read endpoints (either dedicated `DEMO_SANDBOX` virtual datasets or strict `current_user.role == "DEMO_VIEWER"` rejection of non-demo/commercial rows on ID `999`).
   - **Fix `4D.4.1-F03`:** Save `"preprocessing": cohort["preprocessing_fitted_on_train_only"]` in `DomainTrainerFactory.train_feeding_optimization` (and `train_growth_biomass` / any standardized model bundle), and reject evaluation/shadow inference if `StandardScaler` metadata is absent when required.
   - **Fix `4D.4.1-F04`:** Refactor `ModelRegistry` keying/gating (`_registry` + `can_deploy_production` + `ModelGovernanceService`) to resolve `(model_id, model_version)` cleanly against persisted `ModelArtifactRecord` and `ModelEvaluationRecord` DB rows so restarts and multi-version updates never break or collide.
   - **Fix `4D.4.1-F05`:** Enforce `art_rec.farm_id` tenant ownership check in `IndependentModelEvaluator.evaluate_candidate`; add optional `farm_id: Optional[int] = Query(None)` on `/feedback/{id}/review|verify|reject` and `/active-learning/candidates/{id}/review` so Platform `ADMIN` works cross-farm; block `FARM_MANAGER` from mutating/requesting approval on `farm_id=None` shared records.
   - **Fix `4D.4.1-F06`:** Scope `DatasetVersionRecord` uniqueness cleanly per `(farm_id, dataset_id, version)` or prefix tenant in `version_id`; verify `ds_rec.output_checksum` SHA-256 on dataset read in quality/builder/evaluator; enforce `max_concurrent_jobs_per_farm` directly inside `TrainingOrchestrator.submit_job`.
   - **Fix `4D.4.1-F07`:** Add a proper Alembic migration revision covering Phase 4D.3 + Phase 4D.4 tables, derive default `parse_tabular_bytes` behavior cleanly from `file_format` regardless of default `filename`, add `"g/kg"` to `UNIT_CANONICAL_MAP`, check cancellation between HPO trials, and separate in-sample residual checks from external calibration metrics.

2. **Next Recommended Phase:** **Phase 4D.4.2 — Targeted Security, Tenant Isolation, Preprocessing & Registry Governance Remediation**, followed by re-running `backend/tests/test_phase4d4_1_independent_audit.py` (expecting all 10 strict `XFAIL`s to flip cleanly into verified `PASSED` assertions) prior to opening Phase 4E Vision/Field Integration.
