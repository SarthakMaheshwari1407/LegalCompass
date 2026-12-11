-- ============================================================
-- OUTLAWED OTR — Supabase Postgres Schema (consolidated, single file)
-- Run this once, top to bottom, in the Supabase SQL editor.
--
-- This file is the SINGLE source of truth for a fresh database. It already
-- folds in everything under supabase/migrations/, so do not run the migration
-- files on top of it — they exist only to patch a database created before
-- those fixes landed. `schema_additions.sql` is likewise superseded: its
-- raw_submissions / rag_chat_logs / storage content is already below.
-- ============================================================

create extension if not exists pgcrypto;
create extension if not exists vector;

-- ============================================================
-- ENUMS
-- ============================================================
create type user_role as enum ('individual', 'org', 'reviewer', 'admin');
create type verification_status as enum ('pending', 'verified', 'rejected');
create type verification_type as enum ('organization', 'peer_reviewer');
create type post_status as enum ('draft', 'pending', 'approved', 'rejected', 'changes_requested');
create type post_visibility as enum ('public', 'registered', 'verified_org', 'restricted');
create type feedback_value as enum ('useful', 'somewhat_useful', 'not_useful');
create type target_kind as enum ('post', 'comment');
create type report_status as enum ('open', 'resolved', 'dismissed');
create type submission_source as enum ('session_notes', 'transcript', 'slide_deck', 'other');
create type redaction_status as enum ('processing', 'needs_manual_review', 'cleared', 'failed');

-- ============================================================
-- PROFILES — extends auth.users, one row per account regardless of role
-- ============================================================
create table profiles (
  id uuid primary key references auth.users(id) on delete cascade,
  role user_role not null default 'individual',
  display_name text not null,
  avatar_url text,
  bio text,
  reviewer_status verification_status,      -- only meaningful when role = 'reviewer'
  created_at timestamptz not null default now()
);

-- Auto-create a profile row the moment someone signs up via Supabase Auth.
-- Without this, every foreign key in every other table breaks on first signup.
create or replace function public.handle_new_user() returns trigger as $$
begin
  insert into public.profiles (id, display_name, role)
  values (new.id, coalesce(new.raw_user_meta_data->>'display_name', new.email), 'individual');
  return new;
end;
$$ language plpgsql security definer set search_path = public;

create trigger on_auth_user_created
after insert on auth.users
for each row execute function public.handle_new_user();

-- ============================================================
-- HELPER FUNCTIONS (security definer — avoids RLS self-recursion on profiles)
-- Defined early: the triggers and policies further down both depend on them.
-- ============================================================
create or replace function is_admin() returns boolean
language sql stable security definer set search_path = public as $$
  select exists (select 1 from profiles where id = auth.uid() and role = 'admin');
$$;

create or replace function is_verified_org(check_id uuid) returns boolean
language sql stable security definer set search_path = public as $$
  select exists (select 1 from organizations where id = check_id and verified = true);
$$;

create or replace function is_verified_reviewer() returns boolean
language sql stable security definer set search_path = public as $$
  select exists (
    select 1 from profiles
    where id = auth.uid() and role = 'reviewer' and reviewer_status = 'verified'
  );
$$;

-- Trusted callers that moderation guards must never fight: platform admins and
-- the service role (agent-service, seed scripts, backfills).
create or replace function is_privileged_actor() returns boolean
language sql stable security definer set search_path = public as $$
  select coalesce(auth.role(), '') = 'service_role' or public.is_admin();
$$;

-- ============================================================
-- ORGANIZATIONS — public-facing org profile, 1:1 with profiles.id
-- ============================================================
create table organizations (
  id uuid primary key references profiles(id) on delete cascade,
  org_name text not null,
  description text,
  website text,
  sectors text[] not null default '{}',
  verified boolean not null default false,
  verified_at timestamptz,
  published_insight_count int not null default 0,
  useful_percentage numeric(5,2),
  -- monthly AI spend limit (Step 16); only admins and the service role change it
  ai_monthly_budget_usd numeric(10, 2) not null default 5.00 check (ai_monthly_budget_usd >= 0),
  created_at timestamptz not null default now()
);

-- ============================================================
-- VERIFICATION REQUESTS — org partnership applications + reviewer credentialing
-- ============================================================
create table verification_requests (
  id uuid primary key default gen_random_uuid(),
  profile_id uuid not null references profiles(id) on delete cascade,
  request_type verification_type not null,
  payload jsonb not null,                   -- org docs / reviewer CV+credentials, etc.
  status verification_status not null default 'pending',
  admin_notes text,
  reviewed_by uuid references profiles(id),
  reviewed_at timestamptz,
  created_at timestamptz not null default now()
);

