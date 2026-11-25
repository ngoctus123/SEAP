"""Centralized SEAP application settings.

Environment variables use the SEAP_ prefix. APP_ENV and DATABASE_URL are
supported as legacy fallbacks when their SEAP_ counterparts are absent.
"""
from __future__ import annotations

from functools import lru_cache
from pathlib import Path
from typing import Optional

from pydantic import model_validator
from pydantic_settings import BaseSettings, SettingsConfigDict

from seap.auth.jwt_verifier import IssuerConfig


class SeapSettings(BaseSettings):
    model_config = SettingsConfigDict(
        env_prefix="SEAP_",
        case_sensitive=False,
        extra="ignore",
    )

    env: str = "development"
    database_url: str = (
        "postgresql://seap_app_user:seap_app_dev_password_only@"
        "127.0.0.1:5432/seap_test"
    )
    storage_root: Path = Path("data/seap_store")
    jwt_secret: str = "dev-only-change-in-production-32bytes!"
    jwt_algorithm: str = "HS256"
    jwt_issuer: str = "seap-dev-auth"
    jwt_audience: str = "seap-api"
    enable_dev_auth: bool = True
    redis_url: str = "redis://127.0.0.1:6379/0"
    rabbitmq_url: str = "amqp://guest:guest@127.0.0.1:5672//"
    groq_api_key: Optional[str] = None
    enable_pronunciation_prototype: bool = False
    inline_pipeline_execution: bool = False
    lease_ttl_seconds: int = 120
    max_upload_bytes: int = 104857600
    pg_search_path: Optional[str] = None
    default_rubric_key: str = "seap_vi_it_presentation_exp_v1"
    default_rubric_revision: int = 1

    @model_validator(mode="before")
    @classmethod
    def apply_legacy_environment_fallbacks(cls, values):
        """Use legacy environment names only when SEAP_* values are absent."""
        if not isinstance(values, dict):
            return values
        normalized = dict(values)
        if "env" not in normalized and "SEAP_ENV" not in normalized:
            import os

            if "APP_ENV" in os.environ:
                normalized["env"] = os.environ["APP_ENV"]
        if "database_url" not in normalized and "SEAP_DATABASE_URL" not in normalized:
            import os

            if "DATABASE_URL" in os.environ:
                normalized["database_url"] = os.environ["DATABASE_URL"]
        return normalized

    @property
    def psycopg2_dsn(self) -> str:
        """Return a psycopg2-compatible PostgreSQL DSN."""
        dsn = self.database_url
        for driver_scheme in ("postgresql+psycopg2://", "postgresql+asyncpg://"):
            if dsn.startswith(driver_scheme):
                return "postgresql://" + dsn[len(driver_scheme):]
        return dsn

    @property
    def is_dev_auth_allowed(self) -> bool:
        return self.enable_dev_auth and self.env.lower() in {
            "development",
            "dev",
            "test",
        }

    def build_issuer_config(self) -> IssuerConfig:
        return IssuerConfig(
            issuer=self.jwt_issuer,
            public_key_or_secret=self.jwt_secret,
            allowed_algorithms=[self.jwt_algorithm],
            expected_audience=self.jwt_audience,
        )


@lru_cache(maxsize=1)
def get_settings() -> SeapSettings:
    """Return the process-cached application settings."""
    return SeapSettings()
