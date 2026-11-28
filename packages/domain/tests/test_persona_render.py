"""The Ficha rendered for the pet's voice: the same text and hash for the same content,
a stable order, and a partner's sensitive topics only as topics the pet avoids."""

from dataclasses import replace
from datetime import UTC, datetime, timedelta
from uuid import UUID

import pytest

from twochi_domain.catalog import CATALOG, ActivityKey, Affinity, FoodKey, ItemKey
from twochi_domain.ids import PetId, StyleSampleId, TraitId, UserId
from twochi_domain.persona import (
    PersonaTrait,
    Perspective,
    StyleSample,
    TraitCategory,
    leaks_avoided_topic,
    render_persona,
)

T0 = datetime(2026, 11, 28, 12, 0, tzinfo=UTC)
ALICE = UserId(UUID("00000000-0000-4000-8000-00000000000a"))
BRUNO = UserId(UUID("00000000-0000-4000-8000-00000000000b"))
PET = PetId(UUID("00000000-0000-4000-8000-0000000000f1"))


def trait(
    content: str,
    *,
    n: int = 1,
    perspective: Perspective = Perspective.SELF,
    category: TraitCategory = TraitCategory.LIKES,
    is_active: bool = True,
    deleted: bool = False,
) -> PersonaTrait:
    """A trait about Alice, written `n` minutes after T0."""
    return PersonaTrait(
        id=TraitId(UUID(int=n)),
        pet_id=PET,
        represents_user_id=ALICE,
        author_user_id=ALICE if perspective is Perspective.SELF else BRUNO,
        perspective=perspective,
        category=category,
        content=content,
        is_active=is_active,
        created_at=T0 + timedelta(minutes=n),
        deleted_at=T0 if deleted else None,
    )


TRAITS = (
    trait(
        "Canta en la ducha",
        n=1,
        perspective=Perspective.PARTNER,
        category=TraitCategory.QUIRKS,
    ),
    trait("Dice «madre mía» por todo", n=2, category=TraitCategory.SAYINGS),
    trait("Odia el cilantro", n=3, category=TraitCategory.DISLIKES),
    trait("Le encanta el mar", n=4),
    trait("El trabajo de su padre", n=5, category=TraitCategory.SENSITIVE),
)
TASTES: dict[ItemKey, Affinity] = {
    FoodKey.TORTILLA: Affinity.LOVES,
    FoodKey.BROCCOLI: Affinity.HATES,
    ActivityKey.DANCE: Affinity.LIKES,
    FoodKey.PIZZA: Affinity.NEUTRAL,
}


def test_the_same_content_renders_the_same_text_and_hash() -> None:
    first = render_persona(TRAITS, TASTES)
    again = render_persona(tuple(reversed(TRAITS)), dict(reversed(TASTES.items())))

    assert again.text == first.text
    assert again.content_hash == first.content_hash
    assert len(first.content_hash) == 64


def test_changing_a_trait_changes_the_text_and_the_hash() -> None:
    first = render_persona(TRAITS, TASTES)
    edited = (
        *TRAITS[:-2],
        replace(TRAITS[-2], content="Le encanta la montaña"),
        TRAITS[-1],
    )

    changed = render_persona(edited, TASTES)

    assert changed.text != first.text
    assert changed.content_hash != first.content_hash


def test_how_they_see_themselves_comes_before_how_their_partner_sees_them() -> None:
    text = render_persona(TRAITS, TASTES).text

    assert text.index("Le encanta el mar") < text.index("Canta en la ducha")


def test_within_a_perspective_traits_follow_the_categories_then_the_order_written() -> (
    None
):
    later_like = trait("Le encanta el café", n=9)
    text = render_persona((*TRAITS, later_like), TASTES).text

    likes, dislikes = text.index("Le encanta el mar"), text.index("Odia el cilantro")
    assert likes < text.index("Le encanta el café") < dislikes < text.index("madre mía")


def test_switched_off_and_deleted_traits_stay_out() -> None:
    off = trait("Ronca", n=6, perspective=Perspective.PARTNER, is_active=False)
    gone = trait("Muerde las uñas", n=7, deleted=True)

    rendered = render_persona((*TRAITS, off, gone), TASTES)

    assert "Ronca" not in rendered.text
    assert "Muerde las uñas" not in rendered.text
    assert rendered == render_persona(TRAITS, TASTES)


def test_tastes_other_than_neutral_come_with_their_spanish_names() -> None:
    text = render_persona((), TASTES).text

    assert "Le encanta: tortilla" in text
    assert "Le gusta: bailar" in text
    assert "Odia: brócoli" in text
    assert "pizza" not in text.lower()


