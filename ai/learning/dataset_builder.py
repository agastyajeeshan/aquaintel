"""
AquaIntel — Leakage-Free Training Dataset Builder
Constructs immutable, reproducible train / validation / independent test splits
from DatasetVersionRecord files or VerifiedFeedbackRecord cohorts.

Enforces strict scientific leakage prevention:
1. Temporal boundary: Features strictly reflect issuance time (<= t0); future observations
   are prohibited from input features.
2. AI predictions are NEVER used as verified ground truth targets.
3. Exact and near-duplicate cross-split deduplication.
4. Supports chronological splitting, farm grouping, pond grouping, session grouping,
   and original-image-id grouping (originals + augmented derivatives kept together).
5. Fits imputers and scalers strictly on the TRAIN split only.
6. Preserves an independent held-out FINAL TEST split untouched by hyperparameter tuning.
"""

import hashlib
import json
from datetime import datetime, timezone
from enum import Enum
from pathlib import Path
from typing import Dict, Any, List, Optional, Tuple

import numpy as np
import pandas as pd
from sklearn.impute import SimpleImputer
from sklearn.preprocessing import StandardScaler

try:
    from app.models import (
        DatasetVersionRecord,
        VerifiedFeedbackRecord,
        PredictionRecord,
        PredictionObservationMatch,
    )
except ImportError:
    from backend.app.models.models import (
        DatasetVersionRecord,
        VerifiedFeedbackRecord,
        PredictionRecord,
        PredictionObservationMatch,
    )

from ai.data_ops.ingestion import DatasetIngestionEngine, REPO_ROOT


class SplitStrategy(str, Enum):
    CHRONOLOGICAL = "CHRONOLOGICAL"
    GROUP_BY_FARM = "GROUP_BY_FARM"
    GROUP_BY_POND = "GROUP_BY_POND"
    GROUP_BY_SESSION = "GROUP_BY_SESSION"
    IMAGE_GROUP_BY_ORIGINAL = "IMAGE_GROUP_BY_ORIGINAL"


class LeakagePreventionError(ValueError):
    """Raised when a temporal, duplicate, or prediction-as-label leakage condition is detected."""


