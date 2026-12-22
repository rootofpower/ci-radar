"""Runtime configuration, read from `CI_RADAR_*` environment variables."""

from pydantic import Field, SecretStr
from pydantic_settings import BaseSettings, SettingsConfigDict


class DatabaseSettings(BaseSettings):
    """Settings every command that touches the database needs."""

    model_config = SettingsConfigDict(env_prefix="CI_RADAR_")

    # SecretStr keeps the password out of logs, tracebacks and repr().
    database_url: SecretStr


class ServerSettings(DatabaseSettings):
    """Settings for `ci-radar serve`. A missing secret stops startup: we fail closed."""

    webhook_secret: SecretStr = Field(min_length=16)


class WorkerSettings(DatabaseSettings):
    """Settings for `ci-radar worker`."""

    payload_retention_days: int = Field(default=14, ge=1)
    worker_poll_seconds: float = Field(default=1.0, gt=0)


class BackfillSettings(DatabaseSettings):
    """Settings for `ci-radar backfill`."""

    github_token: SecretStr = Field(min_length=1)
    github_api_url: str = "https://api.github.com"
