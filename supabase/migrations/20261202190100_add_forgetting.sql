-- Forgetting a memory (spec TWO-60, ticket TWO-124; ADR 0029). The person who told a
-- memory asks the pet to forget it: the memory is retired (`deleted_at`) and, with it, the
-- messages it came from (`forgotten_at`), so that nothing reads them again; the worker
-- deletes the memory for good thirty days later. The messages are never deleted: they
-- stay in the history of who wrote them.
--
-- Everything here is the least a token or the worker needs. A person writes two columns
-- more (`memories.deleted_at` and `messages.forgotten_at`), the worker may delete what was
-- forgotten, and a trigger keeps the conversation honest about it.

-- A forgotten memory is private to whoever told it: the partner of a shared memory stops
-- reading it the moment it is forgotten, whatever reads it and however it was forgotten.
-- The column check says so for every writer, so no policy or query has to remember to.
update app.memories set visibility = 'speaker'
  where deleted_at is not null and visibility <> 'speaker';

alter table app.memories
  add constraint memories_forgotten_are_private
  check (deleted_at is null or visibility = 'speaker');

-- A memory the new one replaced (`superseded_by`) goes with it when it is deleted for
-- good: without this the purge of a forgotten memory would fail on the foreign key, and
-- the other way out, clearing the pointer, would bring the old version back as active.
alter table app.memories
  drop constraint memories_superseded_by_fkey,
  add constraint memories_superseded_by_fkey
    foreign key (superseded_by) references app.memories on delete cascade;

-- The person forgets a memory of theirs that is not forgotten yet: `deleted_at` is the
-- second column a token writes (after `visibility`, migration 20261202170100). The row
-- after must be forgotten, which together with the check above means private: this
-- policy cannot be used to share anything. A memory that was replaced can be forgotten
-- too (the memories that cite a forgotten message are retired with it), but nothing
-- brings a forgotten one back: the row before must not be forgotten.
grant update (deleted_at) on app.memories to authenticated;

create policy speaker_forget on app.memories
  for update to authenticated
  using (
    couple_id = (select app.current_couple_id())
    and speaker_user_id = (select auth.uid())
    and deleted_at is null
  )
  with check (
    couple_id = (select app.current_couple_id())
    and speaker_user_id = (select auth.uid())
    and deleted_at is not null
  );

-- The person marks their own messages forgotten: the one column more a token writes on
-- `messages`. The restrictive `speaker_only` already limits it to their own, and a message
-- already forgotten is nobody's to change any more, so the mark is one way.
grant update (forgotten_at) on app.messages to authenticated;

drop policy speaker_update on app.messages;

create policy speaker_update on app.messages
  for update to authenticated
  using (
    couple_id = (select app.current_couple_id())
    and forgotten_at is null
  )
  with check (couple_id = (select app.current_couple_id()));

-- When something of a conversation is forgotten: the moment, so that a job that read the
-- conversation before it can tell that it changed (the extraction and the rolling summary
-- store only if it is still as they read it), and the summary goes, since it may carry
-- what was forgotten. It is rebuilt from the messages that are left, as any summary is.
-- The worker does not see a forgotten message, so this is the only way it learns.
alter table app.conversations add column last_forgotten_at timestamptz;

-- `security definer` only to write these two things of the conversation of the message
-- that was just forgotten: the person's token has no write on either, and must not.
create function app.stamp_forgotten_message()
returns trigger
language plpgsql
security definer
set search_path = ''
as $$
begin
  update app.conversations
  set summary = null,
      summary_through_message_id = null,
      last_forgotten_at = clock_timestamp()
  where id = new.conversation_id;
  return null;
end;
$$;

revoke all on function app.stamp_forgotten_message() from public;

create trigger stamp_forgotten
  after update of forgotten_at on app.messages
  for each row
  when (old.forgotten_at is null and new.forgotten_at is not null)
  execute function app.stamp_forgotten_message();

-- The purge (the worker's sweep): it deletes a memory only once it was retired by
-- `deleted_at`, which a person's forgetting and the extraction's `delete` both fill. That
-- it was thirty days ago is the sweep's rule, not the role's.
grant delete on app.memories to twochi_worker;

create policy worker_purge on app.memories
  for delete to twochi_worker
  using (deleted_at is not null);
