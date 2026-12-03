# AquaIntel ESP32 Edge Hardware Integration Specification

**Target Platform:** AquaIntel Pond Master Edge Controller & Industrial RTU  
**Target Species:** *Litopenaeus vannamei* (Pacific White Shrimp)  
**Document Revision:** 1.1 (Phase 4C.6.2 Secure LoRa & Persistent Replay Architecture)  
**Audit Reference:** Phase 4C.6.2  

---

## 1. System Architecture Overview

The AquaIntel Pond Master Edge Controller acts as an autonomous local edge safety RTU positioned at the pond bank. It interfaces directly with field sensors, contactor relays, and LoRa transceivers to govern life-support equipment (paddlewheel aerators and auto-feeders) independent of internet or cloud connectivity.

---

## 2. Hardware Subsystem Specifications

### 2.1 Microcontroller Unit (MCU)
- **Board Variant:** ESP32-WROOM-32D (38-pin DevKit V1)
- **Core Architecture:** Dual-Core Xtensa® 32-bit LX6 running @ 240 MHz
- **Operating Voltage:** 3.3V DC logic
- **SRAM / Flash:** 520 KB SRAM / 4 MB SPI Flash
- **Hardware Watchdog:** Internal ESP32 Task Watchdog Timer (TWDT) configured to 8.0s timeout.
- **Power Supply Assumption:** `HARDWARE VALIDATION REQUIRED` (Assumed 12V/24V DC industrial solar-battery bank stepped down via buck converter to 5V/3.3V).

### 2.2 Telecommunication: Sub-GHz Packet Radio
- **Radio Module:** Semtech SX1276 LoRa Transceiver
- **Operating Frequency:** 865.2 MHz (India ISM Band IN865 compliance)
- **RF Configuration:**
  - Spreading Factor: SF10
  - Bandwidth: 125 kHz
  - Coding Rate: 4/5
  - Preamble Length: 8 symbols
  - Sync Word: `0x12`
  - CRC: Enabled on all uplink and downlink frames
- **SPI Interface Pins:**
  - `PIN_LORA_CS`: GPIO 18 (Chip Select)
  - `PIN_LORA_RST`: GPIO 14 (Hardware Reset)
  - `PIN_LORA_DIO0`: GPIO 26 (Interrupt / Packet RX)
  - `SPI SCK`: GPIO 5
  - `SPI MISO`: GPIO 19
  - `SPI MOSI`: GPIO 27

### 2.3 Water Quality Sensing Interfaces
1. **Dissolved Oxygen (DO) Optical Probe:**
   - **Model:** Industrial RS485 Modbus RTU Optical Luminescent DO Probe (e.g., DFRobot / Sensorex DO-6441 / SUP-DO7011).
   - **Hardware Interface:** UART2 (GPIO 16 RX, GPIO 17 TX) via MAX485 / SP3485 TTL-to-RS485 transceiver.
   - **Baud Rate:** 9600 bps, 8-N-1.
   - **Register:** Modbus Holding Register `0x0001` (IEEE-754 32-bit float or 16-bit integer $0.01\text{ mg/L}$ resolution).
   - **Measurement Range:** $0.00\text{ to }25.00\text{ mg/L}$.
   - **Probe Disconnect Detection:** RS485 communication timeout or Modbus exception code $\implies$ sets state to `DISCONNECTED`.
   - **Fabricated Fallback Status:** `5.8 mg/L` fallback **REMOVED**. Disconnected or unreadable probe immediately triggers `SENSOR_FAULT`.

2. **Water Temperature Sensor:**
   - **Model:** `HARDWARE VALIDATION REQUIRED` (Integrated in RS485 Optical DO probe or DS18B20 digital 1-Wire sensor).
   - **Interface:** Modbus Register `0x0002` or 1-Wire GPIO `HARDWARE VALIDATION REQUIRED`.
   - **Range:** $10.0\text{ to }45.0^\circ\text{C}$.

3. **pH Sensor:**
   - **Model:** `HARDWARE VALIDATION REQUIRED` (Industrial differential glass electrode or RS485 Modbus transmitter).
   - **Interface:** RS485 Modbus or 4-20mA via ADC `HARDWARE VALIDATION REQUIRED`.
   - **Range:** $4.0\text{ to }11.0\text{ pH}$.

4. **Salinity / Electrical Conductivity (EC) Sensor:**
   - **Model:** `HARDWARE VALIDATION REQUIRED` (Toroidal induction or 4-electrode conductivity probe).
   - **Interface:** RS485 Modbus `HARDWARE VALIDATION REQUIRED`.
   - **Range:** $0.0\text{ to }50.0\text{ ppt}$.

