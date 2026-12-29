"""Runtime configuration from environment variables and an optional ``.env``."""

from __future__ import annotations

from functools import lru_cache

from pydantic import Field, SecretStr, field_validator
from pydantic_settings import BaseSettings, SettingsConfigDict

DEFAULT_CHAT_URL = "https://opencode.ai/zen/go/v1/chat/completions"
DEFAULT_USAGE_URL = "https://opencode.ai/zen/go/v1/usage"
DEFAULT_MODEL = "deepseek-v4.1-flash"


class Settings(BaseSettings):
    """Environment-driven settings.

    Field names map case-insensitively to environment variables, e.g.
    ``intake_model`` <- ``INTAKE_MODEL``. Empty values are treated as unset.
    Secrets are wrapped in ``SecretStr`` so they never appear in ``repr``.
    """

    model_config = SettingsConfigDict(
        env_file=".env",
        env_file_encoding="utf-8",
        env_ignore_empty=True,
        extra="ignore",
        case_sensitive=False,
    )

    # OpenCode Go (server-side only)
    opencode_api_key: SecretStr | None = None
    intake_model: str = DEFAULT_MODEL
    intake_chat_url: str = DEFAULT_CHAT_URL
    intake_usage_url: str = DEFAULT_USAGE_URL
    intake_max_output_tokens: int = Field(default=3000, gt=0)
    intake_request_timeout_s: float = Field(default=60.0, gt=0)
    # Tesseract languages for scan/noisy OCR (works for DE and EN documents;
    # EN docs contain German proper names/addresses, so deu+eng stays the default).
    intake_ocr_langs: str = "deu+eng"

    # Spend guard per CLI run
    intake_max_calls_per_run: int = Field(default=300, gt=0)
    intake_max_allowance_per_run: float = Field(default=0.05, ge=0)

    # Demo (M4/M5)
    intake_demo_enabled: bool = False
    intake_demo_key: SecretStr | None = None
    intake_demo_daily_cap: int = Field(default=200, gt=0)
    next_public_demo_api_url: str | None = None

    @field_validator("opencode_api_key", "intake_demo_key", mode="before")
    @classmethod
    def _blank_secret_is_none(cls, value: object) -> object:
        if isinstance(value, str) and not value.strip():
            return None
        return value

    @field_validator("next_public_demo_api_url", mode="before")
    @classmethod
    def _blank_url_is_none(cls, value: object) -> object:
        if isinstance(value, str) and not value.strip():
            return None
        return value

    @property
    def api_key(self) -> str | None:
        """Plain OpenCode API key for the HTTP client, or ``None`` when unset."""
        if self.opencode_api_key is None:
            return None
        value = self.opencode_api_key.get_secret_value().strip()
        return value or None

    @property
    def demo_key(self) -> str | None:
        """Plain demo key (Worker -> route), or ``None`` when unset."""
        if self.intake_demo_key is None:
            return None
        value = self.intake_demo_key.get_secret_value().strip()
        return value or None


@lru_cache(maxsize=1)
def get_settings() -> Settings:
    """Cached settings for CLI entry points."""
    return Settings()
