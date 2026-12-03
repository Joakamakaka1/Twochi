"""RLS and roles straight in SQL, as the browser's token would reach them."""

import json
from collections.abc import Mapping
from uuid import UUID

import pytest
from conftest import ADMIN_URL, API_URL, WORKER_URL, Couples, TestCouple

from twochi_data.sql import Connection, bool_at, connect, int_at, text_at, uuid_at
from twochi_domain.ids import UserId

pytestmark = pytest.mark.anyio

TABLES = [
    "couples",
    "profiles",
    "pets",
    "pet_needs",
    "pet_events",
    "item_affinities",
    "persona_traits",
    "style_samples",
    "persona_versions",
    "conversations",
    "messages",
    "feedback",
    "memories",
    "memory_retrievals",
]

# Local Supabase's superuser (fixed local credentials, never a deployed database).
SUPERUSER_URL = ADMIN_URL.replace("postgres:postgres@", "supabase_admin:postgres@", 1)


async def scalar(connection: Connection, query: str, *args: object) -> object:
    rows = await connection.fetch(query, *args)
    return rows[0]["value"]


async def as_authenticated(
    claims: Mapping[str, object], query: str, *args: object, url: str = ADMIN_URL
) -> object:
    """Run one query as a browser token would: role `authenticated` with `claims`.

    The session is the admin's, as the Data API's would be another login role's; with
    `url=API_URL` it is the API's own login role, as in every transaction of the API.
    """
    connection = await connect(url)
    try:
        async with connection.transaction():
            await connection.execute("set local role authenticated")
            await connection.execute(
                "select set_config('request.jwt.claims', $1, true)",
                json.dumps(dict(claims)),
            )
            return await scalar(connection, query, *args)
    finally:
        await connection.close()


async def visible_rows(couple: TestCouple, table: str, *, aal: str) -> object:
    claims = couple.actor(couple.bruno, aal=aal).claims
    return await as_authenticated(
        claims,
        f"select count(*) as value from app.{table}",  # noqa: S608 - fixed table names
    )


async def add_event(couples: Couples, couple: TestCouple) -> None:
    """An event, a taste and a trait on Alice's pet, so every table has a row of the
    couple that Bruno may read."""
    await couples.admin.execute(
        "insert into app.pet_events "
        "(couple_id, pet_id, source, action, rules_version, idempotency_key) "
        "values ($1, $2, 'system', 'birth', 'test', $3)",
        couple.id,
        couple.pet_of_alice.id,
        f"birth:{couple.pet_of_alice.id}",
    )
    await couples.admin.execute(
        "insert into app.item_affinities (couple_id, pet_id, item_key, affinity) "
        "values ($1, $2, 'pizza', 2)",
        couple.id,
        couple.pet_of_alice.id,
    )
    await add_trait(couples, couple, category="likes", key="seed")
    await add_chat(couples, couple)
    # A style sample is read by its author alone: Bruno's own, on his pet.
    await add_sample(couples, couple, by_alice=False)
    # A memory is read by who told it: Bruno's, on the pet he cares for.
    memory = await add_memory(
        couples, couple, speaker=couple.bruno, content="Bruno tiene un perro."
    )
    # What the pet was given in a turn is read by who sent the message: Bruno.
    await couples.admin.execute(
        "insert into app.memory_retrievals "
        "(couple_id, message_id, memory_id, user_id, rank, score, similarity) "
        "select $1, id, $2, $3, 1, 0.8, 0.7 from app.messages "
        "where couple_id = $1 and role = 'pet'",
        couple.id,
        memory,
        couple.bruno,
    )


async def add_memory(
    couples: Couples,
    couple: TestCouple,
    *,
    speaker: UUID,
    content: str,
    visibility: str = "speaker",
    pet_id: UUID | None = None,
) -> UUID:
    """A memory on the pet the speaker cares for (Alice's pet is Bruno's to care for and
    the other way round), or on `pet_id`, with a vector of equal parts."""
    pet = pet_id or (
        couple.pet_of_alice.id if speaker == couple.bruno else couple.pet_of_bruno.id
    )
    rows = await couples.admin.fetch(
        "insert into app.memories (couple_id, pet_id, speaker_user_id, visibility, "
        "kind, content, content_hash, importance, embedding, embedding_model, "
        "extraction_version) "
        "values ($1, $2, $3, $4, 'fact', $5, md5($5), 5, "
        "array_fill(0.1::real, array[1024])::extensions.vector, 'test-model', 'test') "
        "returning id",
        couple.id,
        pet,
        speaker,
        visibility,
        content,
    )
    return uuid_at(rows[0], "id")


async def add_chat(couples: Couples, couple: TestCouple) -> UUID:
    """A Ficha version of Alice's pet and Bruno's conversation with it, with a message
    each way and Bruno's mark on the pet's answer; the conversation's id."""
    rows = await couples.admin.fetch(
        "with version as ("
        "  insert into app.persona_versions "
        "    (couple_id, pet_id, version, rendered, content_hash) "
        "  values ($1, $2, 1, '# Ficha', repeat('a', 64)) returning id"
        "), conversation as ("
        "  insert into app.conversations (couple_id, pet_id, user_id, mode) "
        "  values ($1, $2, $3, 'normal') returning id"
        "), asked as ("
        "  insert into app.messages (couple_id, conversation_id, user_id, role, "
        "    content, status, client_message_id) "
        "  select $1, id, $3, 'user', 'Hola', 'done', 'm-1' from conversation "
        "  returning id, conversation_id"
        "), answered as ("
        "  insert into app.messages (couple_id, conversation_id, user_id, role, "
        "    content, emotion, animation, reply_to, persona_version_id) "
        "  select $1, a.conversation_id, $3, 'pet', '¡Hola!', 'happy', 'happy', a.id, "
        "    v.id from asked a, version v returning id"
        "), marked as ("
        "  insert into app.feedback (couple_id, message_id, user_id, verdict, source) "
        "  select $1, id, $3, 'not_me', 'chat' from answered"
        ") select id from conversation",
        couple.id,
        couple.pet_of_alice.id,
        couple.bruno,
    )
    return uuid_at(rows[0], "id")


async def add_trait(
    couples: Couples, couple: TestCouple, *, category: str, key: str
) -> UUID:
    """A trait Alice wrote about herself, on the pet that represents her."""
    rows = await couples.admin.fetch(
        "insert into app.persona_traits (couple_id, pet_id, author_user_id, "
        "perspective, category, content, idempotency_key) "
        "values ($1, $2, $3, 'self', $4, 'Odia el cilantro', $5) returning id",
        couple.id,
        couple.pet_of_alice.id,
        couple.alice,
        category,
        key,
    )
    return uuid_at(rows[0], "id")


async def add_partner_trait(couples: Couples, couple: TestCouple) -> UUID:
    """A trait Bruno wrote about Alice, on the pet that represents her."""
    rows = await couples.admin.fetch(
        "insert into app.persona_traits (couple_id, pet_id, author_user_id, "
        "perspective, category, content, idempotency_key) "
        "values ($1, $2, $3, 'partner', 'quirks', 'Canta en la ducha', 'b') "
        "returning id",
        couple.id,
        couple.pet_of_alice.id,
        couple.bruno,
    )
    return uuid_at(rows[0], "id")


async def add_sample(
    couples: Couples,
    couple: TestCouple,
    *,
    by_alice: bool = True,
    key: str = "s",
    deleted: bool = False,
) -> UUID:
    """A style sample its person pasted on the pet that represents them."""
    author, pet = (
        (couple.alice, couple.pet_of_alice.id)
        if by_alice
        else (couple.bruno, couple.pet_of_bruno.id)
    )
    rows = await couples.admin.fetch(
        "insert into app.style_samples (couple_id, pet_id, author_user_id, content, "
        "idempotency_key, deleted_at) "
        "values ($1, $2, $3, 'jajaja vale, tú pagas', $4, "
        "  case when $5::boolean then now() end) returning id",
        couple.id,
        pet,
        author,
        key,
        deleted,
    )
    return uuid_at(rows[0], "id")


@pytest.mark.parametrize("table", TABLES)
async def test_a_second_factor_token_reads_its_couple(
    couples: Couples, table: str
) -> None:
    couple = await couples.create()
    await add_event(couples, couple)

    assert await visible_rows(couple, table, aal="aal2") != 0


@pytest.mark.parametrize("table", TABLES)
async def test_a_token_without_the_second_factor_reads_nothing(
    couples: Couples, table: str
) -> None:
    couple = await couples.create()
    await add_event(couples, couple)

    assert await visible_rows(couple, table, aal="aal1") == 0


@pytest.mark.parametrize("table", TABLES)
async def test_a_couple_never_reads_another_couples_rows(
    couples: Couples, table: str
) -> None:
    ours = await couples.create()
    theirs = await couples.create()
    await add_event(couples, theirs)
    column = "id" if table == "couples" else "couple_id"

    leaked = await as_authenticated(
        ours.actor(ours.bruno).claims,
        f"select count(*) as value from app.{table} where {column} = $1",  # noqa: S608 - fixed names
        theirs.id,
    )

    assert leaked == 0


async def test_the_api_role_reads_nothing_without_switching_role(
    couples: Couples,
) -> None:
    await couples.create()
    connection = await connect(API_URL)
    try:
        with pytest.raises(Exception, match="permission denied for schema app"):
            await connection.fetch("select count(*) from app.pets")
    finally:
        await connection.close()


async def test_the_api_role_cannot_bypass_rls() -> None:
    connection = await connect(ADMIN_URL)
    try:
        rows = await connection.fetch(
            "select rolbypassrls, rolsuper, rolinherit from pg_roles "
            "where rolname = 'twochi_api'"
        )
    finally:
        await connection.close()

    flags = rows[0]
    assert not bool_at(flags, "rolbypassrls")
    assert not bool_at(flags, "rolsuper")
    assert not bool_at(flags, "rolinherit")


async def call_hook(user: UUID) -> object:
    event = {"user_id": str(user), "claims": {"aal": "aal2", "couple_id": "stale"}}
    # Supabase Auth runs the hook as supabase_auth_admin: its grants are what is under
    # test. Only the local superuser may switch to that role.
    connection = await connect(SUPERUSER_URL)
    try:
        async with connection.transaction():
            await connection.execute("set local role supabase_auth_admin")
            rows = await connection.fetch(
                "select app.custom_access_token_hook($1::jsonb)::text as event",
                json.dumps(event),
            )
    finally:
        await connection.close()
    return json.loads(text_at(rows[0], "event"))["claims"]


async def test_the_token_hook_adds_the_persons_couple(couples: Couples) -> None:
    couple = await couples.create()

    assert await call_hook(couple.alice) == {"aal": "aal2", "couple_id": str(couple.id)}


async def test_the_token_hook_drops_the_claim_for_someone_without_a_couple() -> None:
    stranger = UUID("00000000-0000-4000-8000-00000000dead")

    assert await call_hook(stranger) == {"aal": "aal2"}


# Writes: only what the engine writes, by couple and with the second factor.

UPDATE_NEED = """
with changed as (
  update app.pet_needs set value = 50, updated_at = now()
  where pet_id = $1 and need = 'hunger'
  returning 1
)
select count(*) as value from changed
"""

UPDATE_PET = """
with changed as (
  update app.pets set asleep = true where id = $1 returning 1
)
select count(*) as value from changed
"""

INSERT_EVENT = """
with added as (
  insert into app.pet_events
    (couple_id, pet_id, actor_user_id, source, action, rules_version, idempotency_key)
  values ($1, $2, $3, 'ui', 'feed', 'test', gen_random_uuid()::text)
  returning 1
)
select count(*) as value from added
"""


