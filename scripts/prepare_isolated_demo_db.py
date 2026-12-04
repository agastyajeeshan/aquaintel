"""
Prepares an isolated SQLite demonstration database at /tmp/aquaintel_submission_demo.db
using AquaIntel's canonical seed_database() without ever touching protected ./aquaintel.db.
"""

from __future__ import annotations

import os
import sys
from pathlib import Path

DEMO_DB_PATH = Path("/tmp") / os.environ.get("AQUAINTEL_DEMO_DB_NAME", "aquaintel_submission_demo.db")
if DEMO_DB_PATH.parent != Path("/tmp") or not DEMO_DB_PATH.name.startswith("aquaintel_submission_demo"):
    raise ValueError("Choose an aquaintel_submission_demo database basename under /tmp.")
REPO_ROOT = Path(__file__).resolve().parent.parent
BACKEND_DIR = REPO_ROOT / "backend"

if str(BACKEND_DIR) not in sys.path:
    sys.path.insert(0, str(BACKEND_DIR))

os.environ["DATABASE_URL"] = f"sqlite:///{DEMO_DB_PATH}"
os.environ["DEMO_MODE"] = "True"
os.environ["ENVIRONMENT"] = "development"

from datetime import datetime, timezone
from sqlalchemy import create_engine
from sqlalchemy.orm import sessionmaker

from app.database import Base, ensure_schema_migrations, configure_engine
from app.models import Sensor, SensorReading, IoTDevice, FarmGateway
from app.seed_data import seed_database


def refresh_demo_freshness(db) -> None:
    """Keep isolated demo sensor/device timestamps fresh on server startup/reuse."""
    now = datetime.now(timezone.utc)
    for sensor in db.query(Sensor).all():
        sensor.last_reading_at = now
        latest = (
            db.query(SensorReading)
            .filter(SensorReading.sensor_id == sensor.id)
            .order_by(SensorReading.timestamp.desc())
            .first()
        )
        if latest:
            latest.timestamp = now
    for dev in db.query(IoTDevice).filter(IoTDevice.is_provisioned == True).all():
        dev.last_seen = now
        dev.last_heartbeat_at = now
        dev.last_telemetry_at = now
    for gw in db.query(FarmGateway).all():
        gw.last_heartbeat_at = now
    db.commit()


def main() -> None:
    if "--reset" in sys.argv and DEMO_DB_PATH.exists():
        DEMO_DB_PATH.unlink()

    engine = create_engine(
        f"sqlite:///{DEMO_DB_PATH}",
        connect_args={"check_same_thread": False},
        pool_pre_ping=True,
    )
    Base.metadata.create_all(bind=engine)
    configure_engine(engine)
    ensure_schema_migrations(engine)

    db = sessionmaker(bind=engine)()
    try:
        seed_database(db)
        refresh_demo_freshness(db)
    finally:
        db.close()
        engine.dispose()

    print(f"Isolated demo database ready at: {DEMO_DB_PATH}")


if __name__ == "__main__":
    main()
