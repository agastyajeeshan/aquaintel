# AQUAINTEL — PHASE 4C.6.3.1 INDEPENDENT AUDIT REPORT
## Independent Security Verification & Software-Only Stabilization Audit

**Audit Date:** November 24, 2026  
**Auditor:** Senior Software Architect, Cybersecurity Engineer, Cryptography Specialist & AI/ML Systems Auditor  
**Repository Branch:** `fix/aquaintel-production-stabilization`  
**HEAD Commit:** `938c84709158b85487b2e4f12aea8d60ab7d7ca2`  
**Database File:** `aquaintel.db`  
**Database SHA-256 Checksum:** `86ce05f2f88e32122f5a0d3c83e4bfd9862552a51ebf909feeaff914c2eec5ce` (Verified bitwise invariant)

---

## 1. Executive Verdict

### OVERALL AUDIT STATUS: **CONDITIONALLY VALIDATED FOR SOFTWARE-ONLY DEVELOPMENT**

An independent, read-only audit of the completed Phase 4C.6.3 implementation was conducted. The investigation verifies that **the software safety architecture, cryptographic boundaries, fail-closed telemetric gating, and simulation workflows are robust, cohesive, and 100% test-verified (343 / 343 tests passing)**.

Crucially, in accordance with the project direction:
> **AquaIntel is currently being stabilized as a complete software platform first. Physical hardware integration is explicitly deferred.**

### Key Audit Findings & Verifications:
1. **Cryptographic Algorithm Identification (P1 Discrepancy):**
   - The Phase 4C.6.3 report repeatedly claimed that **AES-128-GCM** was implemented.
   - Independent inspection of the actual source code reveals that **all components consistently implement RFC 3610 AES-128-CCM** (`cryptography.hazmat.primitives.ciphers.aead.AESCCM`, `mbedtls/ccm.h`, and macOS CommonCrypto).
   - While AES-128-CCM is cryptographically sound, standards-compliant, and identically implemented across gateway, simulator, and firmware, the prose description in the previous report was inaccurate and has been formally noted.
2. **Authenticated Water-Quality Telemetry (P0 Confirmed Fixed):**
   - Verified that `esp32_pond_master.ino` and `edge_controller.py` parse `water_quality_assertion` **exclusively from the decrypted AES-128-CCM plaintext buffer** (`pt` in firmware, `params` in Python).
   - Tampered or forged outer envelope fields cannot influence feeding decisions.
   - 18 provenance fields, unit checks (`mg/L`, `C`, `ppt`), policy version (`1.1`), cross-pond isolation, and simulation lockout are strictly enforced.
3. **Nonce Construction & Key Isolation (P0 Confirmed Fixed):**
   - The non-deterministic Python `hash(device_id)` has been eliminated.
   - Nonces are constructed deterministically: $\text{SHA-256}(\text{device\_id})[0..3] \;\|\; \text{Sequence}_{64\text{-bit}}$.
   - Device keys are isolated per device ID. Replay protection is persisted in NVS (`lora_sec` namespace).
4. **Feeder DO Safety Harmonization (P1 Confirmed Fixed):**
   - Dissolved oxygen threshold is harmonized to **`4.5 mg/L`** across all backend services, firmware headers, simulator state machines, and schemas. Boundary conditions (4.4 mg/L reject, 4.5 mg/L authorized, 4.6 mg/L authorized) are 100% verified.
5. **Software-Only IoT Simulation (Validated):**
   - Complete virtual sensor, actuator, and scenario injection suite operates without requiring physical hardware.
   - Simulation commands are quarantined from production queues.
   - UI and mobile applications are verified to consume real backend responses while clearly displaying simulation badges when simulation mode is active.

---

## 2. Repository Baseline & Environment Verification

Prior to performing the audit, the environment and repository state were independently inspected:

