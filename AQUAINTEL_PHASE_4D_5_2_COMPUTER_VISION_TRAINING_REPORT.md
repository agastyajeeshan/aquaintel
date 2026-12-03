# AQUAINTEL — PHASE 4D.5.2 COMPUTER VISION TRAINING, BENCHMARKING & INDEPENDENT EVALUATION REPORT

**Generated:** 2026-12-03  
**Project:** AquaIntel (Target Species: *Litopenaeus vannamei*)  
**Model Identifier:** `AQUAINTEL-CV-DISEASE-RESEARCH-V1` (`0.1.0-research`, `resnet18`)  
**Governance Classification:** `RESEARCH_PROTOTYPE` · `NON_CLINICAL` · `TARGET_SPECIES_UNVALIDATED` · `PRODUCTION_DEPLOYMENT_BLOCKED`  
**Isolated Registry Status:** `EXPERIMENTAL` / `OFFLINE` (`can_deploy_production = False`)

---

## 1. Executive Summary

AquaIntel Phase 4D.5.2 trained, benchmarked, audited, and froze an experimental 5-class shrimp disease visual classifier built on ImageNet-pretrained `resnet18` (`ResNet18_Weights.IMAGENET1K_V1`) over the verified Phase 4D.5.1 image foundation (`dsimg_v1_4e23027060c2`, `2,148` genuine non-augmented photographs across `1,326` groups).

- **Selected Final Candidate (Validation-Only Selection):** `EXP_IMB2_GROUP_BALANCED` (`resnet18`, group-balanced sampling, cross-entropy, full-image 224x224 letterbox-pad resize, 10 epochs).
  - **Validation (`n=325`):** Accuracy **0.8215** (`82.15%`), Macro F1 **0.7712**, Balanced Accuracy **0.7858**, Group-Level Macro F1 **0.7645**, ROC-AUC (OvR) **0.9473**.
- **One-Shot Frozen Independent Test Evaluation (`n=325`, `197` groups; evaluated once with zero post-test tuning):**
  - **Test Accuracy:** **0.8154** (`81.54%`)
  - **Test Macro F1:** **0.7655**
  - **Test Balanced Accuracy:** **0.7549**
  - **Test Group-Level Macro F1:** **0.7925** (`87.82%` group accuracy; 95% bootstrap CI `[0.6833, 0.8561]`)
  - **CPU Inference Latency (Batch 1):** median **7.842 ms** (`127.51 img/s`), safetensors bundle **42.692 MB**.
- **Critical Scientific Limitations Retained:** Background shortcut learning and dataset-source confounding were **explicitly measured and NOT eliminated**:
  - Center-occluded border-only classifier (`DIAG_BG_ONLY_BORDER`) achieved **0.7723** accuracy (**0.643** Macro F1) from empty tray/table border pixels alone.
  - Dataset-source classifier (`DIAG_SOURCE_PRED_FULL` / `DIAG_SOURCE_PRED_ROI`) achieved **0.9969** (full) and **0.9631** (body ROI) accuracy.
  - Cross-source generalization dropped sharply (`DIAG_HOLDOUT_TS_TO_SD` Macro F1 **0.4193**, `DIAG_HOLDOUT_SD_TO_TS` Macro F1 **0.3907**).
  - Training data contains **0 verified *Litopenaeus vannamei* photographs** and **0 laboratory RT-qPCR-confirmed labels**.

Consequently, the frozen model is strictly governed as **`RESEARCH_PROTOTYPE` / `NON_CLINICAL` / `TARGET_SPECIES_UNVALIDATED` / `PRODUCTION_DEPLOYMENT_BLOCKED`**.

---

## 2. Dataset Foundation & Integrity Verification

All runs verified Phase 4D.5.1 immutability prior to execution (`ai/vision/dataset.py:verify_phase4d51_dataset_integrity`):

- **Dataset Version ID:** `dsimg_v1_4e23027060c2`
- **SHA-256 Manifest Digest:** `4e23027060c29e09ff3cf4ddf02d5bec7231915cbba97c38bbd435325686b5ab` (`2,177` verified file entries)
- **Genuine Canonicals:** `2,148` photographs (`1,326` specimen/source groups; `1,001` *TigerShrimpBD_v1* + `1,147` *ShrimpDiseaseImageBD_v3*)
- **Leakage-Guarded Splits:** `train = 1,498`, `validation = 325`, `test = 325` (`0` overlapping `group_id`s)
- **Classes (5):** `HEALTHY`, `WSSV`, `BLACK_GILL`, `YELLOW_HEAD_DISEASE`, `BLACK_GILL_AND_WSSV`
- **Species / Lab Confirmation Counts:** `verified_vannamei_count = 0`, `lab_confirmed_count = 0`

