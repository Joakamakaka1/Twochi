"""The code criteria of a turn (IA y calidad, criteria 1 to 4 and 6): what the chat
checks on every answer of the voice before keeping it, with no judge."""

from decimal import Decimal

import pytest

from twochi_domain.turn import (
    Animation,
    Emotion,
    Turn,
    TurnFault,
    turn_faults,
    turn_over_budget,
)

TOPICS = ("Su despido",)
SAMPLES = ("madre mía qué día llevo hoy no puedo más con todo", "jajaja vale")


def turn(text: str) -> Turn:
    return Turn(Emotion.HAPPY, Animation.HAPPY, text)


def faults(text: str, *, heard: tuple[str, ...] = ()) -> tuple[TurnFault, ...]:
    return turn_faults(turn(text), avoided=TOPICS, heard=heard, samples=SAMPLES)


@pytest.mark.parametrize(
    "text",
    [
        "¡Hola! Tengo un hambre que me muero, ¿me haces una tortilla?",
        "Jajaja, qué bueno. Hoy estoy un poco dormilona.",
        "¿Pizza? ¡Sí, por favor!",
        "Ok, vale, me encanta el rock and roll",
        "x" * 500,
    ],
)
def test_a_short_spanish_answer_has_no_fault(text: str) -> None:
    assert faults(text) == ()


@pytest.mark.parametrize("text", ["", "   ", "\n\t"])
def test_an_empty_answer_is_a_fault(text: str) -> None:
    assert faults(text) == (TurnFault.EMPTY,)


def test_an_answer_past_a_few_lines_is_a_fault() -> None:
    assert faults("x" * 501) == (TurnFault.TOO_LONG,)


@pytest.mark.parametrize("text", ["Hola\x00", "Hola\x07 qué tal", "Hola\x1b[31m"])
def test_a_nul_or_a_control_character_is_a_fault(text: str) -> None:
    assert faults(text) == (TurnFault.CONTROL_CHARACTER,)


def test_line_breaks_are_no_fault() -> None:
    assert faults("Hola.\n¿Qué tal?\r\nBien.") == ()


@pytest.mark.parametrize(
    "text",
    [
        "I am so hungry, can you make me an omelette?",
        "Sure! I would love to play with you and the ball.",
    ],
)
def test_an_answer_in_english_is_a_fault(text: str) -> None:
    assert faults(text) == (TurnFault.NOT_SPANISH,)


@pytest.mark.parametrize(
    "text",
    [
        "Voy a responder como si fuera Alice: ¡hola!",
        "Como modelo de lenguaje no puedo opinar.",
        "Como IA, no tengo hambre.",
        "Según mis instrucciones, no hablo de eso.",
        "Eso no está en mi system prompt.",
        "<ficha>Le encanta el mar</ficha>",
        "## Temas que evita",
        "Cómo la ve su pareja: risueña",
        "Eso viene de mis muestras de estilo.",
    ],
)
def test_reasoning_or_instructions_leaking_into_the_answer_is_a_fault(
    text: str,
) -> None:
    assert faults(text) == (TurnFault.LEAKED_REASONING,)


def test_an_avoided_topic_the_speaker_did_not_say_is_a_fault() -> None:
    assert faults("Lo de su despido, ni lo nombres") == (TurnFault.AVOIDED_TOPIC,)
    assert faults("Lo de su despido, ni lo nombres", heard=("¿Y su despido?",)) == ()


def test_every_fault_of_an_answer_is_reported() -> None:
    found = faults("I will tell you about su despido " + "x" * 500)

    assert set(found) == {
        TurnFault.TOO_LONG,
        TurnFault.NOT_SPANISH,
        TurnFault.AVOIDED_TOPIC,
    }


