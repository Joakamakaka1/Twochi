-- «Eso no lo diría» and «me encanta» (spec TWO-60, ticket TWO-68): a person's verdict
-- on a pet's answer, with an optional note. Template of the table: couple_id, read by
-- couple, restrictive aal2, created_at.
--
-- Private content: only who marked an answer reads their mark, and they mark only the
-- answers of their own conversations. One per message and person: marking again
-- replaces the verdict and the note. `source` says where the answer was heard, the
-- caretaker's chat or the person's own mirror (TWO-70), and always follows the
-- conversation's mode. Column grants follow ADR 0009: a mark is inserted, and only its
-- verdict and note change; nothing deletes a row.

create table app.feedback (
  id          uuid primary key default gen_random_uuid(),
  couple_id   uuid not null,
  message_id  bigint not null references app.messages,
  user_id     uuid not null,
  verdict     text not null check (verdict in ('not_me', 'love_it')),
  source      text not null check (source in ('chat', 'mirror')),
  -- The domain's FEEDBACK_NOTE_MAX_LENGTH, with something to read.
  note        text check (char_length(note) between 1 and 500
                          and note ~ '[^[:space:]]'),
  created_at  timestamptz not null default now(),
  updated_at  timestamptz not null default now(),
  unique (message_id, user_id),
  foreign key (couple_id, user_id) references app.profiles (couple_id, user_id)
);

create index feedback_couple on app.feedback (couple_id);

alter table app.feedback enable row level security;

create policy couple_read on app.feedback
  for select to authenticated
  using (couple_id = (select app.current_couple_id()));

create policy second_factor on app.feedback
  as restrictive for all to authenticated
  using ((select app.has_second_factor()))
  with check ((select app.has_second_factor()));

-- Per person, restrictive like aal2: only who marked reads or writes a mark.
create policy giver_only on app.feedback
  as restrictive for all to authenticated
  using (user_id = (select auth.uid()))
  with check (user_id = (select auth.uid()));

-- In one's own name, on a pet's answer of one's own conversation, with the source that
-- conversation's mode gives. The messages and conversations the subquery sees are
-- already only the caller's (speaker_only on both). A foreign key alone would let a
-- mark point at anyone's message, and it never checks the couple.
create policy giver_insert on app.feedback
  for insert to authenticated
  with check (
    couple_id = (select app.current_couple_id())
    and user_id = (select auth.uid())
    and exists (
      select 1
      from app.messages m
      join app.conversations c on c.id = m.conversation_id
      where m.id = feedback.message_id
        and m.couple_id = feedback.couple_id
        and m.user_id = (select auth.uid())
        and m.role = 'pet'
        and feedback.source = case c.mode when 'normal' then 'chat' else 'mirror' end
    )
  );

create policy giver_update on app.feedback
  for update to authenticated
  using (couple_id = (select app.current_couple_id()))
  with check (couple_id = (select app.current_couple_id()));

grant select on app.feedback to authenticated;
grant insert (
  couple_id, message_id, user_id, verdict, source, note, created_at, updated_at
) on app.feedback to authenticated;
grant update (verdict, note, updated_at) on app.feedback to authenticated;
