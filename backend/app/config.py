import os
import sys
import tempfile
from pathlib import Path
from secrets import token_urlsafe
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
    SECRET_KEY: str = os.getenv("SECRET_KEY") or token_urlsafe(48)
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
    HOSTED_DEMO: bool = os.getenv("AQUAINTEL_HOSTED_DEMO") == "1"
    HOSTED_DEMO_PASSWORD: str = os.getenv("AQUAINTEL_HOSTED_DEMO_PASSWORD", "")
    FRONTEND_ORIGINS: list[str] = [
        origin.strip().rstrip("/") for origin in os.getenv("AQUAINTEL_FRONTEND_ORIGINS", "").split(",")
        if origin.strip()
    ]

    @property
    def is_production(self) -> bool:
        return self.ENVIRONMENT.strip().lower() == "production"

    def __init__(self, **kwargs):
        for k, v in kwargs.items():
            setattr(self, k, v)
        if self.is_production and self.DEMO_MODE:
            raise RuntimeError(
                "CRITICAL SECURITY CONFIGURATION ERROR: DEMO_MODE cannot be enabled in a production environment. "
                "Deployments must enforce full authentication."
            )
        if self.is_production:
            supplied_secret = kwargs.get("SECRET_KEY", os.getenv("SECRET_KEY", ""))
            if len(supplied_secret.strip()) < 32 or supplied_secret.lower().startswith(("aquaintel-", "change-me")):
                raise RuntimeError("Production requires an explicitly configured random SECRET_KEY of at least 32 characters.")
        if self.HOSTED_DEMO:
            if not self.is_production or not 16 <= len(self.HOSTED_DEMO_PASSWORD.encode()) <= 72:
                raise RuntimeError("Hosted demo requires production mode and a 16–72 byte faculty password.")
            for scheme in ("postgres://", "postgresql://"):
                if self.DATABASE_URL.startswith(scheme):
                    self.DATABASE_URL = "postgresql+psycopg://" + self.DATABASE_URL.removeprefix(scheme)
                    break
            if not self.DATABASE_URL.startswith("postgresql+psycopg://"):
                raise RuntimeError("Hosted demo requires a separate PostgreSQL database.")
            if any(not origin.startswith("https://") or "*" in origin for origin in self.FRONTEND_ORIGINS):
                raise RuntimeError("Hosted demo frontend origins must be explicit HTTPS origins.")


settings = Settings()