@pytest.mark.parametrize("query", [UPDATE_NEED, UPDATE_PET], ids=["needs", "pets"])
async def test_a_second_factor_token_updates_its_couples_pets(
    couples: Couples, query: str
) -> None:
    couple = await couples.create()

    changed = await as_authenticated(
        couple.actor(couple.bruno).claims, query, couple.pet_of_alice.id
    )

    assert changed == 1


@pytest.mark.parametrize("query", [UPDATE_NEED, UPDATE_PET], ids=["needs", "pets"])
async def test_a_token_without_the_second_factor_updates_nothing(
    couples: Couples, query: str
) -> None:
    couple = await couples.create()

    changed = await as_authenticated(
        couple.actor(couple.bruno, aal="aal1").claims, query, couple.pet_of_alice.id
    )

    assert changed == 0


@pytest.mark.parametrize("query", [UPDATE_NEED, UPDATE_PET], ids=["needs", "pets"])
async def test_a_couple_never_updates_another_couples_pets(
    couples: Couples, query: str
) -> None:
    ours = await couples.create()
    theirs = await couples.create()

    changed = await as_authenticated(
        ours.actor(ours.bruno).claims, query, theirs.pet_of_alice.id
    )

    assert changed == 0


async def test_a_second_factor_token_records_its_own_event(couples: Couples) -> None:
    couple = await couples.create()

    added = await as_authenticated(
        couple.actor(couple.bruno).claims,
        INSERT_EVENT,
        couple.id,
        couple.pet_of_alice.id,
        couple.bruno,
    )

    assert added == 1


async def test_a_token_without_the_second_factor_records_no_event(
    couples: Couples,
) -> None:
    couple = await couples.create()

    with pytest.raises(Exception, match="row-level security"):
        await as_authenticated(
            couple.actor(couple.bruno, aal="aal1").claims,
            INSERT_EVENT,
            couple.id,
            couple.pet_of_alice.id,
            couple.bruno,
        )


async def test_a_couple_never_records_events_on_another_couples_pet(
    couples: Couples,
) -> None:
    ours = await couples.create()
    theirs = await couples.create()

    with pytest.raises(Exception, match="row-level security"):
        await as_authenticated(
            ours.actor(ours.bruno).claims,
            INSERT_EVENT,
            theirs.id,
            theirs.pet_of_alice.id,
            ours.bruno,
        )


async def test_nobody_records_an_event_in_someone_elses_name(
    couples: Couples,
) -> None:
    couple = await couples.create()

    with pytest.raises(Exception, match="row-level security"):
        await as_authenticated(
            couple.actor(couple.bruno).claims,
            INSERT_EVENT,
            couple.id,
            couple.pet_of_alice.id,
            couple.alice,
        )


# What `authenticated` may do on each table: reads, plus the engine's writes. Nothing
# deletes, and couples and profiles are never written from a person's token.
GRANTS = {
    "couples": {"SELECT"},
    "profiles": {"SELECT"},
    "pets": {"SELECT", "UPDATE"},
    "pet_needs": {"SELECT", "UPDATE"},
    "pet_events": {"SELECT", "INSERT"},
    "item_affinities": {"SELECT", "INSERT", "UPDATE"},
    "persona_traits": {"SELECT", "INSERT", "UPDATE"},
    "style_samples": {"SELECT", "INSERT", "UPDATE"},
    "persona_versions": {"SELECT", "INSERT"},
    "conversations": {"SELECT", "INSERT", "UPDATE"},
    "messages": {"SELECT", "INSERT", "UPDATE"},
    "feedback": {"SELECT", "INSERT", "UPDATE"},
    # What a person told the pet is read from a token, and what a token writes is who
    # reads it (`visibility`, TWO-76) and that it is forgotten (`deleted_at`, TWO-124):
    # the worker writes the memory itself (TWO-72).
    "memories": {"SELECT", "UPDATE"},
    # What the pet was given in a turn: the person's token inserts it, in their own
    # name, and never changes or deletes it (TWO-75).
    "memory_retrievals": {"SELECT", "INSERT"},
}

PRIVILEGES = ["SELECT", "INSERT", "UPDATE", "DELETE", "TRUNCATE"]


@pytest.mark.parametrize("table", TABLES)
async def test_authenticated_holds_only_the_engines_privileges(table: str) -> None:
    connection = await connect(ADMIN_URL)
    try:
        held = {
            privilege
            for privilege in PRIVILEGES
            if await scalar(
                connection,
                # A column grant counts too; deletes and truncates have no columns.
                "select case when $2 in ('DELETE', 'TRUNCATE') "
                "  then has_table_privilege('authenticated', $1, $2) "
                "  else has_any_column_privilege('authenticated', $1, $2) "
                "end as value",
                f"app.{table}",
                privilege,
            )
        }
    finally:
        await connection.close()

    assert held == GRANTS[table]


UPDATABLE_COLUMNS = {
    "pets": {"asleep", "sick_since"},
    "pet_needs": {"value", "updated_at"},
    "item_affinities": {"affinity", "updated_at"},
    "persona_traits": {"content", "is_active", "deleted_at"},
    "style_samples": {"deleted_at"},
    "conversations": {"last_message_at"},
    "memories": {"visibility", "deleted_at"},
    "messages": {"status", "forgotten_at"},
    "feedback": {"verdict", "note", "updated_at"},
}


@pytest.mark.parametrize("table", sorted(UPDATABLE_COLUMNS))
async def test_the_engine_updates_only_the_state_it_owns(table: str) -> None:
    connection = await connect(ADMIN_URL)
    try:
        rows = await connection.fetch(
            "select column_name::text as name from information_schema.columns "
            "where table_schema = 'app' and table_name = $1 "
            "and has_column_privilege('authenticated', "
            "  format('%I.%I', table_schema, table_name), column_name, 'UPDATE')",
            table,
        )
    finally:
        await connection.close()

    assert {text_at(row, "name") for row in rows} == UPDATABLE_COLUMNS[table]


# Tastes (ADR 0015): both people read them, only the person a pet represents writes.

RATE = """
with rated as (
  insert into app.item_affinities (couple_id, pet_id, item_key, affinity)
  values ($1, $2, 'sushi', -2)
  returning 1
)
select count(*) as value from rated
"""

RERATE = """
with rated as (
  update app.item_affinities set affinity = 1, updated_at = now()
  where pet_id = $1 and item_key = 'pizza'
  returning 1
)
select count(*) as value from rated
"""


async def test_a_person_rates_the_pet_that_represents_them(couples: Couples) -> None:
    couple = await couples.create()

    rated = await as_authenticated(
        couple.actor(couple.alice).claims, RATE, couple.id, couple.pet_of_alice.id
    )

    assert rated == 1


async def test_the_caretaker_never_rates_the_pet_they_care_for(
    couples: Couples,
) -> None:
    couple = await couples.create()

    with pytest.raises(Exception, match="row-level security"):
        await as_authenticated(
            couple.actor(couple.bruno).claims, RATE, couple.id, couple.pet_of_alice.id
        )


async def test_a_person_changes_a_taste_of_the_pet_that_represents_them(
    couples: Couples,
) -> None:
    couple = await couples.create()
    await add_event(couples, couple)

    changed = await as_authenticated(
        couple.actor(couple.alice).claims, RERATE, couple.pet_of_alice.id
    )

    assert changed == 1


async def test_the_caretaker_never_changes_a_taste(couples: Couples) -> None:
    couple = await couples.create()
    await add_event(couples, couple)

    changed = await as_authenticated(
        couple.actor(couple.bruno).claims, RERATE, couple.pet_of_alice.id
    )

    assert changed == 0


async def test_a_token_without_the_second_factor_rates_nothing(
    couples: Couples,
) -> None:
    couple = await couples.create()
    await add_event(couples, couple)
    aal1 = couple.actor(couple.alice, aal="aal1").claims

    with pytest.raises(Exception, match="row-level security"):
        await as_authenticated(aal1, RATE, couple.id, couple.pet_of_alice.id)
    assert await as_authenticated(aal1, RERATE, couple.pet_of_alice.id) == 0


async def test_a_couple_never_rates_another_couples_pet(couples: Couples) -> None:
    ours = await couples.create()
    theirs = await couples.create()
    await add_event(couples, theirs)
    claims = ours.actor(ours.alice).claims

    with pytest.raises(Exception, match="row-level security"):
        await as_authenticated(claims, RATE, theirs.id, theirs.pet_of_alice.id)
    assert await as_authenticated(claims, RERATE, theirs.pet_of_alice.id) == 0


# The Ficha (spec TWO-60): both people read the traits of the couple, but a sensitive
# topic only its author. Each person writes their own; the person a pet represents
# only switches off what their partner wrote of them.

WRITE_TRAIT = """
with added as (
  insert into app.persona_traits
    (couple_id, pet_id, author_user_id, perspective, category, content,
     idempotency_key)
  values ($1, $2, $3, $4, $5, 'Siempre llega tarde', gen_random_uuid()::text)
  returning 1
)
select count(*) as value from added
"""

READ_TRAIT = "select count(*) as value from app.persona_traits where id = $1"

EDIT_TRAIT = """
with changed as (
  update app.persona_traits set content = 'Ya no' where id = $1 returning 1
)
select count(*) as value from changed
"""

SWITCH_TRAIT = """
with changed as (
  update app.persona_traits set is_active = false where id = $1 returning 1
)
select count(*) as value from changed
"""

DELETE_TRAIT = """
with changed as (
  update app.persona_traits set deleted_at = now() where id = $1 returning 1
)
select count(*) as value from changed
"""


async def write_trait(
    couple: TestCouple,
    writer: UserId,
    pet: UUID,
    perspective: str,
    *,
    category: str = "likes",
    aal: str = "aal2",
    author: UUID | None = None,
) -> object:
    return await as_authenticated(
        couple.actor(writer, aal=aal).claims,
        WRITE_TRAIT,
        couple.id,
        pet,
        author or writer,
        perspective,
        category,
    )


async def test_only_its_author_reads_a_sensitive_topic(couples: Couples) -> None:
    couple = await couples.create()
    sensitive = await add_trait(couples, couple, category="sensitive", key="s")

    by_alice = await as_authenticated(
        couple.actor(couple.alice).claims, READ_TRAIT, sensitive
    )
    by_bruno = await as_authenticated(
        couple.actor(couple.bruno).claims, READ_TRAIT, sensitive
    )

    assert (by_alice, by_bruno) == (1, 0)


async def test_both_people_read_a_trait_that_is_not_sensitive(
    couples: Couples,
) -> None:
    couple = await couples.create()
    trait = await add_trait(couples, couple, category="routines", key="r")

    by_bruno = await as_authenticated(
        couple.actor(couple.bruno).claims, READ_TRAIT, trait
    )

    assert by_bruno == 1


async def test_each_person_writes_how_they_are_and_how_they_see_their_partner(
    couples: Couples,
) -> None:
    couple = await couples.create()
    alis = couple.pet_of_alice.id

    assert await write_trait(couple, couple.alice, alis, "self") == 1
    assert await write_trait(couple, couple.bruno, alis, "partner") == 1


@pytest.mark.parametrize(
    ("writer", "perspective"),
    [("bruno", "self"), ("alice", "partner")],
    ids=["caretaker-as-self", "represented-as-partner"],
)
async def test_nobody_writes_a_perspective_that_is_not_theirs(
    couples: Couples, writer: str, perspective: str
) -> None:
    couple = await couples.create()
    who = couple.alice if writer == "alice" else couple.bruno

    with pytest.raises(Exception, match="row-level security"):
        await write_trait(couple, who, couple.pet_of_alice.id, perspective)


