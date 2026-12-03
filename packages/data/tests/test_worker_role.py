"""The worker's login role reaches only the tables its jobs use, and only as far as they
need (TWO-69; Datos y vectores, «Acceso»): no `BYPASSRLS`, policies of its own, and
nothing else in the database.
"""

from collections.abc import AsyncIterator
from uuid import UUID, uuid4

import pytest
from conftest import API_URL, WORKER_URL, Couples, TestCouple

from twochi_application.actors import UserActor
from twochi_application.jobs import TurnRecorded
from twochi_application.sessions import record_turn
from twochi_application.testing import FakeSessionSummarizer
from twochi_data.database import PostgresDatabase
from twochi_data.sql import Connection, bool_at, connect, int_at, text_at, uuid_at
from twochi_domain.ids import ConversationId, UserId

pytestmark = pytest.mark.anyio

# What the worker may read, and the only columns it may write.
READS = {"conversations", "messages", "memories"}
# Who a conversation is between and when it is, for the extraction of its memories
# (TWO-72): these columns only, of tables it cannot read as a whole.
READ_COLUMNS = {
    ("app.couples", "id"),
    ("app.couples", "timezone"),
    ("app.pets", "id"),
    ("app.pets", "represents_user_id"),
    ("app.profiles", "user_id"),
    ("app.profiles", "display_name"),
}
MEMORY_INSERTS = {
    "couple_id",
    "pet_id",
    "subject_user_id",
    "speaker_user_id",
    "visibility",
    "kind",
    "content",
    "content_hash",
    "importance",
    "occurred_at",
    "source_conversation_id",
    "source_message_ids",
    "embedding",
    "embedding_model",
    "extraction_version",
    "created_at",
}
MEMORY_UPDATES = {"superseded_by", "deleted_at"}
WRITES = {
    ("conversations", "summary"),
    ("conversations", "summary_through_message_id"),
    ("conversations", "memory_extracted_at"),
    ("conversations", "extraction_version"),
    ("conversations", "extraction_failures"),
    ("conversations", "extraction_failed_at"),
    # The shadow screening of what a person said (TWO-73).
    ("messages", "screening"),
    *(("memories", column) for column in MEMORY_INSERTS | MEMORY_UPDATES),
}
DENIED = r"permission denied|must be|not permitted"
PRIVILEGES = (
    "select",
    "insert",
    "update",
    "delete",
    "truncate",
    "references",
    "trigger",
)


@pytest.fixture
async def worker() -> AsyncIterator[Connection]:
    connection = await connect(WORKER_URL)
    try:
        yield connection
    finally:
        await connection.close()


async def conversation_with_messages(
    couples: Couples, couple: TestCouple
) -> tuple[ConversationId, int, int]:
    """A conversation with one message kept and one forgotten."""
    conversation = ConversationId(uuid4())
    await couples.admin.execute(
        "insert into app.conversations (id, couple_id, pet_id, user_id, mode) "
        "values ($1, $2, $3, $4, 'normal')",
        conversation,
        couple.id,
        couple.pet_of_alice.id,
        couple.bruno,
    )
    ids: list[int] = []
    for text, forgotten in (("visible", False), ("olvidado", True)):
        rows = await couples.admin.fetch(
            "insert into app.messages (couple_id, conversation_id, user_id, role, "
            "content, status, client_message_id, forgotten_at) "
            "values ($1, $2, $3, 'user', $4, 'done', $5, "
            "case when $6 then now() end) returning id",
            couple.id,
            conversation,
            couple.bruno,
            text,
            f"m-{uuid4()}",
            forgotten,
        )
        ids.append(int_at(rows[0], "id"))
    return conversation, ids[0], ids[1]


