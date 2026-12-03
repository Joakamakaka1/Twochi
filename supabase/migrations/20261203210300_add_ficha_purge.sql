-- What the Ficha's owner deleted is deleted for good thirty days later (spec TWO-60,
-- ticket TWO-81; ADR 0034). The worker's sweep deletes the traits and the style samples
-- deleted more than thirty days ago, and clears the rendered text of the Fichas that
-- another one replaced more than thirty days ago: each rendered Ficha carries the
-- sensitive topics and the samples of its day, so the text would outlive the deletion
-- the person asked for.
--
-- The thirty days are the sweep's (`purge_cutoff`); the policies here say them too,
-- against the database's own clock and with a day of margin, as for the memories
-- (TWO-134): from the 29th day on and not a minute earlier. A sweep with a wrong clock
-- cannot delete what was deleted a moment ago. `authenticated` gets nothing new: no
-- token deletes.

-- A Ficha is replaced by the pet's next version, not by an older text that came back.
-- With one row per content, going back to an earlier Ficha reused its row, which then
-- was in use with a lower number than the one that replaced it: "replaced" and "in use"
-- stopped being the same thing. Now a version is replaced the day the next number is
-- born, and the last one is the one in use. A Ficha that goes back gets its own row.
alter table app.persona_versions
  drop constraint persona_versions_pet_id_content_hash_key;

-- The mirror still looks a version up by its hash (ADR 0031).
create index persona_versions_pet_hash on app.persona_versions (pet_id, content_hash);

-- A cleared version keeps its hash, its token count and its number, so the messages
-- that cite it stay whole; only the text goes. `rendered_purged_at` says so without
-- the worker having to read the text, which it never may.
alter table app.persona_versions
  alter column rendered drop not null,
  add column rendered_purged_at timestamptz,
  add constraint persona_versions_text_or_cleared
    check ((rendered is null) = (rendered_purged_at is not null));

-- The traits and the samples: delete what was deleted thirty days ago, and nothing else.
-- The role sees only the id and the date of those rows, and only of the ones it may
-- delete (a DELETE with a condition reads them, so the read policy narrows it as well).
grant select (id, deleted_at) on app.persona_traits to twochi_worker;
grant delete on app.persona_traits to twochi_worker;

create policy worker_read on app.persona_traits
  for select to twochi_worker
  using (deleted_at < now() - interval '29 days');

create policy worker_purge on app.persona_traits
  for delete to twochi_worker
  using (deleted_at < now() - interval '29 days');

grant select (id, deleted_at) on app.style_samples to twochi_worker;
grant delete on app.style_samples to twochi_worker;

create policy worker_read on app.style_samples
  for select to twochi_worker
  using (deleted_at < now() - interval '29 days');

create policy worker_purge on app.style_samples
  for delete to twochi_worker
  using (deleted_at < now() - interval '29 days');

-- The rendered Fichas: the role finds which were replaced, by pet, number and date, and
-- clears the text of those whose next version is 29 days old or more. It reads no text and
-- no hash, and the one in use (the pet's last) has no next, so it is never touched.
-- Clearing is one way: a cleared row is out of reach, and a row cannot be updated
-- without marking it cleared.
grant select (id, pet_id, version, created_at, rendered_purged_at)
  on app.persona_versions to twochi_worker;
grant update (rendered, rendered_purged_at) on app.persona_versions to twochi_worker;

create policy worker_read on app.persona_versions
  for select to twochi_worker
  using (true);

create policy worker_clear on app.persona_versions
  for update to twochi_worker
  using (
    rendered_purged_at is null
    and (
      select n.created_at
      from app.persona_versions n
      where n.pet_id = persona_versions.pet_id and n.version > persona_versions.version
      order by n.version
      limit 1
    ) < now() - interval '29 days'
  )
  with check (rendered_purged_at is not null);
