"""
AquaIntel — Model Governance, Approval, Controlled Promotion & Rollback Package
"""

from .lifecycle_service import ModelGovernanceService, GovernanceViolationError

__all__ = ["ModelGovernanceService", "GovernanceViolationError"]
