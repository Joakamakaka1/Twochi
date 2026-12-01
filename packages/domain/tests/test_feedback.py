"""What a person says of a pet's answer: the verdicts, and where it was heard."""

import pytest

from twochi_domain.chat import ChatMode
from twochi_domain.feedback import FeedbackSource, FeedbackVerdict, feedback_source


def test_the_source_of_a_mark_is_where_the_answer_was_heard() -> None:
    assert feedback_source(ChatMode.NORMAL) is FeedbackSource.CHAT
    assert feedback_source(ChatMode.MIRROR) is FeedbackSource.MIRROR


@pytest.mark.parametrize(
    ("verdict", "stored"),
    [(FeedbackVerdict.NOT_ME, "not_me"), (FeedbackVerdict.LOVE_IT, "love_it")],
)
def test_the_verdicts_are_stored_by_name(verdict: FeedbackVerdict, stored: str) -> None:
    # The `feedback.verdict` check of the migration lists exactly these.
    assert verdict.value == stored
    assert {v.value for v in FeedbackVerdict} == {"not_me", "love_it"}
