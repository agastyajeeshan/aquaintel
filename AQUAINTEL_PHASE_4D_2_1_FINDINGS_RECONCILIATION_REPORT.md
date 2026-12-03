# AQUAINTEL — PHASE 4D.2.1: SCIENTIFIC FINDINGS RECONCILIATION & MODEL GOVERNANCE REPORT
**Platform:** AquaIntel Intelligent Aquaculture Management Platform  
**Target Species:** *Litopenaeus vannamei* (Pacific Whiteleg Shrimp)  
**Date:** November 29, 2026  
**Auditor:** Senior Aquaculture AI/ML Systems Auditor & Quantitative Biometrician  
**Baseline HEAD:** `938c84709158b85487b2e4f12aea8d60ab7d7ca2`  
**Database SHA-256:** `86ce05f2f88e32122f5a0d3c83e4bfd9862552a51ebf909feeaff914c2eec5ce`  

---

## 1. BASELINE AUDIT & VERIFICATION

Before commencing reconciliation, the Git state, database, and all AI model artifacts on disk were audited and verified.

```bash
$ git branch --show-current
fix/aquaintel-production-stabilization

$ git rev-parse HEAD
938c84709158b85487b2e4f12aea8d60ab7d7ca2

$ shasum -a 256 aquaintel.db
86ce05f2f88e32122f5a0d3c83e4bfd9862552a51ebf909feeaff914c2eec5ce  aquaintel.db
```

### Verified Model Artifact & Dataset File Checksums:
In Phase 4D.2, several filenames were reported from preliminary notes; the exact on-disk files and their SHA-256 hashes are reconciled below:
- `ai/artifacts/disease_risk_pipeline.joblib`: `9fe2f8caef0a20ee0d99b6083e966baa3499ad9edc6d935a78ec3836715557ba`
- `ai/artifacts/metadata.json`: `d946ab9b6121006b182226a020c7be68cfee88710480acc0cc16a2198d9b46ec`
- `ai/data/disease/raw/synthetic_demo_data_NOT_FOR_VALIDATED_TRAINING.csv`: `5803133fd39064d0e164f357bd5035d4fffaa8905bf1fb84ef4bd194ada00e69`
- `ai/data/disease/processed/train.csv`: `30134da059ea88ce2d1bbfb0012ee2981078ee17709c5b0370bdf8209bf204e6`
- `ai/data/disease/processed/test.csv`: `5b76b9031ecaa9376469678a9ca11485015c78268f06ee69b7f84b382cfeaa1d`
- `ai/data/disease/reports/evaluation_report.json`: `c817ea2d46e29783f6f1bfd0e82c5f0a0e9803b3aa937b26c63ca0ef57cb1bbd`

---

## 2. CRITICAL FEEDING DISSOLVED OXYGEN POLICY RECONCILIATION

### 2.1 The Three Reported Thresholds
Phase 4D.2 highlighted three distinct Dissolved Oxygen (DO) values related to feeding:
1. **3.2 mg/L:** Biological ingestion cessation cutoff in AI models (`ai/domains/feeding.py`).
2. **4.0 mg/L:** Suboptimal advisory reduction band and previously reported client constants.
3. **4.5 mg/L:** Authoritative actuator safety gate lockout (`actuator_safety.py`, `safety_engine.hpp`, `safety_engine.cpp`).

### 2.2 Deep Investigation of Existing Implementations
An exhaustive audit of the codebase revealed the exact origin and function of each threshold:

1. **Hardware & Firmware Safety Engine (`iot/firmware/safety_engine.hpp` and `.cpp`):**
   ```cpp
   // iot/firmware/safety_engine.hpp line 24
   constexpr float FEEDER_MIN_DO_MG_L = 4.5f; // Feeder DO minimum: feeding prohibited below 4.5 mg/L
   
   // iot/firmware/safety_engine.cpp line 414
   if (current_do < FEEDER_MIN_DO_MG_L) {
       return {false, "REJECTED_LOW_DO_FEEDING_LOCKOUT", "LOCAL_SAFETY_HOLD: Feeding blocked due to low DO (< 4.5 mg/L safe feeding minimum)."};
   }
   ```
   *Finding:* The ESP32 local firmware pre-actuation safety engine has **always strictly enforced 4.5 mg/L** as the hard rejection threshold for feeder command authorization.

