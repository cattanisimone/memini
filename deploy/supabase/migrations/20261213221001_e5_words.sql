-- Immutable public checkpoint data, separate from the Wiki and its access policies.
-- Only the gateway reader can retrieve a bounded set of vocabulary rows.
CREATE SCHEMA brain_model;
REVOKE ALL ON SCHEMA brain_model FROM PUBLIC, anon, authenticated, brain_reader, brain_indexer;
CREATE TABLE brain_model.e5_fd1525 (
    block_id integer PRIMARY KEY CHECK (block_id BETWEEN 0 AND 976),
    payload bytea NOT NULL CHECK (octet_length(payload) =
        CASE WHEN block_id=976 THEN 181*388 ELSE 256*388 END)
);
ALTER TABLE brain_model.e5_fd1525 ALTER COLUMN payload SET STORAGE EXTERNAL;
ALTER TABLE brain_model.e5_fd1525 ENABLE ROW LEVEL SECURITY;
REVOKE ALL ON TABLE brain_model.e5_fd1525 FROM PUBLIC, anon, authenticated, brain_reader, brain_indexer;

CREATE FUNCTION public.brain_e5_words(p_ids integer[]) RETURNS jsonb
LANGUAGE plpgsql STABLE SECURITY DEFINER SET search_path = pg_catalog, pg_temp
AS $function$
DECLARE
    words jsonb;
BEGIN
    IF coalesce(cardinality(p_ids),0) NOT BETWEEN 1 AND 64 OR
       EXISTS (SELECT FROM unnest(p_ids) id WHERE id IS NULL OR id NOT BETWEEN 0 AND 250001) THEN
        RAISE EXCEPTION 'Invalid token batch' USING ERRCODE='22023';
    END IF;
    SELECT jsonb_agg(encode(substr(b.payload, 1 + (t.id % 256)*388, 388),'base64') ORDER BY t.i)
      INTO words FROM unnest(p_ids) WITH ORDINALITY t(id,i)
      JOIN brain_model.e5_fd1525 b ON b.block_id=t.id/256;
    IF jsonb_array_length(words) IS DISTINCT FROM cardinality(p_ids) THEN
        RAISE EXCEPTION 'Model data unavailable' USING ERRCODE='55000';
    END IF;
    RETURN words;
END
$function$;
REVOKE ALL ON FUNCTION public.brain_e5_words(integer[]) FROM PUBLIC, anon, authenticated, brain_indexer;
GRANT EXECUTE ON FUNCTION public.brain_e5_words(integer[]) TO brain_reader;
NOTIFY pgrst, 'reload schema';
