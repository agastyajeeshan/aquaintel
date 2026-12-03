# AQUAINTEL — PHASE 4C.6.3.3 NONCE SPECIFICATION AND SOURCE-CODE CONSISTENCY AUDIT REPORT
## AES-128-CCM Nonce Construction, Cryptographic Consistency & Uniqueness Verification

**AquaIntel: Intelligent Prawn Aquaculture Management Platform (*Litopenaeus vannamei*)**  
**Role:** Independent Cryptographic Security Auditor & Embedded Systems Engineer  
**Date:** 2026-11-24  
**Project Direction:** Software-Only Stabilization (Physical Hardware Postponed)  
**Audit Status:** Read-Only Verification Completed

---

## 1. Baseline Git & Database Invariants

Prior to performing this independent cryptographic verification, the Git working tree, commit state, and database integrity were verified:

| Parameter | Observed Value | Verification Status |
| :--- | :--- | :--- |
| **Git Branch** | `fix/aquaintel-production-stabilization` | Matches expected branch |
| **HEAD Commit** | `938c84709158b85487b2e4f12aea8d60ab7d7ca2` | Matches baseline commit |
| **Database Path** | `aquaintel.db` | Verified invariant |
| **Database SHA-256** | `86ce05f2f88e32122f5a0d3c83e4bfd9862552a51ebf909feeaff914c2eec5ce` | Exact bitwise match |
| **Physical Hardware** | None connected; integration explicitly deferred | Zero hardware interaction |
| **Modification Policy** | Read-Only audit; zero source edits, zero Git commits | Fully compliant |

### Cryptographic Source and Document Checksums
The SHA-256 hashes of all analyzed files are recorded below:

| File Path | SHA-256 Hash |
| :--- | :--- |
| `iot/gateway/lora_gateway.py` | `0153abaa64ec00978c8c7de0a7861dc2d4f1181af6a9ff4158e93aea8bc0aa7c` |
| `iot/simulator/edge_controller.py` | `7a1831aa48fd1ce40dbe48dccd3700b4f26ad3ff07fb330d767e70ac63295adb` |
| `iot/firmware/safety_engine.cpp` | `a46cc880dd4304bc76cc740fb95d210646b2306d4041477dd11172751a086958` |
| `iot/firmware/safety_engine.hpp` | `134ec9966753309569fea0bf3870627d7c657835dae963c1e3e289d3fef4afc5` |
| `iot/firmware/esp32_pond_master.ino` | `5b19497f25e372b828ecedfff73f83e600975e5ffcc09192bc231df28f21b684` |
| `iot/schemas/command.json` | `11306e4fc4fa05c5d45c83db852af9d9fa33252895f527e209bcb5b4235d6917` |
| `iot/schemas/telemetry.json` | `a0d4d5aa316be9268f829300b084cfb7a9e7cb21ec062ff1c9490d3d6f0900e7` |
| `iot/HARDWARE_INTEGRATION.md` | `bdd683c3fd0ebead0dedc4a626d72fc93880cf4e0b20cdda3b5280b357b18289` |
| `AQUAINTEL_PHASE_4C_6_3_2_SOFTWARE_CLEANUP_REPORT.md` | `338f1996e4b491a483a76aea023a16da3dee108d1c388c5844df6dd45d4ca46b` |

---

## 2. Exact Nonce Format in Each Implementation

An exhaustive audit of every component generating, receiving, or verifying cryptographic nonces reveals the exact byte-by-byte construction in each file:

### A. Central LoRa Gateway (`iot/gateway/lora_gateway.py`)
- **Location:** Lines 79–83 in `build_authenticated_downlink_packet()`:
  ```python
  # 12-byte Nonce construction: 4 bytes deterministic SHA-256 slice of device_id + 8 bytes monotonic sequence counter
  node_prefix = hashlib.sha256(device_id.encode("utf-8")).digest()[:4]
  seq_bytes = seq.to_bytes(8, byteorder="big")
  nonce = node_prefix + seq_bytes
  ```
- **Byte Structure (Total 12 bytes / 96 bits):**
  - **Octets 0..3 (4 bytes):** First 4 bytes of $\text{SHA-256}(\text{device\_id})$.
  - **Octets 4..11 (8 bytes):** 64-bit big-endian unsigned integer sequence counter.
