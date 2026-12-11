-- Step 4b — make vector search work.
--
-- 1. Replace the ivfflat embedding index with HNSW.
--    ivfflat picks its `lists` cluster centres from the rows that exist when
--    the index is built. This one was built on an empty table, so its
--    centres are meaningless and recall stays poor until someone rebuilds it.
--    HNSW is a graph index that is maintained incrementally as rows are
--    inserted, so it needs no "build after loading data" step, and it gives
--    better recall/latency at this scale. Defaults: m = 16 links per node,
--    ef_construction = 64 candidates while building.
--
-- 2. Lexical fallback with OR semantics.
--    websearch_to_tsquery ANDs every word, so a plain-English description
--    ("cybercrime training for paralegal volunteers") matched nothing unless
--    one post contained every word. We now OR the query's terms and let
--    ts_rank order posts that match more (and rarer) terms first.

drop index if exists public.posts_embedding_idx;
create index posts_embedding_idx on public.posts
  using hnsw (embedding vector_cosine_ops) with (m = 16, ef_construction = 64);

create or replace function public.search_posts_lexical(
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
