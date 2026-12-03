# AQUAINTEL PHASE 4C.6.2.1: INDEPENDENT EMBEDDED SECURITY, CRYPTOGRAPHY & ESP32 BUILD AUDIT

**Target System:** AquaIntel Intelligent Prawn Aquaculture Monitoring & Automation Platform  
**Target Species:** *Litopenaeus vannamei* (Pacific White Shrimp)  
**Repository Branch:** `fix/aquaintel-production-stabilization`  
**Baseline Git Commit:** `938c84709158b85487b2e4f12aea8d60ab7d7ca2`  
**Database SHA-256 Invariant:** `86ce05f2f88e32122f5a0d3c83e4bfd9862552a51ebf909feeaff914c2eec5ce`  
**Audit Role:** Independent Embedded Systems Security Auditor, Cryptography Reviewer & Firmware Safety Engineer  
**Audit Status:** STRICTLY READ-ONLY (Zero source/test edits, zero database modifications, zero toolchain installations)  

---

## 1. Executive Verdict

| Audit Dimension | Evaluated Status | Verdict |
|---|---|---|
| **Cryptographic Authentication (AES-128-CCM)** | RFC 3610 / Mbed TLS implemented, but outer plaintext provenance bypass detected | **FAIL (P0 Vulnerability)** |
| **Persistent Replay Protection (NVS Flash)** | 64-bit monotonic sequence counter committed prior to relay actuation | **PASS (Verified)** |
| **Flash Endurance Modeling** | Log-structured sector wear leveling (>300 years at 100 cmd/day) | **PASS (Verified)** |
| **ESP32 Target Cross-Compilation** | Toolchains (`pio`, `arduino-cli`, `xtensa-esp32-elf-g++`) absent on host | **TARGET BUILD NOT VERIFIED** |
| **Telemetry Provenance Ingestion** | Plaintext `water_quality_assertion` ingested without MAC tag authentication | **FAIL (P0 Vulnerability)** |
| **Policy Version 1.1 Harmonization** | Aerators harmonized; Feeder DO has minor backend (4.0) vs firmware (4.5) delta | **PASS WITH OBSERVATION (P2)** |
| **Overall Deployment Readiness** | Physical actuation gating contains critical cryptographic flaw | **BLOCKED / NOT READY FOR PRODUCTION** |

> [!CAUTION]
> **DEPLOYMENT BLOCKING FINDING (P0): Unauthenticated Telemetry Provenance Ingestion**  
> In `iot/firmware/esp32_pond_master.ino:354-364` and `iot/gateway/lora_gateway.py:119-121`, the `water_quality_assertion` payload is transmitted in plaintext in the outer JSON envelope outside the Associated Authenticated Data (AAD) and decrypted ciphertext. The firmware verifies the AES-CCM MAC tag over the command envelope, but then extracts `water_quality_assertion` directly from the unauthenticated outer JSON object (`doc["water_quality_assertion"]`). An adversary on the LoRa frequency can intercept a valid signed command, forge arbitrary water quality telemetry (e.g. inject high DO, safe pH, zero ammonia), and the firmware will ingest the falsified assertion into `latestCloudProvenance`, authorizing dangerous feeding during lethal hypoxic or toxic conditions.

> [!WARNING]
> **COMPILATION STATUS: TARGET BUILD NOT VERIFIED**  
> The host environment lacks the Xtensa cross-compiler toolchain (`xtensa-esp32-elf-gcc`, `xtensa-esp32-elf-g++`), `arduino-cli`, and `platformio`. Firmware verification in Phase 4C.6.2 was conducted exclusively via Apple Clang 21.0.0 against mock Arduino headers (`mock_arduino.hpp`). While portable C++ components compile cleanly, true target compilation for the Tensilica Xtensa LX6 dual-core core cannot be certified locally.

---

## 2. Baseline & Verification Environment

### 2.1 Git Repository & Working Tree State
- **Branch:** `fix/aquaintel-production-stabilization`
- **HEAD Commit:** `938c84709158b85487b2e4f12aea8d60ab7d7ca2` (Clean fast-forward baseline, 0 commits, 0 pushes, 0 merges).
- **Working Tree:** All uncommitted modifications preserved intact.
- **Database Integrity:**
  - File: `aquaintel.db`
  - SHA-256 Checksum: `86ce05f2f88e32122f5a0d3c83e4bfd9862552a51ebf909feeaff914c2eec5ce` (Verified 100% invariant across all audit turns).