-- ============================================================
-- POSTS — the structured OTR insight, the core content unit
-- ============================================================
create table posts (
  id uuid primary key default gen_random_uuid(),
  org_id uuid not null references organizations(id) on delete cascade,
  is_anonymous boolean not null default false,

  title text not null,
  problem text not null,
  context text not null,
  approach text not null,
  evidence_outcome text not null,
  what_worked text,
  what_failed text,
  why_worked_or_failed text,
  conditions text,
  cautions text,
  would_do_differently text,
  key_takeaway text not null,

  sector text[] not null default '{}',
  target_group text[] not null default '{}',
  geography text,
  tags text[] not null default '{}',

  tldr text,                                -- AI-generated actionable summary
  image_url text,                           -- optional organization-supplied cover image
  visibility post_visibility not null default 'registered',
  status post_status not null default 'pending',

  -- 1536 dims matches OpenAI text-embedding-3-small, which is what both
  -- supabase/seed.py and agent-service/app/services/embeddings.py use. If you
  -- switch embedding models, change this dimension in all three places.
  embedding vector(1536),

  view_count int not null default 0,
  admin_notes text,
  approved_by uuid references profiles(id),
  approved_at timestamptz,
  created_at timestamptz not null default now(),
  updated_at timestamptz not null default now()
);

-- HNSW (graph) index: maintained as rows arrive, so unlike ivfflat it doesn't
-- need rebuilding after data is loaded. See migration 20261211010000.
create index posts_embedding_idx on posts using hnsw (embedding vector_cosine_ops) with (m = 16, ef_construction = 64);
create index posts_tags_idx on posts using gin (tags);
create index posts_sector_idx on posts using gin (sector);
create index posts_target_group_idx on posts using gin (target_group);
create index posts_status_idx on posts (status);

-- Lexical search index. This is what Similar Cases falls back to when no
-- embedding provider is configured, so it is not optional infrastructure.
create index posts_fts_idx on posts using gin (
  to_tsvector('english',
    coalesce(title, '') || ' ' || coalesce(problem, '') || ' ' ||
    coalesce(context, '') || ' ' || coalesce(approach, '') || ' ' ||
    coalesce(key_takeaway, ''))
);

-- ------------------------------------------------------------
-- An organization editing its own already-approved insight sends it back to
-- the moderation queue. Deliberately narrow:
--
--   * Admin and service-role writes are exempt. Moderation itself, tldr
--     generation, and embedding backfills all touch approved rows, and none
--     of them should unpublish anything.
--   * Only substantive content columns re-open moderation. A view_count bump
--     or an admin_notes edit is not new information for a reviewer to check.
--
-- Without both guards, any UPDATE touching an approved post silently
-- unpublishes it.
-- ------------------------------------------------------------
create or replace function reset_status_on_org_edit() returns trigger as $$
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

create trigger trg_posts_edit
before update on posts
for each row execute function reset_status_on_org_edit();

-- View counts are incremented through this RPC rather than a direct UPDATE:
-- no RLS update policy grants a reader write access to someone else's post,
-- and a raw UPDATE would also have to fight the moderation trigger above.
create or replace function increment_post_view(target_post_id uuid)
returns void
language plpgsql security definer set search_path = public as $$
begin
  update posts set view_count = view_count + 1
  where id = target_post_id and status = 'approved';
end;
$$;

-- ============================================================
-- POST REVISIONS — audit trail every time a post is edited
-- ============================================================
create table post_revisions (
  id uuid primary key default gen_random_uuid(),
  post_id uuid not null references posts(id) on delete cascade,
  editor_id uuid not null references profiles(id),
  snapshot jsonb not null,
  created_at timestamptz not null default now()
);

-- ============================================================
-- COMMENTS — nested via parent_comment_id
-- ============================================================
create table comments (
  id uuid primary key default gen_random_uuid(),
  post_id uuid not null references posts(id) on delete cascade,
  parent_comment_id uuid references comments(id) on delete cascade,
  author_id uuid not null references profiles(id) on delete cascade,
  is_anonymous boolean not null default false,
  body text not null,
  is_deleted boolean not null default false,
  flagged boolean not null default false,
  created_at timestamptz not null default now()
);
create index comments_post_idx on comments (post_id);
create index comments_parent_idx on comments (parent_comment_id);

-- ============================================================
-- COMMENT VOTES
-- ============================================================
create table comment_votes (
  comment_id uuid not null references comments(id) on delete cascade,
  user_id uuid not null references profiles(id) on delete cascade,
  value smallint not null check (value in (-1, 1)),
  created_at timestamptz not null default now(),
  primary key (comment_id, user_id)
);