- **Example:** For `device_id = "ESP32-P01"` ($\text{SHA-256}[:4] = \text{0xb422e58e}$) and `seq = 101` ($\text{0x0000000000000065}$):
  $$\text{Nonce} = \mathtt{b4\,22\,e5\,8e\,00\,00\,00\,00\,00\,00\,00\,65}$$

### B. Edge Controller Simulator (`iot/simulator/edge_controller.py`)
- **Location:** Lines 512–523 in `process_downlink_command()`:
  ```python
  nonce = bytes.fromhex(nonce_hex)
  tag = bytes.fromhex(tag_hex)
  ct = bytes.fromhex(ct_hex) if ct_hex else b""
  if len(nonce) != 12 or len(tag) != 16:
      return self._build_ack(cmd_id, eq_code, action, CommandStatus.REJECTED, "MALFORMED_SECURITY_METADATA: Invalid nonce or tag length", now)

  # Deterministic Nonce Prefix Verification
  expected_prefix = hashlib.sha256(self.device_id.encode("utf-8")).digest()[:4]
  if nonce[:4] != expected_prefix:
      return self._build_ack(cmd_id, eq_code, action, CommandStatus.REJECTED, f"REJECTED_NONCE_DEVICE_MISMATCH: Nonce prefix {nonce[:4].hex()} does not match device {self.device_id}", now)
  ```
- **Decryption Invocation (Line 529):**
  ```python
  aesccm = AESCCM(self.device_root_key, tag_length=16)
  payload_bytes = aesccm.decrypt(nonce, ct + tag, aad)
  ```
- **Verification Rule:** Expects 12 bytes; explicitly requires `nonce[0:4] == SHA-256(device_id)[:4]`.

### C. ESP32 C++ Crypto Engine (`iot/firmware/safety_engine.cpp` & `.hpp`)
- **Location:** Header declaration `safety_engine.hpp` lines 124, 148:
  ```cpp
  static constexpr size_t NONCE_SIZE = 12;
  static bool computeDevicePrefix(const char* device_id, uint8_t prefix_out[4]);
  ```
- **Location:** Implementation `safety_engine.cpp` lines 276–293:
  ```cpp
  bool CryptoEngine::computeDevicePrefix(const char* device_id, uint8_t prefix_out[4]) {
      if (!device_id || !prefix_out) return false;
  #if defined(ESP32) || defined(ARDUINO_ARCH_ESP32)
      uint8_t hash[32] = {0};
      mbedtls_sha256_context ctx;
      mbedtls_sha256_init(&ctx);
      mbedtls_sha256_starts(&ctx, 0);
      mbedtls_sha256_update(&ctx, reinterpret_cast<const uint8_t*>(device_id), std::strlen(device_id));
      mbedtls_sha256_finish(&ctx, hash);
      mbedtls_sha256_free(&ctx);
      std::memcpy(prefix_out, hash, 4);
  #else
      uint8_t hash[CC_SHA256_DIGEST_LENGTH] = {0};
      CC_SHA256(device_id, static_cast<CC_LONG>(std::strlen(device_id)), hash);
      std::memcpy(prefix_out, hash, 4);
  #endif
      return true;
  }
  ```
- **Implementation (RFC 3610 / NIST SP 800-38C in `safety_engine.cpp` lines 130–136):**
  $$B_0 = \text{Flags} \mathbin{\Vert} \text{Nonce (12 octets)} \mathbin{\Vert} l(m) \text{ (3 octets)}$$
  $$A_0 = \text{Flags} \mathbin{\Vert} \text{Nonce (12 octets)} \mathbin{\Vert} \text{Counter } 0 \text{ (3 octets)}$$
  $$A_i = \text{Flags} \mathbin{\Vert} \text{Nonce (12 octets)} \mathbin{\Vert} \text{Counter } i \text{ (3 octets)}$$

