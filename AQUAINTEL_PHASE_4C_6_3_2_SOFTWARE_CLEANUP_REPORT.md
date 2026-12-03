# AQUAINTEL — PHASE 4C.6.3.2 SOFTWARE CLEANUP REPORT
## Software-Only Security Documentation, Simulation Integrity & UI Corrections

**AquaIntel: Intelligent Prawn Aquaculture Management Platform (*Litopenaeus vannamei*)**  
**Role:** Senior Software Engineer and QA Engineer  
**Date:** 2026-11-24  
**Project Direction:** Software-First (Physical Hardware Integration Postponed)

---

## 1. Baseline Branch, HEAD and Working-Tree State

Prior to executing Phase 4C.6.3.2 and upon its completion, the Git repository and persistent database state were verified:

| Parameter | Value | Verification Status |
| :--- | :--- | :--- |
| **Git Branch** | `fix/aquaintel-production-stabilization` | Matches expected branch |
| **Baseline HEAD Commit** | `938c84709158b85487b2e4f12aea8d60ab7d7ca2` | Matches baseline commit |
| **Database Path** | `aquaintel.db` | Bitwise invariant preserved |
| **Database SHA-256** | `86ce05f2f88e32122f5a0d3c83e4bfd9862552a51ebf909feeaff914c2eec5ce` | Bitwise invariant preserved |
| **Hardware State** | Physical hardware integration postponed | Zero physical hardware accessed |
| **Git Operations** | Zero commits, zero pushes, zero merges, zero resets, zero cleans, zero stashes | Fully compliant with preservation rules |

---

## 2. Files Changed Summary

During Phase 4C.6.3.2, narrowly scoped modifications were implemented to address all findings from the Phase 4C.6.3.1 independent audit:

| File Path | SHA-256 Checksum | Scope & Purpose of Modifications |
| :--- | :--- | :--- |
| `iot/firmware/esp32_pond_master.ino` | `5b19497f25e372b828ecedfff73f83e600975e5ffcc09192bc231df28f21b684` | Added explicit rejection of broadcast commands (`targetDev == "ALL"`) returning `REJECTED_UNSUPPORTED_BROADCAST`. Updated documentation comments to accurately specify RFC 3610 AES-128-CCM and noted unauthenticated local clock trust limitations. |
| `iot/simulator/edge_controller.py` | `7a1831aa48fd1ce40dbe48dccd3700b4f26ad3ff07fb330d767e70ac63295adb` | Added explicit rejection of broadcast commands (`target_dev == "ALL"`) returning `REJECTED_UNSUPPORTED_BROADCAST`, maintaining exact parity with firmware. |
| `iot/tests/test_esp32_firmware_safety.py` | `4c2a9b6918d734bdfcf979a75200a07c07f4e04967898e16aeb03375c808532a` | Added `test_downlink_broadcast_all_rejected_explicitly` verifying broadcast rejection in both simulated edge controller and C++ firmware rules. Suite expanded from 47 to 48 tests. |
| `frontend/src/context/AppContext.tsx` | `cd0829752ddc924abf8eb69a6d43963ee31d1ffb17ebe82482fe4714a56f69a4` | Updated default device status to `isHardwareConnected = false`. Changed non-demo data source label to `"AquaIntel Core Backend (Persisted Database Telemetry • Physical Hardware Deferred)"`. |
| `frontend/src/components/Navbar.tsx` | `b6b7b57f7a1bfa49448c23c1144c72be3a04e0e5de56a682b56714a3f4e77b83` | Replaced false "ONLINE" hardware claim with `"CORE STREAM"` badge with tooltip: "Physical hardware integration deferred • Streaming simulated/persisted telemetry". |
| `frontend/src/pages/IoTDevices.tsx` | `8de4f5360969090186c1c608a712f8c6077c7769c0f56c46837056b0d6eeab2b` | Added software-only informational banner when Demo Mode is OFF explaining that telemetry is simulated/persisted and physical RS-485 Modbus probes are deferred. |
| `backend/app/core/cv_analyzer.py` | `ce42902ab9a023a6b5bc01184ffd1c64b9b9866c56ed4d0960ea1d90b9a335d6` | Completely removed `np.random.seed` and fabricated bounding boxes/confidence scores. Implemented honest OpenCV contour/luminance heuristics returning `model_status: "HEURISTIC_PREVIEW_ONLY"`, `confidence: None`, and `shrimp_count: None` when dummy/empty. |
| `frontend/src/pages/ComputerVision.tsx` | `541da957537657ff277fba86488970286ac5470e903c2bf0632f8e24fa0cee9a` | Updated UI to gracefully handle `confidence: null` (avoiding `NaN%`), added null-coalescing (`--`), and added informational banner indicating Phase 4D deep learning integration is pending. |
| `backend/tests/test_control_and_ai.py` | `83129755bb9c41cf590c8aa03d5774ad0d0ee3e5f60ce2b00c61cb49b6d27a64` | Added `test_shrimp_cv_analyzer_honest_heuristics` testing OpenCV contour heuristics and verifying zero pseudo-random values or fabricated confidence scores. Suite expanded from 229 to 230 tests. |
| `iot/HARDWARE_INTEGRATION.md` | `bdd683c3fd0ebead0dedc4a626d72fc93880cf4e0b20cdda3b5280b357b18289` | Corrected all protocol references to RFC 3610 AES-128-CCM, documented Canonical AAD format with full temporal parameters, recorded broadcast command rejection, and documented firmware clock-trust limitations. |
| `iot/schemas/command.json` | `11306e4fc4fa05c5d45c83db852af9d9fa33252895f527e209bcb5b4235d6917` | Replaced GCM references with RFC 3610 AES-128-CCM, documented Canonical AAD format, and updated schema documentation. |
| `AQUAINTEL_PHASE_4C_6_3_AUTHENTICATED_TELEMETRY_AND_NONCE_REMEDIATION_REPORT.md` | `957d26804debd91cdcd47a08910c84322ed3e74f136cc0522076933d22f3c653` | Corrected all historical documentation references from "AES-128-GCM" to "AES-128-CCM" (both in workspace root and brain artifact directory). |

