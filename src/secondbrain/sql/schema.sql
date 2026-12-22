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
    -- Preserve exact hits and the legacy vector order. An empty plain question
    -- can reuse the same lexical recovery without a second client request.
    IF NOT FOUND AND p_embedding IS NULL AND numnode(query_terms) BETWEEN 5 AND 95
       AND p_query !~ '["“”0-9]' AND p_query !~ '\m(AND|OR|NOT)\M' THEN
        RETURN QUERY
        SELECT coalesce(d.parsed->>'id',r->>'path'),r->>'path',r->>'anchor',
               r->>'title',r->>'excerpt',active.wiki_sha,r->>'context',(r->>'score')::float8
        FROM jsonb_array_elements(brain_index.rank_passages(
            p_query,NULL,p_limit,p_context,p_forget_hash,NULL,
            '{"include_indexes":true,"group_by":"passage"}'::jsonb,false)->'results')
            WITH ORDINALITY AS recovered(r,ord)
        JOIN brain_index.documents d ON d.path=r->>'path'
        ORDER BY ord;
    END IF;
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
-- The legacy RPC and the current gateway share lexical recovery.
-- All reads use one MVCC snapshot of the active, policy-filtered generation.
-- Leave the public signature and its existing grants intact. The paired
-- baseline runs under the indexer's own table permissions, in read-only mode.
CREATE OR REPLACE FUNCTION brain_index.rank_passages(
    p_query text, p_embedding text, p_limit integer, p_context text,
    p_forget_hash text, p_profile text, p_filters jsonb, p_expand boolean
) RETURNS jsonb
LANGUAGE plpgsql STABLE SECURITY INVOKER
SET search_path = pg_catalog, extensions, public, pg_temp
SET plan_cache_mode = force_custom_plan
AS $recall$
DECLARE
    active brain_index.generations%ROWTYPE;
    strict_query tsquery;
    relaxed_query tsquery;
    subject_query tsquery;
    words text[];
    word_queries tsquery[] := ARRAY[]::tsquery[];
    ignored constant text[] := string_to_array(
          'a ad al alla alle allo agli ai da dal dalla dalle dei del della delle dello di e ed che chi come con cosa è era ho hai ha hanno avevo ci si ' ||
          'gli il in la le lo ma mi nel nella nelle nello nei per perché posso quali quale quando quanto sono su sul sulla un una uno vengono ' ||
          'an and are as at be but by did do does for from had has have how in is it of on or our that the their they this to was we were what when where which who why will with you your',' ');
    stem_config regconfig;
    stems text[];
    prefix_query tsquery;
    prefixes tsquery[];
    concepts tsquery[] := ARRAY[]::tsquery[];
    vocab tsquery;
    query_terms tsvector;
    rerank boolean := p_expand AND p_embedding IS NOT NULL;
    pool integer := greatest(40,4*p_limit);
    term tsquery;
    qvec vector(384);
    answer jsonb;
    at_day text := p_filters->>'valid_at';
    fact_kind text := p_filters->>'kind';
    project text := p_filters->>'project';
    page_type text := p_filters->>'type';
    grouped boolean := coalesce(p_filters->>'group_by','page') = 'page';
    -- Page navigation only. A title never widens the evidence or visibility filters.
    entity_name text := CASE WHEN p_expand AND grouped AND at_day IS NULL AND fact_kind IS NULL
        AND NOT coalesce((p_filters->>'include_indexes')::boolean,false) AND length(btrim(p_query)) BETWEEN 2 AND 100
        AND btrim(p_query) ~ '^[[:alnum:]][[:alnum:] .’''_+-]*$'
        THEN lower(regexp_replace(btrim(p_query), '[[:space:]]+', ' ', 'g')) END;
    entity_file text := replace(entity_name, ' ', '-') || '.md';
    today_utc text := to_char(CURRENT_TIMESTAMP AT TIME ZONE 'UTC','YYYY-MM-DD');
    prefer_current boolean := p_expand AND grouped AND at_day IS NULL AND fact_kind IS NULL
        AND p_query !~ '["“”0-9]' AND p_query !~* '\m(previous|old|past|formerly|history|historical|before|was|were|precedente|vecchio|vecchia|prima|storia|era|anterior|antes|antigo|historia|história)\M';
    link_list constant text := '^#{1,6} [^\n]+(\n+[-*] \[[^\n\]]+\]\([^\n()]+\.md(#[^\n()]*)?\))+\s*$';
    prefer_prose boolean := p_expand AND grouped AND at_day IS NULL AND fact_kind IS NULL
        AND p_query !~ '["“”]' AND p_query !~* '\m(links?|linked|related|collegat[ei]|collegamenti|rimandi|navigation)\M';
    include_index boolean := coalesce((p_filters->>'include_indexes')::boolean,false);
