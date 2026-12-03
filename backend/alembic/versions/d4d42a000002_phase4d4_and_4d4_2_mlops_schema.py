"""phase4d4_and_4d4_2_mlops_schema

Revision ID: d4d42a000002
Revises: c4d36a000001
Create Date: 2026-12-01 20:22:00.000000

Creates/adopts Phase 4D.4 Continuous Learning tables and applies Phase 4D.4.2
security, tenant-scoping, and version-uniqueness hardening:
- users.is_platform_admin (default False; least-privilege preserved)
- dataset_versions.scope_key + uq_dataset_scope_id_ver
- model_artifacts.scope_key + uq_artifact_scope_model_version
- model_approvals.farm_id (FK farms.id)
SQLite batch_alter_table used for safe schema alteration and reversible downgrade.
"""
from typing import Sequence, Union

from alembic import op
import sqlalchemy as sa


revision: str = "d4d42a000002"
down_revision: Union[str, Sequence[str], None] = "c4d36a000001"
branch_labels: Union[str, Sequence[str], None] = None
depends_on: Union[str, Sequence[str], None] = None

PHASE_4D4_DROP_ORDER = [
    "model_promotions",
    "model_approvals",
    "model_artifacts",
    "model_evaluations",
    "training_trials",
    "training_jobs",
    "active_learning_candidates",
    "verified_feedback",
    "dataset_quality_reports",
    "dataset_versions",
]


