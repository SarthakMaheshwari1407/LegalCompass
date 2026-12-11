-- Step 10 — admin ingestion queue: requeue dead jobs, reject reviews, stats.

-- ------------------------------------------------------------
-- 1. Who requeued a job, and when
-- ------------------------------------------------------------
-- The last manual requeue is kept on the job itself: enough to answer "why
-- is this running again?" without a separate audit table.
alter table ingestion_jobs
  add column requeued_by uuid references profiles(id),
  add column requeued_at timestamptz;

-- ------------------------------------------------------------
-- 2. Requeue a dead job (admins only)
-- ------------------------------------------------------------
-- Clients can't write ingestion_jobs at all (Step 6), so the one write an
-- admin needs goes through this function, which checks is_admin() itself.
-- SECURITY DEFINER runs it with the owner's rights; `set search_path` stops a
-- caller from swapping in their own tables or functions.
--
-- Returns false when there is nothing to requeue: the job isn't dead (it
-- may have been requeued already), or a person rejected the submission
-- (re-running it would just re-run the redaction the reviewer turned down).
create or replace function public.requeue_ingestion_job(p_job_id bigint)
returns boolean
language plpgsql security definer set search_path = public as $$
declare
  v_job ingestion_jobs;
begin
  if not public.is_admin() then
    raise exception 'Only admins can requeue ingestion jobs' using errcode = '42501';
  end if;

  update ingestion_jobs j
  set status = 'queued', attempts = 0, run_after = now(),
      locked_by = null, lease_until = null, last_error = null,
      requeued_by = auth.uid(), requeued_at = now()
  where j.id = p_job_id
    and j.status = 'dead'
    and not exists (
      select 1 from raw_submissions rs
      where rs.id = j.submission_id
        and rs.redaction_status = 'failed'
        and rs.reviewed_by is not null
    )
  returning * into v_job;

  if not found then
    return false;
  end if;

  -- A dead extract/redact job marked the upload failed; it is in progress again.
  if v_job.stage in ('extract', 'redact') then
    update raw_submissions
    set redaction_status = 'processing', redaction_error = null
    where id = v_job.submission_id;
  end if;
  return true;
end;
$$;

revoke all on function public.requeue_ingestion_job(bigint) from public, anon;
grant execute on function public.requeue_ingestion_job(bigint) to authenticated;

-- ------------------------------------------------------------
-- 3. Rejecting a reviewed submission closes its waiting job
-- ------------------------------------------------------------
-- The counterpart of enqueue_structure_after_review (Step 8): an admin
-- moving needs_manual_review -> failed ends the pipeline for that upload,
-- and the redact job that was waiting records why.
create or replace function public.close_review_on_rejection()
returns trigger
language plpgsql security definer set search_path = public as $$
begin
  if old.redaction_status = 'needs_manual_review' and new.redaction_status = 'failed' then
    update public.ingestion_jobs
    set status = 'dead',
        last_error = left('Rejected in review: ' || coalesce(new.redaction_error, 'no reason given'), 500)
    where submission_id = new.id and stage = 'redact' and status = 'waiting_review';
  end if;
  return new;
end;
$$;

create trigger trg_raw_submissions_close_review
after update of redaction_status on public.raw_submissions
for each row execute function public.close_review_on_rejection();

-- ------------------------------------------------------------
-- 4. Queue health at a glance
-- ------------------------------------------------------------
-- oldest_due_seconds: how long the longest-waiting job has been *due*.
-- Measured from run_after, not created_at, so a job backing off before a
-- retry doesn't count as backlog. If this keeps growing, workers aren't
-- keeping up (or none are running).
-- security_invoker: admins see every job; anyone else only their own.
create view ingestion_queue_stats with (security_invoker = true) as
select
  count(*) filter (where status = 'queued') as queued,
  count(*) filter (where status = 'running') as running,
  count(*) filter (where status = 'waiting_review') as waiting_review,
  count(*) filter (where status = 'dead') as dead,
  coalesce(
    extract(epoch from now() - min(run_after) filter (where status = 'queued' and run_after <= now())),
    0
  )::int as oldest_due_seconds
from ingestion_jobs;

revoke all on ingestion_queue_stats from anon;
grant select on ingestion_queue_stats to authenticated;
