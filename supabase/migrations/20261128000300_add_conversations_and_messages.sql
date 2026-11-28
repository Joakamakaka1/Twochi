-- The chat (spec TWO-60, ticket TWO-64): a person's conversations with a pet and their
-- messages, each way. Template of the table: couple_id, read by couple, restrictive aal2,
-- created_at. Private content, so each adds a per-person policy: only who talks reads
-- their conversation and its messages, the pet's answers included.
--
-- The caretaker talks to the pet (`normal`); the person it represents tries how it
-- sounds (`mirror`, TWO-70). A message of the person is claimed as pending before the
-- voice answers, under a key that is unique per person, so a retry never pays another
-- answer; the pet's answer points to it (`reply_to`) and to the Ficha it heard.

create table app.conversations (
  id               uuid primary key default gen_random_uuid(),
  couple_id        uuid not null,
  pet_id           uuid not null,
  user_id          uuid not null,
  mode             text not null check (mode in ('normal', 'mirror')),
  started_at       timestamptz not null default now(),
  last_message_at  timestamptz not null default now(),
  created_at       timestamptz not null default now(),
  foreign key (couple_id, pet_id) references app.pets (couple_id, id),
  foreign key (couple_id, user_id) references app.profiles (couple_id, user_id)
);

create index conversations_couple on app.conversations (couple_id);
create index conversations_open on app.conversations (user_id, pet_id, mode, last_message_at desc);

create table app.messages (
  id                  bigint generated always as identity primary key,
  couple_id           uuid not null,
  conversation_id     uuid not null references app.conversations,
  -- Who talks, on both their messages and the pet's answers to them.
  user_id             uuid not null,
  role                text not null check (role in ('user', 'pet')),
  content             text not null check (char_length(content) between 1 and 4000),
  -- The person's message: pending while the voice answers, then done or failed.
  status              text check (status in ('pending', 'done', 'failed')),
  -- Per person, not per couple: under RLS one cannot see the other's messages, so a
  -- shared key space could collide unseen.
  client_message_id   text check (client_message_id ~ '^[A-Za-z0-9_-]{1,64}$'),
  -- The pet's answer: the message it answers, its turn and what produced it. A fixed
  -- phrase is an answer too, with no model behind it.
  reply_to            bigint unique references app.messages,
  -- The engine's lists (twochi_domain.turn): a renamed clip is a migration, never an
  -- answer that the history can no longer read.
  emotion             text check (emotion in (
                        'happy', 'sad', 'angry', 'surprised', 'calm', 'sleepy'
                      )),
  animation           text check (animation in (
                        'idle', 'happy', 'sad', 'eat', 'sleep', 'angry', 'surprised'
                      )),
  proposed_actions    jsonb not null default '[]',
  persona_version_id  uuid references app.persona_versions,
  prompt_version      text,
  model               text,
  input_tokens        integer check (input_tokens >= 0),
  output_tokens       integer check (output_tokens >= 0),
  cache_read_tokens   integer check (cache_read_tokens >= 0),
  cache_write_tokens  integer check (cache_write_tokens >= 0),
  cost_usd            numeric(10, 6) check (cost_usd >= 0),
  latency_ms          integer check (latency_ms >= 0),
  stop_reason         text,
  trace_id            text,
  forgotten_at        timestamptz,
  created_at          timestamptz not null default now(),
  unique (user_id, client_message_id),
  check (
    (role = 'user' and status is not null and client_message_id is not null
       and reply_to is null)
    or (role = 'pet' and status is null and client_message_id is null
       and reply_to is not null and emotion is not null and animation is not null)
  ),
  foreign key (couple_id, user_id) references app.profiles (couple_id, user_id)
);

create index messages_couple on app.messages (couple_id);
create index messages_conversation on app.messages (conversation_id, id);

alter table app.conversations enable row level security;
alter table app.messages enable row level security;

create policy couple_read on app.conversations
  for select to authenticated
  using (couple_id = (select app.current_couple_id()));

create policy second_factor on app.conversations
  as restrictive for all to authenticated
  using ((select app.has_second_factor()))
  with check ((select app.has_second_factor()));