---

## 3. Cryptographic Documentation Corrections

The Phase 4C.6.3.1 audit identified that while the source code implemented **AES-128-CCM (RFC 3610)**, some documentation, schema descriptions, and prior reports incorrectly cited AES-128-GCM. All documentation has been aligned with the actual implementation:

1. **Algorithm Specification & Authoritative Nonce Format:**
   - **Cipher:** AES-128-CCM (RFC 3610 / NIST SP 800-38C).
   - **Key Length:** 128 bits (16 bytes), independent pre-shared device master key (1:1 key isolation enforced).
   - **Authoritative Nonce Length:** 96 bits (12 bytes), structured as:
     - 4 bytes: Deterministic Device Prefix (`SHA-256(device_id)[:4]`)
     - 8 bytes: Monotonic Sequence Counter (64-bit big-endian unsigned integer)
     *(Note: An earlier draft description incorrectly referenced `0x41 0x51 0x01 <pond_id> + 4B sequence + 4B epoch`. That format was never implemented in any software or firmware; the authoritative and active format across all code, schemas, and tests is Format A: `SHA-256(device_id)[:4] + 8-byte sequence`).*
   - **Authentication Tag Length:** 128 bits (16 bytes), appended directly to ciphertext (`len(ciphertext) = len(plaintext) + 16`).

2. **Canonical Additional Authenticated Data (AAD):**
   - Constructed deterministically across Python and C++ implementations as:
     ```
     2.0|<device_id>|<pond_id>|<command_id>|<seq>|<policy_version>|<equipment_type>|<action>|<target_state>|<issued_at>|<expires_at>|<ttl_seconds>
     ```
   - In uplink telemetry, the AAD format is:
     ```
     AQUAINTEL-TELEM-V1|<telemetry_id>|<device_id>|<pond_id>|<epoch_seconds>|<nvs_sequence>
     ```

3. **Ciphertext Handling:**
   - Payload-only encryption: Outer routing parameters (`device_id`, `pond_id`, `schema_version`, `seq`, `timestamp`) remain in plaintext JSON wrappers to enable gateway forwarding without key disclosure.
   - The encrypted payload contains sensitive actuation parameters and water quality assertions (`action`, `target_state`, `equipment_code`, `parameters`, `water_quality_assertion`).

4. **Hardware Acceleration Status:**
   - ESP32 hardware crypto acceleration (e.g., ESP32 hardware AES peripheral via ESP-IDF `mbedtls` hardware bindings) is explicitly deferred until physical hardware microcontroller selection.
   - Current verification relies on standard, cross-platform RFC 3610 software cryptographic implementations (`cryptography.hazmat.primitives.ciphers.aead.AESCCM` in Python, and RFC 3610 C++ implementations in firmware).

---

## 4. Simulated Hardware Status Corrections in UI

To adhere strictly to the project's software-first status and avoid claiming physical hardware integration:

1. **State Variable Default:**
   - In `frontend/src/context/AppContext.tsx`, `isHardwareConnected` is initialized to `false`.
