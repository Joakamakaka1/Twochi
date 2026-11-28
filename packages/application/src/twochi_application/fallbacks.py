"""The pet's fixed phrases (GLOSSARY.md, «Frase fija»): what it says when its turn does
not come out, one per case. Written beforehand, in Spanish, and they change nothing of
the game."""

from enum import StrEnum

from twochi_domain.turn import Animation, Emotion, Turn


class FallbackReason(StrEnum):
    """Why the pet answers with a fixed phrase instead of its voice."""

    VOICE_FAILED = "voice_failed"
    TIMED_OUT = "timed_out"
    # The provider declined to answer: out of character, as the pet did not choose it.
    REFUSED = "refused"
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
    FallbackReason.REFUSED: Turn(
        Emotion.CALM,
        Animation.IDLE,
        "(La mascota no puede contestar a eso. Prueba con otra cosa.)",
    ),
}
# The same as a failure, on purpose: a phrase of its own would tell the caretaker they
# touched one of their partner's sensitive topics (ADR 0018).
_FALLBACKS[FallbackReason.AVOIDED_TOPIC] = _FALLBACKS[FallbackReason.VOICE_FAILED]


def fallback_turn(reason: FallbackReason) -> Turn:
    """The fixed turn the pet answers with for this reason."""
    return _FALLBACKS[reason]