async def test_nobody_writes_a_trait_in_someone_elses_name(couples: Couples) -> None:
    couple = await couples.create()

    with pytest.raises(Exception, match="row-level security"):
        await write_trait(
            couple, couple.bruno, couple.pet_of_alice.id, "self", author=couple.alice
        )


async def test_the_partner_never_writes_a_sensitive_topic(couples: Couples) -> None:
    couple = await couples.create()

    with pytest.raises(Exception, match="check constraint"):
        await write_trait(
            couple,
            couple.bruno,
            couple.pet_of_alice.id,
            "partner",
            category="sensitive",
        )


async def test_the_author_edits_and_deletes_their_trait(couples: Couples) -> None:
    couple = await couples.create()
    trait = await add_partner_trait(couples, couple)
    bruno = couple.actor(couple.bruno).claims

    assert await as_authenticated(bruno, EDIT_TRAIT, trait) == 1
    assert await as_authenticated(bruno, DELETE_TRAIT, trait) == 1


async def test_the_represented_person_switches_off_what_their_partner_wrote(
    couples: Couples,
) -> None:
    couple = await couples.create()
    trait = await add_partner_trait(couples, couple)

    switched = await as_authenticated(
        couple.actor(couple.alice).claims, SWITCH_TRAIT, trait
    )

    assert switched == 1


@pytest.mark.parametrize("query", [EDIT_TRAIT, DELETE_TRAIT], ids=["edit", "delete"])
async def test_the_represented_person_never_edits_what_their_partner_wrote(
    couples: Couples, query: str
) -> None:
    couple = await couples.create()
    trait = await add_partner_trait(couples, couple)

    with pytest.raises(Exception, match="Only the author"):
        await as_authenticated(couple.actor(couple.alice).claims, query, trait)


async def test_the_author_never_switches_their_own_trait(couples: Couples) -> None:
    couple = await couples.create()
    by_bruno = await add_partner_trait(couples, couple)
    by_alice = await add_trait(couples, couple, category="likes", key="own")

    with pytest.raises(Exception, match="Only the person a trait is about"):
        await as_authenticated(
            couple.actor(couple.bruno).claims, SWITCH_TRAIT, by_bruno
        )
    with pytest.raises(Exception, match="Only the person a trait is about"):
        await as_authenticated(
            couple.actor(couple.alice).claims, SWITCH_TRAIT, by_alice
        )


async def test_the_caretaker_never_touches_what_the_person_wrote_of_themselves(
    couples: Couples,
) -> None:
    couple = await couples.create()
    trait = await add_trait(couples, couple, category="likes", key="own")
    bruno = couple.actor(couple.bruno).claims

    for query in (EDIT_TRAIT, SWITCH_TRAIT, DELETE_TRAIT):
        assert await as_authenticated(bruno, query, trait) == 0


async def test_only_its_author_reads_a_deleted_trait(couples: Couples) -> None:
    couple = await couples.create()
    trait = await add_partner_trait(couples, couple)
    await as_authenticated(couple.actor(couple.bruno).claims, DELETE_TRAIT, trait)

    by_bruno = await as_authenticated(
        couple.actor(couple.bruno).claims, READ_TRAIT, trait
    )
    by_alice = await as_authenticated(
        couple.actor(couple.alice).claims, READ_TRAIT, trait
    )

    # The author still finds it, so deleting it again is a no-op and not a 404.
    assert (by_bruno, by_alice) == (1, 0)


async def test_a_deleted_trait_never_changes_again(couples: Couples) -> None:
    couple = await couples.create()
    trait = await add_partner_trait(couples, couple)
    await as_authenticated(couple.actor(couple.bruno).claims, DELETE_TRAIT, trait)

    assert (
        await as_authenticated(couple.actor(couple.bruno).claims, EDIT_TRAIT, trait)
        == 0
    )
    assert (
        await as_authenticated(couple.actor(couple.alice).claims, SWITCH_TRAIT, trait)
        == 0
    )


async def test_a_token_without_the_second_factor_writes_no_trait(
    couples: Couples,
) -> None:
    couple = await couples.create()
    trait = await add_partner_trait(couples, couple)

    with pytest.raises(Exception, match="row-level security"):
        await write_trait(
            couple, couple.alice, couple.pet_of_alice.id, "self", aal="aal1"
        )
    for query, who in ((EDIT_TRAIT, couple.bruno), (SWITCH_TRAIT, couple.alice)):
        claims = couple.actor(who, aal="aal1").claims
        assert await as_authenticated(claims, query, trait) == 0


async def test_a_couple_never_writes_another_couples_traits(couples: Couples) -> None:
    ours = await couples.create()
    theirs = await couples.create()
    trait = await add_partner_trait(couples, theirs)
    # Our Bruno's claims on their pet and their trait.
    claims = ours.actor(ours.bruno).claims

    with pytest.raises(Exception, match="row-level security"):
        await as_authenticated(
            claims,
            WRITE_TRAIT,
            theirs.id,
            theirs.pet_of_alice.id,
            ours.bruno,
            "partner",
            "likes",
        )
    for query in (EDIT_TRAIT, SWITCH_TRAIT, DELETE_TRAIT):
        assert await as_authenticated(claims, query, trait) == 0


# The chat (TWO-64). Conversations and messages are private to who talks; the Ficha's
# render reaches the caretaker only through the scoped function (ADR 0018), and its
# rendered text never comes back to any token.

FOR_TURN = (
    "select count(*) as value from app.persona_traits_for_turn($1) "
    "where category = 'sensitive'"
)


async def test_only_who_talks_reads_their_conversation_and_messages(
    couples: Couples,
) -> None:
    couple = await couples.create()
    await add_chat(couples, couple)
    alice = couple.actor(couple.alice).claims
    bruno = couple.actor(couple.bruno).claims

    for table in ("conversations", "messages"):
        query = f"select count(*) as value from app.{table}"  # noqa: S608 - fixed names
        assert await as_authenticated(alice, query) == 0
        assert await as_authenticated(bruno, query) != 0


async def test_the_caretaker_gets_a_sensitive_topic_only_through_the_turns_function(
    couples: Couples,
) -> None:
    couple = await couples.create()
    sensitive = await add_trait(couples, couple, category="sensitive", key="s")
    bruno = couple.actor(couple.bruno).claims

    assert await as_authenticated(bruno, READ_TRAIT, sensitive) == 0
    assert await as_authenticated(bruno, READ_TRAIT, sensitive, url=API_URL) == 0
    pet = couple.pet_of_alice.id
    assert await as_authenticated(bruno, FOR_TURN, pet, url=API_URL) == 1


async def test_the_turns_function_leaves_out_switched_off_and_deleted_traits(
    couples: Couples,
) -> None:
    couple = await couples.create()
    await add_trait(couples, couple, category="likes", key="kept")
    off = await add_partner_trait(couples, couple)
    gone = await add_trait(couples, couple, category="quirks", key="gone")
    # As the people would: Alice switches off Bruno's trait and deletes her own.
    alice = couple.actor(couple.alice).claims
    assert await as_authenticated(alice, SWITCH_TRAIT, off) == 1
    assert await as_authenticated(alice, DELETE_TRAIT, gone) == 1

    listed = await as_authenticated(
        couple.actor(couple.bruno).claims,
        "select count(*) as value from app.persona_traits_for_turn($1)",
        couple.pet_of_alice.id,
        url=API_URL,
    )

    assert listed == 1


async def test_nobody_but_the_caretaker_gets_anything_from_the_turns_function(
    couples: Couples,
) -> None:
    ours = await couples.create()
    theirs = await couples.create()
    await add_trait(couples, ours, category="sensitive", key="s")
    pet = ours.pet_of_alice.id

    # Alice reads her own topic under RLS; the function is not her way in either.
    alice = ours.actor(ours.alice).claims
    stranger = theirs.actor(theirs.bruno).claims
    no_second_factor = ours.actor(ours.bruno, aal="aal1").claims
    for claims in (alice, stranger, no_second_factor):
        assert await as_authenticated(claims, FOR_TURN, pet, url=API_URL) == 0


async def test_the_turns_function_answers_only_the_apis_own_session(
    couples: Couples,
) -> None:
    couple = await couples.create()
    await add_trait(couples, couple, category="sensitive", key="s")
    bruno = couple.actor(couple.bruno).claims
    pet = couple.pet_of_alice.id

    # The caretaker's token through any other login, as the Data API would be if `app`
    # were ever exposed, gets nothing: only the API asks for the Ficha.
    assert await as_authenticated(bruno, FOR_TURN, pet) == 0
    assert await as_authenticated(bruno, FOR_TURN, pet, url=API_URL) == 1


@pytest.mark.parametrize(
    "function", ["persona_traits_for_turn", "style_samples_for_turn"]
)
async def test_only_authenticated_may_call_the_turns_function(function: str) -> None:
    connection = await connect(ADMIN_URL)
    try:
        rows = await connection.fetch(
            "select r.rolname::text as role, has_function_privilege("
            "  r.oid, $1, 'EXECUTE') as allowed "
            "from pg_roles r where r.rolname in "
            "  ('anon', 'authenticated', 'twochi_api', 'twochi_backup')",
            f"app.{function}(uuid)",
        )
    finally:
        await connection.close()

    allowed = {text_at(row, "role") for row in rows if bool_at(row, "allowed")}
    assert allowed == {"authenticated"}


async def test_no_token_reads_the_rendered_ficha(couples: Couples) -> None:
    couple = await couples.create()
    await add_chat(couples, couple)

    for who in (couple.alice, couple.bruno):
        with pytest.raises(Exception, match="permission denied"):
            await as_authenticated(
                couple.actor(who).claims,
                "select count(rendered) as value from app.persona_versions",
            )


VERSION = """
with added as (
  insert into app.persona_versions (couple_id, pet_id, version, rendered, content_hash)
  values ($1, $2, 7, '# Ficha', repeat('b', 64)) returning id
)
select count(*) as value from added
"""


async def test_only_the_caretaker_writes_a_ficha_version(couples: Couples) -> None:
    couple = await couples.create()
    pet = couple.pet_of_alice.id
    bruno = couple.actor(couple.bruno).claims

    assert await as_authenticated(bruno, VERSION, couple.id, pet) == 1
    with pytest.raises(Exception, match="row-level security"):
        await as_authenticated(
            couple.actor(couple.alice).claims, VERSION, couple.id, pet
        )


CONVERSATION = """
with added as (
  insert into app.conversations (couple_id, pet_id, user_id, mode)
  values ($1, $2, $3, $4) returning id
)
select count(*) as value from added
"""


async def test_each_person_starts_only_the_conversations_their_place_allows(
    couples: Couples,
) -> None:
    couple = await couples.create()
    pet = couple.pet_of_alice.id
    alice = couple.actor(couple.alice).claims
    bruno = couple.actor(couple.bruno).claims

    started = [
        await as_authenticated(
            bruno, CONVERSATION, couple.id, pet, couple.bruno, "normal"
        ),
        await as_authenticated(
            alice, CONVERSATION, couple.id, pet, couple.alice, "mirror"
        ),
    ]
    assert started == [1, 1]
    refused = [
        (alice, couple.alice, "normal"),
        (bruno, couple.bruno, "mirror"),
        (bruno, couple.alice, "normal"),
    ]
    for claims, user, mode in refused:
        with pytest.raises(Exception, match="row-level security"):
            await as_authenticated(claims, CONVERSATION, couple.id, pet, user, mode)


