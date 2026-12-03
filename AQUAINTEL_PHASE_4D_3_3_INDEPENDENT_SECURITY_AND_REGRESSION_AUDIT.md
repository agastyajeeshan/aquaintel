# AQUAINTEL — PHASE 4D.3.3: INDEPENDENT SECURITY, PERSISTENCE, TENANT ISOLATION & REGRESSION AUDIT
## COMPREHENSIVE INDEPENDENT AUDIT REPORT

**Project:** AquaIntel — Intelligent Prawn Aquaculture Management  
**Target Species:** *Litopenaeus vannamei* (Pacific White Shrimp)  
**Repository:** `https://github.com/agastyajeeshan/aquaintel.git`  
**Git Branch:** `fix/aquaintel-production-stabilization`  
**Git HEAD Commit:** `938c84709158b85487b2e4f12aea8d60ab7d7ca2`  
**Phase:** 4D.3.3 — Independent Security, Persistence, Tenant Isolation and Regression Audit  
**Audit Status:** **CONDITIONALLY VALIDATED FOR SOFTWARE-ONLY DEVELOPMENT (READ-ONLY AUDIT)**  
**Audit Date:** November 30, 2026  

---

## 1. EXECUTIVE SUMMARY & BASELINE INTEGRITY

### 1.1 Scope and Objective
This audit report constitutes an independent, strictly **READ-ONLY** security, architectural, data persistence, multi-tenant isolation, and multi-tier regression audit of AquaIntel following the completion of Phase 4D.3.2. 

The primary objectives were:
1. Independently verify the operational and architectural resolution of all seven Phase 4D.3.1 audit findings (F-01 through F-07).
2. Conduct a deep-dive security review of raw exception exposure (`persistence_error: str(e)`), authentication defaults, and Demo Mode boundary enforcement.
3. Verify farm and pond tenant isolation across all inference, prediction, and monitoring endpoints.
4. Audit the durability, rehydration, and tenancy scope of `ModelMonitoringSnapshot` and `ModelRegistry`.
5. Audit observation matching and query execution in `PerformanceEvaluator.evaluate_feeding_consumption`.
6. Empirically verify SQLite timezone storage compatibility and datetime math safety.
7. Reconcile the backend regression test count discrepancy reported in Phase 4D.3.2.
8. Execute all multi-tier test suites (Backend, IoT/Edge, Embedded C++, Frontend, Mobile) in isolated environments without modifying production data.

### 1.2 Baseline Verification & Invariant Proof

Prior to and during the execution of all audit commands, the repository state and production database were continuously verified:

| Metric | Target Reference Value | Actual Measured Value | Status |
| :--- | :--- | :--- | :--- |
| **Git Branch** | `fix/aquaintel-production-stabilization` | `fix/aquaintel-production-stabilization` | **MATCH** |
| **Git HEAD Commit** | `938c84709158b85487b2e4f12aea8d60ab7d7ca2` | `938c84709158b85487b2e4f12aea8d60ab7d7ca2` | **MATCH** |
| **Production Database** | `./aquaintel.db` | `./aquaintel.db` | **MATCH** |
| **Database SHA-256** | `86ce05f2f88e32122f5a0d3c83e4bfd9862552a51ebf909feeaff914c2eec5ce` | `86ce05f2f88e32122f5a0d3c83e4bfd9862552a51ebf909feeaff914c2eec5ce` | **BITWISE INVARIANT PRESERVED** |
| **Working Tree Policy** | Preserve uncommitted changes; no git commit/push/clean/stash | Untracked test suites & prior phase reports intact | **STRICTLY PRESERVED** |
| **Hardware Boundary** | Software-Only Mode (Zero Physical Hardware) | Software simulation & host compilation only | **COMPLIANT** |

---

## 2. INDEPENDENT VERIFICATION OF PHASE 4D.3.2 REMEDIATIONS (F-01 THROUGH F-07)

Each of the seven remediations reported in Phase 4D.3.2 was independently re-evaluated through static source-code analysis and dynamic test execution:

