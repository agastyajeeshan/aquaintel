# AQUAINTEL — PHASE 4D.5.1
# REAL PRAWN DISEASE IMAGE DATASET ENGINEERING — ACQUISITION BLOCK & PREPARATION REQUIREMENTS REPORT

**Date:** `2026-12-02`  
**Project:** AquaIntel — Intelligent Prawn Aquaculture Management (`Litopenaeus vannamei`)  
**Repository:** `https://github.com/agastyajeeshan/aquaintel.git`  
**Branch:** `fix/aquaintel-production-stabilization`  
**Git HEAD:** `938c84709158b85487b2e4f12aea8d60ab7d7ca2`  
**Final Dataset Readiness Verdict:** **VERDICT C — DATASET NOT READY — BLOCKING INPUT ARCHIVE UNAVAILABILITY**

---

## 1. Executive Summary

Phase 4D.5.1 attempted to locate, inspect, validate, deduplicate, and prepare real prawn disease image datasets for AquaIntel's future computer vision pipeline. Strict repository discovery confirmed that **neither required research archive is present anywhere inside the authorized AquaIntel workspace**:

- **Missing Dataset A:** `TigerShrimpBD A Tiger Shrimp Image Dataset.zip`
- **Missing Dataset B:** `ShrimpDiseaseImageBD An Image Dataset for Computer Vision-Based Detection of Shrimp Diseases in Bangladesh.zip`
- **Expected Input Directory:** `ai/data/disease_images/incoming/` (directory does not currently exist in the workspace)

In strict compliance with Phase 4D.5.1 requirements (Section 3 & Section 6):
- Unrelated private user directories outside the repository were **not** searched.
- No substitute datasets or images were downloaded or generated.
- No placeholder image manifests, empty class directories, fabricated counts, or synthetic disease photographs were created.
- Execution stopped cleanly after verifying the protected project baseline and specifying complete **Dataset Acquisition & Preparation Requirements** below.

**Verdict C** is issued: Phase 4D.5.1 remains blocked solely on supplying the authorized source archives into `ai/data/disease_images/incoming/` (or granting explicit access to their repository/storage path).

---

## 2. Protected Baseline & Environment Verification

Verified directly before and after repository search (zero source, test, config, artifact, or database modifications occurred):

| Baseline Item | Verified Observed State | Status |
|---|---|---|
| **Git Branch** | `fix/aquaintel-production-stabilization` | **VERIFIED** |
| **Git HEAD** | `938c84709158b85487b2e4f12aea8d60ab7d7ca2` | **VERIFIED** |
| **Protected DB (`aquaintel.db`)** | `4,317,184` bytes (`Nov 23 19:36`), zero WAL/SHM/journal sidecars, SHA-256 `86ce05f2f88e32122f5a0d3c83e4bfd9862552a51ebf909feeaff914c2eec5ce` | **UNMODIFIED** |
| **Protected Model Artifact** | `ai/artifacts/disease_risk_pipeline.joblib` SHA-256 `9fe2f8caef0a20ee0d99b6083e966baa3499ad9edc6d935a78ec3836715557ba` | **UNMODIFIED** |
| **Protected Synthetic CSV** | `ai/data/disease/raw/synthetic_demo_data_NOT_FOR_VALIDATED_TRAINING.csv` SHA-256 `5803133fd39064d0e164f357bd5035d4fffaa8905bf1fb84ef4bd194ada00e69` | **UNMODIFIED** |
| **Protected Train Split CSV** | `ai/data/disease/processed/train.csv` SHA-256 `30134da059ea88ce2d1bbfb0012ee2981078ee17709c5b0370bdf8209bf204e6` | **UNMODIFIED** |
| **Protected Test Split CSV** | `ai/data/disease/processed/test.csv` SHA-256 `5b76b9031ecaa9376469678a9ca11485015c78268f06ee69b7f84b382cfeaa1d` | **UNMODIFIED** |
| **Available Disk Space** | `/System/Volumes/Data`: `365Gi` free (`460Gi` total, `16%` used) | **SUFFICIENT** |
| **Carried-Forward Migration Note** | `4D.4.5-F01` (P3 Low): pure blank-DB `alembic upgrade head` without `ensure_schema_migrations()` lacks 6 legacy columns from `930fec5b847c` | **CARRIED FORWARD (NON-BLOCKING)** |

### Prior Software Baseline (`AQUAINTEL_PHASE_4D_4_5_FINAL_FOCUSED_CLOSURE_AUDIT.md`)
Reconciled against zero code changes since Phase 4D.4.5 closure:
- `425` Backend pytest + `58` IoT Python + `22` C++ safety + `9` Frontend + `38` Mobile = `552` automated tests + `3` compile/build/typecheck checks (`555` checks) + `47`-request standalone live `uvicorn` audit verified immediately prior to Phase 4D.5.1.

