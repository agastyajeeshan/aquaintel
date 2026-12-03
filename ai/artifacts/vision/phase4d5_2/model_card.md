# AquaIntel Prawn Disease CV Research Prototype — Model Card (`v0.1.0-research`)

## Governance & Clinical Safety Classifications
- `RESEARCH_PROTOTYPE`
- `NON_CLINICAL`
- `TARGET_SPECIES_UNVALIDATED`
- `PRODUCTION_DEPLOYMENT_BLOCKED`

**Selected Research Candidate:** `EXP_IMB2_GROUP_BALANCED` (`resnet18`, weights `ResNet18_Weights.IMAGENET1K_V1`)
**Dataset Provenance:** Phase 4D.5.1 `dsimg_v1_4e23027060c2` (`checksums.sha256: 4e23027060c29e09ff3cf4ddf02d5bec7231915cbba97c38bbd435325686b5ab`)

## Intended Use & Prohibited Uses
- **Intended Use:** Strictly software-only Phase 4D.5.2 computer vision methodology benchmarking on published research datasets.
- **Prohibited Uses:** Clinical diagnosis, veterinary treatment decisions, pathogen declaration (*WSSV* PCR substitute), commercial deployment on *Litopenaeus vannamei*, or automated feeder/aerator/dosing control.

## Scientific Limitations (Mandatory Disclosures)
1. **Zero Verified Target Species (`Litopenaeus vannamei` = 0):** *TigerShrimpBD* depicts *Penaeus monodon* (`1,001`); *ShrimpDiseaseImageBD* is `UNKNOWN_SPECIES` (`1,147`).
2. **Zero Lab Confirmation (`lab_confirmed = 0`):** Supervision is source-labeled visual inspection only (not PCR or histopathology).
3. **Severe Class Imbalance:** Training `YELLOW_HEAD_DISEASE` has only `34` images (validation `n=8`, where 1 sample = 12.5 percentage points recall).
4. **Background & Source Confounding:** Cramér's V = `0.4304`; empty-border background-only diagnostic achieved Val Macro F1 = `0.643`.

## Validation Performance (`n=325`, Frozen Test Partition Untouched)
- **Validation Accuracy:** `0.8215` | **Macro F1:** `0.7712` | **Balanced Accuracy:** `0.7858`
- **Group-Level Macro F1:** `0.7645` (groups `205`)
- **Calibration Status:** `UNCALIBRATED_EXPERIMENTAL_PROBABILITIES` (ECE `0.0589`)
- **Target-Species Validation Status:** `INSUFFICIENT_TARGET_SPECIES_EVIDENCE`