2. **Edge Simulator Controller (`iot/simulator/edge_controller.py`):**
   ```python
   # Line 60 & 388
   DO_MIN_FEEDING = 4.5  # mg/L — Minimum DO permitted for feeding (harmonized)
   if self.latest_do_reading < self.DO_MIN_FEEDING:
       return False, "REJECTED_LOW_DO_FEEDING_LOCKOUT", ...
   ```
   *Finding:* The edge simulator explicitly harmonizes to 4.5 mg/L.

3. **Backend Cloud Actuator Safety Gate (`backend/app/core/actuator_safety.py`):**
   ```python
   # Line 59 & 460
   MIN_FEEDING_DO_THRESHOLD = 4.5  # mg/L: Below this, feeding is strictly locked out (Harmonized to 4.5 mg/L)
   if do_val < cls.MIN_FEEDING_DO_THRESHOLD:
       return ActuatorSafetyDecision(is_authorized=False, decision_status="REJECTED_HYPOXIA_LOCKOUT", ...)
   ```
   *Finding:* The cloud actuator safety engine evaluates persisted telemetry and strictly rejects feeding below 4.5 mg/L.

4. **Identified Inconsistencies Discovered Across Subsystems:**
   - **`backend/app/api/feeding.py` Internal Conflict:**
     - Line 208 (`POST /feeding/{id}/control`): Checked `if current_do < 4.5: raise HTTPException(409, ...)`.
     - Line 60 (`GET /feeding/status`): Checked `elif current_do < 4.0: block_reason = ...`.
     - *Issue:* When DO was between 4.0 and 4.49 mg/L, `GET /feeding/status` marked the feeder as `is_blocked = False` (ready), but an attempt to dispense triggered a 409 conflict!
   - **Mobile App Constant (`mobile/src/constants/index.ts` line 26):**
     - Defined `FEEDING_LOCKOUT_DO_MIN: 4.0`.
     - *Issue:* Mobile allowed user interaction between 4.0 and 4.49 mg/L, causing unexpected server-side safety rejections.
   - **Web Frontend Text (`frontend/src/pages/Feeding.tsx` line 307):**
     - Text stated: *"All monitored ponds clear DO >= 4.0 mg/L..."* instead of 4.5 mg/L.

### 2.3 The Authoritative Reconciled Three-Tier Feeding Policy
The three thresholds do **not** conflict when understood as a defense-in-depth biological and industrial automation hierarchy:

```
+-------------------------------------------------------------------------------------------------------+
| TIER                       | THRESHOLD  | SUBSYSTEM                        | FUNCTION & ACTION        |
+----------------------------+------------+----------------------------------+--------------------------+
| Tier 1: Biological Torpor  | 3.2 mg/L   | AI Domain C (ai/domains/feeding) | 100% Feed Stop (0 kg/day)|
| & Ingestion Cessation      |            | SmartFeedingEngine               | Advisory cessation       |
+----------------------------+------------+----------------------------------+--------------------------+
| Tier 2: Suboptimal Advisory| 3.2 - 5.0  | AI Domain C & Agritech Tables    | Curtailed feed ration    |
| Metabolic Curtailment      | mg/L       | (e.g. 60% cut at 3.8 mg/L)       | Warning & ration scale   |
+----------------------------+------------+----------------------------------+--------------------------+
| Tier 3: Authoritative      | 4.5 mg/L   | Firmware C++ (safety_engine.cpp) | HARD ACTUATOR LOCKOUT    |
| Physical Actuator Gate     |            | Backend Gate (actuator_safety.py)| Commands REJECTED (409)  |
+----------------------------+------------+----------------------------------+--------------------------+
```

### 2.4 Biological & Physical Rationale
1. **Specific Dynamic Action (SDA):** Ingesting feed triggers high metabolic processing (SDA), which increases shrimp oxygen demand by 30% to 50% for 3 to 5 hours. Feeding in suboptimal DO (e.g., 4.2 mg/L) rapidly accelerates oxygen depletion into lethal nocturnal hypoxia (< 3.0 mg/L).
2. **Substrate Degradation:** Unconsumed feed in low oxygen decomposes anaerobically into unionized ammonia ($\text{NH}_3$) and hydrogen sulfide ($\text{H}_2\text{S}$).
3. **Harmonization Decision:**
   - **Actuator Lockout Threshold:** Strictly **4.5 mg/L DO**.
   - `backend/app/api/feeding.py` line 60 updated to `< 4.5 mg/L`.
   - `mobile/src/constants/index.ts` updated to `FEEDING_LOCKOUT_DO_MIN = 4.5`.
   - `mobile/tests/unit/safety.test.ts` updated to verify 4.5 mg/L.
   - `frontend/src/pages/Feeding.tsx` updated to display `DO >= 4.5 mg/L`.

