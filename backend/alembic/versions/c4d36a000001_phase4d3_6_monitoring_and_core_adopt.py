"""phase4d3_6_monitoring_and_core_adopt

Revision ID: c4d36a000001
Revises: 930fec5b847c
Create Date: 2026-12-01 20:20:00.000000

Adopts pre-Phase-4D.4 core, autonomous, climate, IoT, and Phase 4D.3 monitoring tables
using SQLite-compatible checkfirst/inspector guards so fresh databases and prior
`Base.metadata.create_all` installations converge cleanly on the Phase 4D.3.6 baseline.
"""
from typing import Sequence, Union

from alembic import op
import sqlalchemy as sa


revision: str = "c4d36a000001"
down_revision: Union[str, Sequence[str], None] = "930fec5b847c"
branch_labels: Union[str, Sequence[str], None] = None
depends_on: Union[str, Sequence[str], None] = None

PHASE_4D4_TABLES = {
    "dataset_versions",
    "dataset_quality_reports",
    "verified_feedback",
    "active_learning_candidates",
    "training_jobs",
    "training_trials",
    "model_evaluations",
    "model_artifacts",
    "model_approvals",
    "model_promotions",
}


def upgrade() -> None:
    """Adopt or create all Phase 2 through Phase 4D.3.6 tables cleanly."""
    from app.database import Base
    import app.models  # noqa: F401

    bind = op.get_bind()
    insp = sa.inspect(bind)
    existing_tables = set(insp.get_table_names())

    tables_to_ensure = [
        tbl for tname, tbl in Base.metadata.tables.items()
        if tname not in PHASE_4D4_TABLES and tname not in existing_tables
    ]
    if tables_to_ensure:
        Base.metadata.create_all(bind=bind, tables=tables_to_ensure, checkfirst=True)

    # Ensure pre-4D.4 users table matches baseline prior to 4D.4.2 hardening if needed
    # (users.is_platform_admin is added in d4d42a000002)
    if "prediction_records" in insp.get_table_names():
        idx_names = {i["name"] for i in insp.get_indexes("prediction_records")}
        if "ix_prediction_records_farm_pond" not in idx_names:
            op.create_index("ix_prediction_records_farm_pond", "prediction_records", ["farm_id", "pond_id"])
        if "ix_prediction_records_domain_horizon" not in idx_names:
            op.create_index("ix_prediction_records_domain_horizon", "prediction_records", ["domain", "forecast_horizon_hours"])

    if "prediction_observation_matches" in insp.get_table_names():
        idx_names = {i["name"] for i in insp.get_indexes("prediction_observation_matches")}
        if "ix_pred_obs_matches_var_time" not in idx_names:
            op.create_index("ix_pred_obs_matches_var_time", "prediction_observation_matches", ["variable_name", "target_timestamp"])

    if "model_drift_logs" in insp.get_table_names():
        idx_names = {i["name"] for i in insp.get_indexes("model_drift_logs")}
        if "ix_model_drift_logs_model_metric" not in idx_names:
            op.create_index("ix_model_drift_logs_model_metric", "model_drift_logs", ["model_id", "metric_name"])

    if "model_monitoring_snapshots" in insp.get_table_names():
        idx_names = {i["name"] for i in insp.get_indexes("model_monitoring_snapshots")}
        if "ix_model_monitoring_snapshots_model_ver" not in idx_names:
            op.create_index("ix_model_monitoring_snapshots_model_ver", "model_monitoring_snapshots", ["model_id", "model_version"])


def downgrade() -> None:
    """
    Phase 4D.3.6 core/monitoring tables are preserved on downgrade from 4D.4;
    downgrading past initial adoption drops Phase 4D.3 monitoring tables only.
    """
    bind = op.get_bind()
    insp = sa.inspect(bind)
    for tname in [
        "model_monitoring_snapshots",
        "model_drift_logs",
        "prediction_observation_matches",
        "prediction_records",
    ]:
        if insp.has_table(tname):
            op.drop_table(tname)