| Parameter | Recorded Value | Verification Status |
| :--- | :--- | :--- |
| **Git Branch** | `fix/aquaintel-production-stabilization` | **CONFIRMED** |
| **HEAD Commit** | `938c84709158b85487b2e4f12aea8d60ab7d7ca2` | **CONFIRMED** |
| **Working Tree State** | 55 modified files, 21 untracked files | **PRESERVED** |
| **Database SHA-256** | `86ce05f2f88e32122f5a0d3c83e4bfd9862552a51ebf909feeaff914c2eec5ce` | **PRESERVED** |
| **Host Architecture** | Darwin 25.1.0 ARM64 (Apple Silicon, macOS) | **RECORDED** |
| **Python Runtime** | Python 3.15.1 (`./backend/venv/bin/python`) | **RECORDED** |
| **Node.js / npm** | Node v24.22.1 / npm 11.19.1 | **RECORDED** |
| **C++ Compiler** | Apple Clang version 21.0.0 (`clang-2100.4.1.1`) | **RECORDED** |
| **Target Cross-Compilers**| `pio`, `arduino-cli`, `xtensa-esp32-elf-gcc` absent from host | **CONFIRMED (Software First)** |

Verification commands:
```bash
git rev-parse --abbrev-ref HEAD && git rev-parse HEAD
shasum -a 256 aquaintel.db
```

---

## 3. Database Integrity Verification

`aquaintel.db` is the authoritative SQLite database holding farm records, pond configurations, user credentials, and telemetry histories.

- **Baseline Checksum:** `86ce05f2f88e32122f5a0d3c83e4bfd9862552a51ebf909feeaff914c2eec5ce`
- **Post-Audit Checksum:** `86ce05f2f88e32122f5a0d3c83e4bfd9862552a51ebf909feeaff914c2eec5ce`
- **Result:** **BITWISE IDENTICAL**. No test writes, migrations, seeds, or temporary states leaked into the database.

---

## 4. CCM vs GCM Protocol Analysis (P1 Audit Finding)

### 4.1 The Documentation Claim vs Code Reality
The Phase 4C.6.3 remediation report claimed that the authenticated cipher had transitioned to **AES-128-GCM** (referencing `mbedtls_gcm_auth_decrypt`, `NIST SP 800-38D`, and `MBEDTLS_ERR_GCM_AUTH_FAILED`).

An exhaustive grep across the repository codebase for `AESGCM`, `AES-GCM`, and `mbedtls_gcm` returned **0 matches** in source code.

### 4.2 Actual Code Implementation: RFC 3610 AES-128-CCM
All components in the repository strictly and consistently implement **AES-128-CCM**:

1. **`iot/gateway/lora_gateway.py` (Line 7, 132–136):**
   ```python
   from cryptography.hazmat.primitives.ciphers.aead import AESCCM
   ...
   aesccm = AESCCM(key, tag_length=16)
   encrypted = aesccm.encrypt(nonce, plaintext, aad)
   ciphertext = encrypted[:-16]
   auth_tag = encrypted[-16:]
   ```
2. **`iot/simulator/edge_controller.py` (Line 14, 525–528):**
   ```python
   from cryptography.hazmat.primitives.ciphers.aead import AESCCM
   ...
   aesccm = AESCCM(self.device_root_key, tag_length=16)
   payload_bytes = aesccm.decrypt(nonce, ct + tag, aad)
   ```
3. **`iot/firmware/safety_engine.hpp` (Line 119–125):**
   ```cpp
   // AES-128-CCM Authenticated Encryption & Decryption
   class CryptoEngine {
       static constexpr size_t KEY_SIZE   = 16;
       static constexpr size_t NONCE_SIZE = 12;
       static constexpr size_t TAG_SIZE   = 16;
   ```
