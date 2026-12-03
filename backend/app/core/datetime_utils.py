from datetime import datetime, timezone, date
from typing import Optional, Union, Any
import re
from sqlalchemy.types import TypeDecorator, DateTime


def utc_now() -> datetime:
    """Returns the current timezone-aware UTC timestamp."""
    return datetime.now(timezone.utc)


def ensure_utc(dt_val: Optional[Union[datetime, date, str, Any]]) -> Optional[datetime]:
    """
    Safely normalizes any datetime representation to a timezone-aware UTC datetime.
    - If None, returns None.
    - If already aware datetime, converts to UTC via .astimezone(timezone.utc).
    - If naive datetime, attaches timezone.utc (assumes UTC baseline).
    - If date (not datetime), converts to midnight UTC.
    - If ISO string, parses and attaches/converts to UTC.
    - If invalid or unparseable, raises ValueError.
    """
    if dt_val is None:
        return None

    if isinstance(dt_val, str):
        # Strip trailing Z and parse ISO
        clean_str = dt_val.strip()
        if clean_str.endswith("Z"):
            clean_str = clean_str[:-1] + "+00:00"
        try:
            parsed = datetime.fromisoformat(clean_str)
            if parsed.tzinfo is None:
                return parsed.replace(tzinfo=timezone.utc)
            return parsed.astimezone(timezone.utc)
        except (ValueError, TypeError) as exc:
            raise ValueError(f"Cannot parse datetime string '{dt_val}': {exc}") from exc

    if isinstance(dt_val, datetime):
        if dt_val.tzinfo is None:
            return dt_val.replace(tzinfo=timezone.utc)
        return dt_val.astimezone(timezone.utc)

    if isinstance(dt_val, date):
        return datetime.combine(dt_val, datetime.min.time(), tzinfo=timezone.utc)

    raise ValueError(f"Unsupported datetime value type: {type(dt_val).__name__}")


class UTCDateTime(TypeDecorator):
    """
    SQLAlchemy TypeDecorator providing transparent timezone-aware UTC datetime handling.
    - On write: Converts any timezone-aware datetime to UTC, or attaches UTC if naive.
      For SQLite dialects, stores as naive ISO format string for native compatibility.
    - On read: Ensures that fetched datetimes always have tzinfo=timezone.utc attached,
      preventing runtime TypeError when participating in arithmetic with aware UTC datetimes.
    - Preserves 100% binary compatibility with existing SQLite DATETIME columns.
    """
    impl = DateTime
    cache_ok = True

    def process_bind_param(self, value: Optional[Any], dialect: Any) -> Optional[datetime]:
        if value is None:
            return None
        if not isinstance(value, datetime):
            if isinstance(value, str):
                value = ensure_utc(value)
            elif isinstance(value, date):
                value = datetime.combine(value, datetime.min.time(), tzinfo=timezone.utc)
            else:
                raise TypeError(f"Expected datetime, got {type(value).__name__}")

        if value.tzinfo is None:
            value = value.replace(tzinfo=timezone.utc)
        else:
            value = value.astimezone(timezone.utc)

        # For SQLite, the driver natively works with naive UTC timestamps
        if dialect.name == "sqlite":
            return value.replace(tzinfo=None)
        return value

    def process_result_value(self, value: Optional[Any], dialect: Any) -> Optional[datetime]:
        if value is None:
            return None
        if not isinstance(value, datetime):
            if isinstance(value, str):
                return ensure_utc(value)
            return value

        if value.tzinfo is None:
            return value.replace(tzinfo=timezone.utc)
        return value.astimezone(timezone.utc)


def sanitize_for_log(message: Any) -> str:
    """
    Sanitizes log messages by masking sensitive parameters, credentials, tokens,
    quoted JSON attributes, database URI connection strings, hardware keys,
    and absolute system file paths.
    Prevents credentials and private infrastructure paths from leaking into protected logs.
    """
    if message is None:
        return ""
    text = str(message)

    # 1. Redact JWT tokens and Bearer tokens
    text = re.sub(r"Bearer\s+[A-Za-z0-9\-_\.]+", "Bearer [REDACTED_TOKEN]", text, flags=re.IGNORECASE)
    text = re.sub(r"eyJ[A-Za-z0-9\-_\.]+\.[A-Za-z0-9\-_\.]+\.[A-Za-z0-9\-_\.]+", "[REDACTED_JWT]", text)

    # 2. Redact URI connection strings: protocol://user:pass@host/db or protocol://:pass@host/db
    text = re.sub(r"([a-zA-Z][a-zA-Z0-9\+\.\-]*://)([^:/@]+:)?([^@]+)@", r"\1\2[REDACTED]@", text)

    # 3. Redact password, secret, api_key, device_key, root_key with optional quotes (JSON/assignments)
    sensitive_keys = r"password|passwd|secret|api_key|client_secret|device_key|root_key"
    text = re.sub(rf"([\"\']?(?:{sensitive_keys})[\"\']?\s*[:=]\s*)[\"\'][^\"\'\n]+[\"\']", r'\1"[REDACTED]"', text, flags=re.IGNORECASE)
    text = re.sub(rf"([\"\']?(?:{sensitive_keys})[\"\']?\s*[:=]\s*)([^\s,;}}]+)", r'\1"[REDACTED]"', text, flags=re.IGNORECASE)

    # 4. Redact SQL parameter tuples containing sensitive keyword patterns
    text = re.sub(r"(\[parameters:\s*\(.*?(?:admin|password|secret|token|key).*?\))", "[parameters: ([REDACTED_PARAMS])]", text, flags=re.IGNORECASE)

    # 5. Redact local file system paths (e.g., /Users/... or /home/... or C:\...)
    text = re.sub(r"(/[a-zA-Z0-9_\-\.]+)+/([a-zA-Z0-9_\-\.]+\.[a-zA-Z0-9]+)", "[INTERNAL_PATH]/\\2", text)

    return text
