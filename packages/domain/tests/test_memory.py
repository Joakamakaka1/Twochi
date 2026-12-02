"""What the pet may keep as a memory (GLOSSARY.md, «Memoria») and how a candidate is
reconciled with what it already remembers: the code filter after the model's extraction,
the five nearest memories and the choices the model may make."""

import math
from datetime import UTC, datetime, timedelta
from uuid import UUID, uuid4

import pytest
from hypothesis import given
from hypothesis import strategies as st

from twochi_domain.chat import CONVERSATION_IDLE
from twochi_domain.ids import MemoryId
from twochi_domain.memory import (
    EPISODE_MAX_LENGTH,
    EXTRACTION_LINE_OVERHEAD,
    EXTRACTION_TRANSCRIPT_LIMIT,
    MEMORY_MAX_LENGTH,
    SIMILAR_LIMIT,
    MemoryAction,
    MemoryCandidate,
    MemoryChoice,
    MemoryKind,
    StoredMemory,
    Subject,
    content_hash,
    conversation_closed,
    first_message_within,
    keep_candidates,
    nearest,
    settle,
    usable_episode,
)

PERSON = frozenset({1, 3})
PET = frozenset({2, 4})


def candidate(
    content: str = "El 1 de diciembre de 2026, Bruno contó que tiene examen.",
    *,
    sources: tuple[int, ...] = (1,),
    kind: MemoryKind = MemoryKind.EVENT,
    importance: int = 5,
) -> MemoryCandidate:
    return MemoryCandidate(
        content=content,
        kind=kind,
        subject=Subject.SPEAKER,
        occurred_on=None,
        importance=importance,
        source_message_ids=sources,
    )


def kept(
    candidates: list[MemoryCandidate], known: frozenset[str] = frozenset()
) -> tuple[MemoryCandidate, ...]:
    return keep_candidates(
        candidates, person_messages=PERSON, pet_messages=PET, known_hashes=known
    )


def test_a_conversation_closes_after_twenty_minutes_without_messages() -> None:
    now = datetime(2026, 12, 1, 12, 0, tzinfo=UTC)

    assert conversation_closed(now - timedelta(minutes=21), now)
    assert not conversation_closed(now - timedelta(minutes=19), now)
    # The chat keeps a conversation open up to and including this instant.
    assert not conversation_closed(now - CONVERSATION_IDLE, now)
    assert conversation_closed(now - CONVERSATION_IDLE - timedelta(seconds=1), now)


def test_a_candidate_that_comes_from_a_message_of_the_person_is_kept() -> None:
    assert kept([candidate(sources=(1,))]) == (candidate(sources=(1,)),)


def test_a_candidate_that_only_comes_from_the_pets_messages_is_dropped() -> None:
    assert kept([candidate(sources=(2,)), candidate("Otra.", sources=(2, 4))]) == ()


def test_a_candidate_with_a_message_of_the_person_and_one_of_the_pet_is_kept() -> None:
    assert len(kept([candidate(sources=(2, 3))])) == 1


def test_a_candidate_with_no_source_or_an_unknown_one_is_dropped() -> None:
    assert kept([candidate(sources=()), candidate("Otra.", sources=(99,))]) == ()


def test_the_sources_that_are_not_in_the_conversation_are_left_out() -> None:
    (only,) = kept([candidate(sources=(99, 3, 1, 3))])

    assert only.source_message_ids == (1, 3)


@pytest.mark.parametrize("content", ["", "   ", "\n\t "])
def test_an_empty_candidate_is_dropped(content: str) -> None:
    assert kept([candidate(content)]) == ()


def test_a_candidate_longer_than_a_memory_may_be_is_dropped() -> None:
    assert kept([candidate("x" * (MEMORY_MAX_LENGTH + 1))]) == ()
    assert len(kept([candidate("x" * MEMORY_MAX_LENGTH)])) == 1


def test_the_episode_is_not_a_candidate_the_model_may_propose() -> None:
    assert kept([candidate(kind=MemoryKind.EPISODE)]) == ()


def test_the_importance_stays_between_one_and_ten() -> None:
    low, high = kept(
        [candidate("Una.", importance=-3), candidate("Otra.", importance=40)]
    )

    assert (low.importance, high.importance) == (1, 10)


def test_a_candidate_repeated_by_its_hash_is_kept_once() -> None:
    first = candidate("Bruno tiene un perro.", sources=(1,))
    again = candidate("  bruno   tiene un PERRO. ", sources=(3,))

    assert kept([first, again]) == (first,)


def test_a_candidate_whose_hash_is_already_remembered_is_dropped() -> None:
    known = frozenset({content_hash("Bruno tiene un perro.")})

    assert kept([candidate("Bruno tiene un perro."), candidate("Otra.")], known) == (
        candidate("Otra."),
    )


def test_the_content_is_stored_without_the_spaces_around_it() -> None:
    (only,) = kept([candidate("  Bruno tiene un perro.\n")])

    assert only.content == "Bruno tiene un perro."


