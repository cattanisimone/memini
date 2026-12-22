import json
from pathlib import Path
import runpy

import httpx


def test_stress_marks_every_call_and_never_exports_content(capsys):
    run = runpy.run_path(str(Path(__file__).parents[1] / "scripts/retrieval_stress.py"))
    seen = []

    def respond(request):
        event = json.loads(request.content)
        seen.append(event["params"]["_meta"]["memini.dev/diagnostic"])
        if event["id"] == 2:
            return httpx.Response(503)
        text = json.dumps({"mode": ["hybrid", "lexical"][event["id"]], "results": ["private"]})
        return httpx.Response(200, json={"result": {"content": [{"text": text}]}})

    with httpx.Client(transport=httpx.MockTransport(respond)) as client:
        result = run["measure"](client, "https://example.test/mcp", 3, 2)
    assert seen == [True] * 3 and result["benchmark"] == "stress"
    assert result["outcomes"] == {"hybrid": 1, "lexical": 1, "error": 1}
    assert "private" not in repr(result) and not capsys.readouterr().out


def test_fallback_totals_replace_overlapping_hours(tmp_path):
    from secondbrain.control_usage import collect, report, FILENAME, HOUR, OUTCOMES
    end = HOUR * 500000
    row = dict(hour_start=end-HOUR, invocations=50, e5=8, mcp=42, mcp_errors=1, embeds=5,
               embed_timed=4, embed_ms=1960, http_bytes=900, mcp_bytes=510, e5_bytes=52,
               unknown_size=10, query="never persist")
    row.update({"search_" + key: 0 for key in OUTCOMES})

    def get(path, body=None):
        if body:
            return [dict(database_bytes=177000000, model_bytes=101000000, search_bytes=49000000)]
        return {"result": [row]}

    for ok in (0, 5, 6, 6):
        row.update(search_ok=ok, search_timeout=int(ok > 0))
        data, errors = collect(tmp_path, end + 900, get)
        assert not errors and "never persist" not in repr(data)
        path = tmp_path / FILENAME
        path.write_text(json.dumps(data))
        usage, _ = report(path, end + 1000)
        if ok:
            outcomes = usage["edge"]["outcomes"]
            assert outcomes["ok"] == ok and sum(outcomes.values()) == ok + 1
        else:
            assert "outcomes" not in usage["edge"]
