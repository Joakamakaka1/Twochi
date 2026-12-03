"""`forget_memory` against local Supabase with real RLS (GLOSSARY.md, «Olvidar»): the
person who told a memory forgets it, and with it the messages it came from, the
memories that cite them and the rolling summary that may carry them. The messages stay
in their history. Nobody forgets what they did not tell."""

import asyncio
from collections.abc import AsyncIterator, Mapping
from dataclasses import dataclass
from datetime import UTC, datetime, timedelta
from uuid import UUID, uuid4

import pytest
from conftest import ADMIN_URL, API_URL, Couples, TestCouple

from twochi_application.actors import UserActor
from twochi_application.history import list_messages
from twochi_application.recollections import (
    ForgetMemory,
    MemoryNotFoundError,
    forget_memory,
    list_recollections,
)
from twochi_application.testing import FixedClock
from twochi_data.database import PostgresDatabase
from twochi_data.sql import Connection, bool_at, connect, int_at
from twochi_domain.ids import ConversationId, MemoryId, UserId

pytestmark = pytest.mark.anyio

T0 = datetime(2026, 12, 1, 12, 0, tzinfo=UTC)


@pytest.fixture
async def db() -> AsyncIterator[PostgresDatabase]:
    database = PostgresDatabase(API_URL, require_tls=False)
    try:
        yield database
    finally:
        await database.close()


@dataclass(frozen=True, slots=True)
class Chat:
    """Bruno's conversation with Alice's pet: the ids of what he said and of what the
    pet answered, in the same order."""

    id: ConversationId
    said: list[int]
    answered: list[int]


async def chat_of(
    couples: Couples,
    couple: TestCouple,
    exchanges: int,
    *,
    speaker: UserId | None = None,
    summary: bool = False,
) -> Chat:
    conversation = ConversationId(uuid4())
    who = speaker or couple.bruno
    # Alice talks to Bruno's pet, which she cares for, and Bruno to Alice's.
    pet = couple.pet_of_alice.id if who == couple.bruno else couple.pet_of_bruno.id
    await couples.admin.execute(
        "insert into app.conversations (id, couple_id, pet_id, user_id, mode, "
        "started_at, last_message_at) values ($1, $2, $3, $4, 'normal', $5, $5)",
        conversation,
        couple.id,
        pet,
        who,
        T0 - timedelta(hours=1),
    )
    said: list[int] = []
    answered: list[int] = []
    for number in range(exchanges):
        rows = await couples.admin.fetch(
            "insert into app.messages (couple_id, conversation_id, user_id, role, "
            "content, status, client_message_id, created_at) "
            "values ($1, $2, $3, 'user', $4, 'done', $5, $6) returning id",
            couple.id,
            conversation,
            who,
            f"Cuento {number}",
            f"m-{uuid4()}",
            T0 - timedelta(hours=1, seconds=-2 * number),
        )
        said.append(int_at(rows[0], "id"))
        rows = await couples.admin.fetch(
            "insert into app.messages (couple_id, conversation_id, user_id, role, "
            "content, reply_to, emotion, animation, model, created_at) "
            "values ($1, $2, $3, 'pet', $4, $5, 'happy', 'happy', 'test', $6) "
            "returning id",
            couple.id,
            conversation,
            who,
            f"Respuesta {number}",
            said[-1],
            T0 - timedelta(hours=1, seconds=-2 * number - 1),
        )
        answered.append(int_at(rows[0], "id"))
    if summary:
        await couples.admin.execute(
            "update app.conversations set summary = 'Contó cosas.', "
            "summary_through_message_id = $2 where id = $1",
            conversation,
            answered[-1],
        )
    return Chat(conversation, said, answered)