-- ============================================================
-- PEER REVIEWS — structured expert critique, distinct from comments
-- ============================================================
create table peer_reviews (
  id uuid primary key default gen_random_uuid(),
  post_id uuid not null references posts(id) on delete cascade,
  reviewer_id uuid not null references profiles(id) on delete cascade,
  strength text,
  concern text,
  missing_context text,
  risk text,
  recommendation text,
  created_at timestamptz not null default now()
);
create index peer_reviews_post_idx on peer_reviews (post_id);

-- ============================================================
-- POST FEEDBACK — useful / somewhat useful / not useful (not a like button)
-- ============================================================
create table post_feedback (
  post_id uuid not null references posts(id) on delete cascade,
  user_id uuid not null references profiles(id) on delete cascade,
  value feedback_value not null,
  created_at timestamptz not null default now(),
  primary key (post_id, user_id)
);

-- Aggregate counts are public; who rated what is not. Clients read this view
-- instead of selecting post_feedback rows directly.
create view post_feedback_summary as
select
  post_id,
  count(*) filter (where value = 'useful')          as useful_count,
  count(*) filter (where value = 'somewhat_useful') as somewhat_useful_count,
  count(*) filter (where value = 'not_useful')      as not_useful_count,
  count(*)                                          as total_count
from post_feedback
group by post_id;

-- ============================================================
-- POST TRANSLATIONS — generated once per source version and cached
-- ============================================================
create table post_translations (
  post_id uuid not null references posts(id) on delete cascade,
  language_code text not null check (language_code in ('kn')),
  source_updated_at timestamptz not null,
  content jsonb not null,
  model text not null,
  created_at timestamptz not null default now(),
  updated_at timestamptz not null default now(),
  primary key (post_id, language_code)
);

-- ============================================================
-- PINS — personal saved insights
-- ============================================================
create table pins (
  user_id uuid not null references profiles(id) on delete cascade,
  post_id uuid not null references posts(id) on delete cascade,
  created_at timestamptz not null default now(),
  primary key (user_id, post_id)
);

-- ============================================================
-- SEARCH LOGS — powers personalized search suggestions + trending queries
-- ============================================================
create table search_logs (
  id uuid primary key default gen_random_uuid(),
  user_id uuid references profiles(id) on delete set null,
  query text not null,
  filters jsonb,
  created_at timestamptz not null default now()
);
create index search_logs_user_idx on search_logs (user_id);

-- ============================================================
-- REPORTS — moderation reports on posts or comments
-- ============================================================
create table reports (
  id uuid primary key default gen_random_uuid(),
  target_kind target_kind not null,
  target_id uuid not null,
  reporter_id uuid not null references profiles(id) on delete cascade,
  reason text not null,
  description text,
  status report_status not null default 'open',
  resolved_by uuid references profiles(id),
  created_at timestamptz not null default now()
);

-- ============================================================
-- RAW SUBMISSIONS — ingestion pipeline for raw session notes/transcripts/slides
-- ============================================================
create table raw_submissions (
  id uuid primary key default gen_random_uuid(),
  org_id uuid not null references organizations(id) on delete cascade,
  source_type submission_source not null,
  original_filename text,

  -- service-role only. Never selected by any client-facing query or view.
  storage_path text not null,
  extracted_text text,

  -- client-facing. This is what orgs and admins actually work with.
  redacted_text text,
  redaction_report jsonb,
  redaction_status redaction_status not null default 'processing',
  redaction_error text,

  linked_post_id uuid references posts(id),
  -- who confirmed the redaction in the admin ingestion queue, and when
  reviewed_by uuid references profiles(id),
  reviewed_at timestamptz,
  -- one UUID per upload attempt, sent with every retry (idempotent uploads)
  client_request_id uuid,
  -- when the redaction was cleared, and when the retention sweep removed the
  -- raw file and extracted text (Step 14)
  cleared_at timestamptz,
  purged_at timestamptz,
  created_at timestamptz not null default now(),
  constraint raw_submissions_org_client_request_key unique (org_id, client_request_id),
  -- extracted_text is only ever stored encrypted by the worker (envelope.py)
  constraint raw_submissions_extracted_text_encrypted
    check (extracted_text is null or extracted_text like 'enc:v1:%')
);
create index raw_submissions_org_idx on raw_submissions (org_id);
create index raw_submissions_status_idx on raw_submissions (redaction_status);

-- Client-facing view: excludes storage_path and extracted_text entirely.
-- RLS is row-level, not column-level, so an org selecting its own
-- raw_submissions row would otherwise get back the unredacted text too.
-- security_invoker keeps the underlying table's RLS applied to the caller.
create view raw_submissions_review
  with (security_invoker = true) as
select
  id, org_id, source_type, original_filename,
  redacted_text, redaction_report, redaction_status, redaction_error,
  linked_post_id, created_at
from raw_submissions;

