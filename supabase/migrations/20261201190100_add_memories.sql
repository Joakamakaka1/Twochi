-- The pet's memories (spec TWO-60, ticket TWO-72; Datos y vectores, «Tabla `memories` y
-- embeddings»): atomic sentences the worker extracts from a closed conversation, each
-- with its vector, who told it and who may read it. Template of the table: couple_id,
-- read by couple, restrictive aal2, created_at. Private content, so it adds a per-person
-- policy: what a person told the pet is read by them alone unless it is shared.
--
-- Only the worker writes it, as `twochi_worker` and with policies of its own (below):
-- no token inserts, updates or deletes a memory. A memory is never destroyed: an update
-- creates a new one and marks the old one `superseded_by`, and a delete fills
-- `deleted_at`. The Recuerdos screen (TWO-76) will add the person's own writes.
--
-- No vector index at the start: an exact search filtered by pet is exact and fast with a
-- few thousand rows per pet.

create extension if not exists vector with schema extensions;

create table app.memories (
  id                      uuid primary key default gen_random_uuid(),
  couple_id               uuid not null references app.couples,
  pet_id                  uuid not null,
  -- Who it is about and who told it.
  subject_user_id         uuid,
  speaker_user_id         uuid,
  visibility              text not null default 'speaker'
                          check (visibility in ('speaker', 'couple')),
  kind                    text not null
                          check (kind in ('fact', 'preference', 'event', 'plan', 'joke', 'episode')),
  -- The domain's MEMORY_MAX_LENGTH, and EPISODE_MAX_LENGTH for the episode.
  content                 text not null check (char_length(content) between 1 and 1200),
  content_hash            text not null,
  importance              smallint not null check (importance between 1 and 10),
  occurred_at             timestamptz,
  source_conversation_id  uuid references app.conversations,
  source_message_ids      bigint[] not null default '{}',
  embedding               extensions.vector(1024) not null,
  embedding_model         text not null,
  extraction_version      text not null,
  fts                     tsvector generated always as (to_tsvector('spanish', content)) stored,
  last_accessed_at        timestamptz,
  access_count            integer not null default 0 check (access_count >= 0),
  superseded_by           uuid references app.memories,
  deleted_at              timestamptz,
  created_at              timestamptz not null default now(),
  unique (pet_id, content_hash),
  foreign key (couple_id, pet_id) references app.pets (couple_id, id),
  foreign key (couple_id, subject_user_id) references app.profiles (couple_id, user_id),
  foreign key (couple_id, speaker_user_id) references app.profiles (couple_id, user_id)
);

create index memories_couple on app.memories (couple_id);
create index memories_active on app.memories (pet_id)
  where superseded_by is null and deleted_at is null;
create index memories_fts on app.memories using gin (fts);

alter table app.memories enable row level security;

create policy couple_read on app.memories
  for select to authenticated
  using (couple_id = (select app.current_couple_id()));

create policy second_factor on app.memories
  as restrictive for all to authenticated
  using ((select app.has_second_factor()))
  with check ((select app.has_second_factor()));

-- Per person, restrictive like aal2: it narrows the couple's policy, never widens it.
create policy speaker_read on app.memories
  as restrictive for select to authenticated
  using (visibility = 'couple'
         or speaker_user_id = (select auth.uid()));

-- A token only reads. Writing a memory is the worker's, and sharing or forgetting one
-- will be the person's, with its own grants in TWO-76.
grant select on app.memories to authenticated;

-- When a conversation's memories were extracted and by which version of the extraction:
-- both or neither, and never a mirror conversation's, which never makes memories. The
-- worker's sweep takes the normal conversations that have neither. A failed extraction
-- is only counted (how many sweeps failed and when the last one did), never described:
-- past three, the sweep leaves the conversation alone.
alter table app.conversations
  add column memory_extracted_at timestamptz,
  add column extraction_version text,
  add column extraction_failures smallint not null default 0
    check (extraction_failures >= 0),
  add column extraction_failed_at timestamptz,
  add constraint extraction_failures_and_their_moment_come_together
    check ((extraction_failures = 0) = (extraction_failed_at is null)),
  add constraint extraction_and_its_mark_come_together
    check ((memory_extracted_at is null) = (extraction_version is null)),
  add constraint only_normal_conversations_are_extracted
    check (memory_extracted_at is null or mode = 'normal');

create index conversations_to_extract
  on app.conversations (extraction_failures, last_message_at)
  where memory_extracted_at is null and mode = 'normal';

-- The worker's part (migration 20261201170200 gave it the role). It reads every
-- couple's memories, to tell what is already kept and what to compare a candidate
-- with; the code that does so narrows them to what the speaker may read.
grant select on app.memories to twochi_worker;

create policy worker_read on app.memories
  for select to twochi_worker
  using (true);

-- It inserts only private memories, told by the person who talked in the normal
-- conversation they come from, about the pet of that conversation: what a prompt or a
-- bug of the extraction could get wrong, the database refuses. `id` and what the memory
-- accumulates later (accesses) are not its to set.
grant insert (
  couple_id, pet_id, subject_user_id, speaker_user_id, visibility, kind, content,
  content_hash, importance, occurred_at, source_conversation_id, source_message_ids,
  embedding, embedding_model, extraction_version, created_at
) on app.memories to twochi_worker;

create policy worker_write on app.memories
  for insert to twochi_worker
  with check (
    visibility = 'speaker'
    and speaker_user_id is not null
    and exists (
      select 1 from app.conversations c
      where c.id = memories.source_conversation_id
        and c.mode = 'normal'
        and c.user_id = memories.speaker_user_id
        and c.pet_id = memories.pet_id
        and c.couple_id = memories.couple_id
    )
  );

-- An update replaces a memory with a new one, and a delete retires it: both only fill a
-- mark, and only on a memory that is still active.
grant update (superseded_by, deleted_at) on app.memories to twochi_worker;

-- Only a private memory of the person whose conversation the job is extracting (the job
-- says so with `twochi.speaker` at the start of its transaction), never one shared with
-- the couple, and a replacement has to be another active memory of the same pet and the
-- same speaker: a bug of the extraction cannot retire another person's memory, or
-- another couple's, whatever its SQL says.
create policy worker_retire on app.memories
  for update to twochi_worker
  using (
    superseded_by is null and deleted_at is null
    and visibility = 'speaker'
    and speaker_user_id = nullif(current_setting('twochi.speaker', true), '')::uuid
  )
  with check (
    visibility = 'speaker'
    and speaker_user_id = nullif(current_setting('twochi.speaker', true), '')::uuid
    and (
      superseded_by is null
      or exists (
        select 1 from app.memories replacement
        where replacement.id = memories.superseded_by
          and replacement.id <> memories.id
          and replacement.pet_id = memories.pet_id
          and replacement.speaker_user_id = memories.speaker_user_id
          and replacement.superseded_by is null
          and replacement.deleted_at is null
      )
    )
  );

grant update (
  memory_extracted_at, extraction_version, extraction_failures, extraction_failed_at
) on app.conversations to twochi_worker;

-- Who talked to whom, and when, to write the memories in the names of the people and in
-- the dates of the couple: these columns only. The worker reads no tastes, no needs and
-- no quiet hours.
grant select (id, represents_user_id) on app.pets to twochi_worker;
grant select (user_id, display_name) on app.profiles to twochi_worker;
grant select (id, timezone) on app.couples to twochi_worker;

create policy worker_read on app.pets
  for select to twochi_worker
  using (true);

create policy worker_read on app.profiles
  for select to twochi_worker
  using (true);

create policy worker_read on app.couples
  for select to twochi_worker
  using (true);