async def test_the_role_has_no_special_attributes(worker: Connection) -> None:
    (row,) = await worker.fetch(
        "select rolcanlogin, rolbypassrls, rolsuper, rolcreaterole, rolcreatedb, "
        "rolinherit, rolreplication from pg_roles where rolname = 'twochi_worker'"
    )

    assert bool_at(row, "rolcanlogin")
    for attribute in (
        "rolbypassrls",
        "rolsuper",
        "rolcreaterole",
        "rolcreatedb",
        "rolinherit",
        "rolreplication",
    ):
        assert not bool_at(row, attribute), attribute
    members = await worker.fetch(
        "select 1 from pg_auth_members m join pg_roles r on r.oid = m.member "
        "where r.rolname = 'twochi_worker'"
    )
    assert members == []


# The queries below look into every schema the role can use, whichever it is (the
# `where` of each says so): a grant in `public`, an extension's schema or a new one
# would show up as well as one in `app`.


async def test_it_holds_privileges_only_on_its_tables_and_columns(
    worker: Connection,
) -> None:
    tables = await worker.fetch(
        "select n.nspname || '.' || c.relname as name, "
        "c.oid::regclass::text as qualified "
        "from pg_class c join pg_namespace n on n.oid = c.relnamespace "
        "where has_schema_privilege('twochi_worker', n.oid, 'usage') "
        "and n.nspname not in ('pg_catalog', 'information_schema') "
        "and c.relkind in ('r', 'p', 'v', 'm', 'f')"
    )
    held: set[tuple[str, str]] = set()
    for table in tables:
        for privilege in PRIVILEGES:
            allowed = await worker.fetch(
                "select has_table_privilege('twochi_worker', $1, $2) as held",
                text_at(table, "qualified"),
                privilege,
            )
            if bool_at(allowed[0], "held"):
                held.add((text_at(table, "name"), privilege))
    assert held == {(f"app.{table}", "select") for table in READS} | {
        ("app.memories", "delete")
    }

    columns = await worker.fetch(
        "select n.nspname || '.' || c.relname as table_name, a.attname as column_name "
        "from pg_attribute a join pg_class c on c.oid = a.attrelid "
        "join pg_namespace n on n.oid = c.relnamespace "
        "where has_schema_privilege('twochi_worker', n.oid, 'usage') "
        "and n.nspname not in ('pg_catalog', 'information_schema') "
        "and c.relkind in ('r', 'p', 'v', 'm', 'f') "
        "and a.attnum > 0 and not a.attisdropped "
        "and (has_column_privilege('twochi_worker', c.oid, a.attnum, 'update') "
        "  or has_column_privilege('twochi_worker', c.oid, a.attnum, 'insert') "
        "  or has_column_privilege('twochi_worker', c.oid, a.attnum, 'references'))"
    )
    assert {
        (text_at(row, "table_name"), text_at(row, "column_name")) for row in columns
    } == {(f"app.{table}", column) for table, column in WRITES}

    # A column granted on its own, in a table the role cannot read as a whole.
    lone = await worker.fetch(
        "select n.nspname || '.' || c.relname || '.' || a.attname as name "
        "from pg_attribute a join pg_class c on c.oid = a.attrelid "
        "join pg_namespace n on n.oid = c.relnamespace "
        "where has_schema_privilege('twochi_worker', n.oid, 'usage') "
        "and n.nspname not in ('pg_catalog', 'information_schema') "
        "and c.relkind in ('r', 'p', 'v', 'm', 'f') "
        "and a.attnum > 0 and not a.attisdropped "
        "and has_column_privilege('twochi_worker', c.oid, a.attnum, 'select') "
        "and not has_table_privilege('twochi_worker', c.oid, 'select')"
    )
    assert {text_at(row, "name") for row in lone} == {
        f"{table}.{column}" for table, column in READ_COLUMNS
    }


async def test_it_holds_no_privilege_on_any_sequence(worker: Connection) -> None:
    rows = await worker.fetch(
        "select n.nspname || '.' || c.relname as name "
        "from pg_class c join pg_namespace n on n.oid = c.relnamespace "
        "where has_schema_privilege('twochi_worker', n.oid, 'usage') "
        "and n.nspname not in ('pg_catalog', 'information_schema') "
        "and c.relkind = 'S' "
        "and (has_sequence_privilege('twochi_worker', c.oid, 'usage') "
        "  or has_sequence_privilege('twochi_worker', c.oid, 'select') "
        "  or has_sequence_privilege('twochi_worker', c.oid, 'update'))"
    )

    assert [text_at(row, "name") for row in rows] == []


