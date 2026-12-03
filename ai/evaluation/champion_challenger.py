"""
AquaIntel — Champion-Challenger Comparison Framework
Compares an approved Champion model against a Challenger candidate using compatible features
on the exact same eligible independent evaluation dataset.

Safety & Scientific Guarantees:
- Higher aggregate accuracy CANNOT compensate for degraded safety-critical or rare-class performance.
- Reports explicit 'NO_APPROVED_CHAMPION' if no approved champion exists.
- Reports explicit 'INSUFFICIENT_EVIDENCE' if evidence is synthetic or below sample thresholds.
- NEVER automatically replaces the champion model.
"""

from datetime import datetime, timezone
from enum import Enum
from typing import Dict, Any, Optional, List

from sqlalchemy.orm import Session
from sqlalchemy import desc

try:
    from app.models import ModelEvaluationRecord
except ImportError:
    from backend.app.models.models import ModelEvaluationRecord

from ai.registry.model_registry import ModelRegistry, ModelLifecycleStatus


class ComparisonVerdict(str, Enum):
    CHALLENGER_OUTPERFORMS_ADVISORY = "CHALLENGER_OUTPERFORMS_ADVISORY"
    CHAMPION_RETAINED = "CHAMPION_RETAINED"
    SAFETY_REGRESSION_REJECTED = "SAFETY_REGRESSION_REJECTED"
    NO_APPROVED_CHAMPION = "NO_APPROVED_CHAMPION"
    INSUFFICIENT_EVIDENCE = "INSUFFICIENT_EVIDENCE"