---

## 3. Workspace Dataset Search & Availability Findings

Comprehensive non-destructive search across the workspace (`find . -maxdepth 5` for `.zip`, `.tar*`, `.rar`, `.7z`, `.parquet`, `.jpg`, `.jpeg`, `.png`, `.bmp`, `.webp`, `*tiger*`, `*shrimp*`, `*prawn*`, `*bd*`, excluding `venv/`, `node_modules/`, `.git/`):

| Archive / Directory Checked | Search Result | Notes |
|---|---|---|
| `ai/data/disease_images/incoming/TigerShrimpBD A Tiger Shrimp Image Dataset.zip` | **NOT FOUND** | Expected primary archive for *TigerShrimpBD* is missing from project workspace. |
| `ai/data/disease_images/incoming/ShrimpDiseaseImageBD An Image Dataset for Computer Vision-Based Detection of Shrimp Diseases in Bangladesh.zip` | **NOT FOUND** | Expected primary archive for *ShrimpDiseaseImageBD* is missing from project workspace. |
| `ai/data/` subdirectories | **ONLY `ai/data/disease/`** | Contains Phase 4D.1 tabular CSV starter/synthetic files only (`0` images). |
| `./AquaIntel_Prawn_Disease_Dataset_Starter_Pack copy.zip` | **FOUND (`52,858` bytes)** | Header inspection confirms `6` tabular CSV/README files (`README.md`, `synthetic_class_counts.csv`, `data_dictionary.csv`, `disease_reference.csv`, `real_farm_data_template.csv`, `synthetic_demo_data_NOT_FOR_VALIDATED_TRAINING.csv`) — **contains zero shrimp images**. |
| `docs/`, `reports/`, `edge/`, `frontend/`, `iot/`, `mobile/` | **0 image archives/datasets found** | Only unrelated frontend build asset `FarmManagement-BDq7duJN.js` matched `*bd*`. |

Because **neither** real disease image ZIP archive exists inside the workspace, Stages B–F empirical processing, image decoding, deduplication, splitting, visual contact sheets, and `DatasetVersionRecord` image registration cannot be executed without fabricating inputs.

---

## 4. Dataset Acquisition & Placement Requirements (Action Required From User)

To unblock Phase 4D.5.1 execution cleanly, supply one or both authorized original research archives:

1. **Create incoming directory (or authorize location):**
   `ai/data/disease_images/incoming/`
2. **Place exact unmodified source archives:**
   - `ai/data/disease_images/incoming/TigerShrimpBD A Tiger Shrimp Image Dataset.zip`
   - `ai/data/disease_images/incoming/ShrimpDiseaseImageBD An Image Dataset for Computer Vision-Based Detection of Shrimp Diseases in Bangladesh.zip`
3. **Preserve original archives byte-for-byte:** Record SHA-256 digests upon receipt before extraction (`shasum -a 256 ai/data/disease_images/incoming/*.zip`). Do not pre-modify filenames inside the ZIPs or strip license/README files.
4. **Do not pre-merge or pre-augment:** Supply raw published archives intact so original vs pre-augmented derivatives can be separated scientifically via checksums, folder/filename provenance, and visual duplicate screening.

---

## 5. Required Preparation Architecture & Engineering Specifications (For Next Execution)

Once the source archives are placed in `ai/data/disease_images/incoming/`, Phase 4D.5.1 will implement and execute the following verified engineering pipeline reusing AquaIntel's Phase 4D.4/4D.4.5 data infrastructure (`ai/data_ops/ingestion.py`, `ai/data_ops/quality.py`, `ai/registry/dataset_registry.py`):

### 5.1 Target Storage Layout (`ai/data/disease_images/`)
```text
ai/data/disease_images/
    incoming/                      # Unmodified read-only source ZIPs
    raw/
        tigershrimpbd/             # Extracted verified Dataset A tree
        shrimpdiseaseimagebd/      # Extracted verified Dataset B tree
    metadata/
        source_inventory.csv
        source_metadata.json
        label_mapping.csv
        disease_taxonomy.json
        license_registry.csv
        provenance_registry.csv
    quarantine/
        quarantine_manifest.csv
    processed/v1/
        images/                    # Immutable canonical unique image store (no needless copies)
        manifests/
            master_manifest.csv
            master_manifest.jsonl
            exact_duplicates.csv
            near_duplicate_groups.csv
            duplicate_review_queue.csv
            label_conflicts.csv
        splits/
            train.csv
            validation.csv
            test.csv
            group_assignments.csv
            split_summary.json
        reports/
            dataset_statistics.json
            class_distribution.csv
            species_distribution.csv
            genuine_image_counts.csv
            image_quality_report.csv
            collection_shortfall.csv
            leakage_audit.json
        dataset_card.md
        dataset_config.yaml
        data_dictionary.md
        checksums.sha256
```