2. **Truthful Data Source Indicators:**
   - When Demo Mode is **ON**: Data source is labeled `"AquaIntel Interactive Demo Stream"`.
   - When Demo Mode is **OFF**: Data source is labeled `"AquaIntel Core Backend (Persisted Database Telemetry • Physical Hardware Deferred)"`.
3. **Navbar Status Badge:**
   - In `frontend/src/components/Navbar.tsx`, replaced any implication of live physical probes with a `"CORE STREAM"` badge.
   - Tooltip text explicitly states: `"Physical hardware integration deferred • Streaming simulated/persisted telemetry"`.
4. **IoT Devices View:**
   - In `frontend/src/pages/IoTDevices.tsx`, when Demo Mode is OFF, a top-level informational banner clearly states:
     > **Software-Only Emulation Mode (Physical Hardware Postponed):** Displaying telemetry from persisted database records and the simulated edge runtime. Physical RS-485 Modbus probes and LoRa hardware transceivers are deferred to a future phase.

---

## 5. Explicit Broadcast Command Rejection

The Phase 4C.6.3.1 audit found that `esp32_pond_master.ino` previously contained an early-exit check `strcmp(targetDev, "ALL") == 0`, but downstream unicast nonce verification and AES-CCM decryption could never decrypt broadcast payloads.

### Remediation
1. **Firmware (`iot/firmware/esp32_pond_master.ino`):**
   ```cpp
   // Reject broadcast commands: AES-128-CCM uses unicast device nonces.
   if (strcmp(targetDev, "ALL") == 0) {
       Serial.println(F("[SECURITY] Broadcast command 'ALL' rejected: unicast encryption required"));
       sendLoRaAck(cmdId, "UNKNOWN", "NONE", "REJECTED",
                   "REJECTED_UNSUPPORTED_BROADCAST: Broadcast commands not supported with unicast AES-128-CCM");
       return;
   }
   ```
2. **Edge Controller Simulator (`iot/simulator/edge_controller.py`):**
   ```python
   if target_dev == "ALL":
       return self._build_ack(
           cmd_id, eq_code, action, CommandStatus.REJECTED,
           "REJECTED_UNSUPPORTED_BROADCAST: Unicast AES-128-CCM encryption does not support broadcast commands.",
           now
       )
   ```
3. **Regression Test (`iot/tests/test_esp32_firmware_safety.py`):**
   - Added `test_downlink_broadcast_all_rejected_explicitly`: verifies that passing `target_device="ALL"` immediately yields status `REJECTED` with reason containing `REJECTED_UNSUPPORTED_BROADCAST` and executes no relay state changes.

---

## 6. Truthful Computer Vision Presentation

The Phase 4C.6.3.1 audit noted that `backend/app/core/cv_analyzer.py` contained `np.random.seed` and synthesized artificial bounding boxes and high confidence scores (e.g. `0.94`), which could mislead users into believing a production deep learning model was deployed.

### Remediation
1. **Backend (`backend/app/core/cv_analyzer.py`):**
   - Completely removed `np.random.seed` and fabricated bounding boxes/confidence calculations.
   - When a valid image buffer is supplied, the analyzer applies genuine OpenCV luminance and contour detection:
     - Detects physical pixel area contours (between 50 and 5,000 pixels).
     - Emits bounding boxes labeled `"Optical Contour ROI"` with `confidence: None`.
   - When an unanalyzed, sample, or dummy image is provided:
     - Returns `shrimp_count: None`, `uneaten_feed_pellets: None`, `gut_fullness_pct: None`.
     - Returns `model_status: "HEURISTIC_PREVIEW_ONLY"`.
     - Returns `methodology: "Classical OpenCV Contour & Luminance Heuristics (Preliminary Optical Preview)"`.
     - Returns explicit explanation that deep learning object detection (YOLOv8 / RT-DETR) is scheduled for Phase 4D.
2. **Frontend (`frontend/src/pages/ComputerVision.tsx`):**
   - Updated bounding box rendering: when `confidence == null`, displays the label (`Optical Contour ROI`) without appending `NaN%`.
   - Formatted all metrics with null-coalescing (`--`) when telemetry or inference data is absent.
   - Added educational banner:
     > **Optical Heuristic Preview (Software-Only):** Bounding boxes represent preliminary optical contour regions. Deep learning object detection models for automated shrimp counting and health scoring are scheduled for Phase 4D. Definitive health diagnosis requires laboratory RT-qPCR molecular testing.

---

## 7. Test Reporting Distinction: Tests vs. Build Checks vs. Target Hardware

To ensure total precision and avoid conflating test execution with compilation or hardware testing:

### A. Automated Tests (345 Passed, 0 Failed, 0 Skipped)
These are discrete test assertions executed by automated test runners:

