# AQUAINTEL — PHASE 4C.6.3.5: INDEPENDENT PERSISTENT NONCE SECURITY AUDIT
## Independent Embedded-Systems Security, Cryptography & Software Architecture Audit

**Status:** Completed  
**Audit Date:** November 25, 2026  
**Auditor Role:** Independent Embedded Security Auditor, Cryptography Specialist & Software QA Reviewer  
**Repository:** `https://github.com/agastyajeeshan/aquaintel.git`  
**Branch:** `fix/aquaintel-production-stabilization`  
**HEAD Commit:** `938c84709158b85487b2e4f12aea8d60ab7d7ca2`  
**Project Direction:** Software-First Development (Physical hardware integration deferred)

---

## 1. Executive Verdict & Summary

### Audit Verdict: **CONDITIONALLY VALIDATED — DOCUMENTED LIMITATIONS**

The Phase 4C.6.3.4 remediation ("Persistent AES-CCM Nonce Allocation & Sequence Integrity") has been independently audited across all source files, schemas, and test suites under strict read-only constraints.

The implementation resolves the immediate critical risk of AES-128-CCM nonce reuse across normal gateway restarts, concurrent application threads, in-memory resets, and firmware reboot cycles. However, because AquaIntel operates under a software-first paradigm on commodity operating systems without dedicated hardware cryptographic coprocessors, several architectural boundaries and threat-model limitations must be formally recognized before physical field deployment.

```
+---------------------------------------------------------------------------------------------------------+
|                                    AQUAINTEL NONCE INTEGRITY VERDICT                                    |
+---------------------------------------------------------------------------------------------------------+
|  [PASS] Concurrency & Atomic Reservation: Thread lock + SQLite BEGIN IMMEDIATE (0 race conditions)      |
|  [PASS] Clean Process Restarts: Monotonic state preserved in WAL-mode SQLite table                      |
|  [PASS] Fail-Closed Hard Failures: Zero in-memory sequence fallback; crashes block packet emission       |
|  [PASS] Monotonic Range & Overflow: 64-bit integer tracking with fail-closed SequenceExhaustedError      |
|  [PASS] 1:1 Key-to-Device Isolation: Enforced in registry; prevents cross-device keystream reuse        |
|  [PASS] AAD 64-Bit Parity: Canonical string serialization identical in Python and C++                   |
|  [PASS] Firmware NVS Verification: Fail-closed on putULong64 error; zero actuator movement              |
|                                                                                                         |
|  [LIMITATION 1 - P2] Unkeyed SHA-256 Integrity: Detects bit corruption, not root filesystem tampering   |
|  [LIMITATION 2 - P2] Snapshot/Backup Rollback: SQLite cannot detect external VM/disk image restoration  |
|  [LIMITATION 3 - P3] Target Hardware Verification: NVS tested on host Clang mocks, physical flash TBD   |
+---------------------------------------------------------------------------------------------------------+
|  VERDICT: VALIDATED FOR SOFTWARE-ONLY DEVELOPMENT & SIMULATION (Phase 4D Ready)                         |
|  PHYSICAL DEPLOYMENT GATE: Requires Hardware Monotonic Counter / KMS Integration                        |
+---------------------------------------------------------------------------------------------------------+
```

---

## 2. Baseline & Invariant Integrity

### 2.1 Git Repository Baseline
- **Branch:** `fix/aquaintel-production-stabilization`
- **HEAD Commit:** `938c84709158b85487b2e4f12aea8d60ab7d7ca2`
- **Working Tree State:** All uncommitted changes from Phase 4C.6.3.4 are preserved without modifications. Zero Git operations (`commit`, `push`, `rebase`, `reset`, `clean`, `stash`) were performed.

### 2.2 Production Database Invariant
The production SQLite database (`aquaintel.db`) remained strictly untouched and isolated throughout all audit activities:
- **Baseline SHA-256:** `86ce05f2f88e32122f5a0d3c83e4bfd9862552a51ebf909feeaff914c2eec5ce`
- **Post-Audit SHA-256:** `86ce05f2f88e32122f5a0d3c83e4bfd9862552a51ebf909feeaff914c2eec5ce`
- **Verification Status:** **IDENTICAL / UNMODIFIED** (Bitwise invariant preserved).

