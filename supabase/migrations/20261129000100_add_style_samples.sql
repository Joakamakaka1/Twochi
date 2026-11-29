-- The Ficha's style samples (spec TWO-60, ticket TWO-63): real, short messages a person
-- pastes so the pet that represents them writes like them. Template of the table:
-- couple_id, read by couple, restrictive aal2, created_at.
--
-- Private content: only their author reads or writes them, and the author is always the
-- person the pet represents. The caretaker's turn gets them only through
-- `style_samples_for_turn`, the sister of `persona_traits_for_turn` with the same limits
-- (ADR 0018). Column grants follow ADR 0009: a sample is added and deleted, never
-- edited, and its row stays with `deleted_at`.

create table app.style_samples (
  id              uuid primary key default gen_random_uuid(),
  couple_id       uuid not null,
  pet_id          uuid not null,
  author_user_id  uuid not null,
  -- The domain's STYLE_SAMPLE_MAX_LENGTH, with something to read: a zero-width joiner
  -- (U+200D, which joins the parts of many emoji) is allowed but is not enough on its own.
  content         text not null check (char_length(content) between 1 and 300
                                        and content ~ '[^[:space:]\u200d]'),
  -- The front's key for one «añadir», reused on its retries; per author, as for traits.
  idempotency_key text not null check (idempotency_key ~ '^[A-Za-z0-9_-]{1,64}$'),
  deleted_at      timestamptz,
  created_at      timestamptz not null default now(),
  unique (author_user_id, idempotency_key),
  foreign key (couple_id, pet_id) references app.pets (couple_id, id),
  foreign key (couple_id, author_user_id) references app.profiles (couple_id, user_id)
);

create index style_samples_couple on app.style_samples (couple_id);
create index style_samples_pet_created on app.style_samples (pet_id, created_at);

alter table app.style_samples enable row level security;

create policy couple_read on app.style_samples
  for select to authenticated
  using (couple_id = (select app.current_couple_id()));

create policy second_factor on app.style_samples
  as restrictive for all to authenticated
  using ((select app.has_second_factor()))
  with check ((select app.has_second_factor()));

-- Per person, restrictive like aal2: only the author ever reads or writes a sample, a
-- deleted one included, so deleting it again changes nothing.
create policy author_only on app.style_samples
  as restrictive for all to authenticated
  using (author_user_id = (select auth.uid()))
  with check (author_user_id = (select auth.uid()));

-- In one's own name, on the pet that represents the caller. The pets the subquery sees
-- are already only the caller's couple's (couple_read on app.pets).
create policy author_insert on app.style_samples
  for insert to authenticated
  with check (
    couple_id = (select app.current_couple_id())
    and author_user_id = (select auth.uid())
    and exists (
      select 1 from app.pets p
      where p.id = pet_id and p.represents_user_id = (select auth.uid())
    )
  );

-- The author deletes a sample not yet deleted; `deleted_at` is the only column granted.
create policy author_update on app.style_samples
  for update to authenticated
  using (
    couple_id = (select app.current_couple_id())
    and deleted_at is null
    and author_user_id = (select auth.uid())
  )
  with check (
    couple_id = (select app.current_couple_id())
    and author_user_id = (select auth.uid())
  );

grant select on app.style_samples to authenticated;
grant insert (couple_id, pet_id, author_user_id, content, idempotency_key, created_at)
  on app.style_samples to authenticated;
grant update (deleted_at) on app.style_samples to authenticated;

-- The samples of a pet its voice needs: those not deleted, in the order pasted. Rows
-- only for the caretaker of the pet, in their couple, with the second factor and in a
-- session the API opened; for anyone else, nothing. Named for its only use: the turn's
-- render.
create function app.style_samples_for_turn(p_pet_id uuid)
returns table (
  id             uuid,
  pet_id         uuid,
  author_user_id uuid,
  content        text,
  created_at     timestamptz,
  deleted_at     timestamptz
)
language sql
stable
security definer
set search_path = ''
as $$
  select s.id, s.pet_id, s.author_user_id, s.content, s.created_at, s.deleted_at
  from app.style_samples s
  join app.pets p on p.id = s.pet_id and p.couple_id = s.couple_id
  where s.pet_id = p_pet_id
    and s.deleted_at is null
    and p.caretaker_user_id = (select auth.uid())
    and p.couple_id = (select app.current_couple_id())
    and (select app.has_second_factor())
    -- The login, not the role: the API's transactions `set local role authenticated`.
    and session_user = 'twochi_api'
  order by s.created_at, s.id
$$;

revoke all on function app.style_samples_for_turn(uuid) from public;
grant execute on function app.style_samples_for_turn(uuid) to authenticated;