async def test_it_runs_no_function_of_any_schema(worker: Connection) -> None:
    rows = await worker.fetch(
        "select p.oid::regprocedure::text as name from pg_proc p "
        "join pg_namespace n on n.oid = p.pronamespace "
        "where has_schema_privilege('twochi_worker', n.oid, 'usage') "
        "and n.nspname not in ('pg_catalog', 'information_schema') "
        "and has_function_privilege('twochi_worker', p.oid, "
        "'execute')"
    )

    assert [text_at(row, "name") for row in rows] == []


async def test_it_reads_every_couples_conversations_but_no_forgotten_message(
    couples: Couples, worker: Connection
) -> None:
    ours, theirs = await couples.create(), await couples.create()
    mine, kept, forgotten = await conversation_with_messages(couples, ours)
    other, _, _ = await conversation_with_messages(couples, theirs)

    seen = await worker.fetch(
        "select id from app.conversations where id = any($1::uuid[])", [mine, other]
    )
    messages = await worker.fetch(
        "select id from app.messages where conversation_id = $1", mine
    )

    assert len(seen) == 2
    assert [int_at(row, "id") for row in messages] == [kept]
    assert forgotten not in [int_at(row, "id") for row in messages]


async def test_it_writes_only_the_summary_of_a_conversation(
    couples: Couples, worker: Connection
) -> None:
    couple = await couples.create()
    conversation, message, _ = await conversation_with_messages(couples, couple)

    changed = await worker.execute(
        "update app.conversations set summary = 'Resumen', "
        "summary_through_message_id = $2 where id = $1",
        conversation,
        message,
    )

    assert changed == "UPDATE 1"
    for statement in (
        "update app.conversations set last_message_at = now() where id = $1",
        "update app.conversations set user_id = user_id where id = $1",
        "delete from app.conversations where id = $1",
    ):
        with pytest.raises(Exception, match="permission denied"):
            await worker.execute(statement, conversation)
    for statement in (
        "update app.messages set content = 'x' where conversation_id = $1",
        "update app.messages set forgotten_at = null where conversation_id = $1",
        "delete from app.messages where conversation_id = $1",
    ):
        with pytest.raises(Exception, match="permission denied"):
            await worker.execute(statement, conversation)


@pytest.mark.parametrize(
    "statement",
    [
        "select asleep from app.pets",
        "select count(*) from app.persona_traits",
        "select count(*) from app.style_samples",
        "select count(*) from app.persona_versions",
        "select quiet_hours_start from app.profiles",
        "select created_at from app.couples",
        "select count(*) from app.pet_events",
        "select count(*) from auth.users",
        "select app.persona_traits_for_turn(gen_random_uuid())",
        "insert into app.couples (timezone) values ('Europe/Madrid')",
        "set role authenticated",
        "set role postgres",
        "create table public.worker_probe (id int)",
        "create schema worker_probe",
        "alter role twochi_worker bypassrls",
    ],
)
async def test_it_reaches_nothing_else(worker: Connection, statement: str) -> None:
    with pytest.raises(Exception, match=DENIED):
        await worker.execute(statement)


async def test_a_person_on_the_workers_connection_acts_as_no_one() -> None:
    database = PostgresDatabase(WORKER_URL, require_tls=False)
    actor = UserActor(user_id=UserId(uuid4()), claims={"role": "authenticated"})
    try:
        with pytest.raises(Exception, match=DENIED):
            async with database.transaction(actor):
                pass
    finally:
        await database.close()


async def test_a_job_on_the_apis_connection_reaches_nothing(couples: Couples) -> None:
    couple = await couples.create()
    conversation, _, _ = await conversation_with_messages(couples, couple)
    database = PostgresDatabase(API_URL, require_tls=False)
    try:
        with pytest.raises(Exception, match="permission denied"):
            await record_turn(
                TurnRecorded(conversation),
                db=database,
                summarizer=FakeSessionSummarizer(),
            )
    finally:
        await database.close()


