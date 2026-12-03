# AquaIntel — 5-Minute Live Demonstration Script

**Total Target Time:** 5 minutes (300 seconds)  
**Environment:** Isolated local demo (`http://127.0.0.1:5173` or `:5174` + `http://127.0.0.1:8000`)

---

## [0:00 – 0:30] 1. Project Introduction & Problem Statement
- Introduce **AquaIntel**, an intelligent aquaculture software research prototype targeting *Litopenaeus vannamei* farms.
- Highlight the core problem: sudden dissolved oxygen drops, unionized ammonia toxicity ($\text{NH}_3$), and delayed recognition of WSSV/Black Gill/Yellow Head lesions cause severe farm losses, while naive AI automation poses physical hypoxia risks if coupled directly to feeders/actuators.
- Open the Login / Operator Switcher (`Navbar` profile pill) briefly to illustrate RBAC and tenant scoping, then sign into Command Center.

## [0:30 – 1:15] 2. AquaIntel Dashboard & Water Quality Monitoring
- Show **Command Center** (`Dashboard`): highlight normal ponds (Pond 01–03: `GREEN`, DO ~6.4 mg/L) alongside Pond 08 (`RED` status: DO 3.4 mg/L, elevated TAN 0.16 mg/L).
- Switch to **Water Quality** and **Ponds Fleet**: inspect 24-hour diurnal curves, telemetry freshness badges (`PERSISTED_OBSERVATIONS` vs `SIMULATED`), and fail-closed `INSUFFICIENT_DATA` / `STALE_DATA` protection.
- Touch briefly on **Climate Adaptation** multi-horizon DO forecast bands.

## [1:15 – 2:00] 3. Sensor-Based Disease Risk (Mode B)
- Open **Disease Intelligence** and select **MODE B — Environmental Risk ML**.
- Emphasize provenance upfront: powered by `ai/artifacts/disease_risk_pipeline.joblib`, explicitly tagged **SYNTHETIC-DATA-TRAINED • EXPERIMENTAL**.
- Move telemetry sliders (`DO = 3.4 mg/L`, `Temp = 26.5 °C`, `TAN = 0.12 mg/L`, `Mortality = 18`) and toggle between manual simulated readings and live pond telemetry. Note automatic unionized $\text{NH}_3$ calculation from pH, temperature, salinity, and TAN.

## [2:00 – 2:55] 4. Image-Based Computer Vision (Mode A)
- Open **Computer Vision** (`Mode A: Trained ResNet-18 Disease Pathology`).
- Explain our real 2,148-image Phase 4D.5.1/4D.5.2 pipeline (`EXP_IMB2_GROUP_BALANCED`, `resnet18` safetensors bundle).
- Click a curated validation specimen (e.g., `WSSV` or `BLACK_GILL`) or upload a shrimp image: display 5-class probabilities (`HEALTHY`, `WSSV`, `BLACK_GILL`, `YELLOW_HEAD_DISEASE`, `BLACK_GILL_AND_WSSV`), CPU latency (`~7.8 ms` median), uncertainty abstention threshold (`< 0.60`), and **Grad-CAM saliency overlay** showing carapace focus and outer-border attention warnings (`BorderAttn`).

## [2:55 – 3:40] 5. Combined Disease Intelligence (Mode C) & AI Recommendations
- Return to **Disease Intelligence** and select **MODE C — Combined Intelligence**.
- Show **Mode A** (visual specimen + Grad-CAM) and **Mode B** (environmental risk) side-by-side feeding **Mode C transparent rule-based advisory**.
- Stress the scientific boundary: **`NO_PROBABILITY_FUSION_SIDE_BY_SIDE_RULE_ADVISORY`** (`combined_disease_probability = null`)—we never multiply or blend incompatible CV and tabular scores into a fake pathogen probability.
- Point out prioritized non-destructive recommendations (RT-qPCR laboratory confirmation, check-tray physical inspection, aeration stabilization).

## [3:40 – 4:15] 6. Intelligent Feeding Safety Lockout & Growth Predictions
- Lower DO slider to `3.0 mg/L` (`Mode C` safety panel turns red: **`LOCKOUT ACTIVE` (`DO < 4.5 mg/L`)** and **`STOP ADVISORY ACTIVE` (`DO < 3.2 mg/L`)**), then visit **Smart Feeding** on Pond 08 to demonstrate low-DO feeding lockout vs Pond 01 normal feeding calculations.
- Switch briefly to **Growth Analytics**, **Alert Center**, **IoT Edge Devices**, and **MLOps Studio** showing fleet alerts, device heartbeats, and `EXPERIMENTAL / OFFLINE` registry gating.

## [4:15 – 5:00] 7. Model Results, Proposed Hardware & Honest Limitations
- Summarize Phase 4D.5.2 metrics: **82.15% validation / 81.54% frozen independent test accuracy** (`0.7655` Macro F1, `0.7925` group Macro F1, `7.842 ms` latency; **zero post-test tuning**).
- Summarize proposed ESP32 + LoRa hardware interlock architecture (22/22 C++ safety engine unit tests + firmware compile check verified on host).
- Close candidly on limitations and future scope: `0` verified *L. vannamei* photographs, `0` RT-qPCR ground-truth image labels, unresolved background/source confounding (`DIAG_BG_ONLY_BORDER` acc `0.7723`; cross-source drop to `0.39–0.42`), and prospective wet-lab validation planned for future work.