### 2.4 Actuator Control & Relay Outputs
1. **Aerator Contactor Relay:**
   - **GPIO Pin:** `PIN_AERATOR_RELAY` (GPIO 22).
   - **Electrical Polarity:** Active LOW industrial relay.
     - `digitalWrite(PIN_AERATOR_RELAY, LOW)`: Relay coil energized $\implies$ Motor contactor pulled in $\implies$ **AERATOR RUNNING**.
     - `digitalWrite(PIN_AERATOR_RELAY, HIGH)`: Relay coil de-energized $\implies$ Contactor released $\implies$ **AERATOR STANDBY**.
   - **Fail-Safe Startup Posture:** Asserted `LOW` on boot to guarantee emergency aeration startup.

2. **Feeder Relay:**
   - **GPIO Pin:** `PIN_FEEDER_RELAY` (GPIO 23).
   - **Electrical Polarity:** Active LOW control.
     - `digitalWrite(PIN_FEEDER_RELAY, LOW)`: Feeder circuit closed $\implies$ **FEEDING ENABLED**.
     - `digitalWrite(PIN_FEEDER_RELAY, HIGH)`: Feeder circuit open $\implies$ **FEEDING LOCKED OUT**.
   - **Fail-Safe Startup Posture:** Asserted `HIGH` on boot to prevent unverified startup feed drops.

### 2.5 Safety Interlocks & Hardware Protective Inputs
1. **Hardware Manual Emergency Toggle Switch:**
   - **GPIO Pin:** `PIN_MANUAL_SWITCH` (GPIO 34).
   - **Input Type:** Active LOW with internal pullup (`INPUT_PULLUP`).
   - **Behavior:** Physical SPST toggle switch on enclosure exterior. When flipped closed (`LOW`), hardware forces continuous emergency aeration and locks out software shutdown.

2. **Motor Thermal Overload Auxiliary Contact Feedback:**
   - **GPIO Pin:** `PIN_MOTOR_FAULT` (GPIO 35).
   - **Input Type:** Active LOW with internal pullup (`INPUT_PULLUP`).
   - **Behavior:** Auxiliary normally-open contact on thermal overload relay (OLR) or VFD fault relay. When motor trips (`LOW`), firmware detects hardware fault, locks out repeated restart attempts, and reports `MOTOR_FAULT_TRIPPED`.

3. **Contactor Auxiliary Verification Feedback:**
   - **Availability:** `HARDWARE VALIDATION REQUIRED` (Requires physical wiring of auxiliary normally-open contact to GPIO input to verify physical contact closure).

4. **Motor Current / CT Sensing Feedback:**
   - **Availability:** `HARDWARE VALIDATION REQUIRED` (Requires CT current transformer module, e.g., SCT-013 on ADC).

### 2.6 Cryptographic Key Storage & Persistent Sequence Protection (Phase 4C.6.2 / 4C.6.3 / 4C.6.3.4)
1. **Cryptographic Suite:**
   - **Algorithm:** AES-128-CCM (Counter with CBC-MAC) in accordance with RFC 3610 / NIST SP 800-38C.
   - **Key length:** 128 bits (16 octets), strictly unshared per device (1:1 key-to-device mapping enforced).
   - **Authoritative Nonce length:** 96 bits (12 octets: 4 octets deterministic SHA-256 slice of Device ID + 8 octets big-endian monotonic sequence counter).
     *(Note: An earlier draft text report incorrectly referenced `0x41 0x51 0x01 <pond_id> + 4B sequence + 4B epoch`. That format was never implemented; Format A is the sole active and authoritative protocol format across all code, schemas, and firmware).*
   - **Authentication Tag:** 128 bits (16 octets).
   - **Canonical Additional Authenticated Data (AAD):** `2.0|<device_id>|<pond_id>|<command_id>|<seq>|<policy_version>|<equipment_type>|<action>|<target_state>|<issued_at>|<expires_at>|<ttl_seconds>`.
   - **Full 64-Bit Sequence in AAD:** The sequence counter in AAD is serialized as an un-truncated 64-bit decimal string (`String((unsigned long long)seq)` in C++ and `str(seq)` in Python). Tested across the 32-bit boundary ($2^{32}-1$, $2^{32}$, $2^{32}+1$, $2^{64}-1$).
   - **Tag Verification:** 16-byte authentication tag is strictly verified prior to JSON payload parsing or parameter inspection. Any altered ciphertext or AAD field strictly fails verification.
   - **Broadcast Policy:** Broadcast target (`target_dev == "ALL"`) is strictly unsupported under per-device key architecture and is rejected with `REJECTED_UNSUPPORTED_BROADCAST`. All commands require strict unicast addressing to a provisioned device ID.