-- Private storage bucket for raw uploads.
insert into storage.buckets (id, name, public)
values ('raw-submissions', 'raw-submissions', false)
on conflict (id) do nothing;

-- ============================================================
-- RAG CHAT LOGS — "Ask This Insight" query log
-- ============================================================
create table rag_chat_logs (
  id uuid primary key default gen_random_uuid(),
  post_id uuid not null references posts(id) on delete cascade,
  user_id uuid references profiles(id) on delete set null,
  question text not null,
  answer text,
  created_at timestamptz not null default now()
);

-- ============================================================
-- KNOWLEDGE GAP VIEW — admin dashboard: which sectors are under-covered
-- ============================================================
create view knowledge_gap_summary as
select unnest(sector) as sector, count(*) as insight_count
from posts
where status = 'approved'
group by unnest(sector)
order by insight_count asc;

-- ============================================================
-- SEARCH RPCs
-- ============================================================

-- Vector similarity. Used when an embedding provider is configured.
create or replace function match_posts(
  query_embedding vector(1536),
  match_count int default 5,
  filter_sector text default null
)
returns table (id uuid, title text, similarity float)
language sql stable as $$
  select id, title, 1 - (embedding <=> query_embedding) as similarity
  from posts
  where status = 'approved'
    and embedding is not null
    and (filter_sector is null or filter_sector = any(sector))
  order by embedding <=> query_embedding
  limit match_count;
$$;

-- Lexical fallback. Similar Cases degrades to this when no embedding provider
-- is configured, or when posts have no embedding yet, so the feature never
-- hard-fails on a missing third-party key.
create or replace function search_posts_lexical(
  query_text text,
  match_count int default 5,
  filter_sector text default null
)
returns table (id uuid, title text, similarity float)
language sql stable as $$
  with q as (
    -- plainto_tsquery stems and drops stop words ('cybercrime' & 'train' & …);
    -- swapping & for | turns "all of these words" into "any of these words".
    select replace(plainto_tsquery('english', query_text)::text, '&', '|')::tsquery as tsq
  )
  select
    p.id,
    p.title,
    ts_rank(
      to_tsvector('english',
        coalesce(p.title, '') || ' ' || coalesce(p.problem, '') || ' ' ||
        coalesce(p.context, '') || ' ' || coalesce(p.approach, '') || ' ' ||
        coalesce(p.key_takeaway, '')),
      q.tsq
    )::float as similarity
  from posts p, q
  where p.status = 'approved'
    and (filter_sector is null or filter_sector = any(p.sector))
    and to_tsvector('english',
          coalesce(p.title, '') || ' ' || coalesce(p.problem, '') || ' ' ||
          coalesce(p.context, '') || ' ' || coalesce(p.approach, '') || ' ' ||
          coalesce(p.key_takeaway, ''))
        @@ q.tsq
  order by similarity desc
  limit match_count;
$$;

-- ============================================================
-- PRIVILEGE GUARDS
-- RLS decides which ROWS you may write. These triggers decide which COLUMNS
-- you may move within a row you already own, which RLS cannot express.
-- ============================================================

-- Nobody promotes themselves to admin or self-certifies as a peer reviewer.
create or replace function public.prevent_profile_privilege_escalation()
returns trigger
language plpgsql security definer set search_path = public as $$
begin
  if (
    new.role is distinct from old.role
    or new.reviewer_status is distinct from old.reviewer_status
  ) and not public.is_privileged_actor()
  then
    new.role := old.role;
    new.reviewer_status := old.reviewer_status;
  end if;

  return new;
end;
$$;

create trigger trg_profiles_privilege_guard
before update on public.profiles
for each row execute function public.prevent_profile_privilege_escalation();

-- An organization never marks itself verified.
create or replace function public.prevent_org_self_verification()
returns trigger
language plpgsql security definer set search_path = public as $$
begin
  if not public.is_privileged_actor() then
    new.verified := old.verified;
    new.verified_at := old.verified_at;
    new.ai_monthly_budget_usd := old.ai_monthly_budget_usd;
  end if;
  return new;
end;
$$;

create trigger trg_organizations_verification_guard
before update on public.organizations
for each row execute function public.prevent_org_self_verification();

-- An org may link a submission to a post, but never edit its own redaction
-- verdict. Only the service role (agent-service) and admins move these.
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

create trigger trg_raw_submissions_redaction_guard
before update on public.raw_submissions
for each row execute function public.prevent_redaction_self_clearance();

-- The guards above only cover UPDATE. RLS decides which rows a user may
-- insert, not which values, so INSERTs get the same protection.
create or replace function public.guard_organization_insert()
returns trigger
language plpgsql security definer set search_path = public as $$
begin
  if not public.is_privileged_actor() then
    new.verified := false;
    new.verified_at := null;
    new.ai_monthly_budget_usd := 5.00;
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

    -- The file must live in the uploader's own storage folder.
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

