"""Composition: which voice the API starts with, from its settings (TWO-64).

The development voice answers only on a local machine without a key. Production is the
default, so a deployment that forgets the setting never gets it: the chat answers 503.
"""

import pytest
from pydantic import ValidationError

from twochi_agent.dev_voice import DevPetVoice, DevVoiceInProductionError
from twochi_api.wiring import ApiSettings, build_voice

URL = "https://example-project.supabase.co"


def test_production_is_the_default_and_never_gets_the_development_voice(
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    monkeypatch.delenv("TWOCHI_ENVIRONMENT", raising=False)

    settings = ApiSettings(supabase_url=URL)

    assert settings.environment == "production"
    assert build_voice(settings) is None


def test_a_local_machine_without_a_key_gets_the_development_voice() -> None:
    settings = ApiSettings(
        supabase_url=URL, environment="local", database_require_tls=False
    )

    assert isinstance(build_voice(settings), DevPetVoice)


def test_local_also_needs_the_local_database_to_get_the_development_voice() -> None:
    # A deployment that sets `local` by mistake still verifies Supabase's TLS.
    settings = ApiSettings(supabase_url=URL, environment="local")

    assert build_voice(settings) is None


def test_the_development_voice_cannot_start_in_production() -> None:
    with pytest.raises(DevVoiceInProductionError):
        DevPetVoice(environment="production")


def test_an_unknown_environment_stops_the_start() -> None:
    with pytest.raises(ValidationError):
        ApiSettings(supabase_url=URL, environment="staging")  # pyright: ignore[reportArgumentType]  # what a typo in the Lambda's settings would bring
