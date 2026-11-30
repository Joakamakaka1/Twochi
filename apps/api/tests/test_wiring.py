"""Composition: which voice the API starts with, from its settings (TWO-64, TWO-65).

With Anthropic's key, the real voice. The development voice answers only on a local
machine without a key. Production is the default, so a deployment that forgets the
setting never gets it: without a key, the chat answers 503.
"""

import pytest
from pydantic import ValidationError

from twochi_agent.dev_voice import DevPetVoice, DevVoiceInProductionError
from twochi_agent.pydantic_ai_voice import PydanticAiPetVoice
from twochi_api.wiring import ApiSettings, SystemClock, build_voice

URL = "https://example-project.supabase.co"
CLOCK = SystemClock()


@pytest.fixture(autouse=True)
def no_key(monkeypatch: pytest.MonkeyPatch) -> None:
    """No test sees a key from the machine it runs on."""
    monkeypatch.delenv("ANTHROPIC_API_KEY", raising=False)


def test_production_is_the_default_and_never_gets_the_development_voice(
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    monkeypatch.delenv("TWOCHI_ENVIRONMENT", raising=False)

    settings = ApiSettings(supabase_url=URL)

    assert settings.environment == "production"
    assert build_voice(settings, CLOCK) is None


def test_a_local_machine_without_a_key_gets_the_development_voice() -> None:
    settings = ApiSettings(
        supabase_url=URL, environment="local", database_require_tls=False
    )

    assert isinstance(build_voice(settings, CLOCK), DevPetVoice)


def test_local_also_needs_the_local_database_to_get_the_development_voice() -> None:
    # A deployment that sets `local` by mistake still verifies Supabase's TLS.
    settings = ApiSettings(supabase_url=URL, environment="local")

    assert build_voice(settings, CLOCK) is None


def test_the_development_voice_cannot_start_in_production() -> None:
    with pytest.raises(DevVoiceInProductionError):
        DevPetVoice(environment="production")


def test_an_unknown_environment_stops_the_start() -> None:
    with pytest.raises(ValidationError):
        ApiSettings(supabase_url=URL, environment="staging")  # pyright: ignore[reportArgumentType]  # what a typo in the Lambda's settings would bring


@pytest.mark.parametrize("environment", ["local", "production"])
def test_with_anthropics_key_the_pet_talks_with_the_real_voice(
    monkeypatch: pytest.MonkeyPatch, environment: str
) -> None:
    monkeypatch.setenv("ANTHROPIC_API_KEY", "test-key")
    settings = ApiSettings(
        supabase_url=URL,
        environment=environment,  # pyright: ignore[reportArgumentType]
        database_require_tls=environment == "production",
    )

    assert isinstance(build_voice(settings, CLOCK), PydanticAiPetVoice)


def test_a_blank_key_counts_as_none(monkeypatch: pytest.MonkeyPatch) -> None:
    monkeypatch.setenv("ANTHROPIC_API_KEY", "  ")
    settings = ApiSettings(
        supabase_url=URL, environment="local", database_require_tls=False
    )

    assert isinstance(build_voice(settings, CLOCK), DevPetVoice)


def test_the_key_never_shows_in_the_settings(monkeypatch: pytest.MonkeyPatch) -> None:
    monkeypatch.setenv("ANTHROPIC_API_KEY", "sk-test-not-for-logs")

    settings = ApiSettings(supabase_url=URL)

    assert "sk-test-not-for-logs" not in repr(settings)
    assert "sk-test-not-for-logs" not in str(settings.model_dump())