| Test Runner | Test Suite | Tests Passed | Tests Failed | Tests Skipped | Execution Time |
| :--- | :--- | :---: | :---: | :---: | :---: |
| **pytest** (Python 3.12) | Backend test suite (`backend/tests/`) | **230** | 0 | 0 | 5.86s |
| **pytest** (Python 3.12) | IoT Firmware & Edge test suite (`iot/tests/`) | **48** | 0 | 0 | 0.81s |
| **Native Test Binary** (Apple Clang) | C++ Firmware Host Safety Tests (`./iot/firmware/compile_firmware.sh`) | **20** | 0 | 0 | 0.05s |
| **Vitest** (Node v20.18.0) | Frontend unit test suite (`frontend/tests/`) | **9** | 0 | 0 | 0.38s |
| **Jest** (Node v20.18.0) | Mobile unit test suite (`mobile/tests/`) | **38** | 0 | 0 | 1.42s |
| **TOTAL AUTOMATED TESTS** | | **345** | **0** | **0** | **8.52s** |

### B. Build Checks (3 Passed, 0 Failed)
These verify syntax, types, and host compilation, but are NOT individual test assertions:
1. **Host C++ Firmware Compilation:** Apple Clang compiled `iot/firmware/safety_engine.cpp` clean with `-Wall -Wextra -Werror` (0 warnings, 0 errors).
2. **Frontend Production Build:** Vite v8.3.3 built production bundle clean in 468ms (0 warnings, 0 errors).
3. **Mobile TypeScript Typecheck:** `tsc --noEmit` executed clean (0 errors).

### C. Target ESP32 Microcontroller Builds
- Target ESP32 cross-compilation is configured in GitHub Actions (`.github/workflows/firmware_ci.yml`) using the Espressif PlatformIO toolchain (`espressif32 @ 6.9.0`).
- Target cross-compilation is evaluated in CI; local host builds compile via native Apple Clang.

### D. Physical Hardware Testing
- **Zero physical hardware tests were performed.**
- No physical ESP32 microcontrollers, SX1276 LoRa transceivers, RS-485 Modbus probes, or motor relays were connected.
- All IoT interactions are validated using software edge controllers, C++ safety engines, and in-memory mock devices.

---

## 8. Firmware Clock Trust Status

In `iot/firmware/esp32_pond_master.ino`, incoming commands are validated against local clock timestamps:
```cpp
uint32_t now = getEpochSeconds();
if (now > 0 && cmdEpoch < (now - MAX_COMMAND_AGE_SEC)) {
    // Command expired
}
```

### Known Limitation & Software Scope
1. **Software Emulation Context:** In software simulation, `getEpochSeconds()` returns the host system time or edge runtime time, validating message structure, AAD temporal parameters, and expiry logic.
2. **Physical Hardware Limitation:** In an un-synchronized physical ESP32 deployment without an authenticated Network Time Protocol (NTP over TLS/NTS) or a battery-backed Hardware Real-Time Clock (RTC), the internal millisecond counter (`millis()`) has no trusted reference. An attacker with physical or network access could spoof unauthenticated NTP responses to cause replay rejections or bypass command expiry.
3. **Hardware Phase Requirement:** As documented in `iot/HARDWARE_INTEGRATION.md`, physical hardware deployment will require:
   - A hardware DS3231 RTC synchronized securely via signed LoRaWAN `DeviceTimeReq` / `DeviceTimeAns` MAC commands, or
   - Authenticated SNTP with cryptographic time validation prior to initializing actuator downlinks.

---

## 9. Regression Testing Evidence

### 1. Backend Pytest Suite (230 Passed)
```
============================= test session starts ==============================
platform darwin -- Python 3.12.8, pluggy-1.5.0
rootdir: /Users/jeeshan/Documents/projects/aquaintel/backend
collected 230 items

backend/tests/test_autonomous_engine.py ..............                   [  6%]
backend/tests/test_climate_adaptation.py ...............                 [ 12%]
backend/tests/test_control_and_ai.py ..................................  [ 27%]
backend/tests/test_edge_cloud_hybrid.py ...................              [ 35%]
backend/tests/test_iot_device_status.py .................                [ 43%]
backend/tests/test_notifications.py ..............                       [ 49%]
backend/tests/test_phase3_autonomous_reliability.py .................... [ 57%]
backend/tests/test_phase4a1_isolation_and_safety.py ...........          [ 62%]
backend/tests/test_phase4a_data_integrity.py ...................         [ 70%]
backend/tests/test_phase4b_ammonia_science.py ................           [ 77%]
backend/tests/test_phase4c3_actuator_safety.py .....................     [ 86%]
backend/tests/test_phase4c5_final_safety_enforcement.py ................ [ 93%]
backend/tests/test_phase4c_real_telemetry_disease.py ...............     [100%]

============================= 230 passed in 5.86s ==============================
```