### D. ESP32 Pond Master Firmware (`iot/firmware/esp32_pond_master.ino`)
- **Location:** Lines 333–348 in `processDownlinkPacket()`:
  ```cpp
  uint8_t nonce[12] = {0};
  uint8_t tag[16]   = {0};
  if (!hexToBytes(nonceHex, nonce, 12) || !hexToBytes(tagHex, tag, 16)) {
      Serial.println("[SEC_MALFORMED_AUTH] Malformed nonce or auth_tag hex string.");
      sendCommandAck(cmdId, eqCode, action, "REJECTED", "MALFORMED_SECURITY_METADATA", aeratorRunning ? "RUNNING" : "STANDBY");
      return;
  }

  // Deterministic Nonce Device Binding Check
  uint8_t expectedPrefix[4] = {0};
  CryptoEngine::computeDevicePrefix(DEVICE_ID, expectedPrefix);
  if (memcmp(nonce, expectedPrefix, 4) != 0) {
      Serial.println("[SEC_NONCE_MISMATCH] Nonce device prefix does not match local device ID.");
      sendCommandAck(cmdId, eqCode, action, "REJECTED", "REJECTED_NONCE_DEVICE_MISMATCH", aeratorRunning ? "RUNNING" : "STANDBY");
      return;
  }
  ```
- **Decryption Invocation (Lines 364–371):**
  ```cpp
  bool authOk = CryptoEngine::verifyAndDecrypt(
      deviceRootKey,
      nonce, 12,
      reinterpret_cast<const uint8_t*>(aad.c_str()), aad.length(),
      ct.data(), ctLen,
      tag, 16,
      pt.data()
  );
  ```

### E. JSON Schema Specification (`iot/schemas/command.json`)
- **Location:** Line 23:
  ```json
  "nonce": { 
    "type": "string", 
    "description": "12-byte (96-bit) hex-encoded nonce: 4-byte deterministic SHA-256 slice of device_id + 8-byte monotonic counter." 
  }
  ```

### F. Formal Hardware Specification (`iot/HARDWARE_INTEGRATION.md`)
- **Location:** Line 105:
  ```markdown
  - **Nonce length:** 96 bits (12 octets: 4 octets deterministic SHA-256 slice of Device ID + 8 octets big-endian monotonic sequence counter).
  ```

---

## 3. Comparison with Previously Documented Formats

Two distinct nonce descriptions appear across AquaIntel records:

| Parameter | **Format A (Implemented in Source)** | **Format B (Erroneous Text Report Description)** |
| :--- | :--- | :--- |
| **Description** | `SHA-256(device_id)[:4] + 8-byte sequence` | `0x41 0x51 0x01 <pond_id> + 4-byte sequence + 4-byte epoch` |
| **Total Length** | 12 bytes (96 bits) | 12 bytes (96 bits) |
| **Octets 0..3** | 4-byte hash: `SHA-256(device_id)[:4]` | 4-byte magic: `0x41 0x51 0x01 <pond_id>` (`AQ\x01\x01`) |
| **Octets 4..7** | Upper 4 bytes of 64-bit sequence counter | 4-byte sequence counter (32-bit big-endian) |
| **Octets 8..11** | Lower 4 bytes of 64-bit sequence counter | 4-byte epoch seconds (32-bit big-endian) |
| **Found In:** | `lora_gateway.py`<br>`edge_controller.py`<br>`safety_engine.cpp`<br>`esp32_pond_master.ino`<br>`command.json`<br>`HARDWARE_INTEGRATION.md` | `AQUAINTEL_PHASE_4C_6_3_2_SOFTWARE_CLEANUP_REPORT.md` (Sec 3.1)<br>`AQUAINTEL_PHASE_4C_6_3_AUTHENTICATED_...REPORT.md` (Sec 3.1) |

### Key Audit Finding (P1): Documentation Discrepancy
- **Zero code files implement Format B.** The string `0x41 0x51` does not exist anywhere in `iot/gateway`, `iot/simulator`, `iot/firmware`, or `iot/tests`.
- Format B was inadvertently written into the prose of the Phase 4C.6.3.2 Cleanup Report.
- **If any physical device or external gateway were implemented to Format B, every packet would immediately fail verification:**
  1. `memcmp(nonce, expectedPrefix, 4)` would fail on ESP32 (`REJECTED_NONCE_DEVICE_MISMATCH`).
  2. `edge_controller.py` would reject with `REJECTED_NONCE_DEVICE_MISMATCH`.
  3. Decryption would fail (`INVALID_AUTHENTICATION_TAG`).
- **Conclusion:** **Format A is the sole, authoritative, active implementation across all software and firmware.**

---

## 4. Key Scope and Device Isolation Analysis

For AES-CCM, nonces must be strictly unique **under each key**. The security of AES-CCM hinges on device isolation:

1. **Gateway Keystore Mapping:**
   - In `lora_gateway.py`, keys are mapped by device ID string: `self.device_keys[device_id] = key_bytes`.
   - `register_device_key(device_id, key_bytes)` does **not** assert that `key_bytes` is distinct from keys assigned to other devices.
