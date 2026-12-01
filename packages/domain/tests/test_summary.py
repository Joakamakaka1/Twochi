"""When a conversation folds its oldest messages into the rolling summary, and what a
usable summary is (GLOSSARY.md, «Resumen de sesión»)."""

import pytest

from twochi_domain.chat import (
    FOLD_SIZE,
    HISTORY_LIMIT,
    SUMMARY_MAX_LENGTH,
    UNSUMMARIZED_LIMIT,
    fold_size,
    usable_summary,
)


@pytest.mark.parametrize("unsummarized", [0, 1, 6, 12])
def test_up_to_twelve_unsummarized_messages_fold_nothing(unsummarized: int) -> None:
    assert fold_size(unsummarized) == 0


@pytest.mark.parametrize("unsummarized", [13, 14, 40])
def test_past_twelve_the_six_oldest_fold(unsummarized: int) -> None:
    assert fold_size(unsummarized) == 6


def test_after_a_fold_the_prompt_keeps_between_six_and_twelve_messages() -> None:
    # The fold leaves at least seven, and the prompt never shows more than twelve.
    assert UNSUMMARIZED_LIMIT + 1 - FOLD_SIZE >= 6
    assert HISTORY_LIMIT == UNSUMMARIZED_LIMIT == 12


def test_a_summary_is_usable_when_it_says_something_and_is_not_too_long() -> None:
    assert usable_summary("Le contó que tiene un examen el jueves.")
    assert usable_summary("x" * SUMMARY_MAX_LENGTH)
    assert not usable_summary("")
    assert not usable_summary("  \n  ")
    assert not usable_summary("x" * (SUMMARY_MAX_LENGTH + 1))
