-- Step 14 (part 2 of 2): tamper-evident audit log, encrypted extracted text,
-- and a retention sweep on the job queue.

-- ============================================================
-- 1. AUDIT LOG — append-only, hash-chained
-- ============================================================
-- Every row stores the hash of the row before it, and its own hash covers
-- that value plus all of its own fields. Changing or deleting any past row
-- therefore breaks every hash after it, which
-- agent-service/scripts/verify_audit_chain.py detects.
--
-- Rows can't be changed through normal SQL at all (triggers below refuse
-- UPDATE, DELETE and TRUNCATE for every role). A database superuser could
-- still switch those triggers off. The chain is what catches that, and
-- publishing the latest hash somewhere outside the database (production:
-- a log service or object storage with retention lock) closes the last gap:
-- rewriting the whole chain.
create sequence audit_events_id_seq;

create table audit_events (
  -- assigned by the chain trigger while it holds the chain lock, so ids
  -- follow chain order (see append_audit_chain)
  id bigint primary key,
  at timestamptz not null,
  -- deliberately no foreign key: the log must outlive deleted accounts
  actor_id uuid,
  action text not null,
  target_type text not null,
  target_id text,
  details jsonb not null default '{}',
  prev_hash text not null,
  hash text not null
);

-- The exact text that is hashed. Each field is length-prefixed ("5:hello"),
-- so no choice of values can make two different rows hash alike; null is
-- "-". The verify script rebuilds the same string in Python.
create or replace function public.audit_field(value text)
returns text language sql immutable as $$
  select coalesce(length(value)::text || ':' || value, '-');
$$;

create or replace function public.audit_canonical(e audit_events)
returns text language sql immutable as $$
  select audit_field(e.id::text)
      || audit_field(to_char(e.at at time zone 'UTC', 'YYYY-MM-DD"T"HH24:MI:SS.US"Z"'))
      || audit_field(e.actor_id::text)
      || audit_field(e.action)
      || audit_field(e.target_type)
      || audit_field(e.target_id)
      || audit_field(e.details::text)
      || audit_field(e.prev_hash);
$$;

create or replace function public.append_audit_chain()
returns trigger
language plpgsql security definer set search_path = public as $$
declare
  v_prev text;
begin
  -- One writer at a time, until this transaction ends: each new row sees
  -- the previous row committed, and ids are handed out in chain order.
  perform pg_advisory_xact_lock(hashtext('audit_events_chain'));

  new.id := nextval('audit_events_id_seq');
  new.at := now();  -- callers can't backdate an event
  select hash into v_prev from audit_events order by id desc limit 1;
  new.prev_hash := coalesce(v_prev, repeat('0', 64));
  new.hash := encode(sha256(convert_to(audit_canonical(new), 'UTF8')), 'hex');
  return new;
end;
$$;

create trigger trg_audit_events_chain
before insert on audit_events
for each row execute function public.append_audit_chain();

create or replace function public.refuse_audit_change()
returns trigger language plpgsql as $$
begin
  raise exception 'audit_events is append-only' using errcode = '42501';
end;
$$;

create trigger trg_audit_events_no_update_delete
before update or delete on audit_events
for each row execute function public.refuse_audit_change();

create trigger trg_audit_events_no_truncate
before truncate on audit_events
for each statement execute function public.refuse_audit_change();

-- Admins read the log; nobody writes it directly.
alter table audit_events enable row level security;
create policy audit_events_select_admin on audit_events for select using (is_admin());
revoke insert, update, delete, truncate on audit_events from anon, authenticated;

-- The one way in. Used by the triggers below, by requeue_ingestion_job, and
-- by the worker (retention). The actor is whoever's session this is: a
-- client can't name someone else as the actor.
create or replace function public.audit_append(
  p_action text, p_target_type text, p_target_id text, p_details jsonb default '{}'
)
returns void
language sql security definer set search_path = public as $$
  insert into audit_events (actor_id, action, target_type, target_id, details)
  values (auth.uid(), p_action, p_target_type, p_target_id, coalesce(p_details, '{}'));
$$;
revoke all on function public.audit_append(text, text, text, jsonb) from public, anon, authenticated;

-- Admins opening a submission's redacted text is logged from the web app.
create or replace function public.record_submission_view(p_submission_id uuid)
returns void
language plpgsql security definer set search_path = public as $$
begin
  if not public.is_admin() then
    raise exception 'Only admin views are audited here' using errcode = '42501';
  end if;
  perform public.audit_append('submission.viewed', 'raw_submission', p_submission_id::text);