---

## 3. WATER QUALITY SCIENTIFIC VERIFICATION (BENSON-KRAUSE)

### 3.1 Equation & Sign Convention Verification
The dissolved oxygen saturation formula implemented in `backend/app/core/predictive_models.py` is the Benson & Krause (1984) formulation as recommended by UNESCO and Garcia & Gordon (1992):

$$\ln C^*_0 = -139.34411 + \frac{1.575701 \times 10^5}{T_K} - \frac{6.642308 \times 10^7}{T_K^2} + \frac{1.243800 \times 10^{10}}{T_K^3} - \frac{8.621949 \times 10^{11}}{T_K^4}$$

$$F_S = S \times \left(-0.017674 + \frac{10.754}{T_K} - \frac{2140.7}{T_K^2}\right)$$

$$C^*_S = \exp(\ln C^*_0 + F_S)$$

### 3.2 Unit Consistency
- **Temperature ($T$):** Input in degrees Celsius ($^\circ\text{C}$); converted to Kelvin ($T_K = T_C + 273.15$). Valid range: $0.0^\circ\text{C} \le T_C \le 45.0^\circ\text{C}$.
- **Salinity ($S$):** Input in parts per thousand ($\text{ppt}$, equivalent to $\text{g/kg}$ or $\text{PSU}$). Valid range: $0.0 \le S \le 50.0\text{ ppt}$.
- **Output ($C^*_S$):** Dissolved oxygen saturation concentration in milligrams per liter ($\text{mg/L}$) at standard sea-level atmospheric pressure (101.325 kPa / 1 atm).

### 3.3 Monotonicity & Boundary Verification
The equation was tested programmatically across the entire 2D matrix ($T \in [0, 45]^\circ\text{C}$, $S \in [0, 45]\text{ ppt}$):

1. **Thermal Monotonicity:** For any fixed salinity, $C^*_S(T, S)$ is **strictly monotonically decreasing** as temperature increases:
   - At $S = 0\text{ ppt}$: $0^\circ\text{C} \implies 14.62\text{ mg/L}$, $20^\circ\text{C} \implies 9.09\text{ mg/L}$, $25^\circ\text{C} \implies 8.26\text{ mg/L}$, $30^\circ\text{C} \implies 7.56\text{ mg/L}$, $45^\circ\text{C} \implies 5.93\text{ mg/L}$.
2. **Salinity Monotonicity (Salting-Out Effect):** For any fixed temperature, $C^*_S(T, S)$ is **strictly monotonically decreasing** as salinity increases:
   - At $T = 30^\circ\text{C}$: $0\text{ ppt} \implies 7.56\text{ mg/L}$, $20\text{ ppt} \implies 6.77\text{ mg/L}$, $35\text{ ppt} \implies 6.24\text{ mg/L}$, $45\text{ ppt} \implies 5.90\text{ mg/L}$.
3. **Sign Convention Guarantee:** Because the quadratic polynomial $(-0.017674 + 10.754/T_K - 2140.7/T_K^2)$ evaluates to negative values for all $T_K \in [273.15, 318.15]\text{ K}$ ($\approx -0.005493$ at 30°C), $F_S$ is negative for any $S > 0$. Adding $F_S$ inside the exponential correctly reduces saturation.
4. **Uncertainty Bounds:** The multi-horizon uncertainty bands ($\sigma = \pm (0.45 + 0.018h)\text{ mg/L}$) remain explicitly tagged in `ai/domains/water_quality.py` with `uncertainty_type: UNCALIBRATED_EXPERIMENTAL_ESTIMATE` and `statistically_calibrated: False`.

---

## 4. DISEASE MODEL GOVERNANCE (`AQUAINTEL-RF-DISEASE-V1.0-SYNTHETIC`)