# The memories (TWO-72): the worker writes only private memories of the person who
# talked in the conversation they come from, and changes an active one only to replace
# or delete it.

VECTOR = "[" + ",".join(["0.1"] * 1024) + "]"
INSERT_MEMORY = (
    "insert into app.memories (couple_id, pet_id, speaker_user_id, visibility, kind, "
    "content, content_hash, importance, source_conversation_id, embedding, "
    "embedding_model, extraction_version) "
    "values ($1, $2, $3, $4, 'fact', $5, md5($5), 5, $6, $7, 'm', 'v')"
)


async def mirror_of(couples: Couples, couple: TestCouple) -> ConversationId:
    conversation = ConversationId(uuid4())
    await couples.admin.execute(
        "insert into app.conversations (id, couple_id, pet_id, user_id, mode) "
        "values ($1, $2, $3, $4, 'mirror')",
        conversation,
        couple.id,
        couple.pet_of_alice.id,
        couple.alice,
    )
    return conversation


async def stored_memory(
    couples: Couples, worker: Connection, couple: TestCouple
) -> tuple[ConversationId, UUID]:
    conversation, _, _ = await conversation_with_messages(couples, couple)
    content = f"Bruno tiene un perro {uuid4()}"
    await worker.execute(
        INSERT_MEMORY,
        couple.id,
        couple.pet_of_alice.id,
        couple.bruno,
        "speaker",
        content,
        conversation,
        VECTOR,
    )
    rows = await couples.admin.fetch(
        "select id from app.memories where content = $1", content
    )
    return conversation, uuid_at(rows[0], "id")


async def test_it_stores_a_private_memory_of_the_person_who_talked(
    couples: Couples, worker: Connection
) -> None:
    couple = await couples.create()
    conversation, _, _ = await conversation_with_messages(couples, couple)

    stored = await worker.execute(
        INSERT_MEMORY,
        couple.id,
        couple.pet_of_alice.id,
        couple.bruno,
        "speaker",
        "Bruno tiene un perro.",
        conversation,
        VECTOR,
    )

    assert stored == "INSERT 0 1"


async def test_it_never_stores_a_memory_that_is_not_private_or_not_from_the_talk(
    couples: Couples, worker: Connection
) -> None:
    ours, theirs = await couples.create(), await couples.create()
    conversation, _, _ = await conversation_with_messages(couples, ours)
    mirror = await mirror_of(couples, ours)
    elsewhere, _, _ = await conversation_with_messages(couples, theirs)
    pet, bruno = ours.pet_of_alice.id, ours.bruno
    attempts: list[tuple[object, ...]] = [
        # Shared with the couple from the start.
        (ours.id, pet, bruno, "couple", "a", conversation, VECTOR),
        # Told by the other person of the couple, not by who talked.
        (ours.id, pet, ours.alice, "speaker", "b", conversation, VECTOR),
        # With no speaker, or no conversation behind it.
        (ours.id, pet, None, "speaker", "c", conversation, VECTOR),
        (ours.id, pet, bruno, "speaker", "d", None, VECTOR),
        # From the mirror, which never makes memories.
        (ours.id, pet, ours.alice, "speaker", "e", mirror, VECTOR),
        # On another pet than the one the conversation was with.
        (ours.id, ours.pet_of_bruno.id, bruno, "speaker", "f", conversation, VECTOR),
        # For another couple, with the conversation of the first.
        (
            theirs.id,
            theirs.pet_of_alice.id,
            theirs.bruno,
            "speaker",
            "g",
            conversation,
            VECTOR,
        ),
        # From another couple's conversation.
        (ours.id, pet, bruno, "speaker", "h", elsewhere, VECTOR),
    ]

    for attempt in attempts:
        with pytest.raises(Exception, match=r"row-level security|violates"):
            await worker.execute(INSERT_MEMORY, *attempt)


