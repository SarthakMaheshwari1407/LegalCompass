-- Step 14 (part 1 of 2): a job stage for the recurring retention sweep.
--
-- Kept in its own migration on purpose: Postgres won't let a transaction use
-- an enum value it has just added, and the next migration uses this one.
alter type job_stage add value if not exists 'retention_sweep';