2. **Device Isolation Invariant:**
   - If each device $D_i$ has a distinct, independently generated random 128-bit key $K_i$ ($K_i \ne K_j$ for $i \ne j$), the nonce space is completely isolated per device.
   - Nonce collisions between two devices $D_1$ and $D_2$ (e.g. if both use sequence counter 101) are cryptographically irrelevant **if and only if $K_1 \ne K_2$**.
3. **What if Devices Share Keys?**
   - If two devices in the same pond share a key ($K_1 = K_2$), they rely entirely on the 4-byte hash prefix $\text{SHA-256}(D_1)[:4] \ne \text{SHA-256}(D_2)[:4]$.
   - 4 bytes = 32 bits. By the birthday paradox, a 32-bit hash collision is expected within $\approx 77,000$ devices, and second preimages can be computed with $2^{32}$ operations (seconds of compute).
   - **Mandatory Invariant:** Key sharing across devices is strictly prohibited. Each physical node must be provisioned with an independent, cryptographically random root key.

---

## 5. Sequence and Epoch Persistence Analysis

### A. Sequence Counter on ESP32 Firmware
- In `esp32_pond_master.ino`:
  - `lastRxSequence` is committed to persistent NVS flash via ESP32 Preferences:
    ```cpp
    nvsPrefs.putULong64("last_seq", seq);
    lastRxSequence = seq;
    ```
  - On device boot (`setup()`):
    ```cpp
    lastRxSequence = nvsPrefs.getULong64("last_seq", 0);
    ```
  - Incoming packets with `seq <= lastRxSequence` are rejected with `DUPLICATE_OR_REPLAYED_SEQUENCE`.
- **Finding (P1): Unchecked NVS Write Return Code:**
  - `nvsPrefs.putULong64()` returns `size_t` (number of bytes written: 8 on success, 0 on failure).
  - The return code is **not checked** in `esp32_pond_master.ino` (line 480).
  - If NVS write fails (partition full, flash block wear), `lastRxSequence` is updated only in volatile RAM. Upon reboot, the old sequence number is reloaded, and previously executed commands could be replayed.

### B. Sequence Counter on Central Gateway (CRITICAL P0 FINDING)
- In `iot/gateway/lora_gateway.py`:
  ```python
  self.device_sequences: Dict[str, int] = {}
  ```
  ```python
  def get_next_sequence(self, device_id: str) -> int:
      current = self.device_sequences.get(device_id, 100)
      next_seq = current + 1
      self.device_sequences[device_id] = next_seq
      return next_seq
  ```
- **There is ZERO persistent storage on the gateway.**
- Sequence counters exist **exclusively in volatile RAM** within the Python process.

### C. Epoch Values
- Epoch timestamps (`issued_at`, `expires_at`, `ttl_seconds`) are **not part of the nonce**.
- They are included in the JSON envelope and authenticated as part of the Canonical Additional Authenticated Data (AAD):
  ```
  2.0|<device_id>|<pond_id>|<cmd_id>|<seq>|<policy_version>|<equipment_type>|<action>|<target_state>|<issued_at>|<expires_at>|<ttl_seconds>
  ```
- Because they are in the AAD, any modification to timestamps invalidates the 16-byte authentication tag.
- However, epoch values are **not persistent** across ESP32 restarts (clock resets unless NTP/RTC is synced).

---

## 6. Restart, Rollover and Reprovisioning Analysis

