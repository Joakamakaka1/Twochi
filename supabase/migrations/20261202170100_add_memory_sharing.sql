-- Sharing a memory with the couple and taking it back (spec TWO-60, ticket TWO-76; ADR
-- 0027). The Recuerdos screen lets the person who told the pet something decide who
-- reads it: only them (`speaker`) or both (`couple`). It is the first write of a person's
-- token on `memories`, and it is one column wide: what a memory says, who told it, its
-- vector and its retirement stay the worker's (TWO-72) and, for forgetting, the next
-- ticket's (TWO-124, which adds its own column to this grant).
--
-- Policies are permissive and per command, like the rest of the person's writes (ADR
-- 0009); `second_factor` (restrictive, aal2) and `speaker_read` (restrictive, per person)
-- already cover every command, so this one only says who may update: the speaker, of a
-- memory of their couple that is still active.

grant update (visibility) on app.memories to authenticated;

create policy speaker_share on app.memories
  for update to authenticated
  using (
    couple_id = (select app.current_couple_id())
    and speaker_user_id = (select auth.uid())
    -- A retired memory (replaced or forgotten) is nobody's to share.
    and superseded_by is null
    and deleted_at is null
  )
  with check (
    couple_id = (select app.current_couple_id())
    and speaker_user_id = (select auth.uid())
    and superseded_by is null
    and deleted_at is null
  );
-- `visibility` takes no value but `speaker` and `couple`: the column's check says so.
