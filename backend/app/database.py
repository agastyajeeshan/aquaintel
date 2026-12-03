import os
import sys
import sqlite3
from typing import Optional
from sqlalchemy import create_engine, text, event
from sqlalchemy.engine import Engine
from sqlalchemy.orm import declarative_base, sessionmaker
from .config import settings

# Enforce SQLite foreign keys, bounded busy_timeout, and test isolation across all SQLAlchemy connections
@event.listens_for(Engine, "connect")
def on_sqlite_connect(dbapi_connection, connection_record):
    if isinstance(dbapi_connection, sqlite3.Connection):
        cursor = dbapi_connection.cursor()
        cursor.execute("PRAGMA foreign_keys=ON;")
        cursor.execute("PRAGMA busy_timeout=5000;")
        
        # Test isolation assertion:
        is_testing = (
            "pytest" in sys.modules
            or os.getenv("PYTEST_CURRENT_TEST") is not None
            or os.getenv("AQUAINTEL_TEST_MODE") == "1"
            or any("pytest" in arg for arg in sys.argv)
        )
        if is_testing and not os.getenv("ALLOW_REAL_DB_ACCESS"):
            db_list = cursor.execute("PRAGMA database_list").fetchall()
            for seq, name, filepath in db_list:
                if filepath:
                    base_name = os.path.basename(filepath)
                    if base_name in ("aquaintel.db", "aquaintel.db.bak"):
                        cursor.close()
                        raise RuntimeError(
                            f"CRITICAL SAFETY VIOLATION: Test process attempted to connect to real database '{filepath}'! "
                            "Test database isolation blocked the connection."
                        )
        cursor.close()

def create_configured_engine(database_url: Optional[str] = None) -> Engine:
    """Create a genuine SQLAlchemy Engine from resolved configuration."""
    resolved_url = database_url or settings.DATABASE_URL
    connect_args = {"check_same_thread": False} if "sqlite" in resolved_url else {}
    return create_engine(
        resolved_url,
        connect_args=connect_args,
        pool_pre_ping=True,
    )


engine: Engine = create_configured_engine(settings.DATABASE_URL)

SessionLocal = sessionmaker(autocommit=False, autoflush=False, bind=engine)


def configure_engine(new_engine: Engine) -> Engine:
    """
    Controlled rebinding helper for test isolation fixtures.
    Binds SessionLocal directly to a genuine SQLAlchemy Engine instance so
    session connection caching, transactions, and pooling behave natively.
    """
    global engine
    if not isinstance(new_engine, Engine):
        raise TypeError(f"Expected genuine sqlalchemy.engine.Engine, got {type(new_engine).__name__}")
    engine = new_engine
    SessionLocal.configure(bind=new_engine)
    main_mod = sys.modules.get("app.main") or sys.modules.get("backend.app.main")
    if main_mod is not None and hasattr(main_mod, "engine"):
        main_mod.engine = new_engine
    return new_engine


def dispose_engine(target_engine: Optional[Engine] = None) -> None:
    """Dispose checked-in pool connections cleanly during shutdown or teardown."""
    active_engine = target_engine or engine
    if active_engine is not None:
        active_engine.dispose()


Base = declarative_base()

