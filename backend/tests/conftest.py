import os
import sys
import shutil
import tempfile
from pathlib import Path
import pytest
from sqlalchemy import create_engine
from sqlalchemy.orm import sessionmaker

# 1. Enforce test mode flags before importing application code
os.environ["AQUAINTEL_TEST_MODE"] = "1"
os.environ["DEMO_MODE"] = "True"

# Set initial safe fallback DATABASE_URL to prevent any import-time touch of aquaintel.db
_session_tmp_dir = tempfile.mkdtemp(prefix="aquaintel_pytest_session_")
_bootstrap_db_path = Path(_session_tmp_dir) / "bootstrap.db"
os.environ["DATABASE_URL"] = f"sqlite:///{_bootstrap_db_path}"

# Import app modules after setting test environment
from app.config import settings
settings.DATABASE_URL = f"sqlite:///{_bootstrap_db_path}"

from app.database import engine, Base, SessionLocal, get_db, ensure_schema_migrations, configure_engine, dispose_engine
from app.seed_data import seed_database
from app.main import app

# Create and seed a pristine template database once per test session
_template_db_path = Path(_session_tmp_dir) / "template.db"
_template_engine = create_engine(
    f"sqlite:///{_template_db_path}",
    connect_args={"check_same_thread": False},
    pool_pre_ping=True
)

Base.metadata.create_all(bind=_template_engine)
configure_engine(_template_engine)
ensure_schema_migrations(_template_engine)

_seed_session = sessionmaker(bind=_template_engine)()
try:
    seed_database(_seed_session)
finally:
    _seed_session.close()

_template_engine.dispose()

def pytest_sessionfinish(session, exitstatus):
    """Cleanup session temporary directory and dispose active engine pools."""
    try:
        dispose_engine()
        _template_engine.dispose()
    except Exception:
        pass
    try:
        shutil.rmtree(_session_tmp_dir, ignore_errors=True)
    except Exception:
        pass

@pytest.fixture(autouse=True)
def isolated_test_db(tmp_path):
    """
    Per-test isolated SQLite database fixture.
    1. Copies the pre-seeded template database into a fresh pytest tmp_path.
    2. Points SessionLocal and app.database.engine directly to this test's genuine Engine.
    3. Overrides the FastAPI get_db dependency.
    4. Automatically disposes the engine and cleans up after the test finishes.
    """
    test_db_file = tmp_path / "isolated_test.db"
    shutil.copyfile(_template_db_path, test_db_file)
    
    test_db_url = f"sqlite:///{test_db_file}"
    test_engine = create_engine(
        test_db_url,
        connect_args={"check_same_thread": False},
        pool_pre_ping=True
    )
    
    # Bind sessionmaker and application engine directly to this isolated Engine
    configure_engine(test_engine)
    settings.DATABASE_URL = test_db_url

    # FastAPI dependency override
    def override_get_db():
        db = SessionLocal()
        try:
            yield db
        finally:
            db.close()

    app.dependency_overrides[get_db] = override_get_db

    yield test_engine

    # Teardown
    app.dependency_overrides.pop(get_db, None)
    test_engine.dispose()
    configure_engine(_template_engine)