async def keep(
    couples: Couples,
    couple: TestCouple,
    chat: Chat | None,
    sources: list[int],
    content: str,
    *,
    speaker: UserId | None = None,
    visibility: str = "speaker",
    kind: str = "fact",
    superseded: bool = False,
    connection: Connection | None = None,
) -> MemoryId:
    """A memory of Bruno about Alice's pet that cites these messages as its source,
    written by the admin or, if given, by that connection."""
    who = speaker or couple.bruno
    pet = couple.pet_of_alice.id if who == couple.bruno else couple.pet_of_bruno.id
    memory = MemoryId(uuid4())
    await (connection or couples.admin).execute(
        "insert into app.memories (id, couple_id, pet_id, speaker_user_id, "
        "visibility, kind, content, content_hash, importance, source_conversation_id, "
        "source_message_ids, embedding, embedding_model, extraction_version) "
        "values ($1, $2, $3, $4, $5, $6, $7, md5($7), 5, $8, $9, "
        "array_fill(0.1::real, array[1024])::extensions.vector, 'test-model', 'test')",
        memory,
        couple.id,
        pet,
        who,
        visibility,
        kind,
        content,
        chat.id if chat else None,
        sources,
    )
    if superseded:
        newer = await keep(couples, couple, None, [], f"{content} (otra vez)")
        await couples.admin.execute(
            "update app.memories set superseded_by = $2 where id = $1", memory, newer
        )
    return memory


async def forget(db: PostgresDatabase, who: UserActor, memory: MemoryId) -> None:
    await forget_memory(ForgetMemory(actor=who, memory_id=memory), db=db)


async def deleted(couples: Couples, memory: MemoryId) -> bool:
    rows = await couples.admin.fetch(
        "select deleted_at is not null as value from app.memories where id = $1", memory
    )
    return bool_at(rows[0], "value")


async def forgotten(couples: Couples, messages: list[int]) -> list[bool]:
    rows = await couples.admin.fetch(
        "select id, forgotten_at is not null as value from app.messages "
        "where id = any($1::bigint[]) order by id",
        messages,
    )
    return [bool_at(row, "value") for row in rows]


async def summary_of(couples: Couples, chat: Chat) -> str | None:
    rows = await couples.admin.fetch(
        "select summary from app.conversations where id = $1", chat.id
    )
    summary = rows[0]["summary"]
    return None if summary is None else str(summary)


async def test_forgetting_retires_the_memory_and_marks_what_it_came_from(
    couples: Couples, db: PostgresDatabase
) -> None:
    couple = await couples.create()
    chat = await chat_of(couples, couple, 3)
    memory = await keep(couples, couple, chat, [chat.said[0]], "Tiene un perro.")
    bruno = couple.actor(couple.bruno)

    await forget(db, bruno, memory)

    assert await deleted(couples, memory)
    # Its source message and the pet's answer to it, which could echo it.
    assert await forgotten(couples, [chat.said[0], chat.answered[0]]) == [True, True]
    # The rest of the conversation is not touched.
    rest = [*chat.said[1:], *chat.answered[1:]]
    assert await forgotten(couples, rest) == [False] * 4
    assert (await list_recollections(bruno, db=db)).mine == ()


async def test_a_source_that_is_the_pets_answer_marks_the_message_it_answered(
    couples: Couples, db: PostgresDatabase
) -> None:
    couple = await couples.create()
    chat = await chat_of(couples, couple, 2)
    memory = await keep(couples, couple, chat, [chat.answered[1]], "Algo.")

    await forget(db, couple.actor(couple.bruno), memory)

    assert await forgotten(couples, [chat.said[1], chat.answered[1]]) == [True, True]
    assert await forgotten(couples, [chat.said[0], chat.answered[0]]) == [False] * 2


