-- 0001_init.sql: schema for label chunks and hybrid search.
--
-- Applied by scripts/migrate.py as the database owner (on Supabase: from the owner's laptop,
-- never from CI). Never edit this file after it has been applied anywhere: add 0002_*.sql instead.
--
-- Everything lives in a dedicated schema `rag`, not `public`. On Supabase the `public` schema is
-- exposed through the auto-generated Data API, and new tables there are granted to the `anon`
-- role by default, so anyone holding the project's public anon key could read or change them.
-- A separate schema is not exposed, and only the roles granted below can use it.

-- 1. Extension and schema ------------------------------------------------------------------

-- On Supabase pgvector is already installed in schema `extensions`; locally it goes in `public`.
-- Either way the type `vector` is found through the search_path.
create extension if not exists vector;

create schema if not exists rag;

-- 2. Roles (no passwords here) -------------------------------------------------------------
-- Created without login if missing. To let a role connect, the owner runs, outside git:
--   alter role rag_writer with login password '...';
-- On Supabase `rag_reader` already exists with a login, so it is left as is.

do $$
begin
    if not exists (select 1 from pg_roles where rolname = 'rag_reader') then
        create role rag_reader nologin;
    end if;
    if not exists (select 1 from pg_roles where rolname = 'rag_writer') then
        create role rag_writer nologin;
    end if;
end
$$;

-- 3. Tables ---------------------------------------------------------------------------------

-- One row per indexed label, at its current version.
create table rag.labels (
    set_id          text primary key,
    version         integer not null check (version > 0),
    spl_id          text,
    brand           text not null,
    generic         text not null,
    form            text not null,
    owner           text not null,
    labeler         text not null,
    effective_date  date,
    ingested_at     timestamptz not null default now()
);

-- One row per chunk. brand/generic/form are copied from labels so a brand filter needs no join.
create table rag.label_chunks (
    chunk_id       text primary key,
    set_id         text not null references rag.labels (set_id) on delete cascade,
    version        integer not null,
    brand          text not null,
    generic        text not null,
    form           text not null,
    section        text not null,
    section_title  text not null,
    part           text not null check (part in ('highlights', 'text', 'table')),
    subsection     text not null default '',
    chunk_index    integer not null check (chunk_index >= 0),
    heading        text not null,
    content        text not null,
    embedding      vector(384) not null,
    -- Keyword-search form of heading + content, maintained by Postgres itself.
    fts            tsvector generated always as
                       (to_tsvector('english'::regconfig, heading || ' ' || content)) stored
);

-- 4. Indexes --------------------------------------------------------------------------------

-- Vector search: HNSW graph over cosine distance (approximate nearest neighbours).
create index label_chunks_embedding_idx on rag.label_chunks
    using hnsw (embedding vector_cosine_ops);
-- Keyword search: inverted index from word stems to chunks.
create index label_chunks_fts_idx on rag.label_chunks using gin (fts);
-- Ingest deletes and replaces chunks per label; search can filter by brand.
create index label_chunks_set_id_idx on rag.label_chunks (set_id);
create index label_chunks_brand_idx on rag.label_chunks (brand);

-- 5. hybrid_search(): keyword + vector, merged with reciprocal rank fusion ----------------------
--
-- score = keyword_weight / (rrf_k + keyword_rank) + semantic_weight / (rrf_k + vector_rank)
-- A chunk found by only one search gets only that term. Ranks only, never raw scores, because
-- keyword relevance and cosine distance are on scales that cannot be compared.
--
-- match_mode 'all' (default) requires every query word, via websearch_to_tsquery.
-- match_mode 'any' accepts any query word (the words joined with OR). Step 7 compares the two.

create function rag.hybrid_search(
    query_text       text,
    query_embedding  vector(384),
    match_count      integer default 10,
    keyword_weight   double precision default 1.0,
    semantic_weight  double precision default 1.0,
    rrf_k            integer default 50,
    brand_filter     text default null,
    match_mode       text default 'all'
)
returns table (
    chunk_id       text,
    brand          text,
    section_title  text,
    subsection     text,
    part           text,
    heading        text,
    content        text,
    score          double precision,
    keyword_rank   bigint,
    vector_rank    bigint
)
language sql
stable
set search_path = rag, public, extensions
as $$
    with query as (
        select case
                   when match_mode = 'any'
                       then replace(plainto_tsquery('english', query_text)::text, '&', '|')::tsquery
                   else websearch_to_tsquery('english', query_text)
               end as tsq
    ),
    keyword as (
        select c.chunk_id,
               row_number() over (order by ts_rank_cd(c.fts, query.tsq) desc) as rank_ix
        from rag.label_chunks c, query
        where c.fts @@ query.tsq
          and (brand_filter is null or c.brand = brand_filter)
        order by rank_ix
        limit match_count * 2
    ),
    semantic as (
        -- Inner query orders by distance with a LIMIT so the HNSW index can be used;
        -- ranks are numbered afterwards.
        select nearest.chunk_id, row_number() over (order by nearest.distance) as rank_ix
        from (
            select c.chunk_id, c.embedding <=> query_embedding as distance
            from rag.label_chunks c
            where brand_filter is null or c.brand = brand_filter
            order by c.embedding <=> query_embedding
            limit match_count * 2
        ) nearest
    )
    select c.chunk_id, c.brand, c.section_title, c.subsection, c.part, c.heading, c.content,
           coalesce(keyword_weight / (rrf_k + k.rank_ix), 0.0)
             + coalesce(semantic_weight / (rrf_k + s.rank_ix), 0.0) as score,
           k.rank_ix as keyword_rank,
           s.rank_ix as vector_rank
    from keyword k
    full outer join semantic s on s.chunk_id = k.chunk_id
    join rag.label_chunks c on c.chunk_id = coalesce(k.chunk_id, s.chunk_id)
    order by score desc, c.chunk_id
    limit match_count;
$$;

-- 6. Grants ---------------------------------------------------------------------------------

-- Functions are executable by everyone by default; restrict this one to our roles.
revoke all on function rag.hybrid_search(text, vector, integer, double precision,
    double precision, integer, text, text) from public;

grant usage on schema rag to rag_reader, rag_writer;

grant select on rag.labels, rag.label_chunks to rag_reader;
grant select, insert, update, delete on rag.labels, rag.label_chunks to rag_writer;

grant execute on function rag.hybrid_search(text, vector, integer, double precision,
    double precision, integer, text, text) to rag_reader, rag_writer;