4. **`iot/firmware/safety_engine.cpp` (Line 4, 42–59):**
   ```cpp
   #include "mbedtls/ccm.h"
   ...
   mbedtls_ccm_init(&ctx);
   mbedtls_ccm_setkey(&ctx, MBEDTLS_CIPHER_ID_AES, key, 128);
   int ret = mbedtls_ccm_auth_decrypt(&ctx, ciphertext_len, nonce, nonce_len, aad, aad_len, ciphertext, plaintext_out, tag, tag_len);
   ```
5. **`iot/firmware/esp32_pond_master.ino` (Line 323, 359):**
   ```cpp
   // 6. Cryptographic Authentication (AES-128-CCM)
   bool authOk = CryptoEngine::verifyAndDecrypt(deviceRootKey, nonce, 12, ... tag, 16, pt.data());
   ```

### 4.3 Technical Evaluation of AES-128-CCM
- **Suitability for LoRaWAN & ESP32:** RFC 3610 AES-CCM is widely used in IEEE 802.15.4, Zigbee, Bluetooth LE, and LoRaWAN architectures. It requires only the AES forward block cipher (no inverse AES required, unlike GCM), resulting in a substantially smaller flash footprint and zero lookup table vulnerability on microcontrollers lacking hardware GHASH.
- **Security Parameters:** 128-bit key ($K$), 96-bit nonce ($N$), 128-bit MAC tag ($T$). Meets NIST SP 800-38C criteria.
- **Audit Verdict:** The implementation is **sound and internally consistent**. The report claim was a documentation discrepancy (Finding `SEC-AUD-01`).

---

## 5. Cryptographic Implementation Verification

The cryptographic implementation was audited against 10 strict verification criteria:

| # | Verification Criterion | Implementation Location | Verified Status |
| :--- | :--- | :--- | :--- |
| 1 | Identical protocol across all modules | `lora_gateway.py`, `edge_controller.py`, `safety_engine.cpp`, `esp32_pond_master.ino` | **PASS (AES-128-CCM)** |
| 2 | Consistent key, nonce, and tag lengths | 16-byte key, 12-byte nonce, 16-byte authentication tag | **PASS** |
| 3 | Authenticated tag verified before payload parsing | Tag verified before JSON deserialization in C++ and Python | **PASS** |
| 4 | Absence of unauthenticated fallbacks | Missing nonce/tag rejected with `MALFORMED_SECURITY_METADATA` | **PASS** |
| 5 | Legacy downgrade prevention | `schema_version == "1.0"` rejected with `REJECTED_UNAUTHENTICATED_LEGACY_DOWNGRADE_FORBIDDEN` | **PASS** |
| 6 | Altered ciphertext rejection | Tag mismatch fails decryption; tested in C++ and Python suites | **PASS** |
| 7 | Altered AAD rejection | Altering any field in AAD string invalidates tag; tested | **PASS** |
| 8 | Invalid tag rejection | Random or flipped bit in tag strictly fails decryption | **PASS** |
| 9 | Target device identity check | Mismatched `device_id` or `pond_id` fails before actuation | **PASS** |
| 10 | Fail-closed pre-actuation isolation | Rejected packet immediately returns failure; actuators unmutated | **PASS** |

---

## 6. Authenticated Water-Quality Telemetry Data Flow

The complete data pipeline was traced from cloud backend down to simulated physical actuators:

```mermaid
flowchart TD
    Backend["AquaIntel Backend (ControlService / FeedingAPI)"] -->|Authoritative Telemetry Check| ASG["ActuatorSafetyGate (Rule C1-C5)"]
    ASG -->|Authorized Command + Assertion| GW["LoRaGatewaySimulator"]
    GW -->|Build Authenticated Downlink| Enc["AES-128-CCM Encryption\n(Key = Kd, Nonce = SHA256[:4]||Seq)"]
    Enc -->|Encapsulate in params only| Packet["LoRa Downlink Radio Frame\n(Outer envelope has NO WQ assertion)"]
    Packet -->|Simulated 865 MHz Radio| Edge["EdgeController / ESP32 Firmware"]
    Edge -->|Verify Nonce Prefix & Sequence| SecCheck["Persistent Sequence Check (NVS)"]
    SecCheck -->|Decrypt & Verify Tag| Dec["CryptoEngine::verifyAndDecrypt()"]
    Dec -->|Parse Plaintext pt JSON| WQCheck["Extract wq_assertion from plaintext"]
    WQCheck -->|Validate 18 fields, units, simulation| LocalSafety["Local Pre-Actuation Safety Engine"]
    LocalSafety -->|Safe DO >= 4.5 & NH3 <= 0.05| VirtualActuator["Simulated Actuator State (RELAY_SWITCHED)"]
    LocalSafety -->|Violation| Lockout["REJECTED_LOCAL_SAFETY_HOLD"]
```

### Verification Highlights:
- **No Outer Envelope Extraction:** Confirmed that `doc["water_quality_assertion"]` extraction has been completely removed from `esp32_pond_master.ino` and `edge_controller.py`.
- **Field Completeness Validation:** If any of the 18 required fields (`farm_id`, `pond_id`, `device_id`, `source_id`, `measurement_timestamp`, `assertion_timestamp`, `tan_mg_l`, `tan_unit`, `ph`, `temperature_c`, `temperature_unit`, `salinity_ppt`, `salinity_unit`, `calculated_nh3_n_mg_l`, `nh3_unit`, `calculation_method`, `policy_version`, `is_valid`) are missing, the command is rejected with `REJECTED_MALFORMED_PROVENANCE`.
- **Simulation Quarantine:** In `edge_controller.py` (Line 554) and `safety_engine.cpp` (Line 423), if `is_simulated == true` or `source_id == "SIMULATOR"`, feeding actuation is rejected with `REJECTED_SIMULATED_PROVENANCE`.

---

## 7. Nonce Uniqueness & Key Management (P0 Audit)

### 7.1 Nonce Structure
$$\text{Nonce (12 bytes)} = \underbrace{\text{SHA-256}(\text{device\_id})[0..3]}_{\text{4-byte Device Prefix}} \;\|\; \underbrace{\text{BigEndian64}(\text{MonotonicSequence})}_{\text{8-byte Monotonic Counter}}$$

### 7.2 Independent Cryptographic Review:
1. **The 32-bit Hash Prefix Limitation:**
   - 32 bits ($2^{32}$) provides only $4.29 \times 10^9$ unique states. By the Birthday Paradox, a 50% collision probability occurs at $\approx 2^{16} = 65,536$ devices.
   - Therefore, a 4-byte hash **cannot guarantee global device identifier uniqueness**.
2. **Why the Architecture Remains Defensible:**
   - In AES-CCM, nonces must be unique **per encryption key**.
   - Because each edge device $d$ is provisioned with an independent, unshared 128-bit key $K_d$, a collision in the 4-byte prefix between Device A and Device B is cryptographically inconsequential. Even if Device A and Device B share the exact same prefix and sequence number, they encrypt under different keys ($K_A \ne K_B$).
   - Within device $d$ under key $K_d$, the sequence counter is strictly monotonic ($S_{t+1} > S_t$). The 64-bit space cannot repeat within the operational lifespan of the hardware.
3. **Persistent Replay Protection in Flash (NVS):**
   - On ESP32, `lastRxSequence` is persisted to NVS flash namespace `lora_sec`.
   - Upon reboot, `lastRxSequence` is re-read from NVS. Any command with $\text{seq} \le \text{lastRxSequence}$ is dropped (`DUPLICATE_OR_REPLAYED_SEQUENCE`).
4. **Key Rotation & Reprovisioning Gaps (Audit Finding):**
   - There is no automated in-band key rotation protocol. Keys are provisioned out-of-band.
   - If an ESP32 is re-flashed or NVS is erased, the device sequence resets to 0. If the gateway does not simultaneously rotate the device key $K_d$, **nonce reuse under the same key would occur**.
   - *Requirement:* Production provisioning documentation must mandate key re-generation whenever flash is wiped.

