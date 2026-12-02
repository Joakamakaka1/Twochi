"""The turn as it is written (TWO-71): what of a half-written text may reach the
caretaker, and the clips an emotion is read from before the answer is whole."""

from itertools import pairwise

from twochi_domain.turn import (
    HELD_WORDS,
    Animation,
    Emotion,
    TurnFault,
    held_words,
    partial_faults,
    shown_text,
    whole_words,
)


def test_only_whole_words_are_checked_the_last_one_may_still_grow() -> None:
    assert whole_words("Hola, ¿me haces tor") == "Hola, ¿me haces"
    assert whole_words("Hola") == ""
    assert whole_words("") == ""
    assert whole_words("Hola mundo ") == "Hola mundo"
    assert whole_words("Una línea\nsegunda lí") == "Una línea\nsegunda"


def test_what_is_shown_lags_the_checked_words_by_a_few() -> None:
    text = "Qué ganas de verte, ¿me cuentas cómo te ha ido el día?"

    # Eleven words: the last one is not whole, and five more wait to be checked.
    assert shown_text(text) == "Qué ganas de verte, ¿me cuentas"
    assert shown_text("uno dos tres cuatro cinco seis") == ""
    assert shown_text("uno dos tres cuatro cinco seis siete") == "uno"
    assert shown_text("") == ""


def test_what_is_shown_only_grows_as_the_text_does() -> None:
    text = "Qué ganas de verte, ¿me cuentas cómo te ha ido el día?"
    shown = [shown_text(text[:end]) for end in range(len(text) + 1)]

    assert all(later.startswith(earlier) for earlier, later in pairwise(shown))


def test_a_sample_said_word_for_word_is_cut_with_one_of_its_words_read() -> None:
    sample = "hoy he ido al mercado y he comprado fresas para los dos"
    said = f"Mira, {sample} jaja"
    words = said.split()
    tripped = None
    for end in range(1, len(words) + 1):
        partial = " ".join(words[:end]) + " "
        if partial_faults(
            whole_words(partial), avoided=(), heard=(), samples=(sample,)
        ):
            tripped = partial
            break

    assert tripped is not None
    # The five last words, with the one that tripped it, were still waiting.
    assert len(shown_text(tripped).split()) <= len(tripped.split()) - HELD_WORDS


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


def test_a_half_written_answer_is_no_english_until_it_is_whole() -> None:
    start = "Tú me dijiste «I love you so much and I miss you»"

    assert TurnFault.NOT_SPANISH not in partial_faults(start, avoided=(), heard=())


def test_a_topic_of_many_words_holds_back_all_but_its_last() -> None:
    assert held_words(()) == HELD_WORDS
    assert held_words(("Su despido",)) == HELD_WORDS
    assert held_words(("el despido de su padre el año pasado",)) == 7

    topic = ("el despido de su padre el año pasado",)
    words = [
        "Ay,",
        "qué",
        "dolor",
        "fue",
        "el",
        "despido",
        "de",
        "su",
        "padre",
        "el",
        "año",
        "pasado,",
        "qué",
        "duro",
    ]
    for end in range(1, len(words) + 1):
        partial = " ".join(words[:end]) + " "
        shown = shown_text(partial, held=held_words(topic))
        faults = partial_faults(whole_words(partial), avoided=topic, heard=())
        if faults:
            # Tripped: what could be shown by now has none of the topic's words but its
            # first, at most.
            assert "padre" not in shown
            break
    else:
        raise AssertionError("the topic never tripped the guard")


def test_a_lone_emoji_or_dash_is_not_a_word_that_holds_the_text_back() -> None:
    seven = "uno — dos 🙂 tres cuatro cinco seis siete"

    assert shown_text(seven) == "uno"
    assert shown_text(f"{seven} ocho") == "uno — dos"
