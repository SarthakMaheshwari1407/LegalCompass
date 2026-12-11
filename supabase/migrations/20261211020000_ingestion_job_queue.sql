-- Step 6 — job queue for the async ingestion pipeline (database part only).
--
-- An upload goes through stages: extract text → redact → structure into a
-- draft post → embed the post. Each stage is one row in ingestion_jobs.
-- Workers (Step 7) claim queued rows with SELECT ... FOR UPDATE SKIP LOCKED,
-- hold a time-limited lease while they work, and finish a job only if they
-- still own it (locked_by + attempts match — the "fencing" check).
--
-- Why Postgres and not Redis/SQS: the jobs describe rows that already live
-- here, so a job can be created in the SAME transaction as its data (see the
-- trigger below). Nothing can commit the upload and then lose the job.

create type job_status as enum ('queued', 'running', 'succeeded', 'waiting_review', 'dead');
create type job_stage as enum ('extract', 'redact', 'structure', 'embed_post');

create table ingestion_jobs (
  id bigint generated always as identity primary key,
  submission_id uuid not null references raw_submissions(id) on delete cascade,
  -- set once the structure stage has created a draft post
  post_id uuid references posts(id) on delete cascade,
  stage job_stage not null,
  status job_status not null default 'queued',

  attempts int not null default 0 check (attempts >= 0),
  max_attempts int not null default 5 check (max_attempts > 0),
  -- not before this time (retries back off by pushing it into the future)
  run_after timestamptz not null default now(),

  -- the lease: which worker holds the job, and until when. A worker that
  -- crashes simply stops renewing; once lease_until passes the job can be
  -- reclaimed. Both are null unless status = 'running'.
  locked_by text,
  lease_until timestamptz,

  -- short, sanitised message from the last failure (never document text)
  last_error text,
  created_at timestamptz not null default now(),
  updated_at timestamptz not null default now(),

  -- one job per stage per submission: re-running a stage updates its row
  unique (submission_id, stage)
);

-- The claim query only ever looks at queued jobs that are due, and the
-- reaper only at running jobs whose lease ran out. Partial indexes keep both
-- small: finished jobs (the vast majority, eventually) are not in them.
create index ingestion_jobs_due_idx on ingestion_jobs (run_after) where status = 'queued';
create index ingestion_jobs_lease_idx on ingestion_jobs (lease_until) where status = 'running';

create or replace function public.touch_ingestion_job()
returns trigger
language plpgsql as $$
begin
  new.updated_at := now();
  return new;
end;
$$;

create trigger trg_ingestion_jobs_touch
before update on public.ingestion_jobs
for each row execute function public.touch_ingestion_job();

-- ------------------------------------------------------------
-- Idempotent uploads
-- ------------------------------------------------------------
-- The browser generates one UUID per upload attempt and sends it with every
-- retry. A retried request (double click, flaky network) then hits this
-- unique constraint instead of creating a second submission and a second
-- set of jobs. Null for uploads made before this column existed; Postgres
-- treats nulls as distinct, so those rows never collide.
alter table raw_submissions add column client_request_id uuid;
alter table raw_submissions
  add constraint raw_submissions_org_client_request_key unique (org_id, client_request_id);

-- ------------------------------------------------------------
-- Every new submission gets its first job, in the same transaction
-- ------------------------------------------------------------
-- The alternative — the API inserts the submission, then separately enqueues
-- a job — is a "dual write": if the process dies between the two, there is a
-- submission nobody will ever process. An AFTER INSERT trigger runs inside
-- the inserting transaction, so both rows commit together or neither does.
-- SECURITY DEFINER because the uploading org has no write access to
-- ingestion_jobs (only the service role does).
create or replace function public.enqueue_extract_job()
returns trigger
language plpgsql security definer set search_path = public as $$
begin
  insert into public.ingestion_jobs (submission_id, stage)
  values (new.id, 'extract')
  on conflict (submission_id, stage) do nothing;
  return new;
end;
$$;

create trigger trg_raw_submissions_enqueue
after insert on public.raw_submissions
for each row execute function public.enqueue_extract_job();

-- ------------------------------------------------------------
-- RLS: orgs read their own jobs, admins read all, only the service role writes
-- ------------------------------------------------------------
alter table ingestion_jobs enable row level security;

create policy ingestion_jobs_select_own on ingestion_jobs for select using (
  exists (
    select 1 from raw_submissions rs
    where rs.id = submission_id and rs.org_id = auth.uid()
  )
);
create policy ingestion_jobs_select_admin on ingestion_jobs for select using (is_admin());

-- No insert/update/delete policies, so RLS already refuses client writes.
-- Removing the table privileges as well means a future permissive policy
-- added by mistake still can't open writes up. The service role bypasses RLS
-- and keeps its own grants.
revoke insert, update, delete, truncate on ingestion_jobs from anon, authenticated;

-- ------------------------------------------------------------
-- Progress per submission, for the org's "where is my upload?" view
-- ------------------------------------------------------------
-- The current stage is the most recently created job: stages are enqueued
-- one after another as each finishes. security_invoker keeps the RLS of
-- ingestion_jobs and raw_submissions applied to whoever queries the view.
create view submission_progress
  with (security_invoker = true) as
select distinct on (j.submission_id)
  j.submission_id,
  rs.org_id,
  j.stage,
  j.status,
  j.attempts,
  j.max_attempts,
  j.last_error,
  j.run_after,
  j.updated_at
from ingestion_jobs j
join raw_submissions rs on rs.id = j.submission_id
order by j.submission_id, j.created_at desc, j.id desc;

revoke all on submission_progress from anon;
grant select on submission_progress to authenticated;