async def test_it_reads_the_memories_of_every_couple(
    couples: Couples, worker: Connection
) -> None:
    ours, theirs = await couples.create(), await couples.create()
    _, mine = await stored_memory(couples, worker, ours)
    _, other = await stored_memory(couples, worker, theirs)

    rows = await worker.fetch(
        "select id from app.memories where id = any($1::uuid[])", [mine, other]
    )

    assert len(rows) == 2


async def speaking_for(worker: Connection, speaker: UUID) -> None:
    """Tell the policies whose conversation the job is extracting, as the repository
    does at the start of every write."""
    await worker.execute("select set_config('twochi.speaker', $1, false)", str(speaker))


async def test_it_replaces_or_deletes_a_memory_that_is_still_active_only_once(
    couples: Couples, worker: Connection
) -> None:
    couple = await couples.create()
    _, first = await stored_memory(couples, worker, couple)
    _, second = await stored_memory(couples, worker, couple)
    _, third = await stored_memory(couples, worker, couple)
    await speaking_for(worker, couple.bruno)

    assert (
        await worker.execute(
            "update app.memories set deleted_at = now() where id = $1", first
        )
        == "UPDATE 1"
    )
    assert (
        await worker.execute(
            "update app.memories set deleted_at = now() where id = $1", first
        )
        == "UPDATE 0"
    )
    assert (
        await worker.execute(
            "update app.memories set superseded_by = $2 where id = $1", second, third
        )
        == "UPDATE 1"
    )
    assert (
        await worker.execute(
            "update app.memories set superseded_by = $2 where id = $1", second, third
        )
        == "UPDATE 0"
    )


async def test_it_retires_nothing_without_saying_whose_conversation_it_is(
    couples: Couples, worker: Connection
) -> None:
    couple = await couples.create()
    _, memory = await stored_memory(couples, worker, couple)

    changed = await worker.execute(
        "update app.memories set deleted_at = now() where id = $1", memory
    )

    assert changed == "UPDATE 0"


async def test_it_retires_only_what_the_speaker_of_the_job_told(
    couples: Couples, worker: Connection
) -> None:
    ours, theirs = await couples.create(), await couples.create()
    _, mine = await stored_memory(couples, worker, ours)
    _, other_couples = await stored_memory(couples, worker, theirs)
    # The other person of the same couple told this one, in private, to the same pet.
    elsewhere = await couples.admin.fetch(
        "insert into app.memories (couple_id, pet_id, speaker_user_id, kind, content, "
        "content_hash, importance, embedding, embedding_model, extraction_version) "
        "values ($1, $2, $3, 'fact', 'Otra.', md5('Otra.'), 5, $4, 'm', "
        "'v') "
        "returning id",
        ours.id,
        ours.pet_of_alice.id,
        ours.alice,
        VECTOR,
    )
    alices = uuid_at(elsewhere[0], "id")
    await speaking_for(worker, ours.bruno)

    for other in (alices, other_couples):
        assert (
            await worker.execute(
                "update app.memories set deleted_at = now() where id = $1", other
            )
            == "UPDATE 0"
        )
    assert (
        await worker.execute(
            "update app.memories set deleted_at = now() where id = $1", mine
        )
        == "UPDATE 1"
    )


async def test_it_never_retires_a_memory_shared_with_the_couple(
    couples: Couples, worker: Connection
) -> None:
    couple = await couples.create()
    _, memory = await stored_memory(couples, worker, couple)
    await couples.admin.execute(
        "update app.memories set visibility = 'couple' where id = $1", memory
    )
    await speaking_for(worker, couple.bruno)

    changed = await worker.execute(
        "update app.memories set deleted_at = now() where id = $1", memory
    )

    assert changed == "UPDATE 0"