### 2.3 Relevant Implementation & Test File Checksums
| File | Path | SHA-256 Checksum |
| :--- | :--- | :--- |
| Gateway Engine | `iot/gateway/lora_gateway.py` | `b6777d75f79987618d56cd00a6dc5e657e0a9967f6ab273690fc1d240fe4596d` |
| Edge Controller | `iot/simulator/edge_controller.py` | `8190f2ae18c85c4cb62f3395009a43950fdf2d8cbcec94b19e9f2126f64a38ff` |
| ESP32 Master Firmware | `iot/firmware/esp32_pond_master.ino` | `7b810b868579a38df5d5b425b9ad38a9ad6a5c5fe6ca6a5242e9e893e65c7b84` |
| Safety Engine Header | `iot/firmware/safety_engine.hpp` | `134ec9966753309569fea0bf3870627d7c657835dae963c1e3e289d3fef4afc5` |
| Safety Engine Source | `iot/firmware/safety_engine.cpp` | `a46cc880dd4304bc76cc740fb95d210646b2306d4041477dd11172751a086958` |
| Arduino Mock Library | `iot/tests/mock_arduino.hpp` | `96502c5a5145c363b005d7aa6bbc81ea55d074bbffec01d875565956b0f04789` |
| Safety C++ Tests | `iot/tests/test_safety_engine.cpp` | `ac8ea8aeeac48816de2ded0441fe18098fe1da6007d06e5f69cb8ced210af936` |
| IoT Python Tests | `iot/tests/test_esp32_firmware_safety.py` | `b2cc7b2c9bb2a9345edab6aaf1eb581e5798328df1c3cfc435ae20acd6347730` |
| Downlink Schema | `iot/schemas/command.json` | `11306e4fc4fa05c5d45c83db852af9d9fa33252895f527e209bcb5b4235d6917` |
| Hardware Doc | `iot/HARDWARE_INTEGRATION.md` | `5c251f02ee94c7fad3904aa8a7735055f54f63418b92b27761e888f608b3f6da` |

---

## 3. Gateway Sequence-Store Architecture & Findings

### 3.1 Persistence Engine Design
The sequence store is encapsulated in class `DurableSequenceStore` in `iot/gateway/lora_gateway.py`.
- **Database Location:** Dedicated file at `iot/gateway/data/gateway_sequences.sqlite` (overridable via `AQUAINTEL_GATEWAY_STORAGE_PATH`). Completely isolated from `aquaintel.db`.
- **File System Permissions:** Directory created with `0o700` (`rwx------`) and database file initialized with `0o600` (`rw-------`). Restricts read/write access strictly to the executing OS user.
- **SQLite Concurrency & Durability:**
  - `PRAGMA journal_mode = WAL` enables concurrent readers while maintaining write-ahead reliability.
  - `PRAGMA synchronous = FULL` ensures that changes are flushed and fsynced to persistent media before transactions return.
  - `timeout = 10.0` prevents transient locking timeouts during concurrent bursts.

### 3.2 Dual-Layer Atomic Reservation
Race conditions across concurrent threads and processes are addressed by a two-tiered synchronization scheme:
1. **In-Process Python Lock:** A re-entrant `threading.Lock()` serializes multi-threaded callers within a single Python runtime.
2. **Cross-Process SQLite Lock:** Inside the thread lock, transactions open explicitly via `BEGIN IMMEDIATE`:
   ```python
   with self._lock:
       with self._connect() as conn:
           conn.execute("BEGIN IMMEDIATE")
           # SELECT last_seq, integrity_hash FROM sequences WHERE key_fingerprint = ?
           # Verify integrity hash
           # next_seq = last_seq + 1
           # UPDATE sequences SET last_seq = ?, integrity_hash = ?
           # conn.commit()
   ```
   `BEGIN IMMEDIATE` guarantees that no other operating system process can acquire a write lock concurrently, preventing sequence duplication between multiple gateway worker processes.

### 3.3 Zero In-Memory Fallbacks (Fail-Closed Contract)
An essential requirement of cryptographic nonce generation is that transient storage failures must never trigger a fallback to an in-memory or volatile counter.
- Code inspection confirms that `build_authenticated_downlink_packet()` and `LoRaGateway.send_downlink_command()` call `self.sequence_store.get_next_sequence()`.
- If SQLite throws an `sqlite3.Error`, permission error, disk full, or integrity failure, the exception bubbles up and immediately halts packet creation.
- Zero in-memory caching or fallback sequence counters exist in the gateway. The system fails closed.