---

## 8. Command Expiry & Clock Trust (P1 Audit Finding)

### 8.1 Additional Authenticated Data (AAD) Canonicalization
The Canonical AAD string format:
```
PROTOCOL_VER|device_id|pond_id|command_id|seq|POLICY_VER|equipment_type|action|target_state|issued_at|expires_at|ttl_seconds
```
Because `issued_at`, `expires_at`, and `ttl_seconds` are bound into the AAD, any network tampering with timing metadata immediately causes tag verification failure.

### 8.2 Firmware vs Simulator Asymmetry (Finding `SEC-AUD-02`):
- **Python Simulator (`edge_controller.py`):**
  - Fully implements clock trust checks: if `self.clock_trusted == False`, rejects with `REJECTED_CLOCK_UNTRUSTED_EXPIRY_UNCERTAIN`.
  - Rejects future-dated commands where `issued_at > now + 60s` (`REJECTED_FUTURE_ISSUED_COMMAND`).
  - Rejects expired commands where `now > expires_at` (`REJECTED_COMMAND_EXPIRED`).
- **C++ Firmware Reference (`esp32_pond_master.ino`):**
  - Binds `issuedAt`, `expiresAt`, and `ttlSec` into AAD.
  - Checks TTL bounds ($1 \le \text{ttlSec} \le 3600$).
  - **Does NOT evaluate wall-clock expiry** (`now > expiresAt`) or verify SNTP/GPS synchronization status.
  - *Root Cause:* In embedded microcontrollers without battery-backed RTCs or cellular/NTP synchronization, `time()` initializes to epoch (1970). If firmware checked wall-clock time against 1970, all valid 2026 commands would fail.
  - *Recommendation:* Introduce relative monotonic timer checks (`millis()` elapsed since boot) or an explicit NTP sync state machine before physical hardware deployment.

---

## 9. Feeder and Water-Quality Safety Policy (P1 Verified)

The dissolved oxygen feeding policy was verified across all system tiers:

| Component | File Path | Line | Policy Definition | Verified Behavior |
| :--- | :--- | :--- | :--- | :--- |
| **Backend Actuator Safety** | `backend/app/core/actuator_safety.py` | 59, 460 | `MIN_FEEDING_DO_THRESHOLD = 4.5` | `do < 4.5` -> `REJECTED_HYPOXIA_LOCKOUT` |
| **Backend Feeding API** | `backend/app/api/feeding.py` | 208 | `current_do < 4.5` | `do < 4.5` -> HTTP 400 Bad Request |
| **C++ Safety Header** | `iot/firmware/safety_engine.hpp` | 14, 24 | `FEEDER_MIN_DO_MG_L = 4.5f` | Constexpr definition |
| **C++ Safety Engine** | `iot/firmware/safety_engine.cpp` | 159, 396 | `local_do < FEEDER_MIN_DO_MG_L` | `do < 4.5` -> `REJECTED_HYPOXIA_LOCKOUT` |
| **Python Edge Controller** | `iot/simulator/edge_controller.py` | 19, 60 | `MIN_FEEDING_DO_THRESHOLD = 4.5` | `do < 4.5` -> `REJECTED_HYPOXIA_LOCKOUT` |
| **Command JSON Schema** | `iot/schemas/command.json` | 20 | `ttl_seconds: 1..3600` | Schema validation |

### Boundary Verification Tests:
- **4.40 mg/L:** Rejected in C++ and Python (`REJECTED_HYPOXIA_LOCKOUT`).
- **4.50 mg/L:** Authorized in C++ and Python (passes minimum boundary).
- **4.60 mg/L:** Authorized in C++ and Python.

---

## 10. Software-Only IoT Simulation Architecture

