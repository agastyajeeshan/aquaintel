"""
AquaIntel — Independent Model Evaluation & Champion-Challenger Package
"""

from .evaluator import IndependentModelEvaluator
from .champion_challenger import ChampionChallengerEvaluator, ComparisonVerdict

__all__ = [
    "IndependentModelEvaluator",
    "ChampionChallengerEvaluator",
    "ComparisonVerdict",
]
