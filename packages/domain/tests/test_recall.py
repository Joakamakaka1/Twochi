"""What the pet recalls in a turn (GLOSSARY.md, «Memoria»; Datos y vectores,
«Recuperación»): which of the candidates a person may be given (criterion 16) and how
the engine scores them and cuts them to the few that reach the prompt."""

from dataclasses import replace
from datetime import UTC, datetime, timedelta
from uuid import UUID, uuid4

import pytest
from hypothesis import given
from hypothesis import strategies as st

from twochi_domain.ids import MemoryId, PetId, UserId
from twochi_domain.memory import (
    RECALL_LIMIT,
    RECALL_MIN_SIMILARITY,
    RecallCandidate,
    Visibility,
    rank,
    recall_query,
    recallable_by,
)

NOW = datetime(2026, 12, 3, 20, 0, tzinfo=UTC)
PET = PetId(uuid4())
ALICE = UserId(uuid4())
BRUNO = UserId(uuid4())


def memory(
    content: str = "Bruno tiene un perro llamado Lúa.",
    *,
    similarity: float = 0.8,
    importance: int = 5,
    age_days: float = 0,
    speaker: UserId = BRUNO,
    visibility: Visibility = Visibility.SPEAKER,
    pet: PetId = PET,
    retired: bool = False,
    memory_id: UUID | None = None,
) -> RecallCandidate:
    return RecallCandidate(
        id=MemoryId(memory_id or uuid4()),
        pet_id=pet,
        speaker=speaker,
        visibility=visibility,
        content=content,
        similarity=similarity,
        importance=importance,
        remembered_at=NOW - timedelta(days=age_days),
        retired=retired,
    )


def score_of(similarity: float, age_days: float, importance: int) -> float:
    return 0.6 * similarity + 0.25 * 0.5 ** (age_days / 30) + 0.15 * importance / 10


# Who may be given a memory ------------------------------------------------------------


def test_a_person_is_given_what_they_told_and_what_the_couple_shares() -> None:
    mine = memory("mía", speaker=BRUNO)
    shared = memory("compartida", speaker=ALICE, visibility=Visibility.COUPLE)

    assert recallable_by(BRUNO, PET, [mine, shared]) == (mine, shared)


def test_a_person_is_never_given_what_the_other_one_kept_private() -> None:
    theirs = memory("privada de ella", speaker=ALICE, visibility=Visibility.SPEAKER)

    assert recallable_by(BRUNO, PET, [theirs]) == ()


def test_a_memory_with_no_speaker_is_given_only_when_it_is_shared() -> None:
    orphan = replace(memory(), speaker=None)
    shared_orphan = replace(orphan, visibility=Visibility.COUPLE)

    assert recallable_by(BRUNO, PET, [orphan, shared_orphan]) == (shared_orphan,)


def test_a_retired_memory_is_never_given_even_if_it_is_theirs() -> None:
    replaced = memory("antigua", retired=True)
    forgotten_shared = memory(
        "olvidada", speaker=ALICE, visibility=Visibility.COUPLE, retired=True
    )

    assert recallable_by(BRUNO, PET, [replaced, forgotten_shared]) == ()


def test_a_memory_of_another_pet_is_never_given() -> None:
    elsewhere = memory(pet=PetId(uuid4()))

    assert recallable_by(BRUNO, PET, [elsewhere]) == ()


def test_the_order_of_the_candidates_is_kept() -> None:
    first, second, third = (memory(str(n)) for n in range(3))

    assert recallable_by(BRUNO, PET, [third, first, second]) == (third, first, second)


@given(
    speakers=st.lists(st.sampled_from([ALICE, BRUNO]), max_size=12),
    shared=st.lists(st.booleans(), max_size=12),
    retired=st.lists(st.booleans(), max_size=12),
)
def test_what_is_given_is_always_readable_by_the_person_and_active(
    speakers: list[UserId], shared: list[bool], retired: list[bool]
) -> None:
    candidates = [
        memory(
            str(number),
            speaker=speaker,
            visibility=Visibility.COUPLE if is_shared else Visibility.SPEAKER,
            retired=is_retired,
        )
        for number, (speaker, is_shared, is_retired) in enumerate(
            zip(speakers, shared, retired, strict=False)
        )
    ]

    for person in (ALICE, BRUNO):
        for given_memory in recallable_by(person, PET, candidates):
            assert not given_memory.retired
            assert (
                given_memory.visibility is Visibility.COUPLE
                or given_memory.speaker == person
            )


# The score and the cut ----------------------------------------------------------------


def test_the_score_weighs_similarity_recency_and_importance_by_their_weights() -> None:
    (recalled,) = rank([memory(similarity=0.7, importance=8, age_days=60)], NOW)

    assert recalled.score == pytest.approx(score_of(0.7, 60, 8))
    assert recalled.score == pytest.approx(0.6 * 0.7 + 0.25 * 0.25 + 0.15 * 0.8)


def test_each_factor_moves_the_score_by_its_own_weight() -> None:
    def score(similarity: float, importance: int, age_days: float) -> float:
        candidate = memory(
            similarity=similarity, importance=importance, age_days=age_days
        )
        return rank([candidate], NOW)[0].score

    # The best of each factor against the worst of it, the other two being the same.
    similarity = score(1.0, 5, 0) - score(0.3, 5, 0)
    recency = score(0.5, 5, 0) - score(0.5, 5, 100_000)
    importance = score(0.5, 10, 0) - score(0.5, 1, 0)

    assert similarity == pytest.approx(0.6 * 0.7)
    assert recency == pytest.approx(0.25)
    assert importance == pytest.approx(0.15 * 0.9)


