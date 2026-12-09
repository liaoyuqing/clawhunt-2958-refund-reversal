"""Runtime configuration. Every value comes from the environment only.

No secret, DSN or threshold is hard-coded as a default that could leak into the
repository: defaults below are non-sensitive numeric policy values that the
deployment may override.
"""

from __future__ import annotations

import os
from dataclasses import dataclass


def _env_int(name: str, default: int) -> int:
    raw = os.environ.get(name)
    if raw is None or raw.strip() == "":
        return default
    return int(raw)


def _env_bool(name: str, default: bool) -> bool:
    raw = os.environ.get(name)
    if raw is None or raw.strip() == "":
        return default
    return raw.strip().lower() in {"1", "true", "yes", "on"}


@dataclass(frozen=True)
class Settings:
    """Process settings resolved from environment variables."""

    database_url: str
    app_env: str
    default_clawback_days: int
    default_accrual_rate_bps: int
    auto_create_tables: bool

    @property
    def is_sqlite(self) -> bool:
        return self.database_url.startswith("sqlite")


def load_settings() -> Settings:
    """Read settings from the environment on demand (never cached globally)."""

    return Settings(
        # REF_DATABASE_URL wins; DATABASE_URL is the platform-wide fallback.
        database_url=os.environ.get("REF_DATABASE_URL")
        or os.environ.get("DATABASE_URL")
        or "sqlite+pysqlite:///:memory:",
        app_env=os.environ.get("REF_APP_ENV", "dev"),
        default_clawback_days=_env_int("REF_DEFAULT_CLAWBACK_DAYS", 90),
        default_accrual_rate_bps=_env_int("REF_ACCRUAL_RATE_BPS", 10000),
        auto_create_tables=_env_bool("REF_AUTO_CREATE_TABLES", False),
    )
