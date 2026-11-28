-- The Ficha's traits (spec TWO-60, ticket TWO-62): one-sentence facts about the person
-- a pet represents, each with its author and its perspective. «Cómo soy yo» (`self`) is
-- what that person says of themselves; «cómo te veo» (`partner`), what their partner
-- says. Template of the table: couple_id, read by couple, restrictive aal2, created_at.
--
-- Private content, so it adds a per-person policy: a sensitive topic is read only by
-- its author. Each person writes their own traits; the person a pet represents only
-- switches off (`is_active`) what their partner wrote of them. Column grants follow
-- ADR 0009; a trigger keeps each person to their own columns, since a grant cannot
-- tell the author from the person a trait is about.

create table app.persona_traits (
  id              uuid primary key default gen_random_uuid(),
  couple_id       uuid not null,
  pet_id          uuid not null,
  author_user_id  uuid not null,
  perspective     text not null check (perspective in ('self', 'partner')),
  category        text not null check (category in (
                    'likes', 'dislikes', 'quirks', 'sayings', 'routines',
                    'inside_jokes', 'reactions', 'sensitive'
                  )),
  -- One sentence: the domain's TRAIT_MAX_LENGTH, with something to read.
  content         text not null check (char_length(content) between 1 and 200
                                        and content ~ '\S'),
  is_active       boolean not null default true,
  -- The front's key for one «añadir», reused on its retries. Per author, not per pet:
  -- under RLS a person cannot see the other's sensitive topics, so a shared key space
  -- could collide unseen and tell one about the other's.
  idempotency_key text not null check (idempotency_key ~ '^[A-Za-z0-9_-]{1,64}$'),
  deleted_at      timestamptz,
  created_at      timestamptz not null default now(),
  unique (author_user_id, idempotency_key),
  -- A sensitive topic is only ever the person's own: one written by their partner
  -- would be hidden from them, and they could not switch it off.
  check (category <> 'sensitive' or perspective = 'self'),
  foreign key (couple_id, pet_id) references app.pets (couple_id, id),
  foreign key (couple_id, author_user_id) references app.profiles (couple_id, user_id)
);

create index persona_traits_couple on app.persona_traits (couple_id);
create index persona_traits_pet_created on app.persona_traits (pet_id, created_at);

alter table app.persona_traits enable row level security;

create policy couple_read on app.persona_traits
  for select to authenticated
  using (couple_id = (select app.current_couple_id()));

create policy second_factor on app.persona_traits
  as restrictive for all to authenticated
  using ((select app.has_second_factor()))
  with check ((select app.has_second_factor()));

-- Per person, restrictive like aal2: it narrows the couple's policies, never widens them.
create policy sensitive_author_only on app.persona_traits
  as restrictive for all to authenticated
  using (category <> 'sensitive' or author_user_id = (select auth.uid()))
  with check (category <> 'sensitive' or author_user_id = (select auth.uid()));

-- A deleted trait is gone for the partner, content included; its author still finds
-- it, so deleting it again changes nothing instead of answering that it is unknown.
create policy deleted_author_only on app.persona_traits
  as restrictive for select to authenticated
  using (deleted_at is null or author_user_id = (select auth.uid()));

-- In one's own name, on a pet of the couple, with the perspective one has on it: `self`
-- on the pet that represents the caller, `partner` on the one they care for. The pets
-- the subquery sees are already only the caller's couple's (couple_read on app.pets).
create policy author_insert on app.persona_traits
  for insert to authenticated
  with check (
    couple_id = (select app.current_couple_id())
    and author_user_id = (select auth.uid())
    and exists (
      select 1 from app.pets p
      where p.id = pet_id
        and (
          (perspective = 'self' and p.represents_user_id = (select auth.uid()))
          or (perspective = 'partner' and p.caretaker_user_id = (select auth.uid()))
        )
    )
  );

-- Two ways to change a trait that is not deleted: its author edits or deletes it, and
-- the person it is about switches it when their partner wrote it. Which columns each
-- may change is the trigger's job below.
create policy author_update on app.persona_traits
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

create policy subject_update on app.persona_traits
  for update to authenticated
  using (
    couple_id = (select app.current_couple_id())
    and deleted_at is null
    and perspective = 'partner'
    and exists (
      select 1 from app.pets p
      where p.id = pet_id and p.represents_user_id = (select auth.uid())
    )
  )
  with check (
    couple_id = (select app.current_couple_id())
    and perspective = 'partner'
    and exists (
      select 1 from app.pets p
      where p.id = pet_id and p.represents_user_id = (select auth.uid())
    )
  );

-- Only the author changes the content or deletes; only the person a trait is about
-- switches it, and only what their partner wrote. Not security definer: it reads the
-- pets with the caller's RLS. It holds for every role, so an update as an admin is
-- refused too: nothing but a person's token changes a trait.
create function app.guard_persona_trait_update()
returns trigger
language plpgsql
set search_path = ''
as $$
begin
  if (new.content, new.deleted_at) is distinct from (old.content, old.deleted_at)
     and old.author_user_id is distinct from (select auth.uid()) then
    raise exception 'Only the author edits or deletes a trait.'
      using errcode = 'insufficient_privilege';
  end if;
  if new.is_active is distinct from old.is_active
     and (
       old.perspective <> 'partner'
       or not exists (
         select 1 from app.pets p
         where p.id = old.pet_id and p.represents_user_id = (select auth.uid())
       )
     ) then
    raise exception
      'Only the person a trait is about switches it, and only what their partner wrote.'
      using errcode = 'insufficient_privilege';
  end if;
  return new;
end;
$$;

revoke all on function app.guard_persona_trait_update() from public;

create trigger guard_update
  before update on app.persona_traits
  for each row execute function app.guard_persona_trait_update();

-- Column grants (ADR 0009): who wrote a trait, about which pet, from which perspective
-- and in which category never change, and nothing deletes a row: a deleted trait keeps
-- its row with `deleted_at`.
grant select on app.persona_traits to authenticated;
grant insert (
  couple_id, pet_id, author_user_id, perspective, category, content, idempotency_key,
  created_at
) on app.persona_traits to authenticated;
grant update (content, is_active, deleted_at) on app.persona_traits to authenticated;