BEGIN
    IF p_query IS NULL OR btrim(p_query)='' OR length(p_query)>4096
       OR p_limit IS NULL OR p_limit NOT BETWEEN 1 AND 50
       OR (at_day IS NOT NULL AND (at_day !~ '^[0-9]{4}-[0-9]{2}-[0-9]{2}$'
           OR to_char(at_day::date,'YYYY-MM-DD') <> at_day)) THEN
        RAISE EXCEPTION 'Invalid search parameters' USING ERRCODE='22023';
    END IF;
    SELECT g.* INTO active FROM brain_index.state s
      JOIN brain_index.generations g ON g.id=s.generation WHERE s.singleton;
    IF NOT FOUND OR active.forget_hash IS DISTINCT FROM p_forget_hash THEN
        RAISE EXCEPTION 'Wiki index reconciliation required' USING ERRCODE='55000';
    END IF;
    IF p_embedding IS NOT NULL THEN
        IF active.profile IS DISTINCT FROM p_profile THEN
            RAISE EXCEPTION 'Embedding profile mismatch' USING ERRCODE='22023';
        END IF;
        qvec := p_embedding::vector(384);
        IF vector_norm(qvec)<=0 THEN RAISE EXCEPTION 'Invalid vector'; END IF;
    END IF;
    strict_query := plainto_tsquery('simple',p_query);
    -- A multilingual match contributes once per concept, regardless of how
    -- many aliases occur in the same paragraph. Keep the original query for
    -- both E5 and the strict lexical channel. Never parse caller text as SQL or tsquery.
    IF rerank THEN
        query_terms := to_tsvector('simple',p_query);
        FOR vocab IN SELECT v::tsquery FROM unnest(ARRAY[
            'spec | specifi:* | standard:* | especific:* | padrão:* | padrao:* | estándar:* | norma:*',
            'adott:* | adottar:* | adozi:* | adopt:* | adopci:* | adoc | adoç | aderir:*',
            'decis:* | decid:* | scelt:* | scegli:* | escolh:* | eleg | opt',
            'rinvi:* | rimand:* | posticip:* | pospon:* | defer:* | postpon:* | aplaz:* | adiar:*',
            'motiv:* | ragion:* | reason:* | razó | razon:* | motivo:* | why | perché:*',
            'orchestr:* | orchestrat:* | orquest:* | coordina:*',
            'agent | agente:* | agenti:* | agentes:* | agents',
            'factory | fabbrica:* | fábrica:*',
            'workflow:* | fluss:* | flujo:* | fluxo:* | pipeline:*',
            'execution:* | esecuzion:* | ejecuc:* | execuç:* | runtime:*',
            'proget:* | project:* | projet:* | proyec:*',
            'procedur:* | procedim:*',
            'email:* | mail | posta:* | inbox:* | correo:* | correio:* | gmail:*',
            'triage:* | triagem | smist:* | classific:* | clasifica:* | categoriz:*',
            'messagg:* | message:* | mensaje:* | mensage:*',
            'archiv:* | arquiv:*',
            'automat:* | automazi:* | deleg:*',
            'estens:* | extension:* | extens:* | extensão:* | plugin:*',
            'github | gitlab',
            'pull <-> request:* | merge <-> request:* | pr | prs',
            'bozz:* | draft:* | borrador:* | rascunh:*',
            'rispost:* | risponder:* | reply | replies | respond:* | respuesta:* | resposta:*',
            'dipendenz:* | dependenc:* | dependên:*',
            'grafo:* | graph:* | diagram:* | graf',
            'revis:* | review | reviews | reviewing',
            'funzional:* | feature:* | característic:* | recurso:* | functionality | funcion:* | funcional:* | ux | interfac:*',
            'interfaz:* | interface:* | interfaccia:* | ui',
            'posizionament:* | posicion:* | posicionament:* | position:*',
            'marchio:* | brand:* | marca:*',
            'promozion:* | promot:* | promoc:* | divulga:*',
            'marketing:* | mercado:* | market:*',
            'impar:* | stud | learn:* | aprend:* | estud:* | formazion:* | lezione:* | leccion:* | aulas:*',
            'preferenz:* | preferenc:* | preferên:* | preferisc:* | preference:*',
            'investiment:* | investment:* | inversi:* | investim:*',
            'portafogl:* | portfol:* | cartera:* | carteira:* | portfóli:*',
            'transazion:* | transac:* | operaç:* | compravend:*',
            'registro:* | histor:* | storic:* | ledger:*',
            'ricostruz:* | ricostruir:* | rebuild:* | reconstruct:* | reconstru:*',
            'titoli:* | posizion:* | holdings:* | posiciones:* | posições:*',
            'notiz:* | news | notíc:* | noticia:*',
            'editorial:* | criter:* | selezion:* | seleccion:* | seleç:* | seç | curat:*',
            'memori:* | memór:* | memory:* | ricor:* | ricord:* | remember:*',
            'conoscenz:* | conoscim:* | conhecim:* | knowledge:*',
            'document:* | documen:*',
            'sorgent:* | font | sourc:* | fuent:*',
            'storag:* | salv | memor:* | armazen:* | guarda:* | archiv:*',
            'proposal:* | propost:* | propues:* | suggest:* | sugger:*',
            'approv:* | aprova:* | aprob:* | validazion:* | validaci:*',
            'ideazion:* | idea | ideas | idee | ideia:* | ideator:*',
            'umano:* | umana:* | human:*',
            'monitor:* | observab:* | osservabil:* | supervis:*',
            'separ:* | divid:* | isolat:* | split:*',
            'scheduling:* | schedul:* | pianific:* | programazion:*',
            'backup:* | restaur:* | ripristin:* | recover:* | recuper:*',
            'risch:* | risk | riesg:* | risc',
            'riconcili:* | reconci:* | concilia:*',
            'transfer:* | trasfer:*',
            'tecnolog:* | technolog:* | tech',
            'verific:* | controll:* | check:* | comprob:*',
            'test:* | collaud:* | validat:* | validaz:* | validaci:* | validaç:*',
            'status | stato | estado | situação',
            'sostitu:* | rimpiazz:* | reemplaz:* | replac:* | substitu:*',
            'success:* | éxito:* | êxito:* | sucesso:*',
            'metric:* | métric:* | indicator:* | indicador:* | kpi',
            'version:* | versionamento:*',
            'indipenden:* | independ:*',
            'problem:* | erro:* | falha:* | bug:* | segnal:* | inciden:*',
            'element:* | variabil:* | variabl:* | component:* | leve'
        ]) t(v) LOOP
            IF query_terms @@ vocab THEN concepts := array_append(concepts,vocab); END IF;
            EXIT WHEN cardinality(concepts)=12;
        END LOOP;
        -- A single broad alias in a longer question is too weak to reorder
        -- vector results. Keep short keyword queries and multi-concept evidence.
        IF cardinality(concepts)=1 AND numnode(strict_query)>=5 THEN
            concepts := ARRAY[]::tsquery[];
        END IF;
    END IF;
    -- Reparse individual lexemes with a plain parser. Never interpolate tsquery syntax.
    IF p_query !~ '["“”0-9]' AND p_query !~ '\m(AND|OR|NOT)\M'
       AND numnode(strict_query) BETWEEN 5 AND 95 THEN
        SELECT array_agg(w) INTO words
        FROM unnest(tsvector_to_array(to_tsvector('simple',p_query))) w
        WHERE length(w)>1 AND w <> ALL(ignored);
        IF cardinality(words)>=2 THEN
            SELECT array_agg(plainto_tsquery('simple',w)) INTO word_queries FROM unnest(words) w;
            FOREACH term IN ARRAY word_queries LOOP
                subject_query := CASE WHEN subject_query IS NULL THEN term ELSE subject_query && term END;
                relaxed_query := CASE WHEN relaxed_query IS NULL THEN term ELSE relaxed_query || term END;
            END LOOP;
            -- Only ordinary lexical questions get the additional fallback.
            -- Leave identifiers, dated claims, unknown languages and E5 alone.
            IF qvec IS NULL AND at_day IS NULL AND fact_kind IS NULL THEN
                stem_config := CASE
                    WHEN p_query ~* '^\s*(how|what|when|where|why|which|who|whose|if|can|could|should|do|does|is|are)\M'
                        THEN 'pg_catalog.english'::regconfig
                    WHEN p_query ~* '^\s*(come|cosa|che|chi|quale|quali|quando|quanto|dove|perché|perche|posso|devo|se)\M'
                        THEN 'pg_catalog.italian'::regconfig
                END;
                IF stem_config IS NOT NULL THEN
                    SELECT array_agg(w) INTO stems
                    FROM unnest(tsvector_to_array(to_tsvector(stem_config,p_query))) w
                    WHERE length(w)>1 AND w <> ALL(ignored);
                    IF cardinality(stems)>=2 THEN
                        -- Only alphabetic prefixes from the parser enter tsquery syntax.
                        SELECT string_agg(left(w,4) || ':*', ' | ')::tsquery,
                               array_agg((left(w,4) || ':*')::tsquery)
                        INTO prefix_query,prefixes
                        FROM unnest(stems) w WHERE w ~ '^[a-z]{3,48}$';
                    END IF;
                END IF;
            END IF;
        END IF;
    END IF;
    -- Keep only keys and scalar scores in the materialized CTEs and sorts.
    -- The page text is needed for evidence and output, never for a cross-page tie.
    WITH eligible AS NOT MATERIALIZED (
        SELECT c.chunk_id,c.page_id,c.path,c.title,c.anchor,c.context,c.content_hash,c.terms AS indexed_terms,
               CASE WHEN rerank THEN to_tsvector('simple',c.title) END AS title_terms,
               coalesce(f.body,c.excerpt) AS excerpt,
               CASE WHEN f.body IS NULL THEN c.terms ELSE
                 setweight(to_tsvector('simple',c.title),'A') ||
                 setweight(to_tsvector('simple',f.body),'B') END AS terms,
               d.parsed->>'type' AS kind, f.fact
        FROM brain_index.chunks c
        JOIN brain_index.documents d ON d.path=c.path
        LEFT JOIN LATERAL (
          SELECT item AS fact, item->>'text' AS body
          FROM jsonb_array_elements(CASE WHEN at_day IS NOT NULL OR fact_kind IS NOT NULL
              THEN d.parsed->'facts' END) item
          WHERE item->>'anchor'=c.anchor AND strpos(c.excerpt,item->>'text')>0
            AND (fact_kind IS NULL OR item->>'kind'=fact_kind)
            AND (at_day IS NULL OR (item->>'start'<=at_day AND (item->>'end' IS NULL OR at_day<item->>'end')))
        ) f ON true
        WHERE c.generation=active.id AND (p_context IS NULL OR c.context=p_context)
          AND (include_index OR (c.path NOT LIKE '%/index.md' AND d.parsed->>'type' IS DISTINCT FROM 'index'))
          AND (project IS NULL OR d.parsed->'projects' ? project)
          AND (page_type IS NULL OR d.parsed->>'type'=page_type)
          AND (at_day IS NULL AND fact_kind IS NULL OR f.body IS NOT NULL)
    ), matches AS MATERIALIZED (
        SELECT e.chunk_id,e.page_id,e.content_hash,e.fact,
            e.terms @@ strict_query AS exact,
            CASE WHEN entity_name IS NOT NULL AND e.kind IN ('person','project')
                 AND e.terms @@ strict_query
                 AND (lower(btrim(e.title))=entity_name OR
                      (split_part(e.path,'/',-1)=entity_file AND
                       ((e.kind='person' AND e.path LIKE 'wiki/people/%') OR
                        (e.kind='project' AND e.path LIKE 'wiki/projects/%'))))
                 THEN 1 ELSE 0 END AS named_page,
            CASE WHEN e.terms @@ strict_query THEN ts_rank_cd(e.terms,strict_query) END AS strict_rank,
            CASE WHEN relaxed_query IS NOT NULL AND e.terms @@ relaxed_query THEN
                 0.45 * ts_rank_cd(e.terms,relaxed_query,32) +
                 least(0.54, 0.27 * (SELECT count(*) FROM unnest(words) w
                   WHERE length(w)>=6 AND EXISTS (
                      SELECT FROM unnest(tsvector_to_array(to_tsvector('simple',e.title))) t
                      WHERE left(t,6)=left(w,6)))) END AS bonus,
            CASE WHEN rerank AND cardinality(concepts)>0 THEN
                 (SELECT count(*) FROM unnest(concepts) v WHERE e.terms @@ v)
               ELSE 0 END AS hits,
            CASE WHEN rerank AND cardinality(concepts)>0 THEN
                 (SELECT count(*) FROM unnest(concepts) v WHERE e.title_terms @@ v)
               ELSE 0 END AS headline_hits,
            CASE WHEN relaxed_query IS NOT NULL AND e.terms @@ relaxed_query THEN
              (SELECT count(*) FROM unnest(word_queries) q WHERE e.terms @@ q)
            ELSE 0 END AS coverage
        FROM eligible e
        -- Ordinary lexical searches can use the existing GIN index before
        -- joining documents. Dated requests still match only selected facts.
        WHERE qvec IS NOT NULL OR at_day IS NOT NULL OR fact_kind IS NOT NULL
           OR e.indexed_terms @@ strict_query OR e.indexed_terms @@ relaxed_query
    ), strategy AS (
        SELECT NOT EXISTS (SELECT FROM matches WHERE exact) AND relaxed_query IS NOT NULL AS relaxed
    ), candidates AS MATERIALIZED (
        SELECT m.chunk_id,m.page_id,m.fact,m.hits,m.headline_hits,m.exact,m.named_page,
               CASE WHEN exact THEN strict_rank
                    WHEN relaxed AND coverage >= greatest(2,ceil(cardinality(words)*0.4))
                    THEN coverage + bonus END AS lex,
               CASE WHEN qvec IS NOT NULL THEN
                 (SELECT v.embedding <=> qvec FROM brain_index.vectors v
                   WHERE v.profile=active.profile AND v.content_hash=m.content_hash)
               END AS distance
        FROM matches m CROSS JOIN strategy
    ), stem_pool AS MATERIALIZED (
        -- Reuse the same visibility filters. Only re-tokenize a bounded shortlist
        -- when neither exact nor relaxed lexical retrieval produced a candidate.
        SELECT e.chunk_id,e.page_id,e.title,e.excerpt
        FROM eligible e
        WHERE prefix_query IS NOT NULL AND e.indexed_terms @@ prefix_query
          AND NOT EXISTS (SELECT FROM candidates WHERE lex IS NOT NULL)
          -- Skip expensive tokenization on a single common prefix. If a
          -- stem has no safe prefix, leave the check to full normalization.
          AND (cardinality(prefixes)<cardinality(stems) OR EXISTS (
              SELECT FROM unnest(prefixes) p WHERE e.indexed_terms @@ p OFFSET 1))
        ORDER BY ts_rank_cd(e.indexed_terms,prefix_query) DESC,e.chunk_id LIMIT 40
    ), normalized AS (
        SELECT p.chunk_id,p.page_id,
            (SELECT count(*) FROM unnest(tsvector_to_array(
                to_tsvector(stem_config,p.title || ' ' || p.excerpt))) w
             WHERE w=ANY(stems)) AS overlap_count
        FROM stem_pool p
    ), evidence AS (
        SELECT * FROM candidates WHERE lex IS NOT NULL OR distance IS NOT NULL
        UNION ALL
        SELECT chunk_id,page_id,NULL::jsonb,0,0,false,0,overlap_count,NULL::float8
        FROM normalized WHERE overlap_count >= greatest(2,ceil(cardinality(stems)*0.4))
    ), ranks AS (
        SELECT c.*, row_number() OVER (ORDER BY lex DESC NULLS LAST,chunk_id,fact->>'text') AS lr,
               row_number() OVER vector_order AS vr,
               -- Compare the nearest two eligible passages before grouping or limiting.
               -- A second close passage on the same page also makes us abstain.
               lead(distance) OVER vector_order AS next_distance
        FROM evidence c
        WINDOW vector_order AS (ORDER BY distance,chunk_id,fact->>'text')
    ), fused AS (
        SELECT r.*, (CASE WHEN rerank THEN
                        0.007 * least(hits,6) + 0.004 * least(headline_hits,4)
                        + CASE WHEN exact THEN 0.020 ELSE 0 END
                        + CASE WHEN cardinality(concepts)>=2 AND hits=cardinality(concepts) THEN 0.006 ELSE 0 END
                        + 0.007/(1+vr/10.0)
                      ELSE 0 END +
                     CASE WHEN lex IS NOT NULL THEN 1.0::float8/(60+lr) ELSE 0 END +
                     CASE WHEN distance IS NOT NULL AND (lex IS NULL OR vr<=greatest(40,4*p_limit)) THEN 1.0::float8/(60+vr) ELSE 0 END) AS score
        FROM ranks r
    ), chosen AS (
        -- Reuse the page sort. Only a second strict hit may supply the excerpt.
        SELECT f.*, row_number() OVER page_order AS seq,
               CASE WHEN prefer_prose THEN lead(CASE WHEN exact THEN chunk_id END) OVER page_order END AS alternate
        FROM fused f
        WINDOW page_order AS (PARTITION BY page_id ORDER BY score DESC,chunk_id,fact->>'text')
    ), finalist AS MATERIALIZED (
        SELECT * FROM chosen WHERE NOT grouped OR seq=1
        ORDER BY named_page DESC,score DESC,chunk_id,fact->>'text' LIMIT pool
    ), reviewed AS MATERIALIZED (
        SELECT f.*,c.path,c.title,c.anchor,c.context,
               coalesce(f.fact->>'text',c.excerpt) AS excerpt,d.parsed->>'type' AS kind,
               -- Only review a standalone dated copy with a single declared
               -- premise. Never infer lineage from titles or similar vectors.
               CASE WHEN p_expand AND grouped
                      AND (prefer_current OR at_day IS NOT NULL OR fact_kind IS NOT NULL)
                      AND d.parsed->'depends_on'->>0 IS NOT NULL
                      AND d.parsed->'depends_on'->1 IS NULL
                      AND d.parsed->'facts'->0->>'anchor'=c.anchor
                      AND d.parsed->'facts'->1 IS NULL
                      AND (f.fact IS NOT NULL OR (
                        strpos(c.excerpt,d.parsed->'facts'->0->>'text')>0 AND
                        replace(c.excerpt,d.parsed->'facts'->0->>'text','')
                            ~ '^(#{1,6} [^\n]*\n)?(\s*\[\^[^]]+\]: [^\n]*)*\s*$'))
                    THEN d.parsed->'depends_on'->>0 END AS premise,
               d.parsed->'facts'->0 AS copy_fact,
               -- Look only at the bounded finalists. A title alone cannot
               -- establish that a dated claim is about the requested subject.
               CASE WHEN prefer_current AND f.lex IS NOT NULL AND subject_query IS NOT NULL
                         AND d.parsed->'facts'->0 IS NOT NULL THEN (
                   SELECT CASE WHEN count(*)=1 THEN (jsonb_agg(item)->0) END
                   FROM jsonb_array_elements(d.parsed->'facts') item
                   WHERE item->>'anchor'=c.anchor AND strpos(c.excerpt,item->>'text')>0
                     AND to_tsvector('simple',item->>'text') @@ subject_query
               ) END AS claim
        FROM finalist f JOIN brain_index.chunks c ON c.generation=active.id AND c.chunk_id=f.chunk_id
        JOIN brain_index.documents d ON d.path=c.path
    ), targets AS MATERIALIZED (
        -- Keep the common case lazy. Resolve IDs and paths together once,
        -- without scanning toasted document bodies for each finalist.
        SELECT DISTINCT sc.page_id,sc.path,sc.context
        FROM brain_index.chunks sc
        WHERE sc.generation=active.id AND
              (sc.page_id=ANY(ARRAY(SELECT premise FROM reviewed WHERE premise IS NOT NULL))
               OR sc.path=ANY(ARRAY(SELECT premise FROM reviewed WHERE premise IS NOT NULL)))
    ), shortlist AS MATERIALIZED (
        SELECT r.* FROM reviewed r
        WHERE CASE WHEN premise IS NULL THEN true ELSE EXISTS (
            SELECT FROM targets t
            JOIN brain_index.documents src ON src.path=t.path
            WHERE (t.page_id=r.premise OR t.path=r.premise)
              AND NOT EXISTS (
                SELECT FROM jsonb_array_elements(src.parsed->'facts') prior
                WHERE t.context=r.context AND prior->>'kind'=r.copy_fact->>'kind'
                  AND prior->>'start'=r.copy_fact->>'start'
                  AND prior->>'end'<=coalesce(at_day,today_utc)
                  AND regexp_replace(prior->>'text', ',[0-9-]{10}\)', ',)')=r.copy_fact->>'text'
                  AND 1=(SELECT count(*) FROM jsonb_array_elements(src.parsed->'facts') sibling
                         WHERE sibling->>'anchor'=prior->>'anchor')
                  AND EXISTS (
                    SELECT FROM jsonb_array_elements(src.parsed->'facts') successor
                    WHERE successor->>'supersedes'=prior->>'anchor'
                      AND successor->>'kind'=prior->>'kind'
                      AND successor->>'start'=prior->>'end')
              ))
            END
    ), diverse AS (
        -- Keep the best source for text-equivalent passages. Passage mode
        -- and explicit lexical/temporal requests retain all their evidence.
        SELECT s.*, row_number() OVER (PARTITION BY context,md5(regexp_replace(lower(excerpt), '\[\^[^]]+\]|[[:space:][:punct:]]+', '', 'g'))
                                      ORDER BY named_page DESC,score DESC,chunk_id,excerpt) AS copy_no,
               max(hits) OVER () AS best_hits, max(score) OVER () AS best_score
        FROM shortlist s
    ), adjusted AS (
        -- Prefer a current claim only over a subject match of the same kind
        -- and scope whose validity ends precisely when the current one starts.
        -- Add priority after computing the diversity thresholds from ordinary scores.
        -- The bonus exceeds the maximum fused score and is shared by homonyms.
        SELECT s.*, 0.15::float8 * named_page + CASE WHEN claim->>'start'<=today_utc
                         AND (claim->>'end' IS NULL OR claim->>'end'>today_utc)
            THEN greatest(score, (SELECT max(old.score) FROM shortlist old
                    WHERE old.context=s.context AND old.claim->>'kind'=s.claim->>'kind'
                      AND old.claim->>'end'=s.claim->>'start') + 1e-10)
            ELSE score END AS final_score
        FROM diverse s
    ), winners AS (
        SELECT * FROM adjusted
        WHERE NOT rerank OR NOT grouped OR
          (copy_no=1 AND (exact OR vr<=2 OR best_hits<2 OR hits>=greatest(1,best_hits-2)
                          OR score>=0.62*best_score))
        ORDER BY final_score DESC,chunk_id,excerpt LIMIT p_limit
    )
    SELECT jsonb_build_object('wiki_sha',active.wiki_sha,
        'relaxed',(SELECT relaxed FROM strategy),
        'metadata_ready',active.chunker='okf-heading-v4-1100',
        'results',coalesce(jsonb_agg(jsonb_strip_nulls(jsonb_build_object(
            'path',path,'title',title,'anchor',coalesce(alt.anchor,w.anchor),
            'excerpt',coalesce(alt.excerpt,w.excerpt),'context',context,
            -- A private signal for the gateway. Never attach the score of a link
            -- list to a substituted excerpt or calibrate a different encoder with it.
            'topic_support', CASE WHEN rerank AND grouped AND NOT include_index AND p_limit>=3
                  AND p_profile='e5-v2:intfloat/multilingual-e5-small@fd1525a9fd15316a2d503bf26ab031a61d056e98:384:l2:windowed:single-item'
                  AND at_day IS NULL AND fact_kind IS NULL AND w.vr=1
                  AND w.distance<=0.15 AND w.next_distance-w.distance>=0.01
                  AND alt.anchor IS NULL AND w.excerpt !~ link_list
                THEN true END,
            'type',kind,'wiki_sha',active.wiki_sha,'score',final_score,'fact',fact-'text'-'anchor'
        )) ORDER BY final_score DESC,chunk_id,w.excerpt),'[]'::jsonb)) INTO answer
    FROM winners w
    -- Keep scores and page order intact. Only inspect the returned link lists.
    LEFT JOIN LATERAL (
        SELECT c.anchor,c.excerpt FROM brain_index.chunks c
        WHERE c.generation=active.id AND c.chunk_id=w.alternate AND c.path=w.path AND c.context=w.context
          AND c.anchor NOT IN ('pagine-collegate','related-pages')
          AND c.excerpt !~ link_list
          AND w.anchor IN ('pagine-collegate','related-pages')
          AND w.excerpt ~ link_list
        LIMIT 1
    ) alt ON true;
    RETURN answer;