| Finding ID | Title & Severity | Target Files | Verification Method | Independent Verdict |
| :--- | :--- | :--- | :--- | :--- |
| **F-01** | Prediction Persistence Reliability & Error Propagation (P1) | `backend/app/api/ai.py` | Source code inspection + Mock failure test | **VERIFIED RESOLVED** |
| **F-02** | Database Transaction Rollback Safety (P2) | `ai/monitoring/prediction_store.py`<br>`ai/monitoring/drift_detector.py`<br>`ai/monitoring/observation_matcher.py` | Source code inspection + Commit deadlock test | **VERIFIED RESOLVED** |
| **F-03** | API Authentication & Farm-Level Authorization (P2) | `backend/app/core/security.py`<br>`backend/app/api/ai.py` | Endpoint inspection + 401/403/404 security test | **VERIFIED RESOLVED** |
| **F-04** | Hardcoded `farm_id = 1` Fallback Elimination (P2) | `backend/app/models/models.py`<br>`ai/domains/*.py`<br>`ai/monitoring/*.py`<br>`backend/app/api/ai.py` | Source code inspection + Cross-farm isolation test | **VERIFIED RESOLVED** |
| **F-05** | Durable Monitoring State Persistence Across Restarts (P2) | `backend/app/models/models.py`<br>`backend/app/database.py`<br>`ai/registry/model_registry.py`<br>`backend/app/api/ai.py` | Memory wipe + DB rehydration test | **VERIFIED RESOLVED** |
| **F-06** | Feeding Evaluation $N+1$ Query Elimination (P3) | `ai/monitoring/performance_evaluator.py` | SQL cursor execute event listener query count | **VERIFIED RESOLVED** |
| **F-07** | Deprecated `datetime.utcnow()` Elimination (P3) | `backend/app/models/models.py`<br>`backend/app/core/*.py`<br>`backend/app/api/*.py`<br>`backend/app/seed_data.py` | Grep analysis + Pytest deprecation warning check | **VERIFIED RESOLVED** |

### Detailed Verification Evidence for F-01 through F-07

1. **F-01 (Persistence Reliability):**
   - Bare `except Exception: pass` blocks have been completely removed from `backend/app/api/ai.py`.
   - Responses now include `persisted: True/False`, `prediction_id` (real ID on success, strictly `None` on failure), and `persistence_error`.
   - When `persist_mandatory: True`, persistence failure cleanly raises HTTP 500 with logging via `logger.error(..., exc_info=True)`.
   - Verified via `TestFinding01PersistenceReliability` (3 passed).

2. **F-02 (Rollback Safety):**
   - All `db.commit()` operations across `PredictionStore`, `ObservationMatcher`, and `DriftDetector` are wrapped in `try...commit...except: db.rollback(); raise`.
   - Verified via `TestFinding02TransactionRollbackSafety` that database lock and deadlock exceptions trigger `db.rollback()` and preserve session usability for subsequent queries (2 passed).

3. **F-03 (Authentication & Farm Authorization):**
   - All AI prediction and monitoring endpoints now require `current_user: User = Depends(get_current_active_user)`.
   - `resolve_and_verify_farm` enforces tenant boundaries:
     - Requesting another farm's data raises HTTP 403 Forbidden.
     - Requesting an unowned pond raises HTTP 404 Not Found (preventing tenant cross-enumeration).
     - When `DEMO_MODE=False`, missing tokens reject with HTTP 401 Unauthorized.
   - Verified via `TestFinding03AuthAndTenancyAuthorization` (4 passed).

4. **F-04 (Multi-Farm Tenancy Isolation):**
   - Default `farm_id = 1` removed from `PredictionRecord`, `PredictionObservationMatch`, and `ModelDriftLog` models.
   - `PredictionStore.persist_envelope` explicitly validates pond-farm ownership, raising `ValueError("Tenant isolation breach...")` on mismatch.
   - Domain services (`WaterQualityIntelligenceService`, `SmartFeedingIntelligenceService`, `GrowthBiomassAnalyticsService`, `DiseaseIntelligenceService`) now accept `farm_id` and propagate it into `PredictionEnvelope`.
   - Verified via `TestFinding04MultiFarmTenancy` (2 passed).

5. **F-05 (Durable Monitoring State Across Restarts):**
   - `ModelMonitoringSnapshot` table successfully created in `models.py` with indexed migrations in `database.py`.
   - `ModelRegistry.update_monitoring` commits snapshots to SQLite; `ModelRegistry.get_model` and `sync_from_db` rehydrate `latest_performance`, `active_drift_alerts`, and `monitoring_status` after memory wipes.
   - `ModelRegistry.can_deploy_production()` strictly blocks synthetic models regardless of snapshot metrics.
   - Verified via `TestFinding05DurableMonitoringState` (2 passed).

