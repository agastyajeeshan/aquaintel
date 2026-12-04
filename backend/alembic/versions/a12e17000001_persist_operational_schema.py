"""Persist operational fields previously added by local SQLite startup."""

from alembic import op
import sqlalchemy as sa

revision = "a12e17000001"
down_revision = "d4d42a000002"
branch_labels = None
depends_on = None


def columns(table: str) -> set[str]:
    return {column["name"] for column in sa.inspect(op.get_bind()).get_columns(table)}


def upgrade() -> None:
    if "farm_id" not in columns("users"):
        with op.batch_alter_table("users") as batch:
            batch.add_column(sa.Column("farm_id", sa.Integer(), nullable=True))
            batch.create_foreign_key("fk_users_farm_id_farms", "farms", ["farm_id"], ["id"])

    existing = columns("iot_devices")
    for column in (
        sa.Column("last_heartbeat_at", sa.DateTime(), nullable=True),
        sa.Column("last_telemetry_at", sa.DateTime(), nullable=True),
        sa.Column("hardware_health", sa.String(30), server_default="HEALTHY", nullable=True),
        sa.Column("is_provisioned", sa.Boolean(), server_default=sa.true(), nullable=True),
    ):
        if column.name not in existing:
            op.add_column("iot_devices", column)

    if "device_id" not in columns("alerts"):
        op.add_column("alerts", sa.Column("device_id", sa.String(64), nullable=True))
    if not any(index["name"] == "ix_alerts_device_id" for index in sa.inspect(op.get_bind()).get_indexes("alerts")):
        op.create_index("ix_alerts_device_id", "alerts", ["device_id"])


def downgrade() -> None:
    op.drop_index("ix_alerts_device_id", table_name="alerts")
    with op.batch_alter_table("alerts") as batch:
        batch.drop_column("device_id")
    with op.batch_alter_table("iot_devices") as batch:
        for name in ("is_provisioned", "hardware_health", "last_telemetry_at", "last_heartbeat_at"):
            batch.drop_column(name)
    with op.batch_alter_table("users", naming_convention={"fk": "fk_%(table_name)s_%(column_0_name)s_%(referred_table_name)s"}) as batch:
        batch.drop_constraint("fk_users_farm_id_farms", type_="foreignkey")
        batch.drop_column("farm_id")