async def test_the_memories_that_cite_a_forgotten_message_go_with_it(
    couples: Couples, db: PostgresDatabase
) -> None:
    couple = await couples.create()
    chat = await chat_of(couples, couple, 3)
    forgotten_one = await keep(couples, couple, chat, [chat.said[0]], "Perro.")
    sibling = await keep(
        couples, couple, chat, [chat.said[0], chat.said[1]], "Perro llamado Rex."
    )
    replaced_sibling = await keep(
        couples, couple, chat, [chat.said[0]], "Perro viejo.", superseded=True
    )
    shared_sibling = await keep(
        couples,
        couple,
        chat,
        [chat.said[0]],
        "Perro, dicho a ella.",
        visibility="couple",
    )
    episode = await keep(
        couples,
        couple,
        chat,
        list(chat.said),
        "Hablaron de su perro y de su trabajo.",
        kind="episode",
    )
    unrelated = await keep(couples, couple, chat, [chat.said[2]], "Trabaja en casa.")
    elsewhere = await keep(couples, couple, None, [], "Sin origen.")
    bruno = couple.actor(couple.bruno)

    await forget(db, bruno, forgotten_one)

    for retired in (forgotten_one, sibling, replaced_sibling, shared_sibling, episode):
        assert await deleted(couples, retired)
    assert not await deleted(couples, unrelated)
    assert not await deleted(couples, elsewhere)
    kept = {m.id for m in (await list_recollections(bruno, db=db)).mine}
    # (The memory that replaced the sibling is a fixture's, and is not about it.)
    assert {unrelated, elsewhere} <= kept
    assert kept.isdisjoint({forgotten_one, sibling, shared_sibling, episode})
    # What the sibling cited besides is not what was forgotten.
    assert await forgotten(couples, [chat.said[1]]) == [False]
    assert await forgotten(couples, [chat.said[0]]) == [True]


async def test_forgetting_a_shared_memory_takes_it_from_the_partner_too(
    couples: Couples, db: PostgresDatabase
) -> None:
    couple = await couples.create()
    chat = await chat_of(couples, couple, 1)
    memory = await keep(
        couples, couple, chat, [chat.said[0]], "Plan.", visibility="couple"
    )
    alice = couple.actor(couple.alice)
    assert [
        m.id for m in (await list_recollections(alice, db=db)).shared_with_my_pet
    ] == [memory]

    await forget(db, couple.actor(couple.bruno), memory)

    assert (await list_recollections(alice, db=db)).shared_with_my_pet == ()


async def test_the_summary_of_a_conversation_with_a_forgotten_message_is_dropped(
    couples: Couples, db: PostgresDatabase
) -> None:
    couple = await couples.create()
    chat = await chat_of(couples, couple, 2, summary=True)
    other = await chat_of(couples, couple, 2, summary=True)
    memory = await keep(couples, couple, chat, [chat.said[0]], "Perro.")

    await forget(db, couple.actor(couple.bruno), memory)

    assert await summary_of(couples, chat) is None
    through = await couples.admin.fetch(
        "select summary_through_message_id as value from app.conversations "
        "where id = $1",
        chat.id,
    )
    assert through[0]["value"] is None
    # Another conversation of the same person keeps its own.
    assert await summary_of(couples, other) == "Contó cosas."


async def test_the_forgotten_messages_stay_in_the_history(
    couples: Couples, db: PostgresDatabase
) -> None:
    couple = await couples.create()
    chat = await chat_of(couples, couple, 2)
    memory = await keep(couples, couple, chat, [chat.said[0]], "Perro.")
    bruno = couple.actor(couple.bruno)

    await forget(db, bruno, memory)

    page = await list_messages(
        bruno, couple.pet_of_alice.id, before=None, db=db, clock=FixedClock(T0)
    )
    assert [m.id for m in page.messages] == [*sorted([*chat.said, *chat.answered])]
    assert page.messages[0].text == "Cuento 0"


async def test_forgetting_the_same_memory_twice_changes_nothing_and_does_not_fail(
    couples: Couples, db: PostgresDatabase
) -> None:
    couple = await couples.create()
    chat = await chat_of(couples, couple, 1)
    memory = await keep(couples, couple, chat, [chat.said[0]], "Perro.")
    bruno = couple.actor(couple.bruno)
    await forget(db, bruno, memory)
    stamp = await couples.admin.fetch(
        "select deleted_at from app.memories where id = $1", memory
    )

    await forget(db, bruno, memory)

    again = await couples.admin.fetch(
        "select deleted_at from app.memories where id = $1", memory
    )
    assert again[0]["deleted_at"] == stamp[0]["deleted_at"]