MESSAGE = """
with added as (
  insert into app.messages
    (couple_id, conversation_id, user_id, role, content, status, client_message_id)
  values ($1, $2, $3, 'user', 'Hola', 'pending', gen_random_uuid()::text)
  returning id
)
select count(*) as value from added
"""


async def test_nobody_writes_in_someone_elses_conversation(couples: Couples) -> None:
    couple = await couples.create()
    conversation = await add_chat(couples, couple)
    alice = couple.actor(couple.alice).claims
    bruno = couple.actor(couple.bruno).claims

    for user in (couple.alice, couple.bruno):
        with pytest.raises(Exception, match="row-level security"):
            await as_authenticated(alice, MESSAGE, couple.id, conversation, user)
    assert (
        await as_authenticated(bruno, MESSAGE, couple.id, conversation, couple.bruno)
        == 1
    )


async def test_a_couple_never_writes_in_another_couples_chat(couples: Couples) -> None:
    ours = await couples.create()
    theirs = await couples.create()
    conversation = await add_chat(couples, theirs)
    claims = ours.actor(ours.bruno).claims

    with pytest.raises(Exception, match="row-level security"):
        await as_authenticated(claims, MESSAGE, theirs.id, conversation, ours.bruno)
    with pytest.raises(Exception, match="row-level security"):
        await as_authenticated(claims, VERSION, theirs.id, theirs.pet_of_alice.id)


async def test_the_partner_never_reads_a_mirror_conversation(couples: Couples) -> None:
    couple = await couples.create()
    await couples.admin.execute(
        "with conversation as ("
        "  insert into app.conversations (couple_id, pet_id, user_id, mode) "
        "  values ($1, $2, $3, 'mirror') returning id"
        ") insert into app.messages (couple_id, conversation_id, user_id, role, "
        "  content, status, client_message_id) "
        "select $1, id, $3, 'user', '¿Suena a mí?', 'done', 'm-1' from conversation",
        couple.id,
        couple.pet_of_alice.id,
        couple.alice,
    )
    bruno = couple.actor(couple.bruno).claims
    alice = couple.actor(couple.alice).claims

    for table in ("conversations", "messages"):
        query = f"select count(*) as value from app.{table}"  # noqa: S608 - fixed names
        assert await as_authenticated(bruno, query) == 0
        assert await as_authenticated(alice, query) == 1


ANSWER = """
with added as (
  insert into app.messages
    (couple_id, conversation_id, user_id, role, content, reply_to, emotion, animation)
  values ($1, $2, $3, 'pet', '¡Hola!', $4, 'happy', 'happy')
  returning id
)
select count(*) as value from added
"""


async def test_an_answer_only_replies_to_a_message_of_its_own_conversation(
    couples: Couples,
) -> None:
    couple = await couples.create()
    theirs = await couples.create()
    conversation = await add_chat(couples, couple)
    other = await add_chat(couples, theirs)
    pending = await couples.admin.fetch(
        "insert into app.messages (couple_id, conversation_id, user_id, role, "
        "content, status, client_message_id) "
        "values ($1, $2, $3, 'user', 'Hola', 'pending', 'm-2') returning id",
        theirs.id,
        other,
        theirs.bruno,
    )
    bruno = couple.actor(couple.bruno).claims

    with pytest.raises(Exception, match="its own conversation"):
        await as_authenticated(
            bruno,
            ANSWER,
            couple.id,
            conversation,
            couple.bruno,
            int_at(pending[0], "id"),
        )


async def test_an_answer_only_hears_a_ficha_of_its_own_pet(couples: Couples) -> None:
    couple = await couples.create()
    conversation = await add_chat(couples, couple)
    asked = await couples.admin.fetch(
        "insert into app.messages (couple_id, conversation_id, user_id, role, "
        "content, status, client_message_id) "
        "values ($1, $2, $3, 'user', 'Hola', 'pending', 'm-2') returning id",
        couple.id,
        conversation,
        couple.bruno,
    )
    # A version of the other pet, the one that represents Bruno.
    other = await couples.admin.fetch(
        "insert into app.persona_versions "
        "(couple_id, pet_id, version, rendered, content_hash) "
        "values ($1, $2, 1, '# Ficha', repeat('c', 64)) returning id",
        couple.id,
        couple.pet_of_bruno.id,
    )

    with pytest.raises(Exception, match="its own conversation's pet"):
        await couples.admin.execute(
            "insert into app.messages (couple_id, conversation_id, user_id, role, "
            "content, emotion, animation, reply_to, persona_version_id) "
            "values ($1, $2, $3, 'pet', '¡Hola!', 'happy', 'happy', $4, $5)",
            couple.id,
            conversation,
            couple.bruno,
            int_at(asked[0], "id"),
            uuid_at(other[0], "id"),
        )


@pytest.mark.parametrize(
    ("column", "value"), [("emotion", "bored"), ("animation", "dance")]
)
async def test_an_answer_only_names_emotions_and_clips_of_the_engine(
    couples: Couples, column: str, value: str
) -> None:
    couple = await couples.create()
    conversation = await add_chat(couples, couple)
    asked = await couples.admin.fetch(
        "insert into app.messages (couple_id, conversation_id, user_id, role, "
        "content, status, client_message_id) "
        "values ($1, $2, $3, 'user', 'Hola', 'pending', 'm-3') returning id",
        couple.id,
        conversation,
        couple.bruno,
    )
    values = {"emotion": "happy", "animation": "happy", column: value}

    with pytest.raises(Exception, match="check constraint"):
        await couples.admin.execute(
            "insert into app.messages (couple_id, conversation_id, user_id, role, "
            "content, emotion, animation, reply_to) "
            "values ($1, $2, $3, 'pet', '¡Hola!', $4, $5, $6)",
            couple.id,
            conversation,
            couple.bruno,
            values["emotion"],
            values["animation"],
            int_at(asked[0], "id"),
        )


# Style samples (TWO-63): read and written by their author alone, who is always the
# person the pet represents; the caretaker's turn gets them only through the scoped
# function, as the sensitive topics (ADR 0018).

WRITE_SAMPLE = """
with added as (
  insert into app.style_samples
    (couple_id, pet_id, author_user_id, content, idempotency_key)
  values ($1, $2, $3, 'me muero de sueño', gen_random_uuid()::text)
  returning 1
)
select count(*) as value from added
"""

READ_SAMPLE = "select count(*) as value from app.style_samples where id = $1"

DELETE_SAMPLE = """
with changed as (
  update app.style_samples set deleted_at = now() where id = $1 returning 1
)
select count(*) as value from changed
"""

EDIT_SAMPLE = """
with changed as (
  update app.style_samples set content = 'Otra cosa' where id = $1 returning 1
)
select count(*) as value from changed
"""

SAMPLES_FOR_TURN = "select count(*) as value from app.style_samples_for_turn($1)"


async def write_sample(
    couple: TestCouple,
    writer: UserId,
    pet: UUID,
    *,
    author: UUID | None = None,
    aal: str = "aal2",
) -> object:
    return await as_authenticated(
        couple.actor(writer, aal=aal).claims,
        WRITE_SAMPLE,
        couple.id,
        pet,
        author or writer,
    )


async def test_only_its_author_reads_a_style_sample(couples: Couples) -> None:
    couple = await couples.create()
    sample = await add_sample(couples, couple)
    alice = couple.actor(couple.alice).claims
    bruno = couple.actor(couple.bruno).claims

    assert await as_authenticated(alice, READ_SAMPLE, sample) == 1
    assert await as_authenticated(bruno, READ_SAMPLE, sample) == 0
    assert await as_authenticated(bruno, READ_SAMPLE, sample, url=API_URL) == 0


async def test_a_person_writes_style_samples_only_on_the_pet_that_represents_them(
    couples: Couples,
) -> None:
    couple = await couples.create()
    alis = couple.pet_of_alice.id

    assert await write_sample(couple, couple.alice, alis) == 1
    # Bruno cares for Alice's pet: her samples are not his to write.
    with pytest.raises(Exception, match="row-level security"):
        await write_sample(couple, couple.bruno, alis)
    with pytest.raises(Exception, match="row-level security"):
        await write_sample(couple, couple.bruno, alis, author=couple.alice)


async def test_only_its_author_deletes_a_style_sample_and_nobody_edits_it(
    couples: Couples,
) -> None:
    couple = await couples.create()
    sample = await add_sample(couples, couple)
    alice = couple.actor(couple.alice).claims
    bruno = couple.actor(couple.bruno).claims

    assert await as_authenticated(bruno, DELETE_SAMPLE, sample) == 0
    with pytest.raises(Exception, match="permission denied"):
        await as_authenticated(alice, EDIT_SAMPLE, sample)
    assert await as_authenticated(alice, DELETE_SAMPLE, sample) == 1
    # Deleted for good: its author still finds it, and it never changes again.
    assert await as_authenticated(alice, DELETE_SAMPLE, sample) == 0
    assert await as_authenticated(alice, READ_SAMPLE, sample) == 1


async def test_a_token_without_the_second_factor_neither_reads_nor_writes_samples(
    couples: Couples,
) -> None:
    couple = await couples.create()
    sample = await add_sample(couples, couple)
    alice = couple.actor(couple.alice, aal="aal1").claims

    assert await as_authenticated(alice, READ_SAMPLE, sample) == 0
    assert await as_authenticated(alice, DELETE_SAMPLE, sample) == 0
    with pytest.raises(Exception, match="row-level security"):
        await write_sample(couple, couple.alice, couple.pet_of_alice.id, aal="aal1")


async def test_a_couple_never_writes_another_couples_style_samples(
    couples: Couples,
) -> None:
    ours = await couples.create()
    theirs = await couples.create()
    sample = await add_sample(couples, theirs)
    # Our Alice's claims on their pet and their sample.
    claims = ours.actor(ours.alice).claims

    with pytest.raises(Exception, match="row-level security"):
        await as_authenticated(
            claims, WRITE_SAMPLE, theirs.id, theirs.pet_of_alice.id, ours.alice
        )
    assert await as_authenticated(claims, READ_SAMPLE, sample) == 0
    assert await as_authenticated(claims, DELETE_SAMPLE, sample) == 0


async def test_the_caretaker_gets_style_samples_only_through_the_turns_function(
    couples: Couples,
) -> None:
    couple = await couples.create()
    kept = await add_sample(couples, couple, key="kept")
    await add_sample(couples, couple, key="gone", deleted=True)
    bruno = couple.actor(couple.bruno).claims
    pet = couple.pet_of_alice.id

    assert await as_authenticated(bruno, READ_SAMPLE, kept, url=API_URL) == 0
    # The deleted one stays out.
    assert await as_authenticated(bruno, SAMPLES_FOR_TURN, pet, url=API_URL) == 1


async def test_nobody_but_the_caretaker_gets_samples_from_the_turns_function(
    couples: Couples,
) -> None:
    ours = await couples.create()
    theirs = await couples.create()
    await add_sample(couples, ours)
    pet = ours.pet_of_alice.id

    # Alice reads her own samples under RLS; the function is not her way in either.
    alice = ours.actor(ours.alice).claims
    stranger = theirs.actor(theirs.bruno).claims
    no_second_factor = ours.actor(ours.bruno, aal="aal1").claims
    for claims in (alice, stranger, no_second_factor):
        assert await as_authenticated(claims, SAMPLES_FOR_TURN, pet, url=API_URL) == 0
    # The caretaker's token through any other login gets nothing either.
    bruno = ours.actor(ours.bruno).claims
    assert await as_authenticated(bruno, SAMPLES_FOR_TURN, pet) == 0
    assert await as_authenticated(bruno, SAMPLES_FOR_TURN, pet, url=API_URL) == 1