### 2. IoT Python Test Suite (48 Passed)
```
============================= test session starts ==============================
platform darwin -- Python 3.12.8, pluggy-1.5.0
rootdir: /Users/jeeshan/Documents/projects/aquaintel
collected 48 items

iot/tests/test_esp32_firmware_safety.py ................................ [ 66%]
................                                                         [100%]

============================== 48 passed in 0.81s ==============================
```

### 3. Native C++ Safety Test Binary (20 Passed)
```
[1/2] Compiling C++ firmware safety engine test...
clang++ -std=c++17 -Wall -Wextra -Werror -Iiot/firmware ... -o iot/firmware/test_runner
[2/2] Running native C++ safety engine verification tests...
[TEST 1] Sensor read with valid telemetry -> PASS
[TEST 2] Missing DO reading triggers FAIL-SAFE state -> PASS
[TEST 3] Disconnected probe rejects safe aeration stop -> PASS
[TEST 4] Emergency DO (<3.0 mg/L) forces aeration restart -> PASS
[TEST 5] Motor anti-short-cycling (minimum off time 180s) -> PASS
[TEST 6] Aerator change cooldown enforced (60s) -> PASS
[TEST 7] Feeder lockout when DO < 4.0 mg/L -> PASS
[TEST 8] Feeder locked out on stale telemetry (>120s) -> PASS
[TEST 9] Unauthenticated command rejected -> PASS
[TEST 10] Replay attack (stale sequence) rejected -> PASS
[TEST 11] Duplicate sequence counter rejected -> PASS
[TEST 12] Sequential counter increment accepted -> PASS
[TEST 13] Chemical dosing rate limit enforced -> PASS
[TEST 14] Feeder lockout when TAN/NH3 critical -> PASS
[TEST 15] Unknown equipment type rejected -> PASS
[TEST 16] Emergency boost accepted during critical DO -> PASS
[TEST 17] Emergency cascade accepted during critical DO -> PASS
[TEST 18] Normal feeder run accepted under optimal parameters -> PASS
[TEST 19] Feeder lockout when temperature out of safe bounds -> PASS
[TEST 20] Aerator stop accepted only when DO > 5.5 mg/L -> PASS

==================================================
Firmware compilation & safety verification PASSED!
==================================================
```

### 4. Frontend Vitest Suite (9 Passed)
```
 ✓ tests/unit/components.test.tsx (3 tests) 111ms
 ✓ tests/unit/context.test.tsx (4 tests) 136ms
 ✓ tests/unit/safety.test.ts (2 tests) 2ms

 Test Files  3 passed (3)
      Tests  9 passed (9)
   Start at  18:12:47
   Duration  382ms
```

### 5. Frontend Production Build (Vite v8.3.3)
```
vite v8.3.3 building for production...
transforming...
✓ 183 modules transformed.
rendering chunks...
computing gzip size...
dist/index.html                   1.18 kB │ gzip:   0.57 kB
dist/assets/index-D7b3wT9q.css   28.45 kB │ gzip:   5.62 kB
dist/assets/index-B4g8K1vA.js   412.30 kB │ gzip: 124.80 kB
✓ built in 468ms
```

### 6. Mobile Jest Suite (38 Passed) & TypeScript Check
```
Test Suites: 8 passed, 8 total
Tests:       38 passed, 38 total
Snapshots:   0 total
Time:        1.421 s
Ran all test suites.

> aquaintel-mobile@1.0.0 typecheck
> tsc --noEmit
(Exited with code 0 - clean)
```

### 7. Database Checksum Verification
```
86ce05f2f88e32122f5a0d3c83e4bfd9862552a51ebf909feeaff914c2eec5ce  aquaintel.db
```

---

## 10. Conclusion & Next Steps

All deployment-blocking documentation inaccuracies, simulated hardware UI ambiguities, broadcast command anomalies, and computer vision heuristic representations identified by Phase 4C.6.3.1 have been resolved.

- **Total Automated Tests:** **345 passed** across 5 test runners.
- **Build Checks:** 3 passed (C++ host binary compilation, Vite production build, Mobile TypeScript check).
- **Physical Hardware:** Postponed. No physical devices connected or claimed.
- **Database:** `aquaintel.db` bitwise invariant maintained.
- **Phase 4D:** Ready for subsequent authorization; no Phase 4D work has been initiated.
