"""
AquaIntel — Domain-Specific Model Trainers for Litopenaeus vannamei
Implements trainers across all 4 operational domains using leakage-free splits:
1. WaterQualityTrainer (multi-horizon regression + persistence skill comparison; physics preserved)
2. DiseaseRiskTrainer (class-balanced classification + PR-AUC + synthetic quarantine)
3. FeedingOptimizationTrainer (advisory schedule regression; distinguishes dispensed vs consumed; no actuator RL)
4. GrowthBiomassTrainer (Von Bertalanffy growth calibration + biomass error; field-evidence gating)
"""

import math
from typing import Callable, Dict, Any, List, Optional, Tuple

import numpy as np
import pandas as pd
from scipy.optimize import least_squares
from sklearn.ensemble import RandomForestClassifier, GradientBoostingRegressor
from sklearn.linear_model import LogisticRegression, Ridge
from sklearn.metrics import (
    accuracy_score,
    average_precision_score,
    classification_report,
    confusion_matrix,
    f1_score,
    mean_absolute_error,
    mean_squared_error,
    r2_score,
)
from sklearn.pipeline import Pipeline
from sklearn.preprocessing import StandardScaler, label_binarize

from ai.domains.growth import GrowthBiomassAnalyticsService
from .hpo import HyperparameterOptimizer