-- ============================================================
-- ROW LEVEL SECURITY
-- ============================================================
alter table profiles enable row level security;
alter table organizations enable row level security;
alter table verification_requests enable row level security;
alter table posts enable row level security;
alter table post_revisions enable row level security;
alter table comments enable row level security;
alter table comment_votes enable row level security;
alter table peer_reviews enable row level security;
alter table post_feedback enable row level security;
alter table post_translations enable row level security;
alter table pins enable row level security;
alter table search_logs enable row level security;
alter table reports enable row level security;
alter table raw_submissions enable row level security;
alter table rag_chat_logs enable row level security;

-- ---------- profiles ----------
create policy profiles_select_self on profiles for select using (id = auth.uid());
create policy profiles_select_org_public on profiles for select using (role = 'org');
create policy profiles_select_admin on profiles for select using (is_admin());
create policy profiles_update_self on profiles for update using (id = auth.uid());
create policy profiles_admin_all on profiles for all using (is_admin()) with check (is_admin());

-- ---------- organizations ----------
create policy organizations_select_public on organizations
  for select using (verified = true or id = auth.uid() or is_admin());
create policy organizations_insert_self on organizations
  for insert with check (id = auth.uid());
create policy organizations_update_self on organizations for update using (id = auth.uid());
create policy organizations_admin_all on organizations for all using (is_admin()) with check (is_admin());

-- ---------- verification_requests ----------
create policy verification_insert_self on verification_requests
  for insert with check (profile_id = auth.uid());
create policy verification_select_self on verification_requests
  for select using (profile_id = auth.uid() or is_admin());
create policy verification_admin_update on verification_requests
  for update using (is_admin()) with check (is_admin());

-- ---------- posts ----------
-- Visibility tiers stay distinct: a signed-in individual is not a verified org.
create policy posts_select_approved on posts for select using (
  status = 'approved' and (
    visibility = 'public'
    or (visibility = 'registered' and auth.uid() is not null)
    or (visibility = 'verified_org' and is_verified_org(auth.uid()))
  )
);
create policy posts_select_own_org on posts for select using (org_id = auth.uid());
create policy posts_select_admin on posts for select using (is_admin());

-- Organizations may draft or submit for review, but never self-publish.
create policy posts_insert_org on posts
  for insert with check (
    org_id = auth.uid()
    and is_verified_org(auth.uid())
    and status in ('draft', 'pending')
  );

-- Organization edits can only land in organization-controlled workflow states.
-- reset_status_on_org_edit has already demoted an edited approved post to
-- 'pending' by the time this WITH CHECK is evaluated.
create policy posts_update_own_org on posts
  for update using (org_id = auth.uid())
  with check (
    org_id = auth.uid()
    and status in ('draft', 'pending', 'changes_requested')
  );
create policy posts_admin_all on posts for all using (is_admin()) with check (is_admin());

-- ---------- post_revisions ----------
create policy revisions_select on post_revisions for select using (
  exists (select 1 from posts p where p.id = post_id and (p.org_id = auth.uid() or is_admin()))
);
create policy revisions_insert on post_revisions for insert with check (
  editor_id = auth.uid()
  and exists (select 1 from posts p where p.id = post_id and (p.org_id = auth.uid() or is_admin()))
);

-- ---------- comments ----------
create policy comments_select on comments for select using (
  exists (
    select 1 from posts p where p.id = post_id
    and (p.status = 'approved' or p.org_id = auth.uid() or is_admin())
  )
);
-- Commenting requires the post to actually be visible to you, not just a
-- valid post id. Without the EXISTS clause anyone could seed a discussion
-- onto an unpublished insight by guessing its id.
create policy comments_insert on comments for insert with check (
  author_id = auth.uid()
  and exists (
    select 1 from profiles access_profile
    where access_profile.id = auth.uid()
      and access_profile.role in ('org', 'reviewer')
  )
  and exists (
    select 1 from posts p where p.id = post_id
    and (p.status = 'approved' or p.org_id = auth.uid() or is_admin())
  )
);
create policy comments_update_own on comments for update using (
  author_id = auth.uid()
  and exists (
    select 1 from profiles access_profile
    where access_profile.id = auth.uid()
      and access_profile.role in ('org', 'reviewer')
  )
);
create policy comments_admin_all on comments for all using (is_admin()) with check (is_admin());