def upgrade() -> None:
    """Create or safely adopt Phase 4D.4 MLOps schema and 4D.4.2 hardening constraints."""
    bind = op.get_bind()
    insp = sa.inspect(bind)

    # 1. Explicit platform admin privilege flag on users (never auto-grants admin privileges)
    if insp.has_table("users"):
        user_cols = {c["name"] for c in insp.get_columns("users")}
        if "is_platform_admin" not in user_cols:
            with op.batch_alter_table("users") as batch_op:
                batch_op.add_column(
                    sa.Column("is_platform_admin", sa.Boolean(), nullable=False, server_default=sa.text("0"))
                )

    # 2. Phase 4D.4 tables (create if absent; batch-adopt columns/constraints if pre-created by create_all)
    if not insp.has_table("dataset_versions"):
        op.create_table(
            "dataset_versions",
            sa.Column("id", sa.Integer(), primary_key=True),
            sa.Column("version_id", sa.String(length=96), nullable=False, unique=True),
            sa.Column("scope_key", sa.String(length=48), nullable=False, server_default="global"),
            sa.Column("dataset_id", sa.String(length=64), nullable=False),
            sa.Column("dataset_name", sa.String(length=150), nullable=False),
            sa.Column("domain", sa.String(length=40), nullable=False),
            sa.Column("version", sa.String(length=32), nullable=False),
            sa.Column("parent_version", sa.String(length=32), nullable=True),
            sa.Column("farm_id", sa.Integer(), sa.ForeignKey("farms.id"), nullable=True),
            sa.Column("pond_id", sa.Integer(), sa.ForeignKey("ponds.id"), nullable=True),
            sa.Column("source", sa.String(length=150), nullable=False, server_default="UNKNOWN"),
            sa.Column("source_reference", sa.String(length=255), nullable=True),
            sa.Column("license", sa.String(length=150), nullable=False, server_default="UNKNOWN"),
            sa.Column("acquisition_date", sa.String(length=40), nullable=True),
            sa.Column("species", sa.String(length=100), nullable=False, server_default="Litopenaeus vannamei"),
            sa.Column("geographic_region", sa.String(length=120), nullable=True),
            sa.Column("collection_methodology", sa.String(length=200), nullable=False, server_default="UNKNOWN"),
            sa.Column("measurement_units", sa.JSON(), nullable=True),
            sa.Column("feature_schema", sa.JSON(), nullable=True),
            sa.Column("label_schema", sa.JSON(), nullable=True),
            sa.Column("feature_schema_version", sa.String(length=32), nullable=False, server_default="1.0.0"),
            sa.Column("label_schema_version", sa.String(length=32), nullable=False, server_default="1.0.0"),
            sa.Column("transformation_config", sa.JSON(), nullable=True),
            sa.Column("sample_count", sa.Integer(), nullable=False, server_default=sa.text("0")),
            sa.Column("provenance_classification", sa.String(length=64), nullable=False),
            sa.Column("is_synthetic", sa.Boolean(), nullable=False, server_default=sa.text("0")),
            sa.Column("source_checksum", sa.String(length=64), nullable=False),
            sa.Column("output_checksum", sa.String(length=64), nullable=False),
            sa.Column("storage_path", sa.String(length=255), nullable=True),
            sa.Column("data_quality_status", sa.String(length=40), nullable=False, server_default="PENDING_VALIDATION"),
            sa.Column("approval_status", sa.String(length=32), nullable=False, server_default="PENDING_REVIEW"),
            sa.Column("training_eligible", sa.Boolean(), nullable=False, server_default=sa.text("0")),
            sa.Column("is_immutable", sa.Boolean(), nullable=False, server_default=sa.text("1")),
            sa.Column("creator_identity", sa.String(length=100), nullable=False, server_default="system"),
            sa.Column("created_at", sa.DateTime(), nullable=False),
            sa.UniqueConstraint("scope_key", "dataset_id", "version", name="uq_dataset_scope_id_ver"),
        )
        op.create_index("ix_dataset_versions_farm_domain", "dataset_versions", ["farm_id", "domain"])
        op.create_index("ix_dataset_versions_scope_key", "dataset_versions", ["scope_key"])
    else:
        ds_cols = {c["name"] for c in insp.get_columns("dataset_versions")}
        uqs = {u["name"] for u in insp.get_unique_constraints("dataset_versions")}
        with op.batch_alter_table("dataset_versions") as batch_op:
            if "scope_key" not in ds_cols:
                batch_op.add_column(sa.Column("scope_key", sa.String(length=48), nullable=False, server_default="global"))
            if "uq_dataset_id_version" in uqs:
                batch_op.drop_constraint("uq_dataset_id_version", type_="unique")
            if "uq_dataset_scope_id_ver" not in uqs:
                batch_op.create_unique_constraint("uq_dataset_scope_id_ver", ["scope_key", "dataset_id", "version"])

    if not insp.has_table("dataset_quality_reports"):
        op.create_table(
            "dataset_quality_reports",
            sa.Column("id", sa.Integer(), primary_key=True),
            sa.Column("report_id", sa.String(length=64), nullable=False, unique=True),
            sa.Column("version_id", sa.String(length=96), sa.ForeignKey("dataset_versions.version_id"), nullable=False),
            sa.Column("farm_id", sa.Integer(), sa.ForeignKey("farms.id"), nullable=True),
            sa.Column("total_samples", sa.Integer(), nullable=False, server_default=sa.text("0")),
            sa.Column("valid_samples", sa.Integer(), nullable=False, server_default=sa.text("0")),
            sa.Column("invalid_samples", sa.Integer(), nullable=False, server_default=sa.text("0")),
            sa.Column("missing_value_stats", sa.JSON(), nullable=True),
            sa.Column("duplicate_stats", sa.JSON(), nullable=True),
            sa.Column("class_distribution", sa.JSON(), nullable=True),
            sa.Column("feature_distribution", sa.JSON(), nullable=True),
            sa.Column("unit_conversion_summary", sa.JSON(), nullable=True),
            sa.Column("rejection_reasons", sa.JSON(), nullable=True),
            sa.Column("scientific_stress_preserved_count", sa.Integer(), nullable=False, server_default=sa.text("0")),
            sa.Column("provenance_completeness", sa.Float(), nullable=False, server_default=sa.text("0.0")),
            sa.Column("data_leakage_warnings", sa.JSON(), nullable=True),
            sa.Column("training_eligible", sa.Boolean(), nullable=False, server_default=sa.text("0")),
            sa.Column("report_payload", sa.JSON(), nullable=True),
            sa.Column("created_at", sa.DateTime(), nullable=False),
        )

    if not insp.has_table("verified_feedback"):
        op.create_table(
            "verified_feedback",
            sa.Column("id", sa.Integer(), primary_key=True),
            sa.Column("feedback_id", sa.String(length=64), nullable=False, unique=True),
            sa.Column("prediction_id", sa.String(length=64), sa.ForeignKey("prediction_records.prediction_id"), nullable=True),
            sa.Column("farm_id", sa.Integer(), sa.ForeignKey("farms.id"), nullable=False),
            sa.Column("pond_id", sa.Integer(), sa.ForeignKey("ponds.id"), nullable=True),
            sa.Column("domain", sa.String(length=40), nullable=False),
            sa.Column("feedback_type", sa.String(length=48), nullable=False),
            sa.Column("observation_ref", sa.String(length=128), nullable=True),
            sa.Column("observation_timestamp", sa.DateTime(), nullable=False),
            sa.Column("label_value", sa.JSON(), nullable=False),
            sa.Column("verification_method", sa.String(length=64), nullable=False),
            sa.Column("verification_status", sa.String(length=32), nullable=False, server_default="PENDING"),
            sa.Column("reviewer_identity", sa.String(length=100), nullable=True),
            sa.Column("reviewer_notes", sa.Text(), nullable=True),
            sa.Column("label_source", sa.String(length=64), nullable=False),
            sa.Column("data_quality_status", sa.String(length=40), nullable=False, server_default="SUFFICIENT_DATA"),
            sa.Column("provenance", sa.String(length=64), nullable=False),
            sa.Column("is_simulated", sa.Boolean(), nullable=False, server_default=sa.text("0")),
            sa.Column("training_eligible", sa.Boolean(), nullable=False, server_default=sa.text("0")),
            sa.Column("revision_number", sa.Integer(), nullable=False, server_default=sa.text("1")),
            sa.Column("revision_history", sa.JSON(), nullable=True),
            sa.Column("created_at", sa.DateTime(), nullable=False),
            sa.Column("updated_at", sa.DateTime(), nullable=False),
        )
        op.create_index("ix_verified_feedback_farm_domain_status", "verified_feedback", ["farm_id", "domain", "verification_status"])
        op.create_index("ix_verified_feedback_obs_ts", "verified_feedback", ["farm_id", "observation_timestamp"])

    if not insp.has_table("active_learning_candidates"):
        op.create_table(
            "active_learning_candidates",
            sa.Column("id", sa.Integer(), primary_key=True),
            sa.Column("candidate_id", sa.String(length=64), nullable=False, unique=True),
            sa.Column("domain", sa.String(length=40), nullable=False),
            sa.Column("model_id", sa.String(length=64), nullable=False),
            sa.Column("model_version", sa.String(length=32), nullable=False),
            sa.Column("dataset_ref", sa.String(length=96), nullable=True),
            sa.Column("observation_ref", sa.String(length=128), nullable=False),
            sa.Column("prediction_id", sa.String(length=64), sa.ForeignKey("prediction_records.prediction_id"), nullable=True),
            sa.Column("farm_id", sa.Integer(), sa.ForeignKey("farms.id"), nullable=False),
            sa.Column("pond_id", sa.Integer(), sa.ForeignKey("ponds.id"), nullable=True),
            sa.Column("selection_strategy", sa.String(length=48), nullable=False),
            sa.Column("selection_score", sa.Float(), nullable=False),
            sa.Column("selection_reason", sa.Text(), nullable=False),
            sa.Column("uncertainty_classification", sa.String(length=48), nullable=False, server_default="HEURISTIC_UNCALIBRATED"),
            sa.Column("predicted_summary", sa.JSON(), nullable=True),
            sa.Column("feature_snapshot", sa.JSON(), nullable=True),
            sa.Column("review_priority", sa.Integer(), nullable=False, server_default=sa.text("50")),
            sa.Column("review_status", sa.String(length=32), nullable=False, server_default="PENDING"),
            sa.Column("reviewer_identity", sa.String(length=100), nullable=True),
            sa.Column("verified_label", sa.JSON(), nullable=True),
            sa.Column("feedback_id", sa.String(length=64), sa.ForeignKey("verified_feedback.feedback_id"), nullable=True),
            sa.Column("created_at", sa.DateTime(), nullable=False),
            sa.Column("reviewed_at", sa.DateTime(), nullable=True),
            sa.UniqueConstraint("farm_id", "domain", "observation_ref", name="uq_al_candidate_obs"),
        )
        op.create_index("ix_al_candidates_farm_status_prio", "active_learning_candidates", ["farm_id", "review_status", "review_priority"])

    if not insp.has_table("training_jobs"):
        op.create_table(
            "training_jobs",
            sa.Column("id", sa.Integer(), primary_key=True),
            sa.Column("job_id", sa.String(length=64), nullable=False, unique=True),
            sa.Column("idempotency_key", sa.String(length=128), nullable=True, unique=True),
            sa.Column("requested_by", sa.String(length=100), nullable=False),
            sa.Column("farm_id", sa.Integer(), sa.ForeignKey("farms.id"), nullable=False),
            sa.Column("pond_id", sa.Integer(), sa.ForeignKey("ponds.id"), nullable=True),
            sa.Column("domain", sa.String(length=40), nullable=False),
            sa.Column("trigger_type", sa.String(length=48), nullable=False, server_default="MANUAL_AUTHORIZED"),
            sa.Column("base_model_id", sa.String(length=64), nullable=True),
            sa.Column("base_model_version", sa.String(length=32), nullable=True),
            sa.Column("dataset_version_id", sa.String(length=96), sa.ForeignKey("dataset_versions.version_id"), nullable=False),
            sa.Column("feature_schema_version", sa.String(length=32), nullable=False, server_default="1.0.0"),
            sa.Column("status", sa.String(length=32), nullable=False, server_default="CREATED"),
            sa.Column("progress_pct", sa.Float(), nullable=True),
            sa.Column("current_stage", sa.String(length=64), nullable=False, server_default="CREATED"),
            sa.Column("training_config", sa.JSON(), nullable=True),
            sa.Column("hpo_config", sa.JSON(), nullable=True),
            sa.Column("random_seed", sa.Integer(), nullable=False, server_default=sa.text("42")),
            sa.Column("dependency_versions", sa.JSON(), nullable=True),
            sa.Column("code_revision", sa.String(length=64), nullable=True),
            sa.Column("source_snapshot_id", sa.String(length=64), nullable=True),
            sa.Column("started_at", sa.DateTime(), nullable=True),
            sa.Column("completed_at", sa.DateTime(), nullable=True),
            sa.Column("runtime_seconds", sa.Float(), nullable=True),
            sa.Column("evaluation_results", sa.JSON(), nullable=True),
            sa.Column("artifact_id", sa.String(length=64), nullable=True),
            sa.Column("artifact_checksum", sa.String(length=64), nullable=True),
            sa.Column("candidate_model_id", sa.String(length=64), nullable=True),
            sa.Column("candidate_model_version", sa.String(length=32), nullable=True),
            sa.Column("failure_category", sa.String(length=48), nullable=True),
            sa.Column("error_message", sa.Text(), nullable=True),
            sa.Column("retry_count", sa.Integer(), nullable=False, server_default=sa.text("0")),
            sa.Column("max_retries", sa.Integer(), nullable=False, server_default=sa.text("1")),
            sa.Column("cancel_requested", sa.Boolean(), nullable=False, server_default=sa.text("0")),
            sa.Column("worker_lock_id", sa.String(length=64), nullable=True),
            sa.Column("claimed_at", sa.DateTime(), nullable=True),
            sa.Column("created_at", sa.DateTime(), nullable=False),
        )
        op.create_index("ix_training_jobs_farm_status", "training_jobs", ["farm_id", "status"])
        op.create_index("ix_training_jobs_domain_created", "training_jobs", ["domain", "created_at"])

    if not insp.has_table("training_trials"):
        op.create_table(
            "training_trials",
            sa.Column("id", sa.Integer(), primary_key=True),
            sa.Column("trial_id", sa.String(length=64), nullable=False, unique=True),
            sa.Column("job_id", sa.String(length=64), sa.ForeignKey("training_jobs.job_id"), nullable=False),
            sa.Column("trial_number", sa.Integer(), nullable=False),
            sa.Column("hyperparameters", sa.JSON(), nullable=False),
            sa.Column("validation_metric_name", sa.String(length=48), nullable=False),
            sa.Column("validation_metric_value", sa.Float(), nullable=True),
            sa.Column("secondary_metrics", sa.JSON(), nullable=True),
            sa.Column("status", sa.String(length=24), nullable=False, server_default="COMPLETED"),
            sa.Column("runtime_seconds", sa.Float(), nullable=False, server_default=sa.text("0.0")),
            sa.Column("created_at", sa.DateTime(), nullable=False),
        )

    if not insp.has_table("model_evaluations"):
        op.create_table(
            "model_evaluations",
            sa.Column("id", sa.Integer(), primary_key=True),
            sa.Column("evaluation_id", sa.String(length=64), nullable=False, unique=True),
            sa.Column("model_id", sa.String(length=64), nullable=False),
            sa.Column("model_version", sa.String(length=32), nullable=False),
            sa.Column("domain", sa.String(length=40), nullable=False),
            sa.Column("farm_id", sa.Integer(), sa.ForeignKey("farms.id"), nullable=True),
            sa.Column("dataset_version_id", sa.String(length=96), sa.ForeignKey("dataset_versions.version_id"), nullable=False),
            sa.Column("feature_schema_version", sa.String(length=32), nullable=False),
            sa.Column("evaluation_window_start", sa.DateTime(), nullable=True),
            sa.Column("evaluation_window_end", sa.DateTime(), nullable=True),
            sa.Column("sample_count", sa.Integer(), nullable=False, server_default=sa.text("0")),
            sa.Column("provenance", sa.String(length=64), nullable=False),
            sa.Column("is_synthetic", sa.Boolean(), nullable=False, server_default=sa.text("0")),
            sa.Column("metrics", sa.JSON(), nullable=False),
            sa.Column("baseline_comparison", sa.JSON(), nullable=True),
            sa.Column("uncertainty_evaluation", sa.JSON(), nullable=True),
            sa.Column("safety_metrics", sa.JSON(), nullable=True),
            sa.Column("known_limitations", sa.JSON(), nullable=True),
            sa.Column("calibration_status", sa.String(length=48), nullable=False, server_default="UNCALIBRATED_EXPERIMENTAL_ESTIMATE"),
            sa.Column("evaluated_by", sa.String(length=100), nullable=False, server_default="system"),
            sa.Column("evaluated_at", sa.DateTime(), nullable=False),
        )
        op.create_index("ix_model_evaluations_model_domain", "model_evaluations", ["model_id", "model_version", "domain"])

    if not insp.has_table("model_artifacts"):
        op.create_table(
            "model_artifacts",
            sa.Column("id", sa.Integer(), primary_key=True),
            sa.Column("artifact_id", sa.String(length=64), nullable=False, unique=True),
            sa.Column("scope_key", sa.String(length=48), nullable=False, server_default="global"),
            sa.Column("model_id", sa.String(length=64), nullable=False),
            sa.Column("model_version", sa.String(length=32), nullable=False),
            sa.Column("domain", sa.String(length=40), nullable=False),
            sa.Column("farm_id", sa.Integer(), sa.ForeignKey("farms.id"), nullable=True),
            sa.Column("artifact_location", sa.String(length=255), nullable=False),
            sa.Column("artifact_format", sa.String(length=32), nullable=False),
            sa.Column("artifact_checksum", sa.String(length=64), nullable=False),
            sa.Column("dataset_version_id", sa.String(length=96), sa.ForeignKey("dataset_versions.version_id"), nullable=False),
            sa.Column("feature_schema_version", sa.String(length=32), nullable=False),
            sa.Column("preprocessing_config", sa.JSON(), nullable=True),
            sa.Column("training_config", sa.JSON(), nullable=True),
            sa.Column("evaluation_id", sa.String(length=64), sa.ForeignKey("model_evaluations.evaluation_id"), nullable=True),
            sa.Column("dependency_versions", sa.JSON(), nullable=True),
            sa.Column("training_job_id", sa.String(length=64), sa.ForeignKey("training_jobs.job_id"), nullable=True),
            sa.Column("is_synthetic", sa.Boolean(), nullable=False, server_default=sa.text("0")),
            sa.Column("approval_status", sa.String(length=32), nullable=False, server_default="EXPERIMENTAL"),
            sa.Column("created_at", sa.DateTime(), nullable=False),
            sa.UniqueConstraint("scope_key", "model_id", "model_version", name="uq_artifact_scope_model_version"),
        )
        op.create_index("ix_model_artifacts_scope_key", "model_artifacts", ["scope_key"])
    else:
        art_cols = {c["name"] for c in insp.get_columns("model_artifacts")}
        uqs = {u["name"] for u in insp.get_unique_constraints("model_artifacts")}
        with op.batch_alter_table("model_artifacts") as batch_op:
            if "scope_key" not in art_cols:
                batch_op.add_column(sa.Column("scope_key", sa.String(length=48), nullable=False, server_default="global"))
            if "uq_artifact_model_version" in uqs:
                batch_op.drop_constraint("uq_artifact_model_version", type_="unique")
            if "uq_artifact_scope_model_version" not in uqs:
                batch_op.create_unique_constraint("uq_artifact_scope_model_version", ["scope_key", "model_id", "model_version"])

    if not insp.has_table("model_approvals"):
        op.create_table(
            "model_approvals",
            sa.Column("id", sa.Integer(), primary_key=True),
            sa.Column("approval_id", sa.String(length=64), nullable=False, unique=True),
            sa.Column("farm_id", sa.Integer(), sa.ForeignKey("farms.id"), nullable=True),
            sa.Column("model_id", sa.String(length=64), nullable=False),
            sa.Column("model_version", sa.String(length=32), nullable=False),
            sa.Column("domain", sa.String(length=40), nullable=False),
            sa.Column("decision", sa.String(length=24), nullable=False),
            sa.Column("requested_by", sa.String(length=100), nullable=False),
            sa.Column("decided_by", sa.String(length=100), nullable=True),
            sa.Column("decider_role", sa.String(length=32), nullable=True),
            sa.Column("rationale", sa.Text(), nullable=False),
            sa.Column("evidence_summary", sa.JSON(), nullable=True),
            sa.Column("evaluation_id", sa.String(length=64), sa.ForeignKey("model_evaluations.evaluation_id"), nullable=True),
            sa.Column("created_at", sa.DateTime(), nullable=False),
        )
        op.create_index("ix_model_approvals_farm_id", "model_approvals", ["farm_id"])
    else:
        appr_cols = {c["name"] for c in insp.get_columns("model_approvals")}
        if "farm_id" not in appr_cols:
            with op.batch_alter_table("model_approvals") as batch_op:
                batch_op.add_column(sa.Column("farm_id", sa.Integer(), nullable=True))

    if not insp.has_table("model_promotions"):
        op.create_table(
            "model_promotions",
            sa.Column("id", sa.Integer(), primary_key=True),
            sa.Column("promotion_id", sa.String(length=64), nullable=False, unique=True),
            sa.Column("domain", sa.String(length=40), nullable=False),
            sa.Column("farm_id", sa.Integer(), sa.ForeignKey("farms.id"), nullable=True),
            sa.Column("environment", sa.String(length=32), nullable=False, server_default="TEST_ISOLATED"),
            sa.Column("target_model_id", sa.String(length=64), nullable=False),
            sa.Column("target_model_version", sa.String(length=32), nullable=False),
            sa.Column("previous_model_id", sa.String(length=64), nullable=True),
            sa.Column("previous_model_version", sa.String(length=32), nullable=True),
            sa.Column("action", sa.String(length=24), nullable=False),
            sa.Column("authorized_by", sa.String(length=100), nullable=False),
            sa.Column("reason", sa.Text(), nullable=False),
            sa.Column("artifact_checksum_verified", sa.Boolean(), nullable=False, server_default=sa.text("0")),
            sa.Column("feature_schema_compatible", sa.Boolean(), nullable=False, server_default=sa.text("0")),
            sa.Column("status", sa.String(length=24), nullable=False, server_default="COMPLETED"),
            sa.Column("created_at", sa.DateTime(), nullable=False),
        )


def downgrade() -> None:
    """
    Reversibly remove Phase 4D.4/4D.4.2 tables and hardening column while preserving
    all pre-existing Phase 4D.3.6 core and monitoring tables and data.
    Note: Downgrading intentionally removes newly introduced Phase 4D.4 MLOps tables/data.
    """
    bind = op.get_bind()
    insp = sa.inspect(bind)

    for tname in PHASE_4D4_DROP_ORDER:
        if insp.has_table(tname):
            op.drop_table(tname)

    if insp.has_table("users"):
        user_cols = {c["name"] for c in insp.get_columns("users")}
        if "is_platform_admin" in user_cols:
            with op.batch_alter_table("users") as batch_op:
                batch_op.drop_column("is_platform_admin")
