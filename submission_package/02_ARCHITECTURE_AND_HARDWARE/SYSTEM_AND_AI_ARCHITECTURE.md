# AquaIntel — System, AI Pipeline & Proposed Hardware Architecture

## 1. End-to-End System Architecture

```mermaid
flowchart LR
    UI["Web UI & Mobile Client (React 19 + Vite / Expo)"] -->|"HTTPS / REST + JWT + WS"| API["FastAPI Control & Intelligence API"]
    API --> AUTH["RBAC & Tenant Isolation (resolve_and_verify_farm)"]
    AUTH --> TELEM["Telemetry Freshness & Quality Audit"]
    API --> ENGINE["Deterministic Safety Engine (DO < 4.5 Lockout, DO < 3.2 Stop)"]
    API --> MODE_A["Mode A: Frozen ResNet-18 CV Inference"]
    API --> MODE_B["Mode B: Synthetic RF Disease Risk + Physics WQ"]
    MODE_A --> MODE_C["Mode C: Rule-Based Combined Advisory (No Score Fusion)"]
    MODE_B --> MODE_C
    TELEM --> DB["Isolated Demo SQLite / Postgres DB"]
    MODE_A --> REG["Isolated Governance Registry (OFFLINE / EXPERIMENTAL)"]
```

---

## 2. AI Hybrid Intelligence Architecture (Modes A, B & C)

```mermaid
flowchart TD
    IMG["Shrimp Image Upload / Validated Specimen"] --> PREP["224x224 Letterbox Pad + ImageNet Norm"]
    PREP --> QUAL["Quality & Integrity Gate (SHA-256 + Size/Blank Check)"]
    QUAL -->|"Pass"| RESNET["Frozen ResNet-18 Safetensors (EXP_IMB2_GROUP_BALANCED)"]
    QUAL -->|"Fail"| ABST["Abstain: UNSUPPORTED_INPUT / IMAGE_QUALITY_INSUFFICIENT"]
    RESNET --> UNC["5-Class Uncalibrated Softmax + Entropy/Conf Abstention (< 0.60)"]
    RESNET --> CAM["Layer4 Grad-CAM + BorderAttn Shortcut Metric"]

    SENS["Pond Sensor Telemetry (Freshness Check) or Explicit Simulation Sliders"] --> TAB["Tabular Feature Vector (17 Features w/ NH3 Speciation)"]
    TAB --> RF["disease_risk_pipeline.joblib (SYNTHETIC-DATA-TRAINED)"]

    UNC --> ADVISORY["Mode C Transparent Rule Engine (NO PROBABILITY FUSION)"]
    RF --> ADVISORY
    SENS --> SAFETY["Authoritative Thresholds: DO < 4.5 Lockout | DO < 3.2 Feed Stop"]
    SAFETY --> ADVISORY
```

---

## 3. Proposed Edge-to-Cloud Hardware Architecture (Academic Target Blueprint)

> [!NOTE]
> The December 4, 2026 submission is verified as a **software-only academic research prototype** backed by host C++ safety engine unit tests and ESP32 host firmware compilation. Live field farm hardware deployment remains future work.

```mermaid
flowchart TB
    SENSORS["Pond Optical & Electrochemical Probes (DO, Temp, pH, Salinity, NH3, Camera Tray)"] -->|"RS-485 / ADC"| ESP["ESP32 Pond Master Node (C++ safety_engine + Local Fail-Closed Interlocks)"]
    ESP -->|"Local Relays (DO >= 4.5 mg/L Only)"| ACT["Paddlewheel Aerators & Smart Feeders (No Chemical Dosing Hardware)"]
    ESP -->|"LoRa 865.2 MHz (AEAD Encrypted + Persistent NVS Nonce)"| GW["Raspberry Pi Edge LoRa Gateway (Local SQLite Spool / MQTT TLS)"]
    GW -->|"Offline-Resilient Sync"| CLOUD["AquaIntel Backend Platform (FastAPI + Intelligence & Monitoring)"]
```

### Key Hardware Safety Invariants (Verified in C++ Safety Engine Tests — 22/22 Passed)
1. **Local Hypoxia Interlock:** Hardware stops feeder dispatch and prevents aerator shutoff locally on ESP32 whenever dissolved oxygen drops below `4.5 mg/L` (`test_aerator_stop_hypoxia_lockout`, `test_feeder_low_do_lockout`).
2. **Cryptographic Command Protection:** Downlink actuator commands require AEAD verification (`test_crypto_invalid_tag_rejection`) and monotonic persistent NVS replay protection (`test_persistent_sequence_protection`).
3. **Hard Chemical Dosing Lock:** Automated medication or chemical dispensing is disabled in firmware (`test_chemical_dosing_hard_lock`).
