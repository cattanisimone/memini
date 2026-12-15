-- Synthetic retrieval regressions for a disposable database with schema.sql installed.
-- Execute in an isolated transaction. Existing generations must not be present.
SET LOCAL search_path=pg_catalog,extensions,public,brain_index;
INSERT INTO generations VALUES ('g',repeat('a',40),'e5','okf-heading-v4-1100','policy');
INSERT INTO state VALUES(true,'g');
INSERT INTO vectors VALUES ('e5','h',array_fill(1.0,ARRAY[384])::vector);
INSERT INTO documents VALUES
 ('wiki/a.md','1','{"id":"a","title":"Lunar report","projects":["lunar"],"type":"project","links":["wiki/b.md","wiki/c.md"],"facts":[{"text":"Lunar daily [^s]","anchor":"plan","kind":"decision","start":"2025-01-01","end":"2025-02-01"}]}'),
 ('wiki/b.md','2','{"id":"b","title":"Lunar status","type":"todo","projects":["lunar"]}'),
 ('wiki/c.md','3','{"id":"c","title":"Lunar","type":"concept"}'),
 ('wiki/index.md','4','{"id":"i","type":"index"}');
INSERT INTO chunks(generation,chunk_id,page_id,path,anchor,title,excerpt,context,profile,content_hash)
VALUES ('g','a1','a','wiki/a.md','plan','Lunar report','Lunar daily [^s]','work','e5','h'),
       ('g','a2','a','wiki/a.md','other','Lunar report','Lunar notes','work','e5','h'),
       ('g','b','b','wiki/b.md','status','Lunar status','Lunar report approved','work','e5','h'),
       ('g','c','c','wiki/c.md','plan','Lunar','Other','home','e5','h'),
       ('g','i','i','wiki/index.md','list','Lunar','Lunar Lunar Lunar','work','e5','h');
DO $test$
DECLARE r jsonb;
BEGIN
    r := brain_recall('Come posso vedere il report Lunar?',null,10,'work','policy',null,'{}');
    ASSERT (r->>'relaxed')::boolean AND jsonb_array_length(r->'results')=2;
    r := brain_recall('Lunar report',null,10,'work','policy',null,'{"group_by":"passage"}');
    ASSERT NOT (r->>'relaxed')::boolean AND jsonb_array_length(r->'results')=3;
    r := brain_recall('Lunar',null,10,'work','policy',null,'{"include_indexes":true}');
    ASSERT jsonb_array_length(r->'results')=3;
    r := brain_recall('Lunar',null,10,null,'policy',null,'{"type":"todo","project":"lunar"}');
    ASSERT r#>>'{results,0,path}'='wiki/b.md' AND jsonb_array_length(r->'results')=1;
    r := brain_recall('Lunar',null,10,'work','policy',null,'{"valid_at":"2025-01-01","kind":"decision"}');
    ASSERT r#>>'{results,0,fact,start}'='2025-01-01' AND jsonb_array_length(r->'results')=1;
    ASSERT brain_recall('Lunar',null,10,null,'policy',null,'{"valid_at":"2025-02-01"}')->'results'='[]'::jsonb;
    ASSERT brain_recall('Lunar report X3.1',null,10,null,'policy',null,'{}')->'results'='[]'::jsonb;
    ASSERT brain_recall('"Lunar report unavailable"',null,10,null,'policy',null,'{}')->'results'='[]'::jsonb;
    r := brain_recall('Moon',array_fill(1.0,ARRAY[384])::vector::text,10,'work','policy','e5','{}');
    ASSERT jsonb_array_length(r->'results')=2;
    r := brain_context('wiki/a.md',repeat('a',40),'policy',10);
    ASSERT r#>>'{related,0,path}'='wiki/b.md' AND jsonb_array_length(r->'related')=1;
    ASSERT brain_context('wiki/c.md','old','policy',10)->>'state'='revision_mismatch';
    ASSERT brain_context('wiki/gone.md',repeat('a',40),'policy',10)->>'state'='missing';
    BEGIN
        PERFORM brain_recall('Lunar',null,10,null,'old',null,'{}');
        RAISE EXCEPTION 'Stale policy accepted';
    EXCEPTION WHEN SQLSTATE '55000' THEN NULL;
    END;
    BEGIN
        PERFORM brain_context('wiki/a.md',repeat('a',40),'old',10);
        RAISE EXCEPTION 'Stale policy accepted';
    EXCEPTION WHEN SQLSTATE '55000' THEN NULL;
    END;
END
$test$;

-- Identical vectors make a distractor win by chunk id. Title and concept
-- agreement must recover the relevant page without changing lexical mode.
INSERT INTO documents VALUES
 ('wiki/z.md','z','{"id":"z","title":"Smistamento della posta","type":"project"}'),
 ('wiki/zz.md','zz','{"id":"zz","title":"Copy","type":"project"}');