2. **Key Storage & Key Isolation:**
   - On ESP32, the device root key ($K_{dev}$) is stored in the Non-Volatile Storage (NVS) namespace `aquaintel_sec` (or `lora_sec`) under key `aes_key`.
   - Each physical node requires an independent, unshared 128-bit key. The central gateway strictly rejects registering duplicate keys across different devices (`DuplicateKeyError`).
   - Factory provisioning is performed over a secure USB serial console or via ESP-IDF NVS partition generator (`nvs_partition_gen.py`).
   - If the root key is absent in NVS, the device enters `UNPROVISIONED_SECURE_LOCKOUT`: it performs local optical DO sensing and fail-safe aeration, but physical remote downlink command execution is locked down.
   - **Key Management Assumption:** Each key has an independent sequence namespace. If flash is erased or sequence counter resets, the device key MUST be re-provisioned/rotated to guarantee zero nonce reuse.

3. **Persistent Replay Protection & Gateway Durability:**
   - **Central Gateway Sequence Persistence:** The central gateway (`LoRaGatewaySimulator`) uses a dedicated persistent SQLite sequence store (`DurableSequenceStore`) operating in WAL mode with atomic `BEGIN IMMEDIATE` reservation, process-level locking, and cryptographic record integrity hashing. Sequence counters NEVER reset to default on gateway restarts.
   - **Gateway Sequence Exhaustion:** The sequence space is bounded at $2^{64}-1$. If the counter reaches this limit, sequence allocation fails closed (`SequenceExhaustedError`) rather than wrapping around.
   - **Node Sequence Persistence Result Verification:** On the ESP32 node, `nvsPrefs.putULong64("last_seq", seq)` return value is verified to equal `sizeof(uint64_t)` (8 bytes). If the flash write fails, actuation is aborted, the sequence is not advanced, and `STORAGE_NVS_WRITE_FAILURE` is emitted.
   - **Restart Resilience:** Commands executed before reboot cannot be executed after reboot. If NVS initialization fails or flash is corrupted, the system **fails closed** (`STORAGE_NVS_INITIALIZATION_FAILURE`), blocking all remote actuations.
   - Flash endurance: ESP32 NVS sector endurance is 100,000 cycles with page wear-leveling. At 50 commands/day, flash lifespan exceeds 50 years.

4. **Software-First Status & Clock Trust Limitation:**
   - Physical hardware integration is explicitly deferred.
   - The reference ESP32 firmware compiles and links on host Clang for syntax and safety-engine verification.
   - In physical hardware without cellular/GPS RTC sync, firmware clock trust is deferred; software simulator and edge controllers strictly enforce wall-clock command expiry, clock trust, and future-timestamp tolerance (60s).

---

## 3. Strict Hardware Actuator State Boundaries

To prevent misleading claims of physical actuation verification, all documentation, telemetry, and software interfaces strictly distinguish between the following five physical states:

| Actuator State | Definition | Hardware Proof | Status in Current System |
| :--- | :--- | :--- | :--- |
| `OUTPUT_REQUESTED` | Command received, authenticated, and authorized by local safety gate. | Software state only | **IMPLEMENTED** |
| `RELAY_SWITCHED` | ESP32 GPIO pin transitioned state (`digitalWrite(PIN_AERATOR_RELAY, LOW)`). | MCU pin register | **IMPLEMENTED** |
| `CONTACTOR_CONFIRMED` | Industrial contactor auxiliary NO contact has physically pulled in. | Aux contact wiring | `HARDWARE VALIDATION REQUIRED` |
| `MOTOR_CURRENT_CONFIRMED` | Current transformer (CT) sensor measures active motor FLA current draw. | CT sensor on Phase A | `HARDWARE VALIDATION REQUIRED` |
| `PHYSICALLY_VERIFIED` | Both contactor closure and motor current draw are actively confirmed. | Aux contact + CT | `HARDWARE VALIDATION REQUIRED` |

The existing input on `PIN_MOTOR_FAULT` (GPIO 35) is an Overload Relay (OLR) thermal trip contact (`LOW = TRIPPED`). It only indicates whether an electrical fault has tripped the breaker. It does NOT provide proof of contactor closure or motor rotation.