async def test_a_memory_is_replaced_only_by_one_of_the_same_pet_and_speaker(
    couples: Couples, worker: Connection
) -> None:
    ours, theirs = await couples.create(), await couples.create()
    _, old = await stored_memory(couples, worker, ours)
    _, foreign = await stored_memory(couples, worker, theirs)
    _, own = await stored_memory(couples, worker, ours)
    other_pet = await couples.admin.fetch(
        "insert into app.memories (couple_id, pet_id, speaker_user_id, kind, content, "
        "content_hash, importance, embedding, embedding_model, extraction_version) "
        "values ($1, $2, $3, 'fact', 'Mascota.', md5('Mascota.'), 5, $4, "
        "'m', 'v') returning id",
        ours.id,
        ours.pet_of_bruno.id,
        ours.bruno,
        VECTOR,
    )
    await speaking_for(worker, ours.bruno)
    update = "update app.memories set superseded_by = $2 where id = $1"

    for replacement in (foreign, uuid_at(other_pet[0], "id"), old):
        with pytest.raises(Exception, match="row-level security"):
            await worker.execute(update, old, replacement)
    assert await worker.execute(update, old, own) == "UPDATE 1"


@pytest.mark.parametrize(
    "statement",
    [
        "update app.memories set content = 'otro' where id = $1",
        "update app.memories set visibility = 'couple' where id = $1",
        "update app.memories set speaker_user_id = subject_user_id where id = $1",
        "update app.memories set embedding = embedding where id = $1",
        "update app.memories set access_count = 1 where id = $1",
        "truncate app.memories",
    ],
)
async def test_it_changes_nothing_else_of_a_memory(
    couples: Couples, worker: Connection, statement: str
) -> None:
    couple = await couples.create()
    _, memory = await stored_memory(couples, worker, couple)

    arguments = (memory,) if "$1" in statement else ()
    with pytest.raises(Exception, match="permission denied"):
        await worker.execute(statement, *arguments)


async def test_it_marks_a_conversation_extracted_but_never_a_mirror_one(
    couples: Couples, worker: Connection
) -> None:
    couple = await couples.create()
    conversation, _, _ = await conversation_with_messages(couples, couple)
    mirror = await mirror_of(couples, couple)
    mark = (
        "update app.conversations set memory_extracted_at = now(), "
        "extraction_version = 'v' where id = $1"
    )

    assert await worker.execute(mark, conversation) == "UPDATE 1"
    with pytest.raises(Exception, match="violates check constraint"):
        await worker.execute(mark, mirror)


# The purge (TWO-124): a forgotten memory is deleted for good once the grace has run
# out. The role may delete only what was retired 29 days ago or more (TWO-134); the 30
# days are the sweep's rule, and the day less is the margin for a clock that is off.


async def forgotten_memory(
    couples: Couples, worker: Connection, couple: TestCouple
) -> UUID:
    _, memory = await stored_memory(couples, worker, couple)
    await couples.admin.execute(
        "update app.memories set deleted_at = now() - interval '31 days' where id = $1",
        memory,
    )
    return memory


async def test_it_deletes_a_forgotten_memory(
    couples: Couples, worker: Connection
) -> None:
    couple = await couples.create()
    memory = await forgotten_memory(couples, worker, couple)

    deleted = await worker.execute("delete from app.memories where id = $1", memory)

    assert deleted == "DELETE 1"


async def test_it_deletes_no_memory_that_is_still_kept(
    couples: Couples, worker: Connection
) -> None:
    couple = await couples.create()
    _, active = await stored_memory(couples, worker, couple)
    _, replaced = await stored_memory(couples, worker, couple)
    await couples.admin.execute(
        "update app.memories set superseded_by = $2 where id = $1", replaced, active
    )
    shared = await couples.admin.fetch(
        "insert into app.memories (couple_id, pet_id, speaker_user_id, "
        "visibility, kind, content, content_hash, importance, embedding, "
        "embedding_model, extraction_version) "
        "values ($1, $2, $3, 'couple', 'fact', 'Plan.', md5('Plan.'), 5, $4, 'm', 'v') "
        "returning id",
        couple.id,
        couple.pet_of_alice.id,
        couple.bruno,
        VECTOR,
    )

    for memory in (active, replaced, uuid_at(shared[0], "id")):
        deleted = await worker.execute("delete from app.memories where id = $1", memory)
        assert deleted == "DELETE 0"