def ensure_schema_migrations(target_engine: Optional[Engine] = None):
    """Applies additive column migrations and integrity cleanup for relational databases."""
    active_engine = target_engine or engine
    try:
        with active_engine.begin() as conn:
            # Check users table columns
            result = conn.execute(text("PRAGMA table_info(users)"))
            cols = [row[1] for row in result.fetchall()]
            if cols and "farm_id" not in cols:
                conn.execute(text("ALTER TABLE users ADD COLUMN farm_id INTEGER REFERENCES farms(id)"))

            # Check iot_devices table columns
            dev_exists = conn.execute(
                text("SELECT name FROM sqlite_master WHERE type='table' AND name='iot_devices'")
            ).fetchone()
            if dev_exists:
                dev_cols = [row[1] for row in conn.execute(text("PRAGMA table_info(iot_devices)")).fetchall()]
                if "last_heartbeat_at" not in dev_cols:
                    conn.execute(text("ALTER TABLE iot_devices ADD COLUMN last_heartbeat_at DATETIME"))
                if "last_telemetry_at" not in dev_cols:
                    conn.execute(text("ALTER TABLE iot_devices ADD COLUMN last_telemetry_at DATETIME"))
                if "hardware_health" not in dev_cols:
                    conn.execute(text("ALTER TABLE iot_devices ADD COLUMN hardware_health VARCHAR(30) DEFAULT 'HEALTHY'"))
                if "is_provisioned" not in dev_cols:
                    conn.execute(text("ALTER TABLE iot_devices ADD COLUMN is_provisioned BOOLEAN DEFAULT 1"))

            # Check alerts table columns for multi-entity / gateway alert identity
            alerts_exists = conn.execute(
                text("SELECT name FROM sqlite_master WHERE type='table' AND name='alerts'")
            ).fetchone()
            if alerts_exists:
                alert_cols = [row[1] for row in conn.execute(text("PRAGMA table_info(alerts)")).fetchall()]
                if "device_id" not in alert_cols:
                    conn.execute(text("ALTER TABLE alerts ADD COLUMN device_id VARCHAR(64)"))

            # Clean up orphaned feeders pointing to deleted/non-existent ponds and enforce unique feeder_code
            feeders_exists = conn.execute(
                text("SELECT name FROM sqlite_master WHERE type='table' AND name='feeders'")
            ).fetchone()
            if feeders_exists:
                conn.execute(
                    text(
                        "DELETE FROM feeding_logs WHERE feeder_id IN "
                        "(SELECT id FROM feeders WHERE pond_id NOT IN (SELECT id FROM ponds))"
                    )
                )
                conn.execute(
                    text("DELETE FROM feeders WHERE pond_id NOT IN (SELECT id FROM ponds)")
                )
                conn.execute(
                    text(
                        "DELETE FROM feeding_logs WHERE feeder_id IN ("
                        "SELECT id FROM feeders WHERE id NOT IN "
                        "(SELECT MIN(id) FROM feeders GROUP BY feeder_code)"
                        ")"
                    )
                )
                conn.execute(
                    text(
                        "DELETE FROM feeders WHERE id NOT IN "
                        "(SELECT MIN(id) FROM feeders GROUP BY feeder_code)"
                    )
                )
                conn.execute(
                    text(
                        "CREATE UNIQUE INDEX IF NOT EXISTS ix_feeders_feeder_code_unique "
                        "ON feeders (feeder_code)"
                    )
                )

            # Phase 4D.3: AI Prediction Persistence, Observation Matching & Drift Monitoring Indexes
            pred_exists = conn.execute(
                text("SELECT name FROM sqlite_master WHERE type='table' AND name='prediction_records'")
            ).fetchone()
            if pred_exists:
                conn.execute(
                    text(
                        "CREATE INDEX IF NOT EXISTS ix_prediction_records_farm_pond "
                        "ON prediction_records (farm_id, pond_id)"
                    )
                )
                conn.execute(
                    text(
                        "CREATE INDEX IF NOT EXISTS ix_prediction_records_domain_horizon "
                        "ON prediction_records (domain, forecast_horizon_hours)"
                    )
                )

            matches_exists = conn.execute(
                text("SELECT name FROM sqlite_master WHERE type='table' AND name='prediction_observation_matches'")
            ).fetchone()
            if matches_exists:
                conn.execute(
                    text(
                        "CREATE INDEX IF NOT EXISTS ix_pred_obs_matches_var_time "
                        "ON prediction_observation_matches (variable_name, target_timestamp)"
                    )
                )

            drift_exists = conn.execute(
                text("SELECT name FROM sqlite_master WHERE type='table' AND name='model_drift_logs'")
            ).fetchone()
            if drift_exists:
                conn.execute(
                    text(
                        "CREATE INDEX IF NOT EXISTS ix_model_drift_logs_model_metric "
                        "ON model_drift_logs (model_id, metric_name)"
                    )
                )

            # Phase 4D.3.2: Durable Model Monitoring Snapshots Table Indexes
            snap_exists = conn.execute(
                text("SELECT name FROM sqlite_master WHERE type='table' AND name='model_monitoring_snapshots'")
            ).fetchone()
            if snap_exists:
                conn.execute(
                    text(
                        "CREATE INDEX IF NOT EXISTS ix_model_monitoring_snapshots_model_ver "
                        "ON model_monitoring_snapshots (model_id, model_version)"
                    )
                )

            # Phase 4D.4: Continuous Learning & MLOps Additive Indexes
            tj_exists = conn.execute(
                text("SELECT name FROM sqlite_master WHERE type='table' AND name='training_jobs'")
            ).fetchone()
            if tj_exists:
                conn.execute(
                    text(
                        "CREATE INDEX IF NOT EXISTS ix_training_jobs_domain_created "
                        "ON training_jobs (domain, created_at)"
                    )
                )
            vf_exists = conn.execute(
                text("SELECT name FROM sqlite_master WHERE type='table' AND name='verified_feedback'")
            ).fetchone()
            if vf_exists:
                conn.execute(
                    text(
                        "CREATE INDEX IF NOT EXISTS ix_verified_feedback_obs_ts "
                        "ON verified_feedback (farm_id, observation_timestamp)"
                    )
                )

            # Phase 4D.4.2: Additive hardening columns for existing SQLite databases
            additive_cols = [
                ("users", "is_platform_admin", "BOOLEAN NOT NULL DEFAULT 0"),
                ("dataset_versions", "scope_key", "VARCHAR(48) NOT NULL DEFAULT 'global'"),
                ("model_artifacts", "scope_key", "VARCHAR(48) NOT NULL DEFAULT 'global'"),
                ("model_approvals", "farm_id", "INTEGER"),
            ]
            for tbl, col_name, col_ddl in additive_cols:
                tbl_exists = conn.execute(
                    text("SELECT name FROM sqlite_master WHERE type='table' AND name=:t"),
                    {"t": tbl},
                ).fetchone()
                if tbl_exists:
                    cols = [r[1] for r in conn.execute(text(f"PRAGMA table_info({tbl})")).fetchall()]
                    if col_name not in cols:
                        conn.execute(text(f"ALTER TABLE {tbl} ADD COLUMN {col_name} {col_ddl}"))
    except Exception:
        pass

def get_db():
    db = SessionLocal()
    try:
        yield db
    finally:
        db.close()