6. **F-06 (N+1 Elimination):**
   - In `PerformanceEvaluator.evaluate_feeding_consumption`, the loop over recommendations no longer executes per-iteration queries.
   - A single bulk query `FeedingLog.pond_id.in_(rec_pond_ids)` retrieves all logs in the date window, indexed in-memory by `(pond_id, date)` for $O(1)$ lookups.
   - Verified via SQL cursor execution hooks: query count dropped from $1 + N$ to $\le 2$ queries.
   - Verified via `TestFinding06FeedingEvaluationOptimization` (1 passed).

7. **F-07 (UTC Timezone Awareness):**
   - Zero occurrences of `datetime.utcnow()` remain in `backend/app/` source code.
   - Replaced by `utc_now()` helper returning `datetime.now(timezone.utc)`.
   - Verified via `TestFinding07TimezoneAwareDatetimes` (2 passed) and zero deprecation warnings during full test execution.

---

## 3. DEEP-DIVE SECURITY & ARCHITECTURAL AUDIT FINDINGS

While all Phase 4D.3.1 remediation goals have been successfully implemented, this Phase 4D.3.3 deep-dive audit identified **five new findings** across exception disclosure, deployment authentication, registry tenancy scope, feeding aggregation, and SQLite datetime typing:

### Finding 4D.3.3-01 [Severity P2] — Information Disclosure via Raw Database Exceptions
- **Location:** `backend/app/api/ai.py` (lines 409, 415, 605, 611, 658, 664, 711, 717).
- **Vulnerability Mechanism:**
  When a persistence error occurs, the endpoint captures `persistence_err = str(e)` and returns it directly in the HTTP JSON response payload (`res["persistence_error"]`) or in the HTTP 500 error detail (`f"Mandatory prediction persistence failed: {str(e)}"`).
- **Security Impact:**
  Under SQLAlchemy, `str(e)` on a `DBAPIError` (such as `IntegrityError` or `OperationalError`) discloses raw database driver details:
  ```text
  (sqlite3.IntegrityError) NOT NULL constraint failed: prediction_records.prediction_type
  [SQL: INSERT INTO prediction_records (prediction_id, farm_id, ...) VALUES (?, ?, ...)]
  [parameters: ('PRED-123', 1, 1, ...)]
  (Background on this error at: https://sqlalche.me/e/21/gkpj)
  ```
  This violates **CWE-209 (Information Exposure Through an Error Message)** and **OWASP API Security Top 10 (API8: Security Misconfiguration)**, leaking table names, column constraints, SQL syntax, and internal data structures to external clients.
- **Recommended Remediation (Phase 4D.4):**
  Sanitize the client-facing error message: return a standardized error code (e.g. `res["persistence_error"] = "STORAGE_ERROR"` or a sanitized description `"Prediction persistence failed due to internal storage constraint."`). Preserve the detailed `str(e)` and traceback strictly in server-side logs via `logger.error(..., exc_info=True)`.

---

### Finding 4D.3.3-02 [Severity P2] — Default `DEMO_MODE=True` Bypasses Authentication in Production Deployments
- **Location:** `backend/app/config.py` (line 57) and `backend/app/core/security.py` (lines 67–72).
- **Vulnerability Mechanism:**
  `DEMO_MODE: bool = True` is hardcoded as default in `Settings`. In `backend/app/core/security.py`:
  ```python
  if settings.DEMO_MODE:
      admin_user = db.query(User).filter(User.username == "admin").first()
      if admin_user:
          return admin_user
  ```
  If an incoming HTTP request lacks an Authorization header, `get_current_user` silently authenticates the request as user `"admin"` with role `"ADMIN"`.
- **Security Impact:**
  In any deployment where the environment variable `DEMO_MODE=False` is omitted or misconfigured, any unauthenticated network caller automatically receives full `ADMIN` role access, allowing them to access, modify, or query predictions across all farm tenants and ponds via `resolve_and_verify_farm`.
- **Recommended Remediation (Phase 4D.4):**
  1. Default `DEMO_MODE` to `False` in production profiles or check `ENVIRONMENT != "production"`.
  2. Emit an immediate critical startup warning log whenever `DEMO_MODE=True` is detected.
  3. Prohibit `DEMO_MODE` from granting `ADMIN` privileges; if zero-friction exploration is needed, constrain default demo users to a sandboxed demo farm tenant with read-only roles.

