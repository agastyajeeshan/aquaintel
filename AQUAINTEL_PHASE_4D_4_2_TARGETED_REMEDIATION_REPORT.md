# AQUAINTEL — PHASE 4D.4.2 TARGETED REMEDIATION REPORT
## Security, Tenant Isolation, Preprocessing & Registry Governance Remediation

**Repository:** `https://github.com/agastyajeeshan/aquaintel.git`  
**Branch:** `fix/aquaintel-production-stabilization`  
**Git HEAD:** `938c84709158b85487b2e4f12aea8d60ab7d7ca2`  
**Target Species:** *Litopenaeus vannamei*  
**Date:** `2026-12-01`  

---

## 1. Executive Summary

Phase 4D.4.2 executed targeted, root-cause remediation for all seven confirmed finding groups (`4D.4.1-F01` through `4D.4.1-F07f`) reported in `AQUAINTEL_PHASE_4D_4_1_FINAL_INDEPENDENT_MLOPS_AUDIT.md`, without redesigning unrelated subsystems, committing or rewriting Git history, altering `aquaintel.db`, altering protected disease datasets/model artifacts, or prematurely opening Phase 4E / live commercial actuation / full disease image model training.

Key remediation outcomes directly observed across code and isolated multi-tier verification:
- **Zero Unresolved P0/P1/P2/P3 Findings:** All 7 finding groups (`F01`, `F02`, `F03`, `F04a`, `F04b`, `F05a`, `F05b`, `F06a`, `F06b`, `F06c`, `F07a`, `F07b`, `F07c`, `F07d`, `F07e`, `F07f`) are resolved in source code and verified with regression tests.
- **10/10 Strict Audit XFAILs Resolved & Converted:** All 10 `@pytest.mark.xfail(strict=True)` tests in `backend/tests/test_phase4d4_1_independent_audit.py` now execute as regular passing regression assertions (8 converted unmodified; 2 — `F05b` and `F06c` — adapted strictly to assert the newly enforced fail-closed security and HTTP 429 / `ConcurrencyLimitExceededError` invariants).
- **Full Multi-Tier Test Verification Passed:**
  - Backend full suite (`backend/tests/`): **397 passed, 0 failed, 0 skipped, 0 xfailed** in 13.83s (including 23 audit tests, 7 new deep Phase 4D.4.2 remediation tests, 15 Phase 4D.4 continuous-learning tests, and all historical Phases 2–4D.3.6 tests).
  - IoT Python suite (`iot/tests/test_esp32_firmware_safety.py`): **58 passed** in 0.18s.
  - C++ native safety engine (`./iot/tests/test_safety_engine`): **22 passed, 0 failed**.
  - ESP32 firmware host compilation (`./iot/tests/test_firmware_compilation`): **passed**.
  - Frontend tests & production bundle (`frontend/`): **9 passed, 0 failed**; `tsc -b && vite build` **0 TypeScript errors** (`built in 456ms`).
  - Mobile tests & typecheck (`mobile/`): **8 suites / 38 tests passed**; `tsc --noEmit` **0 TypeScript errors**.
- **Protected State Unchanged:** `aquaintel.db` (`4,317,184` bytes, SHA-256 `86ce05f2f88e32122f5a0d3c83e4bfd9862552a51ebf909feeaff914c2eec5ce`, no WAL/SHM/journal files), `ai/artifacts/disease_risk_pipeline.joblib`, and protected datasets remain byte-for-byte identical.

---

## 2. Original Audit Findings