async def test_the_partner_cannot_forget_what_the_speaker_already_forgot(
    couples: Couples, db: PostgresDatabase
) -> None:
    couple = await couples.create()
    memory = await keep(couples, couple, None, [], "Perro.")
    await forget(db, couple.actor(couple.bruno), memory)

    with pytest.raises(MemoryNotFoundError):
        await forget(db, couple.actor(couple.alice), memory)


async def test_forgetting_a_memory_forgets_the_older_versions_it_replaced(
    couples: Couples, db: PostgresDatabase
) -> None:
    couple = await couples.create()
    chat = await chat_of(couples, couple, 3)
    # "Le gusta el sushi" (first message) was corrected by "el sushi y el ramen"
    # (from the second), which was corrected by a third version.
    first = await keep(couples, couple, chat, [chat.said[0]], "Le gusta el sushi.")
    second = await keep(couples, couple, chat, [chat.said[1]], "Le gusta el ramen.")
    third = await keep(
        couples, couple, chat, [chat.said[2]], "Le gusta el sushi y el ramen."
    )
    unrelated = await keep(couples, couple, None, [], "Tiene un perro.")
    for old, new in ((first, second), (second, third)):
        await couples.admin.execute(
            "update app.memories set superseded_by = $2 where id = $1", old, new
        )

    await forget(db, couple.actor(couple.bruno), third)

    for retired in (first, second, third):
        assert await deleted(couples, retired)
    assert not await deleted(couples, unrelated)
    # What the older versions came from is forgotten too, with the pet's answers.
    assert await forgotten(couples, [*chat.said, *chat.answered]) == [True] * 6


async def test_a_replaced_or_unknown_memory_is_not_found(
    couples: Couples, db: PostgresDatabase
) -> None:
    couple = await couples.create()
    replaced = await keep(couples, couple, None, [], "Vieja.", superseded=True)
    bruno = couple.actor(couple.bruno)

    for target in (replaced, MemoryId(UUID(int=9))):
        with pytest.raises(MemoryNotFoundError):
            await forget(db, bruno, target)

    assert not await deleted(couples, replaced)


@pytest.mark.parametrize("visibility", ["speaker", "couple"])
async def test_the_other_person_forgets_nothing_they_did_not_tell(
    couples: Couples, db: PostgresDatabase, visibility: str
) -> None:
    couple = await couples.create()
    chat = await chat_of(couples, couple, 2, summary=True)
    memory = await keep(
        couples, couple, chat, [chat.said[0]], "De Bruno.", visibility=visibility
    )
    sibling = await keep(couples, couple, chat, [chat.said[0]], "Más de Bruno.")

    with pytest.raises(MemoryNotFoundError):
        await forget(db, couple.actor(couple.alice), memory)

    assert not await deleted(couples, memory)
    assert not await deleted(couples, sibling)
    assert await forgotten(couples, [*chat.said, *chat.answered]) == [False] * 4
    assert await summary_of(couples, chat) == "Contó cosas."


async def test_a_memory_that_cites_a_message_of_another_person_marks_only_the_callers(
    couples: Couples, db: PostgresDatabase
) -> None:
    couple = await couples.create()
    mine = await chat_of(couples, couple, 1)
    alices = await chat_of(couples, couple, 1, speaker=couple.alice, summary=True)
    # What the extraction never writes, but a bug could: a source that is not Bruno's.
    memory = await keep(
        couples, couple, mine, [mine.said[0], alices.said[0]], "Mezcla."
    )

    await forget(db, couple.actor(couple.bruno), memory)

    assert await forgotten(couples, [mine.said[0], mine.answered[0]]) == [True, True]
    assert await forgotten(couples, [alices.said[0], alices.answered[0]]) == [False] * 2
    assert await summary_of(couples, alices) == "Contó cosas."


