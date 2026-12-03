# AquaIntel — Submission Package Inventory (December 4, 2026)

**Status:** Academic Software Research Prototype  
**Governance Classification:** `RESEARCH_PROTOTYPE` · `NON_CLINICAL` · `TARGET_SPECIES_UNVALIDATED` · `PRODUCTION_DEPLOYMENT_BLOCKED`

> [!NOTE]
> This directory and `AQUAINTEL_FINAL_SUBMISSION.zip` contain **sanitized submission documentation, Mermaid system/AI/hardware architecture diagrams, verified model performance/Grad-CAM graphs, benchmark metrics (`experiment_results.csv`, `independent_test_evaluation.json`), dataset citations, limitations, installation/startup guides, and the 5-minute demo script**. No passwords, bearer tokens, private keys, protected SQLite databases (`aquaintel.db`), virtual environments (`venv/`), `node_modules/`, raw application source code, or binary model weight files are embedded in the archive (full runnable application code and model artifacts reside in the AquaIntel project workspace).

## Directory Inventory

### `01_REPORTS/`
- `AQUAINTEL_FINAL_PROJECT_REPORT.md` — High-level problem statement, software capabilities, verified test totals, and scientific limits
- `AQUAINTEL_FINAL_SUBMISSION_READINESS_REPORT.md` — Integrated verification, Mode A/B/C readiness, frozen test attestation, and startup manual
- `AQUAINTEL_PHASE_4D_5_2_COMPUTER_VISION_TRAINING_REPORT.md` — 21-experiment benchmark matrix, ResNet-18 training, Grad-CAM/shortcut forensics, and test metrics
- `AQUAINTEL_PHASE_4D_5_1_REAL_PRAWN_DISEASE_IMAGE_DATASET_REPORT.md` — Dataset ingestion, deduplication, quarantine, and leakage-free split audit

### `02_ARCHITECTURE_AND_HARDWARE/`
- `SYSTEM_AND_AI_ARCHITECTURE.md` — End-to-end platform diagram, Mode A/B/C hybrid AI pipeline diagram, and proposed ESP32/LoRa hardware interlock architecture

### `03_MODEL_PERFORMANCE_AND_EXPLAINABILITY/`
- `architecture_and_experiment_comparison.png` — Validation Macro F1 comparison across baselines and neural architectures
- `best_candidate_training_curves.png` — `EXP_IMB2_GROUP_BALANCED` ResNet-18 training loss, accuracy, and Macro F1 progression
- `per_class_metrics.png` — Validation per-class precision, recall, and F1 chart
- `validation_confusion_matrix.png` — Validation 5-class confusion matrix (`n=325`)
- `test_confusion_matrix.png` — Frozen independent test 5-class confusion matrix (`n=325`, evaluated once)
- `calibration_confidence_and_risk_coverage.png` — Uncalibrated reliability diagram (`ECE=0.059`), confidence histogram, and selective risk-coverage curve
- `latency_and_model_size_comparison.png` — CPU batch-1 latency vs safetensors model size across architectures
- `gradcam_validation_examples.png` — Correct vs misclassified Grad-CAM saliency maps & outer-border attention scores
- `source_by_class_distribution.png` — Dataset-source vs disease-class distribution (`Cramer's V = 0.4304`)
- `experiment_results.csv` — Complete 21-experiment metrics table
- `independent_test_evaluation.json` — One-shot frozen test report (accuracy `0.8154`, Macro F1 `0.7655`, group Macro F1 `0.7925`)
- `model_card.md` — Model metadata, provenance, and governance card

### `04_STARTUP_DEMO_AND_CITATIONS/`
- `INSTALLATION_AND_STARTUP_GUIDE.md` — Prerequisites, environment setup, isolated demo launch, and regression commands
- `FIVE_MINUTE_DEMO_SCRIPT.md` — Timed 5-minute walkthrough across all 12 submission topics
- `DATASET_CITATIONS_AND_LIMITATIONS.md` — Mendeley DOIs (`10.17632/9dj4sk5d55.1`, `10.17632/jhrtdj9txm.3`), CC BY 4.0 attribution, and confounding limitations
  (Executable isolated demo helpers remain anchored at repository root: `scripts/prepare_isolated_demo_db.py` and `scripts/start_submission_demo.sh`.)

### `05_SCREENSHOTS/`
- `SCREENSHOT_CAPTURE_STATUS.md` — Current capture status & list of 14 verified routes (`01_login_page.png` .. `14_mlops_studio.png` to be added once Chrome DevTools `DevToolsActivePort` is active)