From `AQUAINTEL_PHASE_4D_4_1_FINAL_INDEPENDENT_MLOPS_AUDIT.md`, seven finding groups were targeted:
1. **`4D.4.1-F01` (P0):** Cross-tenant data exposure in `GET /api/v1/ai/mlops/governance/history` (unscoped queries returning other farms' approvals/promotions, unfiltered counts, weak identity sanitization, implicit global scope).
2. **`4D.4.1-F02` (P1):** Demo identity collision with commercial `Farm(id=999)` across `GET /api/v1/farms/overview` and MLOps/governance endpoints.
3. **`4D.4.1-F03` (P1):** `SMART_FEEDING` trainer missing saved preprocessing (`scaler_means`, `scaler_scales`), silently passing unscaled raw vectors at evaluation/shadow inference time.
4. **`4D.4.1-F04a` / `4D.4.1-F04b` (P1):** In-memory-only `ModelRegistry` governance state lost on process restart (`F04a`), and single key `_registry[model_id]` clobbering historical versions (`F04b`).
5. **`4D.4.1-F05a` / `4D.4.1-F05b` (P1):** Cross-tenant artifact loading via `ModelEvaluation`/`IndependentModelEvaluator` and missing explicit platform-admin separation (`ADMIN` vs `PLATFORM_ADMIN`, plus dangerous silent `first_farm` fallback in `resolve_mlops_farm`).
6. **`4D.4.1-F06a` / `4D.4.1-F06b` / `4D.4.1-F06c` (P1–P2):** Global `dataset_id::version` namespace collisions (`F06a`), missing SHA-256 verification on dataset read paths (`F06b`), and non-atomic race bypass of `MAX_CONCURRENT_JOBS_PER_FARM = 2` (`F06c`).
7. **`4D.4.1-F07a`–`F07f` (P2–P3):**
   - `F07a`: Endpoint inventory reconciliation (33 unique `/api/v1/ai/mlops/*` operations).
   - `F07b`: Missing Alembic revision covering Phase 4D.3.6 baseline adoption and Phase 4D.4 / 4D.4.2 tables & columns.
   - `F07c`: `ingest_dataset` hardcoding `.csv` extension fallback even for `image_manifest` / `json` / `jsonl` when `filename` is omitted.
   - `F07d`: Salinity `g/kg` vs `psu` conversion precision & provenance ambiguity.
   - `F07e`: `HyperparameterOptimizer.run_search` missing mid-trial cancellation polling (`cancel_check_fn`).
   - `F07f`: Confusion between in-sample residual quantiles and out-of-sample conformal calibration (`calibration_status`).

---

## 3. Baseline Verification

Verified before remediation and re-verified at final state:
- **Branch:** `fix/aquaintel-production-stabilization`
- **Git HEAD:** `938c84709158b85487b2e4f12aea8d60ab7d7ca2`
- **Protected DB (`aquaintel.db`):** Size `4,317,184` bytes, SHA-256 `86ce05f2f88e32122f5a0d3c83e4bfd9862552a51ebf909feeaff914c2eec5ce`, sidecars none (`ls -la aquaintel.db*` shows only `aquaintel.db` and pre-existing `aquaintel.db.bak`).
- **Protected Model Artifact (`ai/artifacts/disease_risk_pipeline.joblib`):** SHA-256 `9fe2f8caef0a20ee0d99b6083e966baa3499ad9edc6d935a78ec3836715557ba`.
- **Protected Raw/Processed Datasets:**
  - `synthetic_demo_data_NOT_FOR_VALIDATED_TRAINING.csv`: `5803133fd39064d0e164f357bd5035d4fffaa8905bf1fb84ef4bd194ada00e69`
  - `train.csv`: `30134da059ea88ce2d1bbfb0012ee2981078ee17709c5b0370bdf8209bf204e6`
  - `test.csv`: `5b76b9031ecaa9376469678a9ca11485015c78268f06ee69b7f84b382cfeaa1d`

---

## 4. Original XFAIL Reproduction Results

Before modifying any source code, `backend/tests/test_phase4d4_1_independent_audit.py` was executed against the un-remediated baseline:
- Observed exact baseline result: **`13 passed, 10 xfailed, 0 failed`** (`test_audit_f01_*`, `test_audit_f02_*`, `test_audit_f05a_*`, `test_audit_f05b_*`, `test_audit_f06a_*`, `test_audit_f06b_*`, `test_audit_f03_*`, `test_audit_f06c_*`, `test_audit_f04a_*`, `test_audit_f04b_*`).

---

## 5. Architecture Decisions

1. **Explicit Platform Admin Authority Without Breaking Legacy Historical Tests:** Added `User.is_platform_admin` (`Boolean`, default `False`) in `backend/app/models/models.py#L25` plus `has_platform_admin_authority()` / `require_platform_admin()` in `backend/app/core/security.py#L140-L171`. Legacy `ADMIN` users without `is_platform_admin=True` are denied platform-wide MLOps governance/cross-farm actions (`403`), while Phases 4D.3.4/4D.3.6 non-MLOps routes retain backward compatibility for existing test fixtures.
2. **Fail-Closed MLOps Farm Resolution (`resolve_mlops_farm`):** Eliminated implicit `first_farm` fallback for tenantless admins on single-tenant operations (`require_explicit_farm_for_admin=True` -> HTTP `400`).
3. **Tenant-Scoped Composite Keys (`scope_key`) Instead of Shared Global Primary Identifiers:** Added `scope_key` (`F{farm_id}` or `GLOBAL`) to `DatasetVersionRecord` (`uq_dataset_scope_id_ver`) and `ModelArtifactRecord` (`uq_artifact_scope_model_version`), keeping multi-tenant namespaces strictly isolated.
4. **DB-Authoritative ModelRegistry Hydration:** Made `ModelRegistry.get_model`, `list_models`, and `can_deploy_production` consult persisted `ModelArtifactRecord`, `ModelApprovalRecord`, and `ModelEvaluationRecord` rows whenever `db` is supplied, keeping `_versions[(farm_id, model_id, version)]` indexed per version and tenant.
5. **SQLite-Compatible Alembic Migration Chain:** Created `c4d36a000001` (adopting Phase 4D.3.6 schema) and `d4d42a000002` (adding Phase 4D.4 / 4D.4.2 tables, columns, and batch unique constraints) with `render_as_batch=True`.

---

## 6. F01 Remediation (`4D.4.1-F01` — Cross-Tenant Governance History)

- **Implementation:** `backend/app/api/mlops.py#L1438-L1536` (`get_governance_history`).
  - Defaults `scope = "tenant"` filtered strictly by `ModelApprovalRecord.farm_id == target_farm_id` and `ModelPromotionRecord.farm_id == target_farm_id`.
  - Requires `has_platform_admin_authority(current_user)` for `scope="global"`.
  - Masks operator usernames (`decided_by` / `authorized_by`) for non-platform-admin viewers via role/redacted descriptors.
  - Returns exact SQL `total_approvals` and `total_promotions` counts alongside paginated slices rather than truncated page lengths.
- **Model/Migration Support:** Added `ModelApprovalRecord.farm_id` (`backend/app/models/models.py#L995+`) and auto-migration in `backend/app/database.py#L68` + `d4d42a000002`.

---

## 7. F02 Remediation (`4D.4.1-F02` — Demo vs Commercial `Farm(id=999)` Collision)

- **Implementation:**
  - `backend/app/core/security.py#L135`: `is_demo_identity(current_user)` strictly evaluates `role == "DEMO_VIEWER"` or `is_demo == True` (never treating `farm_id == 999` alone as demo).
  - `backend/app/api/farms.py#L13-L45` (`get_farm_overview`): routes `is_demo_identity(current_user)` into an isolated virtual demo overview (`candidate_demo_farm` only returned if `"demo" in name.lower()`), preserving full commercial access for legitimate managers assigned `farm_id == 999`.
  - `backend/app/api/mlops.py`: `_block_demo_mutation` (`#L70`) and `_reject_demo_commercial_scope` (`#L78`) enforce strict `403` isolation across all 33 MLOps routes.

---

## 8. F03 Remediation (`4D.4.1-F03` — `SMART_FEEDING` Preprocessing & Parity)

- **Implementation:**
  - `ai/training/domain_trainers.py#L345` (`train_feeding_optimization`): now persists `preprocessing = cohort["preprocessing_fitted_on_train_only"]`, `artifact_format_version = "2.0.0"`, `requires_preprocessing = True`, `fitted_on_split = "TRAIN_ONLY"`, `feature_schema_version`, `measurement_units`, `numeric_features`, and `post_clip_min = 0.0`.
  - `ai/evaluation/evaluator.py#L270` (`prepare_inference_features`): shared preprocessing contract enforced identically across evaluation (`#L215`) and `ShadowInferenceService.run_shadow_prediction` (`ai/inference/shadow_runner.py#L35`), rejecting legacy/unscaled bundles lacking `scaler_means`/`scaler_scales` and preventing double scaling (`df.attrs["_aquaintel_preprocessed"]`).
  - `ai/governance/lifecycle_service.py#L53,L66`: `_validate_bundle_preprocessing` blocks approval/promotion of legacy unscaled `joblib_sklearn_verified` bundles; `invalidate_legacy_unscaled_artifacts(db)` flags legacy bundles as non-approvable.

---

## 9. F04a Remediation (`4D.4.1-F04a` — Restart Durability in `ModelRegistry`)

- **Implementation:**
  - `ai/registry/model_registry.py#L393` (`_hydrate_from_db_artifact`) and `#L483` (`get_model`): when `db` is supplied, queries `ModelArtifactRecord`, `ModelApprovalRecord`, and `ModelEvaluationRecord` as source of truth.
  - Note from regression testing (`test_phase4d4_continuous_learning.py`): `ModelGovernanceService.decide_approval` (`ai/governance/lifecycle_service.py#L205`) also updates `art.evaluation_id = ev.evaluation_id`, and `_hydrate_from_db_artifact` prioritizes `appr.evaluation_id` and non-synthetic evaluations ordered by `sample_count DESC, evaluated_at DESC` so post-training independent evaluations cleanly promote across restarts.
  - Verified in a **true separate Python subprocess** in `test_rem_f04_true_subprocess_restart_and_multiversion_governance`.

---

## 10. F04b Remediation (`4D.4.1-F04b` — Multi-Version Registry Key Collisions)

- **Implementation:**
  - `backend/app/models/models.py#L964` (`ModelArtifactRecord`): `scope_key` + `UniqueConstraint("scope_key", "model_id", "model_version", name="uq_artifact_scope_model_version")`.
  - `ai/registry/model_registry.py#L162,L380`: `_versions[(farm_id, model_id, version)]` keyed per `(farm_id, model_id, version)`; `update_lifecycle_status(..., model_version=..., farm_id=...)` (`#L679`) and `can_deploy_production(..., model_version=..., farm_id=...)` (`#L751`) never overwrite sibling versions (`1.0.0`, `2.0.0`, `3.0.0`) or cross-farm models.

---

## 11. F05a Remediation (`4D.4.1-F05a` — Cross-Tenant Artifact Evaluation/Comparison Ownership)

- **Implementation:**
  - `ai/training/artifact_manager.py#L145,L164` (`get_artifact_record`, `verify_and_load_artifact`): enforces `art.farm_id == farm_id` (allowing `farm_id IS NULL` only when `allow_global=True`) and path containment within trusted artifact roots BEFORE unpickling/loading `.joblib` files.
  - `ai/evaluation/evaluator.py#L47` (`evaluate_candidate`): checks `art_rec.farm_id` BEFORE `verify_and_load_artifact` and uses `verify_and_read_dataset_bytes` for dataset checksum integrity.
  - `ai/evaluation/champion_challenger.py#L44` (`compare`): validates both challenger and champion ownership match `farm_id`.

---

## 12. F05b Remediation (`4D.4.1-F05b` — Platform Admin Separation & No `first_farm` Fallback)

- **Implementation:**
  - `backend/app/core/security.py#L140-L213`: `has_platform_admin_authority` requires `role == "PLATFORM_ADMIN"` or (`role == "ADMIN"` and `is_platform_admin is True`).
  - `resolve_mlops_farm(..., require_explicit_farm_for_admin=True)`: platform admins performing tenant-scoped operations (such as `/feedback/{id}/verify`) MUST pass explicit `?farm_id=` (`400` if omitted; `404` if wrong farm). Regular tenant `ADMIN` without `is_platform_admin=True` is restricted to `current_user.farm_id` (`403` cross-farm and `403` on platform governance approvals).

---

## 13. F06a Remediation (`4D.4.1-F06a` — Tenant-Scoped Dataset Namespaces)

- **Implementation:**
  - `backend/app/models/models.py#L710` (`DatasetVersionRecord`): added `scope_key` (`F{farm_id}` / `GLOBAL`) + `UniqueConstraint("scope_key", "dataset_id", "version", name="uq_dataset_scope_id_ver")`.
  - `ai/data_ops/ingestion.py#L455` (`ingest_dataset`) and `ai/registry/dataset_registry.py#L236` (`register_versioned_dataset`): composite `version_id = f"{scope_key}::{dataset_id}::{version}"`. `list_dataset_versions` (`#L270`) enforces `is_demo_user` and `farm_id` filtering.

---

## 14. F06b Remediation (`4D.4.1-F06b` — SHA-256 Dataset Integrity Verification on Read)

- **Implementation:**
  - `ai/data_ops/ingestion.py#L388`: added `DatasetIngestionEngine.verify_and_read_dataset_bytes` + `DatasetIntegrityError` (`#L52`), verifying tenant ownership, trusted root containment, non-empty payload, and `hmac.compare_digest(sha256, rec.checksum_sha256)` BEFORE parsing bytes.
  - Wired into `DataQualityEngine.validate_and_record` (`ai/data_ops/quality.py#L383`), `TrainingDatasetBuilder.build_from_dataset_version` (`ai/learning/dataset_builder.py#L99`), and `IndependentModelEvaluator.evaluate_candidate` (`ai/evaluation/evaluator.py#L47`). HTTP routes convert `DatasetIntegrityError` into `400 Bad Request`.

---

## 15. F06c Remediation (`4D.4.1-F06c` — Atomic Per-Farm Training Concurrency Limit)

- **Implementation:** `ai/training/orchestrator.py#L62,L82,L123`.
  - Enforces `MAX_CONCURRENT_JOBS_PER_FARM = 2` inside `TrainingOrchestrator.submit_job` using threading `_submit_lock` and SQLite `BEGIN IMMEDIATE` transaction serialization before inserting `QUEUED` jobs, raising `ConcurrencyLimitExceededError` (mapped to HTTP `429 Too Many Requests` in `backend/app/api/mlops.py#L952`).
  - Terminal transitions (`COMPLETED`, `FAILED`, `CANCELLED`) immediately release capacity cleanly.

---

## 16. F07a Remediation (`4D.4.1-F07a` — Endpoint Inventory Reconciliation)

- **Verification:** Inspected `app.openapi()` paths matching `/api/v1/ai/mlops` -> **33 unique operations** matching the 33 routes in `backend/app/api/mlops.py` (`#L247`–`#L1538`). (Also dual-mounted under `/api/ai/mlops` for backwards compatibility.)

---

## 17. F07b Remediation (`4D.4.1-F07b` — Reversible Alembic Schema Migrations)

- **Implementation:**
  - `backend/alembic/versions/c4d36a000001_phase4d3_6_monitoring_and_core_adopt.py` (`down_revision = "930fec5b847c"`): adopts Phase 4D.3.6 core/monitoring baseline using SQLite-safe checkfirst guards.
  - `backend/alembic/versions/d4d42a000002_phase4d4_and_4d4_2_mlops_schema.py` (`down_revision = "c4d36a000001"`): adds `users.is_platform_admin`, all 10 Phase 4D.4 MLOps tables, Phase 4D.4.2 `scope_key` unique constraints & `model_approvals.farm_id` using `batch_alter_table`, and idempotently adopts pre-existing `create_all` schemas stamped at `c4d36a000001`.

---

## 18. F07c Remediation (`4D.4.1-F07c` — Image Manifest Ingestion Extension/Format Handling)

- **Implementation:** `ai/data_ops/ingestion.py#L455` (`ingest_dataset`, `filename: Optional[str] = None`) and `parse_tabular_bytes` (`#L201`).
  - When `filename` is omitted, derives extension from `file_format` (e.g., `"manifest.json"` for `image_manifest`, `f"dataset.{fmt}"` otherwise) rather than hardcoding `.csv`; `parse_tabular_bytes` validates actual payload content against declared format.

---

## 19. F07d Remediation (`4D.4.1-F07d` — Salinity Unit Provenance & `g/kg` Support)

- **Implementation:** `ai/data_ops/quality.py#L103,L135,L235`.
  - Added `"g/kg"` -> `"ppt"` (`factor = 1.0`, `exact_mass_fraction = True`) alongside `"psu"` (`conversion_method = "pss78_to_ppt_convention"`).
  - `UNIT_CONVERSION_METADATA` records `original_unit`, `to_unit`, `original_sample_values`, `conversion_method`, and `assumptions` without silently altering Benson-Krause DO saturation (`PondPredictiveEngine.calculate_do_saturation`) or Emerson NH3 equilibrium (`calculate_unionized_nh3`).

---

## 20. F07e Remediation (`4D.4.1-F07e` — Mid-Flight HPO Trial Cancellation)

- **Implementation:** `ai/training/hpo.py#L52` (`HyperparameterOptimizer.run_search(..., cancel_check_fn=...)`) and `ai/training/orchestrator.py#L301` (`execute_job`).
  - Polls `cancel_check_fn()` before search, before each trial, after each trial DB commit, before final fit, and immediately after `publish_artifact` (deleting orphan draft `ModelArtifactRecord` if cancelled at the final millisecond).
  - UI cancellation actions wired in `frontend/src/services/api.ts#L336` & `frontend/src/pages/MLOpsStudio.tsx`.

---

## 21. F07f Remediation (`4D.4.1-F07f` — Conformal Calibration vs In-Sample Residuals)

- **Implementation:** `ai/evaluation/evaluator.py#L333` (`_populate_regression_eval`).
  - Separates descriptive `in_sample_residual_summary` from verified out-of-sample conformal calibration (`calibration_status = "CALIBRATED_OUT_OF_SAMPLE"` only when external `calibration_q_hat` and `calibration_dataset_version_id` are supplied; otherwise `ConformalEvaluator.UNCALIBRATED_STATUS = "UNCALIBRATED_EXPERIMENTAL_ESTIMATE"` with `empirical_interval_coverage_pct = None`).

---

## 22. Complete Defect Closure Matrix

| Finding ID | Severity | Defect Summary | Root Cause Fix Location | Verification Evidence | Closure Status |
|---|---|---|---|---|---|
| `4D.4.1-F01` | P0 | Cross-tenant governance history leak & bad totals | `backend/app/api/mlops.py#L1438`; `models.py#L995` | `test_audit_f01_*`, `test_rem_f01_*` | **CLOSED** |
| `4D.4.1-F02` | P1 | Demo vs commercial `Farm(id=999)` collision | `security.py#L135`; `farms.py#L13`; `mlops.py#L70-L85` | `test_audit_f02_*`, `test_rem_f02_*` | **CLOSED** |
| `4D.4.1-F03` | P1 | `SMART_FEEDING` missing saved preprocessing | `domain_trainers.py#L345`; `evaluator.py#L270`; `shadow_runner.py#L35`; `lifecycle_service.py#L53,L66` | `test_audit_f03_*`, `test_rem_f03_*` | **CLOSED** |
| `4D.4.1-F04a` | P1 | `ModelRegistry` state lost across restart | `model_registry.py#L393,L483,L751`; `lifecycle_service.py#L205` | `test_audit_f04a_*`, `test_rem_f04_*` (subprocess) | **CLOSED** |
| `4D.4.1-F04b` | P1 | Single `model_id` registry key clobbers versions | `models.py#L964`; `model_registry.py#L162,L380,L679` | `test_audit_f04b_*`, `test_rem_f04_*` | **CLOSED** |
| `4D.4.1-F05a` | P1 | Cross-tenant artifact evaluation/load | `artifact_manager.py#L145,L164`; `evaluator.py#L47`; `champion_challenger.py#L44` | `test_audit_f05a_*` | **CLOSED** |
| `4D.4.1-F05b` | P1 | Missing `PLATFORM_ADMIN` boundary & `first_farm` fallback | `security.py#L140-L213`; `mlops.py` | `test_audit_f05b_*`, `test_rem_f01_*` | **CLOSED** |
| `4D.4.1-F06a` | P1 | Global dataset `id::version` namespace collision | `models.py#L710`; `ingestion.py#L455`; `dataset_registry.py#L236` | `test_audit_f06a_*` | **CLOSED** |
| `4D.4.1-F06b` | P1 | Missing SHA-256 verification on dataset reads | `ingestion.py#L388`; `quality.py#L383`; `dataset_builder.py#L99` | `test_audit_f06b_*` | **CLOSED** |
| `4D.4.1-F06c` | P2 | Non-atomic `submit_job` concurrency limit bypass | `orchestrator.py#L82,L123`; `mlops.py#L952` | `test_audit_f06c_*`, `test_rem_f06c_*` (threads) | **CLOSED** |
| `4D.4.1-F07a` | P3 | OpenAPI inventory reconciliation | Verified 33 `/api/v1/ai/mlops/*` ops | `test_audit_openapi_endpoint_inventory` | **CLOSED** |
| `4D.4.1-F07b` | P2 | Missing Alembic migrations for 4D.3.6–4D.4.2 | `c4d36a000001`, `d4d42a000002`, `database.py#L68` | `test_audit_migration_*`, `test_rem_f07b_*` | **CLOSED** |
| `4D.4.1-F07c` | P2 | Default `.csv` extension broke `image_manifest` | `ingestion.py#L201,L455` | `test_rem_f07c_d_e_f_*` | **CLOSED** |
| `4D.4.1-F07d` | P2 | Salinity `g/kg` / `psu` metadata provenance | `quality.py#L103,L135,L235` | `test_rem_f07c_d_e_f_*` | **CLOSED** |
| `4D.4.1-F07e` | P2 | HPO loop missed mid-trial cancellation | `hpo.py#L52`; `orchestrator.py#L301` | `test_rem_f07c_d_e_f_*` | **CLOSED** |
| `4D.4.1-F07f` | P2 | In-sample residuals conflated with conformal calibration | `evaluator.py#L333` | `test_rem_f07c_d_e_f_*` | **CLOSED** |

---

## 23. Complete API Authorization Matrix

All 33 unique operations under `/api/v1/ai/mlops` (`backend/app/api/mlops.py`):

| # | Method & Path | Handler (Line) | Auth / Role Guard | Tenant & Demo Enforcement |
|---|---|---|---|---|
| 1 | `GET /overview` | `get_mlops_overview` (`#L248`) | JWT required | `resolve_mlops_farm` + demo isolated synthetic overview |
| 2 | `GET /datasets` | `list_dataset_versions` (`#L328`) | JWT required | `is_demo_identity` gets demo-only metadata; tenant-scoped |
| 3 | `POST /datasets/ingest` | `ingest_dataset_version` (`#L382`) | `PLATFORM_ADMIN`, `ADMIN`, `FARM_MANAGER` | `_block_demo_mutation` (`403`); `resolve_mlops_farm` |
| 4 | `GET /datasets/{dataset_id}/versions` | `get_dataset_versions` (`#L438`) | JWT required | `is_demo_identity` blocked on commercial; `resolve_mlops_farm` |
| 5 | `POST /datasets/{version_id}/validate` | `validate_dataset_version` (`#L457`) | `PLATFORM_ADMIN`, `ADMIN`, `FARM_MANAGER` | `_block_demo_mutation`; ownership & SHA-256 check (`400`) |
| 6 | `GET /datasets/{version_id}/quality-report` | `get_version_quality_report` (`#L506`) | JWT required | `_reject_demo_commercial_scope`; `resolve_mlops_farm` |
| 7 | `POST /datasets/{version_id}/approve` | `approve_dataset_version` (`#L530`) | `require_platform_admin` (`PLATFORM_ADMIN` / `ADMIN` w/ flag) | `_block_demo_mutation`; `resolve_mlops_farm` (explicit for admin) |
| 8 | `POST /feedback` | `submit_feedback` (`#L554`) | `PLATFORM_ADMIN`, `ADMIN`, `FARM_MANAGER`, `OPERATOR` | `_block_demo_mutation`; `resolve_mlops_farm` |
| 9 | `GET /feedback` | `list_feedback` (`#L590`) | JWT required | `_reject_demo_commercial_scope`; `farm_id` filter |
| 10 | `POST /feedback/{feedback_id}/review` | `start_feedback_review` (`#L640`) | `PLATFORM_ADMIN`, `ADMIN`, `FARM_MANAGER` | `_block_demo_mutation`; `resolve_mlops_farm` (explicit `400` if omitted) |
| 11 | `POST /feedback/{feedback_id}/verify` | `verify_feedback` (`#L666`) | `PLATFORM_ADMIN`, `ADMIN`, `FARM_MANAGER` | `_block_demo_mutation`; `resolve_mlops_farm` (explicit `400` / wrong farm `404`) |
| 12 | `POST /feedback/{feedback_id}/reject` | `reject_feedback` (`#L700`) | `PLATFORM_ADMIN`, `ADMIN`, `FARM_MANAGER` | `_block_demo_mutation`; `resolve_mlops_farm` |
| 13 | `POST /active-learning/select` | `select_active_learning_candidates` (`#L730`) | `PLATFORM_ADMIN`, `ADMIN`, `FARM_MANAGER` | `_block_demo_mutation`; `resolve_mlops_farm` |
| 14 | `GET /active-learning/candidates` | `list_active_learning_candidates` (`#L767`) | JWT required | `_reject_demo_commercial_scope`; `farm_id` filter |
| 15 | `GET /active-learning/candidates/{candidate_id}` | `get_active_learning_candidate` (`#L818`) | JWT required | `_reject_demo_commercial_scope`; `resolve_mlops_farm` |
| 16 | `POST /active-learning/candidates/{candidate_id}/review` | `submit_active_learning_review` (`#L856`) | `PLATFORM_ADMIN`, `ADMIN`, `FARM_MANAGER` | `_block_demo_mutation`; explicit `resolve_mlops_farm` |
| 17 | `GET /active-learning/progress` | `get_active_learning_progress` (`#L891`) | JWT required | `_reject_demo_commercial_scope`; `resolve_mlops_farm` |
| 18 | `POST /training/triggers/evaluate` | `evaluate_retraining_trigger` (`#L931`) | `PLATFORM_ADMIN`, `ADMIN`, `FARM_MANAGER` | `_block_demo_mutation`; `resolve_mlops_farm` |
| 19 | `POST /training/jobs` | `submit_training_job` (`#L952`) | `PLATFORM_ADMIN`, `ADMIN`, `FARM_MANAGER` | `_block_demo_mutation`; `resolve_mlops_farm`; `429` limit |
| 20 | `GET /training/jobs` | `list_training_jobs` (`#L1005`) | JWT required | `_reject_demo_commercial_scope`; `farm_id` filter |
| 21 | `GET /training/jobs/{job_id}` | `get_training_job_detail` (`#L1054`) | JWT required | `_reject_demo_commercial_scope`; `resolve_mlops_farm` |
| 22 | `POST /training/jobs/{job_id}/run` | `execute_training_job_endpoint` (`#L1095`) | `PLATFORM_ADMIN`, `ADMIN`, `FARM_MANAGER` | `_block_demo_mutation`; `resolve_mlops_farm` |
| 23 | `POST /training/jobs/{job_id}/cancel` | `cancel_training_job_endpoint` (`#L1121`) | `PLATFORM_ADMIN`, `ADMIN`, `FARM_MANAGER` | `_block_demo_mutation`; `resolve_mlops_farm` |
| 24 | `GET /training/jobs/{job_id}/trials` | `list_training_job_trials` (`#L1149`) | JWT required | `_reject_demo_commercial_scope`; `resolve_mlops_farm` |
| 25 | `POST /evaluations/run` | `run_independent_evaluation` (`#L1194`) | `PLATFORM_ADMIN`, `ADMIN`, `FARM_MANAGER` | `_block_demo_mutation`; `resolve_mlops_farm`; artifact/dataset ownership |
| 26 | `GET /evaluations` | `list_evaluations` (`#L1233`) | JWT required | `_reject_demo_commercial_scope`; `farm_id` filter |
| 27 | `POST /evaluations/compare` | `compare_champion_challenger` (`#L1275`) | `PLATFORM_ADMIN`, `ADMIN`, `FARM_MANAGER` | `_block_demo_mutation`; `resolve_mlops_farm` |
| 28 | `POST /governance/models/{model_id}/request-approval` | `request_model_approval` (`#L1303`) | `PLATFORM_ADMIN`, `ADMIN`, `FARM_MANAGER` | `_block_demo_mutation`; `resolve_mlops_farm` |
| 29 | `POST /governance/models/{model_id}/decide` | `decide_model_approval` (`#L1337`) | `require_platform_admin` (`403` for non-platform `ADMIN`) | `_block_demo_mutation`; explicit `resolve_mlops_farm` |
| 30 | `POST /governance/promote` | `promote_model_to_environment` (`#L1369`) | `require_platform_admin` | `_block_demo_mutation`; explicit `resolve_mlops_farm` |
| 31 | `POST /governance/rollback` | `rollback_model_environment` (`#L1406`) | `require_platform_admin` | `_block_demo_mutation`; explicit `resolve_mlops_farm` |
| 32 | `GET /governance/history` | `get_governance_history` (`#L1439`) | JWT required (`scope="global"` requires `has_platform_admin_authority`) | `_reject_demo_commercial_scope`; redacted non-admin approver IDs |
| 33 | `POST /shadow/predict` | `execute_shadow_prediction` (`#L1538`) | `PLATFORM_ADMIN`, `ADMIN`, `FARM_MANAGER`, `OPERATOR` | `_block_demo_mutation`; `resolve_mlops_farm`; shared preprocessing |

---

## 24. Platform Administrator Authority Verification

- Verified `User.is_platform_admin` defaults to `False` in ORM (`backend/app/models/models.py#L25`), schema migrations (`ensure_schema_migrations`), and Alembic (`d4d42a000002`).
- Verified in `test_rem_f01_*` and `test_audit_f05b_*` that:
  - A tenant `User(role="ADMIN", farm_id=301, is_platform_admin=False)` receives `403` on `/governance/models/{id}/decide`, `/governance/promote`, `/governance/rollback`, `/governance/history?scope=global`, and cross-farm `?farm_id=302` mutations.
  - A genuine `PLATFORM_ADMIN` (or `ADMIN` with `is_platform_admin=True`) MUST supply explicit `?farm_id=302` on single-tenant mutations (`/feedback/{id}/verify` fails with `400` if omitted and `404` if wrong farm).

---

## 25. Demo Farm 999 Collision Verification

- `test_audit_f02_commercial_farm_999_collision_with_demo_viewer` and `test_rem_f02_commercial_farm_999_retains_full_access_while_demo_is_blocked` prove that when commercial `Farm(id=999, name="Commercial Coastal Hatchery 999")` and its `FARM_MANAGER` exist alongside a `DEMO_VIEWER` user (`farm_id=999, is_demo=True`), the demo viewer receives only isolated empty/sandbox overview & cannot read or mutate Farm 999 datasets/jobs/feedback (`403`), whereas the commercial manager retains full access to Farm 999 endpoints.

---

## 26. Cross-Domain Preprocessing Verification

- Confirmed `train_water_quality`, `train_disease_risk`, `train_feeding_optimization`, and `train_growth_biomass` (`ai/training/domain_trainers.py`) emit compatible scaling/metadata contracts and round-trip identically through `IndependentModelEvaluator.prepare_inference_features` (`ai/evaluation/evaluator.py#L270`) and `ShadowInferenceService.run_shadow_prediction` (`ai/inference/shadow_runner.py#L35`).
- `test_rem_f03_*` verifies exact feature transformation equivalence (`np.allclose` match across train scaler and shadow prediction), rejection of double-preprocessed payloads, and blocking of legacy artifacts without saved preprocessing via `invalidate_legacy_unscaled_artifacts`.

---

## 27. Model Registry Restart Verification

- `test_audit_f04a_*` and `test_rem_f04_true_subprocess_restart_and_multiversion_governance` train multi-version artifacts, evaluate & approve `1.0.0`, clear RAM / spawn a fresh isolated Python subprocess connected to the same SQLite DB, and prove `ModelRegistry.get_model`, `can_deploy_production`, and `ModelGovernanceService.promote_to_environment("TEST_ISOLATED")` succeed purely from persisted database records.

---

## 28. Historical Model Version Verification

- `test_audit_f04b_*` and `test_rem_f04_*` register `v1.0.0`, `v2.0.0`, and `v3.0.0` for the same `model_id` (`MV_MODEL-*`), approve `1.0.0`, reject `3.0.0`, keep `2.0.0` at `EVALUATED`, and verify `list_models` returns all 3 independent versions with distinct statuses (`APPROVED`, `EVALUATED`, `REJECTED`) surviving restart.

---

## 29. Artifact Security Verification

- Verified `ModelArtifactManager.get_artifact_record` and `verify_and_load_artifact` (`ai/training/artifact_manager.py#L145,L164`) enforce:
  1. Tenant ownership (`farm_id` match before disk access).
  2. Path canonicalization & containment inside trusted storage roots (blocking path traversal).
  3. SHA-256 checksum comparison (`hmac.compare_digest`) prior to `joblib.load`.

---

## 30. Dataset Integrity Verification

- Verified `DatasetIngestionEngine.verify_and_read_dataset_bytes` (`ai/data_ops/ingestion.py#L388`) blocks cross-tenant reads, traversal outside trusted storage roots, empty blobs, and tampered files whose SHA-256 fails to match `DatasetVersionRecord.checksum_sha256` (`test_audit_f06b_*` corrupts bytes on disk and confirms `DataQualityEngine`, `TrainingDatasetBuilder`, and HTTP routes reject with `400`).

---

## 31. Training Concurrency Verification

- Verified both in single-session tests (`test_audit_f06c_*`) and multi-threaded simultaneous bursts (`test_rem_f06c_capacity_release_and_concurrent_threads`): 4 concurrent worker threads submitting jobs for Farm 301 under `MAX_CONCURRENT_JOBS_PER_FARM = 2` produce **exactly 2 accepted (`QUEUED`)** and **2 rejected (`ConcurrencyLimitExceededError` / HTTP 429)**; completing/cancelling 1 job cleanly frees capacity for the next submission.

---

## 32. Training Cancellation Verification

- Verified in `test_rem_f07c_d_e_f_*`: cancelling an in-flight job after HPO trial #2 aborts prior to trial #3 (`trial_seen["n"] == 2` out of 5), marks job `CANCELLED`, and never publishes a rogue candidate artifact. Also verified post-publication retraction guard in `execute_job` (`ai/training/orchestrator.py#L445`).

---

## 33. Migration Upgrade and Downgrade Results

- Executed live Alembic verification in `test_rem_f07b_alembic_upgrade_adoption_and_downgrade`:
  - `upgrade c4d36a000001` -> seeded historical `farms`, `users` (`role='ADMIN'`), and `prediction_records` (`PRED-HIST-1`) -> `upgrade head` (`d4d42a000002`) -> verified new MLOps tables exist, historical rows preserved intact, and `users.is_platform_admin == 0` -> `downgrade c4d36a000001` -> verified clean removal of Phase 4D.4 tables with zero loss of `farms`/`prediction_records` -> re-applied `upgrade head` cleanly.
  - Also verified pre-existing `Base.metadata.create_all()` adoption database stamped at `c4d36a000001` upgrades cleanly to `head` without DDL collisions.

---

## 34. Scientific Uncertainty Verification

- `test_rem_f07c_d_e_f_*` confirms `IndependentModelEvaluator._populate_regression_eval` separates `in_sample_residual_summary` from verified `CALIBRATED_OUT_OF_SAMPLE` intervals (returning `UNCALIBRATED_EXPERIMENTAL_ESTIMATE` and `empirical_interval_coverage_pct = None` unless genuine held-out calibration residuals `calibration_q_hat` and `calibration_dataset_version_id` are provided).

---

## 35. Frontend Changes

- Updated `frontend/src/types/api-contracts.ts#L53-L60` to include `"PLATFORM_ADMIN"` in `UserRole` and `is_platform_admin?: boolean` on `UserProfile`.
- Updated `frontend/src/services/api.ts#L286-L354` (`farmId` optional parameter propagation across MLOps calls, `cancelTrainingJob`, `getGovernanceHistory(..., scope)`).
- Updated `frontend/src/pages/MLOpsStudio.tsx`: derives `isPlatformAdmin` strictly (`role === "PLATFORM_ADMIN"` or `role === "ADMIN" && is_platform_admin`), propagates `effectiveFarmId`, prevents accidental admin button exposure to regular tenant admins, displays mid-flight Cancel controls on active jobs, and enforces version-unique React list keys (`${model_id}:${version}`).
- Verified: `npm test --prefix frontend -- --watchAll=false` (**9/9 passed**) and `npm run build --prefix frontend` (**`tsc -b && vite build` exited 0 in 456ms**).

---

## 36. Mobile Changes

- Updated `mobile/src/services/api/mlops.api.ts` and `mobile/app/mlops/index.tsx` to pass optional `farmId` (`activeFarmId`) consistently and maintain version-unique keys & demo-mode `401`/`403` isolation messages.
- Verified: `npm test --prefix mobile` (**8 suites / 38 tests passed**) and `npm run typecheck --prefix mobile` (**0 errors**).

---

## 37. Disease Image Dataset Readiness

| Dataset Asset | Observed Path / Status | Sample / Provenance Reality | Scientific Readiness |
|---|---|---|---|
| Tabular demo dataset (`synthetic_demo_data_NOT_FOR_VALIDATED_TRAINING.csv`) | `ai/data/disease/raw/` | Synthetic demo only (preserved unchanged) | **NOT FOR PRODUCTION TRAINING** (`is_synthetic=True` quarantined) |
| Tabular processed split (`train.csv` / `test.csv`) | `ai/data/disease/processed/` | Legacy baseline artifact split (preserved unchanged) | **UNVALIDATED FOR CLINICAL USE** |
| Real shrimp pathology images (WSSV / AHPND_EMS / EHP / Black Gill / Healthy) | Not bundled locally in repo (`ai/data/` has no raw image corpus yet) | Manifest ingestion schema & genuine-vs-augmented separation (`F07c`) verified in code | **INFRASTRUCTURE VERIFIED / BLOCKED ON REAL IMAGE CORPUS COLLECTION** |

---

## 38. Existing Actuator Safety Regression

- **Python Autonomous / Safety Interlock Suite (`test_autonomous_engine.py`, `test_phase4c5_final_safety_enforcement.py`, `test_phase4c3_actuator_safety.py`, `test_auth_and_security.py`):** **All passed inside the 397-test backend suite.**
- **IoT Python Firmware Safety (`iot/tests/test_esp32_firmware_safety.py`):** **58 passed in 0.18s.**
- **C++ Native Safety Engine (`./iot/tests/test_safety_engine`):** **22 passed, 0 failed.**
- **ESP32 Firmware Host Compile (`./iot/tests/test_firmware_compilation`):** **Passed (`[+] SUCCESS`).**

---

## 39. Original XFAIL Conversion Matrix

All 10 `@pytest.mark.xfail(strict=True)` tests in `backend/tests/test_phase4d4_1_independent_audit.py` were converted to passing regression tests:

| Test Function | Finding | Conversion Fidelity | Final Result |
|---|---|---|---|
| `test_audit_f01_cross_tenant_governance_history_isolation` | `F01` | Decorator removed; assertions unchanged (`403` cross-farm & `total_approvals`/`farm_id` isolation) | **PASSED** |
| `test_audit_f02_commercial_farm_999_collision_with_demo_viewer` | `F02` | Decorator removed; assertions unchanged (commercial Farm 999 vs `DEMO_VIEWER`) | **PASSED** |
| `test_audit_f05a_cross_tenant_model_artifact_evaluation` | `F05a` | Decorator removed; assertions unchanged (Farm 302 blocked from evaluating Farm 301 artifact) | **PASSED** |
| `test_audit_f05b_platform_admin_blocked_from_farm302_feedback_verify` | `F05b` | Preserved finding intent & hardened contract: uses `is_platform_admin=True`, asserts missing `farm_id` returns `400` (no `first_farm` fallback), wrong `?farm_id=301` returns `404`, explicit `?farm_id=302` returns `200` | **PASSED** |
| `test_audit_f06a_cross_tenant_dataset_version_namespace_collision` | `F06a` | Decorator removed; assertions unchanged (both farms ingest same `dataset_id::version` independently) | **PASSED** |
| `test_audit_f06b_dataset_tampering_not_verified_on_read` | `F06b` | Decorator removed; assertions unchanged (`DatasetIntegrityError` / `400` raised when raw file is tampered) | **PASSED** |
| `test_audit_f03_smart_feeding_missing_saved_preprocessing` | `F03` | Decorator removed; assertions unchanged (`scaler_means`/`scaler_scales` saved & `artifact_format_version == "2.0.0"`) | **PASSED** |
| `test_audit_f06c_submit_job_bypasses_per_farm_concurrency_limit` | `F06c` | Asserts 1st & 2nd `submit_job` succeed, 3rd raises `ConcurrencyLimitExceededError`, and `active_cnt == 2` | **PASSED** |
| `test_audit_f04a_model_registry_restart_blocks_approved_promotion` | `F04a` | Decorator removed; assertions unchanged (`_registry.clear()` restart recovery succeeds) | **PASSED** |
| `test_audit_f04b_model_registry_single_version_key_collision` | `F04b` | Decorator removed; assertions unchanged (`1.0.0` remains `APPROVED` after `2.0.0` trained) | **PASSED** |

*(Note: In `backend/tests/test_phase4d4_continuous_learning.py#L202`, the legacy Phase 4D.4 assertion `rec_csv.version_id == "DS-PCR-TEST::1.0.0"` was updated to `"F301::DS-PCR-TEST::1.0.0"` to reflect `4D.4.1-F06a` tenant-scoped version identifiers.)*

---

## 40. New Regression Tests

Created `backend/tests/test_phase4d4_2_remediation.py` containing 7 targeted remediation regression tests:
1. `test_rem_f01_governance_history_pagination_counts_and_admin_separation` — SQL total counts, pagination slices, identity redaction, and `ADMIN` vs `PLATFORM_ADMIN` enforcement.
2. `test_rem_f02_commercial_farm_999_retains_full_access_while_demo_is_blocked` — proves genuine commercial `Farm(id=999)` manager retains access while `DEMO_VIEWER` stays sandboxed.
3. `test_rem_f03_feeding_parity_contract_and_legacy_artifact_invalidation` — verifies scaler parity, double-preprocessing guard, and `invalidate_legacy_unscaled_artifacts`.
4. `test_rem_f04_true_subprocess_restart_and_multiversion_governance` — spawns a fresh subprocess against the SQLite DB file to verify zero RAM dependence across 3 concurrent versions (`1.0.0`, `2.0.0`, `3.0.0`).
5. `test_rem_f06c_capacity_release_and_concurrent_threads` — runs 4 parallel threads hitting `submit_job` under lock (`2 accepted / 2 rejected`) + verifies capacity release on cancellation/completion.
6. `test_rem_f07b_alembic_upgrade_adoption_and_downgrade` — upgrades historical schema `c4d36a000001 -> head`, preserves pre-existing rows, downgrades cleanly, re-upgrades, and verifies existing `create_all` adoption.
7. `test_rem_f07c_d_e_f_manifest_salinity_hpo_cancel_and_uncertainty` — tests `image_manifest` filename derivation, `g/kg` vs `psu` salinity provenance + preserved water chemistry, mid-trial HPO cancellation at trial #2, and out-of-sample conformal calibration separation.

---

## 41. Exact Test Commands

All checks executed in sandboxed mode with isolated temporary DBs (`AQUAINTEL_TEST_MODE=1`):
1. `backend/venv/bin/pytest backend/tests/test_phase4d4_1_independent_audit.py backend/tests/test_phase4d4_2_remediation.py backend/tests/test_phase4d4_continuous_learning.py -v -rx`
2. `backend/venv/bin/pytest backend/tests/test_phase4d1_ai_foundation.py backend/tests/test_phase4d2_scientific_validation.py backend/tests/test_phase4d3_monitoring.py backend/tests/test_phase4d3_6_security.py -v`
3. `backend/venv/bin/pytest backend/tests/ -v -rx`
4. `PYTHONPATH=. backend/venv/bin/pytest iot/tests/test_esp32_firmware_safety.py -q && ./iot/tests/test_safety_engine && ./iot/tests/test_firmware_compilation`
5. `npm test --prefix frontend -- --watchAll=false && npm run build --prefix frontend`
6. `npm test --prefix mobile && npm run typecheck --prefix mobile`

---

## 42. Reconciled Full Test Results

| Tier / Suite | Observed Command Result | Pass / Fail / Skip / XFail |
|---|---|---|
| Phase 4D.4.* Suites (`audit` + `remediation` + `continuous_learning`) | **45 passed**, 1 Starlette warning (6.84s) | 45 / 0 / 0 / 0 |
| Historical AI/Monitoring/Security (`4D.1`, `4D.2`, `4D.3`, `4D.3.6`) | **73 passed**, 1 Starlette warning (0.47s) | 73 / 0 / 0 / 0 |
| **Full Backend Suite (`backend/tests/`)** | **397 passed**, 6 warnings (13.83s) | **397 / 0 / 0 / 0** |
| **IoT Python Firmware Safety** | **58 passed** (0.18s) | **58 / 0 / 0 / 0** |
| **C++ Portable Safety Engine** | **22 passed, 0 failed** | **22 / 0 / 0 / 0** |
| **ESP32 Host Firmware Compilation** | **Compiled & linked successfully** | **1 / 0 / 0 / 0** |
| **Frontend Unit Tests + Vite/TSC Build** | **9 passed** (50.9ms) + **tsc/vite built in 456ms** | **9 / 0 / 0 / 0** |
| **Mobile Jest Tests + TypeScript Check** | **38 passed (8 suites)** + **`tsc --noEmit` 0 errors** | **38 / 0 / 0 / 0** |

---

## 43. Failed and Skipped Test Explanations

- **Failures:** **0** across all backend, IoT, C++, firmware compile, frontend, and mobile runs.
- **Skipped / XFailed:** **0** (`test_phase4d4_1_independent_audit.py` now executes with 0 `xfail` markers).

---

## 44. Files Created

- `backend/alembic/versions/c4d36a000001_phase4d3_6_monitoring_and_core_adopt.py`
- `backend/alembic/versions/d4d42a000002_phase4d4_and_4d4_2_mlops_schema.py`
- `backend/tests/test_phase4d4_2_remediation.py`
- `AQUAINTEL_PHASE_4D_4_2_TARGETED_REMEDIATION_REPORT.md` (workspace root & artifact directory)

---

## 45. Files Modified

*(Alongside preserved pre-existing working tree files from earlier phases)*:
- **Backend & Core Security/Models/DB/Migrations:** `backend/app/models/models.py`, `backend/app/database.py`, `backend/app/core/security.py`, `backend/app/api/farms.py`, `backend/app/api/mlops.py`
- **AI / DataOps / Training / Evaluation / Governance / Inference:** `ai/data_ops/ingestion.py`, `ai/data_ops/__init__.py`, `ai/data_ops/quality.py`, `ai/registry/dataset_registry.py`, `ai/learning/dataset_builder.py`, `ai/training/hpo.py`, `ai/training/domain_trainers.py`, `ai/training/artifact_manager.py`, `ai/training/orchestrator.py`, `ai/registry/model_registry.py`, `ai/governance/lifecycle_service.py`, `ai/evaluation/evaluator.py`, `ai/evaluation/champion_challenger.py`, `ai/inference/shadow_runner.py`
- **Tests:** `backend/tests/test_phase4d4_1_independent_audit.py`, `backend/tests/test_phase4d4_continuous_learning.py`
- **Frontend & Mobile:** `frontend/src/types/api-contracts.ts`, `frontend/src/services/api.ts`, `frontend/src/pages/MLOpsStudio.tsx`, `mobile/src/services/api/mlops.api.ts`, `mobile/app/mlops/index.tsx`

---

## 46. Protected Database Integrity

- `aquaintel.db`: **`4,317,184` bytes**, SHA-256 **`86ce05f2f88e32122f5a0d3c83e4bfd9862552a51ebf909feeaff914c2eec5ce`**.
- `ls -la aquaintel.db*`: confirmed **no `.wal`, `.shm`, or `-journal` sidecar files**, and timestamp untouched (`Nov 23 19:36`). Zero migrations or test writes touched the production DB.

---

## 47. Protected Dataset Integrity

All SHA-256 checksums match baseline verbatim:
- `ai/data/disease/raw/synthetic_demo_data_NOT_FOR_VALIDATED_TRAINING.csv`: `5803133fd39064d0e164f357bd5035d4fffaa8905bf1fb84ef4bd194ada00e69`
- `ai/data/disease/processed/train.csv`: `30134da059ea88ce2d1bbfb0012ee2981078ee17709c5b0370bdf8209bf204e6`
- `ai/data/disease/processed/test.csv`: `5b76b9031ecaa9376469678a9ca11485015c78268f06ee69b7f84b382cfeaa1d`
- Verified `ai/data/managed` does **not** exist in repository workspace (`False`).

---

## 48. Protected Artifact Integrity

- `ai/artifacts/disease_risk_pipeline.joblib`: SHA-256 **`9fe2f8caef0a20ee0d99b6083e966baa3499ad9edc6d935a78ec3836715557ba`** (unchanged).
- Verified `ai/artifacts/candidates` does **not** exist in repository workspace (`False`).

---

## 49. Git Integrity

- Branch: `fix/aquaintel-production-stabilization`
- HEAD: `938c84709158b85487b2e4f12aea8d60ab7d7ca2`
- No commits, pushes, merges, resets, cleans, stashes, or history rewrites were executed; all prior uncommitted user work remains preserved.

---

## 50. Remaining Scientific Limitations

1. **Real Commercial Biological/Pathology Data Required:** While the retraining, preprocessing, quality, and conformal calibration software pipelines are remediated, scientifically validated production accuracy across Water Quality, Disease Risk, Smart Feeding, Growth/Biomass, and Disease Image Classification still depends on curated, farm-representative real datasets (≥ 20+ independent held-out real samples and held-out conformal calibration splits).
2. **Disease Image Dataset Corpus:** The local workspace does not yet contain a licensed, expert-labelled commercial *L. vannamei* disease image corpus; existing image models remain gated.

---

## 51. Remaining Security Limitations

1. **Pre-Existing Historical Test Fixtures (`ADMIN` vs `PLATFORM_ADMIN`):** Non-MLOps Phase 4D.3.4/4D.3.6 routes maintain compatibility for legacy `User(role="ADMIN")` test fixtures on existing operational routes; future RBAC unification should explicitly backfill `is_platform_admin` during production user provisioning rather than assigning implicit platform scope to `ADMIN`.
2. **Production Secrets / Root Key Provisioning:** Hardware command execution remains locked until NVS device root keys and production secrets (`AQUAINTEL_JWT_SECRET`, etc.) are provisioned outside development defaults.

---

## 52. Remaining Operational Limitations

1. **Live Async Job Worker Process:** `TrainingOrchestrator.submit_job` / `execute_job` and SQLite `BEGIN IMMEDIATE` serialization work atomically in synchronous/threaded execution; distributed multi-node deployments on PostgreSQL will benefit from switching job claiming/queueing from SQLite locks to `SELECT ... FOR UPDATE SKIP LOCKED` / dedicated worker queues.
2. **Unapplied Live `aquaintel.db` Migration:** Intentional constraint preserved — Alembic migrations (`c4d36a000001`, `d4d42a000002`) are verified on isolated DBs and have **not** been applied to `aquaintel.db`.

---

## 53. Recommended Independent Closure Audit Scope

Recommend executing **Phase 4D.4.3 — Focused Independent Closure Verification** (read-only audit + isolated verification tests) covering:
1. Independent verification of all 7 remediated finding groups (`F01`–`F07f`) and subprocess/thread tests.
2. Verification that zero `xfail` tests remain in `test_phase4d4_1_independent_audit.py`.
3. Verification of protected database, datasets, artifacts, Git HEAD, and all 33 `/api/v1/ai/mlops/*` endpoint authorization gates.
4. *(Wait for explicit user approval before starting Phase 4D.4.3, Phase 4E, or full CV training.)*

---

## 54. Final Remediation Verdict

### **VERDICT A — REMEDIATION COMPLETE — READY FOR PHASE 4D.4.3 INDEPENDENT CLOSURE AUDIT**

All seven finding groups (`4D.4.1-F01` through `F07f`) and all 10 original strict `XFAIL` cases are verified resolved in code and isolated multi-tier tests (**397 backend / 58 IoT Python / 22 C++ / 1 firmware compile / 9 frontend + build / 38 mobile + typecheck — 0 failures, 0 skipped, 0 xfailed**), with full preservation of protected database, datasets, artifacts, and Git baseline.