Because physical hardware integration is deferred, the virtual IoT simulator was audited:

1. **Virtual Devices:**
   - Evaluated by `DeviceStatusEngine` in `backend/app/api/devices.py`.
   - Reports `ONLINE`, `STALE`, `OFFLINE`, and `FAULT` based on simulated last-seen timestamps and battery levels.
2. **Virtual Sensors:**
   - Simulates DO, Temperature, pH, Salinity, TAN/Ammonia, Turbidity, Water Level, and Nitrite.
   - Sensor failure modes (sensor error, probe disconnected, out-of-range, ADC freeze) are supported via `SensorValidity` state machine.
3. **Simulation Quarantine:**
   - Commands marked with `mode == "SIMULATED"` or `is_simulated == True` are intercepted in `hal.py` (Line 75) and `devices.py` (Line 337).
   - They generate `AutonomousActionRecord` entries with `equipment_ack_status = "SIMULATED_DRY_RUN"` and are **prevented from entering physical device command queues**.
4. **Simulation Scenarios:**
   - 6 automated scenarios implemented in `backend/app/api/autonomous.py`:
     - `CRITICAL_DO_FAILOVER`: Low DO (2.8 mg/L) triggers backup aerator failover.
     - `TOXIC_AMMONIA_SURGE`: High TAN (0.22 mg/L) + pH 8.7 triggers feeder lockout.
     - `HEAVY_RAIN_FLOOD`: Rainfall surge and salinity drop trigger flood destratification.
     - `CHEMICAL_DOSING_REQUEST`: Hard safety lock blocks autonomous chemical dosing.
     - `CLOUD_DISCONNECT`: Verifies edge controller operates autonomously.
     - `RESET`: Clears faults and restores nominal cycles.

---

## 11. Backend, Frontend & Mobile Integration Audit

### 11.1 Backend APIs
- All endpoints enforce RBAC (`ADMIN`, `FARM_MANAGER`, `OPERATOR`, `VIEWER`).
- Cross-farm and cross-pond tenant isolation verified in `test_cross_farm_authorization_boundary`.
- Queue-time revalidation in `devices.py` verifies telemetry freshness before commands leave the queue.

### 11.2 Frontend (React / Vite)
- UI connects to backend via REST and WebSocket.
- `AppContext.tsx` provides `isDemoMode` toggle.
- **Audit Finding (`SEC-AUD-04`):** When `isDemoMode` is toggled off, `AppContext.tsx` sets `isHardwareConnected = true` and labels data source as `"Modbus RS485 Submerged Probes & Edge RTU Controller"`. In a software-only phase, this should state `"AquaIntel Core Backend / Virtual IoT Edge Runtime"`.

### 11.3 Mobile Application (React Native / Expo)
- 38 Jest unit tests passing.
- TypeScript compilation clean (`tsc --noEmit`).
- Push notification service logs graceful emulator fallback when Google Play Services are absent without crashing.

---

## 12. AI/ML Software Integration & Model Provenance

### 12.1 Disease Risk Assessment Model
- Model Identifier: `AQUAINTEL-RF-DISEASE-V1.0-SYNTHETIC`
- Provenance: Multi-Pathogen Balanced Random Forest trained on 1,200 synthetic rows (`synthetic_demo_data_NOT_FOR_VALIDATED_TRAINING.csv`).
- Performance: Overall Accuracy 55.00%, Macro F1 0.2314. EHP F1 = 0.00, Mixed F1 = 0.00.
- Transparency: Clearly documented in `ai/artifacts/model_card.md` with explicit clinical warnings that laboratory RT-qPCR is required.
- Backend Ingestion: `backend/app/api/disease.py` flags all synthetic outputs with `data_provenance = "EXPLICIT_SIMULATION_MODE"`, `clinical_confirmation_required = True`, and `actuator_control_authorized = False`.

