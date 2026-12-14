"""One fixed synthetic probe. The short-lived random proof never accepts custom input."""
import base64
import hashlib
import json
from pathlib import Path
import secrets
import sys
import time
from urllib.request import build_opener, Request, HTTPRedirectHandler
from urllib.error import HTTPError, URLError


class NoRedirect(HTTPRedirectHandler):
    def redirect_request(self, *args):
        return None


def prepare(out, work):
    proof = secrets.token_hex(32)
    (work / "probe").write_text(proof)
    (out / "check.json").write_text(json.dumps({
        "digest": base64.b64encode(hashlib.sha256(proof.encode()).digest()).decode(),
        "until": int(time.time()+900)*1000,
    }))
    total = sum(p.stat().st_size for p in out.iterdir())
    if total > 19_500_000:
        raise RuntimeError("Model exceeds the local bundling budget")
    print(f"Static asset size: {total} bytes")


def probe(url, work):
    import numpy as np
    reference = np.array(json.loads(Path(__file__).with_name("reference.json").read_text()))
    opener = build_opener(NoRedirect)
    request = Request(url+"/probe",data=(work/"probe").read_bytes(),
                      headers={"Content-Type":"text/plain"})
    successful = 0
    for attempt in range(5):
        start = time.monotonic()
        try:
            with opener.open(request,timeout=12) as res:
                payload = json.load(res)
        except (HTTPError, URLError, TimeoutError) as exc:
            print("Probe HTTP status",getattr(exc, "code", "unavailable"),flush=True)
            time.sleep(4)
            continue
        vector = np.array(payload["embedding"])
        similarity = float(vector @ reference)
        if vector.shape != (384,) or not similarity >= .995 or not abs(np.linalg.norm(vector)-1)<1e-4:
            raise RuntimeError("Embedding differs from pinned E5 reference")
        print(f"Hosted E5 cosine={similarity:.6f}, HTTP time={time.monotonic()-start:.3f}s",flush=True)
        successful += 1
        if successful == 2:
            return
    raise RuntimeError("Hosted E5 did not verify twice. Keep the previous gateway.")


if __name__=="__main__":
    if sys.argv[1]=="prepare":
        prepare(Path(sys.argv[2]),Path(sys.argv[3]))
    else:
        probe(sys.argv[2],Path(sys.argv[3]))