-- ---------- comment_votes ----------
create policy votes_select on comment_votes for select using (true);
create policy votes_upsert_own on comment_votes for insert with check (
  user_id = auth.uid() and exists (
    select 1 from profiles access_profile where access_profile.id = auth.uid() and access_profile.role in ('org', 'reviewer')
  )
);
create policy votes_update_own on comment_votes for update using (
  user_id = auth.uid() and exists (
    select 1 from profiles access_profile where access_profile.id = auth.uid() and access_profile.role in ('org', 'reviewer')
  )
);
create policy votes_delete_own on comment_votes for delete using (
  user_id = auth.uid() and exists (
    select 1 from profiles access_profile where access_profile.id = auth.uid() and access_profile.role in ('org', 'reviewer')
  )
);

-- ---------- peer_reviews ----------
create policy reviews_select on peer_reviews for select using (
  exists (select 1 from posts p where p.id = post_id and (p.status = 'approved' or is_admin()))
);
create policy reviews_insert on peer_reviews
  for insert with check (reviewer_id = auth.uid() and is_verified_reviewer());
create policy reviews_update_own on peer_reviews for update using (reviewer_id = auth.uid());
create policy reviews_admin_all on peer_reviews for all using (is_admin()) with check (is_admin());

-- ---------- post_feedback ----------
-- Own rows only. Aggregate counts come from post_feedback_summary, so nobody
-- needs to read another user's individual rating to render a post.
create policy feedback_select_own on post_feedback
  for select using (user_id = auth.uid() or is_admin());
create policy feedback_upsert_own on post_feedback for insert with check (
  user_id = auth.uid() and exists (
    select 1 from profiles access_profile where access_profile.id = auth.uid() and access_profile.role in ('org', 'reviewer')
  )
);
create policy feedback_update_own on post_feedback for update using (
  user_id = auth.uid() and exists (
    select 1 from profiles access_profile where access_profile.id = auth.uid() and access_profile.role in ('org', 'reviewer')
  )
);
create policy feedback_delete_own on post_feedback for delete using (
  user_id = auth.uid() and exists (
    select 1 from profiles access_profile where access_profile.id = auth.uid() and access_profile.role in ('org', 'reviewer')
  )
);

-- ---------- post_translations ----------
-- Translation reads go through the visibility-checked agent route. Admins may
-- inspect the cache directly; the service role bypasses RLS to maintain it.
create policy post_translations_admin_select on post_translations
  for select using (is_admin());

-- ---------- pins ----------
create policy pins_all_own on pins for all using (
  user_id = auth.uid() and exists (
    select 1 from profiles access_profile where access_profile.id = auth.uid() and access_profile.role in ('org', 'reviewer')
  )
) with check (
  user_id = auth.uid() and exists (
    select 1 from profiles access_profile where access_profile.id = auth.uid() and access_profile.role in ('org', 'reviewer')
  )
);

-- ---------- search_logs ----------
create policy search_logs_insert on search_logs
  for insert with check (user_id = auth.uid() or user_id is null);
create policy search_logs_select_own on search_logs
  for select using (user_id = auth.uid() or is_admin());

-- ---------- reports ----------
create policy reports_insert on reports for insert with check (reporter_id = auth.uid());
create policy reports_select_own on reports for select using (reporter_id = auth.uid() or is_admin());
create policy reports_admin_update on reports for update using (is_admin()) with check (is_admin());

-- ---------- raw_submissions ----------
create policy raw_submissions_select_own on raw_submissions
  for select using (org_id = auth.uid() or is_admin());
create policy raw_submissions_insert_own on raw_submissions
  for insert with check (org_id = auth.uid() and is_verified_org(auth.uid()));
-- An org may link a cleared submission to a post it drafts. The
-- trg_raw_submissions_redaction_guard trigger above reverts any attempt to
-- edit redacted_text or redaction_status through this policy.
create policy raw_submissions_update_own on raw_submissions
  for update using (org_id = auth.uid()) with check (org_id = auth.uid());
create policy raw_submissions_admin_update on raw_submissions
  for update using (is_admin()) with check (is_admin());

-- ---------- rag_chat_logs ----------
create policy rag_logs_insert on rag_chat_logs
  for insert with check (user_id = auth.uid() or user_id is null);
create policy rag_logs_select on rag_chat_logs
  for select using (user_id = auth.uid() or is_admin());

-- ============================================================
-- VIEW GRANTS
-- Views are not covered by the table GRANTs Supabase applies automatically.
-- ============================================================

grant select on post_feedback_summary to anon, authenticated;
grant select on post_translations to authenticated;
grant select on raw_submissions_review to authenticated;
grant select on knowledge_gap_summary to authenticated;

-- ============================================================
-- INGESTION JOB QUEUE — see migration 20261211020000 for the design notes.
-- Stages: extract → redact → structure → embed_post. Workers claim queued
-- jobs with FOR UPDATE SKIP LOCKED and hold a time-limited lease.
-- ============================================================
create type job_status as enum ('queued', 'running', 'succeeded', 'waiting_review', 'dead');
create type job_stage as enum ('extract', 'redact', 'structure', 'embed_post', 'retention_sweep');