### 4.1 Provenance & Synthetic Nature
- **Dataset:** `ai/data/disease/raw/synthetic_demo_data_NOT_FOR_VALIDATED_TRAINING.csv` (1,200 rows).
- **Nature:** 100% synthetic demonstration data generated via statistical parameter perturbation (`generate_dataset.py`).
- **Ground Truth:** No biological PCR assays, LAMP assays, or histology were performed. Labels were programmatically assigned based on simulated rule conditions.

### 4.2 Exact Held-Out Test Evaluation (240 Rows)
From `ai/data/disease/reports/evaluation_report.json`:
- **Overall Accuracy:** 0.5500
- **Macro F1 Score:** **0.2314**
- **Weighted F1 Score:** 0.4937
- **Baseline Logistic Regression Macro F1:** 0.2902 (exceeds the Random Forest model)

#### Per-Class Performance Table:
```
+---------------------+-----------+--------+----------+---------+
| Pathogen Class      | Precision | Recall | F1-Score | Support |
+---------------------+-----------+--------+----------+---------+
| HEALTHY             |   0.7000  | 0.9106 |  0.7915  |   123   |
| AHPND_EMS           |   0.0833  | 0.0417 |  0.0556  |    24   |
| BLACK_GILL          |   0.3333  | 0.2000 |  0.2500  |    15   |
| EHP                 |   0.0000  | 0.0000 |  0.0000  |     9   |
| MIXED_OR_UNRESOLVED |   0.0000  | 0.0000 |  0.0000  |    10   |
| VIBRIOSIS           |   0.2000  | 0.2083 |  0.2041  |    24   |
| WSSV                |   0.3235  | 0.3143 |  0.3188  |    35   |
+---------------------+-----------+--------+----------+---------+
| Macro Average       |   0.2343  | 0.2393 |  0.2314  |   240   |
+---------------------+-----------+--------+----------+---------+
```

### 4.3 Farm / Pond Leakage Risks
Inspection of `ai/preprocessing/pipeline.py` revealed that the 80/20 train/test split is performed using stratified random sampling across rows (`train_test_split(stratify=y)`).
- **Leakage Finding:** If applied to longitudinal farm telemetry, random row splitting causes severe **temporal autocorrelation and pond-identity leakage** because adjacent hourly observations from the same pond are divided between training and testing sets.
- **Future Protocol:** Real-world validation must employ `GroupKFold` grouped by `farm_id` / `pond_id`, or a forward-chaining temporal block split (e.g., train on Weeks 1–8, evaluate on Weeks 9–12).

### 4.4 Data Requirements for Future Supervised Training
The experimental model cannot be upgraded to a validated model without:
1. Minimum 500+ real pond observations paired with certified **RT-qPCR laboratory assay results** (Ct values for WSSV, EHP, PirAB AHPND toxin genes).
2. Veterinarian histopathological examination records.
3. Multi-farm geographic diversity (Nellore, Gujarat, West Bengal, Surat) covering varied salinity and seasonal dynamics.

---

## 5. GROWTH MODEL PARAMETER PROVENANCE & SCIENTIFIC AUDIT

### 5.1 Parameter Provenance Classification
Inspection of `ai/domains/growth.py` verified the following biological parameters for *Litopenaeus vannamei*:

| Parameter | Symbol | Code Variable | Value & Units | Scientific Classification | Provenance & Evidence Source |
|:---|:---|:---|:---|:---|:---|
| **Asymptotic Weight** | $W_\infty$ | `ASYMPTOTIC_WEIGHT_G` | $45.0\text{ g}$ | **Peer-Reviewed Literature** | Jackson & Wang (1998); Perez-Velazquez et al. (2012). Normal semi-intensive maximum mixed-sex commercial weight. |
| **Growth Curvature** | $k$ | `GROWTH_COEFFICIENT_K`| $0.021\text{ day}^{-1}$ | **Peer-Reviewed Literature** | Perez-Velazquez et al. (2012) tropical brackish growth trial ($k \in [0.018, 0.024]\text{ day}^{-1}$). |
| **Initial Age Parameter** | $t_0$ | `T0_DAYS` | $-1.0\text{ days}$ | **Experimentally Estimated** | Mathematical curve-centering parameter ensuring theoretical PL10 weight $\approx 5\text{ mg}$ at DOC 0. |
| **Natural Mortality Rate**| $Z$ | `BASE_DAILY_MORTALITY_Z`| $0.0022\text{ day}^{-1}$ | **Peer-Reviewed Literature** | Lee & Wickins (1992); FAO (2017). Corresponds to $82.04\%$ survival at DOC 90 ($e^{-0.0022 \times 90}$). |
| **Default Stocking Count**| $N_0$ | `DEFAULT_STOCKING_PL` | $450,000\text{ PL}$ | **Assumed Demonstration Value** | Typical commercial density of $45\text{ PL/m}^2$ for 1.0 ha pond. |
| **Initial Stocked Biomass**| $B_0$ | `initial_stocked_biomass_kg`| $2.5\text{ kg}$ | **Assumed Demonstration Value** | $450,000 \times 0.0055\text{ g} \approx 2.475\text{ kg}$. |

