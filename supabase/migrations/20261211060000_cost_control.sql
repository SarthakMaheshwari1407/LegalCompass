-- Step 16 — AI cost control: budgets, token accounting, semantic cache.
-- (Rate limiting moves to a Redis token bucket in agent-service.)

-- ------------------------------------------------------------
-- 1. The Step 4 fixed-window limiter is replaced
-- ------------------------------------------------------------
drop function if exists public.check_rate_limit(text, integer, integer);
drop table if exists api_rate_limits;

-- ------------------------------------------------------------
-- 2. Monthly AI budget per organisation
-- ------------------------------------------------------------
alter table organizations
  add column ai_monthly_budget_usd numeric(10, 2) not null default 5.00
    check (ai_monthly_budget_usd >= 0);

-- Organisations may edit their own profile row, so the existing guards must
-- also stop them from raising their own budget. Only admins and the service
-- role change it.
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