---

### Finding 4D.3.3-03 [Severity P3] — Central `ModelRegistry` Lacks Farm-Scoped Snapshot Hydration
- **Location:** `ai/registry/model_registry.py` (lines 406–417) and `backend/app/models/models.py` (line 694).
- **Vulnerability Mechanism:**
  While `ModelMonitoringSnapshot` includes a `farm_id` column, `ModelRegistry.sync_from_db()` hydrates the central in-memory `ModelMetadata` without filtering by `farm_id`:
  ```python
  latest_snap = db.query(ModelMonitoringSnapshot).filter(
      ModelMonitoringSnapshot.model_id == m.model_id,
      ModelMonitoringSnapshot.model_version == m.version,
  ).order_by(desc(ModelMonitoringSnapshot.executed_at)).first()
  ```
  `ModelRegistry._registry` is a global class-level dictionary.
- **Architectural Impact:**
  If Farm 2 executes model drift detection and records high drift (or alerts) into `ModelMonitoringSnapshot`, a subsequent call by Farm 1 to `/api/v1/ai/models/registry` will display Farm 2's drift alerts and performance metrics on Farm 1's model dashboard.
- **Recommended Remediation (Phase 4D.4):**
  Support optional `farm_id` filtering in `ModelRegistry.get_model(model_id, db=db, farm_id=farm_id)` and `sync_from_db(db, farm_id=farm_id)`, or clearly separate global model benchmark metrics from tenant-specific operational monitoring snapshots in the API contract.

---

### Finding 4D.3.3-04 [Severity P3] — Feeding Consumption Evaluator Under-Counts Multi-Batch Feed Quantities
- **Location:** `ai/monitoring/performance_evaluator.py` (lines 423–427).
- **Vulnerability Mechanism:**
  In `PerformanceEvaluator.evaluate_feeding_consumption`, feeding logs are indexed by calendar date:
  ```python
  logs_by_pond_date: Dict[Tuple[int, Any], FeedingLog] = {}
  for flog in feeding_logs:
      k = (flog.pond_id, flog.timestamp.date())
      if k not in logs_by_pond_date:
          logs_by_pond_date[k] = flog
  ```
- **Domain Impact:**
  Smart feeding recommendations (`recommended_feed_kg`) represent the **total daily feed quota** (e.g. 40.0 kg/day). In shrimp aquaculture, feeding is dispensed across 4–6 batches per day (e.g. 10.0 kg per batch recorded in individual `FeedingLog` rows).
  Because the dictionary key check `if k not in logs_by_pond_date` captures only the first `FeedingLog` encountered on that date, `actual_kg` evaluates to 10.0 kg instead of the day's total 40.0 kg. This introduces an artificial perceived deficit of -30.0 kg (-75% deviation), skewing feeding compliance metrics.
- **Recommended Remediation (Phase 4D.4):**
  Aggregate the total dispensed feed across all completed batches for each pond on that date:
  ```python
  daily_totals: Dict[Tuple[int, Any], float] = defaultdict(float)
  for flog in feeding_logs:
      if flog.status == "COMPLETED":
          daily_totals[(flog.pond_id, flog.timestamp.date())] += float(flog.amount_kg)
  ```

---

### Finding 4D.3.3-05 [Severity P3] — SQLite Naive Datetime Rehydration Subtraction Risk
- **Location:** `backend/app/models/models.py` (all `DateTime` columns) and `ai/monitoring/observation_matcher.py` (lines 136–138).
- **Vulnerability Mechanism:**
  SQLite does not possess a native timezone-aware timestamp type; SQLAlchemy stores aware datetimes as naive ISO strings (stripping offset). When queried back into Python, SQLAlchemy returns **naive datetimes** (`tzinfo=None`).
  If Python code attempts direct arithmetic between `datetime.now(timezone.utc)` (aware) and a database-fetched naive timestamp without prior conversion, Python raises:
  `TypeError: can't subtract offset-naive and offset-aware datetimes`.
- **Current Status:**
  `ObservationMatcher`, `AerationController`, and `WaterQualityIntelligenceService` currently implement defensive `.replace(tzinfo=timezone.utc)` guards, preventing runtime crashes. However, this relies on individual developer discipline.
- **Recommended Remediation (Phase 4D.4):**
  Implement an application-wide custom SQLAlchemy `TypeDecorator(DateTime)` (e.g. `UTCDateTime`) that automatically attaches `timezone.utc` upon loading from SQLite.

