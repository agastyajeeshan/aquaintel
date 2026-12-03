# AQUAINTEL — PHASE 4D.5.1: REAL PRAWN DISEASE IMAGE DATASET ENGINEERING REPORT

> [!IMPORTANT]
> **VERDICT B — PARTIAL DATASET FOUNDATION READY FOR PROTOTYPE CV RESEARCH; ADDITIONAL TARGET-SPECIES & LAB-CONFIRMED COLLECTION REQUIRED FOR CLINICAL/PRODUCTION USE**
> Both official CC BY 4.0 Mendeley Data datasets (`TigerShrimpBD` v1 and `ShrimpDiseaseImageBD` v3) have been downloaded directly from official Mendeley endpoints with cryptographic SHA-256 verification, securely extracted, forensic-audited, deduplicated, conflict-quarantined, group-split with zero data leakage (`2,148` genuine canonical images across `1,326` groups), checksummed (`2,177` entries), and registered in an isolated registry DB without altering production `aquaintel.db`. **However, verified *Litopenaeus vannamei* imagery and PCR/histopathology lab confirmation remain `0`**, and all five canonical classes exhibit substantial genuine sample shortfalls against the `1,000` genuine images/class production target.

---

## 1. Executive Summary & Historical Record Preservation

- **Historical Pre-Download Record Preserved Unmodified:** [AQUAINTEL_PHASE_4D_5_1_INITIAL_BLOCKED_REPORT.md](file:///Users/jeeshan/Documents/projects/aquaintel/AQUAINTEL_PHASE_4D_5_1_INITIAL_BLOCKED_REPORT.md) (`SHA-256: 9dcd2fcf54dd5051166ddcde65e2fd03e9a0c82d676ad7ddfcfeae02f9f99096`).
- **Authorized Official Downloads Verified (`CC BY 4.0`):**
  1. **Dataset A — `TigerShrimpBD` v1** (`DOI: 10.17632/9dj4sk5d55.1`): downloaded to [9dj4sk5d55-1.zip](file:///Users/jeeshan/Documents/projects/aquaintel/ai/data/disease_images/incoming/9dj4sk5d55-1.zip) (`209,835,095` bytes; `SHA-256: 026c818df35643cae7821cff74f5fa3dc4ea0e238e9036dcc6ac78b66ed3480b` — exact byte & checksum match against Mendeley API `/api/datasets-v2/datasets/9dj4sk5d55/zip?version=1`).
  2. **Dataset B — `ShrimpDiseaseImageBD` v3** (`DOI: 10.17632/jhrtdj9txm.3`): downloaded to [jhrtdj9txm-3.zip](file:///Users/jeeshan/Documents/projects/aquaintel/ai/data/disease_images/incoming/jhrtdj9txm-3.zip) (`493,263,678` bytes; `SHA-256: 7f1e00b820e5e0bc35e73ee9cdd389c23b5ec7dabcf13d3d33ac0319b03ad244` — exact byte & checksum match against Mendeley API `/api/datasets-v2/datasets/jhrtdj9txm/zip?version=3`).
- **End-to-End Curated Output (`v1`):**
  - Pipeline implementation: [prepare_disease_image_dataset.py](file:///Users/jeeshan/Documents/projects/aquaintel/ai/data_ops/prepare_disease_image_dataset.py) (`SHA-256: bedd59ec69a4c924dccbb9043c147a2abbbcecdab72a6336f8a767b59753fda4`).
  - Manifest loader & integrity verifier: [image_loader.py](file:///Users/jeeshan/Documents/projects/aquaintel/ai/data_ops/image_loader.py) (`SHA-256: b5f1a76c05db6bb7a97559e8c37844e80ff5077f3e931b9f31d8807fb5d94a96`).
  - Total extracted real image records reconciled: **`6,470`** (after stripping `2,664` macOS `__MACOSX`/`.DS_Store` junk files).
  - Canonical eligible genuine photographs: **`2,148`** (`1,001` from *TigerShrimpBD* `Original/` + `1,147` from *ShrimpDiseaseImageBD* `Raw Images/` after quarantining `2` conflicting images).
  - Leakage-free group-aware 70/15/15 splits: **`1,498` train / `325` validation / `325` test** (`0` group overlaps, `0` file/pixel hash overlaps, `0` augmented/derivative/quarantined rows in evaluation splits).
  - Protected production assets unchanged: `aquaintel.db` (`SHA-256: 86ce05f2f88e32122f5a0d3c83e4bfd9862552a51ebf909feeaff914c2eec5ce`) and tabular `disease_risk_pipeline.joblib` (`SHA-256: 9fe2f8caef0a20ee0d99b6083e966baa3499ad9edc6d935a78ec3836715557ba`) verified untouched.

---

## 2. Official Source Provenance & Forensics Reconciliation

### 2.1 Dataset A — `TigerShrimpBD` v1 (`9dj4sk5d55-1.zip`)

| Metric / Field | Observed Reality in Archive | Publisher-Reported Baseline | Notes / Forensics |
|---|---|---|---|
| **Official DOI / License** | `10.17632/9dj4sk5d55.1` / `CC BY 4.0` | Same | Archived metadata: [tigershrimpbd_v1_mendeley_metadata.json](file:///Users/jeeshan/Documents/projects/aquaintel/ai/data/disease_images/metadata/source_provenance/tigershrimpbd_v1_mendeley_metadata.json) |
| **Total ZIP Image Files** | **`4,575` `.jpg` files** | `3,574` total images | ZIP contains **both** `Original/` (`1,001`) and `Augmented/` (`3,574`) folders (`1,001 + 3,574 = 4,575`) |
| **`Original/` Subfolder** | **`1,001` images** (`Black Gill: 39`, `Healthy: 423`, `WSSV: 489`, `Yellowhead: 50`) | `1,001` original images | Preserved as `ORIGINAL` (`ELIGIBLE_GENUINE` after conflict/corrupt checks) |
| **`Augmented/` Subfolder** | **`3,574` images** (`2,537 aug_*` + `1,037 resized_*`) | `3,574` total (`WSSV: 978`, `Yellow Head: 896`, `Black Gill: 854`, `Healthy: 846`) | Includes `423` `resized_*` (Healthy) & `489` `resized_*` (WSSV) matching `Original/`, plus `22` `resized_*` (Black Gill) and `18` `resized_*` (Yellowhead) without matching `Original/` filenames, and 1 Windows duplicate `resized_IMG-20240421-WA0079 - Copy.jpg` (`SHA-256` identical to `resized_IMG-20240421-WA0079.jpg`). |
| **Species** | **`PENAEUS_MONODON`** (Black Tiger Shrimp) | Tiger shrimp farms (Satkhira & Bagerhat, Bangladesh) | **Not *Litopenaeus vannamei***. |
| **Image Modality & EXIF** | Smartphone RGB (`720x1280` to `1600x1200`), WhatsApp-recompressed (`IMG-2024*-WA*.jpg`) | Mobile phone farm photos | `984` stripped of EXIF; `17` minor EXIF headers without camera make/model or GPS. |
| **Label Confirmation** | `SOURCE_DATASET_LABEL` (`lab_confirmed = False`) | Not PCR-documented | No PCR/histopathology lab records documented. |

### 2.2 Dataset B — `ShrimpDiseaseImageBD` v3 (`jhrtdj9txm-3.zip`, `PMC12048804`)

| Metric / Field | Observed Reality in Archive | Publisher / PMC12048804 Baseline | Notes / Forensics |
|---|---|---|---|
| **Official DOI / License** | `10.17632/jhrtdj9txm.3` / `CC BY 4.0` | Same | Archived provenance: [shrimpdiseaseimagebd_v3_mendeley_metadata.json](file:///Users/jeeshan/Documents/projects/aquaintel/ai/data/disease_images/metadata/source_provenance/shrimpdiseaseimagebd_v3_mendeley_metadata.json), [pmc12048804_shrimpdiseasebd.xml](file:///Users/jeeshan/Documents/projects/aquaintel/ai/data/disease_images/metadata/source_provenance/pmc12048804_shrimpdiseasebd.xml) |
| **Nested Archives & Junk** | `Raw Images.zip` (`291,460,107` B) + `Annotated Diseased Shrimp Images.zip` (`202,597,559` B) + `Readme.docx` + `ShrimpDiseaseBD_Summary.xlsx` | Same | Inner ZIPs contained **`2,664` macOS junk files** (`__MACOSX/._*`, `.DS_Store`), cleanly quarantined/skipped by `_is_macos_junk()`. |
| **`Raw Images/` Real JPGs** | **`1,149` `.jpg` (`2048x2048`)** (`Healthy: 403`, `BG: 198`, `WSSV: 328`, `WSSV_BG: 220`) | `1,149` images across **`416` individual shrimp** | Exact specimen IDs `Shrimp1`–`Shrimp416` extracted directly from `ShrimpDiseaseBD_Summary.xlsx`. |
| **`Annotated Diseased Shrimp Images/`** | **`746` `.jpg` + `746` YOLO `.txt`** (`BG: 198`, `WSSV: 328`, `WSSV_BG: 220`) | Roboflow YOLO bounding-box annotations | **All `746` image files match `Raw Images/` with `100%` identical `file_sha256`** (`EXACT_FILE_SHA256`). Excluded from image pool as `ANNOTATED_DERIVATIVE_EXCLUDED`; YOLO bbox counts preserved in `master_manifest.csv`. |
| **Cross-Label Conflict Detected** | **`1` pair quarantined (`2` images)** | Not disclosed upstream | **`Healthy-27-img-1.jpg` (`SDIBD_05496`) vs `BG-26-img-1.jpg` (`SDIBD_05768`)** have **`pHash` dist = `0`, `dHash` dist = `0` (`MAE = 0.36 / 255`)** across conflicting labels `HEALTHY` vs `BLACK_GILL`. Both quarantined under `QUARANTINED_LABEL_CONFLICT`. |
| **Species** | **`UNKNOWN_SPECIES`** | Bangladesh farms & markets (Bagerhat, Kawran Bazar, Banasree) | Neither Mendeley metadata nor PMC12048804 specifies scientific species (*P. monodon* vs *L. vannamei* vs *M. rosenbergii*). |
| **Label Confirmation** | `VISUAL_SIGN_ONLY` (`lab_confirmed = False`) | BFRI/farmer visual inspection (PMC12048804) | Zero mentions of PCR or histopathology confirmation in PMC12048804 XML. |

---

## 3. Canonical Taxonomy, Co-Occurrence Handling & Curated Counts

Multi-condition `WSSV_BG` is preserved intact as `BLACK_GILL_AND_WSSV` (`is_multilabel = True`, `present_conditions = "BLACK_GILL|WSSV"`) alongside four binary indicator flags (`cond_healthy`, `cond_wssv`, `cond_black_gill`, `cond_yellow_head_disease`) — zero artificial flattening or inflation of single-class counts.

### 3.1 Canonical Genuine Counts & Collection Shortfall vs `1,000` Genuine Images/Class Target

| Canonical Class | Total Genuine (`ELIGIBLE_GENUINE`) | Unique Specimen Groups | `TigerShrimpBD_v1` Genuine (`P. monodon`) | `ShrimpDiseaseImageBD_v3` Genuine (`UNKNOWN_SPECIES`) | Verified *L. vannamei* Genuine | Lab-Confirmed (`PCR`) | Shortfall vs 1,000 (Any Species) | Shortfall vs 1,000 (*L. vannamei*) | Priority |
|---|---:|---:|---:|---:|---:|---:|---:|---:|---|
| `HEALTHY` | **825** | 514 | 423 | 402 | **0** | **0** | **175** | **1,000** | `CRITICAL` |
| `WSSV` | **817** | 570 | 489 | 328 | **0** | **0** | **183** | **1,000** | `CRITICAL` |
| `BLACK_GILL` | **236** | 111 | 39 | 197 | **0** | **0** | **764** | **1,000** | `CRITICAL` |
| `YELLOW_HEAD_DISEASE` | **50** | 50 | 50 | 0 | **0** | **0** | **950** | **1,000** | `CRITICAL` |
| `BLACK_GILL_AND_WSSV` | **220** | 81 | 0 | 220 | **0** | **0** | **780** | **1,000** | `CRITICAL` |
| **TOTAL** | **2,148** | **1,326** | **1,001** | **1,147** | **0** | **0** | **2,852** | **5,000** | `CRITICAL` |

### 3.2 Full Pool Reconciliation Across All `6,470` Extracted Image Records

| Eligibility Status | Count | Disposition |
|---|---:|---|
| `ELIGIBLE_GENUINE` | **2,148** | Copied into `processed/v1/images/` and split 70/15/15 (`train: 1,498`, `val: 325`, `test: 325`) |
| `ELIGIBLE_TRAIN_AUGMENTED_ONLY` | **2,274** | `TigerShrimpBD/Augmented` variants (`aug_*` / `resized_*`) whose source specimen landed in `train`; excluded by default (`load_split(..., include_augmented=True)` opt-in only) |
| `QUARANTINED_AUGMENTED_OF_EVAL_GROUP` | **1,300** | `TigerShrimpBD/Augmented` variants linked to `validation` or `test` specimens — strictly locked out of training & evaluation to prevent augmented-derivative leakage |
| `ANNOTATED_DERIVATIVE_EXCLUDED` | **746** | Exact byte-duplicate YOLO-annotated copies in *ShrimpDiseaseImageBD*; YOLO bbox counts transferred onto `Raw Images` records |
| `QUARANTINED_LABEL_CONFLICT` | **2** | Cross-label visual duplicate pair (`Healthy-27-img-1.jpg` / `BG-26-img-1.jpg`) |
| `QUARANTINED_CORRUPT` | **0** | All `6,470` JPGs passed `PIL.Image.verify()` & RGB pixel decode |

---

## 4. Leakage-Free Splits & Direct Visual QC Hazard Findings

### 4.1 Group-Aware Split Breakdown (`seed=42`, Zero Cross-Split Overlap)

Source reports: [split_summary.json](file:///Users/jeeshan/Documents/projects/aquaintel/ai/data/disease_images/processed/v1/splits/split_summary.json), [leakage_audit.json](file:///Users/jeeshan/Documents/projects/aquaintel/ai/data/disease_images/processed/v1/reports/leakage_audit.json).

| Split | Total Genuine | `HEALTHY` | `WSSV` | `BLACK_GILL` | `BLACK_GILL_AND_WSSV` | `YELLOW_HEAD_DISEASE` | `TigerShrimpBD_v1` | `ShrimpDiseaseImageBD_v3` |
|---|---:|---:|---:|---:|---:|---:|---:|---:|
| **`train`** | **1,498** | 577 | 572 | 163 | 152 | 34 | 701 | 797 |
| **`validation`** | **325** | 124 | 123 | 37 | 33 | 8 | 150 | 175 |
| **`test`** (Frozen) | **325** | 124 | 122 | 36 | 35 | 8 | 150 | 175 |

- **Verified Leakage Checks (`leakage_audit.json`):** `group_overlaps = 0`, `file_sha256_overlaps = 0`, `pixel_sha256_overlaps = 0`, `validation/test augmented_rows = 0`, `ineligible_rows = 0`, `duplicate_rows = 0`.
- **Direct Visual Inspection Hazard Observed ([contact_sheet_wssv.jpg](file:///Users/jeeshan/Documents/projects/aquaintel/ai/data/disease_images/processed/v1/reports/visual_review/contact_sheet_wssv.jpg), [contact_sheet_black_gill_and_wssv.jpg](file:///Users/jeeshan/Documents/projects/aquaintel/ai/data/disease_images/processed/v1/reports/visual_review/contact_sheet_black_gill_and_wssv.jpg)):**
  - *ShrimpDiseaseImageBD_v3* (`2048x2048`, mean luminance `103.65`) predominantly places specimens in a **signature cerulean blue plastic tray** (and includes `100%` of `BLACK_GILL_AND_WSSV`), whereas *TigerShrimpBD_v1* (`720x1280`–`1600x1200`, mean luminance `146.56`) captures specimens on wood, concrete, and polystyrene surfaces (and includes `100%` of `YELLOW_HEAD_DISEASE`).
  - **Consequence for Phase 4D.5.2:** Models trained naively on raw images risk learning **background tray/resolution shortcuts** rather than gill/carapace pathology. Cropping/YOLO ROI bounding boxes, background randomization, and cross-dataset shared-class evaluation (`HEALTHY`, `WSSV`, `BLACK_GILL`) are mandatory in Phase 4D.5.2.

---

## 5. Verification Results, Reproducibility & Baseline Preservation

### 5.1 Verification Summary Run After Final Edits

| Suite / Check | Scope | Result |
|---|---|---|
| Phase 4D.5.1 Image Dataset Tests (`test_phase4d5_1_disease_image_dataset.py`) | Real checksums (`2,177` entries), zero leakage, sample SHA-256 verify, ZIP slip block, corrupt/conflict/EXIF-strip/reproducibility in isolated `tmp_path` | **`4 passed`** |
| Backend Full Suite (`backend/venv/bin/pytest backend/tests -q`) | Full API, governance, MLOps & Phase 4D.5.1 | **`429 passed`** (zero failures) |
| IoT Python Suite (`backend/venv/bin/python -m pytest iot/tests -q`) | Simulator & safety state machines | **`58 passed`** |
| C++ Safety Engine (`./iot/tests/test_safety_engine`) | Cryptographic sequence & fail-closed actuators | **`22 passed, 0 failed`** |
| ESP32 Firmware Host Compile (`./iot/tests/test_firmware_compilation`) | Real C++ compile & link | **PASS (`exit code 0`)** |
| Frontend (`npm test && npm run build`) | 9 unit tests + `tsc -b && vite build` | **`9 passed` + build `✓ built in 533ms`** |
| Mobile (`npm test && npx tsc --noEmit`) | 8 suites (`38` Jest tests) + TypeScript check | **`38 passed` + `tsc` `exit code 0`** |
| Protected Checksums & Git Baseline | `aquaintel.db`, `.joblib`, tabular CSVs, initial report, Mendeley ZIPs, branch & HEAD | **8/8 SHA-256 exact matches (`fix/aquaintel-production-stabilization` @ `938c8470...`)** |

---

## 6. Key Deliverable Paths & Artifacts

- Preparation CLI & Library: [prepare_disease_image_dataset.py](file:///Users/jeeshan/Documents/projects/aquaintel/ai/data_ops/prepare_disease_image_dataset.py)
- Reusable Manifest Loader: [image_loader.py](file:///Users/jeeshan/Documents/projects/aquaintel/ai/data_ops/image_loader.py)
- Test Suite: [test_phase4d5_1_disease_image_dataset.py](file:///Users/jeeshan/Documents/projects/aquaintel/backend/tests/test_phase4d5_1_disease_image_dataset.py)
- Master Manifest & Config: [master_manifest.csv](file:///Users/jeeshan/Documents/projects/aquaintel/ai/data/disease_images/processed/v1/master_manifest.csv), [dataset_config.yaml](file:///Users/jeeshan/Documents/projects/aquaintel/ai/data/disease_images/processed/v1/dataset_config.yaml), [dataset_card.md](file:///Users/jeeshan/Documents/projects/aquaintel/ai/data/disease_images/processed/v1/dataset_card.md), [data_dictionary.md](file:///Users/jeeshan/Documents/projects/aquaintel/ai/data/disease_images/processed/v1/data_dictionary.md), [checksums.sha256](file:///Users/jeeshan/Documents/projects/aquaintel/ai/data/disease_images/processed/v1/checksums.sha256)
- Reports & Audits: [dataset_statistics.json](file:///Users/jeeshan/Documents/projects/aquaintel/ai/data/disease_images/processed/v1/reports/dataset_statistics.json), [genuine_image_counts.csv](file:///Users/jeeshan/Documents/projects/aquaintel/ai/data/disease_images/processed/v1/reports/genuine_image_counts.csv), [collection_shortfall.csv](file:///Users/jeeshan/Documents/projects/aquaintel/ai/data/disease_images/processed/v1/reports/collection_shortfall.csv), [label_conflicts.csv](file:///Users/jeeshan/Documents/projects/aquaintel/ai/data/disease_images/processed/v1/reports/label_conflicts.csv), [exact_duplicates.csv](file:///Users/jeeshan/Documents/projects/aquaintel/ai/data/disease_images/processed/v1/reports/exact_duplicates.csv), [near_duplicate_groups.csv](file:///Users/jeeshan/Documents/projects/aquaintel/ai/data/disease_images/processed/v1/reports/near_duplicate_groups.csv), [quarantine_manifest.csv](file:///Users/jeeshan/Documents/projects/aquaintel/ai/data/disease_images/processed/v1/reports/quarantine_manifest.csv)
- Isolated Registry DB: [image_dataset_registry.db](file:///Users/jeeshan/Documents/projects/aquaintel/ai/data/disease_images/metadata/image_dataset_registry.db) (`AQUAINTEL-DS-DISEASE-IMAGES-V1`, `version_id = dsimg_v1_4e23027060c2`)

**Phase 4D.5.1 data engineering is complete.**

---

## 7. Approved Phase 4D.5.1 Final Decisions & Training Preflight Verification

### 7.1 Governance & Experimental Design Decisions Recorded for Phase 4D.5.2

- **Decision 1 — Strict Research Prototype Classification:** Future Phase 4D.5.2 CV models trained on this `v1` dataset (`2,148` genuine images / `1,326` groups; `1,498` train / `325` val / `325` test; `0` *Litopenaeus vannamei* verified; `0` lab-confirmed) MUST carry all four governance classifications: `RESEARCH_PROTOTYPE`, `NON_CLINICAL`, `TARGET_SPECIES_UNVALIDATED`, and `PRODUCTION_DEPLOYMENT_BLOCKED`.
- **Decision 2 — Background Shortcut Mitigation & Evaluation Protocol:** Phase 4D.5.2 is authorized to include (1) full-image baseline, (2) YOLO bounding-box ROI classification (strictly without treating bounding boxes as segmentation masks), (3) controlled training-only background robustness transformations that neither remove nor fabricate lesions, (4) background-only shortcut diagnostic experiments, (5) source-aware evaluation, (6) species-aware evaluation, (7) per-class evaluation, and (8) independent source holdout evaluation on shared compatible classes (`HEALTHY`, `WSSV`, `BLACK_GILL`), with `validation` (`325`) and `test` (`325`) kept strictly frozen.

### 7.2 Full 18-Point Training Preflight Audit Results

1. **Resolution of Previous Exit Code 2 Runs:**
   - First exit code 2 occurred in `backend/venv/bin/pytest iot/tests -q`: the standalone `pytest` entrypoint script did not prepend CWD `.` to `sys.path`, causing `ModuleNotFoundError: No module named 'iot'` at `iot/tests/test_esp32_firmware_safety.py:16`. Resolved permanently by running via `backend/venv/bin/python -m pytest iot/tests -q` (adds CWD `.` cleanly).
   - During the subsequent chained preflight run, `frontend` `tsc -b && vite build` failed on `frontend/src/pages/ComputerVision.tsx:1:3` due to an accidental stray prefix `76` typed before `import React` on line 1 (`76import React...`). Removed the stray `76` typo (`git diff` verified rest intact) and re-ran the full chained verification command end-to-end with **exit code 0**.
2. **Confirmed Automated Test Counts (Latest Run):** Backend **`429 passed`** (`43.18s`), IoT Python **`58 passed`** (`0.23s`), C++ Safety Engine **`22 passed, 0 failed`**, Frontend **`9 passed`** (`53.28ms`), Mobile **`38 passed`** (`8 suites`, `1.474s`) = **`556 passed`**, `0` failed, `0` skipped.
3. **Build / Compile / Typecheck Verification:** `./iot/tests/test_firmware_compilation` (**compiled & linked cleanly**), `frontend` `tsc -b && vite build` (**`✓ built in 466ms`**), `mobile` `npx tsc --noEmit` (**`exit code 0`**) — all **3/3 passed**.
4. **Reconciliation vs Prior Baseline (`552` tests / `555` checks):** `552` baseline tests + **`4`** new tests in `backend/tests/test_phase4d5_1_disease_image_dataset.py` = **`556` automated tests**; plus `3` build/compile/typechecks (`555 + 4`) = **`559` total standard verification checks passed** (`+4` net test delta, zero removals/skips).
5. **All Modifications to Phase 4D.5.1 Tests:**
   - Updated `test_zip_slip_blocked_during_extraction` from `pytest.raises(ValueError)` to `pytest.raises(UnsafeFileError)` to match `DatasetIngestionEngine.safe_extract_zip`'s security exception (`UnsafeFileError`).
   - Fixed numpy broadcast shape in `_make_jpeg_bytes` (`np.broadcast_to(..., (size[1], size[0]))`) and Pillow 13 EXIF rational tuple `(22.0, 32.0, 0.0)` for `GPSInfo` tag `34853`.
   - In `test_pipeline_synthetic_dedup_conflict_corrupt_exif_and_reproducibility`, passed `skip_registry=True` for ephemeral `tmp_path` mock archives (preventing collision on global in-memory `AQUAINTEL-DS-DISEASE-IMAGES-V1`), replaced non-deterministic `generated_at` in `dataset_statistics.json` with deterministic `"pipeline_version": "4D.5.1-deterministic"`, and **added** `assert res1["checksums_sha256_file_digest"] == res2["checksums_sha256_file_digest"]`.
6. **Assertion Integrity Confirmation:** Zero scientific or security assertions were weakened; matching `UnsafeFileError` and asserting cryptographic equality of full `checksums.sha256` digests strengthened guarantees.
7. **Dataset Version Immutability Verified:** [image_dataset_registry.db](file:///Users/jeeshan/Documents/projects/aquaintel/ai/data/disease_images/metadata/image_dataset_registry.db) stores `AQUAINTEL-DS-DISEASE-IMAGES-V1` v`1.0.0` (`version_id = dsimg_v1_4e23027060c2`, `is_immutable = 1`, `output_checksum = 4e23027060c29e09ff3cf4ddf02d5bec7231915cbba97c38bbd435325686b5ab`). Direct probe verified `DatasetRegistry.register_versioned_dataset()` is idempotent for matching SHA-256 (`REGISTRY_IDEMPOTENT_SAME_SHA: True`) and raises `ValueError` (`IMMUTABILITY_BLOCKS_MUTATION: True`) when attempting to overwrite v`1.0.0` with an altered checksum (`"0"*64`).
8. **All `2,177` Checksum Entries Verified:** `verify_checksums_file(pdir, strict=True)` verified **`2,177`** files with `0` missing and `0` mismatches (`{'verified': True, 'checked': 2177, 'missing': [], 'mismatches': []}`).
9. **Actual Genuine Image Count Verified:** **`2,148`** `ELIGIBLE_GENUINE` records out of `6,470` extracted non-junk image records (`1,147` from `ShrimpDiseaseImageBD_v3` + `1,001` from `TigerShrimpBD_v1`).
10. **Actual `1,326` Groups Verified — Documented vs Inferred Distinction:**
    - **`413` groups (`ShrimpDiseaseImageBD_v3`, `1,147` images):** Anchored to publisher-documented independent specimens (`Shrimp1`–`Shrimp416` in `ShrimpDiseaseBD_Summary.xlsx` / `PMC12048804`). Removing the `1` conflict pair (`Healthy-27-img-1.jpg` [`Shrimp320`] & `BG-26-img-1.jpg` [`Shrimp80`]) left **`415` documented specimen IDs**, of which perceptual similarity union-find merged 2 visually close pairs (`Shrimp201`+`Shrimp202` into `GRP_86F1D5102D44` and `Shrimp1`+`Shrimp18` into `GRP_D9CCFBB315FF`) yielding `413` groups.
    - **`913` groups (`TigerShrimpBD_v1`, `1,001` images):** **Inferred / heuristic groups ONLY** — *TigerShrimpBD* provides no publisher specimen ID mapping (WhatsApp filenames only); normalized filename stems and perceptual similarity (`pHash`/`dHash` + horizontal mirror check) clustered `1,001` genuine photos into `913` inferred groups. Multi-angle photos of one animal without visual hash similarity cannot be merged without farm metadata.
11. **Per-Class Genuine Counts:** Verified directly from `genuine_image_counts.csv` (Section 3.1: `HEALTHY=825`, `WSSV=817`, `BLACK_GILL=236`, `YELLOW_HEAD_DISEASE=50`, `BLACK_GILL_AND_WSSV=220`, Total=`2,148`).
12. **Per-Class `train` / `validation` / `test` Counts:** Verified via `pd.crosstab` on `ELIGIBLE_GENUINE` (Section 4.1: `train=1,498`, `validation=325`, `test=325`; `HEALTHY 577/124/124`, `WSSV 572/123/122`, `BLACK_GILL 163/37/36`, `BLACK_GILL_AND_WSSV 152/33/35`, `YELLOW_HEAD_DISEASE 34/8/8`).
13. **Per-Class Shortages vs `1,000` Genuine Target:** Verified directly from `collection_shortfall.csv` (Section 3.1: Any-species shortfalls `HEALTHY=-175`, `WSSV=-183`, `BLACK_GILL=-764`, `YELLOW_HEAD_DISEASE=-950`, `BLACK_GILL_AND_WSSV=-780`, Total `-2,852`; Verified *L. vannamei* & PCR shortages = `-1,000` per class / `-5,000` total).
14. **Zero Cross-Partition Leakage Verified:** `audit_split_leakage` verified `group_overlaps = 0`, `file_sha256_overlaps = 0`, `pixel_sha256_overlaps = 0`, `evaluation_split_violations = 0`; additionally across all `6,470` rows: `ELIGIBLE_TRAIN_AUG_IN_NON_TRAIN_GROUPS = 0`, `EVAL_GROUP_AUG_QUARANTINED = 1,300` (with `0` overlap with `train` groups), and `ANNOTATED_DERIVATIVE_EXCLUDED = 746` (`0` in eval splits).
15. **Combined `BLACK_GILL_AND_WSSV` Representation:** Stored in `disease_taxonomy.json` and `master_manifest.csv` with `canonical_label = "BLACK_GILL_AND_WSSV"`, `present_conditions = "BLACK_GILL|WSSV"`, `condition_count = 2`, `is_multilabel = True`, and binary condition flags (`cond_healthy=False`, `cond_black_gill=True`, `cond_wssv=True`, `cond_yellow_head_disease=False`) — supporting both exact 5-class softmax modeling and decoupled multi-label (`BLACK_GILL` + `WSSV`) evaluation without sample duplication.
16. **Source Licenses & Attribution Confirmed (`CC BY 4.0`):**
    - *TigerShrimpBD* v1 (`DOI: 10.17632/9dj4sk5d55.1`): Creative Commons Attribution 4.0 International (`CC BY 4.0`), contributors Sarder Iftekhar Ahmed & Dewan Md. Farid.
    - *ShrimpDiseaseImageBD* v3 (`DOI: 10.17632/jhrtdj9txm.3`): Creative Commons Attribution 4.0 International (`CC BY 4.0`), contributors Mohammad Manzurul Islam, Anabil Sarker, Ashiquzzaman Choudhury, Noortaz Ahmed, & Ahmed Abdal Shafi Rasel (`PMC12048804`).
17. **Protected Project State Verified Unchanged:** Branch `fix/aquaintel-production-stabilization` @ `938c84709158b85487b2e4f12aea8d60ab7d7ca2`; exact SHA-256 matches confirmed for `aquaintel.db` (`86ce05f2...`), `ai/artifacts/disease_risk_pipeline.joblib` (`9fe2f8ca...`), `synthetic_demo_data_NOT_FOR_VALIDATED_TRAINING.csv` (`5803133f...`), tabular `train.csv` (`30134da0...`), tabular `test.csv` (`5b76b903...`), `AQUAINTEL_PHASE_4D_5_1_INITIAL_BLOCKED_REPORT.md` (`9dcd2fcf...`), `9dj4sk5d55-1.zip`, and `jhrtdj9txm-3.zip`.
18. **No Model Training Started:** `ai/artifacts/` contains solely prior tabular artifacts (`disease_risk_pipeline.joblib`, `metadata.json`, `model_card.md`); `CV_MODEL_FILES = []`; no Phase 4D.5.2 vision trainer scripts or trained model checkpoints exist.

**Training preflight is verified green. Holding strictly at Phase 4D.5.1 closure and awaiting the Phase 4D.5.2 master training prompt.**