END
$recall$;
REVOKE ALL ON FUNCTION brain_index.rank_passages(text,text,integer,text,text,text,jsonb,boolean) FROM PUBLIC;
DO $grant$
BEGIN
    IF EXISTS (SELECT FROM pg_roles WHERE rolname='brain_indexer') THEN
        GRANT EXECUTE ON FUNCTION brain_index.rank_passages(text,text,integer,text,text,text,jsonb,boolean) TO brain_indexer;
    END IF;
END
$grant$;

-- Add citations only to complete passages after the ranker has applied all filters.
-- The evaluation role can use this same projection on its read-only snapshot.
CREATE OR REPLACE FUNCTION brain_index.cited_results(ranked jsonb, filters jsonb)
RETURNS jsonb LANGUAGE sql STABLE SECURITY INVOKER
SET search_path = pg_catalog, pg_temp
AS $citations$
    SELECT CASE WHEN ranked->>'metadata_ready'='true'
        AND coalesce(filters->>'group_by','page')='page'
        AND NOT coalesce((filters->>'include_indexes')::boolean,false)
        AND filters->>'valid_at' IS NULL AND filters->>'kind' IS NULL
    THEN jsonb_set(ranked,'{results}',coalesce((
        SELECT jsonb_agg(CASE WHEN pos<=3 AND NOT item ? 'fact' THEN
            item || coalesce((
                SELECT jsonb_build_object('direct_refs', jsonb_agg(jsonb_build_object(
                    'key',d.parsed->'sources'->((pin->>0)::integer),
                    'resource',d.parsed->'sources'->((pin->>1)::integer)) ORDER BY pin))
                FROM brain_index.documents d
                CROSS JOIN LATERAL jsonb_array_elements(d.parsed->'answer_pins') AS p(pin)
                WHERE d.path=item->>'path' AND d.parsed#>>'{parts,0,text}'=item->>'excerpt'
                  AND jsonb_array_length(d.parsed->'parts')=1
                HAVING count(*) BETWEEN 1 AND 2
            ),'{}'::jsonb) ELSE item END ORDER BY pos)
        FROM jsonb_array_elements(ranked->'results') WITH ORDINALITY AS r(item,pos)
    ),'[]'::jsonb)) ELSE ranked END