---

## 3. Hardware, Execution & Pretrained Provenance

- **Host:** Apple M5 ARM64 (`10` CPU cores, `16 GiB` RAM, `macOS-27.2.1-arm64`)
- **PyTorch / Torchvision:** `torch==2.15.0`, `torchvision==0.29.2`, `safetensors==0.8.0`
- **Compute Device Fallback:** `torch.backends.mps.is_built() == True`, `mps_available == False` under macOS sandbox restrictions -> executed deterministically on 4-thread CPU (`threads=4`).
- **Pretrained Weight Cache (`ai/artifacts/vision/phase4d5_2/pretrained_cache`):**
  - `mobilenet_v3_small` (`IMAGENET1K_V1`, `10.31 MB`, `2,542,856` params, `sha256` prefix `047dcff4addef86e`)
  - `mobilenet_v3_large` (`IMAGENET1K_V2`, `22.13 MB`, `5,483,032` params, `sha256` prefix `5c1a416349c4cf29`)
  - `efficientnet_b0` (`IMAGENET1K_V1`, `21.44 MB`, `5,288,548` params, `sha256` prefix `7f5810bc96def8f7`)
  - `resnet18` (`IMAGENET1K_V1`, `46.83 MB`, `11,689,512` params, `sha256` prefix `f37072fd47e89c5e`)
- **Deferred Optional Backbone:** `EXP_OPT_EFFNET_B2` explicitly recorded in `skipped_experiments.json` (`EfficientNet-B0` required ~229s/epoch on CPU fallback).

---

## 4. Complete 21-Experiment Benchmark Matrix (Validation Split, n=325)

From `ai/artifacts/vision/phase4d5_2/metrics/experiment_results.csv`:

| Experiment ID | Task | Backbone / Model | Strategy / Balancing / ROI | Epochs | Val Acc | Val Macro F1 | Balanced Acc | Group Macro F1 | Dur (s) |
| :--- | :--- | :--- | :--- | :---: | :---: | :---: | :---: | :---: | :---: |
| `BASE_MAJORITY_CLASS` | `disease_5class` | Majority Baseline | Always predicts HEALTHY | 0 | 0.3815 | 0.1105 | 0.2000 | 0.1133 | 0.5 |
| `BASE_STRATIFIED_RANDOM` | `disease_5class` | Stratified Random | Seeded prior random draw | 0 | 0.3323 | 0.2227 | 0.2236 | 0.2158 | 0.5 |
| `BASE_COLOR_HIST_LOGREG` | `disease_5class` | Color Hist LogReg | Balanced RGB+HSV (128px) | 0 | 0.6369 | 0.5696 | 0.6299 | 0.6240 | 0.5 |
| `EXP_A1_MNV3_SMALL` | `disease_5class` | `mobilenet_v3_small` | CE / standard / full_image | 8 | 0.7692 | 0.6736 | 0.6711 | 0.6896 | 553.3 |
| `EXP_A2_MNV3_LARGE` | `disease_5class` | `mobilenet_v3_large` | CE / standard / full_image | 5 | 0.7908 | 0.6820 | 0.6793 | 0.6968 | 630.3 |
| `EXP_A3_EFFNET_B0` | `disease_5class` | `efficientnet_b0` | CE / standard / full_image | 4 | 0.8185 | 0.7194 | 0.7141 | 0.7192 | 917.1 |
| `EXP_A4_RESNET18` | `disease_5class` | `resnet18` | CE / standard / full_image | 10 | 0.8062 | 0.7395 | 0.7519 | 0.7613 | 394.2 |
| `EXP_IMB1_WEIGHTED_CE` | `disease_5class` | `resnet18` | Weighted CE / standard / full | 10 | 0.8062 | 0.7481 | 0.7690 | 0.7730 | 463.3 |
| **`EXP_IMB2_GROUP_BALANCED`** | `disease_5class` | **`resnet18`** | **CE / group_balanced / full** | **10** | **0.8215** | **0.7712** | **0.7858** | **0.7645** | **434.0** |
| `EXP_IMB3_FOCAL_TOP2` | `disease_5class` | `efficientnet_b0` | Focal / standard / full_image | 4 | 0.7631 | 0.6848 | 0.7325 | 0.7307 | 314.9 |
| `EXP_B1_DEPLOYABLE_ROI` | `disease_5class` | `resnet18` | CE / group_balanced / deployable_roi | 10 | 0.7815 | 0.7358 | 0.7388 | 0.7626 | 428.4 |
| `EXP_C1_BG_ROBUST` | `disease_5class` | `resnet18` | CE / group_balanced / bg_robust | 10 | 0.8123 | 0.7705 | 0.7747 | 0.7833 | 385.3 |
| `SHORTLIST_RESNET18_SEED123` | `disease_5class` | `resnet18` | Stage 1+2+3 (seed=123) | 12 | 0.7908 | 0.7562 | 0.7653 | 0.7752 | 489.9 |
| `SHORTLIST_RESNET18_SEED2026` | `disease_5class` | `resnet18` | Stage 1+2+3 (seed=2026) | 12 | 0.8031 | 0.7451 | 0.7534 | 0.7734 | 171.1* |
| `EXP_B2_MATCHED_FULL` | `matched_3class` | `mobilenet_v3_small` | Annotated 3-class full_image | 7 | 0.6667 | 0.6593 | 0.6393 | 0.6367 | 176.6 |
| `EXP_B2_MATCHED_ORACLE_ROI` | `matched_3class` | `mobilenet_v3_small` | Annotated 3-class oracle lesion ROI | 7 | 0.7281 | 0.7081 | 0.7104 | 0.7444 | 174.5 |
| `DIAG_BG_ONLY_BORDER` | `diagnostic_bg_only` | `mobilenet_v3_small` | Center-occluded border only | 7 | 0.7723 | 0.6430 | 0.6209 | 0.6612 | 428.1 |
| `DIAG_SOURCE_PRED_FULL` | `source_2class` | `tiny_cnn_diag` | Full image source classifier | 6 | 0.9969 | 0.9969 | 0.9971 | 1.0000 | 54.1 |
| `DIAG_SOURCE_PRED_ROI` | `source_2class` | `tiny_cnn_diag` | Body ROI source classifier | 6 | 0.9631 | 0.9630 | 0.9657 | 0.9769 | 102.7 |
| `DIAG_HOLDOUT_TS_TO_SD` | `cross_source_3class` | `mobilenet_v3_small` | Train TigerShrimp -> Val SDIBD | 7 | 0.4577 | 0.4193 | 0.5026 | 0.3556 | 337.6 |
| `DIAG_HOLDOUT_SD_TO_TS` | `cross_source_3class` | `mobilenet_v3_small` | Train SDIBD -> Val TigerShrimp | 7 | 0.5282 | 0.3907 | 0.5522 | 0.3947 | 240.2 |