### 12.2 Computer Vision Module (Finding `SEC-AUD-05`)
- `backend/app/core/cv_analyzer.py` uses heuristic OpenCV contour detection (capped between 12 and 65) and pseudo-random bounding boxes (`np.random.seed`).
- It is NOT a trained deep learning object detection model (e.g. YOLOv8). It carries a preliminary observation disclaimer.

### 12.3 Water-Quality Predictive Engine
- Physics-informed bio-energetic formulation combining solar radiation, photosynthesis, respiration, dilution, and Emerson (1975) water chemistry.
- Provides multi-horizon forecasts (3h, 6h, 12h, 24h, 72h, 7d) with 90% confidence uncertainty intervals.

---

## 13. Comprehensive Test Results (343 / 343 Passing)

```
========================================================================================
                          AQUAINTEL SOFTWARE TEST EXECUTION AUDIT
========================================================================================
Component               Test Framework    Target / Scope               Passed  Failed  Skipped
----------------------------------------------------------------------------------------
C++ Safety Engine       Clang++ C++17     Host Native Unit Tests           20       0        0
ESP32 Firmware Syntax   Clang++ C++17     Host Link & Typecheck             1       0        0
IoT Simulation Safety   pytest 9.1.1      Edge State Machine & LoRa        47       0        0
Backend Security & Auth pytest 9.1.1      RBAC, JWT, Tenant Isolation      15       0        0
Backend Core Biology    pytest 9.1.1      Autonomous Engine & Lifecycle    45       0        0
Backend Data Integrity  pytest 9.1.1      Sensors, Devices, Push Tokens    55       0        0
Backend Water Science   pytest 9.1.1      Emerson NH3 & Disease Telemetry  34       0        0
Backend Actuator Safety pytest 9.1.1      Safety Gate & Edge Hybrid        50       0        0
Backend AI & Climate    pytest 9.1.1      Forecasting & Climate Adapt      30       0        0
Frontend Unit Suite     Node 24 test      Forecast Validation & Safety      9       0        0
Frontend Production     Vite 8 / tsc      Production Distribution Build     1       0        0
Mobile Unit Suite       Jest 29           Safety, Auth, Stores, Comps      38       0        0
Mobile Typecheck        tsc --noEmit      Strict TypeScript Typecheck       1       0        0
----------------------------------------------------------------------------------------
TOTAL AUTOMATED SOFTWARE TESTS:                                           343       0        0
========================================================================================
```

---

## 14. Classified Audit Findings

### Finding SEC-AUD-01 [P1 — Documentation Discrepancy]
- **Summary:** Discrepancy between documentation/report claims and source code regarding authenticated cipher (AES-128-CCM vs AES-128-GCM).
- **Expected Behavior:** Architecture reports and source code must match in cryptographic naming.
- **Actual Behavior:** Report claimed AES-128-GCM, while code uniformly implements RFC 3610 AES-128-CCM.
- **Evidence:** `AQUAINTEL_PHASE_4C_6_3_AUTHENTICATED_TELEMETRY_AND_NONCE_REMEDIATION_REPORT.md` vs `iot/gateway/lora_gateway.py:7`, `iot/simulator/edge_controller.py:14`, `iot/firmware/safety_engine.hpp:119`.
- **Risk:** Potential future integration mismatch if external parties attempt to communicate via AES-GCM.
- **Remediation:** Align documentation to reflect AES-128-CCM.

### Finding SEC-AUD-02 [P1 — Firmware Security]
- **Summary:** Asymmetry between simulator and reference firmware in wall-clock expiry enforcement.
- **Expected Behavior:** Reference firmware should validate wall-clock expiry or maintain monotonic timer tracking.
- **Actual Behavior:** `esp32_pond_master.ino` binds timestamps into AAD and validates TTL range, but lacks an RTC clock-trust evaluation or wall-clock expiry check.
- **Evidence:** `iot/firmware/esp32_pond_master.ino:312-321` vs `iot/simulator/edge_controller.py:482-499`.
- **Risk:** Expired commands could theoretically execute if sequence counters were reset or manipulated.
- **Remediation:** Introduce monotonic relative timer validation (`millis()` since packet reception) or SNTP sync validation.