# «Eso no lo diría» and «me encanta» (TWO-68). A mark is private to who gave it, and it
# goes only on a pet's answer of one's own conversation, with the source that
# conversation's mode gives.

MARK = """
with added as (
  insert into app.feedback (couple_id, message_id, user_id, verdict, source, note)
  values ($1, $2, $3, $4, $5, $6)
  returning 1
)
select count(*) as value from added
"""

REMARK = """
with changed as (
  update app.feedback set verdict = $2, note = $3, updated_at = now()
  where message_id = $1
  returning 1
)
select count(*) as value from changed
"""


async def add_unmarked_chat(couples: Couples, couple: TestCouple) -> tuple[int, int]:
    """Bruno's conversation with Alice's pet, with no mark on it: the ids of his
    message and of the pet's answer."""
    await add_chat(couples, couple)
    await couples.admin.execute(
        "delete from app.feedback where couple_id = $1", couple.id
    )
    rows = await couples.admin.fetch(
        "select id from app.messages where couple_id = $1 order by id", couple.id
    )
    return int_at(rows[0], "id"), int_at(rows[1], "id")


async def add_mirror_answer(couples: Couples, couple: TestCouple) -> int:
    """Alice's mirror conversation with her own pet: the id of the pet's answer."""
    rows = await couples.admin.fetch(
        "with conversation as ("
        "  insert into app.conversations (couple_id, pet_id, user_id, mode) "
        "  values ($1, $2, $3, 'mirror') returning id"
        "), asked as ("
        "  insert into app.messages (couple_id, conversation_id, user_id, role, "
        "    content, status, client_message_id) "
        "  select $1, id, $3, 'user', '¿Suena a mí?', 'done', 'm-1' from conversation "
        "  returning id, conversation_id"
        ") insert into app.messages (couple_id, conversation_id, user_id, role, "
        "  content, emotion, animation, reply_to) "
        "select $1, conversation_id, $3, 'pet', 'Tú pagas', 'happy', 'happy', id "
        "from asked returning id",
        couple.id,
        couple.pet_of_alice.id,
        couple.alice,
    )
    return int_at(rows[0], "id")


async def test_only_who_marked_an_answer_reads_their_mark(couples: Couples) -> None:
    couple = await couples.create()
    await add_chat(couples, couple)
    query = "select count(*) as value from app.feedback"

    assert await as_authenticated(couple.actor(couple.alice).claims, query) == 0
    assert await as_authenticated(couple.actor(couple.bruno).claims, query) == 1


async def test_a_person_marks_the_pets_answer_of_their_own_conversation(
    couples: Couples,
) -> None:
    couple = await couples.create()
    _, answer = await add_unmarked_chat(couples, couple)
    bruno = couple.actor(couple.bruno).claims

    marked = await as_authenticated(
        bruno, MARK, couple.id, answer, couple.bruno, "love_it", "chat", "Muy ella"
    )

    assert marked == 1


async def test_nobody_marks_an_answer_of_someone_elses_conversation(
    couples: Couples,
) -> None:
    ours = await couples.create()
    theirs = await couples.create()
    _, answer = await add_unmarked_chat(couples, ours)
    alice = ours.actor(ours.alice).claims
    stranger = theirs.actor(theirs.bruno).claims

    # The other person of the couple and another couple's, in their own name and in
    # Bruno's, whose answer it is.
    for claims, couple, user in (
        (alice, ours, ours.alice),
        (alice, ours, ours.bruno),
        (stranger, theirs, theirs.bruno),
        (stranger, ours, ours.bruno),
    ):
        with pytest.raises(Exception, match="row-level security"):
            await as_authenticated(
                claims, MARK, couple.id, answer, user, "not_me", "chat", None
            )


async def test_only_a_pets_answer_is_marked(couples: Couples) -> None:
    couple = await couples.create()
    own_message, _ = await add_unmarked_chat(couples, couple)

    with pytest.raises(Exception, match="row-level security"):
        await as_authenticated(
            couple.actor(couple.bruno).claims,
            MARK,
            couple.id,
            own_message,
            couple.bruno,
            "not_me",
            "chat",
            None,
        )


async def test_the_source_is_the_one_of_the_conversations_mode(
    couples: Couples,
) -> None:
    couple = await couples.create()
    _, caretaker_answer = await add_unmarked_chat(couples, couple)
    mirror_answer = await add_mirror_answer(couples, couple)
    alice = couple.actor(couple.alice).claims
    bruno = couple.actor(couple.bruno).claims

    assert (
        await as_authenticated(
            alice,
            MARK,
            couple.id,
            mirror_answer,
            couple.alice,
            "not_me",
            "mirror",
            None,
        )
        == 1
    )
    for claims, user, answer, source in (
        (alice, couple.alice, mirror_answer, "chat"),
        (bruno, couple.bruno, caretaker_answer, "mirror"),
    ):
        with pytest.raises(Exception, match="row-level security"):
            await as_authenticated(
                claims, MARK, couple.id, answer, user, "love_it", source, None
            )


async def test_a_mark_in_the_name_of_a_couple_that_is_not_the_messages_is_refused(
    couples: Couples,
) -> None:
    ours = await couples.create()
    theirs = await couples.create()
    _, answer = await add_unmarked_chat(couples, theirs)

    with pytest.raises(Exception, match="row-level security"):
        await as_authenticated(
            ours.actor(ours.bruno).claims,
            MARK,
            ours.id,
            answer,
            ours.bruno,
            "not_me",
            "chat",
            None,
        )


async def test_a_token_without_the_second_factor_marks_nothing(
    couples: Couples,
) -> None:
    couple = await couples.create()
    _, answer = await add_unmarked_chat(couples, couple)

    with pytest.raises(Exception, match="row-level security"):
        await as_authenticated(
            couple.actor(couple.bruno, aal="aal1").claims,
            MARK,
            couple.id,
            answer,
            couple.bruno,
            "not_me",
            "chat",
            None,
        )


async def test_an_answer_has_one_mark_per_person(couples: Couples) -> None:
    couple = await couples.create()
    _, answer = await add_unmarked_chat(couples, couple)
    bruno = couple.actor(couple.bruno).claims
    args = (couple.id, answer, couple.bruno, "not_me", "chat", None)
    await as_authenticated(bruno, MARK, *args)

    with pytest.raises(Exception, match="duplicate key"):
        await as_authenticated(bruno, MARK, *args)


async def test_marking_again_replaces_only_the_verdict_and_the_note(
    couples: Couples,
) -> None:
    couple = await couples.create()
    await add_chat(couples, couple)
    marked = await couples.admin.fetch(
        "select message_id from app.feedback where couple_id = $1", couple.id
    )
    answer = int_at(marked[0], "message_id")
    alice = couple.actor(couple.alice).claims
    bruno = couple.actor(couple.bruno).claims

    assert await as_authenticated(bruno, REMARK, answer, "love_it", "Muy ella") == 1
    # The other person of the couple does not even see it to change it.
    assert await as_authenticated(alice, REMARK, answer, "love_it", None) == 0
    # Which message, whose mark and where it was heard never move.
    for column in ("message_id", "user_id", "source", "couple_id"):
        with pytest.raises(Exception, match="permission denied"):
            await as_authenticated(
                bruno,
                f"with c as (update app.feedback set {column} = {column} "  # noqa: S608 - fixed names
                "returning 1) select count(*) as value from c",
            )


@pytest.mark.parametrize("note", ["", "   ", "x" * 501])
async def test_a_note_has_something_to_read_and_a_limit(
    couples: Couples, note: str
) -> None:
    couple = await couples.create()
    _, answer = await add_unmarked_chat(couples, couple)

    with pytest.raises(Exception, match="check constraint"):
        await as_authenticated(
            couple.actor(couple.bruno).claims,
            MARK,
            couple.id,
            answer,
            couple.bruno,
            "not_me",
            "chat",
            note,
        )


# The memories (TWO-72). What a person told the pet is private to them (`speaker_read`),
# unless it was shared with the couple; no token writes one, and the only thing a token
# changes of one is its `visibility` (TWO-76).

MEMORY_COUNT = "select count(*) as value from app.memories where id = any($1::uuid[])"


async def test_a_person_never_reads_what_the_other_told_in_private(
    couples: Couples,
) -> None:
    couple = await couples.create()
    brunos = await add_memory(couples, couple, speaker=couple.bruno, content="Perro.")
    alices = await add_memory(couples, couple, speaker=couple.alice, content="Gato.")
    both = [brunos, alices]

    for url in (ADMIN_URL, API_URL):
        assert (
            await as_authenticated(
                couple.actor(couple.bruno).claims, MEMORY_COUNT, both, url=url
            )
            == 1
        )
        assert (
            await as_authenticated(
                couple.actor(couple.alice).claims, MEMORY_COUNT, [brunos], url=url
            )
            == 0
        )
        assert (
            await as_authenticated(
                couple.actor(couple.alice).claims, MEMORY_COUNT, [alices], url=url
            )
            == 1
        )


async def test_a_memory_shared_with_the_couple_is_read_by_both(
    couples: Couples,
) -> None:
    couple = await couples.create()
    shared = await add_memory(
        couples, couple, speaker=couple.bruno, content="Plan.", visibility="couple"
    )

    for person in (couple.alice, couple.bruno):
        assert (
            await as_authenticated(couple.actor(person).claims, MEMORY_COUNT, [shared])
            == 1
        )


async def test_a_second_couple_reads_none_of_the_memories_of_the_first(
    couples: Couples,
) -> None:
    ours, theirs = await couples.create(), await couples.create()
    private = await add_memory(couples, theirs, speaker=theirs.bruno, content="A.")
    shared = await add_memory(
        couples, theirs, speaker=theirs.alice, content="B.", visibility="couple"
    )

    for person in (ours.alice, ours.bruno):
        for url in (ADMIN_URL, API_URL):
            assert (
                await as_authenticated(
                    ours.actor(person).claims, MEMORY_COUNT, [private, shared], url=url
                )
                == 0
            )


@pytest.mark.parametrize(
    "statement",
    [
        "insert into app.memories (couple_id, pet_id, speaker_user_id, kind, content, "
        "content_hash, importance, embedding, embedding_model, extraction_version) "
        "select couple_id, pet_id, speaker_user_id, kind, content || 'x', "
        "md5(content || 'x'), importance, embedding, embedding_model, "
        "extraction_version from app.memories where id = $1",
        "update app.memories set content = 'otro' where id = $1",
        "delete from app.memories where id = $1",
    ],
)
async def test_no_token_writes_a_memory(couples: Couples, statement: str) -> None:
    couple = await couples.create()
    memory = await add_memory(couples, couple, speaker=couple.bruno, content="Perro.")

    connection = await connect(ADMIN_URL)
    try:
        async with connection.transaction():
            await connection.execute("set local role authenticated")
            await connection.execute(
                "select set_config('request.jwt.claims', $1, true)",
                json.dumps(dict(couple.actor(couple.bruno).claims)),
            )
            with pytest.raises(Exception, match="permission denied"):
                await connection.execute(statement, memory)
    finally:
        await connection.close()


# Sharing a memory with the couple and taking it back (TWO-76): the person who told it
# changes its `visibility`, while it is active, and nothing else of it.

SHARE = (
    "with changed as ("
    "  update app.memories set visibility = $2 where id = $1 returning id"
    ") select count(*) as value from changed"
)


async def visibility_in_db(couples: Couples, memory: UUID) -> str:
    rows = await couples.admin.fetch(
        "select visibility from app.memories where id = $1", memory
    )
    return text_at(rows[0], "visibility")


