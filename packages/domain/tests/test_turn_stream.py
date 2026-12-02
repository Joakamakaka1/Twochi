"""The turn as it is written (TWO-71): what of a half-written text may reach the
caretaker, and the clips an emotion is read from before the answer is whole."""

from itertools import pairwise

from twochi_domain.turn import (
    Animation,
    Emotion,
    TurnFault,
    partial_faults,
    shown_text,
)


def test_only_whole_words_are_shown_the_last_one_may_still_grow() -> None:
    assert shown_text("Hola, ¿me haces tor") == "Hola, ¿me haces"
    assert shown_text("Hola") == ""
    assert shown_text("") == ""
    assert shown_text("Hola mundo ") == "Hola mundo"
    assert shown_text("Una línea\nsegunda lí") == "Una línea\nsegunda"


def test_what_is_shown_only_grows_as_the_text_does() -> None:
    text = "Qué ganas de verte, ¿me cuentas cómo te ha ido el día?"
    shown = [shown_text(text[:end]) for end in range(len(text) + 1)]

    assert all(later.startswith(earlier) for earlier, later in pairwise(shown))
    # The last word is held back until something follows it.
    assert shown_text(text) == "Qué ganas de verte, ¿me cuentas cómo te ha ido el"


def test_a_topic_the_pet_avoids_is_a_fault_of_the_half_written_text_too() -> None:
    avoided = ("Su despido",)

    assert TurnFault.AVOIDED_TOPIC in partial_faults(
        "Ay, lo de su despido", avoided=avoided, heard=()
    )
    # The caretaker brought it up themselves: repeating it is no leak.
    assert (
        partial_faults(
            "Ay, lo de su despido", avoided=avoided, heard=("Hablemos de su despido",)
        )
        == ()
    )


def test_a_text_not_written_yet_is_no_fault_but_an_overlong_one_is() -> None:
    assert partial_faults("", avoided=(), heard=()) == ()
    assert partial_faults("  ", avoided=(), heard=()) == ()
    assert TurnFault.TOO_LONG in partial_faults("a " * 300, avoided=(), heard=())


def test_a_style_sample_said_word_for_word_is_a_fault_before_the_answer_ends() -> None:
    sample = "hoy he ido al mercado y he comprado fresas para los dos"

    assert TurnFault.QUOTED_SAMPLE in partial_faults(
        f"Mira, {sample} jaja", avoided=(), heard=(), samples=(sample,)
    )


def test_no_emotion_or_clip_starts_another() -> None:
    # The voice's answer is read while it is written: a value complete in the text read
    # so far is the whole value only if no other one begins with it.
    for values in ({e.value for e in Emotion}, {a.value for a in Animation}):
        assert not any(a != b and b.startswith(a) for a in values for b in values), (
            values
        )
