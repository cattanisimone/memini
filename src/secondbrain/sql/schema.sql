-- Run as the migration owner, inside one transaction.
CREATE SCHEMA IF NOT EXISTS extensions;
CREATE EXTENSION IF NOT EXISTS vector WITH SCHEMA extensions;
CREATE SCHEMA IF NOT EXISTS brain_index;
SET LOCAL search_path = pg_catalog, extensions, public;

CREATE TABLE IF NOT EXISTS brain_index.generations (
    id text PRIMARY KEY,
    wiki_sha text NOT NULL,
    profile text NOT NULL,
    chunker text NOT NULL,
    forget_hash text NOT NULL,
    published_at timestamptz NOT NULL DEFAULT now()
);

CREATE TABLE IF NOT EXISTS brain_index.state (
    singleton boolean PRIMARY KEY DEFAULT true CHECK (singleton),
    generation text NOT NULL REFERENCES brain_index.generations(id)
);

-- A blob SHA allows unchanged pages to be reused without rereading Git.
CREATE TABLE IF NOT EXISTS brain_index.documents (
    path text PRIMARY KEY,
    blob_sha text NOT NULL,
    parsed jsonb NOT NULL
);

CREATE TABLE IF NOT EXISTS brain_index.vectors (
    profile text NOT NULL,
    content_hash text NOT NULL,
    embedding vector(384) NOT NULL,
    PRIMARY KEY (profile, content_hash)
);

CREATE TABLE IF NOT EXISTS brain_index.chunks (
    generation text NOT NULL REFERENCES brain_index.generations(id) ON DELETE CASCADE,
    chunk_id text NOT NULL,
    page_id text NOT NULL,
    path text NOT NULL,
    anchor text NOT NULL,
    title text NOT NULL,
    excerpt text NOT NULL,
    context text NOT NULL,
    profile text NOT NULL,
    content_hash text NOT NULL,
    terms tsvector GENERATED ALWAYS AS (
        setweight(to_tsvector('simple'::regconfig, title), 'A')
          || setweight(to_tsvector('simple'::regconfig, excerpt), 'B')
    ) STORED,
    PRIMARY KEY (generation, chunk_id),
    FOREIGN KEY (profile, content_hash) REFERENCES brain_index.vectors(profile, content_hash)
);
CREATE INDEX IF NOT EXISTS brain_chunks_terms ON brain_index.chunks USING gin (terms);
CREATE INDEX IF NOT EXISTS brain_chunks_context ON brain_index.chunks(generation, context);
CREATE INDEX IF NOT EXISTS brain_chunks_vectors ON brain_index.chunks(profile, content_hash);

-- Exact cosine search is the correctness baseline. Limit each ranking before RRF.
-- A stale forget ledger never returns old passages, even for lexical requests.
CREATE OR REPLACE FUNCTION public.brain_search(
    p_query text, p_embedding text, p_limit integer, p_context text,
    p_forget_hash text, p_profile text
) RETURNS TABLE (
    page_id text, path text, anchor text, title text, excerpt text,
    wiki_sha text, context text, score double precision
)
LANGUAGE plpgsql STABLE SECURITY DEFINER
SET search_path = pg_catalog, extensions, public, pg_temp
AS $function$
DECLARE
    active brain_index.generations%ROWTYPE;
    query_terms tsquery;
    query_vector vector(384);
    depth integer;
BEGIN
    IF p_query IS NULL OR btrim(p_query) = '' OR length(p_query) > 4096
       OR p_limit IS NULL OR p_limit NOT BETWEEN 1 AND 50 THEN
        RAISE EXCEPTION 'Invalid search query or limit' USING ERRCODE = '22023';
    END IF;
    SELECT g.* INTO active FROM brain_index.state s
      JOIN brain_index.generations g ON g.id = s.generation WHERE s.singleton;
    IF NOT FOUND OR active.forget_hash IS DISTINCT FROM p_forget_hash THEN
        RAISE EXCEPTION 'Wiki index reconciliation required' USING ERRCODE = '55000';
    END IF;
    IF p_embedding IS NOT NULL THEN
        IF active.profile IS DISTINCT FROM p_profile THEN
            RAISE EXCEPTION 'Embedding profile mismatch' USING ERRCODE = '22023';
        END IF;
        query_vector := p_embedding::vector(384);
        IF vector_norm(query_vector) <= 0 THEN
            RAISE EXCEPTION 'Empty embedding' USING ERRCODE = '22023';
        END IF;
    END IF;
    query_terms := plainto_tsquery('simple'::regconfig, p_query);
    depth := greatest(40, p_limit * 4);
    RETURN QUERY
        WITH lexical_top AS (
            SELECT c.chunk_id, ts_rank_cd(c.terms, query_terms) AS quality
            FROM brain_index.chunks c
            WHERE c.generation = active.id AND c.terms @@ query_terms
                AND (p_context IS NULL OR c.context = p_context)
            ORDER BY quality DESC, c.chunk_id LIMIT depth
        ), semantic_top AS (
            SELECT c.chunk_id, v.embedding <=> query_vector AS distance
            FROM brain_index.chunks c
            JOIN brain_index.vectors v
                ON (v.profile, v.content_hash) = (c.profile, c.content_hash)
            WHERE query_vector IS NOT NULL AND c.generation = active.id
                AND (p_context IS NULL OR c.context = p_context)
            ORDER BY distance, c.chunk_id LIMIT depth
        ), ranks AS (
            SELECT l.chunk_id, row_number() OVER (ORDER BY l.quality DESC, l.chunk_id) AS rank
            FROM lexical_top l
            UNION ALL
            SELECT t.chunk_id, row_number() OVER (ORDER BY t.distance, t.chunk_id)
            FROM semantic_top t
        ), fused AS (
            SELECT r.chunk_id, sum(1.0::double precision / (60 + r.rank)) AS total
            FROM ranks r GROUP BY r.chunk_id
        )
        SELECT c.page_id, c.path, c.anchor, c.title, c.excerpt, active.wiki_sha,
               c.context, f.total
        FROM fused f JOIN brain_index.chunks c
          ON c.generation = active.id AND c.chunk_id = f.chunk_id
        ORDER BY f.total DESC, c.chunk_id LIMIT p_limit;
END
$function$;

REVOKE ALL ON SCHEMA brain_index FROM PUBLIC;
REVOKE ALL ON ALL TABLES IN SCHEMA brain_index FROM PUBLIC;
REVOKE ALL ON FUNCTION public.brain_search(text,text,integer,text,text,text) FROM PUBLIC;
-- Supabase may install default explicit grants independently of PUBLIC.
DO $grants$
DECLARE role_name text;
BEGIN
    FOREACH role_name IN ARRAY ARRAY['anon','authenticated'] LOOP
        IF EXISTS (SELECT 1 FROM pg_roles WHERE rolname = role_name) THEN
            EXECUTE format('REVOKE ALL ON FUNCTION public.brain_search(text,text,integer,text,text,text) FROM %I', role_name);
            EXECUTE format('REVOKE ALL ON SCHEMA brain_index FROM %I', role_name);
            EXECUTE format('REVOKE ALL ON ALL TABLES IN SCHEMA brain_index FROM %I', role_name);
        END IF;
    END LOOP;
    FOREACH role_name IN ARRAY ARRAY['brain_reader','service_role'] LOOP
        IF EXISTS (SELECT 1 FROM pg_roles WHERE rolname = role_name) THEN
            EXECUTE format('GRANT EXECUTE ON FUNCTION public.brain_search(text,text,integer,text,text,text) TO %I', role_name);
        END IF;
    END LOOP;
END
$grants$;
