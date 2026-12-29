from __future__ import annotations

import pytest
from pydantic import ValidationError

from intake.config import (
    DEFAULT_CHAT_URL,
    DEFAULT_MODEL,
    DEFAULT_USAGE_URL,
    Settings,
    get_settings,
)


def _clear_env(monkeypatch: pytest.MonkeyPatch) -> None:
    for name in Settings.model_fields:
        monkeypatch.delenv(name.upper(), raising=False)


def test_defaults_match_spec(monkeypatch: pytest.MonkeyPatch) -> None:
    _clear_env(monkeypatch)
    s = Settings(_env_file=None)
    assert s.api_key is None
    assert s.intake_model == DEFAULT_MODEL == "deepseek-v4.1-flash"
    assert s.intake_chat_url == DEFAULT_CHAT_URL == "https://opencode.ai/zen/go/v1/chat/completions"
    assert s.intake_usage_url == DEFAULT_USAGE_URL == "https://opencode.ai/zen/go/v1/usage"
    assert s.intake_max_output_tokens == 1200
    assert s.intake_request_timeout_s == 60
    assert s.intake_ocr_langs == "deu+eng"
    assert s.intake_max_calls_per_run == 300
    assert s.intake_max_allowance_per_run == 0.05
    assert s.intake_demo_enabled is False
    assert s.demo_key is None
    assert s.intake_demo_daily_cap == 200
    assert s.next_public_demo_api_url is None


def test_env_overrides(monkeypatch: pytest.MonkeyPatch) -> None:
    _clear_env(monkeypatch)
    monkeypatch.setenv("OPENCODE_API_KEY", "sk-test-123")
    monkeypatch.setenv("INTAKE_MODEL", "some-model")
    monkeypatch.setenv("INTAKE_MAX_OUTPUT_TOKENS", "900")
    monkeypatch.setenv("INTAKE_REQUEST_TIMEOUT_S", "12.5")
    monkeypatch.setenv("INTAKE_MAX_CALLS_PER_RUN", "7")
    monkeypatch.setenv("INTAKE_MAX_ALLOWANCE_PER_RUN", "0.02")
    monkeypatch.setenv("INTAKE_DEMO_ENABLED", "true")
    monkeypatch.setenv("INTAKE_DEMO_KEY", "demo-secret")
    monkeypatch.setenv("INTAKE_DEMO_DAILY_CAP", "5")
    monkeypatch.setenv("NEXT_PUBLIC_DEMO_API_URL", "https://demo.example.workers.dev")
    s = Settings(_env_file=None)
    assert s.api_key == "sk-test-123"
    assert s.intake_model == "some-model"
    assert s.intake_max_output_tokens == 900
    assert s.intake_request_timeout_s == 12.5
    assert s.intake_max_calls_per_run == 7
    assert s.intake_max_allowance_per_run == 0.02
    assert s.intake_demo_enabled is True
    assert s.demo_key == "demo-secret"
    assert s.intake_demo_daily_cap == 5
    assert s.next_public_demo_api_url == "https://demo.example.workers.dev"


def test_dotenv_loading_and_empty_values_ignored(
    monkeypatch: pytest.MonkeyPatch, tmp_path
) -> None:
    _clear_env(monkeypatch)
    env_file = tmp_path / ".env"
    env_file.write_text(
        "OPENCODE_API_KEY=sk-from-dotenv\n"
        "INTAKE_MODEL=\n"
        "INTAKE_DEMO_KEY=\n"
        "NEXT_PUBLIC_DEMO_API_URL=\n"
        "UNRELATED_VAR=ignored\n",
        encoding="utf-8",
    )
    s = Settings(_env_file=env_file)
    assert s.api_key == "sk-from-dotenv"
    assert s.intake_model == DEFAULT_MODEL
    assert s.demo_key is None
    assert s.next_public_demo_api_url is None


def test_blank_env_secret_is_none(monkeypatch: pytest.MonkeyPatch) -> None:
    _clear_env(monkeypatch)
    monkeypatch.setenv("OPENCODE_API_KEY", "   ")
    monkeypatch.setenv("INTAKE_DEMO_KEY", "")
    s = Settings(_env_file=None)
    assert s.api_key is None
    assert s.demo_key is None


def test_secrets_are_not_exposed_in_repr(monkeypatch: pytest.MonkeyPatch) -> None:
    _clear_env(monkeypatch)
    monkeypatch.setenv("OPENCODE_API_KEY", "sk-super-secret")
    s = Settings(_env_file=None)
    assert "sk-super-secret" not in repr(s)
    assert "sk-super-secret" not in str(s)
    assert s.api_key == "sk-super-secret"


def test_invalid_values_are_rejected(monkeypatch: pytest.MonkeyPatch) -> None:
    _clear_env(monkeypatch)
    monkeypatch.setenv("INTAKE_MAX_OUTPUT_TOKENS", "0")
    with pytest.raises(ValidationError):
        Settings(_env_file=None)


def test_get_settings_is_cached(monkeypatch: pytest.MonkeyPatch) -> None:
    _clear_env(monkeypatch)
    get_settings.cache_clear()
    try:
        assert get_settings() is get_settings()
    finally:
        get_settings.cache_clear()