*\*`SHORTLIST_RESNET18_SEED2026` resumed cleanly from epoch 9 checkpoint (`171.1s` for remaining epochs 10–12).*

---

## 5. One-Shot Frozen Independent Test Set Evaluation (`splits/test.csv`, n=325)

Evaluated **once** via `ai/vision/test_evaluation.py` against `ai/artifacts/vision/phase4d5_2/models/aquaintel_cv_resnet18_v1` (`weights_sha256: f85582db09b2659e67472a33c23ce0b1c7e6babef8d39673963404eb60311be5`) with zero post-test tuning (`reports/independent_test_evaluation.json`):

### 5.1 Overall Validation vs. Test Comparison

| Metric | Validation (n=325) | Frozen Test (n=325) | Group-Level Test (197 groups) |
| :--- | :---: | :---: | :---: |
| **Accuracy** | 0.8215 | **0.8154** | 0.8782 (95% CI `[0.8298, 0.9239]`) |
| **Macro F1** | 0.7712 | **0.7655** | 0.7925 (95% CI `[0.6833, 0.8561]`) |
| **Balanced Accuracy** | 0.7858 | **0.7549** | 0.7743 |
| **Macro Precision** | 0.7622 | 0.7919 | 0.8201 |
| **Macro OvR ROC-AUC** | 0.9473 | 0.9618 | 0.9788 |
| **Brier Score** | 0.2618 | 0.2769 | 0.1735 |

### 5.2 Per-Class Test Performance (`n=325`)

| Canonical Class | Support | TP | Precision | Recall | F1 | Recall Wilson 95% CI |
| :--- | :---: | :---: | :---: | :---: | :---: | :---: |
| `HEALTHY` | 124 | 106 | 0.9725 | 0.8548 | 0.9099 | `[0.7822, 0.9062]` |
| `WSSV` | 122 | 107 | 0.8231 | 0.8770 | 0.8492 | `[0.8070, 0.9241]` |
| `BLACK_GILL` | 36 | 27 | 0.5510 | 0.7500 | 0.6353 | `[0.5893, 0.8625]` |
| `YELLOW_HEAD_DISEASE` | 8 | 6 | 1.0000 | 0.7500 | 0.8571 | `[0.4093, 0.9285]` |
| `BLACK_GILL_AND_WSSV` | 35 | 19 | 0.6129 | 0.5429 | 0.5758 | `[0.3819, 0.6953]` |

