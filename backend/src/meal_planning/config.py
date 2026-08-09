"""Application configuration loaded from environment variables."""

from __future__ import annotations

from functools import lru_cache
from pathlib import Path

from pydantic import Field, field_validator
from pydantic_settings import BaseSettings, SettingsConfigDict

# backend/src/meal_planning/config.py → parents[2] == backend/
BACKEND_ROOT = Path(__file__).resolve().parents[2]
REPO_ROOT = BACKEND_ROOT.parent
DEFAULT_DATA_DIR = BACKEND_ROOT / ".data"


def resolve_data_dir(value: str | Path | None = None) -> Path:
    """Resolve the runtime data directory independent of process cwd.

    - Unset / empty → ``<repo>/backend/.data``
    - Absolute path → used as-is
    - Path starting with ``backend/`` → resolved from the repository root
    - Other relative paths → resolved from the backend package root
      (so ``.data`` and running from ``backend/`` both land on ``backend/.data``)
    """
    if value is None or value == "":
        return DEFAULT_DATA_DIR

    path = Path(value).expanduser()
    if path.is_absolute():
        return path

    parts = path.parts
    if parts and parts[0] == "backend":
        return (REPO_ROOT / path).resolve()

    return (BACKEND_ROOT / path).resolve()


class Settings(BaseSettings):
    """Runtime settings for Phase 0 and later stages."""

    model_config = SettingsConfigDict(
        env_file=(".env", "../.env", "../../.env"),
        env_file_encoding="utf-8",
        extra="ignore",
    )

    kroger_client_id: str = Field(default="", alias="KROGER_CLIENT_ID")
    kroger_client_secret: str = Field(default="", alias="KROGER_CLIENT_SECRET")
    kroger_redirect_uri: str = Field(
        default="http://localhost:8765/oauth/callback",
        alias="KROGER_REDIRECT_URI",
    )
    kroger_api_base_url: str = Field(
        default="https://api.kroger.com",
        alias="KROGER_API_BASE_URL",
    )
    kroger_default_zip: str = Field(default="45202", alias="KROGER_DEFAULT_ZIP")

    spike_host: str = Field(default="127.0.0.1", alias="SPIKE_HOST")
    spike_port: int = Field(default=8765, alias="SPIKE_PORT")

    # Default is absolute (backend/.data); see resolve_data_dir for relative env values.
    data_dir: Path = Field(default_factory=lambda: DEFAULT_DATA_DIR, alias="MEAL_PLANNING_DATA_DIR")

    # Public API scopes used by this app
    kroger_client_scope: str = "product.compact"
    kroger_user_scopes: str = "cart.basic:write profile.compact product.compact"

    # OAuth pending-state lifetime (PKCE verifier on disk)
    oauth_state_ttl_seconds: int = Field(default=600, alias="OAUTH_STATE_TTL_SECONDS")

    @field_validator("data_dir", mode="before")
    @classmethod
    def _resolve_data_dir(cls, value: str | Path | None) -> Path:
        return resolve_data_dir(value)

    def ensure_data_dir(self) -> Path:
        self.data_dir.mkdir(parents=True, exist_ok=True)
        return self.data_dir

    def credentials_configured(self) -> bool:
        return bool(self.kroger_client_id and self.kroger_client_secret)

    def missing_credentials(self) -> list[str]:
        missing: list[str] = []
        if not self.kroger_client_id:
            missing.append("KROGER_CLIENT_ID")
        if not self.kroger_client_secret:
            missing.append("KROGER_CLIENT_SECRET")
        return missing


@lru_cache
def get_settings() -> Settings:
    return Settings()
