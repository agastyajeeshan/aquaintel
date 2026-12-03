"""
AquaIntel — Independent Model Evaluation Engine
Evaluates trained candidate models and baselines on held-out independent test datasets.
Strictly preserves missing metrics as None (never fabricates 0s or unsupported accuracies)
and maintains UNCALIBRATED_EXPERIMENTAL_ESTIMATE until field residual calibration is proven.
"""

import math
import time
import uuid
from datetime import datetime, timezone
from typing import Dict, Any, List, Optional

import numpy as np
import pandas as pd
from sklearn.metrics import (
    accuracy_score,
    average_precision_score,
    classification_report,
    confusion_matrix,
    f1_score,
    mean_absolute_error,
    mean_squared_error,
    r2_score,
    roc_auc_score,
)
from sklearn.preprocessing import label_binarize

try:
    from app.models import DatasetVersionRecord, ModelEvaluationRecord
except ImportError:
    from backend.app.models.models import DatasetVersionRecord, ModelEvaluationRecord

from ai.monitoring.conformal import ConformalEvaluator
from ai.monitoring.performance_evaluator import PerformanceEvaluator
from ai.training.artifact_manager import ArtifactIntegrityError, ModelArtifactManager
from ai.data_ops.ingestion import DatasetIngestionEngine, REPO_ROOT


