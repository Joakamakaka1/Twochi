-- The shadow screening of what a person says (spec TWO-60, ticket TWO-73; ADR 0033).
-- After each answered turn the worker sends the person's message to Bedrock Guardrails
-- (Stockholm) and keeps what came back: scores per prompt-attack and content category
-- and the kinds of personal data it found, with how sure the service is. Never the
-- text, and never a decision: it is measured, nothing is blocked.
--
-- Null means not screened (yet): a message the worker could not screen is tried again by
-- the next job of its conversation.
alter table app.messages add column screening jsonb;

alter table app.messages
  add constraint messages_screening_is_a_small_object
    check (
      screening is null
      or (jsonb_typeof(screening) = 'object' and octet_length(screening::text) <= 4000)
    ),
  -- Only what a person said is screened: the pet's answers are ours.
  add constraint messages_only_the_persons_are_screened
    check (screening is null or role = 'user');

-- PERMISSIONS: the worker's role (ADR 0025, ADR 0026) may write this one column, and
-- only once: the policy lets it reach a message of the person that has no screening yet
-- and that was not forgotten, and the new value has to be one. `authenticated` gets no
-- grant on it (ADR 0009): its INSERT and UPDATE column lists do not name it, so no token
-- writes it, the speaker's own included.
grant update (screening) on app.messages to twochi_worker;

create policy worker_screen on app.messages
  for update to twochi_worker
  using (role = 'user' and screening is null and forgotten_at is null)
  with check (role = 'user' and screening is not null and forgotten_at is null);