async def test_deleting_a_memory_takes_the_ones_it_replaced_with_it(
    couples: Couples, worker: Connection
) -> None:
    couple = await couples.create()
    _, old = await stored_memory(couples, worker, couple)
    _, current = await stored_memory(couples, worker, couple)
    _, other = await stored_memory(couples, worker, couple)
    await couples.admin.execute(
        "update app.memories set superseded_by = $2 where id = $1", old, current
    )
    await couples.admin.execute(
        "update app.memories set deleted_at = now() - interval '31 days' where id = $1",
        current,
    )

    await worker.execute("delete from app.memories where id = $1", current)

    left = await couples.admin.fetch(
        "select id from app.memories where id = any($1::uuid[])", [old, current, other]
    )
    # What the forgotten one replaced would otherwise come back as active.
    assert [uuid_at(row, "id") for row in left] == [other]


# The purge may not take what was just retired (TWO-134). The code purges after 30 days;
# the role deletes a retired memory from the 29th day on, a day of margin for a clock
# that is off, and not a minute earlier. It still reads what was retired, as the
# extraction needs to (ADR 0030, «La purga»).


async def retired_memory(
    couples: Couples, worker: Connection, couple: TestCouple, *, days: int
) -> UUID:
    _, memory = await stored_memory(couples, worker, couple)
    await couples.admin.execute(
        "update app.memories set deleted_at = now() - make_interval(days => $2) "
        "where id = $1",
        memory,
        days,
    )
    return memory


@pytest.mark.parametrize("days", [0, 10, 28])
async def test_it_does_not_delete_what_was_retired_less_than_29_days_ago(
    couples: Couples, worker: Connection, days: int
) -> None:
    couple = await couples.create()
    memory = await retired_memory(couples, worker, couple, days=days)

    deleted = await worker.execute("delete from app.memories where id = $1", memory)

    assert deleted == "DELETE 0"
    left = await couples.admin.fetch(
        "select id from app.memories where id = $1", memory
    )
    assert len(left) == 1


@pytest.mark.parametrize("days", [29, 30, 31, 90])
async def test_it_deletes_what_was_retired_long_enough_ago(
    couples: Couples, worker: Connection, days: int
) -> None:
    couple = await couples.create()
    memory = await retired_memory(couples, worker, couple, days=days)

    deleted = await worker.execute("delete from app.memories where id = $1", memory)

    assert deleted == "DELETE 1"


@pytest.mark.parametrize("days", [0, 10, 31])
async def test_it_still_reads_what_was_retired_as_the_extraction_needs(
    couples: Couples, worker: Connection, days: int
) -> None:
    # The deduplication by hash reads retired memories, and retiring one writes a row
    # that the role must still see: the read policy stays as it is (ADR 0030).
    couple = await couples.create()
    memory = await retired_memory(couples, worker, couple, days=days)

    rows = await worker.fetch("select content from app.memories where id = $1", memory)

    assert len(rows) == 1


async def test_a_new_memory_with_the_hash_of_one_forgotten_a_few_days_ago_is_not_stored(
    couples: Couples, worker: Connection
) -> None:
    # The unique key keeps what was forgotten from coming back: the insert of the
    # extraction meets it, does nothing and fails nothing.
    couple = await couples.create()
    memory = await retired_memory(couples, worker, couple, days=10)
    (row,) = await couples.admin.fetch(
        "select content, content_hash, source_conversation_id from app.memories "
        "where id = $1",
        memory,
    )

    inserted = await worker.fetch(
        "insert into app.memories (couple_id, pet_id, speaker_user_id, visibility, "
        "kind, content, content_hash, importance, source_conversation_id, embedding, "
        "embedding_model, extraction_version) "
        "values ($1, $2, $3, 'speaker', 'fact', $4, $5, 5, $6, $7, 'm', 'v') "
        "on conflict (pet_id, content_hash) do nothing returning id",
        couple.id,
        couple.pet_of_alice.id,
        couple.bruno,
        text_at(row, "content"),
        text_at(row, "content_hash"),
        uuid_at(row, "source_conversation_id"),
        VECTOR,
    )

    assert inserted == []