INSERT INTO chunks(generation,chunk_id,page_id,path,anchor,title,excerpt,context,profile,content_hash)
VALUES ('g','z','z','wiki/z.md','mail','Smistamento della posta','Archiviazione automatica dei messaggi','work','e5','h'),
       ('g','zz','zz','wiki/zz.md','mail','Copy','Archiviazione automatica dei messaggi','work','e5','h');
DO $paired$
DECLARE v text := array_fill(1.0,ARRAY[384])::vector::text;
        q text := 'clasificación automática del correo';
        r jsonb;
BEGIN
    ASSERT rank_passages(q,v,5,'work','policy','e5','{}',false)#>>'{results,0,path}'='wiki/a.md';
    r := brain_recall(q,v,5,'work','policy','e5','{}');
    ASSERT r#>>'{results,0,path}'='wiki/z.md';
    -- Two aligned concepts remove the weak tail, retaining the leading vector hit.
    ASSERT jsonb_array_length(r->'results')=2 AND r#>>'{results,1,path}'='wiki/a.md';
    -- A single aligned concept keeps weak candidates but collapses identical copies.
    ASSERT jsonb_array_length(brain_recall('correo',v,5,'work','policy','e5','{}')->'results')=3;
    ASSERT brain_recall(q,NULL,5,'work','policy',NULL,'{}')->'results'='[]'::jsonb;
    ASSERT jsonb_array_length(brain_recall(q,v,5,'work','policy','e5','{"group_by":"passage"}')->'results')=5;
END
$paired$;

-- Acronyms, translated feature requests and reviewer noise.
INSERT INTO documents VALUES
 ('wiki/ui.md','ui','{"id":"ui","type":"project"}'),
 ('wiki/audit.md','audit','{"id":"audit","type":"project"}');
INSERT INTO chunks(generation,chunk_id,page_id,path,anchor,title,excerpt,context,profile,content_hash)
VALUES ('g','p1','audit','wiki/audit.md','run','GitHub Aurora','Revisione del rilascio','ui','e5','h'),
       ('g','p2','ui','wiki/ui.md','pr','GitHub Aurora interfaccia','UX di My PR e review','ui','e5','h');
DO $ui$
BEGIN
    ASSERT brain_recall('funciones de la extensión de GitHub para revisar pull requests',
        array_fill(1.0,ARRAY[384])::vector::text,5,'ui','policy','e5','{}')#>>'{results,0,path}'='wiki/ui.md';
END
$ui$;

-- A topic link works without a shared project or title. Inverse lookup retains
-- the recorded direction. Same-scope isolation and navigation exclusions apply.
DO $topics$
DECLARE r jsonb;
BEGIN
    UPDATE documents SET parsed=(parsed-'links'-'projects') ||
      '{"relations":{"b":"instance_of","c":"part_of","i":"related_to","gone":"related_to"}}'::jsonb
      WHERE path='wiki/a.md';
    r := brain_context('wiki/a.md',repeat('a',40),'policy',10);
    ASSERT jsonb_array_length(r->'related')=1 AND r#>>'{related,0,path}'='wiki/b.md';
    ASSERT r#>>'{related,0,reason}'='links_to' AND r#>>'{related,0,relation}'='instance_of';
    r := brain_context('wiki/b.md',repeat('a',40),'policy',10);
    ASSERT r#>>'{related,0,reason}'='linked_from' AND r#>>'{related,0,relation}'='instance_of';
    ASSERT brain_context('wiki/c.md',repeat('a',40),'policy',10)->'related'='[]'::jsonb;
END
$topics$;

-- One ambiguous translated term must not displace a better vector.
INSERT INTO documents VALUES
 ('wiki/tower.md','i1','{"id":"tower","title":"Antenna","type":"concept"}'),
 ('wiki/shelf.md','i2','{"id":"shelf","title":"Storage","type":"concept"}');
INSERT INTO vectors VALUES ('e5','far',array_fill(-1.0,ARRAY[384])::vector);
INSERT INTO chunks(generation,chunk_id,page_id,path,anchor,title,excerpt,context,profile,content_hash)
VALUES ('g','tower','tower','wiki/tower.md','station','Antenna','Spare antenna at the station','polar','e5','h'),
       ('g','shelf','shelf','wiki/shelf.md','archive','Storage','Cold storage for samples','polar','e5','far');
DO $ambiguous$
DECLARE v text := array_fill(1.0,ARRAY[384])::vector::text;
BEGIN
    ASSERT brain_recall('¿Dónde se guarda la antena de repuesto?',v,5,'polar','policy','e5','{}')
      #>>'{results,0,path}'='wiki/tower.md';
    -- A short keyword still benefits from the existing cross-language alias.
    ASSERT brain_recall('guarda',v,5,'polar','policy','e5','{}')
      #>>'{results,0,path}'='wiki/shelf.md';
END
$ambiguous$;