create table ingestion_jobs (
  id bigint generated always as identity primary key,
  -- null only for embed_post jobs: those belong to a post, and a post
  -- written by hand in the editor has no upload behind it
  submission_id uuid references raw_submissions(id) on delete cascade,
  -- the draft post the structure stage created, or the post to embed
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
  -- the last manual requeue from the admin queue (requeue_ingestion_job)
  requeued_by uuid references profiles(id),
  requeued_at timestamptz,
  created_at timestamptz not null default now(),
  updated_at timestamptz not null default now(),

  -- one job per stage per submission: re-running a stage updates its row
  unique (submission_id, stage),
  constraint ingestion_jobs_target_check check (
    (stage = 'embed_post' and post_id is not null)
    or (stage = 'retention_sweep' and submission_id is null and post_id is null)
    or (stage not in ('embed_post', 'retention_sweep') and submission_id is not null)
  )
);

-- The claim query only ever looks at queued jobs that are due, and the
-- reaper only at running jobs whose lease ran out. Partial indexes keep both
-- small: finished jobs (the vast majority, eventually) are not in them.
create index ingestion_jobs_due_idx on ingestion_jobs (run_after) where status = 'queued';
create index ingestion_jobs_lease_idx on ingestion_jobs (lease_until) where status = 'running';
-- One embed job per post; re-approving a post re-queues the same row.
create unique index ingestion_jobs_embed_post_key
  on ingestion_jobs (post_id) where stage = 'embed_post';
-- At most one retention sweep waiting at a time (Step 14).
create unique index ingestion_jobs_one_queued_sweep
  on ingestion_jobs (stage) where stage = 'retention_sweep' and status = 'queued';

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

-- ------------------------------------------------------------
-- Admin ingestion queue (migration 20261211040000)
-- ------------------------------------------------------------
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

-- When a redaction is cleared (retention counts from here).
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

-- The first retention sweep; each sweep queues the next.
insert into ingestion_jobs (stage) values ('retention_sweep');

-- ============================================================
-- AI COST CONTROL (migration 20261211060000)
-- Rate limiting is a Redis token bucket in agent-service (rate_limit.py).
-- ============================================================
-- ------------------------------------------------------------
-- 3. Token accounting: one row per model call
-- ------------------------------------------------------------
create table llm_usage (
  id bigint generated always as identity primary key,
  at timestamptz not null default now(),
  -- set null, not cascade: spend history outlives a deleted account
  org_id uuid references organizations(id) on delete set null,
  user_id uuid references profiles(id) on delete set null,
  feature text not null,          -- e.g. /similar-cases, worker:redact
  model text not null,
  input_tokens int not null check (input_tokens >= 0),
  output_tokens int not null check (output_tokens >= 0),
  cost_usd numeric(12, 6) not null check (cost_usd >= 0)
);
create index llm_usage_org_at_idx on llm_usage (org_id, at);

alter table llm_usage enable row level security;
create policy llm_usage_select_admin on llm_usage for select using (is_admin());
create policy llm_usage_select_own_org on llm_usage for select using (org_id = auth.uid());
revoke insert, update, delete, truncate on llm_usage from anon, authenticated;

-- Month-to-date spend vs budget (calendar month, UTC).
create or replace function public.org_ai_budget_status(p_org_id uuid)
returns table (spent_usd numeric, budget_usd numeric)
language sql stable security definer set search_path = public as $$
  select coalesce((select sum(u.cost_usd) from llm_usage u
                   where u.org_id = o.id
                     and u.at >= date_trunc('month', now() at time zone 'UTC') at time zone 'UTC'), 0),
         o.ai_monthly_budget_usd
  from organizations o
  where o.id = p_org_id;
$$;
revoke all on function public.org_ai_budget_status(uuid) from public, anon, authenticated;

-- For the admin dashboard: every org's spend this month against its budget.
create view org_ai_spend with (security_invoker = true) as
select o.id as org_id,
       o.org_name,
       o.ai_monthly_budget_usd as budget_usd,
       coalesce(sum(u.cost_usd), 0) as spent_usd,
       coalesce(sum(u.input_tokens + u.output_tokens), 0) as tokens,
       count(u.id) as calls
from organizations o
left join llm_usage u
  on u.org_id = o.id
 and u.at >= date_trunc('month', now() at time zone 'UTC') at time zone 'UTC'
group by o.id;

revoke all on org_ai_spend from anon;
grant select on org_ai_spend to authenticated;

