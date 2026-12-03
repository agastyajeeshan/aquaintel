import os
import sys
import tempfile
from pathlib import Path
from dotenv import load_dotenv

# Automatically discover and load .env from current or parent directories
for candidate in [Path(".env"), Path("../.env"), Path(__file__).resolve().parent.parent / ".env", Path(__file__).resolve().parent.parent.parent / ".env"]:
    if candidate.exists():
        load_dotenv(candidate)
        break

class Settings:
    PROJECT_NAME: str = "AQUAINTEL - Smart Prawn Farm Automation"
    VERSION: str = "1.0.0"
    API_V1_STR: str = "/api"
    SECRET_KEY: str = os.getenv("SECRET_KEY", "aquaintel-super-secret-key-2026-production")
    ALGORITHM: str = "HS256"
    ACCESS_TOKEN_EXPIRE_MINUTES: int = 60 * 24 * 7  # 7 days
    
    # Check if running in automated test mode
    _is_test_env = (
        "pytest" in sys.modules
        or os.getenv("PYTEST_CURRENT_TEST") is not None
        or os.getenv("AQUAINTEL_TEST_MODE") == "1"
        or any("pytest" in arg for arg in sys.argv)
    )

    # Database: Defaults to local SQLite anchored to project root, or isolated temporary DB in test mode
    if _is_test_env and not os.getenv("ALLOW_REAL_DB_ACCESS"):
        _raw_db = os.getenv("DATABASE_URL", "")
        if not _raw_db or "aquaintel.db" in _raw_db:
            DATABASE_URL: str = f"sqlite:///{Path(tempfile.gettempdir()) / 'aquaintel_isolated_test_fallback.db'}"
        else:
            DATABASE_URL: str = _raw_db
    else:
        _raw_db = os.getenv("DATABASE_URL", "sqlite:///./aquaintel.db")
        DATABASE_URL: str = f"sqlite:///{Path(__file__).resolve().parent.parent.parent / 'aquaintel.db'}" if "sqlite:///." in _raw_db else _raw_db

    
    # 10 Hectare Farm Specifications
    FARM_TOTAL_HECTARES: float = 10.0
    TOTAL_PONDS: int = 10
    POND_SIZE_HA: float = 1.0  # 1 Hectare per pond
    
    # Water Quality Optimal Thresholds (Litopenaeus vannamei)
    THRESHOLDS = {
        "do": {"min": 4.0, "max": 8.5, "optimal_min": 5.0, "optimal_max": 7.5, "unit": "mg/L"},
        "ph": {"min": 7.5, "max": 8.5, "optimal_min": 7.8, "optimal_max": 8.3, "unit": "pH"},
        "temperature": {"min": 26.0, "max": 33.0, "optimal_min": 28.0, "optimal_max": 31.0, "unit": "°C"},
        "salinity": {"min": 10.0, "max": 30.0, "optimal_min": 15.0, "optimal_max": 25.0, "unit": "ppt"},
        "ammonia": {"min": 0.0, "max": 0.1, "optimal_min": 0.0, "optimal_max": 0.05, "unit": "mg/L"},
        "turbidity": {"min": 25.0, "max": 45.0, "optimal_min": 30.0, "optimal_max": 40.0, "unit": "cm (Secchi)"},
        "water_level": {"min": 1.0, "max": 1.6, "optimal_min": 1.2, "optimal_max": 1.4, "unit": "m"},
    }
    
    ENVIRONMENT: str = os.getenv("ENVIRONMENT", "development")
    DEMO_MODE: bool = os.getenv("DEMO_MODE", "false").lower() in ("true", "1", "yes")
    DEMO_FARM_ID: int = int(os.getenv("DEMO_FARM_ID", "999"))
    OFFLINE_SIMULATION: bool = False

    def __init__(self, **kwargs):
        for k, v in kwargs.items():
            setattr(self, k, v)
        if getattr(self, "ENVIRONMENT", "").lower() == "production" and getattr(self, "DEMO_MODE", False):
            raise RuntimeError(
                "CRITICAL SECURITY CONFIGURATION ERROR: DEMO_MODE cannot be enabled in a production environment. "
                "Deployments must enforce full authentication."
            )


settings = Settings()
