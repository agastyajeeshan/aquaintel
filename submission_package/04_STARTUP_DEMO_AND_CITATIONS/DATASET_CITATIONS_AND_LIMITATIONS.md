# AquaIntel — Dataset Citations, Attribution & Scientific Limitations

## 1. Real Image Research Datasets (Phase 4D.5.1 & 4D.5.2)

| Dataset | Version | License | DOI / Official URL | Genuine Canonicals Used | Target Classes |
| :--- | :---: | :---: | :--- | :---: | :--- |
| **TigerShrimpBD** | v1 | CC BY 4.0 | DOI: `10.17632/9dj4sk5d55.1` (`https://data.mendeley.com/datasets/9dj4sk5d55/1`) | 1,001 original photos (2,573 publisher-augmented photos excluded from canonical evaluation/train splits) | `HEALTHY`, `WSSV`, `BLACK_GILL`, `YELLOW_HEAD_DISEASE` |
| **ShrimpDiseaseImageBD** | v3 | CC BY 4.0 | DOI: `10.17632/jhrtdj9txm.3` (`https://data.mendeley.com/datasets/jhrtdj9txm/3`); Publication: `https://pmc.ncbi.nlm.nih.gov/articles/PMC12048804/` | 1,147 valid canonicals (2 corrupt/unreadable quarantined/excluded from 1,149 publisher total) | `HEALTHY`, `WSSV`, `BLACK_GILL`, `BLACK_GILL_AND_WSSV` |

- **Merged Verified Foundation:** `dsimg_v1_4e23027060c2` (`checksums.sha256`: `4e23027060c29e09ff3cf4ddf02d5bec7231915cbba97c38bbd435325686b5ab`, `2,177` verified file hashes).
- **Group-Leakage-Free Partitioning (`1,326` groups):** `train = 1,498`, `validation = 325`, `test = 325` (`0` shared `group_id` across splits).

## 2. Pretrained Neural Weights Provenance

- **Selected Backbone:** `torchvision.models.resnet18` (`ResNet18_Weights.IMAGENET1K_V1`, cached weights SHA-256 prefix `f37072fd47e89c5e`).
- **Additional Screened Backbones:** `mobilenet_v3_small` (`IMAGENET1K_V1`), `mobilenet_v3_large` (`IMAGENET1K_V2`), `efficientnet_b0` (`IMAGENET1K_V1`). All pretrained on ImageNet-1K.

## 3. Tabular Disease Risk Baseline Provenance (Mode B)

- **Artifact:** `ai/artifacts/disease_risk_pipeline.joblib` (`AQUAINTEL-RF-DISEASE-V1.0-SYNTHETIC`).
- **Source:** Synthetic tabular baseline (`1,200` rows from project starter archive), explicitly marked experimental and non-clinical.

## 4. Documented Limitations

1. **Species Mismatch:** `verified_vannamei_count = 0` (`TigerShrimpBD` targets *Penaeus monodon*; `ShrimpDiseaseImageBD` has unverified/mixed species tags).
2. **Label Provenance:** `lab_confirmed_count = 0` (visual source labels only; zero RT-qPCR molecular ground truth).
3. **Background & Source Confounding:** Cramer's V `0.4304` ($\chi^2 = 337.76, p = 7.71 \times 10^{-72}$); border-only shortcut model achieved `0.7723` validation accuracy (`0.6430` Macro F1); full-image source predictor `0.9969` (`0.9631` even on body ROI); cross-source transfer Macro F1 dropped to `0.3907–0.4193`.
4. **Calibration:** Softmax probabilities are uncalibrated (`ECE = 0.059` validation); confidence abstention (`< 0.60`) and Grad-CAM border warnings mitigate but do not eliminate overconfident domain-shift errors.