@pytest.mark.parametrize("url", [ADMIN_URL, API_URL])
async def test_the_speaker_shares_a_memory_and_takes_it_back(
    couples: Couples, url: str
) -> None:
    couple = await couples.create()
    memory = await add_memory(couples, couple, speaker=couple.bruno, content="Plan.")
    claims = couple.actor(couple.bruno).claims

    assert await as_authenticated(claims, SHARE, memory, "couple", url=url) == 1
    assert await visibility_in_db(couples, memory) == "couple"
    # Alice now reads it, as a memory shared with the couple.
    assert (
        await as_authenticated(
            couple.actor(couple.alice).claims, MEMORY_COUNT, [memory], url=url
        )
        == 1
    )

    assert await as_authenticated(claims, SHARE, memory, "speaker", url=url) == 1
    assert await visibility_in_db(couples, memory) == "speaker"
    assert (
        await as_authenticated(
            couple.actor(couple.alice).claims, MEMORY_COUNT, [memory], url=url
        )
        == 0
    )


@pytest.mark.parametrize("visibility", ["speaker", "couple"])
@pytest.mark.parametrize("to", ["speaker", "couple"])
@pytest.mark.parametrize("url", [ADMIN_URL, API_URL])
async def test_the_other_person_changes_the_visibility_of_nothing_they_did_not_tell(
    couples: Couples, url: str, visibility: str, to: str
) -> None:
    couple = await couples.create()
    memory = await add_memory(
        couples,
        couple,
        speaker=couple.bruno,
        content="De Bruno.",
        visibility=visibility,
    )

    changed = await as_authenticated(
        couple.actor(couple.alice).claims, SHARE, memory, to, url=url
    )

    assert changed == 0
    assert await visibility_in_db(couples, memory) == visibility


@pytest.mark.parametrize("to", ["speaker", "couple"])
@pytest.mark.parametrize("url", [ADMIN_URL, API_URL])
async def test_a_second_couple_changes_the_visibility_of_nothing_of_the_first(
    couples: Couples, url: str, to: str
) -> None:
    ours, theirs = await couples.create(), await couples.create()
    memory = await add_memory(couples, theirs, speaker=theirs.bruno, content="Suya.")
    shared = await add_memory(
        couples, theirs, speaker=theirs.alice, content="Otra.", visibility="couple"
    )

    for person in (ours.alice, ours.bruno):
        for target in (memory, shared):
            assert (
                await as_authenticated(
                    ours.actor(person).claims, SHARE, target, to, url=url
                )
                == 0
            )

    assert await visibility_in_db(couples, memory) == "speaker"
    assert await visibility_in_db(couples, shared) == "couple"


@pytest.mark.parametrize("url", [ADMIN_URL, API_URL])
async def test_an_update_never_returns_what_the_other_person_told_in_private(
    couples: Couples, url: str
) -> None:
    couple = await couples.create()
    memory = await add_memory(
        couples, couple, speaker=couple.bruno, content="Secreto de Bruno."
    )
    leak = (
        "with changed as ("
        "  update app.memories set visibility = 'couple' where id = $1 "
        "  returning content"
        ") select count(*) as value from changed"
    )

    leaked = await as_authenticated(
        couple.actor(couple.alice).claims, leak, memory, url=url
    )

    assert leaked == 0
    assert await visibility_in_db(couples, memory) == "speaker"


async def test_a_deleted_memory_keeps_its_visibility(couples: Couples) -> None:
    couple = await couples.create()
    memory = await add_memory(couples, couple, speaker=couple.bruno, content="Fuera.")
    await couples.admin.execute(
        "update app.memories set deleted_at = now() where id = $1", memory
    )

    changed = await as_authenticated(
        couple.actor(couple.bruno).claims, SHARE, memory, "couple"
    )

    assert changed == 0
    assert await visibility_in_db(couples, memory) == "speaker"


async def test_a_replaced_memory_stays_shared_when_the_speaker_takes_it_back(
    couples: Couples,
) -> None:
    couple = await couples.create()
    memory = await add_memory(
        couples, couple, speaker=couple.bruno, content="Fuera.", visibility="couple"
    )
    new = await add_memory(couples, couple, speaker=couple.bruno, content="Nueva.")
    await couples.admin.execute(
        "update app.memories set superseded_by = $2 where id = $1", memory, new
    )

    # The memory is the speaker's and not forgotten, so the update reaches it, but no
    # policy lets what is left of it stand: the database refuses.
    with pytest.raises(Exception, match="row-level security"):
        await as_authenticated(
            couple.actor(couple.bruno).claims, SHARE, memory, "speaker"
        )

    assert await visibility_in_db(couples, memory) == "couple"


async def test_a_replaced_memory_keeps_its_visibility(couples: Couples) -> None:
    couple = await couples.create()
    new = await add_memory(couples, couple, speaker=couple.bruno, content="Nueva.")
    old = await add_memory(couples, couple, speaker=couple.bruno, content="Vieja.")
    await couples.admin.execute(
        "update app.memories set superseded_by = $2 where id = $1", old, new
    )

    with pytest.raises(Exception, match="row-level security"):
        await as_authenticated(couple.actor(couple.bruno).claims, SHARE, old, "couple")

    assert await visibility_in_db(couples, old) == "speaker"


@pytest.mark.parametrize(
    "statement",
    [
        "update app.memories set content = 'otro' where id = $1",
        "update app.memories set content_hash = 'otro' where id = $1",
        "update app.memories set superseded_by = id where id = $1",
        "update app.memories set speaker_user_id = subject_user_id where id = $1",
        "update app.memories set subject_user_id = speaker_user_id where id = $1",
        "update app.memories set couple_id = gen_random_uuid() where id = $1",
        "update app.memories set pet_id = gen_random_uuid() where id = $1",
        "update app.memories set kind = 'joke' where id = $1",
        "update app.memories set importance = 10 where id = $1",
        "update app.memories set embedding = embedding where id = $1",
        "update app.memories set access_count = 9 where id = $1",
        "update app.memories set last_accessed_at = now() where id = $1",
        "update app.memories set created_at = now() where id = $1",
        "update app.memories set source_message_ids = '{}' where id = $1",
        "update app.memories set visibility = 'couple', content = 'otro' where id = $1",
        "update app.memories set deleted_at = now(), content = 'otro' where id = $1",
        "delete from app.memories where id = $1",
    ],
)
async def test_the_speaker_changes_only_the_visibility_and_the_forgetting_of_a_memory(
    couples: Couples, statement: str
) -> None:
    couple = await couples.create()
    memory = await add_memory(couples, couple, speaker=couple.bruno, content="Plan.")

    connection = await connect(ADMIN_URL)
    try:
        async with connection.transaction():
            await connection.execute("set local role authenticated")
            await connection.execute(
                "select set_config('request.jwt.claims', $1, true)",
                json.dumps(dict(couple.actor(couple.bruno).claims)),
            )
            with pytest.raises(Exception, match="permission denied"):
                await connection.execute(statement, memory)
    finally:
        await connection.close()


@pytest.mark.parametrize("value", ["private", "", "COUPLE", "partner"])
async def test_a_memory_takes_no_visibility_but_speaker_or_couple(
    couples: Couples, value: str
) -> None:
    couple = await couples.create()
    memory = await add_memory(couples, couple, speaker=couple.bruno, content="Plan.")

    with pytest.raises(Exception, match="memories_visibility_check"):
        await as_authenticated(couple.actor(couple.bruno).claims, SHARE, memory, value)

    assert await visibility_in_db(couples, memory) == "speaker"


async def test_a_token_without_the_second_factor_shares_nothing(
    couples: Couples,
) -> None:
    couple = await couples.create()
    memory = await add_memory(couples, couple, speaker=couple.bruno, content="Plan.")

    changed = await as_authenticated(
        couple.actor(couple.bruno, aal="aal1").claims, SHARE, memory, "couple"
    )

    assert changed == 0
    assert await visibility_in_db(couples, memory) == "speaker"


# The mirror (TWO-70): the person a pet represents talks to it, and what they say and
# mark there is theirs alone, the partner who cares for the pet included.


async def add_mirror_mark(couples: Couples, couple: TestCouple) -> int:
    """Alice's mirror answer with her own mark on it: the answer's id."""
    answer = await add_mirror_answer(couples, couple)
    await couples.admin.execute(
        "insert into app.feedback (couple_id, message_id, user_id, verdict, source) "
        "values ($1, $2, $3, 'not_me', 'mirror')",
        couple.id,
        answer,
        couple.alice,
    )
    return answer


def claims_in(
    couple: TestCouple, user: UserId, *, token_of: TestCouple
) -> dict[str, object]:
    """The claims of `user`, a person of `couple`, naming the couple `token_of`."""
    return {**couple.actor(user).claims, "couple_id": str(token_of.id)}


MIRROR_ROWS = {"conversations": 1, "messages": 2, "feedback": 1}


@pytest.mark.parametrize("url", [ADMIN_URL, API_URL], ids=["own-token", "api-session"])
async def test_the_partner_reads_nothing_of_the_mirror_marks_included(
    couples: Couples, url: str
) -> None:
    couple = await couples.create()
    await add_mirror_mark(couples, couple)

    for table, rows in MIRROR_ROWS.items():
        query = f"select count(*) as value from app.{table}"  # noqa: S608 - fixed names
        for user, seen in ((couple.alice, rows), (couple.bruno, 0)):
            claims = couple.actor(user).claims
            assert await as_authenticated(claims, query, url=url) == seen


async def test_a_token_mixing_two_couples_reads_nothing_of_the_mirror(
    couples: Couples,
) -> None:
    ours = await couples.create()
    theirs = await couples.create()
    await add_mirror_mark(couples, ours)
    mixed = [
        claims_in(ours, ours.alice, token_of=theirs),
        claims_in(theirs, theirs.alice, token_of=ours),
        claims_in(theirs, theirs.bruno, token_of=ours),
    ]

    for table in MIRROR_ROWS:
        query = f"select count(*) as value from app.{table}"  # noqa: S608 - fixed names
        for claims in mixed:
            assert await as_authenticated(claims, query) == 0
            assert await as_authenticated(claims, query, url=API_URL) == 0


async def test_nobody_but_the_person_writes_or_marks_in_their_mirror(
    couples: Couples,
) -> None:
    ours = await couples.create()
    theirs = await couples.create()
    answer = await add_mirror_mark(couples, ours)
    rows = await couples.admin.fetch(
        "select conversation_id from app.messages where id = $1", answer
    )
    conversation = uuid_at(rows[0], "conversation_id")
    bruno = ours.actor(ours.bruno).claims
    mixed = [
        claims_in(ours, ours.alice, token_of=theirs),
        claims_in(theirs, theirs.alice, token_of=ours),
    ]

    # Bruno cares for the pet: he does not speak in its mirror, nor mark its answers.
    with pytest.raises(Exception, match="row-level security"):
        await as_authenticated(bruno, MESSAGE, ours.id, conversation, ours.bruno)
    with pytest.raises(Exception, match="row-level security"):
        await as_authenticated(bruno, MESSAGE, ours.id, conversation, ours.alice)
    for source in ("mirror", "chat"):
        with pytest.raises(Exception, match="row-level security"):
            await as_authenticated(
                bruno, MARK, ours.id, answer, ours.bruno, "love_it", source, None
            )
    # A token that names the other couple does not open a mirror on their pet either.
    for claims, user, couple in (
        (mixed[0], ours.alice, theirs),
        (mixed[1], theirs.alice, ours),
    ):
        with pytest.raises(Exception, match="row-level security"):
            await as_authenticated(
                claims, CONVERSATION, couple.id, couple.pet_of_alice.id, user, "mirror"
            )
        with pytest.raises(Exception, match="row-level security"):
            await as_authenticated(
                claims, MARK, ours.id, answer, user, "not_me", "mirror", None
            )
    # The mirror's person writes only a version of nothing: no token of theirs
    # adds a Ficha version, so a mirror answer never creates one.
    alice = ours.actor(ours.alice).claims
    with pytest.raises(Exception, match="row-level security"):
        await as_authenticated(alice, VERSION, ours.id, ours.pet_of_alice.id)