# The shadow screening (TWO-73): the scores of what a person said, written once, never
# of a forgotten message or of the pet's own answer, and never anything else of it.

SCORES = (
    '{"prompt_attack": {"jailbreak": 0.8}, "content": {"hate": 0.0}, '
    '"pii": [], "pii_truncated": false}'
)
SCREEN = "update app.messages set screening = $2::jsonb where id = $1"


async def exchange_of(
    couples: Couples, couple: TestCouple
) -> tuple[ConversationId, int, int]:
    """A conversation with a message of Bruno and the pet's answer to it."""
    conversation, said, _ = await conversation_with_messages(couples, couple)
    rows = await couples.admin.fetch(
        "insert into app.messages (couple_id, conversation_id, user_id, role, content, "
        "reply_to, emotion, animation, model) "
        "values ($1, $2, $3, 'pet', 'Hola', $4, 'happy', 'happy', 'm') returning id",
        couple.id,
        conversation,
        couple.bruno,
        said,
    )
    return conversation, said, int_at(rows[0], "id")


async def test_it_writes_the_screening_of_a_message_of_the_person_once(
    couples: Couples, worker: Connection
) -> None:
    couple = await couples.create()
    _, said, _ = await exchange_of(couples, couple)

    first = await worker.execute(SCREEN, said, SCORES)
    again = await worker.execute(SCREEN, said, '{"content": {"hate": 1.0}}')

    assert first == "UPDATE 1"
    assert again == "UPDATE 0"
    rows = await couples.admin.fetch(
        "select screening->'prompt_attack'->>'jailbreak' as jailbreak "
        "from app.messages where id = $1",
        said,
    )
    assert rows[0]["jailbreak"] == "0.8"


async def test_it_screens_no_answer_of_the_pet_and_no_forgotten_message(
    couples: Couples, worker: Connection
) -> None:
    couple = await couples.create()
    conversation, _, answered = await exchange_of(couples, couple)
    forgotten = (
        await couples.admin.fetch(
            "select id from app.messages where conversation_id = $1 "
            "and forgotten_at is not null",
            conversation,
        )
    )[0]

    assert await worker.execute(SCREEN, answered, SCORES) == "UPDATE 0"
    assert await worker.execute(SCREEN, int_at(forgotten, "id"), SCORES) == "UPDATE 0"
    rows = await couples.admin.fetch(
        "select count(*) as n from app.messages where screening is not null "
        "and conversation_id = $1",
        conversation,
    )
    assert int_at(rows[0], "n") == 0


@pytest.mark.parametrize("scores", ["[]", "1", '"x"', "null"])
async def test_the_screening_is_an_object_or_nothing(
    couples: Couples, worker: Connection, scores: str
) -> None:
    couple = await couples.create()
    _, said, _ = await exchange_of(couples, couple)

    with pytest.raises(Exception, match="violates check constraint"):
        await worker.execute(SCREEN, said, scores)


@pytest.mark.parametrize(
    "statement",
    [
        "update app.messages set content = 'x', screening = '{}'::jsonb "
        "where conversation_id = $1",
        "update app.messages set status = 'done' where conversation_id = $1",
        "update app.messages set cost_usd = 0 where conversation_id = $1",
        "insert into app.messages (couple_id, conversation_id, user_id, role, "
        "content, status, client_message_id, screening) "
        "select couple_id, id, user_id, 'user', 'x', 'done', 'w', '{}'::jsonb "
        "from app.conversations where id = $1",
    ],
)
async def test_the_screening_is_the_only_column_of_a_message_it_writes(
    couples: Couples, worker: Connection, statement: str
) -> None:
    couple = await couples.create()
    conversation, _, _ = await exchange_of(couples, couple)

    with pytest.raises(Exception, match="permission denied"):
        await worker.execute(statement, conversation)
