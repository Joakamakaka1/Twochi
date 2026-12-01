-- What the engine dropped from a turn's proposals (spec TWO-60, ticket TWO-67, ADR 0016).
-- `proposed_actions` keeps the buttons the caretaker was offered; this keeps, in the order
-- the pet asked, each proposal that was no button and why (`refused` with the engine's
-- rejection, `no_effect`, `bad_item`, `duplicate` or `over_limit`), so a turn can be
-- reproduced and the evals can tell a pet that asks for what it cannot have.
--
-- Written with the pet's answer, like the rest of it; no token reads it back through the
-- API, and nothing updates it.

alter table app.messages
  add column dropped_actions jsonb not null default '[]'
    check (jsonb_typeof(dropped_actions) = 'array');

grant insert (dropped_actions) on app.messages to authenticated;