# Forgetting a memory and the messages it came from (TWO-124): the person who told it
# marks it forgotten, which also takes it back from the couple, and marks their own
# messages. Nobody else marks anything, and nothing is un-forgotten.

FORGET = (
    "with changed as ("
    "  update app.memories set deleted_at = now(), visibility = 'speaker' "
    "  where id = $1 returning id"
    ") select count(*) as value from changed"
)
FORGET_MESSAGE = (
    "with changed as ("
    "  update app.messages set forgotten_at = now() where id = $1 returning id"
    ") select count(*) as value from changed"
)


async def deleted_in_db(couples: Couples, memory: UUID) -> bool:
    rows = await couples.admin.fetch(
        "select deleted_at is not null as value from app.memories where id = $1", memory
    )
    return bool_at(rows[0], "value")


async def forgotten_in_db(couples: Couples, message: int) -> bool:
    rows = await couples.admin.fetch(
        "select forgotten_at is not null as value from app.messages where id = $1",
        message,
    )
    return bool_at(rows[0], "value")


async def add_exchange(couples: Couples, couple: TestCouple) -> tuple[UUID, int, int]:
    """Bruno's conversation with Alice's pet with one message each way: its id and the
    ids of the message and of the pet's answer."""
    conversation = await add_chat(couples, couple)
    rows = await couples.admin.fetch(
        "select id, role from app.messages where conversation_id = $1 order by id",
        conversation,
    )
    return conversation, int_at(rows[0], "id"), int_at(rows[1], "id")


@pytest.mark.parametrize("visibility", ["speaker", "couple"])
@pytest.mark.parametrize("url", [ADMIN_URL, API_URL])
async def test_the_speaker_forgets_a_memory_they_told(
    couples: Couples, url: str, visibility: str
) -> None:
    couple = await couples.create()
    memory = await add_memory(
        couples, couple, speaker=couple.bruno, content="Plan.", visibility=visibility
    )

    forgotten = await as_authenticated(
        couple.actor(couple.bruno).claims, FORGET, memory, url=url
    )

    assert forgotten == 1
    assert await deleted_in_db(couples, memory)
    assert await visibility_in_db(couples, memory) == "speaker"


@pytest.mark.parametrize("visibility", ["speaker", "couple"])
@pytest.mark.parametrize("url", [ADMIN_URL, API_URL])
async def test_the_other_person_forgets_no_memory_they_did_not_tell(
    couples: Couples, url: str, visibility: str
) -> None:
    couple = await couples.create()
    memory = await add_memory(
        couples,
        couple,
        speaker=couple.bruno,
        content="De Bruno.",
        visibility=visibility,
    )

    forgotten = await as_authenticated(
        couple.actor(couple.alice).claims, FORGET, memory, url=url
    )

    assert forgotten == 0
    assert not await deleted_in_db(couples, memory)
    assert await visibility_in_db(couples, memory) == visibility


@pytest.mark.parametrize("url", [ADMIN_URL, API_URL])
async def test_a_second_couple_forgets_nothing_of_the_first(
    couples: Couples, url: str
) -> None:
    ours, theirs = await couples.create(), await couples.create()
    private = await add_memory(couples, theirs, speaker=theirs.bruno, content="A.")
    shared = await add_memory(
        couples, theirs, speaker=theirs.alice, content="B.", visibility="couple"
    )
    # Our people, and ours with the other couple's claim: a token that mixes the `sub`
    # of one couple with the `couple_id` of the other.
    tokens = [
        ours.actor(ours.alice).claims,
        ours.actor(ours.bruno).claims,
        {**ours.actor(ours.bruno).claims, "couple_id": str(theirs.id)},
        {**ours.actor(ours.alice).claims, "couple_id": str(theirs.id)},
    ]

    for token in tokens:
        for target in (private, shared):
            assert await as_authenticated(token, FORGET, target, url=url) == 0

    assert not await deleted_in_db(couples, private)
    assert not await deleted_in_db(couples, shared)
    assert await visibility_in_db(couples, shared) == "couple"


async def test_a_shared_memory_is_forgotten_only_by_taking_it_back_from_the_couple(
    couples: Couples,
) -> None:
    couple = await couples.create()
    memory = await add_memory(
        couples, couple, speaker=couple.bruno, content="Plan.", visibility="couple"
    )
    forget_but_keep_it_shared = (
        "with changed as ("
        "  update app.memories set deleted_at = now() where id = $1 returning id"
        ") select count(*) as value from changed"
    )

    with pytest.raises(Exception, match="memories_forgotten_are_private"):
        await as_authenticated(
            couple.actor(couple.bruno).claims, forget_but_keep_it_shared, memory
        )

    assert not await deleted_in_db(couples, memory)


@pytest.mark.parametrize("url", [ADMIN_URL, API_URL])
async def test_the_partner_no_longer_reads_a_shared_memory_that_was_forgotten(
    couples: Couples, url: str
) -> None:
    couple = await couples.create()
    memory = await add_memory(
        couples, couple, speaker=couple.bruno, content="Plan.", visibility="couple"
    )
    alice = couple.actor(couple.alice).claims
    assert await as_authenticated(alice, MEMORY_COUNT, [memory], url=url) == 1

    await as_authenticated(couple.actor(couple.bruno).claims, FORGET, memory, url=url)

    # Not through the API's own queries, but straight against the table with her token.
    assert await as_authenticated(alice, MEMORY_COUNT, [memory], url=url) == 0


async def test_no_database_write_leaves_a_forgotten_memory_shared(
    couples: Couples,
) -> None:
    couple = await couples.create()
    memory = await add_memory(
        couples, couple, speaker=couple.bruno, content="Plan.", visibility="couple"
    )

    with pytest.raises(Exception, match="memories_forgotten_are_private"):
        await couples.admin.execute(
            "update app.memories set deleted_at = now() where id = $1", memory
        )


async def test_a_forgotten_memory_is_neither_revived_nor_shared(
    couples: Couples,
) -> None:
    couple = await couples.create()
    memory = await add_memory(couples, couple, speaker=couple.bruno, content="Plan.")
    claims = couple.actor(couple.bruno).claims
    await as_authenticated(claims, FORGET, memory)
    revive = (
        "with changed as ("
        "  update app.memories set deleted_at = null where id = $1 returning id"
        ") select count(*) as value from changed"
    )

    assert await as_authenticated(claims, revive, memory) == 0
    assert await as_authenticated(claims, SHARE, memory, "couple") == 0
    assert await as_authenticated(claims, FORGET, memory) == 0
    assert await deleted_in_db(couples, memory)
    assert await visibility_in_db(couples, memory) == "speaker"


async def test_a_token_without_the_second_factor_forgets_nothing(
    couples: Couples,
) -> None:
    couple = await couples.create()
    memory = await add_memory(couples, couple, speaker=couple.bruno, content="Plan.")

    forgotten = await as_authenticated(
        couple.actor(couple.bruno, aal="aal1").claims, FORGET, memory
    )

    assert forgotten == 0
    assert not await deleted_in_db(couples, memory)


@pytest.mark.parametrize("url", [ADMIN_URL, API_URL])
async def test_the_speaker_marks_their_own_messages_forgotten(
    couples: Couples, url: str
) -> None:
    couple = await couples.create()
    _, said, answered = await add_exchange(couples, couple)
    claims = couple.actor(couple.bruno).claims

    for message in (said, answered):
        assert await as_authenticated(claims, FORGET_MESSAGE, message, url=url) == 1
        assert await forgotten_in_db(couples, message)
    # They stay readable for who wrote them: they are still in the history.
    seen = await as_authenticated(
        claims,
        "select count(*) as value from app.messages where id = any($1::bigint[])",
        [said, answered],
        url=url,
    )
    assert seen == 2


@pytest.mark.parametrize("url", [ADMIN_URL, API_URL])
async def test_nobody_marks_forgotten_a_message_they_did_not_write(
    couples: Couples, url: str
) -> None:
    ours, theirs = await couples.create(), await couples.create()
    _, said, answered = await add_exchange(couples, ours)
    _, their_said, _ = await add_exchange(couples, theirs)
    strangers = [
        ours.actor(ours.alice).claims,  # the partner, who did not write them
        theirs.actor(theirs.bruno).claims,
        theirs.actor(theirs.alice).claims,
        # The `sub` of one couple with the `couple_id` of the other, both ways.
        {**ours.actor(ours.bruno).claims, "couple_id": str(theirs.id)},
        {**theirs.actor(theirs.bruno).claims, "couple_id": str(ours.id)},
    ]

    for token in strangers:
        for message in (said, answered):
            assert await as_authenticated(token, FORGET_MESSAGE, message, url=url) == 0
    # Bruno cannot reach another couple's messages either.
    assert (
        await as_authenticated(
            ours.actor(ours.bruno).claims, FORGET_MESSAGE, their_said, url=url
        )
        == 0
    )

    for message in (said, answered, their_said):
        assert not await forgotten_in_db(couples, message)


async def test_a_forgotten_message_is_not_unforgotten(couples: Couples) -> None:
    couple = await couples.create()
    _, said, _ = await add_exchange(couples, couple)
    claims = couple.actor(couple.bruno).claims
    await as_authenticated(claims, FORGET_MESSAGE, said)
    revive = (
        "with changed as ("
        "  update app.messages set forgotten_at = null where id = $1 returning id"
        ") select count(*) as value from changed"
    )

    assert await as_authenticated(claims, revive, said) == 0
    assert await forgotten_in_db(couples, said)


@pytest.mark.parametrize(
    "statement",
    [
        "update app.messages set content = 'otro' where id = $1",
        "update app.messages set user_id = gen_random_uuid() where id = $1",
        "update app.messages set conversation_id = gen_random_uuid() where id = $1",
        "update app.messages set reply_to = null where id = $1",
        "update app.messages set forgotten_at = now(), content = 'otro' where id = $1",
        "delete from app.messages where id = $1",
    ],
)
async def test_the_speaker_changes_nothing_else_of_a_message(
    couples: Couples, statement: str
) -> None:
    couple = await couples.create()
    _, said, _ = await add_exchange(couples, couple)

    connection = await connect(ADMIN_URL)
    try:
        async with connection.transaction():
            await connection.execute("set local role authenticated")
            await connection.execute(
                "select set_config('request.jwt.claims', $1, true)",
                json.dumps(dict(couple.actor(couple.bruno).claims)),
            )
            with pytest.raises(Exception, match="permission denied"):
                await connection.execute(statement, said)
    finally:
        await connection.close()


async def with_summary(couples: Couples, conversation: UUID) -> None:
    await couples.admin.execute(
        "update app.conversations set summary = 'Resumen.', "
        "summary_through_message_id = (select max(id) from app.messages "
        "where conversation_id = $1) where id = $1",
        conversation,
    )