end;
$$;
revoke all on function public.record_submission_view(uuid) from public, anon;
grant execute on function public.record_submission_view(uuid) to authenticated;

-- ------------------------------------------------------------
-- What gets logged automatically
-- ------------------------------------------------------------
create or replace function public.audit_redaction_review()
returns trigger
language plpgsql security definer set search_path = public as $$
begin
  if old.redaction_status = 'needs_manual_review' and new.redaction_status = 'cleared' then
    perform audit_append('redaction.approved', 'raw_submission', new.id::text);
  elsif old.redaction_status = 'needs_manual_review' and new.redaction_status = 'failed' then
    perform audit_append('redaction.rejected', 'raw_submission', new.id::text,
                         jsonb_build_object('reason', new.redaction_error));
  end if;
  return new;
end;
$$;

create trigger trg_raw_submissions_audit_review
after update of redaction_status on public.raw_submissions
for each row execute function public.audit_redaction_review();

create or replace function public.audit_post_moderation()
returns trigger
language plpgsql security definer set search_path = public as $$
begin
  if new.status is distinct from old.status
     and new.status in ('approved', 'rejected', 'changes_requested') then
    perform audit_append('post.' || new.status, 'post', new.id::text,
                         jsonb_build_object('from', old.status));
  end if;
  return new;
end;
$$;

create trigger trg_posts_audit_moderation
after update of status on public.posts
for each row execute function public.audit_post_moderation();

create or replace function public.audit_org_verification()
returns trigger
language plpgsql security definer set search_path = public as $$
begin
  if new.verified is distinct from old.verified then
    perform audit_append(
      case when new.verified then 'organization.verified' else 'organization.unverified' end,
      'organization', new.id::text);
  end if;
  return new;
end;
$$;

create trigger trg_organizations_audit_verification
after update of verified on public.organizations
for each row execute function public.audit_org_verification();

-- Requeue (Step 10) now also leaves an audit event.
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

  if v_job.stage in ('extract', 'redact') then
    update raw_submissions
    set redaction_status = 'processing', redaction_error = null
    where id = v_job.submission_id;
  end if;
  perform audit_append('job.requeued', 'ingestion_job', v_job.id::text,
                       jsonb_build_object('stage', v_job.stage, 'submission_id', v_job.submission_id));
  return true;
end;
$$;

-- ============================================================
-- 2. ENCRYPTED EXTRACTED TEXT
-- ============================================================
-- The worker encrypts extracted_text before writing it (envelope
-- encryption, agent-service/app/services/envelope.py): the database only
-- ever holds "enc:v1:…". The master key lives only in the worker's
-- environment, so neither the web app, a leaked backup, nor someone with
-- database access can read the original text.
-- NOT VALID: rows written before this migration aren't checked (there is no
-- key in the database to encrypt them with); every new write is.
alter table raw_submissions
  add constraint raw_submissions_extracted_text_encrypted
  check (extracted_text is null or extracted_text like 'enc:v1:%') not valid;

-- ============================================================
-- 3. RETENTION
-- ============================================================
-- When a submission's redaction was cleared, and when the retention sweep
-- removed its raw file and extracted text.
alter table raw_submissions
  add column cleared_at timestamptz,
  add column purged_at timestamptz;

update raw_submissions
set cleared_at = coalesce(reviewed_at, created_at)
where redaction_status = 'cleared' and cleared_at is null;

create or replace function public.set_cleared_at()
returns trigger language plpgsql as $$
begin
  if new.redaction_status = 'cleared'
     and (tg_op = 'INSERT' or old.redaction_status is distinct from 'cleared') then
    new.cleared_at := now();
  end if;
  return new;
end;
$$;

create trigger trg_raw_submissions_cleared_at
before insert or update of redaction_status on public.raw_submissions
for each row execute function public.set_cleared_at();

-- The sweep is a job like any other, but belongs to no submission or post.
alter table ingestion_jobs drop constraint ingestion_jobs_target_check;
alter table ingestion_jobs add constraint ingestion_jobs_target_check check (
  (stage = 'embed_post' and post_id is not null)
  or (stage = 'retention_sweep' and submission_id is null and post_id is null)
  or (stage not in ('embed_post', 'retention_sweep') and submission_id is not null)
);
-- At most one sweep waiting at a time. Each sweep queues the next one when it
-- finishes; the worker also queues one at startup if none is waiting.
create unique index ingestion_jobs_one_queued_sweep
  on ingestion_jobs (stage) where stage = 'retention_sweep' and status = 'queued';

insert into ingestion_jobs (stage) values ('retention_sweep');