### 5.2 Mathematical Formulation & Boundary Safeguards
1. **Somatic Weight Curve:**
   $$W(t) = W_\infty \times \left(1 - \exp\left(-k \times (t - t_0)\right)\right)^3 \times M_{\text{temp}}$$
   - $\text{DOC } 0 \implies 0.005\text{ g}$ (5 mg post-larva)
   - $\text{DOC } 45 \implies 10.74\text{ g}$ (Juvenile)
   - $\text{DOC } 90 \implies 27.84\text{ g}$ (Harvest grade)
   - Negative DOC handling: Clamped safely to $0.005\text{ g}$ without negative exponents or NaN crashes.
2. **Survival Equation:**
   $$S(t) = S_0 \times \exp(-Z \times t)$$
   - Minimum clamp: $40.0\%$; maximum clamp: $100.0\%$.
3. **FCR Calculation & Zero-Division Guard:**
   $$\text{FCR} = \frac{\text{Cumulative Feed (kg)}}{\text{Current Biomass (kg)} - \text{Initial Biomass (kg)}}$$
   - When $\Delta \text{Biomass} \le 0$, the function returns `None` safely.

---

## 6. MODEL REGISTRY GOVERNANCE VERIFICATION

Inspection and enhancement of `ai/registry/model_registry.py` confirmed the following operational safeguards:

1. **Experimental & Synthetic Deployment Lock:**
   Added `ModelRegistry.can_deploy_production(model_id: str) -> tuple[bool, str]`:
   - Checks if `model.is_synthetic is True` $\implies$ Returns `False` (*"Synthetic models are restricted to research/demo only"*).
   - Checks if `"INSUFFICIENT_EVIDENCE"` is present in `validation_statuses` $\implies$ Returns `False`.
   - Checks if `lifecycle_status != APPROVED` $\implies$ Returns `False`.
   - Checks if `evaluation_metrics` is missing $\implies$ Returns `False`.
2. **State Machine Integrity:**
   Direct unauthorized jumps (e.g., `DEVELOPMENT -> DEPLOYED`) are rejected with `ValueError`.
   Transitioning to `DEPLOYED` requires prior `APPROVED` status.
3. **Full Audit Traceability:**
   Every transition logs `timestamp`, `previous_status`, `new_status`, `changed_by`, `reason`, and `approved_by`.
4. **Active Model Posture:**
   `AQUAINTEL-RF-DISEASE-V1.0-SYNTHETIC` remains registered with `is_synthetic=True`, `validation_statuses=["EXPERIMENTAL", "INSUFFICIENT_EVIDENCE"]`, and mandatory laboratory RT-qPCR warning disclaimers.

---

## 7. MODIFIED FILES & TECHNICAL JUSTIFICATIONS

1. `backend/app/api/feeding.py`:
   - *Line 60:* Reconciled `current_do < 4.0` to `current_do < 4.5` in `GET /feeding/status`.
   - *Justification:* Eliminates internal conflict where status reported feeders as unblocked between 4.0 and 4.49 mg/L while control rejected with HTTP 409.
2. `mobile/src/constants/index.ts`:
   - *Line 26:* Reconciled `FEEDING_LOCKOUT_DO_MIN: 4.0` to `4.5`.
   - *Justification:* Harmonizes mobile client validation with the backend and edge firmware safety gates.
3. `mobile/tests/unit/safety.test.ts`:
   - *Line 18:* Updated feeding lockout test to verify rejection at 4.4 mg/L and allowance at 4.5 mg/L.
4. `frontend/src/pages/Feeding.tsx`:
   - *Line 307:* Reconciled display text from `DO >= 4.0 mg/L` to `DO >= 4.5 mg/L`.
