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


def turn(text: str) -> Turn:
    return Turn(Emotion.HAPPY, Animation.HAPPY, text)


def faults(text: str, *, heard: tuple[str, ...] = ()) -> tuple[TurnFault, ...]:
    return turn_faults(turn(text), avoided=TOPICS, heard=heard)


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