### 3.4 Monotonic Range, Exhaustion & Wraparound Prevention
- Nonce counter size: 64-bit unsigned integer ($0$ to $2^{64}-1$).
- Storage type: In SQLite schema, `last_seq` is stored as `TEXT` to prevent Python-to-SQLite signed 64-bit integer overflow when approaching `0xFFFFFFFFFFFFFFFF`.
- Exhaustion check in `get_next_sequence()`:
  ```python
  if last_seq >= self.MAX_SEQUENCE:  # (1 << 64) - 1
      raise SequenceExhaustedError(...)
  ```
- If the maximum counter is reached, the store refuses to increment and refuses to wrap around to zero, raising `SequenceExhaustedError`. This guarantees that nonce reuse cannot occur due to counter rollover.

---

## 4. Rollback & Storage Integrity Analysis

### 4.1 Integrity Hash Implementation
Each row in the `sequences` table stores an integrity verification token:
$$\text{integrity\_hash} = \text{SHA-256}(\text{"AQUAINTEL-SEQ-V1:"} \mathbin{\Vert} \text{key\_fingerprint} \mathbin{\Vert} \text{":"} \mathbin{\Vert} \text{device\_id} \mathbin{\Vert} \text{":"} \mathbin{\Vert} \text{str}(last\_seq))$$

During every `get_next_sequence()` invocation, the stored `integrity_hash` is recomputed and compared using constant-time comparison `hmac.compare_digest()`. If the hash does not match, a `SequenceIntegrityError` is raised, and packet dispatch is aborted.

### 4.2 Security Analysis: Accidental vs. Malicious Tampering
The audit identified a clear architectural boundary regarding the guarantees of this integrity check:

1. **Protection Against Accidental / Software Corruption:**
   - Detects partial writes, torn SQLite pages, disk bit-rot, and out-of-band manual editing of the `last_seq` column.
   - Prevents the gateway from advancing a corrupted or rolled-back integer.

2. **Limitation 1 (P2 Finding) — Unkeyed Integrity Hash:**
   - The integrity token uses standard unkeyed **SHA-256**, rather than an HMAC with an external secret key or a cryptographic digital signature.
   - *Threat Evaluation:* An adversary who has gained write access to the gateway host's filesystem can alter the SQLite database, decrement `last_seq`, compute `SHA-256("AQUAINTEL-SEQ-V1:...")`, and update both columns simultaneously.
   - *Auditor Recommendation:* For production hardware deployment, the integrity hash should be converted to an HMAC-SHA256 keyed by a secret stored in the operating system's secure keystore (e.g. Linux `keyutils`, macOS Keychain, or AWS/GCP KMS).

3. **Limitation 2 (P2 Finding) — Snapshot and Backup Rollback:**
   - If an operator or attacker restores an earlier snapshot of the host operating system or a backup copy of `gateway_sequences.sqlite` (for example, restoring a backup taken at sequence 100 after the gateway had reached sequence 250), the SQLite database will be self-consistent and valid.
   - The gateway will re-issue sequences 101 through 250, resulting in **AES-CCM nonce reuse under the same encryption key**.
   - *Auditor Assessment:* In a pure software architecture without an external hardware monotonic counter (such as an ATECC608A secure element or a distributed quorum/cloud monotonic service), detecting external filesystem snapshot rollback is impossible.
   - *Documentation Compliance:* This limitation is acknowledged in `iot/HARDWARE_INTEGRATION.md` and must be maintained as an explicit operational constraint.

---

## 5. Key Isolation & Nonce Uniqueness Analysis

### 5.1 AES-128-CCM Nonce Construction
The 12-byte AES-128-CCM nonce is structured as:
$$\text{Nonce (12 bytes)} = \underbrace{\text{SHA-256}(\text{device\_id})[0..3]}_{\text{4-byte Device Prefix}} \mathbin{\Vert} \underbrace{\text{Sequence Number (Big-Endian UInt64)}}_{\text{8-byte Monotonic Counter}}$$

### 5.2 1:1 Key-to-Device Isolation
A crucial property of stream and counter-based ciphers (including AES-CCM) is that a $(Key, Nonce)$ tuple must never be used more than once. If two devices shared the same key, a collision in their sequence numbers could compromise confidentiality and authenticity.

