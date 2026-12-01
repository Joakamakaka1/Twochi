-- The rolling summary of a conversation (spec TWO-60, ticket TWO-69): once more than
-- twelve answered messages are not in it, the worker folds the six oldest into
-- `summary` and records the last one it covers. The prompt then hears the summary and
-- the messages after that one. Both columns come together or not at all.
--
-- Only the worker writes them (migration 20261201150200); the speaker reads them with
-- the rest of their conversation, under the policies it already has.

alter table app.conversations
  -- The length is twochi_domain.chat.SUMMARY_MAX_LENGTH: a bigger one is not stored.
  add column summary text check (char_length(summary) between 1 and 2000),
  add column summary_through_message_id bigint references app.messages (id),
  add constraint summary_and_its_end_come_together
    check ((summary is null) = (summary_through_message_id is null));
