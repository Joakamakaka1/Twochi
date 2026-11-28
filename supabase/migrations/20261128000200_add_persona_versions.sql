-- The Ficha rendered for the pet's voice (spec TWO-60, ticket TWO-64), and the one way
-- the caretaker's turn reads every trait it needs (ADR 0018).
--
-- `persona_versions` keeps each rendered Ficha once, immutable, numbered per pet; each
-- message of the pet points to the version it heard. The text holds the represented
-- person's sensitive topics, so no token reads it back: `authenticated` may read every
-- column but `rendered`. Only the caretaker writes a version, in their turn.
--
-- `persona_traits_for_turn` is security definer: the turn runs with the caretaker's
-- token (ADR 0009), and RLS (sensitive_author_only) hides the represented person's
-- sensitive topics from them, which the pet must know to avoid. It answers only the
-- caretaker of that pet, with the second factor, in their couple, and only in a session
-- the API opened: a token that reached Postgres any other way (the Data API, if `app`
-- were ever exposed) gets nothing. No route reads it: only the turn's render does.

create table app.persona_versions (
  id            uuid primary key default gen_random_uuid(),
  couple_id     uuid not null,
  pet_id        uuid not null,
  version       integer not null check (version > 0),
  rendered      text not null,
  content_hash  text not null check (content_hash ~ '^[0-9a-f]{64}$'),
  -- Counted by the real voice (TWO-65); the development voice counts nothing.
  token_count   integer check (token_count >= 0),
  created_at    timestamptz not null default now(),
  unique (pet_id, content_hash),
  unique (pet_id, version),
  foreign key (couple_id, pet_id) references app.pets (couple_id, id)
);

create index persona_versions_couple on app.persona_versions (couple_id);

alter table app.persona_versions enable row level security;

create policy couple_read on app.persona_versions
  for select to authenticated
  using (couple_id = (select app.current_couple_id()));

create policy second_factor on app.persona_versions
  as restrictive for all to authenticated
  using ((select app.has_second_factor()))
  with check ((select app.has_second_factor()));

-- The pets the subquery sees are already only the caller's couple's.
create policy caretaker_insert on app.persona_versions
  for insert to authenticated
  with check (
    couple_id = (select app.current_couple_id())
    and exists (
      select 1 from app.pets p
      where p.id = pet_id and p.caretaker_user_id = (select auth.uid())
    )
  );

-- Every column but the rendered text; nothing changes or deletes a version.
grant select (id, couple_id, pet_id, version, content_hash, token_count, created_at)
  on app.persona_versions to authenticated;
grant insert (couple_id, pet_id, version, rendered, content_hash, token_count, created_at)
  on app.persona_versions to authenticated;

-- The traits of a pet its voice needs: active and not deleted, sensitive included. It
-- returns rows only to the caretaker of the pet, in their couple, with the second
-- factor; for anyone else, nothing. Named for its only use: the turn's render.
create function app.persona_traits_for_turn(p_pet_id uuid)
returns table (
  id                 uuid,
  pet_id             uuid,
  represents_user_id uuid,
  author_user_id     uuid,
  perspective        text,
  category           text,
  content            text,
  is_active          boolean,
  created_at         timestamptz,
  deleted_at         timestamptz
)
language sql
stable
security definer
set search_path = ''
as $$
  select t.id, t.pet_id, p.represents_user_id, t.author_user_id, t.perspective,
         t.category, t.content, t.is_active, t.created_at, t.deleted_at
  from app.persona_traits t
  join app.pets p on p.id = t.pet_id and p.couple_id = t.couple_id
  where t.pet_id = p_pet_id
    and t.is_active
    and t.deleted_at is null
    and p.caretaker_user_id = (select auth.uid())
    and p.couple_id = (select app.current_couple_id())
    and (select app.has_second_factor())
    -- The login, not the role: the API's transactions `set local role authenticated`.
    and session_user = 'twochi_api'
  order by t.created_at, t.id
$$;

revoke all on function app.persona_traits_for_turn(uuid) from public;
grant execute on function app.persona_traits_for_turn(uuid) to authenticated;
