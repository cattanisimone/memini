"""Install immutable vocabulary blocks through a private administrative connection."""
import hashlib
import os
from pathlib import Path
import sys
import psycopg

DIGEST = "76c51cb0aeab9a215127ee861b0f1fe9c8dd1be6b7d10546261726e9d460bf2d"


def install(conn, words):
    if hashlib.sha256(words).hexdigest() != DIGEST:
        raise ValueError("Invalid vocabulary matrix")
    with conn.cursor() as cur:
        cur.execute("SET LOCAL statement_timeout='90s'")
        cur.execute("SELECT pg_advisory_xact_lock(hashtext('e5-fd1525'))")
        cur.execute("SELECT count(*) FROM brain_model.e5_fd1525")
        count = cur.fetchone()[0]
        if count == 0:
            with cur.copy("COPY brain_model.e5_fd1525(block_id,payload) FROM STDIN (FORMAT BINARY)") as copy:
                copy.set_types(["int4","bytea"])
                for i in range(0,len(words),256*388):
                    copy.write_row((i//(256*388),words[i:i+256*388]))
            print("Loaded E5 vocabulary blocks")
        elif count != 977:
            raise RuntimeError("Unexpected partial model, stopping without replacing data")
        cur.execute("SELECT octet_length(payload) FROM brain_model.e5_fd1525 WHERE block_id=976")
        if cur.fetchone()[0]!=181*388:
            raise RuntimeError("Missing model tail")
        cur.execute("SET LOCAL ROLE brain_reader")
        cur.execute("SELECT public.brain_e5_words(ARRAY[0,256,2,250001])")
        import base64
        if [base64.b64decode(v) for v in cur.fetchone()[0]] != [words[i*388:i*388+388] for i in [0,256,2,250001]]:
            raise RuntimeError("Incorrect vocabulary lookup")
        print("Verified E5 lookup as reader")


if __name__=="__main__":
    # Use a private libpq service or a dedicated environment variable.
    with psycopg.connect(os.environ["MEMINI_MODEL_DATABASE_URL"], connect_timeout=20,
                         sslmode="verify-full") as db:
        install(db, Path(sys.argv[1]).read_bytes())
