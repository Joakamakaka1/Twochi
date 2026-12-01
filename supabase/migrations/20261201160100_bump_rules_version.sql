-- Moves the game's rules version on to 2026-12-01: only the version of the rules of
-- TWO-113 (ADR 0024: energy, sleep rates, healing and tastes), nothing else changes.
-- It is the engine's RULES_VERSION (twochi_domain.care), which test_signups.py keeps in
-- step; births record it. `create or replace` keeps the function's owner, grants and
-- search_path, so there is no grant or revoke here. Undone by another migration that
-- returns the previous version.
create or replace function app.rules_version()
returns text
language sql
immutable
set search_path = ''
as $$
  select '2026-12-01'::text
$$;