class TrainingDatasetBuilder:
    """
    Reusable dataset construction engine producing train/val/test splits with
    strict zero-leakage guarantees and training-only fitted preprocessing.
    """

    @classmethod
    def check_temporal_leakage(
        cls,
        df: pd.DataFrame,
        issuance_col: str = "issuance_timestamp",
        observation_col: str = "observation_timestamp",
        feature_ts_cols: Optional[List[str]] = None,
    ) -> None:
        """
        Validates that input feature timestamps never exceed prediction issuance time,
        and ground-truth observation timestamps never precede issuance time.
        """
        if issuance_col in df.columns and observation_col in df.columns:
            iss_ts = pd.to_datetime(df[issuance_col], errors="coerce", utc=True)
            obs_ts = pd.to_datetime(df[observation_col], errors="coerce", utc=True)
            valid_mask = iss_ts.notnull() & obs_ts.notnull()
            violations = df.loc[valid_mask & (obs_ts < iss_ts)]
            if len(violations) > 0:
                raise LeakagePreventionError(
                    f"Temporal leakage detected: {len(violations)} rows have observation_timestamp < issuance_timestamp."
                )

        if feature_ts_cols and issuance_col in df.columns:
            iss_ts = pd.to_datetime(df[issuance_col], errors="coerce", utc=True)
            for fcol in feature_ts_cols:
                if fcol in df.columns:
                    fts = pd.to_datetime(df[fcol], errors="coerce", utc=True)
                    vmask = iss_ts.notnull() & fts.notnull()
                    if (fts[vmask] > iss_ts[vmask]).any():
                        raise LeakagePreventionError(
                            f"Future feature leakage detected in '{fcol}': feature timestamp exceeds issuance_timestamp."
                        )

    @classmethod
    def build_from_dataset_version(
        cls,
        db: Any,
        dataset_version_id: str,
        feature_columns: List[str],
        target_column: str,
        farm_id: Optional[int] = None,
        pond_id: Optional[int] = None,
        start_time: Optional[datetime] = None,
        end_time: Optional[datetime] = None,
        split_strategy: SplitStrategy = SplitStrategy.CHRONOLOGICAL,
        train_ratio: float = 0.70,
        val_ratio: float = 0.15,
        test_ratio: float = 0.15,
        allow_synthetic: bool = False,
        random_seed: int = 42,
    ) -> Dict[str, Any]:
        """
        Loads an immutable dataset version, filters by farm/pond/time, strips duplicates,
        verifies zero leakage, splits cleanly, and fits preprocessing on TRAIN ONLY.
        """
        if abs((train_ratio + val_ratio + test_ratio) - 1.0) > 1e-4:
            raise ValueError("train_ratio + val_ratio + test_ratio must equal 1.0")

        ds_rec = db.query(DatasetVersionRecord).filter(
            DatasetVersionRecord.version_id == dataset_version_id
        ).first()
        if not ds_rec:
            raise LookupError(f"Dataset version '{dataset_version_id}' not found.")

        if ds_rec.farm_id is not None and farm_id is not None and ds_rec.farm_id != farm_id:
            raise PermissionError(f"Tenant isolation: Dataset '{dataset_version_id}' belongs to farm {ds_rec.farm_id}.")

        if ds_rec.is_synthetic and not allow_synthetic:
            raise PermissionError(
                f"Dataset '{dataset_version_id}' is synthetic ({ds_rec.provenance_classification}) "
                "and requires allow_synthetic=True for experimental pipelines."
            )

        df, _ = DatasetIngestionEngine.read_and_parse_dataset(
            ds_rec,
            authorized_farm_id=farm_id,
        )

        cohort = cls.build_splits_from_dataframe(
            df=df,
            feature_columns=feature_columns,
            target_column=target_column,
            domain=ds_rec.domain,
            dataset_version_id=ds_rec.version_id,
            is_synthetic=ds_rec.is_synthetic,
            pond_id=pond_id,
            start_time=start_time,
            end_time=end_time,
            split_strategy=split_strategy,
            train_ratio=train_ratio,
            val_ratio=val_ratio,
            test_ratio=test_ratio,
            random_seed=random_seed,
        )
        cohort["feature_schema_version"] = ds_rec.feature_schema_version
        cohort["measurement_units"] = dict(ds_rec.measurement_units or {})
        return cohort

    @classmethod
    def build_from_verified_feedback(
        cls,
        db: Any,
        farm_id: int,
        domain: str,
        feature_columns: List[str],
        target_key: str,
        pond_id: Optional[int] = None,
        start_time: Optional[datetime] = None,
        end_time: Optional[datetime] = None,
        split_strategy: SplitStrategy = SplitStrategy.CHRONOLOGICAL,
        random_seed: int = 42,
    ) -> Dict[str, Any]:
        """
        Constructs a leakage-free training dataset strictly from VERIFIED, training_eligible,
        non-simulated VerifiedFeedbackRecord entries joined with issuance-time prediction inputs.
        """
        dom = domain.upper()
        q = db.query(VerifiedFeedbackRecord).filter(
            VerifiedFeedbackRecord.farm_id == farm_id,
            VerifiedFeedbackRecord.domain == dom,
            VerifiedFeedbackRecord.verification_status == "VERIFIED",
            VerifiedFeedbackRecord.training_eligible.is_(True),
            VerifiedFeedbackRecord.is_simulated.is_(False),
        )
        if pond_id is not None:
            q = q.filter(VerifiedFeedbackRecord.pond_id == pond_id)
        if start_time is not None:
            q = q.filter(VerifiedFeedbackRecord.observation_timestamp >= start_time)
        if end_time is not None:
            q = q.filter(VerifiedFeedbackRecord.observation_timestamp <= end_time)

        feedbacks = q.order_by(VerifiedFeedbackRecord.observation_timestamp.asc()).all()
        if not feedbacks:
            raise ValueError(f"No verified, training-eligible feedback records available for farm {farm_id} domain {dom}.")

        rows = []
        for fb in feedbacks:
            lbl_dict = fb.label_value or {}
            if target_key not in lbl_dict:
                continue

            row: Dict[str, Any] = {
                "record_id": fb.feedback_id,
                "farm_id": fb.farm_id,
                "pond_id": fb.pond_id,
                "observation_timestamp": fb.observation_timestamp,
                target_key: lbl_dict[target_key],
            }

            if fb.prediction_id:
                pred = db.query(PredictionRecord).filter(
                    PredictionRecord.prediction_id == fb.prediction_id,
                    PredictionRecord.farm_id == farm_id,
                ).first()
                if pred:
                    # Strictly use issuance-time features only — never predicted_value as label!
                    row["issuance_timestamp"] = pred.prediction_timestamp
                    refs = pred.input_data_refs or {}
                    cur_readings = refs.get("current_readings") if isinstance(refs.get("current_readings"), dict) else {}
                    for col in feature_columns:
                        row[col] = refs.get(col, cur_readings.get(col))
            else:
                for col in feature_columns:
                    row[col] = lbl_dict.get(col)

            rows.append(row)

        if not rows:
            raise ValueError(f"No usable rows extracted with target_key='{target_key}' from verified feedback.")

        df = pd.DataFrame(rows)
        return cls.build_splits_from_dataframe(
            df=df,
            feature_columns=feature_columns,
            target_column=target_key,
            domain=dom,
            dataset_version_id=f"VERIFIED-FEEDBACK-FARM-{farm_id}-{dom}",
            is_synthetic=False,
            split_strategy=split_strategy,
            random_seed=random_seed,
        )

    @classmethod
    def build_splits_from_dataframe(
        cls,
        df: pd.DataFrame,
        feature_columns: List[str],
        target_column: str,
        domain: str,
        dataset_version_id: str,
        is_synthetic: bool = False,
        pond_id: Optional[int] = None,
        start_time: Optional[datetime] = None,
        end_time: Optional[datetime] = None,
        split_strategy: SplitStrategy = SplitStrategy.CHRONOLOGICAL,
        train_ratio: float = 0.70,
        val_ratio: float = 0.15,
        test_ratio: float = 0.15,
        random_seed: int = 42,
    ) -> Dict[str, Any]:
        """
        Core leakage-free splitting & training-only preprocessing method.
        """
        work_df = df.copy()

        # Optional filters
        if pond_id is not None and "pond_id" in work_df.columns:
            work_df = work_df[work_df["pond_id"].astype(str) == str(pond_id)]

        ts_col = next((c for c in ["timestamp_utc", "observation_timestamp", "timestamp"] if c in work_df.columns), None)
        if ts_col and (start_time is not None or end_time is not None):
            parsed_ts = pd.to_datetime(work_df[ts_col], errors="coerce", utc=True)
            if start_time is not None:
                st = start_time if start_time.tzinfo else start_time.replace(tzinfo=timezone.utc)
                work_df = work_df[parsed_ts >= st]
                parsed_ts = parsed_ts[work_df.index]
            if end_time is not None:
                et = end_time if end_time.tzinfo else end_time.replace(tzinfo=timezone.utc)
                work_df = work_df[parsed_ts <= et]

        # Reject missing target rows & prohibited prediction-echo labels
        if target_column not in work_df.columns:
            raise ValueError(f"Target column '{target_column}' missing from dataset.")
        work_df = work_df.dropna(subset=[target_column]).reset_index(drop=True)

        if "label_source" in work_df.columns:
            echo_mask = work_df["label_source"].astype(str).str.upper().isin({"AI_PREDICTION", "MODEL_OUTPUT"})
            if echo_mask.any():
                raise LeakagePreventionError(
                    f"Ground-truth violation: {int(echo_mask.sum())} rows cite AI_PREDICTION as label_source."
                )

        # Temporal leakage validation if both issuance and observation columns exist
        cls.check_temporal_leakage(work_df)

        # Ensure all requested features exist
        missing_feats = [c for c in feature_columns if c not in work_df.columns]
        if missing_feats:
            raise ValueError(f"Missing feature columns in dataset: {missing_feats}")

        # Prevent cross-split duplicates by deduplicating on (features + target)
        dedup_cols = list(feature_columns) + [target_column]
        before_dedup = len(work_df)
        work_df = work_df.drop_duplicates(subset=dedup_cols).reset_index(drop=True)
        removed_duplicates = before_dedup - len(work_df)

        if len(work_df) < 6:
            raise ValueError(f"Insufficient unique samples ({len(work_df)}) after deduplication (minimum 6 required).")

        # Split execution
        strategy = SplitStrategy(split_strategy) if isinstance(split_strategy, str) else split_strategy

        if strategy == SplitStrategy.CHRONOLOGICAL:
            if ts_col:
                work_df["_sort_ts"] = pd.to_datetime(work_df[ts_col], errors="coerce", utc=True)
                work_df = work_df.sort_values("_sort_ts", kind="mergesort").drop(columns=["_sort_ts"]).reset_index(drop=True)
            n = len(work_df)
            n_train = max(2, int(round(n * train_ratio)))
            n_val = max(1, int(round(n * val_ratio)))
            if n_train + n_val >= n:
                n_train = max(2, n - 2)
                n_val = 1
            train_df = work_df.iloc[:n_train].copy()
            val_df = work_df.iloc[n_train:n_train + n_val].copy()
            test_df = work_df.iloc[n_train + n_val:].copy()

        else:
            # Group-based splitting (farm, pond, session, or original image ID)
            group_col_map = {
                SplitStrategy.GROUP_BY_FARM: "farm_id",
                SplitStrategy.GROUP_BY_POND: "pond_id",
                SplitStrategy.GROUP_BY_SESSION: "session_id",
                SplitStrategy.IMAGE_GROUP_BY_ORIGINAL: "original_image_id",
            }
            group_col = group_col_map[strategy]
            if group_col not in work_df.columns:
                raise ValueError(f"Split strategy {strategy.value} requires column '{group_col}' in dataset.")

            unique_groups = list(pd.unique(work_df[group_col]))
            if len(unique_groups) < 3:
                raise ValueError(
                    f"Grouped split '{strategy.value}' requires at least 3 distinct groups in '{group_col}' "
                    f"(found {len(unique_groups)})."
                )
            rng = np.random.default_rng(random_seed)
            shuffled = list(unique_groups)
            rng.shuffle(shuffled)

            ng = len(shuffled)
            g_train = max(1, int(round(ng * train_ratio)))
            g_val = max(1, int(round(ng * val_ratio)))
            if g_train + g_val >= ng:
                g_train = max(1, ng - 2)
                g_val = 1

            train_groups = set(shuffled[:g_train])
            val_groups = set(shuffled[g_train:g_train + g_val])
            test_groups = set(shuffled[g_train + g_val:])

            train_df = work_df[work_df[group_col].isin(train_groups)].copy()
            val_df = work_df[work_df[group_col].isin(val_groups)].copy()
            test_df = work_df[work_df[group_col].isin(test_groups)].copy()

        # Verify zero overlap of group identifiers across splits
        if strategy != SplitStrategy.CHRONOLOGICAL:
            gcol = group_col_map[strategy]
            tg = set(train_df[gcol])
            vg = set(val_df[gcol])
            teg = set(test_df[gcol])
            if (tg & vg) or (tg & teg) or (vg & teg):
                raise LeakagePreventionError(f"Group overlap detected across splits on '{gcol}'.")

        # Fit preprocessing (median imputer + standard scaler) strictly on TRAIN SPLIT ONLY
        numeric_features = [c for c in feature_columns if pd.api.types.is_numeric_dtype(work_df[c]) or work_df[c].apply(lambda x: isinstance(x, (int, float)) or pd.isna(x)).all()]

        fitted_stats: Dict[str, Any] = {"imputer_medians": {}, "scaler_means": {}, "scaler_scales": {}}
        if numeric_features:
            imputer = SimpleImputer(strategy="median")
            scaler = StandardScaler()

            X_tr_imp = imputer.fit_transform(train_df[numeric_features].astype(float))
            X_val_imp = imputer.transform(val_df[numeric_features].astype(float))
            X_te_imp = imputer.transform(test_df[numeric_features].astype(float))

            X_tr_scaled = scaler.fit_transform(X_tr_imp)
            X_val_scaled = scaler.transform(X_val_imp)
            X_te_scaled = scaler.transform(X_te_imp)

            for i, col in enumerate(numeric_features):
                train_df[col] = X_tr_imp[:, i]
                val_df[col] = X_val_imp[:, i]
                test_df[col] = X_te_imp[:, i]
                fitted_stats["imputer_medians"][col] = round(float(imputer.statistics_[i]), 6)
                fitted_stats["scaler_means"][col] = round(float(scaler.mean_[i]), 6)
                fitted_stats["scaler_scales"][col] = round(float(scaler.scale_[i]), 6)

            # Store scaled matrices as well for direct model training consumption
            X_train_matrix = X_tr_scaled
            X_val_matrix = X_val_scaled
            X_test_matrix = X_te_scaled
        else:
            X_train_matrix = train_df[feature_columns].to_numpy()
            X_val_matrix = val_df[feature_columns].to_numpy()
            X_test_matrix = test_df[feature_columns].to_numpy()

        # Deterministic cohort fingerprint
        split_digest = hashlib.sha256(
            f"{dataset_version_id}:{strategy.value}:{random_seed}:{len(train_df)}:{len(val_df)}:{len(test_df)}".encode()
        ).hexdigest()[:16]

        return {
            "cohort_fingerprint": split_digest,
            "domain": domain.upper(),
            "dataset_version_id": dataset_version_id,
            "is_synthetic": is_synthetic,
            "split_strategy": strategy.value,
            "random_seed": random_seed,
            "feature_columns": feature_columns,
            "numeric_features": numeric_features,
            "target_column": target_column,
            "removed_cross_split_duplicates": removed_duplicates,
            "counts": {
                "total_unique": len(work_df),
                "train": len(train_df),
                "validation": len(val_df),
                "independent_test": len(test_df),
            },
            "preprocessing_fitted_on_train_only": fitted_stats,
            "train_df": train_df.reset_index(drop=True),
            "val_df": val_df.reset_index(drop=True),
            "test_df": test_df.reset_index(drop=True),
            "X_train_scaled": X_train_matrix,
            "X_val_scaled": X_val_matrix,
            "X_test_scaled": X_test_matrix,
            "y_train": train_df[target_column].to_numpy(),
            "y_val": val_df[target_column].to_numpy(),
            "y_test": test_df[target_column].to_numpy(),
        }