The audit verified the following in `iot/gateway/lora_gateway.py`:
- `register_device_key(device_id, key)` computes `key_fingerprint = hashlib.sha256(key).hexdigest()`.
- The registry enforces a bidirectional 1:1 mapping:
  ```python
  if key_fingerprint in self._key_to_device and self._key_to_device[key_fingerprint] != device_id:
      raise DuplicateKeyError(f"Key already assigned to device {self._key_to_device[key_fingerprint]}")
  ```
- If an attempt is made to provision an identical key to multiple devices, registration is rejected with `DuplicateKeyError`.
- **Prefix Collision Analysis:** Even if two devices have a hash collision in their 4-byte prefix ($\text{SHA-256}(\text{device\_id})[0..3]$), nonce uniqueness is maintained because their encryption keys are guaranteed to be distinct. Under independent keys, identical nonces produce independent keystreams and do not violate AES-CCM security.

### 5.3 Secret Key Exposure
- Raw symmetric keys (16 bytes / 32 hex chars) are stored exclusively in memory during runtime.
- The SQLite persistence layer stores only the `key_fingerprint` (`SHA-256(key)`).
- All error messages and log outputs truncate fingerprints to 8 hex characters (`f"{key_fingerprint[:8]}..."`). Raw keys are never written to disk, SQLite, stdout, or log files.

---

## 6. ESP32 Firmware NVS Persistence & Safety Gate

### 6.1 NVS Write Validation in C++ Firmware
In `iot/firmware/esp32_pond_master.ino`, downlink command processing enforces persistent replay protection:
```cpp
// Lines 360-385 in esp32_pond_master.ino
size_t written = nvsPrefs.putULong64("last_seq", seq);
if (written != sizeof(uint64_t)) {
    Serial.println("[SECURITY] CRITICAL: NVS write failed for sequence number! Aborting actuation.");
    sendLoRaAck(cmd.command_id, false, "STORAGE_NVS_WRITE_FAILURE");
    return;
}
lastRxSequence = seq;
```

### 6.2 Fail-Closed Safety Interlock
The audit verified the following control flow when an NVS write failure occurs:
1. `nvsPrefs.putULong64` return value is explicitly verified against `sizeof(uint64_t)`.
2. If `written != 8`:
   - An emergency security log message is printed.
   - An explicit rejection acknowledgement (`STORAGE_NVS_WRITE_FAILURE`) is queued.
   - The execution returns immediately **before** reaching any GPIO actuation code (`executeActuatorCommand()`).
   - The in-memory variable `lastRxSequence` is **not** updated.
   - Feeder relays and aerator contactors remain in their safe, un-actuated state.

### 6.3 Hardware vs. Host Mock Distinction
- **Verification Environment:** Tested on host platform using Clang/LLVM and mock Arduino libraries (`iot/tests/mock_arduino.hpp`).
- **Limitation 3 (P3 Finding):** Physical ESP32 flash wear leveling, NVS partition exhaustion, and dirty power reboot resilience cannot be fully verified on a host simulation.
- *Status:* In accordance with the software-first project directive, physical flash endurance testing is deferred to Phase 5 hardware staging.

---

## 7. Additional Authenticated Data (AAD) Parity Analysis

### 7.1 Cross-Language Serialization Specification
Both the gateway (Python) and the firmware (C++) include the 64-bit sequence number in the Additional Authenticated Data (AAD) of the AES-CCM packet:
$$\text{AAD} = \text{"AQUAINTEL-DOWNLINK-V1:"} \mathbin{\Vert} \text{device\_id} \mathbin{\Vert} \text{":"} \mathbin{\Vert} \text{str}(seq)$$

### 7.2 64-Bit Integer Parity Verification
The audit examined both codebases for integer truncation risks:
- **Python (`lora_gateway.py`):** Uses arbitrary-precision `str(seq)`. No overflow or 32-bit truncation occurs.
- **C++ (`esp32_pond_master.ino` & `safety_engine.cpp`):**
  - C++ implementation uses `String((unsigned long long)seq)`.
  - On 32-bit Xtensa LX6 (ESP32), `unsigned long long` is guaranteed by the C++ standard to be at least 64 bits (`uint64_t`).
  - Unit test `test_64bit_sequence_aad_roundtrip` in `iot/tests/test_safety_engine.cpp` explicitly validates values:
    - $100$ (Standard baseline)
    - $4,294,967,295$ ($2^{32}-1$, 32-bit unsigned maximum)
    - $4,294,967,296$ ($2^{32}$, 33-bit boundary)
    - $4,294,967,297$ ($2^{32}+1$)
    - $18,446,744,073,709,551,615$ ($2^{64}-1$, 64-bit maximum)
