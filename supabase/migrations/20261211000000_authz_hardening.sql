-- Step 4 — authorization hardening.
--
-- 1. Record who cleared a raw submission's redaction, and when.
-- 2. Guard INSERTs the same way UPDATEs are already guarded: RLS decides
--    which rows a user may write, not which column values, so without these
--    triggers an org could insert itself as already verified, or insert a
--    submission that is already "cleared".
-- 3. A post revision can only be recorded against a post you own.
-- 4. Changing a post's anonymity sends it back to moderation like any other
--    content edit.
-- 5. A per-user, fixed-window rate limit stored in Postgres (so it holds
--    across several web server instances) for the paid LLM routes.

-- ------------------------------------------------------------
-- 1. Redaction review audit columns
-- ------------------------------------------------------------
alter table public.raw_submissions
  add column reviewed_by uuid references public.profiles (id),
  add column reviewed_at timestamptz;

create or replace function public.prevent_redaction_self_clearance()
returns trigger
language plpgsql security definer set search_path = public as $$
begin
  if not public.is_privileged_actor() then
    new.redaction_status := old.redaction_status;
    new.redacted_text := old.redacted_text;
    new.redaction_report := old.redaction_report;
    new.redaction_error := old.redaction_error;
    new.storage_path := old.storage_path;
    new.extracted_text := old.extracted_text;
    new.reviewed_by := old.reviewed_by;
    new.reviewed_at := old.reviewed_at;
  end if;

  return new;
end;
$$;

-- ------------------------------------------------------------
-- 2. INSERT guards
-- ------------------------------------------------------------
create or replace function public.guard_organization_insert()
returns trigger
language plpgsql security definer set search_path = public as $$
begin
  if not public.is_privileged_actor() then
    new.verified := false;
    new.verified_at := null;
  end if;
  return new;
end;
$$;

create trigger trg_organizations_insert_guard
before insert on public.organizations
for each row execute function public.guard_organization_insert();

create or replace function public.guard_raw_submission_insert()
returns trigger
language plpgsql security definer set search_path = public as $$
begin
  if not public.is_privileged_actor() then
    -- A new upload always starts unredacted; only agent-service and admins
    -- move it on from here.
    new.redaction_status := 'processing';
    new.redacted_text := null;
    new.redaction_report := null;
    new.redaction_error := null;
    new.extracted_text := null;
    new.reviewed_by := null;
    new.reviewed_at := null;

    -- The file must live in the uploader's own storage folder, which is the
    -- only folder the storage policies let them write to.
    if split_part(new.storage_path, '/', 1) <> auth.uid()::text then
      raise exception 'storage_path must be inside your own folder'
        using errcode = '42501';
    end if;
  end if;
  return new;
end;
$$;

create trigger trg_raw_submissions_insert_guard
before insert on public.raw_submissions
for each row execute function public.guard_raw_submission_insert();

-- Only verified organizations may upload raw material (previously any
-- signed-in user could insert a row for themselves).
drop policy raw_submissions_insert_own on public.raw_submissions;
create policy raw_submissions_insert_own on public.raw_submissions
  for insert with check (org_id = auth.uid() and public.is_verified_org(auth.uid()));

-- ------------------------------------------------------------
-- 3. Post revisions belong to the post's owner
-- ------------------------------------------------------------
drop policy revisions_insert on public.post_revisions;
create policy revisions_insert on public.post_revisions for insert with check (
  editor_id = auth.uid()
  and exists (
    select 1 from public.posts p
    where p.id = post_id and (p.org_id = auth.uid() or public.is_admin())
  )
);

-- ------------------------------------------------------------
-- 4. Anonymity changes return an approved post to moderation
-- ------------------------------------------------------------
create or replace function public.reset_status_on_org_edit() returns trigger as $$
begin
  new.updated_at := now();

  if public.is_privileged_actor() then
    return new;
  end if;

  if old.status = 'approved' and new.status = 'approved' and (
       new.title                is distinct from old.title
    or new.problem              is distinct from old.problem
    or new.context              is distinct from old.context
    or new.approach             is distinct from old.approach
    or new.evidence_outcome     is distinct from old.evidence_outcome
    or new.what_worked          is distinct from old.what_worked
    or new.what_failed          is distinct from old.what_failed
    or new.why_worked_or_failed is distinct from old.why_worked_or_failed
    or new.conditions           is distinct from old.conditions
    or new.cautions             is distinct from old.cautions
    or new.would_do_differently is distinct from old.would_do_differently
    or new.key_takeaway         is distinct from old.key_takeaway
    or new.sector               is distinct from old.sector
    or new.target_group         is distinct from old.target_group
    or new.geography            is distinct from old.geography
    or new.tags                 is distinct from old.tags
    or new.image_url            is distinct from old.image_url
    or new.visibility           is distinct from old.visibility
    or new.is_anonymous         is distinct from old.is_anonymous
  ) then
    new.status := 'pending';
    new.approved_by := null;
    new.approved_at := null;
  end if;

  return new;
end;
$$ language plpgsql security definer set search_path = public;

-- ------------------------------------------------------------
-- 5. Rate limiting for the LLM routes
-- ------------------------------------------------------------
create table public.api_rate_limits (
  user_id uuid not null references auth.users (id) on delete cascade,
  bucket text not null,
  window_start timestamptz not null,
  request_count integer not null,
  primary key (user_id, bucket, window_start)
);

-- No policies: clients can't read or write the counters directly, only
-- through check_rate_limit below.
alter table public.api_rate_limits enable row level security;

-- Count one request for the caller in the current fixed window and say
-- whether it is allowed. The INSERT ... ON CONFLICT DO UPDATE is a single
-- atomic statement, so two concurrent requests can't both read "19" and both
-- write "20" — Postgres row-locks the counter while it increments it.
create or replace function public.check_rate_limit(
  p_bucket text,
  p_limit integer,
  p_window_seconds integer
)
returns table (allowed boolean, retry_after_seconds integer)
language plpgsql security definer set search_path = public as $$
declare
  v_user uuid := auth.uid();
  v_window timestamptz;
  v_count integer;
begin
  if v_user is null then
    raise exception 'authentication required' using errcode = '42501';
  end if;
  if p_limit < 1 or p_window_seconds < 1 then
    raise exception 'invalid rate limit' using errcode = '22023';
  end if;

  v_window := to_timestamp(floor(extract(epoch from now()) / p_window_seconds) * p_window_seconds);

  insert into api_rate_limits as l (user_id, bucket, window_start, request_count)
  values (v_user, p_bucket, v_window, 1)
  on conflict (user_id, bucket, window_start)
  do update set request_count = l.request_count + 1
  returning l.request_count into v_count;

  -- Keep the table small: drop this user's finished windows.
  delete from api_rate_limits
  where user_id = v_user and bucket = p_bucket and window_start < v_window;

  allowed := v_count <= p_limit;
  retry_after_seconds := case
    when allowed then 0
    else greatest(1, ceil(extract(epoch from (v_window + make_interval(secs => p_window_seconds) - now())))::integer)
  end;
  return next;
end;
$$;

revoke all on function public.check_rate_limit(text, integer, integer) from public, anon;
grant execute on function public.check_rate_limit(text, integer, integer) to authenticated;
