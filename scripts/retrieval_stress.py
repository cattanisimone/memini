"""Explicit, bounded MCP load test. Never writes quality scores or prints search content."""
import argparse
from collections import Counter
from concurrent.futures import ThreadPoolExecutor
import json
from math import ceil
import os
from time import perf_counter
from urllib.parse import urlsplit

import httpx

QUESTIONS = ("Where is the weather station?", "Come si calibra la boa?",
             "Onde fica o laboratório?", "Quién revisa el sensor de viento?")


def measure(client, url, requests, concurrency):
    def call(i):
        start = perf_counter()
        payload = {"jsonrpc": "2.0", "id": i, "method": "tools/call",
                   "params": {"name": "search", "_meta": {"memini.dev/diagnostic": True},
                              "arguments": {"query": QUESTIONS[i % len(QUESTIONS)],
                                            "filters": {"mode": "hybrid", "limit": 1}}}}
        mode = "error"
        try:
            response = client.post(url, json=payload)
            if response.status_code == 200:
                result = response.json()["result"]
                if not result.get("isError"):
                    data = json.loads(result["content"][0]["text"])
                    if data.get("mode") in ("lexical", "hybrid"):
                        mode = data["mode"]
        except (httpx.HTTPError, ValueError, KeyError, TypeError, IndexError, AttributeError):
            pass
        return mode, (perf_counter() - start) * 1000

    with ThreadPoolExecutor(max_workers=concurrency) as pool:
        samples = list(pool.map(call, range(requests)))
    times = sorted(t for _, t in samples)
    return dict(benchmark="stress", requests=requests, concurrency=concurrency,
                outcomes=dict(Counter(m for m, _ in samples)),
                p50_ms=round(times[ceil(.5 * requests) - 1], 1),
                p95_ms=round(times[ceil(.95 * requests) - 1], 1))


if __name__ == "__main__":
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--requests", type=int, default=20)
    parser.add_argument("--concurrency", type=int, choices=range(1, 5), default=2)
    args = parser.parse_args()
    url = os.environ.get("MCP_TEST_URL", "")
    target = urlsplit(url)
    token = os.environ.get("MCP_TEST_TOKEN")
    if (not 1 <= args.requests <= 100 or not token or not target.hostname or target.username
            or target.query or target.fragment or target.scheme != "https"):
        parser.error("Use a trusted HTTPS MCP_TEST_URL, MCP_TEST_TOKEN and 1–100 requests.")
    with httpx.Client(headers={"Authorization": "Bearer " + token,
                               "Accept": "application/json, text/event-stream"},
                      follow_redirects=False, timeout=15) as client:
        summary = measure(client, url, args.requests, args.concurrency)
    print(json.dumps(summary))
    raise SystemExit(int("error" in summary["outcomes"]))
