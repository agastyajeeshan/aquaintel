"""
AquaIntel — Bounded Hyperparameter Optimization (HPO) Engine
Supports deterministic Grid Search and Randomized Search within strict trial and
runtime budgets, strictly evaluated on train/validation splits (NEVER final test set).
"""

import itertools
import time
import uuid
from datetime import datetime, timezone
from typing import Dict, Any, List, Optional, Callable, Tuple

import numpy as np

try:
    from app.models import TrainingTrialRecord
except ImportError:
    from backend.app.models.models import TrainingTrialRecord


class HyperparameterOptimizer:
    """
    Bounded Grid and Randomized HPO over validation data only.
    Zero GPU / external distributed cluster dependencies.
    """

    MAX_ALLOWED_TRIALS = 25
    MAX_ALLOWED_RUNTIME_SEC = 120.0

    @classmethod
    def _expand_grid(cls, param_space: Dict[str, List[Any]], max_trials: int) -> List[Dict[str, Any]]:
        keys = sorted(param_space.keys())
        values = [param_space[k] for k in keys]
        combos = [dict(zip(keys, prod)) for prod in itertools.product(*values)]
        return combos[:max_trials]

    @classmethod
    def _sample_random(
        cls,
        param_space: Dict[str, List[Any]],
        max_trials: int,
        random_seed: int,
    ) -> List[Dict[str, Any]]:
        all_combos = cls._expand_grid(param_space, max_trials=max(max_trials * 10, 200))
        if len(all_combos) <= max_trials:
            return all_combos
        rng = np.random.default_rng(random_seed)
        indices = rng.choice(len(all_combos), size=max_trials, replace=False)
        return [all_combos[int(i)] for i in indices]

    @classmethod
    def run_search(
        cls,
        db: Optional[Any],
        job_id: str,
        param_space: Dict[str, List[Any]],
        objective_fn: Callable[[Dict[str, Any]], Tuple[float, Dict[str, Any]]],
        search_method: str = "grid",
        higher_is_better: bool = True,
        metric_name: str = "macro_f1",
        max_trials: int = 6,
        max_runtime_seconds: float = 30.0,
        random_seed: int = 42,
        cancel_check_fn: Optional[Callable[[], None]] = None,
    ) -> Tuple[Dict[str, Any], float, List[Dict[str, Any]]]:
        """
        Executes bounded HPO search and persists TrainingTrialRecord rows if db is provided.
        Polls cancel_check_fn before loop, before each trial, and after each trial.
        Returns (best_params, best_val_score, trial_summaries).
        """
        if cancel_check_fn:
            cancel_check_fn()

        capped_trials = max(1, min(int(max_trials), cls.MAX_ALLOWED_TRIALS))
        capped_runtime = max(1.0, min(float(max_runtime_seconds), cls.MAX_ALLOWED_RUNTIME_SEC))

        method = search_method.lower().strip()
        if method == "random":
            candidates = cls._sample_random(param_space, capped_trials, random_seed)
        else:
            candidates = cls._expand_grid(param_space, capped_trials)

        if not candidates:
            candidates = [{}]

        start_wall = time.perf_counter()
        best_params = candidates[0]
        best_score: Optional[float] = None
        trial_summaries: List[Dict[str, Any]] = []

        for idx, params in enumerate(candidates, start=1):
            if cancel_check_fn:
                cancel_check_fn()
            if (time.perf_counter() - start_wall) >= capped_runtime and idx > 1:
                break

            t0 = time.perf_counter()
            status = "COMPLETED"
            sec_metrics: Dict[str, Any] = {}
            score_val: Optional[float] = None

            try:
                score_val, sec_metrics = objective_fn(params)
                is_better = (
                    best_score is None
                    or (higher_is_better and score_val > best_score)
                    or (not higher_is_better and score_val < best_score)
                )
                if is_better:
                    best_score = float(score_val)
                    best_params = dict(params)
            except Exception as e:
                status = "FAILED"
                sec_metrics = {"error": str(type(e).__name__)}

            dt = round(time.perf_counter() - t0, 4)
            trial_id = f"TRIAL-{job_id}-{idx:03d}"

            summary = {
                "trial_id": trial_id,
                "trial_number": idx,
                "hyperparameters": params,
                "validation_metric_name": metric_name,
                "validation_metric_value": round(float(score_val), 6) if score_val is not None else None,
                "secondary_metrics": sec_metrics,
                "status": status,
                "runtime_seconds": dt,
            }
            trial_summaries.append(summary)

            if db is not None:
                rec = TrainingTrialRecord(
                    trial_id=trial_id,
                    job_id=job_id,
                    trial_number=idx,
                    hyperparameters=params,
                    validation_metric_name=metric_name,
                    validation_metric_value=summary["validation_metric_value"],
                    secondary_metrics=sec_metrics,
                    status=status,
                    runtime_seconds=dt,
                    created_at=datetime.now(timezone.utc),
                )
                db.add(rec)
                db.commit()

            if cancel_check_fn:
                cancel_check_fn()

        if best_score is None:
            raise RuntimeError("All hyperparameter optimization trials failed.")

        return best_params, float(best_score), trial_summaries