async def test_a_second_couple_forgets_nothing_of_the_first(
    couples: Couples, db: PostgresDatabase
) -> None:
    ours, theirs = await couples.create(), await couples.create()
    chat = await chat_of(couples, theirs, 2, summary=True)
    private = await keep(couples, theirs, chat, [chat.said[0]], "Suya.")
    shared = await keep(
        couples, theirs, chat, [chat.said[1]], "Compartida.", visibility="couple"
    )
    ours_bruno: Mapping[str, object] = ours.actor(ours.bruno).claims
    theirs_bruno: Mapping[str, object] = theirs.actor(theirs.bruno).claims
    # The person of one couple with the claim of the other, both ways.
    mixed = UserActor(
        user_id=ours.bruno, claims={**ours_bruno, "couple_id": str(theirs.id)}
    )
    mixed_with_their_person = UserActor(
        user_id=theirs.bruno, claims={**theirs_bruno, "couple_id": str(ours.id)}
    )
    actors = [
        ours.actor(ours.alice),
        ours.actor(ours.bruno),
        mixed,
        mixed_with_their_person,
    ]

    for actor in actors:
        for target in (private, shared):
            with pytest.raises(MemoryNotFoundError):
                await forget(db, actor, target)

    assert not await deleted(couples, private)
    assert not await deleted(couples, shared)
    assert await forgotten(couples, [*chat.said, *chat.answered]) == [False] * 4
    assert await summary_of(couples, chat) == "Contó cosas."


async def test_a_token_without_the_second_factor_forgets_nothing(
    couples: Couples, db: PostgresDatabase
) -> None:
    couple = await couples.create()
    memory = await keep(couples, couple, None, [], "Perro.")

    with pytest.raises(MemoryNotFoundError):
        await forget(db, couple.actor(couple.bruno, aal="aal1"), memory)

    assert not await deleted(couples, memory)


# A memory the extraction dropped (action «delete», ADR 0026) is retired but was not
# forgotten by the person: pressing «Olvida esto» on it, from a list read before, must
# still forget what it came from.


async def discard(couples: Couples, memory: MemoryId) -> None:
    await couples.admin.execute(
        "update app.memories set deleted_at = now() where id = $1", memory
    )


async def deleted_at(couples: Couples, memory: MemoryId) -> datetime:
    rows = await couples.admin.fetch(
        "select deleted_at from app.memories where id = $1", memory
    )
    stamp = rows[0]["deleted_at"]
    assert isinstance(stamp, datetime)
    return stamp


async def test_a_memory_the_extraction_discarded_is_still_forgotten_with_what_cites_it(
    couples: Couples, db: PostgresDatabase
) -> None:
    couple = await couples.create()
    chat = await chat_of(couples, couple, 2, summary=True)
    dropped = await keep(couples, couple, chat, [chat.said[0]], "Ana está embarazada.")
    shared = await keep(
        couples,
        couple,
        chat,
        [chat.said[0]],
        "Ana espera un bebé.",
        visibility="couple",
    )
    await discard(couples, dropped)
    stamp = await deleted_at(couples, dropped)
    bruno = couple.actor(couple.bruno)

    await forget(db, bruno, dropped)

    assert await forgotten(couples, [chat.said[0], chat.answered[0]]) == [True, True]
    assert await forgotten(couples, [chat.said[1], chat.answered[1]]) == [False] * 2
    assert await deleted(couples, shared)
    assert (await list_recollections(bruno, db=db)).mine == ()
    assert (
        await list_recollections(couple.actor(couple.alice), db=db)
    ).shared_with_my_pet == ()
    assert await summary_of(couples, chat) is None
    # The memory was already retired: its moment stays, and a second press is the same.
    assert await deleted_at(couples, dropped) == stamp
    await forget(db, bruno, dropped)
    assert await deleted_at(couples, dropped) == stamp


async def test_the_other_person_forgets_nothing_through_a_discarded_memory(
    couples: Couples, db: PostgresDatabase
) -> None:
    couple = await couples.create()
    chat = await chat_of(couples, couple, 1, summary=True)
    dropped = await keep(couples, couple, chat, [chat.said[0]], "De Bruno.")
    sibling = await keep(couples, couple, chat, [chat.said[0]], "Más de Bruno.")
    await discard(couples, dropped)

    with pytest.raises(MemoryNotFoundError):
        await forget(db, couple.actor(couple.alice), dropped)

    assert not await deleted(couples, sibling)
    assert await forgotten(couples, [chat.said[0], chat.answered[0]]) == [False] * 2
    assert await summary_of(couples, chat) == "Contó cosas."