$citations$;
REVOKE ALL ON FUNCTION brain_index.cited_results(jsonb,jsonb) FROM PUBLIC;
DO $grant$
BEGIN
    IF EXISTS (SELECT FROM pg_roles WHERE rolname='brain_indexer') THEN
        GRANT EXECUTE ON FUNCTION brain_index.cited_results(jsonb,jsonb) TO brain_indexer;
    END IF;
END
$grant$;

CREATE OR REPLACE FUNCTION public.brain_recall(
    p_query text, p_embedding text, p_limit integer, p_context text,
    p_forget_hash text, p_profile text, p_filters jsonb
) RETURNS jsonb
LANGUAGE sql STABLE SECURITY DEFINER
SET search_path = pg_catalog, extensions, public, pg_temp
AS $wrapper$
    SELECT brain_index.cited_results(brain_index.rank_passages($1,$2,$3,$4,$5,$6,$7,true),$7)
$wrapper$;


CREATE OR REPLACE FUNCTION public.brain_context(
    p_path text, p_sha text, p_forget_hash text, p_limit integer
) RETURNS jsonb
LANGUAGE plpgsql STABLE SECURITY DEFINER
SET search_path = pg_catalog, extensions, public, pg_temp
AS $context$
DECLARE
    active brain_index.generations%ROWTYPE;
    seed jsonb;
    scope_name text;
    result jsonb;