### 5.3 Test Confusion Matrix (`n=325`)

Rows = True Source Label; Columns = Predicted Class (`HEALTHY`, `WSSV`, `BLACK_GILL`, `YHD`, `BG+WSSV`):

```text
HEALTHY             : [106,   5,  13,   0,   0]
WSSV                : [  1, 107,   4,   0,  10]
BLACK_GILL          : [  1,   6,  27,   0,   2]
YELLOW_HEAD_DISEASE : [  0,   1,   1,   6,   0]
BLACK_GILL_AND_WSSV : [  1,  11,   4,   0,  19]
```

### 5.4 Source-Stratified Test & Uncertainty Behavior

- **`TigerShrimpBD_v1` (`n=150`):** Accuracy **0.9467**, Macro F1 **0.7028** (`BLACK_GILL` recall 0/6 on TigerShrimpBD subset).
- **`ShrimpDiseaseImageBD_v3` (`n=175`):** Accuracy **0.7029**, Macro F1 **0.6897**, Balanced Accuracy **0.7104**.
- **Selective Prediction (`confidence_threshold = 0.60` on Test `n=325`):**
  - Accepted (`RESEARCH_PREDICTION_AVAILABLE`): `296` (coverage `91.08%`, selective accuracy **0.8412**)
  - Abstained: `20` `LOW_CONFIDENCE`, `9` `UNKNOWN_OR_UNCERTAIN`
  - At `0.90` threshold: coverage `63.69%`, selective accuracy **0.9420**.
- **Measured CPU Latency:** Batch 1 median **7.842 ms** (p95 **8.226 ms**), Batch 16 median **234.128 ms** (p95 **275.506 ms**).

---

## 6. Background & Source Confounding + Grad-CAM Forensics

1. **Statistical Coupling:** Cramér's V between dataset source and class is **0.4304** ($\chi^2 = 337.76, p = 7.71 \times 10^{-72}$). `YELLOW_HEAD_DISEASE` appears exclusively in *TigerShrimpBD_v1*; `BLACK_GILL_AND_WSSV` appears exclusively in *ShrimpDiseaseImageBD_v3*.
2. **Shortcut Signal:** Training on only outer border pixels (center `[0.18..0.82]` masked to neutral gray) yielded `0.7723` accuracy (`0.6430` Macro F1). Training `tiny_cnn_diag` to predict dataset source achieved `0.9969` (full image) and `0.9631` (body ROI).
3. **Grad-CAM Audit (`explainability/explainability_summary.json`):** Among `58` validation errors, clean true-positive predictions centered on carapace regions (`BorderAttn = 0.22–0.27`), whereas misclassifications such as `TSBD_03588` (`BorderAttn = 0.5128`) and `TSBD_03668` (`BorderAttn = 0.5082`) attended heavily to tray/table borders.
4. **Conclusion:** Background shortcut learning has **NOT been eliminated**. Cross-source evaluation remains low (`0.3907–0.4193` Macro F1), underscoring why `EXP_C1_BG_ROBUST` (`0.7705` Macro F1, `0.7833` group Macro F1) and runtime Grad-CAM `border_attention_fraction` warnings are retained diagnostically.

---

## 7. Artifact Integrity & Governance Verification

- **Published Safetensors Bundle:** `ai/artifacts/vision/phase4d5_2/models/aquaintel_cv_resnet18_v1/` (`weights_sha256`: `f85582db09b2659e67472a33c23ce0b1c7e6babef8d39673963404eb60311be5`, verified clean via `checksums.sha256`).
- **Isolated Governance Registry:** `ai/artifacts/vision/phase4d5_2/vision_experiment_registry.db` (`AQUAINTEL-CV-DISEASE-RESEARCH-V1`, `EV-CV-51D8CC6016`, `lifecycle_status = EXPERIMENTAL`, `deployment_status = OFFLINE`, `can_deploy_production = False`).
- **Protected Baseline Intact:** `aquaintel.db` (`86ce05f2...`), `disease_risk_pipeline.joblib` (`9fe2f8ca...`), and Phase 4D.5.1 `checksums.sha256` (`4e230270...`) remain byte-identical.