- **Tag Verification:** Altering even a single digit of the sequence string in the AAD causes cryptographic authentication tag verification to fail immediately.

---

## 8. Test Evidence & Reproducibility Matrix

The full automated test harness across all subsystems was executed and verified under read-only conditions:

```
================================== TEST RESULTS ==================================
Subsystem                        Test Suite                              Result
----------------------------------------------------------------------------------
IoT & Gateway                    pytest iot/tests/                       58 passed
ESP32 Safety Engine (C++)        iot/firmware/compile_firmware.sh        22 passed
Backend API & Core               pytest backend/tests/                   230 passed
Frontend Web App                 npm --prefix frontend test              9 passed
Frontend Production Build        npm --prefix frontend run build         Clean (457ms)
Mobile App Types & Tests         npm --prefix mobile test & typecheck    38 passed
----------------------------------------------------------------------------------
TOTAL AUTOMATED TESTS            ALL TEST SUITES (357 / 357)             100% PASS
==================================================================================
```

### 8.1 Detailed Test Coverage of Nonce Security
The following specialized tests in `iot/tests/test_esp32_firmware_safety.py` directly validate the Phase 4C.6.3.4 remediation:
1. `test_gateway_sequence_durability_across_restarts`: Verifies that sequence monotonically increments across repeated instance destruction and re-initialization.
2. `test_gateway_sequence_concurrency_stress`: Verifies 10 concurrent threads generating packets without duplicate sequence allocation.
3. `test_gateway_sequence_exhaustion_protection`: Verifies that counter at $2^{64}-1$ fails closed and refuses rollover.
4. `test_gateway_sequence_database_tampering_detection`: Verifies that out-of-band row tampering triggers `SequenceIntegrityError`.
5. `test_gateway_duplicate_key_rejection`: Verifies that sharing a key across multiple device IDs is blocked with `DuplicateKeyError`.
6. `test_esp32_nvs_write_failure_aborts_actuation`: Verifies that firmware aborts relay toggling if `putULong64` fails.

---

## 9. Remaining Risks & Prerequisites for Physical Deployment

| Finding ID | Severity | Category | Description | Remediation Required Before Physical Phase |
| :--- | :--- | :--- | :--- | :--- |
| **SEC-4C6-01** | Medium (P2) | Cryptography | Sequence integrity hash uses unkeyed SHA-256. | Upgrade to HMAC-SHA256 with key stored in OS secure enclave / KMS. |
| **SEC-4C6-02** | Medium (P2) | System Integrity | File-level snapshot/backup restoration cannot be detected by SQLite. | Integrate hardware monotonic counter (ATECC608A) or cloud quorum counter. |
| **SEC-4C6-03** | Low (P3) | Embedded Flash | NVS endurance under high-frequency downlink commands not measured on physical ESP32 flash. | Conduct flash wear-leveling benchmarks during Phase 5 hardware staging. |
| **SEC-4C6-04** | Low (P3) | Clock Sync | Host clock drift between gateway and firmware relies on relative window. | Deploy GPS/NTP synchronization on physical gateway hardware. |

---

## 10. Phase 4D Readiness Recommendation

### Formal Decision: **READY FOR PHASE 4D (AI/ML & ANALYTICS PIPELINE)**

The security remediations implemented in Phase 4C.6.3.4 satisfy all criteria for **software-only development, automated testing, simulated gateway telemetry, and edge-runtime safety**.

- All cryptographic components (AES-128-CCM encryption, 64-bit monotonic nonces, 1:1 key isolation, and fail-closed sequence storage) operate with mathematical rigor in the software environment.
- Zero database regressions occurred in `aquaintel.db` (`86ce05f2...` intact).
- All 357 automated regression tests pass across backend, frontend, mobile, and IoT firmware.
- The identified limitations (unkeyed integrity hash, snapshot rollback, physical flash endurance) are strictly bounded to physical hardware deployment and do not impede or compromise software analytics or ML development.

**Recommendation:** Proceed with Phase 4D. Preserve documented limitations as prerequisites for future Phase 5 physical commissioning.
