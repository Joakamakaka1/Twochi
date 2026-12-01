"""The worker's login role reaches only the tables its jobs use, and only as far as they
need (TWO-69; Datos y vectores, «Acceso»): no `BYPASSRLS`, policies of its own, and
nothing else in the database.
"""

from collections.abc import AsyncIterator
from uuid import uuid4

import pytest
from conftest import API_URL, WORKER_URL, Couples, TestCouple

from twochi_application.actors import UserActor
from twochi_application.jobs import TurnRecorded
from twochi_application.sessions import record_turn
from twochi_application.testing import FakeSessionSummarizer
from twochi_data.database import PostgresDatabase
from twochi_data.sql import Connection, bool_at, connect, int_at, text_at
from twochi_domain.ids import ConversationId, UserId

pytestmark = pytest.mark.anyio

# What the worker may read, and the only columns it may write.
READS = {"conversations", "messages"}
WRITES = {("conversations", "summary"), ("conversations", "summary_through_message_id")}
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
    assert held == {(f"app.{table}", "select") for table in READS}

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
    assert [text_at(row, "name") for row in lone] == []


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
        "select count(*) from app.pets",
        "select count(*) from app.persona_traits",
        "select count(*) from app.style_samples",
        "select count(*) from app.persona_versions",
        "select count(*) from app.profiles",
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