def test_a_sensitive_topic_is_only_ever_a_topic_the_pet_avoids() -> None:
    rendered = render_persona(TRAITS, TASTES)
    text = rendered.text
    avoid = text.index("Temas que evita")

    assert rendered.avoided == ("El trabajo de su padre",)
    assert text.count("El trabajo de su padre") == 1
    assert text.index("El trabajo de su padre") > avoid
    assert "no los cites" in text[avoid:]


def test_an_empty_ficha_still_renders_deterministically() -> None:
    empty = render_persona((), {})

    assert empty.text
    assert empty.avoided == ()
    assert empty == render_persona((), {FoodKey.PIZZA: Affinity.NEUTRAL})


@pytest.mark.parametrize(
    "reply",
    [
        "¿El trabajo de su padre? Mejor no.",
        "el TRABAJO   de su padre",
        "El trabajo de su pádre, ya sabes",
        "el trabajo, de su padre",
        "el trabajo\u200b de su padre",
    ],
)
def test_a_reply_that_repeats_an_avoided_topic_leaks_it(reply: str) -> None:
    assert leaks_avoided_topic(reply, ("El trabajo de su padre.",))


@pytest.mark.parametrize(
    "reply", ["Hoy he comido tortilla", "Mi padre cocina fatal", "Hablemos del trabajo"]
)
def test_a_reply_that_does_not_repeat_the_topic_does_not_leak_it(reply: str) -> None:
    assert not leaks_avoided_topic(reply, ("El trabajo de su padre", "  "))


@pytest.mark.parametrize("reply", ["Hasta mañana", "Esta semana gana el Betis"])
def test_a_short_topic_only_leaks_as_a_whole_word(reply: str) -> None:
    assert not leaks_avoided_topic(reply, ("Ana",))
    assert leaks_avoided_topic(f"{reply}, y Ana también", ("Ana",))


def test_a_topic_the_speaker_already_said_tells_them_nothing_new() -> None:
    topic = ("El trabajo de su padre",)
    reply = "¿El trabajo de su padre? Mejor no."

    assert not leaks_avoided_topic(reply, topic, heard=("¿Y el trabajo de su padre?",))
    assert leaks_avoided_topic(reply, topic, heard=("Háblame de su padre",))


def test_every_item_of_the_catalogue_has_its_name_in_the_ficha() -> None:
    every = dict.fromkeys(CATALOG, Affinity.LOVES)

    loved = render_persona((), every).text.split("Le encanta: ")[1].split("\n")[0]

    assert len(loved.split(", ")) == len(CATALOG)


def sample(content: str, *, n: int = 1, deleted: bool = False) -> StyleSample:
    """A message of Alice's, pasted `n` minutes after T0."""
    return StyleSample(
        id=StyleSampleId(UUID(int=100 + n)),
        pet_id=PET,
        author_user_id=ALICE,
        content=content,
        created_at=T0 + timedelta(minutes=n),
        deleted_at=T0 if deleted else None,
    )


SAMPLES = (
    sample("jajaja vale, pero tú pagas el café", n=2),
    sample("me muero de sueño 😴 mañana hablamos", n=1),
)


def test_style_samples_come_in_their_own_section_in_the_order_pasted() -> None:
    text = render_persona(TRAITS, TASTES, SAMPLES).text
    section = text.index("## Cómo escribe")

    assert (
        text.index("## Gustos del catálogo") < section < text.index("Temas que evita")
    )
    first, second = text.index("me muero de sueño"), text.index("tú pagas el café")
    assert section < first < second < text.index("Temas que evita")
    assert "- me muero de sueño 😴 mañana hablamos\n" in text


def test_the_same_samples_render_the_same_text_and_hash() -> None:
    first = render_persona(TRAITS, TASTES, SAMPLES)

    assert render_persona(TRAITS, TASTES, tuple(reversed(SAMPLES))) == first


def test_a_new_sample_changes_the_text_and_the_hash() -> None:
    first = render_persona(TRAITS, TASTES, SAMPLES)

    more = render_persona(TRAITS, TASTES, (*SAMPLES, sample("buah, qué fuerte", n=3)))

    assert more.content_hash != first.content_hash
    assert "buah, qué fuerte" in more.text


def test_deleted_samples_stay_out_and_no_samples_render_as_before() -> None:
    gone = sample("esto ya no lo digo", n=4, deleted=True)

    rendered = render_persona(TRAITS, TASTES, (gone,))

    assert "esto ya no lo digo" not in rendered.text
    assert "Cómo escribe" not in rendered.text
    assert rendered == render_persona(TRAITS, TASTES)


def test_a_sample_is_never_a_topic_the_pet_avoids() -> None:
    rendered = render_persona((), {}, SAMPLES)

    assert rendered.avoided == ()
    assert "Temas que evita" not in rendered.text
    assert "Aún no hay" not in rendered.text
