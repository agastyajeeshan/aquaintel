# Live Application Screenshot Capture Status & Manual Capture Guide

**Automated Capture Status:** Blocked / Manual Capture Required (Do Not Delay Submission)  
**Verified At:** 2026-12-03T16:37:50+05:30

## Automated Capture Attempts Log
1. **Chrome DevTools MCP (`chrome_devtools`):** Attempted twice against active local servers (`http://127.0.0.1:5174/` and `http://127.0.0.1:8000/`). Failed immediately with `ENOENT: no such file or directory, open '/Users/jeeshan/Library/Application Support/Google/Chrome/DevToolsActivePort'`.
2. **Playwright / Puppeteer Check:** Verified neither Python `playwright` nor Node `playwright` / `puppeteer` is installed in `backend/venv/`, `frontend/`, or `mobile/`.
3. **Isolated Headless Chrome CLI Check:** Attempted `/Applications/Google Chrome.app/Contents/MacOS/Google Chrome --headless=new --user-data-dir=/tmp/aquaintel_chrome_iso`; blocked inside macOS terminal sandbox (`sandbox_extension_issue_file_to_process failed: Operation not permitted`). Personal Chrome profiles and security settings were left strictly unmodified.

---

## Exact Instructions for Manual Screenshot Capture

Ensure the isolated demo servers are running (currently active on `http://127.0.0.1:5174/` and `http://127.0.0.1:8000/`, or start via `./scripts/start_submission_demo.sh` on `http://127.0.0.1:5173/`). Open Chrome/Safari at the frontend URL and save each screenshot (`Cmd + Shift + 4` on macOS) into `submission_package/05_SCREENSHOTS/`:

| # | Filename | Exact Navigation & Action |
| :---: | :--- | :--- |
| 1 | `01_login_and_auth.png` | Click top-right User Profile pill in Navbar -> capture Login & Quick Demo Profile screen, then click `ADMIN` (or sign in) to store JWT token. |
| 2 | `02_main_dashboard.png` | Sidebar -> **Command Center**: verify Pond KPIs, healthy Ponds 1–3 (`GREEN`) and Pond 8 (`RED`), capture dashboard. |
| 3 | `03_farm_and_pond_management.png` | Sidebar -> **Ponds Fleet** (and/or **Estate Asset Mgmt**): capture pond grid and farm asset summary. |
| 4 | `04_water_quality_monitoring.png` | Sidebar -> **Water Quality**: verify multi-pond sensor readings & 24h historical trend chart. |
| 5 | `05_ai_water_quality_prediction.png` | Sidebar -> **Climate Adaptation**: verify AI water-quality prediction / horizon DO bands. |
| 6 | `06_computer_vision_mode_a.png` | Sidebar -> **Computer Vision** (`Mode A: Trained ResNet-18`): select a diseased validation specimen (e.g., `WSSV` or `BLACK_GILL`), wait for 5-class probabilities + Grad-CAM overlay + `RESEARCH_PROTOTYPE / PRODUCTION_DEPLOYMENT_BLOCKED` badges. |
| 7 | `07_disease_risk_mode_b.png` | Sidebar -> **Disease Intelligence**: click **MODE B — Environmental Risk ML**, confirm `SYNTHETIC-DATA-TRAINED • EXPERIMENTAL` banner and interactive risk chart. |
| 8 | `08_combined_disease_intelligence_mode_c.png` | On **Disease Intelligence**: click **MODE C — Combined Intelligence**, select a diseased validation specimen, drag DO slider below `3.2 mg/L` (e.g. `3.0 mg/L`) -> verify `NO PROBABILITY FUSION`, `LOCKOUT ACTIVE`, and `STOP ADVISORY ACTIVE`. |
| 9 | `09_intelligent_feeding.png` | Sidebar -> **Smart Feeding**: select healthy Pond 01 (`DO ~6.4 mg/L`) and capture safe feeding recommendations. |
| 10 | `10_feeding_safety_lockout.png` | On **Smart Feeding**: select Pond 08 (`DO ~3.4 mg/L`) / low-DO pond and capture feeding safety lockout notice. |
| 11 | `11_growth_predictions.png` | Sidebar -> **Growth Analytics**: capture ADG, FCR, and projected harvest biomass charts. |
| 12 | `12_alerts.png` | Sidebar -> **Alert Center**: capture active hypoxia/ammonia alerts and timestamps. |
| 13 | `13_iot_monitoring.png` | Sidebar -> **IoT Edge Devices**: capture sensor/LoRa gateway device heartbeats & statuses. |
| 14 | `14_mlops_studio.png` | Sidebar -> **MLOps & Retraining**: capture model registry, drift status, and governance tags. |