### 5.2 Archive Security & Extraction Gates
- Reuse `DatasetIngestionEngine.safe_extract_zip` + `validate_safe_relative_path`: enforce ZIP slip (`../` / absolute path) rejection, Unix symlink rejection (`0o120000`), forbidden serialization/script extensions (`.pkl`, `.joblib`, `.py`, `.sh`, `.exe`, etc.), decompression ratio limits, per-entry and total uncompressed size bounds, and zero execution of any bundled archive scripts.

### 5.3 Documentation, Licensing & Scientific Provenance Gates
- **License Verification (`license_registry.csv`):** Classify internal research, academic training, commercial training, modification, redistribution, and weight redistribution separately. Any dataset lacking explicit redistributable/commercial license grants must be marked `LICENSE_UNVERIFIED` and barred from commercial deployment claims.
- **Species Separation (`species_distribution.csv`):** Tag explicitly as `LITOPENAEUS_VANNAMEI`, `PENAEUS_MONODON` (*TigerShrimpBD* where documented), `OTHER_DOCUMENTED_SPECIES`, or `UNKNOWN_SPECIES`. Never silently promote *P. monodon* photographs as validated *L. vannamei* diagnostic evidence.
- **Taxonomy & Evidence Levels (`label_mapping.csv`, `disease_taxonomy.json`):** Preserve original class labels; distinguish `LAB_CONFIRMED` (PCR/histopathology documented) from `EXPERT_REVIEWED`, `SOURCE_DATASET_LABEL`, `VISUAL_SIGN_ONLY`, `WEAK_LABEL`, `UNKNOWN_LABEL`, and `CONTRADICTORY_LABEL`. Never treat visual signs (e.g., white spots/white muscle) as laboratory pathogen confirmation without evidence.
- **Image Inventory, Modality & Quality Screening:** Decode every file via PIL/Pillow (`img.verify()` + load), compute both file SHA-256 and normalized decoded RGB pixel SHA-256 (stripping sensitive EXIF metadata from derived manifests), classify modality (whole shrimp / external body / close-up lesion / hepatopancreas / microscopy / composite figure), and flag corruption, blur, extreme exposure, watermarks, or non-shrimp frames without deleting scientifically meaningful abnormalities.

### 5.4 Provenance, Deduplication & 1,000-Image Shortfall Accounting
- Reuse Phase 4D.4.4/4D.4.5 strict normalization (`DatasetIngestionEngine.normalize_augmentation_flag` & `inspect_image_manifest`) keeping `ORIGINAL` / `AUGMENTED` / `UNKNOWN` / `INVALID` and `DECLARED_ORIGINAL` vs `VERIFIED_GENUINE` strictly separated.
- **Exact & Near Deduplication:** Group identical byte/pixel SHA-256s (`exact_duplicates.csv`), screen perceptual/difference/wavelet hashes for resized/flipped/rotated/recompressed variants without all-pairs bottlenecks (`near_duplicate_groups.csv`, `duplicate_review_queue.csv`), and quarantine cross-label conflicts (`label_conflicts.csv`).
- **Specimen / Collection Grouping & `1,000`-Image Target:** Track both unique verified genuine photographs and independent specimen/collection groups per class against `1,000` (`shortfall = max(0, 1000 - unique_eligible_genuine_count)`), strictly prohibiting inflation via duplicates, augmentations, or synthetic imagery.

### 5.5 Leakage-Resistant Splitting, Registry & Tooling
- **Group-Aware Partitioning (`70%` / `15%` / `15%` target, deterministic seed):** Group by exact duplicate cluster, confirmed near-duplicate group, parent-augmented family, and documented specimen/collection session before stratified assignment; keep augmented derivatives out of `validation.csv` and `test.csv`; freeze `test.csv`; evaluate source-domain and *L. vannamei* target-species holdouts where supported.
- **Reusable Tooling & AquaIntel Integration:** Implement `ai/data_ops/prepare_disease_image_dataset.py` (CLI with `--dry-run`, `--input-dir`, `--output-dir`, `--seed`, deterministic manifest checksumming), lightweight manifest image loader with quarantine & SHA-256 verification, immutable version registration (`aquaintel_prawn_disease_images_v1`) in an isolated DB (never `./aquaintel.db`), leakage audit (`leakage_audit.json`), contact sheets (local only if license-restricted), `dataset_card.md`, `data_dictionary.md`, `collection_shortfall.csv`, and dedicated test suite `backend/tests/test_phase4d5_1_disease_image_dataset.py`.

---