---

## 4. RECONCILIATION OF BACKEND TEST COUNT DISCREPANCY

During Phase 4D.3.2, the execution summary reported:
`260 passed, 49 deselected, 0 failed in 6.26s` from a total of 309 collected items.

### Root Cause Analysis of Deselection
Inspection of the Phase 4D.3.2 shell command revealed:
```bash
backend/venv/bin/pytest backend/tests/ -k "not test_notifications and not test_climate_adaptation and not test_phase4a"
```
The `-k` expression deselected:
1. `backend/tests/test_notifications.py`: 4 tests
2. `backend/tests/test_climate_adaptation.py`: 14 tests
3. `backend/tests/test_phase4a_data_integrity.py`: 11 tests
4. `backend/tests/test_phase4a1_isolation_and_safety.py`: 20 tests
**Total deselected tests:** $4 + 14 + 11 + 20 = 49$ tests.

### Independent Verification Run (Zero Deselections)
The entire test suite was executed without any `-k` filtering:
```bash
backend/venv/bin/pytest backend/tests/
```
**Execution Output:**
```text
======================= 309 passed, 6 warnings in 6.90s ========================
```
- **Result:** **All 309 tests passed with 0 failures**.
- The 49 previously deselected tests pass completely and cleanly.
- The discrepancy is **100% reconciled and accounted for**.

---

## 5. FULL MULTI-TIER REGRESSION TEST EXECUTION AUDIT

All available automated test suites across all layers of the AquaIntel platform were executed in isolated test environments. Zero physical hardware was actuated or connected.

### 5.1 Test Suite Summary Breakdown

```
====================================================================================================
 AQUAINTEL MULTI-TIER INDEPENDENT TEST EXECUTION SUMMARY
====================================================================================================
 Layer / Component             Test Suite Path                               Items    Pass   Fail
----------------------------------------------------------------------------------------------------
 Backend (All Tests)           backend/tests/                                309      309     0
 IoT & Edge Controller         iot/tests/test_esp32_firmware_safety.py        58       58     0
 Embedded C++ Safety Engine    iot/tests/test_safety_engine (Host Binary)     22       22     0
 ESP32 C++ Host Compilation    iot/tests/test_firmware_compilation             1        1     0
 Frontend (React + Vite)       frontend/tests/**/*.test.ts                     9        9     0
 Mobile (React Native + Expo)  mobile/tests/**/*.test.ts                      38       38     0
----------------------------------------------------------------------------------------------------
 TOTAL PLATFORM TESTS                                                        437      437     0
====================================================================================================
 Multi-Tier Test Pass Rate: 100.0% (437 / 437 passed, 0 failures, 0 regressions)
====================================================================================================
```

### 5.2 Test Execution Details by Tier

1. **Backend Test Suite (`backend/tests/`):**
   - 22 test modules executed in 6.90s.
   - Core coverage: Authentication, JWT expiration, RBAC, tenant isolation, telemetry validation, ammonia thermodynamics, Benson-Krause DO curve, local safety gates, smart aeration hysteresis, autonomous safety supervisor, prediction persistence across all 4 AI domains, observation matching, multi-horizon degradation, PSI/KS drift detection, conformal calibration foundation, and Phase 4D.3.2 remediations.
   - **Result:** **309 passed / 309 total**.

2. **IoT & Edge State Machine (`iot/tests/test_esp32_firmware_safety.py`):**
   - 58 tests executed in 0.12s.
   - Coverage: IN865 frequency plan, LoRa AES-128-CCM encryption/decryption, AAD verification, 64-bit monotonic sequence validation, NVS durability simulation, replayed packet rejection, corrupt frame handling, and failsafe edge controller timeout.
   - **Result:** **58 passed / 58 total**.

3. **C++ Portable Safety Engine (`iot/tests/test_safety_engine`):**
   - Native host-compiled binary executing safety interlock logic in `iot/firmware/safety_engine.cpp`.
   - Coverage: AES-CCM crypto roundtrip, altered AAD rejection, sequence monotonicity, NVS corruption fail-closed, DO < 4.5 mg/L feeding lockout, 3.8 mg/L emergency aeration override, and chemical dosing prohibition.
   - **Result:** **22 passed / 22 total**.

