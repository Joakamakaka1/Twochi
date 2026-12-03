-- What the pet was given to remember in a turn (spec TWO-60, ticket TWO-75; ADR 0032;
-- Datos y vectores, «Recuperación»): one row for each memory that reached the prompt of
-- an answer, with its rank and what put it there. The base of the evals that ask whether
-- the right memories came and whether the answer used them (criteria 9, 10 and 14).
-- Template of the table: couple_id, read by couple, restrictive aal2, created_at.
--
-- Private content: it says what a person told the pet and what was said to them, so
-- only who sent the message it belongs to reads it (`sender_only`, restrictive), even
-- when the memory itself is shared with the couple. The API writes it in the third
-- transaction of the turn, as `authenticated` (ADR 0009), and column grants follow that
-- decision: a row is inserted, and nothing updates or deletes it. The only way a
-- memory's `last_accessed_at` and `access_count` ever change is the trigger below, which
-- follows an insert here: no token writes them.

create table app.memory_retrievals (
  message_id  bigint not null references app.messages,
  -- The purge of a forgotten memory takes its records with it.
  memory_id   uuid not null references app.memories on delete cascade,
  couple_id   uuid not null references app.couples,
  -- Who sent the message the pet answered: the one who reads this row.
  user_id     uuid not null,
  -- The domain's RECALL_LIMIT: at most eight reach the prompt, the best one first.
  rank        smallint not null check (rank between 1 and 8),
  -- What the engine scored it (similarity, recency and importance) and the cosine
  -- similarity alone, to tune the weights and the threshold with the evals.
  score       real not null,
  similarity  real not null,
  created_at  timestamptz not null default now(),
  primary key (message_id, memory_id),
  unique (message_id, rank),
  foreign key (couple_id, user_id) references app.profiles (couple_id, user_id)
);

create index memory_retrievals_couple on app.memory_retrievals (couple_id);
-- The purge deletes memories: its cascade looks the records up by memory.
create index memory_retrievals_memory on app.memory_retrievals (memory_id);

alter table app.memory_retrievals enable row level security;

create policy couple_read on app.memory_retrievals
  for select to authenticated
  using (couple_id = (select app.current_couple_id()));

create policy second_factor on app.memory_retrievals
  as restrictive for all to authenticated
  using ((select app.has_second_factor()))
  with check ((select app.has_second_factor()));

-- Per person, restrictive like aal2: it narrows the couple's policy, never widens it.
create policy sender_only on app.memory_retrievals
  as restrictive for all to authenticated
  using (user_id = (select auth.uid()))
  with check (user_id = (select auth.uid()));

-- In one's own name, for a pet's answer of one's own normal conversation (a mirror
-- conversation never has memories) and a memory that person may read, active and of that
-- very pet. The messages, conversations and memories the subquery sees are already only
-- what the caller may read (`speaker_only` and `speaker_read`), and the conditions say it
-- again: a foreign key alone would let a row point at anyone's message or memory, and it
-- never checks the couple.
create policy sender_insert on app.memory_retrievals
  for insert to authenticated
  with check (
    couple_id = (select app.current_couple_id())
    and user_id = (select auth.uid())
    and exists (
      select 1
      from app.messages m
      join app.conversations c on c.id = m.conversation_id
      join app.memories memory on memory.id = memory_retrievals.memory_id
      where m.id = memory_retrievals.message_id
        and m.couple_id = memory_retrievals.couple_id
        and m.user_id = (select auth.uid())
        and m.role = 'pet'
        and c.mode = 'normal'
        and memory.couple_id = memory_retrievals.couple_id
        and memory.pet_id = c.pet_id
        and (memory.visibility = 'couple'
             or memory.speaker_user_id = (select auth.uid()))
        and memory.superseded_by is null
        and memory.deleted_at is null
    )
  );

grant select on app.memory_retrievals to authenticated;
grant insert (
  couple_id, message_id, memory_id, user_id, rank, score, similarity, created_at
) on app.memory_retrievals to authenticated;

-- A memory given to the pet is a memory accessed: when, and how many times. A token
-- cannot write these columns of `memories`, and a memory the partner shared is not
-- the reader's to update, so the insert above does it: `security definer`, only for the
-- memory of the row that was just inserted, and only these two columns. The moment is
-- the row's `created_at` but never more than a day past now (a margin for clocks): a
-- writer that sets it further ahead would pin the memory's `last_accessed_at` there for
-- good, since `greatest` never goes back.
create function app.stamp_memory_access()
returns trigger
language plpgsql
security definer
set search_path = ''
as $$
begin
  update app.memories
  set last_accessed_at = greatest(
        last_accessed_at, least(new.created_at, now() + interval '1 day')
      ),
      access_count = access_count + 1
  where id = new.memory_id;
  return null;
end;
$$;

revoke all on function app.stamp_memory_access() from public;

create trigger stamp_access
  after insert on app.memory_retrievals
  for each row
  execute function app.stamp_memory_access();
