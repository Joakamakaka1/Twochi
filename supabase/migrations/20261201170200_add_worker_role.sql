-- The worker's login role (spec TWO-60, ticket TWO-69; Datos y vectores, «Acceso»). The
-- worker runs the slow work a turn leaves behind, for every couple, with nobody's token:
-- it opens its transaction as `SystemActor(job)` and keeps this role, with policies of
-- its own on only the tables its jobs use.
--
-- Today that is the rolling summary: it reads conversations and the messages that were
-- not forgotten, and writes the summary of a conversation. Each ticket that gives the
-- worker another job adds what that job needs, with its migration and its test.
--
-- NOINHERIT and no membership, as the API's role: it holds nothing of `authenticated`,
-- which it cannot become. No BYPASSRLS. The password is never in git: the local seed
-- sets a dev one; production gets it from Bitwarden once a person creates it.
create role twochi_worker login noinherit nobypassrls;

grant usage on schema app to twochi_worker;

-- Every couple's conversations, to find the one a job names; a message, for what it
-- says. A message the speaker asked to forget is invisible to the role: the summary
-- never reads it, whatever a query forgets to filter (spec TWO-60, «Olvidar»).
grant select on app.conversations to twochi_worker;
grant select on app.messages to twochi_worker;

create policy worker_read on app.conversations
  for select to twochi_worker
  using (true);

create policy worker_read on app.messages
  for select to twochi_worker
  using (forgotten_at is null);

-- Only the summary and how far it reaches: nothing else of a conversation, and no
-- message at all.
grant update (summary, summary_through_message_id)
  on app.conversations to twochi_worker;

create policy worker_summarize on app.conversations
  for update to twochi_worker
  using (true)
  with check (true);