### 2.2 Host Environment & Toolchain Inspection
- **Operating System:** Darwin 24.6.0 (macOS Sequoia / Apple Silicon arm64)
- **Host C++ Compiler:** Apple LLVM Clang version 21.0.0 (`clang-2100.0.14.7`, `/usr/bin/clang++`)
- **Python Environment:** Python 3.15.1 (`backend/venv/bin/python`, pytest 9.1.1)
- **Embedded Toolchain Audit:**
  - `arduino-cli`: **NOT FOUND** (`command not found`)
  - `pio` / `platformio`: **NOT FOUND** (`command not found`)
  - `idf.py`: **NOT FOUND** (`command not found`)
  - `xtensa-esp32-elf-gcc`: **NOT FOUND** (`command not found`)
  - `xtensa-esp32-elf-g++`: **NOT FOUND** (`command not found`)

---

## 3. Files and Functions Inspected

The independent audit conducted line-by-line inspection of the following source files:

1. [iot/firmware/safety_engine.hpp](file:///Users/jeeshan/Documents/projects/aquaintel/iot/firmware/safety_engine.hpp#L1-L156):
   - Constants, biological safety thresholds (`DO_AERATOR_LOCKOUT_MG_L = 3.8f`, `FEEDER_MIN_DO_MG_L = 4.5f`, `FEEDER_MAX_NH3_N_MG_L = 0.05f`).
   - `CryptoEngine` interface definition (Key: 16 bytes, Nonce: 12 bytes, Tag: 16 bytes).
   - `WaterQualityAssertion` struct and `ISequenceTracker` interface.
   - `evaluateActuatorSafety` prototype.

2. [iot/firmware/safety_engine.cpp](file:///Users/jeeshan/Documents/projects/aquaintel/iot/firmware/safety_engine.cpp#L1-L444):
   - Target implementation using ESP-IDF Mbed TLS (`#include "mbedtls/ccm.h"`, `mbedtls_ccm_auth_decrypt`).
   - Host mock implementation using Apple CommonCrypto (`kCCAlgorithmAES128`, `kCCOptionECBMode`, RFC 3610 parameter formatting and CBC-MAC tag computation).
   - Constant-time tag verification loop (`diff |= (computed_tag[i] ^ tag[i])`).
   - Pre-actuation safety gate implementation for aerators, feeders, and chemical dosing.

3. [iot/firmware/esp32_pond_master.ino](file:///Users/jeeshan/Documents/projects/aquaintel/iot/firmware/esp32_pond_master.ino#L1-L522):
   - NVS preferences initialization (`nvsPrefs.begin("pond_master", false)`).
   - LoRa packet reception and outer JSON parsing (`deserializeJson(doc, jsonStr)`).
   - AAD reconstruction string formatting.
   - Decryption call to `CryptoEngine::verifyAndDecrypt`.
   - **Vulnerable provenance extraction** (`doc["water_quality_assertion"]`).
   - Sequence persistence to NVS (`nvsPrefs.putULong64("last_seq", seq)`).
   - Pre-actuation safety evaluation and GPIO relay actuation.

4. [iot/gateway/lora_gateway.py](file:///Users/jeeshan/Documents/projects/aquaintel/iot/gateway/lora_gateway.py#L65-L130):
   - `build_authenticated_downlink_packet` method.
   - Nonce construction (`node_hash` via `hash(device_id)` + 8-byte sequence).
   - Canonical AAD byte construction.
   - Payload dictionary construction and `AESCCM(key, tag_length=16)` encryption.
   - Outer JSON dictionary construction appending unencrypted `water_quality_assertion`.

5. [iot/simulator/edge_controller.py](file:///Users/jeeshan/Documents/projects/aquaintel/iot/simulator/edge_controller.py#L425-L540):
   - `process_downlink_command` state machine method.
   - AES-CCM decryption and AAD reconstruction.
   - Provenance ingestion precedence logic (`packet.get(...) or params.get(...)`).
   - Sequence counter update and `evaluate_local_actuator_safety` invocation.

6. [backend/app/core/actuator_safety.py](file:///Users/jeeshan/Documents/projects/aquaintel/backend/app/core/actuator_safety.py#L50-L500):
   - Authoritative cloud `ActuatorSafetyGate`.
   - Biological thresholds: `EMERGENCY_DO_HYPOXIA_THRESHOLD = 3.8`, `MIN_FEEDING_DO_THRESHOLD = 4.0`.

7. [backend/app/api/feeding.py](file:///Users/jeeshan/Documents/projects/aquaintel/backend/app/api/feeding.py#L165-L230):
   - Feeder manual control endpoint `/api/v1/feeding/{feeder_id}/control`.
   - Invocations of `ActuatorSafetyGate.evaluate_actuator_action` and redundant legacy checks.

8. [iot/firmware/compile_firmware.sh](file:///Users/jeeshan/Documents/projects/aquaintel/iot/firmware/compile_firmware.sh#L1-L36):
   - Host compilation script invoking Apple Clang against `mock_arduino.hpp`.

---

## 4. Cryptographic Authentication & Downlink Security Audit

### 4.1 AES-128-CCM Mode Parameters
The implementation adheres to NIST SP 800-38C and RFC 3610 authenticated encryption specifications:
- **Cipher Algorithm:** AES-128 (Advanced Encryption Standard with 128-bit symmetric key).
- **Key Length ($K$):** 16 octets (128 bits).
- **Nonce Length ($N$):** 12 octets (96 bits).
- **Payload Length Field Size ($L$):** 3 octets ($15 - N = 3$, permitting payloads up to $2^{24} - 1 = 16\text{ MB}$, well exceeding LoRa's 256-byte MTU).
- **Authentication Tag Length ($M$):** 16 octets (128 bits). Tag comparison uses constant-time XOR accumulation to eliminate timing oracle vulnerabilities.

### 4.2 Target vs Host Implementation Fidelity
- **On ESP32 Target (`#if defined(ESP32)`):** Uses the hardware-accelerated Mbed TLS implementation (`mbedtls_ccm_auth_decrypt` and `mbedtls_ccm_encrypt_and_tag`).
- **On Host Native Test (`#else`):** Implements RFC 3610 block formatting ($B_0$, $B_1 \dots B_n$ with AAD encoding) on top of Apple CommonCrypto ECB primitives (`kCCAlgorithmAES128`, `kCCOptionECBMode`). Roundtrip tests verify full interoperability with Python `cryptography.hazmat.primitives.ciphers.aead.AESCCM`.

### 4.3 Associated Authenticated Data (AAD) Coverage
The canonical AAD string constructed in [lora_gateway.py:82](file:///Users/jeeshan/Documents/projects/aquaintel/iot/gateway/lora_gateway.py#L82) and verified in [esp32_pond_master.ino:326](file:///Users/jeeshan/Documents/projects/aquaintel/iot/firmware/esp32_pond_master.ino#L326) is:
```text
AAD = schema_version | device_id | pond_id | command_id | seq | policy_version | equipment_type | action | target_state
```
This binds the routing headers, target device, sequence counter, policy version, and intended physical command to the cryptographic MAC tag. Any modification of these fields in transit causes tag verification failure.

---

## 5. Vulnerability Findings & Security Assessment

### 5.1 [P0] Critical Vulnerability: Unauthenticated Telemetry Provenance Ingestion

#### Architectural Defect
In [iot/gateway/lora_gateway.py](file:///Users/jeeshan/Documents/projects/aquaintel/iot/gateway/lora_gateway.py#L89-L121):
```python
        payload_dict = {
            "amount_kg": command_data.get("amount_kg", 0.0),
            "reason": command_data.get("reason", "Autonomous dispatch")
        }
        if water_quality_assertion:
            payload_dict["water_quality_assertion"] = water_quality_assertion

        plaintext = json.dumps(payload_dict).encode("utf-8")
        ...
        encrypted = aesccm.encrypt(nonce, plaintext, aad)
        ciphertext = encrypted[:-16]
        auth_tag = encrypted[-16:]

        packet = { ... }
        if water_quality_assertion:
            packet["water_quality_assertion"] = water_quality_assertion  # <--- DUPLICATED OUTSIDE ENVELOPE
```

In [iot/firmware/esp32_pond_master.ino](file:///Users/jeeshan/Documents/projects/aquaintel/iot/firmware/esp32_pond_master.ino#L337-L364):
```cpp
    std::vector<uint8_t> pt(ctLen);
    bool authOk = CryptoEngine::verifyAndDecrypt(
        deviceRootKey, nonce, 12,
        reinterpret_cast<const uint8_t*>(aad.c_str()), aad.length(),
        ct.data(), ctLen, tag, 16, pt.data()
    );

    if (!authOk) {
        sendCommandAck(cmdId, eqCode, action, "REJECTED", "INVALID_AUTHENTICATION_TAG", ...);
        return;
    }

    // 6. Ingest Optional Water Quality Assertion from Decrypted Parameters
    if (doc.containsKey("water_quality_assertion")) {
        JsonObject wq = doc["water_quality_assertion"]; // <--- READS FROM UNPROTECTED doc INSTEAD OF pt!
        latestCloudProvenance.assertion_seq = wq["assertion_seq"] | 0;
        latestCloudProvenance.assertion_timestamp = millis();
        latestCloudProvenance.tan_mg_l = wq["tan_mg_l"] | 0.0f;
        latestCloudProvenance.salinity_ppt = wq["salinity_ppt"] | 0.0f;
        latestCloudProvenance.ph = wq["ph"] | 7.5f;
        latestCloudProvenance.calculated_nh3_n_mg_l = wq["calculated_nh3_n_mg_l"] | 0.0f;
        latestCloudProvenance.is_valid = true;
    }
```

In [iot/simulator/edge_controller.py](file:///Users/jeeshan/Documents/projects/aquaintel/iot/simulator/edge_controller.py#L492):
```python
    # 7. Ingest Water Quality Provenance if Provided
    wq = packet.get("water_quality_assertion") or params.get("water_quality_assertion")
```

#### Exploit Mechanism & Impact
1. `esp32_pond_master.ino` decrypts the ciphertext into `pt`, but `pt` is **never parsed by `ArduinoJson`**.
2. Instead, line 354 inspects `doc["water_quality_assertion"]` from the initial unauthenticated packet string.
3. Because `water_quality_assertion` is not in the AAD, an attacker with a LoRa software-defined radio (SDR) or transceiver can intercept any genuine authenticated packet (such as a periodic FEEDER `DISPENSE` command).
4. The attacker leaves `ciphertext`, `auth_tag`, `seq`, and `nonce` unchanged, but modifies or inserts `packet["water_quality_assertion"]` with fabricated benign readings (`tan_mg_l: 0.01`, `calculated_nh3_n_mg_l: 0.001`, `salinity_ppt: 15.0`, `ph: 7.8`).
5. The ESP32 verifies the AAD and tag, which succeed.
6. The ESP32 parses the modified outer JSON and marks `latestCloudProvenance.is_valid = true`.
7. The local safety gate evaluates the fabricated provenance, authorizing feeder dispensing into toxic or hypoxic water, causing mass prawn mortality.

---

### 5.2 [P1] Nonce Non-Determinism & Process Hash Randomization
In [iot/gateway/lora_gateway.py:77](file:///Users/jeeshan/Documents/projects/aquaintel/iot/gateway/lora_gateway.py#L77):
```python
node_hash = (hash(device_id) & 0xFFFFFFFF).to_bytes(4, byteorder="big")
```
- **Vulnerability:** Python's built-in `hash()` function is salted per interpreter session with a randomized seed (`PYTHONHASHSEED`). Across gateway process restarts or container redeployments, `hash("ESP32-P01")` changes unpredictably (e.g., `5663938624262440307` vs `1168091273283075671`).
- **Impact:** The 4-byte node identifier prefix in the nonce is not deterministic. Furthermore, `esp32_pond_master.ino` does not validate that the first 4 bytes of the received nonce match its provisioned identity, allowing potential cross-device nonce reuse if monotonic counters reset or wrap.
- **Required Fix:** Replace `hash(device_id)` with a deterministic cryptographic digest:
  ```python
  node_hash = hashlib.sha256(device_id.encode("utf-8")).digest()[:4]
  ```

---

### 5.3 [P1] Missing Command Expiration (`expires_at` / `ttl_seconds`) in Firmware
In [iot/schemas/command.json](file:///Users/jeeshan/Documents/projects/aquaintel/iot/schemas/command.json#L40) and [lora_gateway.py:113-114](file:///Users/jeeshan/Documents/projects/aquaintel/iot/gateway/lora_gateway.py#L113-L114), downlink commands include `expires_at` and `ttl_seconds`.
- **Vulnerability:** Neither `expires_at` nor `ttl_seconds` is included in the canonical AAD, nor are they checked in `esp32_pond_master.ino` or `edge_controller.py`.
- **Impact:** A valid authenticated command delayed in the LoRa mesh or held by an attacker for hours could still be executed if its sequence number is greater than `lastRxSequence`, violating temporal freshness requirements.
- **Required Fix:** Bind `ttl_seconds` or `expires_at` into the canonical AAD and enforce epoch/monotonic expiration before actuation.

---

### 5.4 [P2] Policy Discrepancy: Minimum Feeder DO Threshold
- In [iot/firmware/safety_engine.hpp:24](file:///Users/jeeshan/Documents/projects/aquaintel/iot/firmware/safety_engine.hpp#L24) and [iot/simulator/edge_controller.py:34](file:///Users/jeeshan/Documents/projects/aquaintel/iot/simulator/edge_controller.py#L34):
  `FEEDER_MIN_DO_MG_L = 4.5f`
- In [backend/app/core/actuator_safety.py:59](file:///Users/jeeshan/Documents/projects/aquaintel/backend/app/core/actuator_safety.py#L59) and [backend/app/api/feeding.py:208](file:///Users/jeeshan/Documents/projects/aquaintel/backend/app/api/feeding.py#L208):
  `MIN_FEEDING_DO_THRESHOLD = 4.0`
- **Analysis:** If pond dissolved oxygen is between 4.0 mg/L and 4.49 mg/L:
  - The cloud `ActuatorSafetyGate` authorizes feeding.
  - The edge ESP32 firmware rejects feeding with `REJECTED_LOW_DO_FEEDING_LOCKOUT`.
- **Required Fix:** Harmonize `ActuatorSafetyGate.MIN_FEEDING_DO_THRESHOLD` to 4.5 mg/L in `actuator_safety.py` and `feeding.py`.

---

### 5.5 [P2] Target ESP32 Cross-Compilation Unverified Locally
As documented in Section 2.2, cross-compilation binaries (`.bin` / `.elf`) for the Xtensa architecture cannot be built locally due to missing toolchains. The compilation check was performed using Apple Clang 21.0.0 on mock headers. Target toolchain validation must be executed via CI or containerized toolchains.

---

### 5.6 [P3] Redundant Legacy Checks in Feeding API
In [backend/app/api/feeding.py:203-217](file:///Users/jeeshan/Documents/projects/aquaintel/backend/app/api/feeding.py#L203-L217), manual checks for `current_do < 4.0` and `current_ammonia > 0.10` are executed *after* `ActuatorSafetyGate.evaluate_actuator_action`. While safe (defense-in-depth), they create maintainability debt.

---

## 6. Persistent Replay Protection & Flash Endurance Audit

### 6.1 Monotonic Sequence Enforcement
- **Storage Subsystem:** ESP32 Non-Volatile Storage (NVS) via Arduino `Preferences.h` (`nvsPrefs.begin("pond_master", false)`).
- **Sequence Field:** 64-bit unsigned integer (`uint64_t seq`).
- **Gating Logic:**
  ```cpp
  if (seq <= lastRxSequence) {
      sendCommandAck(cmdId, eqCode, action, "REJECTED", "DUPLICATE_OR_REPLAYED_SEQUENCE", ...);
      return;
  }
  ```
- **Pre-Actuation Persistence Timing:**
  In `esp32_pond_master.ino:367-368`:
  ```cpp
  nvsPrefs.putULong64("last_seq", seq);
  lastRxSequence = seq;
  ```
  The sequence counter is committed to flash **prior** to the local safety gate evaluation and prior to relay GPIO pin toggling.

### 6.2 Power Loss & Fault Mode Analysis
1. **Brownout / Power Cut during Flash Write:**
   ESP-IDF NVS is log-structured. An entry is marked `WRITTEN` only after data and CRC are committed. If power is interrupted mid-write, NVS discards the incomplete entry and retains the previous sequence. Because actuation occurs *after* the NVS write, power loss before or during write safely prevents actuation.
2. **Reboot Survival:**
   On boot, `setup()` reads `"last_seq"` from NVS. Replays of previously executed commands are immediately rejected.
3. **Storage Corruption Fail-Closed:**
   If NVS partition initialization fails, `nvsHealthy` is set to `false`, and all subsequent downlink commands are rejected with `STORAGE_NVS_INITIALIZATION_FAILURE`.

### 6.3 Flash Endurance Quantitative Calculation
The Phase 4C.6.2 report claimed a flash endurance of "27.4 years". The independent mathematical modeling reveals this was an excessively conservative estimate:

$$\text{Sector Size} = 4096\text{ bytes}$$
$$\text{NVS Entry Size} = 32\text{ bytes}$$
$$\text{Entries per 4 KB Sector} = \frac{4096 - 32\text{ (header)}}{32} = 126\text{ entry slots}$$

When writing a 64-bit integer (`putULong64`), NVS appends a new 32-byte slot rather than erasing the sector. A physical flash erase occurs only once every 126 writes.
- SPI Flash Endurance (Winbond W25Q32 or ESP32 internal flash): Minimum $100,000$ erase cycles per sector.
- **Single Page Write Endurance:**
  $$E_{\text{page}} = 100,000 \times 126 = 12,600,000\text{ writes}$$
- **Operational Lifespan at 100 Commands / Day:**
  $$\text{Years} = \frac{12,600,000}{100 \times 365.25} \approx 344.9\text{ years}$$
- **Multi-Page NVS Partition (24 KB, 5 active pages wear-leveled):**
  $$\text{Total Endurance} > 60,000,000\text{ writes} \implies > 1,700\text{ years}$$

**Conclusion on Flash Endurance:** Flash endurance is mathematically non-limiting (>300 years) and poses zero operational constraint for aquaculture automation.

---

## 7. ESP32 Target Build Assessment

### 7.1 Cross-Compilation Verification Status
**VERDICT: TARGET BUILD NOT VERIFIED**

The host execution environment contains only native macOS development tools. `compile_firmware.sh` executed the following steps:
1. Compiled portable C++ Safety Engine unit tests with Apple Clang 21.0.0: **PASSED (16/16 tests)**.
2. Compiled `esp32_pond_master.ino` wrapped in `test_firmware_compilation.cpp` with Apple Clang 21.0.0 and mock Arduino headers (`mock_arduino.hpp`): **PASSED (0 errors, 0 warnings)**.
3. Attempted to locate PlatformIO or Arduino-CLI: **SKIPPED (neither installed on host)**.

### 7.2 Source-Level Portability Review
Review of `esp32_pond_master.ino`, `safety_engine.hpp`, and `safety_engine.cpp` indicates:
- Mbed TLS headers (`#include "mbedtls/ccm.h"`) and functions (`mbedtls_ccm_init`, `mbedtls_ccm_setkey`, `mbedtls_ccm_auth_decrypt`, `mbedtls_ccm_free`) match ESP-IDF v4.4 and v5.1 APIs.
- PlatformIO specification in `iot/firmware/platformio.ini` uses `espressif32 @ 6.5.0` with `framework = arduino`, `sandeepmistry/LoRa @ 0.8.0`, and `bblanchon/ArduinoJson @ 6.21.3`.
- `.github/workflows/firmware_ci.yml` is properly structured to run `pio run -e esp32dev` in GitHub Actions.
- However, local verification on real Xtensa hardware target code cannot be certified without an installed embedded toolchain.

---

## 8. Telemetry Provenance & Actuator Path Analysis

### 8.1 Aerator Actuation Path
```mermaid
flowchart TD
    Cloud[Cloud Backend / Autonomous Engine] -->|Downlink Packet| Gateway[LoRa Gateway]
    Gateway -->|AES-128-CCM IN865| Edge[ESP32 Pond Master]
    Edge -->|Verify Tag & AAD| Crypto[CryptoEngine]
    Crypto -->|Check Monotonic Seq| NVS[(NVS Flash)]
    NVS -->|Local DO Probe Check| Gate[Pre-Actuation Safety Gate]
    Gate -->|Emergency Hypoxia DO < 3.8| ForceON[Force Relay ON]
    Gate -->|DO < 3.8 & Action=STOP| RejectStop[Lockout STOP]
    Gate -->|Motor Runtime < 10min| Hysteresis[Hold Runtime]
    Gate -->|Authorized| GPIO[Energize Relay Pin 26]
```
- **Aerator Safety:** Local DO probe reading takes precedence over cloud commands. Even if cloud commands `STOP`, the local gate forbids `STOP` when local probe reads $DO < 3.8\text{ mg/L}$. Emergency start overrides motor offtime cooldown when $DO < 3.0\text{ mg/L}$.

### 8.2 Feeder Actuation Path
```mermaid
flowchart TD
    Cloud[Cloud Backend / Autonomous Engine] -->|Assemble Provenance| Gateway[LoRa Gateway]
    Gateway -->|Put Assertion in Outer JSON| Downlink[Downlink Radio Frame]
    Downlink -->|LoRa Packet| Edge[ESP32 Pond Master]
    Edge -->|Verify AAD & Tag| Crypto[CryptoEngine]
    Crypto -->|EXTRACT FROM UNENCRYPTED OUTER JSON| ProvIngest[Ingest Latest Cloud Provenance]
    ProvIngest -->|Evaluate Safety| Gate[Pre-Actuation Safety Gate]
    Gate -->|Check Provenance Age < 300s| Fresh[Age Valid]
    Gate -->|Check DO >= 4.5 & 25 <= Temp <= 33.5| Bio[Bio Bounds]
    Gate -->|Check TAN <= 0.15 & NH3 <= 0.05| Toxic[Toxicity Bounds]
    Bio --> Authorized[Dispense Feed Pin 27]
    Toxic --> Authorized
```
- **Vulnerability Link:** Because provenance extraction occurs from the outer unauthenticated JSON, the entire feeder safety gate is susceptible to forged sensor metrics injected in transit.

---

## 9. Authoritative Safety Policy Harmonization Matrix

| Safety Parameter | Backend Policy (`actuator_safety.py`) | Simulator Policy (`edge_controller.py`) | Firmware Policy (`safety_engine.hpp`) | Harmonization Status |
|---|---|---|---|---|
| **Emergency Hypoxia DO Threshold** | $3.8\text{ mg/L}$ | $3.8\text{ mg/L}$ | $3.8\text{ mg/L}$ (`DO_AERATOR_LOCKOUT_MG_L`) | **HARMONIZED** |
| **Aerator Stop Lockout** | Hard lockout if $DO < 3.8$ | Hard lockout if $DO < 3.8$ | Hard lockout if $DO < 3.8$ | **HARMONIZED** |
| **Aerator Advisory Hold** | Held if $DO < 4.8$ | Held if $DO < 4.8$ | Held if $DO < 4.8$ | **HARMONIZED** |
| **Safe Aeration Hysteresis Target** | $5.5\text{ mg/L}$ | $5.5\text{ mg/L}$ | $5.5\text{ mg/L}$ | **HARMONIZED** |
| **Feeder DO Cutoff Threshold** | $4.0\text{ mg/L}$ | $4.5\text{ mg/L}$ | $4.5\text{ mg/L}$ (`FEEDER_MIN_DO_MG_L`) | **DISCREPANCY (P2)** |
| **Feeder Safe Temperature Range** | $25.0^\circ\text{C} - 33.5^\circ\text{C}$ | $25.0^\circ\text{C} - 33.5^\circ\text{C}$ | $25.0^\circ\text{C} - 33.5^\circ\text{C}$ | **HARMONIZED** |
| **Feeder TAN Toxicity Limit** | $0.15\text{ mg/L}$ | $0.15\text{ mg/L}$ | $0.15\text{ mg/L}$ | **HARMONIZED** |
| **Feeder Un-ionized NH3 Limit** | $0.05\text{ mg/L}$ | $0.05\text{ mg/L}$ | $0.05\text{ mg/L}$ | **HARMONIZED** |
| **Motor Anti-Cycling Minimum Runtime** | $600\text{ s}$ ($10\text{ min}$) | $600\text{ s}$ ($10\text{ min}$) | $600,000\text{ ms}$ ($10\text{ min}$) | **HARMONIZED** |
| **Motor Anti-Cycling Minimum Offtime** | $300\text{ s}$ ($5\text{ min}$) | $300\text{ s}$ ($5\text{ min}$) | $300,000\text{ ms}$ ($5\text{ min}$) | **HARMONIZED** |
| **Field Manual Override** | Default-deny software override | Toggles state, rejects STOP | Locks out software STOP | **HARMONIZED** |
| **Chemical Dosing Actuation** | Hard locked out (requires manual auth) | Hard locked out | Hard locked out (`REJECT_UNSUPPORTED`) | **HARMONIZED** |
| **Policy Version** | `1.1` | `1.1` | `1.1` | **HARMONIZED** |

---

## 10. Test Coverage & Verification Evidence

All test executions were conducted strictly read-only within the workspace:

### 10.1 IoT Python Simulator Tests
- **Command:** `PYTHONPATH=. ./backend/venv/bin/pytest iot/tests/test_esp32_firmware_safety.py`
- **Results:** **33 passed in 0.03s**
- **Tested Areas:**
  - Sensor validity transitions (`VALID`, `STALE`, `DISCONNECTED`, `OUT_OF_RANGE`, `SENSOR_ERROR`).
  - Aerator biological lockouts, advisory holds, runtime hysteresis, and cooldown overrides.
  - Feeder biological lockouts (missing provenance, stale provenance, low DO, thermal stress, ammonia toxicity).
  - Cryptographic authentication (valid execution, tampered tag rejection, altered ciphertext rejection, altered AAD rejection).
  - Persistent replay protection across simulated reboot and storage corruption fail-closed.

### 10.2 Host C++ Safety Engine Tests
- **Command:** `./iot/firmware/compile_firmware.sh`
- **Results:** **16 passed, 0 failed**
- **Tested Areas:**
  - `test_crypto_roundtrip`
  - `test_crypto_invalid_tag_rejection`
  - `test_crypto_altered_payload_rejection`
  - `test_crypto_altered_aad_rejection`
  - `test_persistent_sequence_protection`
  - `test_nvs_storage_corruption_fail_closed`
  - `test_aerator_stop_hypoxia_lockout`
  - `test_aerator_stop_advisory_hold`
  - `test_aerator_stop_safe_authorization`
  - `test_aerator_runtime_hysteresis_lock`
  - `test_aerator_emergency_hypoxia_start_overrides_cooldown`
  - `test_feeder_missing_provenance_lockout`
  - `test_feeder_low_do_lockout`
  - `test_feeder_toxic_nh3_lockout`
  - `test_feeder_valid_dispense`
  - `test_chemical_dosing_hard_lock`

### 10.3 Evidence Classification
- **Python Simulator Tests:** Verified (33 tests pass).
- **Host Mock C++ Tests:** Verified (16 tests pass).
- **Hardware-in-the-Loop (HIL) Tests:** 0 tests (no physical bench connected).
- **Target Xtensa Cross-Compilation:** 0 tests (toolchains missing on host).

---

## 11. Findings Classified by Severity

| Severity | ID | Component | Summary | Status |
|---|---|---|---|---|
| **P0** | SEC-01 | `esp32_pond_master.ino:354`, `lora_gateway.py:120` | Unauthenticated telemetry provenance ingestion from outer JSON outside AES-CCM MAC | **BLOCKING** |
| **P1** | SEC-02 | `lora_gateway.py:77` | Python process-salted `hash()` creates non-deterministic nonces across gateway restarts | **HIGH RISK** |
| **P1** | SEC-03 | `esp32_pond_master.ino:326` | Omission of `expires_at` / `ttl_seconds` verification in firmware | **HIGH RISK** |
| **P2** | POL-01 | `actuator_safety.py:59`, `safety_engine.hpp:24` | Feeder minimum DO threshold discrepancy: backend allows 4.0 mg/L, firmware locks out at 4.5 mg/L | **MEDIUM RISK** |
| **P2** | BLD-01 | `iot/firmware/compile_firmware.sh` | Target Xtensa binary build unverified due to missing host embedded toolchains | **MEDIUM RISK** |
| **P3** | CLN-01 | `backend/app/api/feeding.py:208` | Redundant legacy manual safety checks after `ActuatorSafetyGate` evaluation | **LOW RISK** |

---

## 12. Exact Source Code References for Findings

1. **P0 Provenance Ingestion Vulnerability:**
   - [iot/firmware/esp32_pond_master.ino#L354-L364](file:///Users/jeeshan/Documents/projects/aquaintel/iot/firmware/esp32_pond_master.ino#L354-L364)
   - [iot/gateway/lora_gateway.py#L119-L121](file:///Users/jeeshan/Documents/projects/aquaintel/iot/gateway/lora_gateway.py#L119-L121)
   - [iot/simulator/edge_controller.py#L492](file:///Users/jeeshan/Documents/projects/aquaintel/iot/simulator/edge_controller.py#L492)
2. **P1 Nonce Randomization Vulnerability:**
   - [iot/gateway/lora_gateway.py#L77](file:///Users/jeeshan/Documents/projects/aquaintel/iot/gateway/lora_gateway.py#L77)
3. **P1 Missing Command Expiration Check:**
   - [iot/firmware/esp32_pond_master.ino#L326-L352](file:///Users/jeeshan/Documents/projects/aquaintel/iot/firmware/esp32_pond_master.ino#L326-L352)
4. **P2 Feeder DO Threshold Discrepancy:**
   - [backend/app/core/actuator_safety.py#L59](file:///Users/jeeshan/Documents/projects/aquaintel/backend/app/core/actuator_safety.py#L59)
   - [iot/firmware/safety_engine.hpp#L24](file:///Users/jeeshan/Documents/projects/aquaintel/iot/firmware/safety_engine.hpp#L24)
   - [iot/simulator/edge_controller.py#L34](file:///Users/jeeshan/Documents/projects/aquaintel/iot/simulator/edge_controller.py#L34)
5. **P2 Toolchain Absence:**
   - [iot/firmware/compile_firmware.sh#L28-L32](file:///Users/jeeshan/Documents/projects/aquaintel/iot/firmware/compile_firmware.sh#L28-L32)

---

## 13. Deployment Readiness Decision

### Authoritative Verdict: **NOT READY FOR PRODUCTION DEPLOYMENT**

**Detailed Justification:**
1. **Critical Exploitation Vector:** Physical feeding actuators can be triggered during lethal low-oxygen or high-ammonia water conditions because the cryptographic envelope does not protect the water quality provenance assertion against modification or injection over LoRa.
2. **Target Binary Certification:** The firmware source has only been syntax-checked and linked using Apple Clang against mock Arduino headers; target compilation for ESP32 Xtensa has not been validated locally.
3. **Policy Inconsistency:** The backend authorizes feeding between 4.0 and 4.49 mg/L DO, while edge firmware rejects it, causing unexpected edge command rejections.

---

## 14. Recommended Smallest Next Remediation Phase (Phase 4C.6.3)

To bring AquaIntel to deployment-ready status, a narrowly scoped Phase 4C.6.3 remediation should execute the following targeted fixes:

1. **Cryptographic Provenance Protection:**
   - Remove `water_quality_assertion` from the outer JSON dictionary in `lora_gateway.py`.
   - In `esp32_pond_master.ino`, parse the decrypted plaintext buffer `pt` using `deserializeJson(paramDoc, pt.data(), pt.size())` and extract `paramDoc["water_quality_assertion"]` exclusively from the authenticated plaintext.
   - In `edge_controller.py`, extract `water_quality_assertion` exclusively from `params` (the decrypted payload).
2. **Deterministic Nonce Construction:**
   - Replace `hash(device_id)` in `lora_gateway.py` with `hashlib.sha256(device_id.encode("utf-8")).digest()[:4]`.
   - Add verification in `esp32_pond_master.ino` ensuring the first 4 bytes of `nonce` match `device_id`.
3. **Temporal Freshness Validation:**
   - Include `ttl_seconds` in the AAD calculation.
   - Reject commands whose transmission latency exceeds `ttl_seconds`.
4. **Policy Harmonization:**
   - Update `MIN_FEEDING_DO_THRESHOLD = 4.5` in `backend/app/core/actuator_safety.py` and `backend/app/api/feeding.py`.
5. **CI/Docker Target Build Verification:**
   - Run PlatformIO compilation within a standard container or CI environment to produce the final `.bin` binary.

---

**Audit Completed By:** Independent Embedded Security & Aquaculture Safety Auditor  
**Date:** 2026-11-24  
**Git Working Tree Status:** Pristine baseline preserved. 0 commits. Database intact.