BEGIN
    IF p_limit IS NULL OR p_limit NOT BETWEEN 1 AND 20 THEN RAISE EXCEPTION 'Invalid limit'; END IF;
    SELECT g.* INTO active FROM brain_index.state s
      JOIN brain_index.generations g ON g.id=s.generation WHERE s.singleton;
    IF NOT FOUND OR active.forget_hash IS DISTINCT FROM p_forget_hash THEN
        RAISE EXCEPTION 'Wiki index reconciliation required' USING ERRCODE='55000';
    END IF;
    IF p_sha IS DISTINCT FROM active.wiki_sha OR active.chunker <> 'okf-heading-v4-1100' THEN
        RETURN jsonb_build_object('state','revision_mismatch','wiki_sha',active.wiki_sha);
    END IF;
    SELECT d.parsed, c.context INTO seed,scope_name FROM brain_index.documents d
      JOIN brain_index.chunks c ON c.path=d.path AND c.generation=active.id
      WHERE d.path=p_path AND d.path NOT LIKE '%/index.md' AND d.parsed->>'type' IS DISTINCT FROM 'index'
      LIMIT 1;
    IF NOT FOUND THEN RETURN jsonb_build_object('state','missing'); END IF;
    WITH pages AS (
        SELECT DISTINCT c.path, c.title, c.page_id FROM brain_index.chunks c
        WHERE c.generation=active.id AND c.context=scope_name AND c.path<>p_path AND c.path NOT LIKE '%/index.md'
    ), edges AS (
        SELECT p.*, CASE
          WHEN seed->'depends_on' ?| ARRAY[p.page_id,p.path] THEN 'depends_on'
          WHEN d.parsed->'depends_on' ?| ARRAY[seed->>'id',p_path] THEN 'required_by'
          WHEN rel.forward IS NOT NULL THEN 'links_to'
          WHEN rel.backward IS NOT NULL THEN 'linked_from'
          WHEN seed->'links' ? p.path THEN 'links_to'
          WHEN d.parsed->'links' ? p_path THEN 'linked_from'
          WHEN d.parsed->'projects' ?| ARRAY(SELECT jsonb_array_elements_text(seed->'projects'))
            AND overlap.n>0 THEN 'shared_topic'
        END AS reason, overlap.n, coalesce(rel.forward,rel.backward) AS relation
        FROM pages p JOIN brain_index.documents d ON p.path=d.path
        CROSS JOIN LATERAL (
            SELECT seed->'relations'->>p.page_id AS forward,
                   d.parsed->'relations'->>(seed->>'id') AS backward
        ) rel
        CROSS JOIN LATERAL (
            SELECT count(*) n FROM unnest(tsvector_to_array(to_tsvector('simple',seed->>'title'))) w
            WHERE length(w)>2 AND NOT (seed->'projects' ? w)
              AND w NOT IN ('con','del','della','per','and','the','for')
              AND to_tsvector('simple',p.title) @@ plainto_tsquery('simple',w)
        ) overlap WHERE d.parsed->>'type' IS DISTINCT FROM 'index'
    ), top_edges AS (
        SELECT * FROM edges WHERE reason IS NOT NULL ORDER BY (reason='shared_topic'), n DESC,path LIMIT p_limit
    )
    SELECT jsonb_build_object('state','ready','wiki_sha',active.wiki_sha,'related',
        coalesce(jsonb_agg(jsonb_strip_nulls(jsonb_build_object('path',path,'title',title,'reason',reason,
            'relation',CASE WHEN reason IN ('links_to','linked_from') THEN relation END))
            ORDER BY (reason='shared_topic'),n DESC,path),'[]'::jsonb)) INTO result FROM top_edges;
    RETURN result;
END
$context$;

DO $permissions$
DECLARE
    f regprocedure;
    role_name text;
BEGIN
    FOREACH f IN ARRAY ARRAY['public.brain_recall(text,text,integer,text,text,text,jsonb)'::regprocedure,
                              'public.brain_context(text,text,text,integer)'::regprocedure] LOOP
        EXECUTE format('REVOKE ALL ON FUNCTION %s FROM PUBLIC',f);
        FOREACH role_name IN ARRAY ARRAY['anon','authenticated','brain_reader','service_role'] LOOP
            IF EXISTS (SELECT FROM pg_roles WHERE rolname=role_name) THEN
                IF role_name IN ('brain_reader','service_role') THEN
                    EXECUTE format('GRANT EXECUTE ON FUNCTION %s TO %I',f,role_name);
                ELSE
                    EXECUTE format('REVOKE ALL ON FUNCTION %s FROM %I',f,role_name);
                END IF;
            END IF;
        END LOOP;
    END LOOP;
END
$permissions$;
NOTIFY pgrst, 'reload schema';