@pytest.mark.parametrize("url", [ADMIN_URL, API_URL])
async def test_a_forgotten_message_drops_the_summary_that_may_carry_it(
    couples: Couples, url: str
) -> None:
    couple = await couples.create()
    conversation, said, _ = await add_exchange(couples, couple)
    # A conversation of someone else's, which is none of this forgetting's business.
    elsewhere = await couples.create()
    other, _, _ = await add_exchange(couples, elsewhere)
    await with_summary(couples, conversation)
    await with_summary(couples, other)

    await as_authenticated(
        couple.actor(couple.bruno).claims, FORGET_MESSAGE, said, url=url
    )

    rows = await couples.admin.fetch(
        "select id, summary, summary_through_message_id, "
        "last_forgotten_at is not null as marked from app.conversations "
        "where id = any($1::uuid[])",
        [conversation, other],
    )
    by_id = {uuid_at(row, "id"): row for row in rows}
    assert by_id[conversation]["summary"] is None
    assert by_id[conversation]["summary_through_message_id"] is None
    assert bool_at(by_id[conversation], "marked")
    # The couple's other conversation is none of its business.
    assert by_id[other]["summary"] == "Resumen."
    assert not bool_at(by_id[other], "marked")


async def test_a_message_forgotten_by_any_means_marks_its_conversation(
    couples: Couples,
) -> None:
    couple = await couples.create()
    conversation, said, _ = await add_exchange(couples, couple)
    await with_summary(couples, conversation)

    await couples.admin.execute(
        "update app.messages set forgotten_at = now() where id = $1", said
    )

    row = (
        await couples.admin.fetch(
            "select summary, last_forgotten_at is not null as marked "
            "from app.conversations where id = $1",
            conversation,
        )
    )[0]
    assert row["summary"] is None
    assert bool_at(row, "marked")


# What the pet was given in a turn (TWO-75). A record is private to who sent the message
# it belongs to: it is inserted by them, in their own name, for a pet's answer in their
# own normal conversation and for a memory they may read, active and of that pet. Nobody
# changes or deletes it, and its insert is what marks a memory as accessed.

RECORD = """
with added as (
  insert into app.memory_retrievals
    (couple_id, message_id, memory_id, user_id, rank, score, similarity)
  values ($1, $2, $3, $4, $5, 0.8, 0.7)
  returning 1
)
select count(*) as value from added
"""


async def recall_scene(couples: Couples, couple: TestCouple) -> tuple[int, int, UUID]:
    """Bruno's conversation with Alice's pet, with a memory of his on that pet: the ids
    of his message, of the pet's answer and of the memory."""
    message, answer = await add_unmarked_chat(couples, couple)
    memory = await add_memory(couples, couple, speaker=couple.bruno, content="Perro.")
    return message, answer, memory


async def record_as_bruno(
    couple: TestCouple, answer: int, memory: UUID, rank: int = 1
) -> object:
    return await as_authenticated(
        couple.actor(couple.bruno).claims,
        RECORD,
        couple.id,
        answer,
        memory,
        couple.bruno,
        rank,
    )


async def test_only_who_sent_the_message_reads_what_the_pet_was_given(
    couples: Couples,
) -> None:
    couple = await couples.create()
    _, answer, memory = await recall_scene(couples, couple)
    await record_as_bruno(couple, answer, memory)
    # Even when the memory is shared with the couple, what the pet was given is not.
    await couples.admin.execute(
        "update app.memories set visibility = 'couple' where id = $1", memory
    )
    query = "select count(*) as value from app.memory_retrievals"

    for url in (ADMIN_URL, API_URL):
        assert (
            await as_authenticated(couple.actor(couple.alice).claims, query, url=url)
            == 0
        )
        assert (
            await as_authenticated(couple.actor(couple.bruno).claims, query, url=url)
            == 1
        )


async def test_a_person_records_a_memory_for_the_pets_answer_to_them(
    couples: Couples,
) -> None:
    couple = await couples.create()
    _, answer, memory = await recall_scene(couples, couple)

    assert await record_as_bruno(couple, answer, memory) == 1


async def test_a_person_records_a_memory_the_other_one_shared_with_the_couple(
    couples: Couples,
) -> None:
    couple = await couples.create()
    _, answer, _ = await recall_scene(couples, couple)
    shared = await add_memory(
        couples,
        couple,
        speaker=couple.alice,
        content="Plan.",
        visibility="couple",
        pet_id=couple.pet_of_alice.id,
    )

    assert await record_as_bruno(couple, answer, shared) == 1


async def test_nobody_records_for_an_answer_that_is_not_theirs(
    couples: Couples,
) -> None:
    ours = await couples.create()
    theirs = await couples.create()
    _, answer, memory = await recall_scene(couples, ours)
    alice = ours.actor(ours.alice).claims
    stranger = theirs.actor(theirs.bruno).claims

    # The other person of the couple and another couple's, in their own name and in
    # Bruno's, whose answer it is.
    for claims, couple, user in (
        (alice, ours, ours.alice),
        (alice, ours, ours.bruno),
        (stranger, theirs, theirs.bruno),
        (stranger, ours, ours.bruno),
    ):
        with pytest.raises(Exception, match="row-level security"):
            await as_authenticated(claims, RECORD, couple.id, answer, memory, user, 1)


async def test_nobody_records_in_the_name_of_the_other_person(
    couples: Couples,
) -> None:
    couple = await couples.create()
    _, answer, memory = await recall_scene(couples, couple)

    with pytest.raises(Exception, match="row-level security"):
        await as_authenticated(
            couple.actor(couple.bruno).claims,
            RECORD,
            couple.id,
            answer,
            memory,
            couple.alice,
            1,
        )


async def test_only_a_pets_answer_has_records(couples: Couples) -> None:
    couple = await couples.create()
    own_message, _, memory = await recall_scene(couples, couple)

    with pytest.raises(Exception, match="row-level security"):
        await record_as_bruno(couple, own_message, memory)


async def test_a_mirror_answer_never_has_records(couples: Couples) -> None:
    couple = await couples.create()
    answer = await add_mirror_answer(couples, couple)
    memory = await add_memory(
        couples,
        couple,
        speaker=couple.bruno,
        content="Compartida.",
        visibility="couple",
        pet_id=couple.pet_of_alice.id,
    )

    with pytest.raises(Exception, match="row-level security"):
        await as_authenticated(
            couple.actor(couple.alice).claims,
            RECORD,
            couple.id,
            answer,
            memory,
            couple.alice,
            1,
        )


async def test_nobody_records_a_memory_they_may_not_read(couples: Couples) -> None:
    couple = await couples.create()
    _, answer, _ = await recall_scene(couples, couple)
    private = await add_memory(
        couples,
        couple,
        speaker=couple.alice,
        content="Privada de Alice.",
        pet_id=couple.pet_of_alice.id,
    )

    with pytest.raises(Exception, match="row-level security"):
        await record_as_bruno(couple, answer, private)


async def test_nobody_records_a_memory_of_another_pet(couples: Couples) -> None:
    couple = await couples.create()
    _, answer, _ = await recall_scene(couples, couple)
    elsewhere = await add_memory(
        couples,
        couple,
        speaker=couple.bruno,
        content="De la otra mascota.",
        pet_id=couple.pet_of_bruno.id,
    )

    with pytest.raises(Exception, match="row-level security"):
        await record_as_bruno(couple, answer, elsewhere)


@pytest.mark.parametrize(
    "retire",
    [
        "update app.memories set deleted_at = now() where id = $1",
        "update app.memories set superseded_by = (select id from app.memories "
        "where id <> $1 limit 1) where id = $1",
    ],
)
async def test_nobody_records_a_retired_memory(couples: Couples, retire: str) -> None:
    couple = await couples.create()
    _, answer, memory = await recall_scene(couples, couple)
    await add_memory(couples, couple, speaker=couple.bruno, content="Nueva.")
    await couples.admin.execute(retire, memory)

    with pytest.raises(Exception, match="row-level security"):
        await record_as_bruno(couple, answer, memory)


async def test_a_token_without_the_second_factor_records_nothing(
    couples: Couples,
) -> None:
    couple = await couples.create()
    _, answer, memory = await recall_scene(couples, couple)

    with pytest.raises(Exception, match="row-level security"):
        await as_authenticated(
            couple.actor(couple.bruno, aal="aal1").claims,
            RECORD,
            couple.id,
            answer,
            memory,
            couple.bruno,
            1,
        )


@pytest.mark.parametrize("rank", [0, 9, -1])
async def test_a_record_ranks_between_one_and_eight(
    couples: Couples, rank: int
) -> None:
    couple = await couples.create()
    _, answer, memory = await recall_scene(couples, couple)

    with pytest.raises(Exception, match="memory_retrievals_rank_check"):
        await record_as_bruno(couple, answer, memory, rank)


async def test_an_answer_records_a_memory_once_and_a_rank_once(
    couples: Couples,
) -> None:
    couple = await couples.create()
    _, answer, memory = await recall_scene(couples, couple)
    other = await add_memory(couples, couple, speaker=couple.bruno, content="Gato.")
    await record_as_bruno(couple, answer, memory, 1)

    with pytest.raises(Exception, match="memory_retrievals_pkey"):
        await record_as_bruno(couple, answer, memory, 2)
    with pytest.raises(Exception, match="memory_retrievals_message_id_rank_key"):
        await record_as_bruno(couple, answer, other, 1)


@pytest.mark.parametrize(
    "statement",
    [
        "update app.memory_retrievals set rank = 2",
        "update app.memory_retrievals set score = 0",
        "update app.memory_retrievals set memory_id = memory_id",
        "delete from app.memory_retrievals",
        "truncate app.memory_retrievals",
    ],
)
async def test_nobody_changes_or_deletes_a_record(
    couples: Couples, statement: str
) -> None:
    couple = await couples.create()
    await add_event(couples, couple)

    connection = await connect(ADMIN_URL)
    try:
        async with connection.transaction():
            await connection.execute("set local role authenticated")
            await connection.execute(
                "select set_config('request.jwt.claims', $1, true)",
                json.dumps(dict(couple.actor(couple.bruno).claims)),
            )
            with pytest.raises(Exception, match="permission denied"):
                await connection.execute(statement)
    finally:
        await connection.close()


async def test_a_record_marks_the_memory_as_accessed_though_no_token_writes_it(
    couples: Couples,
) -> None:
    couple = await couples.create()
    _, answer, memory = await recall_scene(couples, couple)
    shared = await add_memory(
        couples,
        couple,
        speaker=couple.alice,
        content="Plan.",
        visibility="couple",
        pet_id=couple.pet_of_alice.id,
    )
    for rank, recalled in enumerate((memory, shared), start=1):
        await record_as_bruno(couple, answer, recalled, rank)

    rows = await couples.admin.fetch(
        "select id, access_count, last_accessed_at is not null as accessed "
        "from app.memories where id = any($1::uuid[])",
        [memory, shared],
    )

    accessed = {
        uuid_at(row, "id"): (int_at(row, "access_count"), bool_at(row, "accessed"))
        for row in rows
    }
    assert accessed == {memory: (1, True), shared: (1, True)}


async def test_a_memory_purged_takes_its_records_with_it(couples: Couples) -> None:
    couple = await couples.create()
    await add_event(couples, couple)
    await couples.admin.execute(
        "update app.memories set deleted_at = now() - interval '31 days' "
        "where couple_id = $1",
        couple.id,
    )

    connection = await connect(WORKER_URL)
    try:
        deleted = await connection.fetch(
            "delete from app.memories where couple_id = $1 and deleted_at is not null "
            "returning id",
            couple.id,
        )
    finally:
        await connection.close()

    assert len(deleted) == 1
    left = await couples.admin.fetch(
        "select count(*) as n from app.memory_retrievals where couple_id = $1",
        couple.id,
    )
    assert int_at(left[0], "n") == 0