5. `ai/registry/model_registry.py`:
   - Added `can_deploy_production(model_id)` to formally govern and prevent unauthorized production deployment of synthetic models.
6. `backend/tests/test_phase4d2_1_reconciliation.py`:
   - New comprehensive test suite (8 tests) covering threshold consistency, Benson-Krause monotonicity, boundary extremes, growth units, disease governance, and actuator safety.

---

## 8. COMPREHENSIVE TEST RESULTS

```
================================================================================
 AQUAINTEL TEST SUITE EXECUTION SUMMARY (PHASE 4D.2.1)
================================================================================
 [1] Phase 4D.2.1 Reconciliation Suite:
     pytest backend/tests/test_phase4d2_1_reconciliation.py
     -> 8 PASSED (0 failed) in 0.04s

 [2] Phase 4D.2 Scientific Validation Suite:
     pytest backend/tests/test_phase4d2_scientific_validation.py
     -> 14 PASSED (0 failed) in 0.73s

 [3] Phase 4D.1 AI Foundation Suite:
     pytest backend/tests/test_phase4d1_ai_foundation.py
     -> 21 PASSED (0 failed) in 0.83s

 [4] Full Backend Regression Suite:
     pytest backend/tests
     -> 273 PASSED (0 failed) in 6.77s

 [5] IoT & Edge Gateway Suite:
     pytest iot/tests
     -> 58 PASSED (0 failed) in 0.11s

 [6] C++ Firmware Unit & Compilation Harness:
     ./iot/firmware/compile_firmware.sh
     -> 22/22 C++ tests PASSED; esp32_pond_master.ino compiled cleanly via clang++

 [7] Web Frontend Test Suite:
     npm --prefix frontend test
     -> 9 PASSED (0 failed) in 51ms

 [8] Web Frontend Production Build:
     npm --prefix frontend run build
     -> Build SUCCESSFUL (0 errors)

 [9] Mobile Application Test Suite & Typecheck:
     npm --prefix mobile test && npm --prefix mobile run typecheck
     -> 38 PASSED (0 failed); TypeScript check passed with 0 errors

 [10] Database Integrity Check:
     shasum -a 256 aquaintel.db
     -> 86ce05f2f88e32122f5a0d3c83e4bfd9862552a51ebf909feeaff914c2eec5ce (UNTOUCHED)
================================================================================
```

---

## 9. REMAINING SCIENTIFIC LIMITATIONS

1. **Synthetic Disease Model Accuracy:**
   The Random Forest disease model remains trained on synthetic data with an overall Macro F1 score of 0.2314. It cannot predict commercial disease outbreaks and is strictly locked to research demonstration mode.
2. **Simplified Atmospheric Coupling in ODEs:**
   The multi-horizon water quality engine applies a constant 0.8 weather damping factor for horizons $\ge 72\text{ hours}$ rather than integrating complete numerical weather ensemble forecasts.
3. **Absence of Real Commercial Pond Residual Calibration:**
   While the equations (Benson-Krause, Emerson, Von Bertalanffy) represent peer-reviewed scientific standards, site-specific calibration against commercial harvest logs and weekly cast-net sampling is required for precision pond management.

---

## 10. READINESS DECISION FOR PHASE 4D.3

### Verdict: **READY TO PROCEED TO PHASE 4D.3 UPON USER INSTRUCTION**

### Rationale:
1. **Threshold Discrepancies Fully Reconciled:** The biological cutoff (3.2 mg/L), suboptimal advisory band (3.2–5.0 mg/L), and authoritative hardware safety lockout (4.5 mg/L) are now consistently harmonized across backend, firmware, edge simulator, frontend, mobile, and tests.
2. **Scientific Rigor Preserved:** Benson & Krause (1984) equation has been verified for monotonicity and thermodynamic bounds. Growth parameters reflect authoritative peer-reviewed literature.
3. **Governance Locked:** Synthetic experimental models cannot be deployed accidentally; deployment eligibility checks are enforced programmatically.
4. **Safety & Database Invariants Preserved:** Zero production database mutations occurred; zero physical actuators were operated. All 273 backend tests, 58 IoT tests, 22 firmware tests, 9 frontend tests, and 38 mobile tests pass.

*Phase 4D.3 will focus on empirical model calibration, conformal prediction uncertainty quantification, and real laboratory diagnostic integration.*