def test_the_hash_ignores_case_and_spacing_and_nothing_else() -> None:
    assert content_hash("Bruno  tiene un Perro.") == content_hash(
        "bruno tiene un perro."
    )
    assert content_hash("Bruno tiene un perro.") != content_hash("Bruno tiene un gato.")
    assert len(content_hash("x")) == 64


texts = st.text(min_size=0, max_size=40)
candidates = st.builds(
    MemoryCandidate,
    content=texts,
    kind=st.sampled_from(MemoryKind),
    subject=st.sampled_from(Subject),
    occurred_on=st.none(),
    importance=st.integers(-5, 15),
    source_message_ids=st.lists(st.integers(1, 6), max_size=4).map(tuple),
)


@given(st.lists(candidates, max_size=12))
def test_what_the_filter_keeps_always_meets_every_rule(
    proposed: list[MemoryCandidate],
) -> None:
    result = kept(proposed)

    hashes = [content_hash(c.content) for c in result]
    assert len(set(hashes)) == len(hashes)
    for c in result:
        assert c.content.strip() == c.content != ""
        assert len(c.content) <= MEMORY_MAX_LENGTH
        assert c.kind is not MemoryKind.EPISODE
        assert 1 <= c.importance <= 10
        assert set(c.source_message_ids) <= PERSON | PET
        assert set(c.source_message_ids) & PERSON


@given(st.lists(candidates, max_size=12))
def test_a_candidate_is_kept_exactly_when_the_rules_say_so(
    proposed: list[MemoryCandidate],
) -> None:
    """The oracle: each rule written on its own, one pass over the input."""
    expected: list[str] = []
    seen: set[str] = set()
    for c in proposed:
        text = " ".join(c.content.split())
        if (
            text
            and len(text) <= MEMORY_MAX_LENGTH
            and c.kind is not MemoryKind.EPISODE
            and set(c.source_message_ids) & PERSON
            and content_hash(text) not in seen
        ):
            seen.add(content_hash(text))
            expected.append(text)

    assert [" ".join(c.content.split()) for c in kept(proposed)] == expected


@given(st.lists(candidates, max_size=12))
def test_filtering_what_was_filtered_changes_nothing(
    proposed: list[MemoryCandidate],
) -> None:
    once = kept(proposed)

    assert kept(list(once)) == once


def test_an_episode_is_usable_when_it_says_something_and_is_not_too_long() -> None:
    assert usable_episode("  Hablaron del examen.  ") == "Hablaron del examen."
    assert usable_episode("") is None
    assert usable_episode(" \n ") is None
    assert usable_episode("x" * (EPISODE_MAX_LENGTH + 1)) is None
    assert usable_episode("x" * EPISODE_MAX_LENGTH) == "x" * EPISODE_MAX_LENGTH


def stored(vector: tuple[float, ...], content: str = "m") -> StoredMemory:
    return StoredMemory(MemoryId(uuid4()), content, vector)


def cosine(a: tuple[float, ...], b: tuple[float, ...]) -> float:
    dot = sum(x * y for x, y in zip(a, b, strict=True))
    return dot / (math.hypot(*a) * math.hypot(*b))


def test_the_nearest_memories_come_in_order_of_similarity_and_at_most_five() -> None:
    memories = [stored((1.0, float(angle) / 10)) for angle in range(8)]
    query = (1.0, 0.0)

    result = nearest(query, memories)

    assert len(result) == SIMILAR_LIMIT == 5
    assert result == tuple(memories[:5])


def test_with_fewer_memories_than_the_limit_all_of_them_come() -> None:
    memories = [stored((1.0, 0.0)), stored((0.0, 1.0))]

    assert set(nearest((1.0, 0.1), memories)) == set(memories)
    assert nearest((1.0, 0.1), []) == ()


def test_a_memory_with_a_vector_of_zeros_is_never_near_anything() -> None:
    zero, real = stored((0.0, 0.0)), stored((0.0, 1.0))

    assert nearest((1.0, 0.0), [zero, real])[0] == real


vectors = st.tuples(
    st.floats(-1, 1, allow_nan=False), st.floats(-1, 1, allow_nan=False)
).filter(lambda v: math.hypot(*v) > 1e-3)


@given(st.lists(vectors, max_size=12), vectors)
def test_the_nearest_are_the_five_with_the_highest_cosine(
    found: list[tuple[float, float]], query: tuple[float, float]
) -> None:
    """The oracle: cosine of every memory, sorted, cut at five."""
    memories = [stored(v, str(i)) for i, v in enumerate(found)]

    result = nearest(query, memories)

    scores = sorted((cosine(query, m.embedding) for m in memories), reverse=True)
    assert [cosine(query, m.embedding) for m in result] == pytest.approx(
        scores[:SIMILAR_LIMIT]
    )


