-- The worker deletes a retired memory only from the twenty-ninth day (spec TWO-60,
-- ticket TWO-134; ADR 0030). The code purges thirty days after `deleted_at`
-- (`FORGET_GRACE`); the role holds the same rule with a day of margin, for a clock of
-- the database and one of the job that do not agree. Without it, a wrong cutoff in the
-- code would delete for good, and with no way back, what was retired a moment ago.
--
-- `worker_read` is left as it is: the extraction reads retired memories (the hash of
-- what a person forgot, and the row that retiring a memory writes must pass the read
-- policy too), so it cannot be narrowed here.

drop policy worker_purge on app.memories;

create policy worker_purge on app.memories
  for delete to twochi_worker
  using (deleted_at < now() - interval '29 days');