### Finding SEC-AUD-03 [P2 — Cryptographic Boundary]
- **Summary:** Vestigial broadcast `"ALL"` device target check in identity validation.
- **Expected Behavior:** Strict default-deny unicast targeting to provisioned device IDs.
- **Actual Behavior:** Firmware and simulator check `if target_dev != DEVICE_ID and target_dev != "ALL"`. Broadcast packets cannot share a single pre-shared key without violating key isolation.
- **Evidence:** `iot/firmware/esp32_pond_master.ino:289`, `iot/simulator/edge_controller.py:460`.
- **Risk:** Dead code creating architectural ambiguity.
- **Remediation:** Remove `"ALL"` broadcast support; enforce strict unicast targeting.

### Finding SEC-AUD-04 [P2 — Software-Only Direction]
- **Summary:** Frontend AppContext implies physical hardware connection when Demo Mode is toggled off.
- **Expected Behavior:** When physical hardware integration is deferred, the UI should not claim live Modbus RS485 connectivity.
- **Actual Behavior:** Toggling `isDemoMode` to `false` sets `isHardwareConnected = true` and labels data source as `"Modbus RS485 Submerged Probes & Edge RTU Controller"`.
- **Evidence:** `frontend/src/context/AppContext.tsx:90,105`.
- **Risk:** Misleading operators into believing physical hardware is connected.
- **Remediation:** Label non-demo data source as `"AquaIntel Core Backend / Virtual IoT Edge Runtime"`.

### Finding SEC-AUD-05 [P2 — AI/ML Model Provenance]
- **Summary:** Computer Vision module uses heuristic contours and pseudo-random bounding boxes.
- **Expected Behavior:** Deep learning object detection model with documented precision/recall.
- **Actual Behavior:** `backend/app/core/cv_analyzer.py` uses OpenCV contour approximations and pseudo-random bounding box coordinates.
- **Evidence:** `backend/app/core/cv_analyzer.py:59-93`.
- **Risk:** Demonstration heuristics could be mistaken for validated biological computer vision.
- **Remediation:** Clearly badge computer vision responses as `"HEURISTIC_DEMONSTRATION"` until a real YOLO model is trained.

### Finding SEC-AUD-06 [P3 — Code Hygiene]
- **Summary:** Python 3.15+ deprecation warnings for `datetime.utcnow()`.
- **Expected Behavior:** Use timezone-aware UTC objects (`datetime.now(timezone.utc)`).
- **Actual Behavior:** 479 test warnings emitted across SQLAlchemy and seed data for `datetime.utcnow()`.
- **Evidence:** `backend/app/seed_data.py:76,538`, `backend/app/api/ponds.py:132`.
- **Risk:** Future breakage when Python removes deprecated APIs.
- **Remediation:** Replace remaining `utcnow()` calls with `now(timezone.utc)`.

---

## 15. Software-Only Development Readiness Verdict

### FINAL VERDICT: **READY FOR SOFTWARE STABILIZATION & ADVANCED SIMULATION**

The AquaIntel platform has achieved a high degree of software stability, cryptographic rigor, and safety-gate integrity:
- **Zero test regressions:** 343 / 343 automated tests passing.
- **Database invariant preserved:** `aquaintel.db` SHA-256 invariant maintained.
- **Software First Compliant:** Zero physical hardware dependencies, zero hardware-in-the-loop assumptions.
- **Simulation Isolated:** Simulation commands are quarantined and cannot mutate production actuators.

**Recommendation:** Proceed with software stabilization and UI refinement. **Do not begin physical hardware integration.** Physical deployment remains deferred.
