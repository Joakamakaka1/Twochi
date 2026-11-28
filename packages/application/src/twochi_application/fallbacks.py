"""The pet's fixed phrases (GLOSSARY.md, «Frase fija»): what it says when its turn does
not come out, one per case. Written beforehand, in Spanish, and they change nothing of
the game."""

from enum import StrEnum

from twochi_domain.turn import Animation, Emotion, Turn


class FallbackReason(StrEnum):
    """Why the pet answers with a fixed phrase instead of its voice."""

    VOICE_FAILED = "voice_failed"
    TIMED_OUT = "timed_out"
    # Its answer repeated a topic it avoids: the code drops it, whatever the model said.
    AVOIDED_TOPIC = "avoided_topic"


_FALLBACKS: dict[FallbackReason, Turn] = {
    FallbackReason.VOICE_FAILED: Turn(
        Emotion.SURPRISED,
        Animation.SURPRISED,
        "Uy, se me ha ido el santo al cielo. ¿Me lo repites?",
    ),
    FallbackReason.TIMED_OUT: Turn(
        Emotion.SLEEPY,
        Animation.SLEEP,
        "Me he quedado pensando tanto que casi me duermo. ¿Me lo dices otra vez?",
    ),
    FallbackReason.AVOIDED_TOPIC: Turn(
        Emotion.CALM,
        Animation.IDLE,
        "Mejor hablamos de otra cosa, ¿vale? ¿Qué tal tu día?",
    ),
}


def fallback_turn(reason: FallbackReason) -> Turn:
    """The fixed turn the pet answers with for this reason."""
    return _FALLBACKS[reason]