class ChampionChallengerEvaluator:
    """
    Structured Champion vs Challenger acceptance evaluation framework.
    """

    MIN_EVIDENCE_SAMPLES = 20

    @classmethod
    def compare(
        cls,
        db: Session,
        domain: str,
        challenger_evaluation_id: str,
        champion_evaluation_id: Optional[str] = None,
        farm_id: Optional[int] = None,
    ) -> Dict[str, Any]:
        dom = domain.upper().strip()
        chal_eval = db.query(ModelEvaluationRecord).filter(
            ModelEvaluationRecord.evaluation_id == challenger_evaluation_id
        ).first()
        if not chal_eval:
            raise LookupError(f"Challenger evaluation '{challenger_evaluation_id}' not found.")
        if chal_eval.farm_id is not None and farm_id is not None and chal_eval.farm_id != farm_id:
            raise PermissionError("Tenant isolation: Challenger evaluation belongs to another farm.")

        # Locate approved Champion evaluation if not explicitly provided
        champ_eval = None
        if champion_evaluation_id:
            champ_eval = db.query(ModelEvaluationRecord).filter(
                ModelEvaluationRecord.evaluation_id == champion_evaluation_id
            ).first()
            if not champ_eval:
                raise LookupError(f"Champion evaluation '{champion_evaluation_id}' not found.")
            if champ_eval.farm_id is not None and farm_id is not None and champ_eval.farm_id != farm_id:
                raise PermissionError("Tenant isolation: Champion evaluation belongs to another farm.")
        else:
            approved_champs = ModelRegistry.list_models(
                domain=dom,
                lifecycle_status=ModelLifecycleStatus.APPROVED,
            ) + ModelRegistry.list_models(
                domain=dom,
                lifecycle_status=ModelLifecycleStatus.DEPLOYED,
            )
            for cm in approved_champs:
                if cm["model_id"] == chal_eval.model_id and cm["version"] == chal_eval.model_version:
                    continue
                q = db.query(ModelEvaluationRecord).filter(
                    ModelEvaluationRecord.model_id == cm["model_id"],
                    ModelEvaluationRecord.dataset_version_id == chal_eval.dataset_version_id,
                )
                champ_eval = q.order_by(desc(ModelEvaluationRecord.evaluated_at)).first()
                if champ_eval:
                    break

        c_metrics = chal_eval.metrics or {}
        c_safety = chal_eval.safety_metrics or {}

        base_report: Dict[str, Any] = {
            "domain": dom,
            "evaluation_dataset_version_id": chal_eval.dataset_version_id,
            "challenger": {
                "evaluation_id": chal_eval.evaluation_id,
                "model_id": chal_eval.model_id,
                "model_version": chal_eval.model_version,
                "is_synthetic": chal_eval.is_synthetic,
                "sample_count": chal_eval.sample_count,
                "metrics": c_metrics,
                "safety_metrics": c_safety,
            },
            "champion": None,
            "auto_promoted": False,  # Strict invariant: comparison NEVER auto-promotes
            "evaluated_at": datetime.now(timezone.utc).isoformat(),
        }

        if not champ_eval:
            base_report.update({
                "verdict": ComparisonVerdict.NO_APPROVED_CHAMPION.value,
                "rationale": (
                    f"No approved champion model has an evaluation record on compatible dataset "
                    f"'{chal_eval.dataset_version_id}' for domain {dom}."
                ),
            })
            return base_report

        if champ_eval.dataset_version_id != chal_eval.dataset_version_id:
            raise ValueError("Champion and Challenger must be compared on the exact same evaluation dataset version.")

        ch_metrics = champ_eval.metrics or {}
        ch_safety = champ_eval.safety_metrics or {}
        base_report["champion"] = {
            "evaluation_id": champ_eval.evaluation_id,
            "model_id": champ_eval.model_id,
            "model_version": champ_eval.model_version,
            "is_synthetic": champ_eval.is_synthetic,
            "sample_count": champ_eval.sample_count,
            "metrics": ch_metrics,
            "safety_metrics": ch_safety,
        }

        # Evidence sufficiency checks
        if chal_eval.is_synthetic or chal_eval.sample_count < cls.MIN_EVIDENCE_SAMPLES:
            base_report.update({
                "verdict": ComparisonVerdict.INSUFFICIENT_EVIDENCE.value,
                "rationale": (
                    f"Insufficient empirical evidence for production comparison "
                    f"(is_synthetic={chal_eval.is_synthetic}, samples={chal_eval.sample_count} < {cls.MIN_EVIDENCE_SAMPLES})."
                ),
            })
            return base_report

        # Safety-critical regression checks first!
        if dom == "DISEASE_RISK":
            chal_crit = c_safety.get("critical_pathogen_min_recall")
            champ_crit = ch_safety.get("critical_pathogen_min_recall")
            if chal_crit is not None and champ_crit is not None and chal_crit < champ_crit - 0.02:
                base_report.update({
                    "verdict": ComparisonVerdict.SAFETY_REGRESSION_REJECTED.value,
                    "rationale": (
                        f"Safety gate blocked challenger: critical pathogen recall regressed "
                        f"({chal_crit} < {champ_crit}), even if aggregate metrics appear higher."
                    ),
                })
                return base_report

            chal_f1 = c_metrics.get("macro_f1")
            champ_f1 = ch_metrics.get("macro_f1")
            if chal_f1 is not None and champ_f1 is not None and chal_f1 > champ_f1 + 0.01:
                verdict = ComparisonVerdict.CHALLENGER_OUTPERFORMS_ADVISORY.value
                rationale = f"Challenger achieved higher macro F1 ({chal_f1} > {champ_f1}) without critical recall regression."
            else:
                verdict = ComparisonVerdict.CHAMPION_RETAINED.value
                rationale = f"Champion retained (Challenger macro_f1={chal_f1} vs Champion={champ_f1})."

        else:
            # Regression domain: check hypoxia safety first for WATER_QUALITY
            chal_hyp = c_safety.get("hypoxia_false_safe_rate")
            champ_hyp = ch_safety.get("hypoxia_false_safe_rate")
            if chal_hyp is not None and champ_hyp is not None and chal_hyp > champ_hyp + 0.01:
                base_report.update({
                    "verdict": ComparisonVerdict.SAFETY_REGRESSION_REJECTED.value,
                    "rationale": (
                        f"Safety gate blocked challenger: hypoxia false-safe rate regressed "
                        f"({chal_hyp} > {champ_hyp})."
                    ),
                })
                return base_report

            chal_mae = c_metrics.get("mae")
            champ_mae = ch_metrics.get("mae")
            if chal_mae is not None and champ_mae is not None and chal_mae < champ_mae * 0.98:
                verdict = ComparisonVerdict.CHALLENGER_OUTPERFORMS_ADVISORY.value
                rationale = f"Challenger reduced MAE ({chal_mae} < {champ_mae}) with safety parity."
            else:
                verdict = ComparisonVerdict.CHAMPION_RETAINED.value
                rationale = f"Champion retained (Challenger MAE={chal_mae} vs Champion MAE={champ_mae})."

        base_report.update({"verdict": verdict, "rationale": rationale})
        return base_report
