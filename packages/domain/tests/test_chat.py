"""The chat's rules: who talks to a pet and in which mode, how long a conversation stays
open, when a claimed message counts as lost, and the turn's single list of clips."""

from datetime import UTC, datetime, timedelta
from uuid import UUID

import pytest
from twochi_domain.chat import (
    CLAIM_TIMEOUT,
    CONVERSATION_IDLE,
    TURN_BUDGET,
    ChatMode,
    chat_mode,
    claim_stale,
    conversation_open,
)
from twochi_domain.turn import EMOTION_CLIPS, Animation, Emotion

from twochi_domain.ids import UserId
from twochi_domain.persona import PetPeople

T0 = datetime(2026, 11, 28, 12, 0, tzinfo=UTC)
ALICE = UserId(UUID("00000000-0000-4000-8000-00000000000a"))
BRUNO = UserId(UUID("00000000-0000-4000-8000-00000000000b"))
STRANGER = UserId(UUID("00000000-0000-4000-8000-00000000000c"))
# The pet that represents Alice, cared for by Bruno.
ALIS_PEOPLE = PetPeople(represents_user_id=ALICE, caretaker_user_id=BRUNO)


def test_the_caretaker_talks_to_the_pet_in_normal_mode() -> None:
    assert chat_mode(ALIS_PEOPLE, BRUNO) is ChatMode.NORMAL


def test_the_person_a_pet_represents_talks_to_it_as_a_mirror() -> None:
    assert chat_mode(ALIS_PEOPLE, ALICE) is ChatMode.MIRROR


def test_anyone_else_has_no_chat_with_the_pet() -> None:
    assert chat_mode(ALIS_PEOPLE, STRANGER) is None


@pytest.mark.parametrize(
    ("idle", "open_"),
    [
        (timedelta(0), True),
        (CONVERSATION_IDLE, True),
        (CONVERSATION_IDLE + timedelta(seconds=1), False),
    ],
)
def test_a_conversation_stays_open_up_to_twenty_minutes_without_activity(
    idle: timedelta, *, open_: bool
) -> None:
    assert timedelta(minutes=20) == CONVERSATION_IDLE
    assert conversation_open(T0, T0 + idle) is open_


@pytest.mark.parametrize(
    ("age", "stale"),
    [
        (TURN_BUDGET, False),
        (CLAIM_TIMEOUT, False),
        (CLAIM_TIMEOUT + timedelta(seconds=1), True),
    ],
)
def test_a_pending_message_counts_as_lost_only_well_past_the_turns_budget(
    age: timedelta, *, stale: bool
) -> None:
    assert CLAIM_TIMEOUT > TURN_BUDGET
    assert claim_stale(T0, T0 + age) is stale


def test_every_emotion_has_a_clip_of_the_single_list() -> None:
    assert set(EMOTION_CLIPS) == set(Emotion)
    assert all(isinstance(clip, Animation) for clip in EMOTION_CLIPS.values())


def test_the_clips_are_the_ones_the_scene_animates() -> None:
    assert [a.value for a in Animation] == [
        "idle",
        "happy",
        "sad",
        "eat",
        "sleep",
        "angry",
        "surprised",
    ]