def test_the_recency_halves_every_thirty_days() -> None:
    today, month, two_months = (
        rank([memory(similarity=0.5, importance=0, age_days=days)], NOW)[0].score
        for days in (0, 30, 60)
    )
    floor = 0.6 * 0.5

    assert today - floor == pytest.approx(0.25)
    assert month - floor == pytest.approx(0.125)
    assert two_months - floor == pytest.approx(0.0625)


def test_the_recency_counts_fractions_of_a_day() -> None:
    (recalled,) = rank([memory(similarity=0.5, importance=0, age_days=15)], NOW)

    assert recalled.score == pytest.approx(score_of(0.5, 15, 0))


def test_a_memory_dated_in_the_future_counts_as_of_today() -> None:
    # A plan for next week: the date of an event, not of when it was told.
    (planned,) = rank([memory(similarity=0.5, age_days=-7)], NOW)
    (today,) = rank([memory(similarity=0.5, age_days=0)], NOW)

    assert planned.score == pytest.approx(today.score)


def test_a_memory_less_similar_than_the_threshold_is_left_out() -> None:
    below = memory("lejos", similarity=RECALL_MIN_SIMILARITY - 0.001, importance=10)

    assert rank([below], NOW) == ()


def test_a_memory_exactly_at_the_threshold_stays() -> None:
    edge = memory("justo", similarity=RECALL_MIN_SIMILARITY)

    assert [r.id for r in rank([edge], NOW)] == [edge.id]


def test_the_threshold_is_not_made_up_for_by_recency_or_importance() -> None:
    far = memory("reciente e importante", similarity=0.1, importance=10, age_days=0)
    near = memory("parecida pero vieja", similarity=0.35, importance=1, age_days=900)

    assert [r.id for r in rank([far, near], NOW)] == [near.id]


def test_at_most_eight_memories_come_and_the_best_scored_ones() -> None:
    candidates = [memory(str(n), similarity=0.3 + n / 100) for n in range(20)]

    recalled = rank(candidates, NOW)

    assert len(recalled) == RECALL_LIMIT == 8
    assert [r.id for r in recalled] == [c.id for c in reversed(candidates[-8:])]


def test_they_come_best_first_with_their_rank_from_one() -> None:
    low = memory("baja", similarity=0.4)
    high = memory("alta", similarity=0.9)
    middle = memory("media", similarity=0.6)

    recalled = rank([low, high, middle], NOW)

    assert [(r.rank, r.id) for r in recalled] == [
        (1, high.id),
        (2, middle.id),
        (3, low.id),
    ]


def test_recency_and_importance_can_put_a_less_similar_memory_first() -> None:
    similar_but_old = memory("vieja", similarity=0.8, importance=2, age_days=300)
    less_similar_but_new = memory("nueva", similarity=0.7, importance=9, age_days=1)

    recalled = rank([similar_but_old, less_similar_but_new], NOW)

    assert [r.id for r in recalled] == [less_similar_but_new.id, similar_but_old.id]


def test_a_recalled_memory_keeps_its_text_its_similarity_and_its_score() -> None:
    chosen = memory("Le gusta el mar.", similarity=0.75, importance=4, age_days=3)

    (recalled,) = rank([chosen], NOW)

    assert recalled.id == chosen.id
    assert recalled.content == "Le gusta el mar."
    assert recalled.similarity == 0.75
    assert recalled.score == pytest.approx(score_of(0.75, 3, 4))


def test_equal_scores_come_in_a_stable_order() -> None:
    older_id, newer_id = (
        UUID(int=1),
        UUID(int=2),
    )
    a = memory("a", memory_id=older_id)
    b = memory("b", memory_id=newer_id)

    assert [r.id for r in rank([b, a], NOW)] == [r.id for r in rank([a, b], NOW)]


def test_no_candidates_recall_nothing() -> None:
    assert rank([], NOW) == ()


@given(
    similarities=st.lists(st.floats(min_value=-1, max_value=1), max_size=40),
    importances=st.lists(st.integers(min_value=1, max_value=10), min_size=40),
    ages=st.lists(st.floats(min_value=-30, max_value=2000), min_size=40),
)
def test_what_is_recalled_is_few_similar_enough_and_in_order(
    similarities: list[float], importances: list[int], ages: list[float]
) -> None:
    candidates = [
        memory(str(n), similarity=s, importance=i, age_days=a)
        for n, (s, i, a) in enumerate(
            zip(similarities, importances, ages, strict=False)
        )
    ]

    recalled = rank(candidates, NOW)

    assert len(recalled) <= RECALL_LIMIT
    assert {r.id for r in recalled} <= {c.id for c in candidates}
    assert all(r.similarity >= RECALL_MIN_SIMILARITY for r in recalled)
    assert [r.score for r in recalled] == sorted(
        (r.score for r in recalled), reverse=True
    )
    assert [r.rank for r in recalled] == list(range(1, len(recalled) + 1))
    # Nothing similar enough was left out for a worse one.
    eligible = [c for c in candidates if c.similarity >= RECALL_MIN_SIMILARITY]
    assert len(recalled) == min(len(eligible), RECALL_LIMIT)


# What is asked ------------------------------------------------------------------------


def test_the_query_is_the_pets_last_words_and_then_the_message() -> None:
    assert recall_query("¿Y tú qué tal?", "Hoy he ido al médico.") == (
        "Hoy he ido al médico.\n¿Y tú qué tal?"
    )


def test_with_no_previous_turn_the_query_is_the_message_alone() -> None:
    assert recall_query("¿Cómo se llamaba mi perro?", None) == (
        "¿Cómo se llamaba mi perro?"
    )


def test_the_query_never_carries_more_than_the_messages_limit_of_the_pets_words() -> (
    None
):
    long_turn = "palabra " * 500

    query = recall_query("hola", long_turn)

    assert query.endswith("\nhola")
    assert len(query) < 1000