class DomainTrainerFactory:
    """Dispatches domain-specific training & bounded HPO routines."""

    @staticmethod
    def _regression_metrics(
        y_true: np.ndarray,
        y_pred: np.ndarray,
        y_persistence: Optional[np.ndarray] = None,
    ) -> Dict[str, Any]:
        mae = float(mean_absolute_error(y_true, y_pred))
        rmse = float(math.sqrt(mean_squared_error(y_true, y_pred)))
        bias = float(np.mean(y_pred - y_true))
        r2 = float(r2_score(y_true, y_pred)) if len(y_true) >= 2 and np.var(y_true) > 1e-12 else None

        pers_mae = None
        skill = None
        if y_persistence is not None and len(y_persistence) == len(y_true):
            pers_mae = float(mean_absolute_error(y_true, y_persistence))
            if pers_mae > 1e-8:
                skill = float(1.0 - (mae / pers_mae))

        return {
            "sample_count": int(len(y_true)),
            "mae": round(mae, 4),
            "rmse": round(rmse, 4),
            "mean_bias": round(bias, 4),
            "r2": round(r2, 4) if r2 is not None else None,
            "persistence_mae": round(pers_mae, 4) if pers_mae is not None else None,
            "skill_score": round(skill, 4) if skill is not None else None,
        }

    @classmethod
    def train_water_quality(
        cls,
        cohort: Dict[str, Any],
        hpo_config: Dict[str, Any],
        db: Optional[Any],
        job_id: str,
        random_seed: int = 42,
        cancel_check_fn: Optional[Callable[[], None]] = None,
    ) -> Dict[str, Any]:
        """
        Trains Ridge or GradientBoosting water quality forecaster preserving physics baselines.
        Evaluates horizons independently if 'horizon_hours' column exists and compares vs persistence.
        """
        X_tr, y_tr = cohort["X_train_scaled"], cohort["y_train"].astype(float)
        X_val, y_val = cohort["X_val_scaled"], cohort["y_val"].astype(float)
        X_te, y_te = cohort["X_test_scaled"], cohort["y_test"].astype(float)
        test_df = cohort["test_df"]
        train_df = cohort["train_df"]

        # Persistence feature lookup (value at t0 if present in features)
        t0_col = next((c for c in ["init_do", "current_do", "do", "do_mg_l", "init_temp", "temperature", "temperature_c", "target_t0"] if c in test_df.columns), None)
        y_pers_test = test_df[t0_col].astype(float).to_numpy() if t0_col else np.full_like(y_te, float(np.mean(y_tr)))

        param_space = hpo_config.get("param_space") or {
            "alpha": [0.1, 1.0, 5.0, 10.0],
            "model_family": ["ridge", "gbr"],
        }

        def _objective(params: Dict[str, Any]) -> Tuple[float, Dict[str, Any]]:
            fam = params.get("model_family", "ridge")
            if fam == "gbr":
                est = GradientBoostingRegressor(
                    n_estimators=int(params.get("n_estimators", 50)),
                    max_depth=int(params.get("max_depth", 3)),
                    learning_rate=float(params.get("learning_rate", 0.08)),
                    random_state=random_seed,
                )
            else:
                est = Ridge(alpha=float(params.get("alpha", 1.0)))
            est.fit(X_tr, y_tr)
            preds_val = est.predict(X_val)
            val_mae = float(mean_absolute_error(y_val, preds_val))
            val_rmse = float(math.sqrt(mean_squared_error(y_val, preds_val)))
            return val_mae, {"val_rmse": round(val_rmse, 4)}

        best_params, best_val_mae, trials = HyperparameterOptimizer.run_search(
            db=db,
            job_id=job_id,
            param_space=param_space,
            objective_fn=_objective,
            search_method=hpo_config.get("method", "grid"),
            higher_is_better=False,
            metric_name="val_mae",
            max_trials=hpo_config.get("max_trials", 6),
            max_runtime_seconds=hpo_config.get("max_runtime_seconds", 30.0),
            random_seed=random_seed,
            cancel_check_fn=cancel_check_fn,
        )
        if cancel_check_fn:
            cancel_check_fn()

        # Fit final model on TRAIN split with winning HPO config (no test leakage)
        if best_params.get("model_family") == "gbr":
            model = GradientBoostingRegressor(
                n_estimators=int(best_params.get("n_estimators", 50)),
                max_depth=int(best_params.get("max_depth", 3)),
                learning_rate=float(best_params.get("learning_rate", 0.08)),
                random_state=random_seed,
            )
        else:
            model = Ridge(alpha=float(best_params.get("alpha", 1.0)))
        model.fit(X_tr, y_tr)

        y_pred_test = model.predict(X_te)
        overall_metrics = cls._regression_metrics(y_te, y_pred_test, y_pers_test)

        # Evaluate horizons independently if horizon column exists
        horizon_breakdown: Dict[str, Any] = {}
        h_col = next((c for c in ["forecast_horizon_hours", "horizon_hours"] if c in test_df.columns), None)
        if h_col:
            for h_val in sorted(test_df[h_col].dropna().unique()):
                mask = (test_df[h_col] == h_val).to_numpy()
                if mask.sum() >= 1:
                    horizon_breakdown[f"{int(h_val)}h"] = cls._regression_metrics(
                        y_te[mask],
                        y_pred_test[mask],
                        y_pers_test[mask] if y_pers_test is not None else None,
                    )

        # Store training conformal calibration residuals on validation set (never test!)
        val_res = np.abs(y_val - model.predict(X_val))
        q90_val = float(np.percentile(val_res, 90)) if len(val_res) > 0 else None

        artifact_bundle = {
            "artifact_format_version": "2.0.0",
            "estimator": model,
            "feature_columns": list(cohort["feature_columns"]),
            "numeric_features": list(cohort.get("numeric_features", cohort["feature_columns"])),
            "target_column": cohort["target_column"],
            "feature_schema_version": cohort.get("feature_schema_version", "1.0.0"),
            "measurement_units": dict(cohort.get("measurement_units") or {}),
            "training_dataset_version": cohort.get("dataset_version_id"),
            "requires_preprocessing": True,
            "fitted_on_split": "TRAIN_ONLY",
            "preprocessing": cohort["preprocessing_fitted_on_train_only"],
            "physics_notes": "Preserves Benson-Krause DO saturation & Emerson NH3 chemistry calculations unmodified.",
        }

        return {
            "artifact_obj": artifact_bundle,
            "artifact_format": "joblib_sklearn_verified",
            "algorithm": f"WaterQualityHybrid({best_params.get('model_family', 'ridge')})",
            "best_hyperparameters": best_params,
            "validation_score": round(best_val_mae, 4),
            "trials": trials,
            "evaluation_metrics": {
                **overall_metrics,
                "horizon_breakdown": horizon_breakdown,
                "validation_q90_residual": round(q90_val, 4) if q90_val is not None else None,
            },
            "calibration_status": "UNCALIBRATED_EXPERIMENTAL_ESTIMATE",
            "known_limitations": [
                "Physics-informed Benson-Krause and Emerson chemistry formulas remain authoritative.",
                "Uncertainty bounds remain UNCALIBRATED_EXPERIMENTAL_ESTIMATE pending multi-site field deployment.",
            ],
        }

    @classmethod
    def train_disease_risk(
        cls,
        cohort: Dict[str, Any],
        hpo_config: Dict[str, Any],
        db: Optional[Any],
        job_id: str,
        random_seed: int = 42,
        cancel_check_fn: Optional[Callable[[], None]] = None,
    ) -> Dict[str, Any]:
        """
        Trains balanced pathogen vulnerability classifier with class-imbalance handling on train split.
        Enforces strict quarantine when data is synthetic or sample count is insufficient for clinical claims.
        """
        X_tr, y_tr = cohort["X_train_scaled"], cohort["y_train"].astype(str)
        X_val, y_val = cohort["X_val_scaled"], cohort["y_val"].astype(str)
        X_te, y_te = cohort["X_test_scaled"], cohort["y_test"].astype(str)

        classes = sorted(list(set(y_tr) | set(y_val) | set(y_te)))
        is_synthetic = bool(cohort.get("is_synthetic", False))

        # Baseline logistic regression
        baseline_lr = LogisticRegression(max_iter=500, class_weight="balanced", random_state=random_seed)
        baseline_lr.fit(X_tr, y_tr)
        baseline_macro_f1 = float(f1_score(y_te, baseline_lr.predict(X_te), average="macro", zero_division=0))

        param_space = hpo_config.get("param_space") or {
            "n_estimators": [50, 100],
            "max_depth": [5, 8],
        }

        def _objective(params: Dict[str, Any]) -> Tuple[float, Dict[str, Any]]:
            clf = RandomForestClassifier(
                n_estimators=int(params.get("n_estimators", 100)),
                max_depth=int(params.get("max_depth", 8)),
                class_weight="balanced_subsample",
                random_state=random_seed,
            )
            clf.fit(X_tr, y_tr)
            preds_v = clf.predict(X_val)
            mf1 = float(f1_score(y_val, preds_v, average="macro", zero_division=0))
            acc_v = float(accuracy_score(y_val, preds_v))
            return mf1, {"val_accuracy": round(acc_v, 4)}

        best_params, best_val_f1, trials = HyperparameterOptimizer.run_search(
            db=db,
            job_id=job_id,
            param_space=param_space,
            objective_fn=_objective,
            search_method=hpo_config.get("method", "grid"),
            higher_is_better=True,
            metric_name="val_macro_f1",
            max_trials=hpo_config.get("max_trials", 6),
            max_runtime_seconds=hpo_config.get("max_runtime_seconds", 30.0),
            random_seed=random_seed,
            cancel_check_fn=cancel_check_fn,
        )
        if cancel_check_fn:
            cancel_check_fn()

        primary_clf = RandomForestClassifier(
            n_estimators=int(best_params.get("n_estimators", 100)),
            max_depth=int(best_params.get("max_depth", 8)),
            class_weight="balanced_subsample",
            random_state=random_seed,
        )
        primary_clf.fit(X_tr, y_tr)
        y_pred = primary_clf.predict(X_te)
        y_prob = primary_clf.predict_proba(X_te)

        macro_f1 = float(f1_score(y_te, y_pred, average="macro", zero_division=0))
        weighted_f1 = float(f1_score(y_te, y_pred, average="weighted", zero_division=0))
        clf_rep = classification_report(y_te, y_pred, output_dict=True, zero_division=0)
        cm = confusion_matrix(y_te, y_pred, labels=classes).tolist()

        # Compute PR-AUC safely only when >= 2 classes present in y_te
        pr_auc: Optional[float] = None
        if len(set(y_te)) >= 2:
            try:
                clf_classes = list(primary_clf.classes_)
                if len(clf_classes) == 2:
                    pos_cls = clf_classes[1]
                    y_bin = (y_te == pos_cls).astype(int)
                    pr_auc = round(float(average_precision_score(y_bin, y_prob[:, 1])), 4)
                else:
                    y_bin = label_binarize(y_te, classes=clf_classes)
                    pr_auc = round(float(average_precision_score(y_bin, y_prob, average="macro")), 4)
            except Exception:
                pr_auc = None

        per_class_metrics = {
            c: {
                "precision": round(float(clf_rep[c]["precision"]), 4),
                "recall": round(float(clf_rep[c]["recall"]), 4),
                "f1": round(float(clf_rep[c]["f1-score"]), 4),
                "support": int(clf_rep[c]["support"]),
            }
            for c in classes
            if c in clf_rep
        }

        precision_macro = round(float(clf_rep.get("macro avg", {}).get("precision", 0.0)), 4)
        recall_macro = round(float(clf_rep.get("macro avg", {}).get("recall", 0.0)), 4)

        artifact_bundle = {
            "artifact_format_version": "2.0.0",
            "estimator": primary_clf,
            "feature_columns": list(cohort["feature_columns"]),
            "numeric_features": list(cohort.get("numeric_features", cohort["feature_columns"])),
            "target_column": cohort.get("target_column", "disease_label"),
            "feature_schema_version": cohort.get("feature_schema_version", "1.0.0"),
            "measurement_units": dict(cohort.get("measurement_units") or {}),
            "training_dataset_version": cohort.get("dataset_version_id"),
            "classes": list(primary_clf.classes_),
            "requires_preprocessing": True,
            "fitted_on_split": "TRAIN_ONLY",
            "preprocessing": cohort["preprocessing_fitted_on_train_only"],
            "is_synthetic": is_synthetic,
        }

        limitations = [
            "Environmental stressors do not replace confirmatory RT-qPCR laboratory diagnostics.",
        ]
        if is_synthetic:
            limitations.append("QUARANTINED: Trained on synthetic data fixture; NOT clinical diagnostic evidence.")
        elif len(y_tr) < 100:
            limitations.append("INSUFFICIENT_EVIDENCE: Sample size below 100 verified PCR clinical observations.")

        return {
            "artifact_obj": artifact_bundle,
            "artifact_format": "joblib_sklearn_verified",
            "algorithm": "BalancedRandomForestClassifier",
            "best_hyperparameters": best_params,
            "validation_score": round(best_val_f1, 4),
            "trials": trials,
            "evaluation_metrics": {
                "sample_count": int(len(y_te)),
                "precision_macro": precision_macro,
                "recall_macro": recall_macro,
                "macro_f1": round(macro_f1, 4),
                "weighted_f1": round(weighted_f1, 4),
                "pr_auc": pr_auc,
                "baseline_logistic_regression_macro_f1": round(baseline_macro_f1, 4),
                "per_class_metrics": per_class_metrics,
                "confusion_matrix": {"labels": classes, "matrix": cm},
            },
            "calibration_status": "UNCALIBRATED_EXPERIMENTAL_ESTIMATE",
            "known_limitations": limitations,
        }

    @classmethod
    def train_feeding_optimization(
        cls,
        cohort: Dict[str, Any],
        hpo_config: Dict[str, Any],
        db: Optional[Any],
        job_id: str,
        random_seed: int = 42,
        cancel_check_fn: Optional[Callable[[], None]] = None,
    ) -> Dict[str, Any]:
        """
        Trains advisory daily feeding demand regressor strictly separated from physical feeder control.
        Never claims biological FCR validation without measured biological consumption evidence.
        """
        train_df = cohort["train_df"]
        if "provenance" in train_df.columns and (train_df["provenance"] == "DISPENSED_FEED_ADHERENCE").any():
            if cohort.get("target_column") in {"fcr", "biological_consumption_kg", "measured_consumption_kg"}:
                raise ValueError(
                    "Scientific safeguard: Cannot train biological FCR or consumption efficiency model "
                    "using dispensed feed logs as ground truth."
                )

        X_tr, y_tr = cohort["X_train_scaled"], cohort["y_train"].astype(float)
        X_val, y_val = cohort["X_val_scaled"], cohort["y_val"].astype(float)
        X_te, y_te = cohort["X_test_scaled"], cohort["y_test"].astype(float)
        y_pers = np.full_like(y_te, float(np.mean(y_tr)))

        param_space = hpo_config.get("param_space") or {"alpha": [0.5, 1.0, 5.0]}

        def _objective(params: Dict[str, Any]) -> Tuple[float, Dict[str, Any]]:
            reg = Ridge(alpha=float(params.get("alpha", 1.0)))
            reg.fit(X_tr, y_tr)
            val_preds = np.clip(reg.predict(X_val), 0.0, None)
            mae = float(mean_absolute_error(y_val, val_preds))
            return mae, {"mae": round(mae, 4)}

        best_params, best_val_mae, trials = HyperparameterOptimizer.run_search(
            db=db,
            job_id=job_id,
            param_space=param_space,
            objective_fn=_objective,
            search_method="grid",
            higher_is_better=False,
            metric_name="val_mae_kg",
            max_trials=hpo_config.get("max_trials", 5),
            random_seed=random_seed,
            cancel_check_fn=cancel_check_fn,
        )
        if cancel_check_fn:
            cancel_check_fn()

        reg = Ridge(alpha=float(best_params.get("alpha", 1.0)))
        reg.fit(X_tr, y_tr)
        y_pred = np.clip(reg.predict(X_te), 0.0, None)
        metrics = cls._regression_metrics(y_te, y_pred, y_pers)

        artifact_bundle = {
            "artifact_format_version": "2.0.0",
            "estimator": reg,
            "feature_columns": list(cohort["feature_columns"]),
            "numeric_features": list(cohort.get("numeric_features", cohort["feature_columns"])),
            "target_column": cohort["target_column"],
            "feature_schema_version": cohort.get("feature_schema_version", "1.0.0"),
            "measurement_units": dict(cohort.get("measurement_units") or {}),
            "training_dataset_version": cohort.get("dataset_version_id"),
            "requires_preprocessing": True,
            "fitted_on_split": "TRAIN_ONLY",
            "preprocessing": cohort["preprocessing_fitted_on_train_only"],
            "post_clip_min": 0.0,
            "safety_invariant": "3.2 mg/L advisory cessation; 4.5 mg/L authoritative actuator lockout preserved.",
        }

        return {
            "artifact_obj": artifact_bundle,
            "artifact_format": "joblib_sklearn_verified",
            "algorithm": "AdvisoryFeedingScheduleRidge",
            "best_hyperparameters": best_params,
            "validation_score": round(best_val_mae, 4),
            "trials": trials,
            "evaluation_metrics": metrics,
            "calibration_status": "UNCALIBRATED_EXPERIMENTAL_ESTIMATE",
            "known_limitations": [
                "Advisory ration estimation only; cannot directly command feeder actuators.",
                "Does not establish validated biological FCR without measured harvest & consumption weights.",
            ],
        }

    @classmethod
    def train_growth_biomass(
        cls,
        cohort: Dict[str, Any],
        hpo_config: Dict[str, Any],
        db: Optional[Any],
        job_id: str,
        random_seed: int = 42,
        cancel_check_fn: Optional[Callable[[], None]] = None,
    ) -> Dict[str, Any]:
        """
        Calibrates temperature-modulated Von Bertalanffy growth curve parameters (W_inf, k, t0)
        using bounded nonlinear least squares on training observations only.
        """
        train_df = cohort["train_df"]
        val_df = cohort["val_df"]
        test_df = cohort["test_df"]
        target_col = cohort["target_column"]

        doc_col = next((c for c in ["doc", "culture_day"] if c in train_df.columns), None)
        if not doc_col:
            raise ValueError("Growth calibration requires 'doc' or 'culture_day' column.")

        t_tr = train_df[doc_col].astype(float).to_numpy()
        y_tr = train_df[target_col].astype(float).to_numpy()
        t_val = val_df[doc_col].astype(float).to_numpy()
        y_val = val_df[target_col].astype(float).to_numpy()
        t_te = test_df[doc_col].astype(float).to_numpy()
        y_te = test_df[target_col].astype(float).to_numpy()

        def _vb_curve(t: np.ndarray, w_inf: float, k: float, t0: float) -> np.ndarray:
            term = np.clip(1.0 - np.exp(-k * (t - t0)), 1e-4, None)
            return w_inf * (term ** 3)

        # Baseline literature model prediction on test set
        y_base_te = np.array([GrowthBiomassAnalyticsService.estimate_theoretical_abw(int(d)) for d in t_te], dtype=float)

        param_space = hpo_config.get("param_space") or {"w_inf_init": [40.0, 45.0, 50.0]}

        def _objective(params: Dict[str, Any]) -> Tuple[float, Dict[str, Any]]:
            w0 = float(params.get("w_inf_init", 45.0))
            res = least_squares(
                lambda x: _vb_curve(t_tr, x[0], x[1], x[2]) - y_tr,
                x0=np.array([w0, 0.021, -1.0]),
                bounds=([25.0, 0.005, -15.0], [70.0, 0.08, 10.0]),
                max_nfev=200,
            )
            preds_val = _vb_curve(t_val, *res.x)
            val_mae = float(mean_absolute_error(y_val, preds_val))
            return val_mae, {"w_inf": round(float(res.x[0]), 3), "k": round(float(res.x[1]), 5)}

        best_params, best_val_mae, trials = HyperparameterOptimizer.run_search(
            db=db,
            job_id=job_id,
            param_space=param_space,
            objective_fn=_objective,
            search_method="grid",
            higher_is_better=False,
            metric_name="val_abw_mae_g",
            max_trials=hpo_config.get("max_trials", 3),
            random_seed=random_seed,
            cancel_check_fn=cancel_check_fn,
        )
        if cancel_check_fn:
            cancel_check_fn()

        opt = least_squares(
            lambda x: _vb_curve(t_tr, x[0], x[1], x[2]) - y_tr,
            x0=np.array([float(best_params.get("w_inf_init", 45.0)), 0.021, -1.0]),
            bounds=([25.0, 0.005, -15.0], [70.0, 0.08, 10.0]),
            max_nfev=300,
        )
        w_inf_hat, k_hat, t0_hat = [float(x) for x in opt.x]
        y_pred_te = _vb_curve(t_te, w_inf_hat, k_hat, t0_hat)

        metrics = cls._regression_metrics(y_te, y_pred_te, y_base_te)

        # Stage breakdown
        stage_perf = {}
        for label, lo, hi in [("early_doc_1_30", 0, 30), ("mid_doc_31_70", 31, 70), ("late_doc_gt_70", 71, 999)]:
            mask = (t_te >= lo) & (t_te <= hi)
            if mask.sum() >= 1:
                stage_perf[label] = cls._regression_metrics(y_te[mask], y_pred_te[mask])

        artifact_params = {
            "artifact_format_version": "2.0.0",
            "model_type": "VonBertalanffyGrowthCalibrated",
            "W_inf_g": round(w_inf_hat, 4),
            "k_daily": round(k_hat, 6),
            "t0_days": round(t0_hat, 4),
            "target_species": "Litopenaeus vannamei",
            "feature_columns": list(cohort["feature_columns"]),
            "feature_schema_version": cohort.get("feature_schema_version", "1.0.0"),
            "measurement_units": dict(cohort.get("measurement_units") or {}),
            "requires_preprocessing": False,
        }

        return {
            "artifact_obj": artifact_params,
            "artifact_format": "json_params",
            "algorithm": "BoundedLeastSquaresVonBertalanffy",
            "best_hyperparameters": best_params,
            "validation_score": round(best_val_mae, 4),
            "trials": trials,
            "evaluation_metrics": {
                **metrics,
                "stage_performance": stage_perf,
            },
            "calibration_status": "UNCALIBRATED_EXPERIMENTAL_ESTIMATE",
            "known_limitations": [
                "Field-calibrated claims require verified physical cast-net sampling and harvest biomass records.",
            ],
        }
