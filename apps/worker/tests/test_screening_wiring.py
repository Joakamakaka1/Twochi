"""The worker screens what people say only when it is told to (TWO-73): the first real
call to Bedrock, and the permission it needs, are TWO-78's, so until then the worker
runs, folds and extracts without calling anyone."""

import pytest

from twochi_guardrails.bedrock import BedrockInputScreen
from twochi_worker.wiring import WorkerSettings, build_screen


def test_the_worker_screens_nothing_unless_it_is_enabled(
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    monkeypatch.delenv("TWOCHI_SCREENING_ENABLED", raising=False)

    settings = WorkerSettings()

    assert settings.screening_enabled is False
    assert build_screen(settings) is None


def test_an_enabled_worker_screens_through_bedrock_in_stockholm(
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    monkeypatch.setenv("TWOCHI_SCREENING_ENABLED", "true")
    monkeypatch.setenv("AWS_ACCESS_KEY_ID", "test")
    monkeypatch.setenv("AWS_SECRET_ACCESS_KEY", "test")

    screen = build_screen(WorkerSettings())

    assert isinstance(screen, BedrockInputScreen)
