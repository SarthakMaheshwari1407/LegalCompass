-- Step 8 — real pipeline stages.
--
-- 1. redaction_chunks: a per-chunk checkpoint, so a retried redaction only
--    re-sends the chunks that have no stored result.
-- 2. embed_post jobs belong to a POST, not a submission: posts written by
--    hand in the editor are approved and embedded too, and they have no
--    upload behind them.
-- 3. Approving a post enqueues its embed_post job (trigger, same transaction).
-- 4. An admin clearing a submission that was waiting for manual review
--    enqueues its structure job (trigger, same transaction).

-- ------------------------------------------------------------
-- 1. Redaction checkpoints
-- ------------------------------------------------------------
-- One row per redacted chunk. chunk_hash is a SHA-256 of the chunk's text,
-- so a stored result is only reused for exactly the same input (if the chunk
-- size setting changes, every chunk is redone). `result` holds the model's
-- RedactionChunkResult: redacted text and counts, never the original text.
-- Written by the worker as each chunk finishes, deliberately outside the
-- job's fenced transaction: it is a cache of a deterministic-enough result,
-- so a second writer (a worker that lost its lease) storing an equally valid
-- redaction of the same chunk is harmless.
create table redaction_chunks (
  submission_id uuid not null references raw_submissions(id) on delete cascade,
  chunk_index int not null check (chunk_index >= 1),
  chunk_hash text not null,
  result jsonb not null,
  created_at timestamptz not null default now(),
  primary key (submission_id, chunk_index)
);

-- Service role only: no policies, and no table privileges for client roles.
alter table redaction_chunks enable row level security;
revoke all on redaction_chunks from anon, authenticated;

-- ------------------------------------------------------------
-- 2. embed_post jobs are keyed by post
-- ------------------------------------------------------------
-- Stub-pipeline leftovers from Step 7 (embed jobs without a post) can't be
-- processed by the real handler.
delete from ingestion_jobs where stage = 'embed_post' and post_id is null;

alter table ingestion_jobs alter column submission_id drop not null;
alter table ingestion_jobs add constraint ingestion_jobs_target_check check (
  (stage = 'embed_post' and post_id is not null)
  or (stage <> 'embed_post' and submission_id is not null)
);
-- One embed job per post; re-approving a post re-queues the same row.
create unique index ingestion_jobs_embed_post_key
  on ingestion_jobs (post_id) where stage = 'embed_post';

-- ------------------------------------------------------------
-- 3. Approval enqueues embedding
-- ------------------------------------------------------------
-- Fires on the transition INTO approved (first approval, or re-approval
-- after an edit sent the post back to pending). The conflict branch resets
-- an existing job. If a worker is embedding the old text at that moment,
-- attempts drops to 0, so that worker's fenced completion matches nothing
-- and the stale vector is discarded; the job then runs again on the new text.
create or replace function public.enqueue_embed_on_approval()
returns trigger
language plpgsql security definer set search_path = public as $$
begin
  if new.status = 'approved' and old.status is distinct from 'approved' then
    insert into public.ingestion_jobs (post_id, stage)
    values (new.id, 'embed_post')
    on conflict (post_id) where stage = 'embed_post'
    do update set
      status = 'queued', attempts = 0, run_after = now(),
      locked_by = null, lease_until = null, last_error = null;
  end if;
  return new;
end;
$$;

create trigger trg_posts_enqueue_embed
after update of status on public.posts
for each row execute function public.enqueue_embed_on_approval();

-- ------------------------------------------------------------
-- 4. Clearing a reviewed submission enqueues structuring
-- ------------------------------------------------------------
-- The redact stage parks a risky document in waiting_review and stops. Only
-- privileged actors can move redaction_status (see the redaction guard), so
-- this fires only when an admin (or the service role) clears it.
create or replace function public.enqueue_structure_after_review()
returns trigger
language plpgsql security definer set search_path = public as $$
begin
  if old.redaction_status = 'needs_manual_review' and new.redaction_status = 'cleared' then
    update public.ingestion_jobs
    set status = 'succeeded'
    where submission_id = new.id and stage = 'redact' and status = 'waiting_review';

    insert into public.ingestion_jobs (submission_id, stage)
    values (new.id, 'structure')
    on conflict (submission_id, stage) do nothing;
  end if;
  return new;
end;
$$;

create trigger trg_raw_submissions_enqueue_structure
after update of redaction_status on public.raw_submissions
for each row execute function public.enqueue_structure_after_review();