-- ------------------------------------------------------------
-- 4. Semantic cache for "Ask the library"
-- ------------------------------------------------------------
-- A verified answer is reused for a later question whose embedding is close
-- enough, asked by someone in the same visibility scope (anonymous,
-- registered, verified org, admin). agent-service still re-checks that the
-- new asker may see every cited post before serving a hit.
create table library_answer_cache (
  id bigint generated always as identity primary key,
  scope text not null,
  question text not null,
  embedding vector(1536) not null,
  answer jsonb not null,              -- the verified claims and sources
  cited_post_ids uuid[] not null,
  hit_count int not null default 0,
  created_at timestamptz not null default now(),
  last_hit_at timestamptz
);
create index library_answer_cache_embedding_idx on library_answer_cache
  using hnsw (embedding vector_cosine_ops);
create index library_answer_cache_cited_idx on library_answer_cache using gin (cited_post_ids);

alter table library_answer_cache enable row level security;  -- no policies: service role only
revoke all on library_answer_cache from anon, authenticated;

create or replace function public.match_library_cache(
  p_scope text, p_embedding vector(1536), p_min_similarity float
)
returns table (id bigint, answer jsonb, cited_post_ids uuid[], similarity float)
language sql stable as $$
  select c.id, c.answer, c.cited_post_ids, 1 - (c.embedding <=> p_embedding) as similarity
  from library_answer_cache c
  where c.scope = p_scope
    and 1 - (c.embedding <=> p_embedding) >= p_min_similarity
  order by c.embedding <=> p_embedding
  limit 1;
$$;
revoke all on function public.match_library_cache(text, vector, float) from public, anon, authenticated;

-- Invalidation: an answer is only as good as the posts it cites. Any change
-- to what a cited post says, or to who may see it, drops every cached
-- answer that cites it.
create or replace function public.invalidate_library_cache()
returns trigger
language plpgsql security definer set search_path = public as $$
begin
  if tg_op = 'DELETE' then
    delete from library_answer_cache where cited_post_ids @> array[old.id];
    return old;
  end if;
  if (new.title, new.problem, new.context, new.approach, new.evidence_outcome, new.what_worked,
      new.what_failed, new.why_worked_or_failed, new.conditions, new.cautions,
      new.would_do_differently, new.key_takeaway, new.status, new.visibility, new.is_anonymous)
     is distinct from
     (old.title, old.problem, old.context, old.approach, old.evidence_outcome, old.what_worked,
      old.what_failed, old.why_worked_or_failed, old.conditions, old.cautions,
      old.would_do_differently, old.key_takeaway, old.status, old.visibility, old.is_anonymous)
  then
    delete from library_answer_cache where cited_post_ids @> array[new.id];
  end if;
  return new;
end;
$$;

create trigger trg_posts_invalidate_library_cache
after update or delete on public.posts
for each row execute function public.invalidate_library_cache();

-- ============================================================
-- STORAGE POLICIES — raw-submissions bucket
-- Upload convention: paths are prefixed with the uploading org's id, e.g.
-- `{org_id}/2026-08-22-plv-notes.docx` — the policies below check that prefix.
-- ============================================================
create policy "raw_submissions_owner_upload"
on storage.objects for insert
with check (
  bucket_id = 'raw-submissions'
  and (storage.foldername(name))[1] = auth.uid()::text
);

create policy "raw_submissions_owner_read"
on storage.objects for select
using (
  bucket_id = 'raw-submissions'
  and (
    (storage.foldername(name))[1] = auth.uid()::text
    or is_admin()
  )
);

-- Public post covers contain no raw case material. Uploads remain restricted
-- to a path prefixed by the signed-in organization id.
insert into storage.buckets (id, name, public, file_size_limit, allowed_mime_types)
values (
  'post-images',
  'post-images',
  true,
  5242880,
  array['image/jpeg', 'image/png', 'image/webp']
)
on conflict (id) do update set
  public = excluded.public,
  file_size_limit = excluded.file_size_limit,
  allowed_mime_types = excluded.allowed_mime_types;

create policy "post_images_public_read"
on storage.objects for select
using (bucket_id = 'post-images');

create policy "post_images_owner_upload"
on storage.objects for insert to authenticated
with check (
  bucket_id = 'post-images'
  and (storage.foldername(name))[1] = auth.uid()::text
);

create policy "post_images_owner_update"
on storage.objects for update to authenticated
using (
  bucket_id = 'post-images'
  and (storage.foldername(name))[1] = auth.uid()::text
)
with check (
  bucket_id = 'post-images'
  and (storage.foldername(name))[1] = auth.uid()::text
);

create policy "post_images_owner_delete"
on storage.objects for delete to authenticated
using (
  bucket_id = 'post-images'
  and (storage.foldername(name))[1] = auth.uid()::text
);