def test_an_update_or_a_delete_of_a_memory_the_model_was_shown_stands() -> None:
    shown = [MemoryId(uuid4()), MemoryId(uuid4())]

    for action in (MemoryAction.UPDATE, MemoryAction.DELETE):
        assert settle(MemoryChoice(action, shown[1]), shown) == MemoryChoice(
            action, shown[1]
        )


def test_an_update_of_a_memory_that_was_not_shown_adds_the_candidate_instead() -> None:
    shown = [MemoryId(uuid4())]
    elsewhere = MemoryId(UUID(int=7))

    assert settle(MemoryChoice(MemoryAction.UPDATE, elsewhere), shown) == MemoryChoice(
        MemoryAction.ADD, None
    )
    assert settle(MemoryChoice(MemoryAction.UPDATE, None), shown) == MemoryChoice(
        MemoryAction.ADD, None
    )


def test_a_delete_of_a_memory_that_was_not_shown_does_nothing() -> None:
    shown = [MemoryId(uuid4())]

    assert settle(
        MemoryChoice(MemoryAction.DELETE, MemoryId(UUID(int=7))), shown
    ) == MemoryChoice(MemoryAction.NOTHING, None)
    assert settle(MemoryChoice(MemoryAction.DELETE, None), shown) == MemoryChoice(
        MemoryAction.NOTHING, None
    )


@pytest.mark.parametrize("action", [MemoryAction.ADD, MemoryAction.NOTHING])
def test_adding_or_doing_nothing_names_no_memory(action: MemoryAction) -> None:
    shown = [MemoryId(uuid4())]

    assert settle(MemoryChoice(action, shown[0]), shown) == MemoryChoice(action, None)


@given(
    st.sampled_from(MemoryAction),
    st.booleans(),
    st.lists(st.integers(0, 5), max_size=4),
)
def test_a_settled_choice_only_ever_names_a_memory_that_was_shown(
    action: MemoryAction, name_one: bool, numbers: list[int]
) -> None:
    shown = [MemoryId(UUID(int=n)) for n in numbers]
    target = MemoryId(UUID(int=3)) if name_one else None

    settled = settle(MemoryChoice(action, target), shown)

    assert settled.target is None or settled.target in shown
    assert (settled.action in {MemoryAction.UPDATE, MemoryAction.DELETE}) == (
        settled.target is not None
    )


# What of a long conversation reaches the extraction prompt.


def lines_of(*sizes: int) -> list[str]:
    """Texts whose line in the prompt weighs exactly these sizes."""
    return ["x" * (size - EXTRACTION_LINE_OVERHEAD) for size in sizes]


def test_a_transcript_under_the_limit_is_read_whole() -> None:
    assert first_message_within(lines_of(100, 200, 300), limit=1000) == 0
    assert first_message_within([]) == 0


def test_a_transcript_of_exactly_the_limit_is_read_whole() -> None:
    assert first_message_within(lines_of(400, 600), limit=1000) == 0


def test_a_transcript_over_the_limit_loses_its_oldest_messages_only() -> None:
    texts = lines_of(400, 300, 300, 200)

    assert first_message_within(texts, limit=800) == 2
    assert first_message_within(texts, limit=799) == 3


def test_the_oldest_message_goes_whole_and_is_never_cut_in_half() -> None:
    # 1001 does not fit by one: the message it ends is dropped, not shortened.
    assert first_message_within(lines_of(1, 500, 500), limit=999) == 2


def test_a_newest_message_that_alone_exceeds_the_limit_leaves_nothing() -> None:
    assert first_message_within(lines_of(10, 2000), limit=1000) == 2


def test_the_limit_counts_the_text_as_the_prompt_writes_it() -> None:
    # `neutralize` turns each `&` into `&amp;`: five characters in the prompt.
    amps = ["&" * 10] * 2
    weight = 10 * 5 + EXTRACTION_LINE_OVERHEAD

    assert first_message_within(amps, limit=2 * weight) == 0
    assert first_message_within(amps, limit=2 * weight - 1) == 1


def test_the_default_limit_leaves_room_for_the_answer_inside_max_tokens() -> None:
    # About three characters to a token in Spanish, and the extractor's answer
    # (thinking included) fits in 8000 tokens only if the input stays well below.
    assert EXTRACTION_TRANSCRIPT_LIMIT <= 24_000


@given(
    st.lists(st.integers(0, 3000), max_size=40),
    st.integers(0, 20_000),
)
def test_what_is_read_is_the_longest_newest_tail_that_fits(
    extras: list[int], limit: int
) -> None:
    texts = ["x" * extra for extra in extras]
    weights = [extra + EXTRACTION_LINE_OVERHEAD for extra in extras]

    start = first_message_within(texts, limit=limit)

    assert 0 <= start <= len(texts)
    assert sum(weights[start:]) <= limit
    # One older message more would not fit.
    assert start == 0 or sum(weights[start - 1 :]) > limit