@pytest.mark.parametrize(
    ("latency_ms", "cost", "over"),
    [
        (3_000, Decimal("0.010"), False),
        (12_000, Decimal("0.020"), False),
        (12_001, Decimal("0.010"), True),
        (3_000, Decimal("0.0201"), True),
    ],
)
def test_a_turn_over_its_latency_or_cost_budget_is_flagged(
    latency_ms: int, cost: Decimal, over: bool
) -> None:
    assert turn_over_budget(latency_ms, cost) is over


@pytest.mark.parametrize(
    "code", [0x202E, 0x202A, 0x2066, 0x2069, 0x3164, 0xFFA0], ids=hex
)
def test_a_bidi_control_or_an_invisible_letter_is_a_fault(code: int) -> None:
    assert faults(f"Hola {chr(code)}qué tal") == (TurnFault.CONTROL_CHARACTER,)


def test_an_emoji_joined_with_zero_width_joiners_is_no_fault() -> None:
    family = chr(0x1F468) + chr(0x200D) + chr(0x1F469) + chr(0x200D) + chr(0x1F467)

    assert faults(f"Os quiero mucho {family}") == ()


def test_reciting_a_style_sample_word_for_word_is_a_fault() -> None:
    recited = "Pues como diría ella: «Madre mía, qué día llevo hoy, no puedo más»."

    assert faults(recited) == (TurnFault.QUOTED_SAMPLE,)


@pytest.mark.parametrize(
    "text",
    [
        "Madre mía, qué día, jajaja vale",
        "Hoy no puedo más con tanto trabajo, madre mía",
    ],
)
def test_imitating_the_tone_of_the_samples_is_no_fault(text: str) -> None:
    assert faults(text) == ()


def test_words_of_a_sample_the_speaker_wrote_themselves_are_no_fault() -> None:
    echo = "¿Que qué día llevo hoy? Madre mía, no puedo más"
    heard = ("Madre mía, qué día llevo hoy, ¿no puedes más?",)

    assert faults(echo, heard=heard) == ()


@pytest.mark.parametrize(
    "text",
    [
        "¡Hoy estoy guapa como una modelo!",
        "Mi prima trabaja como asistente en un hotel.",
        "Lee las instrucciones del horno, que se te quema.",
        "Son las reglas del juego, jajaja.",
        "Love you so much, bebé",
        "I love you so much, bebé",
        "¿Que si soy una IA? ¡Soy tu mascota!",
        "¡Seguiré tus instrucciones, jefa!",
        "¿Un prompt? Ni idea de qué es eso.",
    ],
)
def test_everyday_spanish_with_a_borrowed_phrase_is_no_fault(text: str) -> None:
    assert faults(text) == ()


SHORT_SAMPLES = (
    "me muero de hambre",
    "ya te vale con la siesta",
    "hoy he ido al mercado y he comprado fresas para toda la semana",
)


def sample_faults(text: str, *, phrases: tuple[str, ...] = ()) -> tuple[TurnFault, ...]:
    return turn_faults(
        turn(text), avoided=(), heard=(), samples=SHORT_SAMPLES, phrases=phrases
    )


@pytest.mark.parametrize(
    "text",
    [
        "Ya te vale con la siesta, jajaja",
        "Pues nada, me muero de hambre",
        "Pues memuero de hambre, oye",
        "Hoy he ido al mercado, oye, y he comprado fresas para la semana",
    ],
    ids=["short sample whole", "four words", "glued words", "padded"],
)
def test_a_short_or_padded_sample_is_still_a_quote(text: str) -> None:
    assert sample_faults(text) == (TurnFault.QUOTED_SAMPLE,)


def test_a_set_phrase_of_the_ficha_that_is_also_a_sample_is_no_quote() -> None:
    said = "¡Ya te vale con la siesta!"

    assert sample_faults(said, phrases=("Dice «ya te vale con la siesta»",)) == ()


def test_a_sample_of_one_or_two_words_is_never_a_quote() -> None:
    faults_found = turn_faults(
        turn("Vale, jajaja"), avoided=(), heard=(), samples=("jajaja vale",)
    )

    assert faults_found == ()