class IndependentModelEvaluator:
    """
    Reuses PerformanceEvaluator & ConformalEvaluator to produce auditable,
    independent candidate evaluations saved to `model_evaluations`.
    """

    @classmethod
    def evaluate_candidate(
        cls,
        db: Any,
        model_id: str,
        model_version: str,
        dataset_version_id: str,
        target_column: str,
        evaluated_by: str,
        farm_id: Optional[int] = None,
        allow_synthetic: bool = False,
        min_samples: int = 5,
        allow_global_artifact: bool = True,
        calibration_q_hat: Optional[float] = None,
        calibration_dataset_version_id: Optional[str] = None,
    ) -> ModelEvaluationRecord:
        ds_rec = db.query(DatasetVersionRecord).filter(
            DatasetVersionRecord.version_id == dataset_version_id
        ).first()
        if not ds_rec:
            raise LookupError(f"Dataset version '{dataset_version_id}' not found.")
        if ds_rec.farm_id is not None and farm_id is not None and ds_rec.farm_id != farm_id:
            raise PermissionError("Tenant isolation: evaluation dataset belongs to another farm.")
        if ds_rec.is_synthetic and not allow_synthetic:
            raise PermissionError("Evaluation dataset is synthetic and requires allow_synthetic=True.")

        # Verify artifact metadata ownership BEFORE loading binary from disk (F05a)
        art_meta = ModelArtifactManager.get_artifact_record(db, model_id, model_version, farm_id=farm_id)
        if not art_meta:
            raise LookupError(f"Artifact metadata not found for '{model_id}:{model_version}'.")
        if art_meta.farm_id is None and not allow_global_artifact:
            raise PermissionError("Evaluating global platform artifacts requires platform administrator authorization.")
        if art_meta.farm_id is not None and farm_id is not None and art_meta.farm_id != farm_id:
            raise PermissionError(
                f"Tenant isolation: Model artifact '{model_id}:{model_version}' belongs to farm {art_meta.farm_id}."
            )

        if ds_rec.feature_schema_version != art_meta.feature_schema_version:
            raise ValueError(
                f"Feature schema mismatch: artifact expects '{art_meta.feature_schema_version}', "
                f"dataset provides '{ds_rec.feature_schema_version}'."
            )

        # Verify dataset SHA-256 checksum & safe path before loading (F06b + authoritative format resolution)
        df, _ = DatasetIngestionEngine.read_and_parse_dataset(
            ds_rec,
            authorized_farm_id=farm_id,
        )

        # Verify artifact SHA-256 checksum and load safely AFTER all authorization checks pass
        artifact_bundle, art_rec = ModelArtifactManager.verify_and_load_artifact(
            db, model_id, model_version, farm_id=farm_id, allow_global=allow_global_artifact
        )

        if target_column not in df.columns:
            raise ValueError(f"Target column '{target_column}' missing in evaluation dataset.")
        df = df.dropna(subset=[target_column]).reset_index(drop=True)
        n_samples = int(len(df))

        t0 = time.perf_counter()
        limitations: List[str] = []
        if ds_rec.is_synthetic:
            limitations.append("Evaluated on synthetic dataset; cannot establish field validity.")
        if n_samples < min_samples:
            limitations.append(f"Sample count ({n_samples}) below minimum statistical gate ({min_samples}).")

        metrics: Dict[str, Any] = {"sample_count": n_samples}
        baseline_comp: Dict[str, Any] = {}
        safety_metrics: Dict[str, Any] = {}
        uncertainty_eval: Dict[str, Any] = {
            "calibration_status": ConformalEvaluator.UNCALIBRATED_STATUS,
            "calibration_sample_count": 0,
            "calibration_dataset_provenance": ds_rec.provenance_classification,
            "empirical_interval_coverage_pct": None,
            "prediction_interval_width": None,
        }

        domain = art_rec.domain
        if n_samples < min_samples:
            metrics["status"] = "INSUFFICIENT_SAMPLES"
        elif domain == "DISEASE_RISK":
            est = artifact_bundle["estimator"]
            feat_cols = artifact_bundle["feature_columns"]
            X = cls.prepare_inference_features(
                df,
                artifact_bundle,
                dataset_units=dict(ds_rec.measurement_units or {}),
            )
            y_true = df[target_column].astype(str).to_numpy()
            y_pred = est.predict(X)
            y_prob = est.predict_proba(X) if hasattr(est, "predict_proba") else None

            classes = sorted(list(set(y_true) | set(y_pred)))
            clf_rep = classification_report(y_true, y_pred, output_dict=True, zero_division=0)
            cm = confusion_matrix(y_true, y_pred, labels=classes).tolist()

            pr_auc = None
            roc_auc = None
            if y_prob is not None and len(set(y_true)) >= 2:
                try:
                    clf_classes = list(est.classes_)
                    if len(clf_classes) == 2:
                        y_bin = (y_true == clf_classes[1]).astype(int)
                        pr_auc = round(float(average_precision_score(y_bin, y_prob[:, 1])), 4)
                        roc_auc = round(float(roc_auc_score(y_bin, y_prob[:, 1])), 4)
                    else:
                        y_bin = label_binarize(y_true, classes=clf_classes)
                        pr_auc = round(float(average_precision_score(y_bin, y_prob, average="macro")), 4)
                        roc_auc = round(float(roc_auc_score(y_bin, y_prob, average="macro", multi_class="ovr")), 4)
                except Exception:
                    pass

            # Safety-critical pathogen false negative rate (WSSV / AHPND_EMS)
            critical_classes = [c for c in ["WSSV", "AHPND_EMS", "VIBRIOSIS"] if c in clf_rep]
            critical_recalls = [float(clf_rep[c]["recall"]) for c in critical_classes]
            min_crit_recall = round(min(critical_recalls), 4) if critical_recalls else None

            metrics.update({
                "status": "EVALUATED",
                "precision_macro": round(float(clf_rep.get("macro avg", {}).get("precision", 0.0)), 4),
                "recall_macro": round(float(clf_rep.get("macro avg", {}).get("recall", 0.0)), 4),
                "macro_f1": round(float(f1_score(y_true, y_pred, average="macro", zero_division=0)), 4),
                "weighted_f1": round(float(f1_score(y_true, y_pred, average="weighted", zero_division=0)), 4),
                "pr_auc": pr_auc,
                "roc_auc": roc_auc,
                "per_class": {
                    c: {
                        "precision": round(float(clf_rep[c]["precision"]), 4),
                        "recall": round(float(clf_rep[c]["recall"]), 4),
                        "f1": round(float(clf_rep[c]["f1-score"]), 4),
                        "support": int(clf_rep[c]["support"]),
                    }
                    for c in classes if c in clf_rep
                },
                "confusion_matrix": {"labels": classes, "matrix": cm},
            })
            safety_metrics = {
                "critical_pathogen_min_recall": min_crit_recall,
                "critical_classes_evaluated": critical_classes,
            }

        elif domain == "GROWTH_BIOMASS" and art_rec.artifact_format == "json_params":
            doc_col = next((c for c in ["doc", "culture_day"] if c in df.columns), None)
            if not doc_col:
                raise ValueError("Growth evaluation requires 'doc' or 'culture_day' column.")
            t = df[doc_col].astype(float).to_numpy()
            y_true = df[target_column].astype(float).to_numpy()
            w_inf = float(artifact_bundle["W_inf_g"])
            k_val = float(artifact_bundle["k_daily"])
            t0_val = float(artifact_bundle["t0_days"])
            term = np.clip(1.0 - np.exp(-k_val * (t - t0_val)), 1e-4, None)
            y_pred = w_inf * (term ** 3)
            cls._populate_regression_eval(
                metrics, baseline_comp, uncertainty_eval, y_true, y_pred, df,
                dataset_version_id=ds_rec.version_id,
                calibration_q_hat=calibration_q_hat,
                calibration_dataset_version_id=calibration_dataset_version_id,
            )

        else:
            est = artifact_bundle["estimator"]
            feat_cols = artifact_bundle["feature_columns"]
            X = cls.prepare_inference_features(
                df,
                artifact_bundle,
                dataset_units=dict(ds_rec.measurement_units or {}),
            )
            y_true = df[target_column].astype(float).to_numpy()
            y_pred = est.predict(X)
            if domain == "SMART_FEEDING":
                y_pred = np.clip(y_pred, 0.0, None)
            cls._populate_regression_eval(
                metrics, baseline_comp, uncertainty_eval, y_true, y_pred, df,
                dataset_version_id=ds_rec.version_id,
                calibration_q_hat=calibration_q_hat,
                calibration_dataset_version_id=calibration_dataset_version_id,
            )

            if domain == "WATER_QUALITY" and "do" in target_column.lower():
                # Hypoxia false-safe error: predicting DO >= 4.5 when actual DO < 3.5
                hypoxia_mask = y_true < 3.5
                false_safe_cnt = int(((y_pred >= 4.5) & hypoxia_mask).sum())
                safety_metrics = {
                    "hypoxia_cases": int(hypoxia_mask.sum()),
                    "hypoxia_false_safe_count": false_safe_cnt,
                    "hypoxia_false_safe_rate": round(false_safe_cnt / int(hypoxia_mask.sum()), 4) if hypoxia_mask.sum() > 0 else None,
                }

        latency_ms = round((time.perf_counter() - t0) * 1000.0, 3)
        metrics["inference_latency_ms"] = latency_ms

        rec = ModelEvaluationRecord(
            evaluation_id=f"EVAL-{uuid.uuid4().hex[:12].upper()}",
            model_id=model_id,
            model_version=model_version,
            domain=domain,
            farm_id=farm_id,
            dataset_version_id=dataset_version_id,
            feature_schema_version=ds_rec.feature_schema_version,
            sample_count=n_samples,
            provenance=ds_rec.provenance_classification,
            is_synthetic=ds_rec.is_synthetic,
            metrics=metrics,
            baseline_comparison=baseline_comp,
            uncertainty_evaluation=uncertainty_eval,
            safety_metrics=safety_metrics,
            known_limitations=limitations,
            calibration_status=uncertainty_eval.get("calibration_status", ConformalEvaluator.UNCALIBRATED_STATUS),
            evaluated_by=evaluated_by,
            evaluated_at=datetime.now(timezone.utc),
        )
        db.add(rec)
        db.commit()
        db.refresh(rec)
        return rec

    @classmethod
    def prepare_inference_features(
        cls,
        df: pd.DataFrame,
        artifact_bundle: Dict[str, Any],
        dataset_units: Optional[Dict[str, str]] = None,
    ) -> np.ndarray:
        """
        Shared, strict inference preprocessing contract across training evaluation,
        shadow inference, and direct artifact prediction (F03):
        - Verifies exact required feature names and order.
        - Validates unit compatibility if declared on both artifact & input.
        - Rejects legacy/unscaled bundles lacking saved `scaler_means`/`scaler_scales`
          rather than silently feeding raw values to a standardized estimator.
        - Rejects already-preprocessed payloads to prevent double scaling.
        """
        if not isinstance(artifact_bundle, dict) or "feature_columns" not in artifact_bundle:
            raise ArtifactIntegrityError("Malformed artifact bundle: missing 'feature_columns'.")
        if getattr(df, "attrs", {}).get("_aquaintel_preprocessed", False):
            raise ValueError("Double preprocessing prevented: input features are already preprocessed.")

        feat_cols = list(artifact_bundle["feature_columns"])
        missing = [c for c in feat_cols if c not in df.columns]
        if missing:
            raise ValueError(f"Missing required input feature columns for artifact: {missing}")

        expected_units = artifact_bundle.get("measurement_units") or {}
        if dataset_units and expected_units:
            for col, exp_u in expected_units.items():
                got_u = dataset_units.get(col)
                if got_u and str(got_u).strip().lower() != str(exp_u).strip().lower():
                    raise ValueError(
                        f"Measurement unit mismatch for feature '{col}': artifact expects '{exp_u}', input provides '{got_u}'."
                    )

        prep = artifact_bundle.get("preprocessing")
        if not isinstance(prep, dict) or not prep.get("scaler_means") or not prep.get("scaler_scales"):
            raise ArtifactIntegrityError(
                "Legacy or incomplete model artifact: missing saved training preprocessing parameters "
                "(scaler_means/scaler_scales). Cannot evaluate or infer safely without retraining."
            )

        return cls._apply_saved_preprocessing(df, feat_cols, prep)

    @staticmethod
    def _apply_saved_preprocessing(df: pd.DataFrame, feat_cols: List[str], prep: Dict[str, Any]) -> np.ndarray:
        work = df[feat_cols].copy().astype(float)
        medians = prep.get("imputer_medians", {})
        means = prep.get("scaler_means", {})
        scales = prep.get("scaler_scales", {})
        for col in feat_cols:
            if col in medians:
                work[col] = work[col].fillna(float(medians[col]))
            else:
                work[col] = work[col].fillna(0.0)
            if col in means and col in scales:
                sc = float(scales[col])
                if sc > 1e-12:
                    work[col] = (work[col] - float(means[col])) / sc
                else:
                    work[col] = work[col] - float(means[col])
        return work.to_numpy()

    @staticmethod
    def _populate_regression_eval(
        metrics: Dict[str, Any],
        baseline_comp: Dict[str, Any],
        uncertainty_eval: Dict[str, Any],
        y_true: np.ndarray,
        y_pred: np.ndarray,
        df: pd.DataFrame,
        dataset_version_id: Optional[str] = None,
        calibration_q_hat: Optional[float] = None,
        calibration_dataset_version_id: Optional[str] = None,
    ) -> None:
        mae = float(mean_absolute_error(y_true, y_pred))
        rmse = float(math.sqrt(mean_squared_error(y_true, y_pred)))
        bias = float(np.mean(y_pred - y_true))
        r2 = float(r2_score(y_true, y_pred)) if len(y_true) >= 2 and np.var(y_true) > 1e-12 else None

        metrics.update({
            "status": "EVALUATED",
            "mae": round(mae, 4),
            "rmse": round(rmse, 4),
            "mean_bias": round(bias, 4),
            "r2": round(r2, 4) if r2 is not None else None,
        })

        # Persistence comparison if t0 column available
        t0_col = next((c for c in ["init_do", "current_do", "do", "do_mg_l", "target_t0"] if c in df.columns), None)
        if t0_col:
            y_pers = df[t0_col].astype(float).to_numpy()
            p_mae = float(mean_absolute_error(y_true, y_pers))
            skill = float(1.0 - (mae / p_mae)) if p_mae > 1e-8 else None
            baseline_comp["persistence_mae"] = round(p_mae, 4)
            baseline_comp["skill_score"] = round(skill, 4) if skill is not None else None

        # Strict provenance separation (F07f):
        # Record descriptive in-sample evaluation residuals separately from calibrated prediction intervals.
        residuals = np.abs(y_true - y_pred)
        if len(residuals) > 0:
            uncertainty_eval["in_sample_residual_summary"] = {
                "source_dataset_version_id": dataset_version_id or "EVALUATION_COHORT",
                "sample_count": int(len(residuals)),
                "median_abs_residual": round(float(np.median(residuals)), 4),
                "q90_abs_residual": round(float(np.percentile(residuals, 90)), 4),
                "warning": "Descriptive evaluation residuals only; NOT independently calibrated confidence intervals.",
            }

        # Only claim independent empirical coverage if an external held-out calibration q_hat was supplied
        if calibration_q_hat is not None and len(residuals) >= 5 and calibration_dataset_version_id != dataset_version_id:
            hits = int((residuals <= float(calibration_q_hat)).sum())
            uncertainty_eval["calibration_status"] = "CALIBRATED_OUT_OF_SAMPLE"
            uncertainty_eval["calibration_sample_count"] = int(len(residuals))
            uncertainty_eval["calibration_dataset_provenance"] = f"INDEPENDENT_CAL_DATASET:{calibration_dataset_version_id}"
            uncertainty_eval["empirical_interval_coverage_pct"] = round((hits / len(residuals)) * 100.0, 2)
            uncertainty_eval["prediction_interval_width"] = round(2.0 * float(calibration_q_hat), 4)
        else:
            uncertainty_eval["calibration_status"] = ConformalEvaluator.UNCALIBRATED_STATUS
            uncertainty_eval["calibration_sample_count"] = 0
            uncertainty_eval["empirical_interval_coverage_pct"] = None
            uncertainty_eval["prediction_interval_width"] = None