| Scenario | Gateway Behavior | Node (ESP32) Behavior | Nonce Reused Under Same Key? | Impact / Severity |
| :--- | :--- | :--- | :---: | :--- |
| **Gateway Process Restart** | `self.device_sequences` resets. Device re-registered with `initial_seq=100`. Next sequence is **101**. | Holds `lastRxSequence = 500` in NVS. | **YES (CRITICAL)** | **P0:** Gateway encrypts new downlink with nonce `node_prefix || 101` under key $K$. Keystream is reused over the air. Node drops packet (`seq <= 500`), creating DoS until seq exceeds 500. |
| **ESP32 Node Reboot** | Continues increasing sequence (`seq = 501, 502...`). | Boots, reads `lastRxSequence = 500` from NVS. Accepts `seq = 501`. | **NO** | Safe. Nonces continue monotonically. |
| **ESP32 Flash Erase / Reprovisioning** | If gateway is not reset, issues `seq = 501`. | Flash erased: `lastRxSequence = 0`. Accepts `seq = 501`. | **NO** | Safe if gateway sequence was maintained. |
| **Dual Gateway + Node Reprovisioning** | Gateway restarted with default `initial_seq=100`. | Flash erased: `lastRxSequence = 0`. Accepts `seq = 101`. | **YES (CRITICAL)** | **P0:** If the same root key $K$ is re-provisioned, nonces `101, 102...` are reused and accepted by the node. |
| **Sequence Rollover ($2^{64}$)** | Sequence counter uses 8 bytes ($1.84 \times 10^{19}$). | `uint64_t` counter in NVS. | **NO** | Infeasible to exhaust $2^{64}$ at LoRa duty cycle limits (>billions of years). |
| **ESP32 AAD Truncation Bug** | Emits 64-bit integer string. | Casts `(unsigned long)seq` in AAD string (line 352). | N/A | **P2:** On 32-bit MCU, `unsigned long` truncates `seq` if `seq > 4,294,967,295`, causing AAD mismatch and tag verification failure. |

---

## 7. Nonce Uniqueness Conclusion: DISPROVED Under Gateway Restarts

### Cryptographic Theorem (RFC 3610 / NIST SP 800-38C)
> "For a given key, no nonce value may be used more than once. If a nonce value is ever repeated, the security of the AES-CCM mode is completely compromised."

### Formal Verification Finding: **NONCE UNIQUENESS FAILS**
Nonce uniqueness is **NOT guaranteed** in the current implementation due to volatile sequence tracking on the central gateway:

1. **Keystream Exposure:**  
   When the gateway process restarts, its sequence counter resets to `100`. Downlink commands are re-encrypted with sequence numbers `101, 102, ...`.
2. **Identical Nonce Emission:**  
   Because the nonce is composed of $\text{SHA-256}(\text{device\_id})[:4] \mathbin{\Vert} \text{seq}$, the gateway emits the exact same 12-byte nonce with the same 128-bit pre-shared device key:
   $$C_1 = \text{AES-CTR}(K, N_{101}, P_1)$$
   $$C_2 = \text{AES-CTR}(K, N_{101}, P_2)$$
3. **Catastrophic Confidentiality Loss:**  
   Any passive adversary capturing LoRa packets at 865.2 MHz can compute:
   $$C_1 \oplus C_2 = P_1 \oplus P_2$$
   Leaking plaintext XOR directly and enabling keystream recovery and forgery.
4. **Mitigation by Recipient Node Does Not Prevent Keystream Reuse:**  
   Although the ESP32 node correctly drops the frame because its persistent NVS counter rejects `seq <= lastRxSequence`, the transmission has already taken place over the open radio interface.

---

## 8. Audit Findings & Severity Classification

### [FINDING P0-1] Volatile Gateway Sequence Storage Leads to AES-128-CCM Nonce Reuse
- **Severity:** **P0 — Critical Cryptographic Vulnerability**
- **Component:** `iot/gateway/lora_gateway.py` lines 34–45, 73–82.
- **Vulnerability:** Sequence counters are maintained in volatile RAM dictionary (`self.device_sequences`). Gateway crash, restart, or worker respawn resets counter to `100`. Nonces repeat under the identical key $K$.
- **Impact:** Total loss of ciphertext confidentiality; Keystream reuse; CBC-MAC forgery vulnerability.

### [FINDING P1-1] Documented Nonce Format in Phase 4C.6.3.2 Report Inconsistent with Codebase
- **Severity:** **P1 — High Documentation / Specification Inconsistency**
- **Component:** `AQUAINTEL_PHASE_4C_6_3_2_SOFTWARE_CLEANUP_REPORT.md` (Section 3.1) & `AQUAINTEL_PHASE_4C_6_3_AUTHENTICATED_...REPORT.md` (Section 3.1).
- **Vulnerability:** Text report describes nonce as `0x41 0x51 0x01 <pond_id> + 4-byte sequence + 4-byte epoch` and AAD as `AQUAINTEL-CMD-V1|...`. The entire codebase (`lora_gateway.py`, `edge_controller.py`, `safety_engine.cpp`, `esp32_pond_master.ino`, `command.json`, `HARDWARE_INTEGRATION.md`) actually implements `SHA-256(device_id)[:4] + 8-byte sequence` and AAD `2.0|<device_id>|<pond_id>|<cmd_id>|<seq>...`.
- **Impact:** Misleads developers, integrators, and auditors. Firmware built according to the text report would be 100% rejected by existing gateways and firmware.