-- Per person, restrictive like aal2: it narrows the couple's policies, never widens them.
create policy speaker_only on app.conversations
  as restrictive for all to authenticated
  using (user_id = (select auth.uid()))
  with check (user_id = (select auth.uid()));

-- In one's own name, with the place one has on the pet: its caretaker talks to it, the
-- person it represents uses the mirror. The pets the subquery sees are the couple's.
create policy speaker_insert on app.conversations
  for insert to authenticated
  with check (
    couple_id = (select app.current_couple_id())
    and user_id = (select auth.uid())
    and exists (
      select 1 from app.pets p
      where p.id = pet_id
        and (
          (mode = 'normal' and p.caretaker_user_id = (select auth.uid()))
          or (mode = 'mirror' and p.represents_user_id = (select auth.uid()))
        )
    )
  );

create policy speaker_update on app.conversations
  for update to authenticated
  using (couple_id = (select app.current_couple_id()))
  with check (couple_id = (select app.current_couple_id()));

create policy couple_read on app.messages
  for select to authenticated
  using (couple_id = (select app.current_couple_id()));

create policy second_factor on app.messages
  as restrictive for all to authenticated
  using ((select app.has_second_factor()))
  with check ((select app.has_second_factor()));

create policy speaker_only on app.messages
  as restrictive for all to authenticated
  using (user_id = (select auth.uid()))
  with check (user_id = (select auth.uid()));

-- Only into a conversation of one's own; the conversations the subquery sees are
-- already only the caller's (speaker_only above).
create policy speaker_insert on app.messages
  for insert to authenticated
  with check (
    couple_id = (select app.current_couple_id())
    and user_id = (select auth.uid())
    and exists (
      select 1 from app.conversations c
      where c.id = conversation_id and c.user_id = (select auth.uid())
    )
  );

-- An answer replies only to a person's message of its own conversation, and hears only
-- a Ficha of that conversation's pet: a foreign key alone would let it point at anyone's
-- (and a reply to another's pending message would block their answer). A trigger, not
-- the policy, as a policy on messages cannot read messages. Not security definer: it
-- reads with the caller's RLS, which shows them only their own messages.
create function app.guard_message_insert()
returns trigger
language plpgsql
set search_path = ''
as $$
begin
  if new.reply_to is not null and not exists (
    select 1 from app.messages u
    where u.id = new.reply_to
      and u.conversation_id = new.conversation_id
      and u.role = 'user'
  ) then
    raise exception 'An answer replies only to a message of its own conversation.'
      using errcode = 'insufficient_privilege';
  end if;
  if new.persona_version_id is not null and not exists (
    select 1 from app.persona_versions v
    join app.conversations c on c.pet_id = v.pet_id
    where v.id = new.persona_version_id and c.id = new.conversation_id
  ) then
    raise exception 'An answer hears only a Ficha of its own conversation''s pet.'
      using errcode = 'insufficient_privilege';
  end if;
  return new;
end;
$$;

revoke all on function app.guard_message_insert() from public;

create trigger guard_insert
  before insert on app.messages
  for each row execute function app.guard_message_insert();

create policy speaker_update on app.messages
  for update to authenticated
  using (couple_id = (select app.current_couple_id()))
  with check (couple_id = (select app.current_couple_id()));

-- Column grants (ADR 0009): a conversation only moves its last activity, a message only
-- its status; nothing deletes a row.
grant select on app.conversations to authenticated;
grant insert (couple_id, pet_id, user_id, mode, started_at, last_message_at, created_at)
  on app.conversations to authenticated;
grant update (last_message_at) on app.conversations to authenticated;

grant select on app.messages to authenticated;
grant insert (
  couple_id, conversation_id, user_id, role, content, status, client_message_id,
  reply_to, emotion, animation, proposed_actions, persona_version_id, prompt_version,
  model, input_tokens, output_tokens, cache_read_tokens, cache_write_tokens, cost_usd,
  latency_ms, stop_reason, trace_id, created_at
) on app.messages to authenticated;
grant update (status) on app.messages to authenticated;