async def test_a_memory_replaced_before_the_forgetting_starts_is_not_forgotten(
    couples: Couples, db: PostgresDatabase
) -> None:
    couple = await couples.create()
    chat = await chat_of(couples, couple, 1)
    old = await keep(couples, couple, chat, [chat.said[0]], "Vieja.", superseded=True)
    bruno = couple.actor(couple.bruno)

    # What the use case does after its own read, when another conversation replaced
    # the memory in between: the data layer says there is nothing to forget.
    async with db.transaction(bruno) as tx:
        found = await tx.recollections.forget(old, bruno.user_id)

    assert not found
    assert not await deleted(couples, old)
    assert await forgotten(couples, [chat.said[0], chat.answered[0]]) == [False] * 2


async def blocked_by(holder: Connection) -> None:
    """Wait until a session waits on a lock `holder` holds: the race is set. It asks
    from another session, since a transaction sees the activity it first read."""
    pid = int_at((await holder.fetch("select pg_backend_pid() as pid"))[0], "pid")
    watcher = await connect(ADMIN_URL)
    try:
        async with asyncio.timeout(10):
            while True:
                rows = await watcher.fetch(
                    "select count(*) as value from pg_stat_activity "
                    "where $1 = any(pg_blocking_pids(pid))",
                    pid,
                )
                if int_at(rows[0], "value") >= 1:
                    return
                await asyncio.sleep(0.01)
    finally:
        await watcher.close()


async def test_a_memory_replaced_while_the_forgetting_waits_is_not_forgotten(
    couples: Couples, db: PostgresDatabase
) -> None:
    couple = await couples.create()
    chat = await chat_of(couples, couple, 1)
    old = await keep(couples, couple, chat, [chat.said[0]], "Embarazada.")
    newer = await keep(couples, couple, None, [], "Ya no.")
    holder = await connect(ADMIN_URL)
    try:
        async with holder.transaction():
            # Another conversation's extraction is replacing the memory: it holds it.
            await holder.execute(
                "select 1 from app.memories where id = $1 for update", old
            )
            pending = asyncio.ensure_future(forget(db, couple.actor(couple.bruno), old))
            await blocked_by(holder)
            await holder.execute(
                "update app.memories set superseded_by = $2 where id = $1", old, newer
            )
        # The forgetting read the memory as active; once it can see it, it is replaced.
        with pytest.raises(MemoryNotFoundError):
            await pending
    finally:
        await holder.close()

    assert not await deleted(couples, old)
    assert not await deleted(couples, newer)
    assert await forgotten(couples, [chat.said[0], chat.answered[0]]) == [False] * 2


async def test_what_the_extraction_stores_while_the_forgetting_waits_is_retired_too(
    couples: Couples, db: PostgresDatabase
) -> None:
    couple = await couples.create()
    chat = await chat_of(couples, couple, 2)
    told = await keep(couples, couple, chat, [chat.said[0]], "Tiene un perro.")
    holder = await connect(ADMIN_URL)
    try:
        async with holder.transaction():
            # The extraction of the conversation holds it while it writes (ADR 0026),
            # and stores a memory that cites the same message.
            await holder.execute(
                "select 1 from app.conversations where id = $1 for update", chat.id
            )
            stored = await keep(
                couples,
                couple,
                chat,
                [chat.said[0]],
                "Su perro se llama Rex.",
                connection=holder,
            )
            pending = asyncio.ensure_future(
                forget(db, couple.actor(couple.bruno), told)
            )
            await blocked_by(holder)
        await pending
    finally:
        await holder.close()

    # The forgetting waited for the extraction to commit, and so it saw what it stored.
    assert await deleted(couples, told)
    assert await deleted(couples, stored)
    assert await forgotten(couples, [chat.said[0], chat.answered[0]]) == [True, True]