### [FINDING P1-2] Unchecked Return Value on ESP32 NVS Sequence Persistence
- **Severity:** **P1 — High Reliability & Security Finding**
- **Component:** `iot/firmware/esp32_pond_master.ino` line 480.
- **Vulnerability:** `nvsPrefs.putULong64("last_seq", seq)` return value is unverified. If write fails, sequence is updated only in volatile memory.
- **Impact:** If MCU reboots after a failed NVS write, an attacker can successfully replay the previously authorized command.

### [FINDING P2-1] 32-Bit Truncation of 64-Bit Sequence in Firmware AAD Serialization
- **Severity:** **P2 — Medium Latency Bug**
- **Component:** `iot/firmware/esp32_pond_master.ino` line 352: `String((unsigned long)seq)`.
- **Vulnerability:** `seq` is `uint64_t`, but cast to `(unsigned long)` (32 bits on ESP32).
- **Impact:** If `seq > 2^{32} - 1`, the AAD string in C++ truncates to 32 bits while Python formats the full 64-bit integer, causing all downstream authentication tags to fail verification.

### [FINDING P2-2] Absence of Unique Key Enforcement in Gateway Key Registration
- **Severity:** **P2 — Design Defense-in-Depth Finding**
- **Component:** `iot/gateway/lora_gateway.py` lines 38–44.
- **Vulnerability:** `register_device_key()` does not verify that `key_bytes` is globally unique across registered devices.
- **Impact:** If an operator mistakenly configures the same root key for multiple devices, the 4-byte hash prefix provides only 32 bits of collision resistance against cross-device nonce collision.

---

## 9. Required Minimal Remediations (For Future Implementation Phase)

To be scheduled for implementation when authorized:

1. **Gateway Monotonic Sequence Persistence (P0-1):**
   - Store `last_dispatched_seq` in a persistent store (e.g. SQLite table `gateway_device_sequences`, Redis, or disk-backed journal) committed *before* `aesccm.encrypt()` is invoked.
   - Alternatively, inject a persistent, monotonic 32-bit Gateway Epoch / Boot Counter:
     $$\text{Nonce} = \text{SHA-256}(\text{device\_id})[:4] \mathbin{\Vert} \text{BootCount}_{32} \mathbin{\Vert} \text{SeqCounter}_{32}$$
2. **Correct Historical Report Prose (P1-1):**
   - Update `AQUAINTEL_PHASE_4C_6_3_2_SOFTWARE_CLEANUP_REPORT.md` Section 3.1 to state Format A (`SHA-256(device_id)[:4] + 8-byte sequence`) and document that Format B was an inaccurate draft description.
3. **Check NVS Write Return Code (P1-2):**
   - In `esp32_pond_master.ino`:
     ```cpp
     if (nvsPrefs.putULong64("last_seq", seq) != 8) {
         Serial.println("[STORAGE_ERR] Failed to commit sequence counter to NVS flash. Rejecting actuation.");
         sendCommandAck(cmdId, eqCode, action, "REJECTED", "STORAGE_NVS_WRITE_FAILURE", aeratorRunning ? "RUNNING" : "STANDBY");
         return;
     }
     ```
4. **Fix 64-bit Sequence AAD Serialization (P2-1):**
   - Replace `String((unsigned long)seq)` with a 64-bit formatter (`uint64ToString(seq)`).
5. **Enforce Distinct Key Registration (P2-2):**
   - Add duplicate key validation in `LoRaGatewaySimulator.register_device_key()`.

---

## 10. Audit Verdict & Status

- **Cryptographic Suite:** All components consistently use **RFC 3610 AES-128-CCM** with 12-byte nonces and 16-byte authentication tags.
- **Active Nonce Format:** **Format A** (`SHA-256(device_id)[:4] + 8-byte big-endian sequence`) is uniformly implemented across all Python, C++, and Arduino components.
- **Nonce Uniqueness:** **DISPROVED** across gateway process restarts due to volatile gateway sequence counters (Finding P0-1).
- **Scope Compliance:** Strict Read-Only audit completed. Zero code modified. Database checksum invariant verified. Phase 4D deferred.