## 6. Class Coverage Baseline (Current Empty-Source State)

All candidate disease classes currently stand at **0** supplied / **0** verified genuine images in the workspace (`shortfall = 1,000` pending intake of source archives):

| Candidate Disease Class | Source Archives Present | Raw Images | Verified Genuine | Unique Eligible Genuine | Target | Shortfall | Current Readiness |
|---|---|---:|---:|---:|---:|---:|---|
| `HEALTHY_APPEARING` | Missing | 0 | 0 | 0 | 1,000 | 1,000 | `NOT_PRESENT_IN_SOURCE_DATASETS` |
| `WSSV` | Missing | 0 | 0 | 0 | 1,000 | 1,000 | `NOT_PRESENT_IN_SOURCE_DATASETS` |
| `AHPND` | Missing | 0 | 0 | 0 | 1,000 | 1,000 | `NOT_PRESENT_IN_SOURCE_DATASETS` |
| `WFS` | Missing | 0 | 0 | 0 | 1,000 | 1,000 | `NOT_PRESENT_IN_SOURCE_DATASETS` |
| `EHP` | Missing | 0 | 0 | 0 | 1,000 | 1,000 | `NOT_PRESENT_IN_SOURCE_DATASETS` |
| `IMNV` | Missing | 0 | 0 | 0 | 1,000 | 1,000 | `NOT_PRESENT_IN_SOURCE_DATASETS` |
| `IHHNV` | Missing | 0 | 0 | 0 | 1,000 | 1,000 | `NOT_PRESENT_IN_SOURCE_DATASETS` |
| `YHV` | Missing | 0 | 0 | 0 | 1,000 | 1,000 | `NOT_PRESENT_IN_SOURCE_DATASETS` |
| `TSV` | Missing | 0 | 0 | 0 | 1,000 | 1,000 | `NOT_PRESENT_IN_SOURCE_DATASETS` |
| `VIBRIOSIS` | Missing | 0 | 0 | 0 | 1,000 | 1,000 | `NOT_PRESENT_IN_SOURCE_DATASETS` |
| `BLACK_GILL` | Missing | 0 | 0 | 0 | 1,000 | 1,000 | `NOT_PRESENT_IN_SOURCE_DATASETS` |
| `SHELL_DISEASE` | Missing | 0 | 0 | 0 | 1,000 | 1,000 | `NOT_PRESENT_IN_SOURCE_DATASETS` |
| `MUSCLE_OPACITY` | Missing | 0 | 0 | 0 | 1,000 | 1,000 | `NOT_PRESENT_IN_SOURCE_DATASETS` |
| `OTHER_ABNORMALITY` / `UNKNOWN` | Missing | 0 | 0 | 0 | 1,000 | 1,000 | `NOT_PRESENT_IN_SOURCE_DATASETS` |

*(No actual disease class claims are implied; taxonomy reflects candidate inspection categories from Section 18 only.)*

---

## 7. Final Acceptance Gate & Dataset Readiness Verdict

- **Protected State & Safety Gate:** **PASS** — `aquaintel.db`, `disease_risk_pipeline.joblib`, protected structured CSVs, Git branch/HEAD, existing source code, and actuator safety gates are completely untouched; zero hardware/actuator execution; zero fabricated images or statistics.
- **Input Dataset Availability Gate:** **BLOCKED** — Neither `TigerShrimpBD A Tiger Shrimp Image Dataset.zip` nor `ShrimpDiseaseImageBD An Image Dataset for Computer Vision-Based Detection of Shrimp Diseases in Bangladesh.zip` exists in `ai/data/disease_images/incoming/` or anywhere inside the workspace.

### FINAL DATASET READINESS VERDICT: **VERDICT C — DATASET NOT READY — BLOCKING DATA QUALITY, PROVENANCE OR LICENSING ISSUES REMAIN**

**Blocking Gap:** Essential source archives (*TigerShrimpBD* and *ShrimpDiseaseImageBD*) are unavailable in the workspace (`ai/data/disease_images/incoming/`).  

**Next Action Required (Awaiting User):**
1. Provide or place `TigerShrimpBD A Tiger Shrimp Image Dataset.zip` and/or `ShrimpDiseaseImageBD An Image Dataset for Computer Vision-Based Detection of Shrimp Diseases in Bangladesh.zip` into `ai/data/disease_images/incoming/` (or authorize reading them from an explicit path).
2. Re-authorize execution of **Phase 4D.5.1** once the archive(s) are supplied so secure extraction, image decoding, deduplication, provenance auditing, leakage-resistant splitting, and isolated registry integration can run against real images.
3. Keep **Phase 4D.5.2 (Computer Vision Training)** and **Phase 4E** paused until Phase 4D.5.1 completes cleanly.