4. **ESP32 Firmware Host Compilation (`iot/tests/test_firmware_compilation`):**
   - Syntax, macro, and header compatibility check for `iot/firmware/esp32_pond_master.ino`.
   - **Result:** **1 passed / 1 total**.

5. **Frontend Web Dashboard (`frontend/tests/`):**
   - Node.js test runner executing TypeScript verification tests in 66ms.
   - Coverage: Climate forecast horizon rendering, null/undefined telemetry tolerance, UNKNOWN risk state styling, stale telemetry UI flags, simulation banners, and actuator safety indicators.
   - **Result:** **9 passed / 9 total**.

6. **Mobile Application (`mobile/tests/`):**
   - Jest test runner executing React Native unit and component tests in 1.52s.
   - Coverage: SecureStore auth token handling, offline cache recovery, notification channel registration, 4.5 mg/L DO feeding lockout alerts, and UI forecast chart safety banners.
   - **Result:** **38 passed / 38 total**.

---

## 6. SCIENTIFIC & SAFETY INVARIANT AUDIT

The independent audit traced the authoritative Phase 4C safety gates to confirm zero degradation caused by AI or monitoring components:

1. **Feeding Hypoxia Safety Gate:**
   - AI smart feeding domain calculates graduated feeding curtailments down to 3.2 mg/L.
   - Software actuator safety gate (`ActuatorSafetyGate` in `backend/app/core/actuator_safety.py`) unconditionally blocks any feeder start command when DO is below 4.5 mg/L.
   - Firmware safety engine (`safety_engine.cpp`) unconditionally rejects feeder commands when DO is below 4.5 mg/L.
   - **Verdict:** **INVIOLATE**. Advisory predictions cannot bypass or lower the 4.5 mg/L authoritative gate.

2. **Emergency Aeration Safety Gate:**
   - When DO drops below 3.8 mg/L, the local edge simulator, firmware engine, and backend autonomous engine trigger unconditional aerator activation, overriding all operator manual stop requests, schedules, and hysteresis delays.
   - **Verdict:** **INVIOLATE**.

3. **Un-Ionized Ammonia Speciation Gate:**
   - When toxic un-ionized ammonia ($NH_3$) exceeds 0.05 mg/L (calculated via Emerson formula), advisory warnings are flagged and feeding is curtailed by 50%.
   - **Verdict:** **INVIOLATE**.

---

## 7. FINAL AUDIT FINDINGS TABLE & REMEDIATION ROADMAP

| Audit Finding ID | Severity | Description | Immediate Action | Target Phase |
| :--- | :--- | :--- | :--- | :--- |
| **4D.3.3-01** | **P2** | Information disclosure via raw `persistence_error: str(e)` in API responses | Sanitize client error responses; log details internally | Phase 4D.4 |
| **4D.3.3-02** | **P2** | Default `DEMO_MODE=True` bypasses authentication and tenancy in production | Default `DEMO_MODE=False` in production; log startup alert | Phase 4D.4 |
| **4D.3.3-03** | **P3** | Central `ModelRegistry` lacks farm-scoped snapshot filtering | Scope registry monitoring views by `farm_id` | Phase 4D.4 |
| **4D.3.3-04** | **P3** | Feeding evaluation matches single batch instead of daily total consumption | Aggregate daily batch totals before computing deviation | Phase 4D.4 |
| **4D.3.3-05** | **P3** | SQLite naive datetime rehydration subtraction error risk | Implement SQLAlchemy UTC `TypeDecorator` | Phase 4D.4 |

---

## 8. FINAL READINESS VERDICT

AquaIntel Phase 4D.3.2 has successfully resolved all seven Phase 4D.3.1 findings. All 437 multi-tier automated tests pass with 100% reliability, the production database (`aquaintel.db`) is bitwise invariant, and authoritative safety interlocks remain unbypassable.

Findings 4D.3.3-01 through 4D.3.3-05 represent security hardening and domain refinements that do not block software-only development.

### **FINAL AUDIT VERDICT:**
# **CONDITIONALLY VALIDATED FOR SOFTWARE-ONLY DEVELOPMENT**

**Operational Constraints:**
1. AquaIntel remains strictly **SOFTWARE-ONLY**. Physical hardware connection or actuation is prohibited.
2. Production deployments must explicitly pass `DEMO_MODE=False` in environment variables until Finding 4D.3.3-02 is addressed in Phase 4D.4.
3. Awaiting user review and authorization before proceeding to Phase 4D.4.
