"""Chromium smoke test using only synthetic control-room responses."""

import json
import os
import socket
import struct
import re
import subprocess
import sys
import tempfile
import time
from pathlib import Path
from urllib.parse import urlsplit, parse_qs
from urllib.error import HTTPError
from urllib.request import Request, urlopen

from playwright.sync_api import expect, sync_playwright
from secondbrain.control_relational import build_map, options as relational_options


# Other local previews may already be listening on a well-known port.
with socket.socket() as probe:
    probe.bind(("127.0.0.1", int(os.getenv("MEMINI_BROWSER_TEST_PORT", "0"))))
    PORT = probe.getsockname()[1]
ORIGIN = f"http://127.0.0.1:{PORT}"
REVISION = "ab123cd4567890ab123cd4567890ab123cd45678"
RAW = "de456fa7890123de456fa7890123de456fa78901"
STAMP = "2026-03-16T14:19:00Z"
GRAFANA = "https://grafana.example.test/d/secondbrain-overview"


def wiki_page(node_id, title, *, kind="page", page_type="decision"):
    return {
        "id": node_id,
        "title": title,
        "kind": kind,
        "type": page_type,
        "ctx": "work",
        "path": f"wiki/{node_id}.md",
        "repo": "smoke-wiki",
        "rev": REVISION,
        "pid": node_id,
        "age": 1,
        "when": "2026-03-16",
        "author": "hand",
        "desc": "Synthetic page excerpt",
    }


GRAPH = {
    "revision": REVISION,
    "nodes": [
        wiki_page("wiki-index", "Synthetic index", kind="hub", page_type="index"),
        {**wiki_page("test-page", "Synthetic decision <img src=\"https://invalid.example/smoke.png\">"),
         "relations": {"test-link": "instance_of"}},
        wiki_page("test-link", "Synthetic dependency", page_type="concept"),
    ],
    "edges": [
        ["wiki-index", "test-page", "nav"],
        ["test-page", "test-link", "links"],
    ],
}


HOUR_NOW = int(time.time() // 3600) * 3600
STATUS = {
    "monitoring": {"costs": True, "cloud": True},
    "quality": [{"sha": "a"*40, "suite": "b"*12, "ranker": "c"*12, "elapsed": 125, "at": HOUR_NOW, "missing": 0, "improved": 20,
                 "passages": {"n": 6, "marked": 5, "simple": 2, "missing": 1, "suite": "d"*12,
                              "short": {"page": [4,5], "markers": [3,4], "cited": [2,3], "strict": [1,2]},
                              "page": [3,5], "markers": [2,4], "cited": [1,3], "strict": [0,1]},
                 "regressed": 8, "negative": [4,4], "temporal": [8,8], "dated": 17, "facts": 19,
                 "pages": 1151, "groups": {
                     mode: {k: {"n": 25*m, "first": 10*m, "five": hits*m, "mrr": 0.54}
                            for k,m in (("all",4),("it",1),("en",1),("es",1),("pt",1))}
                     for mode,hits in (("lexical",12),("baseline",16),("hybrid",20))}}],
    "supabase": {"model":101400000,"hours":22,"invocations":1500,"e5":15,
                 "http_bytes":2100000,"index_bytes":1400000,"unknown_size":47,
                 "searchBytes":49400000,"trend":{"bytesDay":1500000,"daysLeft":100},
                 "storage":[[HOUR_NOW-i*86400,350000000-i*1500000] for i in range(8,-1,-1)],
                 "series":[[HOUR_NOW-i*3600,0 if i==2 else 50+i,18000*i] for i in range(22,0,-1)],
                 "edge":{"hours":20,"e5":15,"mcp":1420,"mcp_errors":3,"embeds":11,
                         "outcomes":{"ok":99,"worker_limit":1},"embed_timed":10,"embed_ms":4430,"mcp_bytes":870000,"e5_bytes":123000},
                 "metrics":[{"key":key,"value":n,"limit":limit,"at":1797000000,
                             "tone":tone,"percent":pct,"stale":key=="traffic"}
                            for key,n,limit,tone,pct in [
                                ("database",350000000,500000000,"warn",70),
                                ("functions",450000,500000,"fail",90),
                                ("traffic",114500000,5000000000,"warn",2.29)]]},
    "rawMonitor": {"at": time.time(), "sources":[
        {"name":"MCP capture","pending":2,"files":27,"age":93000,"aged":1,"partial":1,"last":"2026-12-11"},
        {"name":"Other extractors","pending":0,"files":6,"age":None,"aged":0,"partial":0,"last":None}],
        "days":[{"initial":i==0,"sources":{"MCP capture":[2,1234567]}, "pending":i, "scans":3} for i in range(7)],
        "oldest":[{"source":"MCP capture","ref":"0123456789","age":93000,"bytes":42,"partial":True}]},
    "observedAt": STAMP, "timezone": "Europe/Rome",
    "exportCheckpoint":{"windowEnd":"2020-01-01T00:00:00+01:00"}, "backlogCurrent":True,
    "grafanaUrl": GRAFANA,
    "revisions": {"wiki": REVISION, "raw": RAW, "index": REVISION, "checkpoint": RAW},
    "indexEvidence": "worker_log",
    "schedules":{"dreamer":"04:30","extractor":"03:00"},
    "extractorHistory":[{"id":"raw-checkpoint","finishedAt":"2026-12-11T03:00:09+01:00","duration":None,
                         "state":"Completed","source":"Raw export checkpoint"}],
    "signals": [
        {"key":"quota-functions","label":"Supabase · Edge invocations","state":"90% projected","tone":"fail",
         "source":"Project usage sample","observedAt":STAMP,"detail":"Projected over 30 days."},
        {"key":"quota-traffic","label":"Supabase · Healthy test quota","state":"1% projected","tone":"ok",
         "source":"Project usage sample","observedAt":STAMP,"detail":"Healthy quota."},
        {"key":"extractor","label":"Extractor ChatGPT","state":"Export published","tone":"ok",
         "source":"Raw checkpoint","observedAt":"2026-12-11T03:00:09+01:00","detail":"Verified fixture export."},
        {"key":"checkpoint","label":"Dreamer checkpoint","state":"Behind raw","tone":"off",
         "source":"Git aggregate snapshot","observedAt":STAMP,"detail":"Informational backlog."},
        {
            "key": "index", "label": "Synthetic Indexer observation", "state": "Matches observed wiki",
            "tone": "ok", "source": "Local indexer log", "observedAt": STAMP,
            "detail": "Worker revision matches Wiki. Live database unverified.",
        },
        {
            "key": "encoder", "label": "Query encoder", "state": "Unavailable",
            "tone": "warn", "source": "HTTP health", "observedAt": None, "detail": "Probe unavailable.",
        },
        {
            "key": "dreamer", "label": "Dreamer worker", "state": "Last run failed",
            "tone": "fail", "source": "Supervisor lock and local receipts", "observedAt": STAMP,
            "detail": "The last finished synthetic run failed.",
        },
    ],
}


RUNS = {
    "state": "Available",
    "runs": [
        {
            "id": "smoke-run",
            "label": "Synthetic Dreamer retry",
            "job": "Dreamer",
            "time": STAMP,
            "state": "Completed",
            "tone": "ok",
            "duration": 8.0,
            "scope": "Synthetic evidence",
            "provider": "Subscription CLI",
            "tokens": "200 / 40",
            "charge": "Unknown",
            "estimate": "$0.12500 · 1/2 calls",
            "calls": [
                {"provider": "codex", "model": "gpt-test", "duration": 2.0,
                 "input": None, "output": None, "estimate": None, "attempt": 1},
                {"provider": "claude", "model": "claude-test", "duration": 5.0,
                 "input": 200, "output": 40, "estimate": 0.125, "attempt": 2},
            ],
            "coverage": "1 of 2 provider calls",
            "revision": REVISION,
            "raw": RAW,
            "page": "test-page",
            "attempts": [
                {"n": 1, "tone": "fail", "state": "Failed", "dur": "2.0 s", "note": "Unknown"},
                {"n": 2, "tone": "ok", "state": "Completed", "dur": "5.0 s", "note": "Reported"},
            ],
            "spans": [
                ["Synthesize", 0.0, 2.0, "error", "Synthetic failure", "Attempt 1"],
                ["Retry delay", 2.0, 1.0, "retry", "Synthetic backoff", ""],
                ["Synthesize", 3.0, 5.0, "model", "Synthetic success", "Attempt 2"],
            ],
        }
    ],
}


def production_scale_graph():
    # Match the live atlas's connected and unlinked populations using synthetic data.
    pages = [wiki_page(f"scale-{i:03}", f"Scale page {i:03}") for i in range(915)]
    linked = pages[:420]
    for i, page in enumerate(pages):
        page["ctx"] = "work" if i % 2 else "personal"
        page["classification"] = {"domain": ["technology/data" if i % 2 else "technology/platform"],
                                  "project": ["alpha" if i < 450 else "beta", "secondary"]}
    edges = [
        [page["id"], linked[(i + offset) % len(linked)]["id"], kind]
        for i, page in enumerate(linked)
        for offset, kind in [(1, "links"), (5, "depends_on")]
    ]
    edges.extend([page["id"], pages[i + 9]["id"], "links"] for i, page in enumerate(pages[:237]))
    def group(group_id, label, nodes):
        paths = [node["path"] for node in nodes]
        return {"id": group_id, "label": label, "members": paths,
                "representatives": paths, "terms": [label]}

    communities = [group("community-aa0011", "Connected fixture", pages[:3]),
                   group("community-aa0033", "Second connected fixture", pages[3:6])]
    topics = [group("topic-bb0022", "Independent fixture", pages[-3:])]
    return {"revision": REVISION, "nodes": pages, "edges": edges,
            "classification_coverage": {"eligible": len(pages), "tagged": len(pages), "agent_reviewed": len(pages)-5,
                                        "agent_tagged": len(pages)-5, "agent_empty": 0, "owner_managed": 5,
                                        "pending": 0, "invalid": 0, "excluded_indexes": 0, "without_tags": 0,
                                        "dimensions": {"domain": len(pages), "project": len(pages)}},
            "communities": {"eligible": len(pages), "groups": communities},
            "topics": {"eligible": len(pages), "groups": topics, "profile": "fixture"}}


def wait_for_http(server):
    for _ in range(100):
        if server.poll() is not None:
            raise RuntimeError(f"Control room exited with status {server.returncode}")
        try:
            with urlopen(ORIGIN, timeout=1) as response:
                csp = response.headers.get("Content-Security-Policy", "")
                assert "default-src 'none'" in csp, csp
                assert "connect-src 'self'" in csp, csp
                assert response.headers.get("Cache-Control") == "no-store"
                return
        except OSError:
            time.sleep(0.1)
    raise RuntimeError("Control room never started")


def check_read_only():
    navigation = {
        "Sec-Fetch-Site": "cross-site",
        "Sec-Fetch-Mode": "navigate",
        "Sec-Fetch-Dest": "document",
    }
    with urlopen(Request(ORIGIN, headers=navigation), timeout=3) as response:
        assert response.status == 200
    cross_site_api = Request(ORIGIN + "/api/graph", headers=navigation)
    try:
        with urlopen(cross_site_api, timeout=3) as response:
            raise AssertionError(f"Graph accepted a cross-site request with status {response.status}")
    except HTTPError as error:
        assert error.code == 403, error.code
    try:
        with urlopen(Request(ORIGIN + "/api/graph", method="POST"), timeout=3) as response:
            raise AssertionError(f"Graph accepted POST with status {response.status}")
    except HTTPError as error:
        assert error.code in {404, 405, 501}, error.code


def check_app_icons():
    def fetch_png(path, size):
        with urlopen(ORIGIN + path, timeout=3) as response:
            assert response.headers.get_content_type() == "image/png"
            data = response.read()
        assert data[:8] == b"\x89PNG\r\n\x1a\n"
        assert struct.unpack(">II", data[16:24]) == (size, size)
        return data

    for size in (16, 32, 48):
        fetch_png(f"/favicon-{size}.png", size)
    with urlopen(ORIGIN + "/favicon.svg", timeout=3) as response:
        assert response.headers.get_content_type() == "image/svg+xml"
        assert b"<svg" in response.read()
    apple = fetch_png("/apple-touch-icon.png", 180)
    assert fetch_png("/apple-touch-icon-precomposed.png", 180) == apple
    assert fetch_png("/assets/phone-brand-icon.png", 180) != apple
    with urlopen(ORIGIN + "/manifest.webmanifest", timeout=3) as response:
        assert response.headers.get_content_type() == "application/manifest+json"
        manifest = json.load(response)
    assert manifest["icons"] == [
        {"src": f"/icon-{size}.png", "sizes": f"{size}x{size}", "type": "image/png"}
        for size in (192, 512)
    ]
    for size in (192, 512):
        fetch_png(f"/icon-{size}.png", size)


def check_dashboard_fit(page, chart, labels):
    original=page.viewport_size
    for width in (800,1125,1280,1440):
        page.set_viewport_size({"width":width,"height":920})
        page.evaluate("()=>new Promise(resolve=>requestAnimationFrame(()=>requestAnimationFrame(()=>resolve(true))))")
        result=page.locator(chart).evaluate("""(el,selector)=>{
            const box=el.getBoundingClientRect();
            const ticks=[...el.querySelectorAll(selector)].filter(t=>!t.hidden).map(t=>t.getBoundingClientRect());
            const targets=[...el.querySelectorAll('.dm-cell,.dm-bar')].map(t=>t.getBoundingClientRect());
            return {width:box.width,count:ticks.length,
                fits:el.scrollWidth<=el.clientWidth+1 && el.scrollHeight<=el.clientHeight+1 &&
                     targets.every(t=>t.width>0 && t.left>=box.left && t.right<=box.right && t.bottom<=box.bottom),
                legible:ticks.every((t,i)=>t.left>=box.left && t.right<=box.right && (!i||t.left>ticks[i-1].right))};
        }""",labels)
        assert result["count"]>=2 and result["fits"] and result["legible"],(width,chart,result)
    page.set_viewport_size(original)


def check_document_activity(page):
    # Replace the most recent receipt while the inspector stays open, as on refresh.
    panel = page.get_by_role("region", name="Document activity")
    row = dict(configured=1, searches=0, reads=0, unavailable=0)

    def update(**stats):
        page.evaluate("stats => { runs()[0].documentChecks = stats; render() }", {"invalid": 0, **stats})

    update()
    expect(panel).to_contain_text("Off for this run")
    update(invalid=1)
    expect(panel).to_contain_text("Check settings")
    update(claude=row)
    expect(panel).to_contain_text("No lookup")
    expect(panel).to_contain_text("Connector scope unreported")
    update(claude={**row, "pinned": 0})
    expect(panel).to_contain_text("other servers may start")
    update(claude={**row, "configured": 2, "pinned": 1})
    expect(panel).to_contain_text("1 strict · 1 using profile discovery")
    update(claude={**row, "pinned": 1})
    expect(panel).to_contain_text("one connector per session")
    expect(panel).not_to_contain_text("other servers may start")
    expect(panel).to_contain_text("No lookup")
    expect(page.locator(".arch-inspector")).not_to_contain_text("Direct MCP")
    expect(page.locator(".arch-inspector")).not_to_contain_text("direct MCP endpoint")
    update(http={**row, "unavailable": 1})
    expect(panel).to_contain_text("No result")
    expect(page.locator(".arch-inspector")).not_to_contain_text("Claude Code")
    update(claude={**row, "reads": 2, "pinned": 1}, http={**row, "searches": 1})
    expect(panel).to_contain_text("2 reads")
    expect(panel).to_contain_text("Candidates only")
    expect(panel.get_by_role("link")).to_have_attribute("href", "#runs/smoke-run")
    expect(page.locator(".arch-inspector header")).to_contain_text("Claude Code + Direct MCP")
    assert panel.evaluate("el => el.scrollWidth <= el.clientWidth + 1")
    page.evaluate("""() => {
        runs().unshift({...runs()[0], label:'Dreamer dry run', documentChecks:{invalid:0}});
        runs().unshift({...runs()[0], label:'Backfill', kind:'entity-backfill'});
        render();
    }""")
    expect(panel).to_contain_text("2 reads")
    page.evaluate("() => { runs().splice(0, 2); render() }")
    page.evaluate("() => { delete runs()[0].documentChecks; render() }")
    expect(panel).to_have_count(0)


def check_phone(browser, route_request, record_page_error):
    phone = browser.new_context(viewport={"width": 390, "height": 844},
                                is_mobile=True, has_touch=True, device_scale_factor=3)
    phone.route("**/*", route_request)
    phone.add_init_script("localStorage.setItem('secondbrain-rail-collapsed','false')")
    page = phone.new_page()
    page.on("pageerror", record_page_error)
    page.set_default_timeout(7000)

    def visit(name):
        page.get_by_role("button", name="Open menu").tap()
        menu = page.locator(".phone-nav")
        expect(menu).to_be_visible()
        menu.get_by_role("link", name=re.compile("^" + name + r"\b")).tap()
        expect(page.locator(".phone-nav")).not_to_be_visible()

    def fits(selector):
        widths = page.locator(selector).evaluate_all(
            "els => els.map(e=>[e.className,e.scrollWidth,e.clientWidth])")
        assert widths and all(w <= c + 1 for _, w, c in widths), (page.url, widths)

    page.goto(ORIGIN + "/#graph/test-page")
    expect(page).to_have_title("Memini")
    expect(page.locator('meta[name="apple-mobile-web-app-title"]')).to_have_attribute("content", "Memini")
    expect(page.locator('link[rel="apple-touch-icon"]')).to_have_attribute("href", "/apple-touch-icon.png")
    expect(page.locator('link[rel="manifest"]')).to_have_attribute("href", "/manifest.webmanifest")
    close = page.get_by_role("button", name="Close inspector")
    expect(close).to_have_text("")
    expect(close.locator('svg[aria-hidden="true"]')).to_be_visible()
    assert close.evaluate("el=>el.offsetWidth>=44 && el.offsetHeight>=44")
    fits(".atlas-inspector")
    close.tap()
    expect(page.locator(".phone-top")).to_contain_text("Memini")
    expect(page.locator(".phone-top img")).to_have_attribute("src", "/assets/phone-brand-icon.png")
    assert page.locator(".phone-top img").evaluate("async img => {await img.decode(); return img.naturalWidth}") == 180
    expect(page.locator(".graph-config-row")).not_to_be_visible()
    for width, height in ((390,844), (844,390), (375,812)):
        page.set_viewport_size({"width":width, "height":height})
        expect(page.locator(".phone-top")).to_be_visible()
        frame = page.locator(".map-frame").bounding_box()
        assert frame["width"] >= width-30 and frame["height"] >= height*.48, frame
        fits(".workspace-main")
        settings = page.get_by_role("button", name="Map settings")
        settings.tap()
        expect(page.locator(".graph-config-row")).to_be_visible()
        settings.tap()
    visit("Architecture")
    page.locator('.phone-group [data-arg="dream"]').tap()
    expect(page.locator(".arch-inspector")).to_contain_text("recheck one older page")
    page.locator('.arch-peers[aria-label="Related operations"] [data-arg="docChecks"]').tap()
    expect(page.locator(".arch-inspector")).to_contain_text("Optional · external MCP")
    check_document_activity(page)
    expect(page.locator(".arch-inspector")).to_be_visible()
    fits(".arch-inspector")
    page.get_by_role("button", name="Close details").tap()
    page.get_by_role("group", name="Architecture view").get_by_role("button", name="Ideas").tap()
    expect(page.locator('.phone-group [data-arg="gates"]')).to_be_visible()
    expect(page.locator('.phone-group').filter(has_text="Storage").locator('button')).to_have_count(6)
    page.get_by_role("button", name="Deployment", exact=True).tap()
    expect(page.locator('.phone-group [data-arg="mac"]')).to_be_visible()
    key = page.get_by_role("button", name="Legend", exact=True)
    expect(key).to_have_count(0)
    page.get_by_role("button", name="Diagram", exact=True).tap()
    expect(page.locator(".arch-graph")).to_have_count(1)
    expect(page.get_by_role("group", name="Deployment diagram")).to_be_visible()
    key.tap()
    panel = page.get_by_role("dialog", name="Diagram legend")
    expect(panel).to_be_visible()
    fits(".arch-legend, .arch-actions")
    assert panel.evaluate("""e=>{const r=e.getBoundingClientRect();
        return r.left>=0 && r.right<=innerWidth && r.top>=0 && r.bottom<=innerHeight}""")
    panel.get_by_role("button", name="Close legend").tap()
    expect(panel).to_be_hidden()
    page.get_by_role("button", name="List", exact=True).tap()
    nodes = page.locator(".phone-group [data-act=archInspect]").evaluate_all("ns=>ns.map(n=>n.dataset.arg)")
    assert len(set(nodes)) == len(nodes)
    assert {"cli", "skillWorker", "skillStore"} <= set(nodes)
    page.locator('.phone-group [data-arg="api"]').tap()
    expect(page.locator(".arch-inspector")).to_contain_text("Shared MCP gateway")
    page.get_by_role("button", name="Close details").tap()
    expect(page.locator(".arch-page")).not_to_contain_text(re.compile("whatsapp", re.I))
    fits(".workspace-main")
    for name in ("Raw", "Cloud", "Costs", "Quality", "Health"):
        visit(name)
        expect(page.locator(".dm")).to_be_visible()
        fits(".workspace-main, .dm-panel, .raw-heat")
    visit("Ideas")
    # The initial detail fetch replaces the list even while the detail pane is hidden.
    expect(page.locator(".ir-content h2")).to_be_attached()
    expect(page.locator(".idea-row").first).to_be_visible()
    check_review_style(page.locator(".idea-page"))
    page.locator(".idea-row").first.tap()
    expect(page.locator(".ir-content h2")).to_be_visible()
    check_review_style(page.locator(".idea-page"))
    fits(".workspace-main")
    page.locator('[data-act="ideaBack"]').tap()
    expect(page.locator(".ir-list")).to_be_visible()
    assert page.evaluate("localStorage.getItem('secondbrain-rail-collapsed')") == "false"
    phone.close()


def check_standalone(browser):
    """Use a fresh OS directory, with no gateway profile or network services."""
    with socket.socket() as sock:
        sock.bind(("127.0.0.1", 0))
        port = sock.getsockname()[1]
    origin = f"http://127.0.0.1:{port}"
    with tempfile.TemporaryDirectory() as directory:
        root = str(Path(directory) / "notes")
        cli = [sys.executable, "-m", "secondbrain.cli"]
        subprocess.run([*cli, "setup", "--local", "--root", root, "--port", str(port)], check=True)
        cmd = [*cli, "local", "--root", root]
        export = Path(directory) / "reading.txt"
        export.write_text("Daybreak at the harbor.")
        config = Path(root) / "architecture.json"
        config.write_text(json.dumps({
            "format": 1,
            "reader": {"name": "Log import", "action": "Append notes", "detail": "Save local readings."},
            "consumer": {"name": "Briefing", "action": "Read pages", "detail": "Prepare a local draft."},
        }))
        config.chmod(0o600)
        projects = Path(root) / "projects.json"
        projects.write_text(json.dumps({"providers": [{"type": "local-git", "owner": "example",
                                                     "root": directory, "repos": ["sample"]}]}))
        projects.chmod(0o600)
        policy = Path(root) / "policy.toml"
        policy.write_text(f'format=1\n[targets.review]\ndirectory="{directory}/shared"\n'
                          'sensitivity=["public"]\nownership=["personal"]\n')
        policy.chmod(0o600)
        (Path(directory) / "shared").mkdir(mode=0o700)
        dest = Path(directory) / "archives"
        dest.mkdir()
        subprocess.run([*cli, "backup", "--root", root, "configure", "--destination", dest,
                        "--identity", str(Path(directory) / "identity"), "--generate-key"], check=True)
        readers = [*cli, "collectors", "--root", root]
        for name in ("text", "mail"):
            subprocess.run([*readers, "enable", name], check=True)
        subprocess.run([*readers, "run", "text", str(export)], check=True)
        subprocess.run([*cmd, "dream"], check=True)
        with subprocess.Popen([*cmd, "ui"]) as child:
            try:
                for _ in range(100):
                    assert child.poll() is None
                    try:
                        with urlopen(origin + "/healthz", timeout=1):
                            break
                    except OSError:
                        time.sleep(.1)
                page = browser.new_page(viewport={"width": 1280, "height": 900})
                errors = []
                page.on("pageerror", lambda e: errors.append(str(e)))
                page.goto(origin + "/#architecture")
                views = page.get_by_role("group", name="Architecture view")
                expect(views.locator("button")).to_have_text(["Memory", "Deployment"], timeout=5000)
                for theme, direction in (("dark", "Left → right"), ("light", "Top → bottom")):
                    page.emulate_media(color_scheme=theme)
                    for name in ("Memory", "Deployment"):
                        views.get_by_role("button", name=name).click()
                        page.get_by_role("button", name=direction).click()
                        diagram = page.locator(".arch-graph")
                        expect(diagram).to_contain_text("Local Git")
                        expect(diagram).not_to_contain_text("GitHub")
                        # The initial local status refresh can replace the SVG.
                        # Resolve and measure it in the same browser task.
                        issues = page.evaluate(
                            "() => (" + ARCH_GEOMETRY + ")(document.querySelector('.arch-graph'))"
                        )
                        assert not issues, (name, direction, issues)
                        expect(diagram.locator('.arch-edge[data-from="dream"][data-to="wiki"]')).to_have_count(1)
                        expect(diagram.locator('.arch-edge[data-from="imports"][data-to="raw"]')).to_have_count(1)
                        for source in ("raw", "wiki"):
                            expect(diagram.locator(f'.arch-edge[data-from="{source}"][data-to="backup"]')).to_have_count(1)
                        expect(diagram.locator('.arch-edge[data-from="wiki"][data-to="exports"]')).to_have_count(1)
                        for source, target in (("reader", "raw"), ("wiki", "consumer")):
                            expect(diagram.locator(f'.arch-edge[data-from="{source}"][data-to="{target}"]')).to_have_count(1)
                        expect(diagram.locator('.arch-edge[data-from="projectReads"][data-to="dream"]')).to_have_count(1)
                        diagram.get_by_role("button", name="Project access", exact=True).click()
                        expect(page.locator("#arch-inspector")).to_contain_text("Run check-project to verify access")
                        page.get_by_role("button", name="Close details").click()
                        diagram.get_by_role("button", name="Briefing", exact=True).click()
                        expect(page.locator("#arch-inspector")).to_contain_text("Prepare a local draft")
                        expect(page.locator("#arch-inspector")).to_contain_text("Read pages")
                        page.get_by_role("button", name="Close details").click()
                        diagram.get_by_role("button", name="Export", exact=True).click()
                        expect(page.locator("#arch-inspector")).to_contain_text("approval")
                        page.get_by_role("button", name="Close details").click()
                        diagram.get_by_role("button", name="Backup", exact=True).click()
                        expect(page.locator("#arch-inspector")).to_contain_text("Encrypted")
                        page.get_by_role("button", name="Close details").click()
                        diagram.get_by_role("button", name="File imports", exact=True).click()
                        expect(page.locator("#arch-inspector")).to_contain_text("Enabled at startup · text, mail")
                        expect(page.locator("#arch-inspector")).to_contain_text("No schedule or account access")
                        page.get_by_role("button", name="Close details").click()
                page.set_viewport_size({"width": 390, "height": 844})
                expect(page.locator(".arch-graph")).to_have_count(0)
                expect(page.locator(".arch-board")).to_contain_text("Local Git")
                expect(page.locator(".arch-board")).to_contain_text("File imports")
                expect(page.locator(".arch-board")).to_contain_text("Backup")
                expect(page.locator(".arch-board")).to_contain_text("Export")
                expect(page.locator(".arch-board")).to_contain_text("Briefing")
                expect(page.locator(".arch-board")).to_contain_text("Project access")
                expect(page.locator(".arch-board")).to_contain_text("Log import")
                page.set_viewport_size({"width": 1280, "height": 900})
                page.goto(origin + "/#graph")
                atlas = page.locator("#wiki-atlas")
                expect(atlas).to_have_attribute("data-territory-engine", "relational", timeout=20000)
                expect(atlas).to_be_visible()
                expect(atlas.locator(".relational-page").first).to_be_attached()
                expect(atlas.locator('.relational-page[aria-label*="Daybreak"]')).to_have_count(1)
                assert not errors, errors
                page.close()
            finally:
                child.terminate()
                child.wait(timeout=10)


def check_review_style(view):
    """Check the rendered UI, including controls inside the Skills shadow root."""
    result = view.evaluate("""host => {
        const root = host.shadowRoot || host;
        const body = getComputedStyle(document.body);
        const heading = root.querySelector("h1");
        const title = getComputedStyle(heading);
        const main = host.closest(".workspace-main");
        const header = main.querySelector(":scope > header");
        const phone = !!document.querySelector(".phone-top");
        const footer = root.querySelector(".ir-foot");
        const breadcrumb = phone ? !header?.offsetHeight :
            header?.offsetHeight >= 52 &&
            header.firstElementChild.textContent.trim() === "Control room / " + heading.textContent &&
            header.querySelector('a[href="#architecture"]') !== null &&
            header.getBoundingClientRect().bottom <= heading.getBoundingClientRect().top;
        const rounded = [...root.querySelectorAll("*")].filter(el =>
            el.offsetWidth && !el.matches(".dot") && getComputedStyle(el).borderRadius !== "0px");
        return {rounded: rounded.map(el => el.tagName + "." + el.className),
                type: title.fontFamily === body.fontFamily && title.fontSize === "24px",
                theme: title.color === body.color,
                breadcrumb,
                footer: phone || !footer?.offsetWidth ||
                    footer.getBoundingClientRect().bottom <= main.getBoundingClientRect().bottom + 1,
                fits: host.scrollWidth <= host.clientWidth + 1};
    }""")
    assert result == {"rounded": [], "type": True, "theme": True, "breadcrumb": True,
                      "footer": True, "fits": True}, result


def check_browser():
    with sync_playwright() as playwright:
        browser = playwright.chromium.launch(executable_path=os.getenv('CHROMIUM_PATH'))
        context = browser.new_context(viewport={"width": 1400, "height": 960})
        page = context.new_page()
        page_errors = []
        unexpected_requests = []
        failed_endpoints = set()
        observed_endpoints = set()
        fixtures = {"/api/graph": GRAPH, "/api/status": STATUS, "/api/runs": {**RUNS, "monitor": {"runs":[{"job":"ChatGPT","state":"ok","end":time.time()-1,"duration":13,"id":"a"*32,"origin":"Grafana","usd":0.1234}], "read":"OK","export":"OK","at":time.time(), "googleAuthorized":False,"remote":1,"local":0}}}

        skills_events = []
        sample_skill = dict(name="inspect-weather", text="---\nname: inspect-weather\ndescription: Check readings\n---\n",
                            usage={"example": {"first_pass": 4, "failed": 1}}, protected=False)
        skill_run = dict(name=sample_skill["name"], status="review", operation="simplify",
                         week="2026-W08", digest="b"*64, delivery={}, scores=dict(current=[8,9,8],
                         without=[6,7,6], candidate=[9,9,9]), tokens={}, passed=True,
                         violations=0, episodes=4, calls=12, raw_count=1, mode="review",
                         evidence=[{"success": True, "detail": False}], diff=["+<b>Plain text</b>"],
                         static_check=dict(status="advisory", errors=1, warnings=2, heading=True,
                                           clients={"codex": "loads", "claude-code": "loads"}),
                         text="Candidate")
        skill_data = dict(configured=True, week=skill_run["week"], mode="review", modes=["off","observe","review"],
                          raw=False, allowRaw=False, config="c"*64, topics=[], version="1.0.0",
                          catalog=[sample_skill], clients=[], runs=[skill_run],
                          registry=[dict(repo="example/lab", count=3, status="ok", automatic=False)])
        sample_skill.update(content="e"*64, kind="imported", origins=[
            dict(repo="example/lab", path="test/SKILL.md", license="MIT", commit="a"*40)])
        skill_run.update(comparison=[dict(kind="native", origins=[], passed=True,
                                          scores=[9,9,9], improved=2, violations=0)])
        idea_events = []
        proposal = dict(id="a"*32, title="Synthetic proposal", created_at=STAMP, value="Test",
                        sources=["wiki/a.md","wiki/b.md"], revision=REVISION, events=[], status="pending",
                        checks={}, category="automation", proposal="Bridge", first_step="Try", purpose="practical")
        reflection = dict(proposal, id="b"*32, purpose="exploratory", title="Synthetic reflection",
                          first_step="What changes if we reverse the order?")
        legacy = dict(proposal, id="c"*32, title="Earlier suggestion")
        del legacy["purpose"]
        ideas = [proposal, reflection, legacy]
        def route_request(route):
            url = urlsplit(route.request.url)
            if route.request.url == ORIGIN + "/api/skills" and route.request.method == "POST":
                data = route.request.post_data_json
                assert route.request.headers.get("x-brain-review") == "1"
                skills_events.append(data)
                if data["action"] == "approve":
                    skill_run["status"] = "approved"
                route.fulfill(json=skill_data)
                return
            if route.request.url == ORIGIN + "/api/ideas" and route.request.method == "POST":
                data = route.request.post_data_json
                if data["method"] == "idea_comment":
                    idea_events.append(data["args"]["feedback"])
                if data["method"] == "ideas_list":
                    route.fulfill(json={"items":ideas, "total":len(ideas)})
                else:
                    route.fulfill(json=next(r for r in ideas if r["id"] == data["args"]["id"]))
                return
            if f"{url.scheme}://{url.netloc}" != ORIGIN or route.request.method != "GET":
                unexpected_requests.append(route.request.url)
                route.abort()
                return
            if url.path == "/api/relational-map":
                revision, mode, dims, depth, metric = relational_options(url.query)
                assert revision == GRAPH["revision"]
                route.fulfill(json=build_map(GRAPH, mode, dims, depth, metric))
                return
            if url.path == "/api/page-body":
                args = parse_qs(url.query)
                refs = [{"id": "src-test", "repo": "sample/raw", "path": "mcp/synthetic.json",
                         "rev": RAW, "anchor": "L2-L4", "family": "mcp",
                         "url": f"https://github.com/sample/raw/blob/{RAW}/mcp/synthetic.json#L2-L4"}]
                refs.append({**refs[0], "id": "extra", "path": "mcp/indirect.json",
                             "url": f"{ORIGIN}/git/sample/raw/blob/{RAW}/mcp/indirect.json#L2-L4"})
                for key in ("lineage", "ambiguous"):
                    refs.append({**refs[0], "id": key, "path": f"mcp/{key}.json",
                                 "url": refs[0]["url"].replace("synthetic", key)})
                support = {"direct": ["src-test", "lineage", "ambiguous"], "groups": [["src-test"]],
                           "premises": [], "unknown": ["lineage", "ambiguous"], "unresolved": ["ambiguous"],
                           "claims": [{"kind": "decision", "start": "2025-03-01", "end": None,
                                       "citations": ["src-test"], "supersedes": "old"},
                                      {"kind": "preference", "start": "2025-03-02", "end": None,
                                       "citations": ["lineage", "ambiguous"], "supersedes": None,
                                       "history_unresolved": True}]}
                route.fulfill(json={"revision":args["revision"][0],"id":args["id"][0],
                                    "support": support if args["id"][0] == "test-page" else None,
                                    "sources": refs if args["id"][0] == "test-page" else [], "body":(
                                        "## Overview\n\nFull synthetic Wiki body.\n\n<img src=x>\n\n"
                                        "- [decision] @valid[2025-03-01,) Take the train. [^src-test]\n"
                                        "- [preference] @valid[2025-03-02,) Take a seat. [^lineage][^ambiguous]\n\n"
                                        "See the route. [^src-test]")})
                return
            if url.path == "/api/page-preview":
                args = parse_qs(url.query)
                route.fulfill(json={"revision": args["revision"][0], "id": args["id"][0],
                                    "excerpt": "Curated synthetic page excerpt."})
                return
            if url.path in fixtures:
                observed_endpoints.add(url.path)
                if url.path in failed_endpoints:
                    route.fulfill(status=503, json={"error": "Synthetic outage"})
                else:
                    route.fulfill(json=fixtures[url.path])
                return
            route.continue_()

        context.route("**/*", route_request)
        def record_page_error(error):
            page_errors.append(str(error))
            print(f"Chromium page error: {error}", file=sys.stderr, flush=True)

        page.on("pageerror", record_page_error)
        page.goto(ORIGIN + "/#skills")
        room = page.locator("memini-skills")
        expect(room.get_by_role("heading", name="inspect-weather")).to_be_visible()
        expect(room.locator("#usage")).to_contain_text("80%")
        for theme in ("Dark", "Light"):
            page.get_by_role("button", name=theme, exact=True).click()
            check_review_style(room)
        expect(room.locator(".find")).to_have_css("height", "32px")
        expect(room.get_by_text("Importata", exact=True)).to_be_visible()
        room.get_by_role("button", name="Registra esito").click()
        room.get_by_role("button", name="Registra", exact=True).click()
        expect(room.locator('[role=status]')).to_contain_text("Esito registrato")
        assert skills_events[-1]["action"] == "outcome"
        room.get_by_role("button", name="Esamina proposta").click()
        expect(room.get_by_text("Alternative valutate")).to_be_visible()
        expect(room.locator(".diff")).to_contain_text("<b>Plain text</b>")
        expect(room.locator(".diff b")).to_have_count(0)
        expect(room.get_by_text("SkillEvaluator · controllo statico")).to_be_visible()
        expect(room.get_by_text("Titolo H1 facoltativo assente", exact=False)).to_be_visible()
        check_review_style(room)
        room.get_by_role("button", name="Approva modifica").click()
        room.get_by_role("button", name="Conferma").click()
        expect(room.locator('[role=status]')).to_contain_text("Approvata")
        assert skills_events[-1] == {"week": "2026-W08", "digest": "b"*64, "action": "approve"}
        for width in [390, 844, 1400]:
            page.set_viewport_size({"width":width, "height":900})
            for label in ["Catalogo", "Revisione", "Esecuzioni", "Distribuzione"]:
                room.locator("nav").get_by_role("button", name=re.compile(label)).click()
                check_review_style(room)
        room.get_by_role("button", name=re.compile("Extractor")).click()
        expect(room.get_by_role("dialog")).to_contain_text("Esclusi")
        check_review_style(room)
        page.keyboard.press("Escape")
        # An empty marketplace still has history, settings and a path to the first review.
        skill_data.update(catalog=[], runs=[])
        room.get_by_role("button", name="Aggiorna").click()
        room.locator("nav").get_by_role("button", name=re.compile("Catalogo")).click()
        expect(room.get_by_role("heading", name="Nessuna skill in catalogo")).to_be_visible()
        expect(room.locator("#query, .entry, .detail")).to_have_count(0)
        check_review_style(room)
        page.set_viewport_size({"width":390, "height":900})
        expect(page.locator(".phone-top")).to_be_visible()
        check_review_style(room)
        room.get_by_role("button", name="Vedi fonti").click()
        expect(room.get_by_text("Fonti del Curator")).to_be_visible()
        check_review_style(room)
        room.locator("nav").get_by_role("button", name=re.compile("Catalogo")).click()
        room.get_by_role("button", name="Vedi esecuzioni").click()
        expect(room.get_by_text(re.compile("Nessuna esecuzione registrata"))).to_be_visible()
        skill_data.update(runs=[dict(skill_run, status="review", operation="create")])
        room.get_by_role("button", name="Aggiorna").click()
        room.locator("nav").get_by_role("button", name=re.compile("Catalogo")).click()
        room.get_by_role("button", name="Esamina proposta").click()
        expect(room.get_by_role("button", name="Approva modifica")).to_be_visible()
        page.set_viewport_size({"width":1400, "height":900})
        skill_data.update(catalog=[sample_skill], runs=[skill_run])
        page.goto(ORIGIN + "/#graph/test-page")
        expect(page.get_by_role("heading", name="Knowledge Map")).to_be_visible()
        expect(page.get_by_role("heading", name=re.compile("^Synthetic decision"))).to_be_visible()
        logo = page.get_by_role("link", name="Memini", exact=True).locator("img")
        expect(logo).to_be_visible()
        expect(logo).to_have_css("opacity", "1")
        expect(page.locator(".rail-brand .rail-label")).to_have_text("Memini")
        logo.evaluate("img => img.decode()")
        assert logo.evaluate("img => img.naturalWidth > 0")
        favicons = page.locator("link[rel=icon]").evaluate_all("""links => Promise.all(links.map(async link => {
            const image = new Image();
            image.src = link.href;
            await image.decode();
            return [link.getAttribute("href"), link.type, link.sizes.value];
        }))""")
        assert favicons == [
            [f"/favicon-{size}.png", "image/png", f"{size}x{size}"] for size in (16, 32, 48)
        ] + [["/favicon.svg", "image/svg+xml", "any"]]
        graph = page.get_by_role("region", name="Graph", exact=True)
        atlas = graph.get_by_role("group", name="Wiki page network")
        style = page.get_by_label("Atlas style", exact=True)
        expect(style).to_have_value("relational")
        color = page.get_by_label("Color by", exact=True)
        expect(color).to_have_value("class:domain")
        assert color.locator("optgroup").evaluate_all("(groups)=>groups.map(g=>[g.label,[...g.querySelectorAll('option')].map(o=>o.value)])")==[
            ["Main",["class:domain","class:project"]],
            ["Alternative",["context","type","source","author","fresh","community","topic"]]]
        # Main dimensions remain available before any page receives tags.
        color.select_option("class:project")
        expect(color).to_have_value("class:project")
        style.select_option("graph")
        expect(color).to_have_value("class:project")
        style.select_option("relational")
        expect(color).to_have_value("class:project")
        color.select_option("class:domain")
        expect(atlas).to_have_attribute("data-territory-engine", "relational", timeout=45000)
        expect(atlas.locator(".relational-page")).to_have_count(3)
        expect(page.get_by_label("Island layout", exact=True)).to_have_count(0)
        expect(page.get_by_role("group", name="View", exact=True)).to_have_count(0)
        for label in ("Neighborhood", "Evidence path", "Table", "Open neighborhood"):
            expect(page.get_by_role("button", name=label, exact=True)).to_have_count(0)
        settings = page.get_by_role("group", name="Visualization settings")
        assert settings.locator("select").evaluate_all("(els)=>els.slice(0,4).map(el=>el.dataset.act)")==[
            "atlasStyle","groupBy","colorBy","relationalSizeBy"]
        search = page.get_by_role("searchbox")
        search_box = search.bounding_box()
        settings_box = settings.bounding_box()
        assert search_box["y"]+search_box["height"] <= settings_box["y"]
        assert search_box["width"] > settings_box["width"]*.94
        heading = page.get_by_role("heading",name="Knowledge Map",exact=True).bounding_box()
        assert heading["y"]+heading["height"] <= search_box["y"]
        assert settings.locator(".ctl,.btn").evaluate_all("els=>els.every(el=>el.offsetHeight===32)")
        expect(graph.get_by_role("group", name="Map controls").get_by_role("button", name="Expand graph")).to_be_visible()
        drawer = page.get_by_role("complementary", name="Inspector")
        expect(drawer.get_by_role("heading", name=re.compile("^Synthetic decision"))).to_be_visible()
        expect(drawer.get_by_text("Full synthetic Wiki body.", exact=True)).to_be_visible()
        expect(drawer.locator("article img")).to_have_count(0)
        expect(drawer.get_by_text("instance of", exact=True)).to_be_visible()
        box = drawer.bounding_box()
        assert abs(box["x"]+box["width"]-page.viewport_size["width"])<2
        assert box["y"]==0 and box["height"]>=page.viewport_size["height"]-2 and abs(box["width"]-min(max(420,page.viewport_size["width"]*.44),680,page.viewport_size["width"]-58))<2

        # Page-scoped pins stay outside graph state, search and navigation.
        link = drawer.get_by_role("link", name=re.compile("synthetic.json"))
        expect(link).to_have_attribute("href", f"https://github.com/sample/raw/blob/{RAW}/mcp/synthetic.json#L2-L4")
        expect(link).to_have_attribute("rel", "noopener noreferrer")
        expect(link).to_contain_text("[^src-test] group 1")
        expect(drawer.locator(".wiki-claim")).to_have_count(2)
        expect(drawer.locator(".wiki-claim").first).to_contain_text("From 2025-03-01")
        expect(drawer.locator(".wiki-claim").last).to_contain_text("[^lineage][^ambiguous]")
        notes = drawer.get_by_role("button", name="Source 1 [^src-test]", exact=True)
        expect(notes).to_have_count(2)
        expect(drawer.locator(".wiki-cite")).to_have_count(2)
        notes.first.press("Enter")
        expect(link).to_be_focused()
        expect(drawer.get_by_role("button", name="Close inspector")).to_be_in_viewport()
        expect(drawer.get_by_text("decision · 2025-03-01 onward · replaces #old · [^src-test]")).to_be_visible()
        expect(drawer.get_by_role("link", name=re.compile("indirect.json"))).to_have_count(0)
        expect(drawer.get_by_text("1 unresolved · 1 unknown origin")).to_be_visible()
        expect(drawer.get_by_text("predecessor unresolved · [^lineage] origin unknown [^ambiguous] unresolved")).to_be_visible()
        expect(drawer.get_by_role("link", name=re.compile("lineage.json"))).to_contain_text("origin unknown")
        expect(drawer.get_by_role("link", name=re.compile("ambiguous.json"))).to_have_count(0)
        drawer.get_by_text("Other page references (2)").click()
        expect(drawer.get_by_role("link", name=re.compile("ambiguous.json"))).to_be_visible()
        expect(drawer.get_by_role("link", name=re.compile("indirect.json"))).to_have_attribute(
            "href", f"{ORIGIN}/git/sample/raw/blob/{RAW}/mcp/indirect.json#L2-L4")
        expect(drawer.get_by_role("link", name=re.compile("indirect.json"))).to_be_visible()
        assert "synthetic.json" not in page.evaluate("JSON.stringify(graph)")
        expect(page.locator('img[src*="invalid.example"]')).to_have_count(0)
        expect(style).to_have_value("relational")
        drawer.get_by_role("button", name="Close inspector").click()
        expect(drawer).to_have_count(0)

        assert page.evaluate("""() => {
            const nodes=[{title:"Aurora update",path:"wiki/a.md"},
              {title:"Alix Marie Nève",type:"person",aliases:["Lex"],path:"wiki/people/alix.md"},
              {title:"Coast",type:"project",aliases:["Aurora"],path:"wiki/projects/coast.md"}];
            return ["Alix Neve","Lex","Aurora","wiki/people/"].map(q=>pageMatches(nodes,q)[0].title);
        }""") == ["Alix Marie Nève", "Alix Marie Nève", "Coast", "Alix Marie Nève"]
        search.fill("synthetic.json")
        expect(page.locator("#matches")).to_have_text("No page or path matches.")
        search.fill("Synthetic dependency")
        search.press("Enter")
        expect(page).to_have_url(re.compile(r"#graph/atlas/test-link$"))
        expect(drawer.get_by_role("heading", name="Synthetic dependency", exact=True)).to_be_visible()
        expect(drawer.get_by_text("Full synthetic Wiki body.", exact=True)).to_be_visible()
        expect(link).to_have_count(0)
        expect(drawer.get_by_text("has instance", exact=True)).to_be_visible()
        expect(drawer.locator(".wiki-cite")).to_have_count(0)
        expect(drawer.locator(".wiki-reading")).to_contain_text("[^src-test]")
        drawer.get_by_role("button", name="Close inspector").press("Enter")
        expect(page.get_by_role("button", name="Inspector", exact=True)).to_be_focused()
        expect(drawer).to_have_count(0)
        # Re-rendering a closed drawer at an existing deep link must not reopen it.
        page.get_by_label("Color by").select_option("type")
        expect(drawer).to_have_count(0)
        style.select_option("graph")
        expect(graph.get_by_role("heading")).to_have_count(0)
        expect(atlas.locator(".atlas-page")).to_have_count(2)
        expect(atlas.locator(".atlas-edge")).to_have_count(1)
        page.get_by_role("checkbox", name="Unlinked pages (1)").check()
        expect(atlas.locator(".atlas-page")).to_have_count(3)
        page.get_by_role("checkbox", name="Index links").check()
        expect(atlas.locator(".atlas-edge")).to_have_count(2)
        page.get_by_role("checkbox", name="Index links").uncheck()
        page.get_by_role("checkbox", name="Unlinked pages (1)").uncheck()

        navigation = page.get_by_role("navigation", name="Views")
        expect(navigation.locator(".rail-label")).to_have_text(["Knowledge Map", "Ideas", "Skills", "Architecture", "Monitoring"])
        rail = page.locator(".workspace-rail")
        before = rail.bounding_box()
        first_item = navigation.locator(".nav-i").first.bounding_box()
        expect(rail.locator(".brand-name svg")).to_be_visible()
        expect(page.locator("#wiki-atlas")).to_have_css("background-image", "none")
        navigation.get_by_role("link", name="Ideas").click()
        expect(page.locator(".idea-page")).to_be_visible()
        # The response replaces the rail along with the page. Measure the loaded view.
        rows = page.locator(".idea-row")
        expect(rows).to_have_count(3)
        expect(rail).to_have_css("width", f"{before['width']}px")
        after = navigation.locator(".nav-i").first.bounding_box()
        assert after == first_item, (first_item, after)
        expect(rows.nth(2).locator(".ir-kind")).to_have_text("Automation")
        page.locator("#ir-search").fill("exploratory")
        expect(rows).to_have_count(1)
        rows.first.click()
        expect(page.locator(".ir-bar")).to_contain_text("Exploratory")
        expect(page.locator(".ir-step")).to_contain_text("Question to explore")
        expect(page.locator(".ir-step")).not_to_contain_text("First step")
        page.get_by_role("button", name="Accept", exact=True).click()
        expect(page.locator(".ir-foot")).to_contain_text("for reflection")
        page.get_by_role("button", name="Cancel", exact=True).click()
        page.locator("#ir-search").fill("")
        rows.filter(has_text="Synthetic proposal").click()
        expect(page.locator(".ir-bar")).to_contain_text("Practical")
        expect(page.locator(".ir-step")).to_contain_text("First step")
        expect(page.locator(".ir-find")).to_have_css("height", "32px")
        for theme in ("Dark", "Light"):
            page.get_by_role("button", name=theme, exact=True).click()
            check_review_style(page.locator(".idea-page"))
        page.locator("#idea-note").fill("Feedback")
        page.locator('[data-arg="comment"]').click()
        expect(page.locator("#idea-note")).to_have_value("")
        assert idea_events == ["Feedback"]
        expect(page.locator(".ir-content h2")).to_have_text("Synthetic proposal")
        expect(page.locator(".ir-step")).to_contain_text("Try")
        expect(page.locator(".ir-content a[href]")).to_have_count(0)
        page.locator('[data-arg="dismiss"]').click()
        expect(page.get_by_role("button", name="Dismiss idea", exact=True)).to_be_visible()
        page.get_by_role("button", name="Cancel", exact=True).click()
        expect(page.locator("#idea-note")).to_be_visible()
        navigation.get_by_role("link", name="Architecture").click()
        expect(page.get_by_role("heading", name="Architecture", exact=True)).to_be_visible()
        views = page.get_by_role("group", name="Architecture view")
        expect(views.get_by_role("button", name="Memory")).to_have_attribute("aria-pressed", "true")
        components = page.get_by_role("group", name="Memory diagram")
        check_architecture_map(page, views)
        expect(components.get_by_role("button", name=re.compile(r"^File imports$"))).to_have_count(1)
        key = page.get_by_role("button", name="Legend", exact=True)
        key.click()
        arrow_legend = page.get_by_role("group", name="Arrow legend")
        expect(arrow_legend.locator(".arch-legend-item")).to_have_text(
            ["Main flow", "Supporting flow", "Dependency", "Browser automation"]
        )
        for kind in ("major", "standard", "secondary", "browser"):
            expect(arrow_legend.locator(f".arch-edge.{kind}")).to_have_count(1)
        expect(page.locator("#arch-legend")).to_contain_text("Arrows show direction")
        page.locator(".arch-page h1").click()
        expect(arrow_legend).to_be_hidden()
        direction = page.get_by_role("group", name="Reading direction")
        expect(direction.get_by_role("button", name="Left → right")).to_have_attribute("aria-pressed","true")
        expect(direction.locator("button svg")).to_have_count(2)
        assert not direction.inner_text().strip()
        direction.get_by_role("button", name="Top → bottom").click()
        stages = components.locator(".arch-zone-name")
        expect(stages).to_have_count(4)
        vertical_order = stages.evaluate_all("(labels) => labels.slice(0,4).map(n=>n.getBoundingClientRect().top)")
        assert vertical_order == sorted(set(vertical_order))
        agent_names = ("ChatGPT","Claude.ai","Memini CLI","Codex","Claude Code")
        for agent in agent_names:
            card = components.get_by_role("button", name=agent, exact=True)
            expect(card).to_be_visible()
            expect(card.locator(".arch-dot")).to_have_count(0)
        expect(components.get_by_text("OpenClaw")).to_have_count(0)
        extractor = components.get_by_role("button", name="Extractor ChatGPT · Export published")
        expect(extractor.locator(".arch-dot.ok")).to_have_count(1)
        expect(extractor.locator(".arch-node-icon")).to_have_count(1)
        # Focusing a node below the fold scrolls the page before activation.
        extractor.scroll_into_view_if_needed()
        extractor.focus()
        diagram_before = components.bounding_box()
        extractor.press("Enter")
        expect(page.get_by_text(re.compile(r"publishes a best-effort batch and checkpoint to extractors/chatgpt/daily/"))).to_be_visible()
        drawer=page.get_by_role("region",name="Component details")
        expect(drawer).to_have_css("position","fixed")
        diagram_after = components.bounding_box()
        assert abs(drawer.bounding_box()["width"]-page.viewport_size["width"]*.5)<2
        expect(drawer.locator(".dm-week button")).to_have_count(7)
        # Compare rendered colors across the diagram, drawer and standalone views.
        def palette():
            return page.evaluate("""() => {
                const css = (selector, pseudo) => getComputedStyle(document.querySelector(selector), pseudo);
                const cost = css('.dm-pillar').backgroundColor;
                const failed = css('.dm-pillar i').backgroundColor;
                const prior = css('.prior-key','::before').backgroundColor;
                return [cost, failed, prior, css('.dm-legend span','::before').backgroundColor,
                    css('.failed-cost','::before').backgroundColor];
            }""")

        drawer_palette = palette()
        assert len(set(drawer_palette[:3])) == 3
        assert drawer_palette[:2] == drawer_palette[3:]
        status_colors = components.evaluate("""svg => ['ok','warn','fail'].map(t =>
            getComputedStyle(svg.querySelector('.arch-dot.'+t)).fill)""")
        assert drawer_palette[1] == status_colors[2]
        expect(drawer.locator(".dm-bar")).to_have_count(7)
        expect(drawer.get_by_role("link",name="Open Costs")).to_have_attribute("href","#monitoring/costs/ChatGPT")
        expect(drawer.get_by_role("link",name="Open Health")).to_have_attribute("href","#monitoring/health/ChatGPT")
        assert all(abs(diagram_before[k]-diagram_after[k])<1 for k in ("x","y","width","height")), (diagram_before,diagram_after)
        expect(drawer.get_by_role("region",name="Execution history").get_by_text("Raw export checkpoint", exact=True)).to_be_visible()
        box=drawer.bounding_box()
        assert abs(box["x"]+box["width"]-page.viewport_size["width"])<2
        assert box["y"]==0 and box["height"]>=page.viewport_size["height"]-2
        drawer.get_by_role("button", name="Close details").click()
        expect(components.get_by_role("button", name="ChatGPT", exact=True).locator(".arch-node-icon")).to_have_count(1)
        expect(components.locator(".arch-edge.browser")).to_have_count(1)
        expect(components.locator("text.arch-edge-label").filter(has_text="Chrome")).to_be_visible()
        projects = components.get_by_role("button", name=re.compile(r"^Project repositories$"))
        raw = components.get_by_role("button", name=re.compile(r"^Raw ·"))
        expect(projects.locator(".arch-node-icon ellipse")).to_have_count(1)
        observer = components.get_by_role("button", name="example-inventory")
        expect(observer.locator(".arch-node-icon ellipse")).to_have_count(1)
        collectors = components.get_by_role("button", name=re.compile(r"^File imports$"))
        portfolio = components.get_by_role("button", name=re.compile(r"^Portfolio ·"))
        mail = components.get_by_role("button", name=re.compile(r"^Mail ·"))
        for upstream in (observer, collectors, extractor, portfolio, mail):
            bounds = upstream.evaluate("el => el.getBoundingClientRect().toJSON()")
            assert bounds["height"] > 0 and bounds["y"] > raw.evaluate("el => el.getBoundingClientRect().bottom")
        expect(components.get_by_text("Read backup", exact=True)).to_have_count(0)
        search = components.get_by_role("button", name="Search index · Unobserved")
        expect(search.locator(".arch-dot.off")).to_have_count(1)
        search.click()
        usage = drawer.get_by_role("region", name="Cloud usage")
        expect(usage).to_contain_text("49.4 MB")
        expect(usage).to_contain_text("150.0 MB")
        expect(usage.get_by_role("link")).to_have_attribute("href", "#monitoring/cloud")
        drawer.get_by_role("button",name="Close details").click()
        collectors.click()
        expect(drawer).to_contain_text("Each configured instance owns its checkpoint")
        drawer.get_by_role("button", name="Close details").click()
        portfolio.click()
        expect(drawer).to_contain_text("Example git-snapshot instance")
        drawer.get_by_role("button", name="Close details").click()
        mail.click()
        expect(page.locator("#arch-inspector")).to_contain_text("local Swift helper")
        expect(page.locator("#arch-inspector")).to_contain_text("Bring your own collector")
        page.get_by_role("button", name="Close details").click()
        expect(components.get_by_text("Portfolio", exact=True)).to_be_visible()
        dreamer=components.get_by_role("button", name="Dreamer · Last run failed")
        assert dreamer.bounding_box()["y"] < raw.bounding_box()["y"]
        expect(dreamer.locator(".arch-dot.fail")).to_have_count(1)
        dreamer.press("Enter")
        expect(drawer).to_contain_text("Checks repeated cited statements")
        expect(drawer).to_contain_text("Optional instance guidance")
        expect(drawer.get_by_role("region",name="Execution history").get_by_role("link",name=re.compile("Rome"))).to_have_count(1)
        expect(drawer.get_by_text("Informational backlog.")).to_be_visible()
        drawer.get_by_role("button",name="Close details").click()
        indexer = components.get_by_role("button", name="Indexer · Matches observed wiki")
        expect(indexer.locator(".arch-dot.ok")).to_have_count(1)
        assert indexer.bounding_box()["x"] > components.locator('[data-arg="wiki"]').bounding_box()["x"]
        indexer.press("Enter")
        details = page.get_by_role("region", name="Component details")
        expect(usage).to_contain_text("Indexer + Atlas reads")
        expect(usage).to_contain_text("1.4 MB")
        expect(details.get_by_text("Synthetic Indexer observation")).to_be_visible()
        expect(details.get_by_text("Worker revision matches Wiki. Live database unverified.")).to_be_visible()
        details.get_by_role("button", name="Close details").click()
        alerts = page.get_by_role("region", name="Active alerts")
        expect(alerts.get_by_role("button", name=re.compile("Dreamer checkpoint"))).to_have_count(0)
        encoder = alerts.get_by_role("button", name="Query encoder · Unavailable")
        expect(encoder.locator(".arch-dot.warn")).to_have_count(1)
        encoder.click()
        expect(usage).to_contain_text("443 ms")
        expect(usage).to_contain_text("1 / 100 (1.00%)")
        expect(usage).to_contain_text("worker limit 1")
        expect(usage).to_contain_text("101.4 MB")
        expect(usage).to_contain_text("20 observed hours")
        expect(details.get_by_text("Probe unavailable.")).to_be_visible()
        details.get_by_role("button", name="Close details").click()
        direction = page.get_by_role("group", name="Reading direction")
        direction.get_by_role("button", name="Left → right").click()
        assert extractor.bounding_box()["x"] > raw.bounding_box()["x"]
        collisions = components.evaluate("""svg=>{
            const nodes = [...svg.querySelectorAll('.arch-node-box')];
            const labels = [...svg.querySelectorAll('.arch-edge-label')];
            return labels.flatMap(label => {
                const a = label.getBoundingClientRect();
                return nodes.filter(node => {
                    const b = node.getBoundingClientRect();
                    return !(a.right+3<b.left || b.right+3<a.left || a.bottom+3<b.top || b.bottom+3<a.top);
                }).map(node => [label.textContent, node.parentNode.dataset.arg]);
            });
        }""")
        assert not collisions, collisions
        expect(projects.locator(".arch-dot")).to_have_count(0)
        direction.get_by_role("button", name="Top → bottom").click()
        views.get_by_role("button", name="Deployment").click()
        deployment = page.get_by_role("group", name="Deployment diagram")
        for label in ("Search + graph", "Wiki + changes", "Query encoder", "Ideas API"):
            expect(deployment.locator("text").filter(has_text=re.compile("^" + re.escape(label) + "$"))).to_be_visible()
        deployment.locator('[data-arg="mcp"]').click()
        expect(usage).to_contain_text("1,420")
        expect(usage).to_contain_text("Server errors (5xx)3")
        drawer.get_by_role("button",name="Close details").click()
        for title in ("Portfolio", "Mail"):
            expect(deployment.get_by_role("button", name=re.compile("^" + title + " ·"))).to_have_count(1)
        deployment.get_by_role("button", name=re.compile(r"^Mail ·")).click()
        expect(page.locator("#arch-inspector")).to_contain_text("local Swift helper")
        expect(page.locator("#arch-inspector")).to_contain_text("Bring your own collector")
        page.get_by_role("button", name="Close details").click()
        expect(deployment.get_by_role("button", name=re.compile(r"^File imports$"))).to_have_count(1)
        key.click()
        expect(arrow_legend).to_be_visible()
        key.click()
        expect(arrow_legend).to_be_hidden()
        expect(deployment.locator(".arch-edge.browser")).to_have_count(1)
        expect(deployment.get_by_role("button", name="Codex", exact=True).locator(".arch-node-icon")).to_have_count(1)
        for environment in ("Agents and identity", "Mac worker", "Private GitHub", "Supabase"):
            expect(deployment.get_by_text(environment, exact=True)).to_be_visible()
        for agent in agent_names:
            expect(deployment.get_by_role("button", name=agent, exact=True)).to_be_visible()
        expect(deployment.locator('.arch-edge.major[data-from="dream"][data-to="wiki"]')).to_have_count(1)
        expect(deployment.get_by_role("button", name="Wiki · Unobserved").locator(".arch-node-icon ellipse")).to_have_count(1)
        expect(deployment.get_by_role("button", name="example-inventory").locator(".arch-node-icon ellipse")).to_have_count(1)
        direction.get_by_role("button", name="Top → bottom").click()
        assert deployment.get_by_text("Mac worker", exact=True).bounding_box()["y"] > deployment.get_by_text("Agents and identity", exact=True).bounding_box()["y"]
        direction.get_by_role("button", name="Left → right").click()
        deployment.get_by_text("Mac worker", exact=True).click()
        expect(page.locator("#arch-inspector")).to_contain_text("LaunchAgents")
        page.locator("#arch-inspector button").first.click()
        check_architecture_scale(page, views)
        views.get_by_role("button", name="Memory").click()

        navigation.get_by_role("link", name="Monitoring").click()
        expect(page.get_by_role("heading",name="Raw",exact=True)).to_be_visible()
        expect(page.locator(".dm-subnav a")).to_have_text(["Raw","Cloud","Costs","Quality","Health"])
        expect(page.get_by_text("includes the initial repository import",exact=False)).to_be_visible()
        expect(page.locator(".raw-heat")).to_have_count(2)
        expect(page.locator(".raw-chart")).to_have_count(2)
        expect(page.locator(".raw-panel").first).to_contain_text("14 files")
        expect(page.locator(".raw-panel").nth(1)).to_contain_text("8.6 MB")
        page.locator(".raw-review summary").click()
        expect(page.get_by_text("0123456789")).to_be_visible()
        original_view = page.viewport_size
        for width in (800,1125,1280,1440):
            page.set_viewport_size({"width":width,"height":920})
            assert page.locator(".raw-panel,.raw-heat,.raw-queue").evaluate_all(
                "els=>els.every(el=>el.clientWidth+1>=el.scrollWidth)")
        page.set_viewport_size(original_view)
        navigation.get_by_role("link",name="Costs",exact=True).click()
        expect(page.get_by_role("heading", name="Costs", exact=True)).to_be_visible()
        expect(page.get_by_role("heading", name="Cost by component")).to_be_visible()
        capacity = page.get_by_role("region", name="Supabase capacity")
        expect(capacity).to_have_count(0)
        navigation.get_by_role("link",name="Quality",exact=True).click()
        expect(page.get_by_role("heading",name="Retrieval quality")).to_be_visible()
        expect(page.locator(".quality .dm-kpi")).to_contain_text("80 of 100 questions")
        expect(page.locator(".quality .dm-kpi")).to_contain_text("+16.0 pp")
        page.get_by_label("Language",exact=True).select_option("es")
        expect(page.locator(".quality .dm-kpi")).to_contain_text("20 of 25 questions")
        expect(page.locator(".quality")).to_contain_text("8 / 8")
        expect(page.locator(".quality")).to_contain_text("cccccccc")
        expect(page.get_by_role("heading",name="Passage coverage")).to_be_visible()
        expect(page.get_by_role("row", name="Markers and direct citations 5 1 3 2 3")).to_be_visible()
        expect(page.locator(".quality")).to_contain_text("2m 5s")
        page.get_by_label("Language",exact=True).select_option("all")
        navigation.get_by_role("link",name="Cloud",exact=True).click()
        expect(page.get_by_role("heading",name="Cloud",exact=True)).to_be_visible()
        expect(capacity).to_contain_text("E5 uses 101.4 MB")
        expect(page.locator(".cloud-storage")).to_contain_text("100 days to the database limit")
        expect(page.locator(".cloud-chart .dm-bar")).to_have_count(24)
        expect(page.locator(".cloud-chart .dm-bar.zero")).to_have_count(1)
        expect(page.locator(".cloud-chart .dm-bar.unknown")).to_have_count(2)
        page.get_by_role("combobox",name="Cloud period").select_option("30")
        page.get_by_role("combobox",name="Cloud metric").select_option("database")
        check_dashboard_fit(page,".cloud-chart",".dm-axis")
        page.locator(".cloud-chart .dm-bar").last.focus()
        expect(page.locator(".cloud-chart .dm-readout")).to_contain_text("350.0 MB")
        page.get_by_role("region",name="Query encoder").get_by_role("button",name="Inspect").click()
        expect(usage).to_contain_text("443 ms")
        expect(usage).to_contain_text("1 / 100 (1.00%)")
        expect(usage).to_contain_text("worker limit 1")
        expect(drawer.get_by_role("link",name="Open Quality")).to_have_attribute("href","#monitoring/quality")
        usage.get_by_role("link",name="Open Cloud").click()
        expect(capacity).to_contain_text("Warning · 70%")
        expect(capacity).to_contain_text("Critical · 90%")
        expect(capacity).to_contain_text("Stale · 2.29%")
        expect(capacity).to_contain_text("47 responses without sizes")
        expect(capacity.get_by_role("link")).to_have_attribute("href", re.compile("^https://supabase.com/dashboard$"))
        navigation.get_by_role("link",name="Costs",exact=True).click()
        expect(page.locator(".dm-kpi").get_by_text("$0.12",exact=True)).to_have_count(2)
        expect(page.get_by_role("heading",name="Change by component")).to_be_visible()
        assert palette() == drawer_palette
        page.get_by_role("button", name="Dark", exact=True).click()
        night = palette()
        assert night != drawer_palette and night[:2] == night[3:]
        page.get_by_role("button", name="Light", exact=True).click()
        assert page.evaluate("dCompare({usd:42,priced:7},{usd:28,priced:7}).price") == 14
        assert page.evaluate("dCompare({usd:42,priced:7},{usd:30,priced:5}).volume") == 12
        assert page.evaluate("dCompare({usd:42,priced:7},{usd:null,priced:0}).delta") is None
        page.locator(".dm-delta").first.click()
        expect(page.get_by_role("heading",name="What changed in ChatGPT?")).to_be_visible()
        page.get_by_role("link",name="Inspect run health").click()
        expect(page.get_by_role("combobox",name="Health component")).to_have_value("ChatGPT")
        expect(page.locator(".dm-fresh")).to_contain_text("Delayed")
        navigation.get_by_role("link",name="Costs",exact=True).click()
        expect(page.locator(".dm-subnav svg")).to_have_count(0)
        page.get_by_role("combobox",name="Cost period").select_option("30")
        expect(page.locator(".dm-bar")).to_have_count(30)
        check_dashboard_fit(page,".dm-chart",".dm-axis")
        page.locator(".dm-bar").last.focus()
        expect(page.locator(".dm-chart .dm-readout")).to_contain_text("1/1 priced")
        page.get_by_role("button", name="Monthly",exact=True).click()
        expect(page.locator(".dm-bar")).to_have_count(12)
        check_dashboard_fit(page,".dm-chart",".dm-axis")
        expect(page.get_by_role("combobox",name="Reporting month")).to_be_visible()
        page.get_by_role("button",name="Daily",exact=True).click()
        page.get_by_role("combobox",name="Component",exact=True).select_option("ChatGPT")
        page.get_by_role("button",name=re.compile("^ChatGPT ›")).click()
        expect(page.get_by_role("dialog").get_by_text("$0.12",exact=True)).to_be_visible()
        page.get_by_role("dialog").get_by_role("button",name="Close").click()
        navigation.get_by_role("link",name="Health",exact=True).click()
        expect(page.get_by_role("heading",name="Health",exact=True)).to_be_visible()
        expect(capacity).to_have_count(0)
        expect(page.locator(".dm-now").get_by_role("link",name="Open Cloud")).to_have_attribute("href","#monitoring/cloud")
        expect(page.get_by_text("Supabase · Healthy test quota")).to_have_count(0)
        # Missing receipts and an obsolete credential flag cannot prove a setup failure.
        expect(page.locator(".dm-now")).not_to_contain_text("Mail & Calendar")
        expect(navigation.locator('a[href="#monitoring/health"] .health-dot')).to_be_visible()
        page.get_by_role("combobox",name="Health period").select_option("30")
        expect(page.locator(".dm-dates span")).to_have_count(30)
        check_dashboard_fit(page,".dm-matrix",".dm-dates span")
        expect(page.locator(".dm-now")).not_to_contain_text("Mail & Calendar")
        assert page.locator(".dm-key").evaluate("""el=>['pass','setup','danger'].map(t =>
            getComputedStyle(el.querySelector('.'+t)).color)""") == status_colors
        page.locator(".dm-cell.pass").first.click()
        expect(page.get_by_role("dialog")).to_be_visible()
        page.keyboard.press("Escape")
        page.get_by_role("link",name=re.compile("^Dreamer history")).click()
        costs = page.get_by_role("region", name="Dreamer costs")
        expect(costs.get_by_text("$0.12500", exact=True)).to_be_visible()
        expect(costs.get_by_text("Unknown", exact=True)).to_be_visible()
        expect(costs.get_by_text("7 s", exact=True)).to_be_visible()
        expect(costs.get_by_text("1 of 2 calls", exact=True)).to_have_count(2)
        provider = costs.get_by_role("row").filter(has_text="codex")
        expect(provider.get_by_text("Unavailable")).to_be_visible()
        expect(costs.get_by_role("link", name="Open Grafana")).to_have_attribute("href", GRAFANA)
        expect(page.get_by_role("heading", name="Synthetic Dreamer retry")).to_be_visible()
        expect(page.get_by_text("1 of 2 provider calls", exact=True)).to_be_visible()
        page.get_by_role("button", name=re.compile("^Retry delay")).click()
        expect(page.get_by_text("Synthetic backoff", exact=True)).to_be_visible()

        page.goto(ORIGIN + "/#system")
        expect(page.get_by_role("heading", name="Architecture", exact=True)).to_be_visible()
        expect(navigation.get_by_role("link", name="Architecture")).to_have_attribute("aria-current", "page")
        navigation.get_by_role("link", name="Monitoring").click()
        page.get_by_role("link",name=re.compile("^Dreamer history")).click()
        page.get_by_role("link", name=re.compile("Synthetic Dreamer retry")).click()
        expect(page).to_have_url(re.compile(r"#runs/smoke-run$"))
        page.evaluate("() => { runs()[0].documentChecks={invalid:0,claude:{configured:1,reads:1,searches:0,unavailable:0,pinned:1}}; render() }")
        expect(page.get_by_role("region", name="Document activity")).to_contain_text("1 read")
        expect(page.get_by_role("region", name="Document activity")).to_contain_text("one connector per session")
        page.evaluate("() => { delete runs()[0].documentChecks; render() }")
        expect(page.get_by_role("heading", name="Monitoring")).to_be_visible()
        expect(page.get_by_role("heading", name="Synthetic Dreamer retry")).to_be_visible()
        navigation.get_by_role("link", name="Architecture").click()
        page.get_by_role("button", name="Dark", exact=True).click()
        expect(page.locator("html")).to_have_class(re.compile(r"\bdark\b"))
        for view in ("Deployment", "Ideas", "Memory"):
            views.get_by_role("button", name=view, exact=True).click()
            assert not page.locator(".arch-graph").evaluate(ARCH_GEOMETRY)
        page.locator('.arch-node[data-arg="dream"]').press("Enter")
        page.locator('.arch-peers[aria-label="Related operations"] [data-arg="docChecks"]').click()
        check_document_activity(page)
        page.keyboard.press("Escape")
        page.set_viewport_size({"width": 800, "height": 900})
        page.reload()
        expect(page.locator("html")).to_have_class(re.compile(r"\bdark\b"))
        assert page.evaluate("document.documentElement.scrollWidth <= window.innerWidth")
        assert observed_endpoints == set(fixtures), observed_endpoints

        navigation.get_by_role("link", name="Architecture").click()
        expect(page.get_by_role("group", name="Memory diagram")).to_be_visible()
        assert page.get_by_role("region", name="Memory diagram viewport").evaluate(
            "(element) => element.scrollWidth <= element.clientWidth+1"
        )
        failed_endpoints.add("/api/graph")
        with page.expect_response(lambda response: response.url == ORIGIN + "/api/graph") as refused:
            page.get_by_role("button", name="Refresh", exact=True).click()
        assert refused.value.status == 503
        navigation.get_by_role("link", name="Knowledge Map", exact=True).click()
        expect(page.get_by_role("status")).to_have_text("The current wiki and forget policy could not be verified.")
        expect(page.get_by_role("heading", name=re.compile("^Synthetic decision"))).to_have_count(0)
        failed_endpoints.clear()
        check_monitoring_configuration(context, record_page_error)
        check_phone(browser, route_request, record_page_error)
        check_production_scale(context, record_page_error)
        check_standalone(browser)
        assert not page_errors, page_errors
        assert not unexpected_requests, unexpected_requests


def check_monitoring_configuration(context, record_page_error):
    page = context.new_page()
    page.on("pageerror", record_page_error)
    config = {"costs": False, "cloud": False}
    status = {**STATUS, "monitoring": config, "grafanaUrl": None,
              "signals": [s for s in STATUS["signals"] if not s["key"].startswith("quota-")]}
    runs = {**RUNS, "monitoring": config, "grafanaUrl": None}
    outage = False

    def serve(route):
        if outage:
            route.fulfill(status=503, json={"error": "Synthetic outage"})
        else:
            route.fulfill(json=runs if route.request.url.endswith("/runs") else status)

    page.route("**/api/runs", serve)
    page.route("**/api/status", serve)
    menu = page.locator(".dm-subnav a")
    page.goto(ORIGIN + "/#monitoring/costs/Dreamer")
    expect(page).to_have_url(ORIGIN + "/#monitoring/raw")
    expect(menu).to_have_text(["Raw", "Quality", "Health"])
    expect(page.locator("body")).not_to_contain_text("Grafana")
    page.goto(ORIGIN + "/#monitoring/cloud")
    expect(page).to_have_url(ORIGIN + "/#monitoring/raw")
    page.goto(ORIGIN + "/#monitoring/health/Dreamer")
    expect(page.locator(".dm-now")).to_contain_text("Dreamer worker")
    dot = page.locator('.dm-subnav .health-dot')
    expect(dot).to_be_visible()
    page.get_by_role("button", name="Collapse sidebar").click()
    expect(dot).to_be_visible()
    page.get_by_role("button", name="Expand sidebar").click()
    expect(page.locator(".dm-fresh")).to_contain_text("Indexed Wiki revision")
    expect(page.locator(".dm-matrix, [data-act=dmHealthJob]")).to_have_count(0)
    expect(page.locator("body")).not_to_contain_text("Grafana")
    page.get_by_role("link", name=re.compile("^Dreamer history")).click()
    expect(page.get_by_role("region", name="Dreamer costs")).to_contain_text("$0.12500")
    expect(page.get_by_role("link", name=re.compile("Grafana"))).to_have_count(0)
    page.goto(ORIGIN + "/#architecture")
    page.locator('.arch-graph .arch-node[data-arg="index"]').press("Enter")
    drawer = page.locator(".arch-inspector")
    expect(drawer.get_by_role("link", name="Open Quality")).to_be_visible()
    expect(drawer.get_by_role("link", name=re.compile("Open (Cloud|Costs)"))).to_have_count(0)
    expect(drawer).not_to_contain_text("No run snapshot")
    page.get_by_role("button", name="Close details").click()
    page.set_viewport_size({"width": 390, "height": 850})
    page.get_by_role("button", name="Open menu").click()
    expect(menu).to_have_text(["Raw", "Quality", "Health"])
    expect(dot).to_be_visible()
    expect(page.locator(".phone-top .health-dot")).to_be_visible()
    page.set_viewport_size({"width": 1400, "height": 960})

    config["cloud"] = True
    status["supabase"] = {"metrics": []}
    page.reload()
    expect(menu).to_have_text(["Raw", "Cloud", "Quality", "Health"])
    page.goto(ORIGIN + "/#monitoring/cloud")
    expect(page.get_by_role("heading", name="Cloud", exact=True)).to_be_visible()
    expect(page.locator(".quota-grid")).to_contain_text("Waiting for a sample")

    config.update(costs=True, cloud=False)
    page.reload()
    expect(menu).to_have_text(["Raw", "Costs", "Quality", "Health"])
    page.goto(ORIGIN + "/#monitoring/costs/Dreamer")
    expect(menu).to_have_text(["Raw", "Costs", "Quality", "Health"])
    expect(page.locator(".dm-warning")).to_contain_text("Waiting for a Grafana snapshot")
    expect(page.locator(".dm-chart")).to_have_count(0)
    runs["monitor"] = {"at": time.time() - 1800, "read": "Timeout", "export": "OK",
                       "runs": [], "remote": 0, "local": 0}
    page.reload()
    expect(page.locator(".dm-warning")).to_contain_text("Grafana read unavailable")
    expect(page.locator(".dm-warning")).to_contain_text("Stale snapshot")
    expect(page).to_have_url(re.compile(r"#monitoring/costs/Dreamer$"))
    outage = True
    page.get_by_role("button", name="Refresh", exact=True).click()
    expect(page.locator(".dm-warning")).to_contain_text("Run history unavailable")
    expect(menu).to_have_text(["Raw", "Costs", "Quality", "Health"])
    expect(page).to_have_url(re.compile(r"#monitoring/costs/Dreamer$"))
    page.reload()
    expect(page.get_by_role("status")).to_contain_text("Monitoring settings unavailable")
    expect(page).to_have_url(re.compile(r"#monitoring/costs/Dreamer$"))
    outage = False
    page.get_by_role("button", name="Refresh", exact=True).click()
    expect(page.locator(".dm-warning")).to_contain_text("Grafana read unavailable")

    # A setup receipt is actionable. An older success or a legacy token flag cannot override it.
    status["signals"] = [s for s in status["signals"] if s["tone"] != "fail"]
    now = time.time()
    rows = [{"job":"Mail", "state":"ok", "end":now-120, "duration":4, "id":"a"*32, "origin":"Local"}]
    runs["monitor"].update(at=now, read="OK", googleAuthorized=False, runs=rows)
    page.goto(ORIGIN + "/#monitoring/health")
    page.reload()
    mail = page.locator(".dm-mrow").filter(has_text="Mail").locator(".dm-last")
    expect(mail).to_have_text("Success")
    expect(page.locator(".dm-now")).not_to_contain_text("Mail & Calendar")
    expect(dot).to_have_count(0)
    refresh = page.get_by_role("button", name="Refresh", exact=True)
    rows.append(dict(rows[0], state="setup-required", end=now-80, id="b"*32))
    refresh.click()
    expect(mail).to_have_text("Setup needed")
    expect(page.locator(".dm-now")).to_contain_text("Mail & Calendar")
    expect(dot).to_have_count(0)
    rows.append(dict(rows[0], state="error", end=now-40, id="c"*32))
    refresh.click()
    expect(mail).to_have_text("Failed")
    expect(dot).to_be_visible()
    expect(menu.filter(has_text="Health")).to_have_attribute("aria-description", re.compile("Mail & Calendar"))
    rows.append(dict(rows[0], end=now, id="d"*32))
    refresh.click()
    expect(mail).to_have_text("Recovered")
    expect(dot).to_have_count(0)
    expect(page.locator(".dm-now")).not_to_contain_text("Mail & Calendar")
    page.close()


def check_architecture_map(page, views):
    page.locator('.arch-graph .arch-node[data-arg="imports"]').press("Enter")
    expect(page.locator(".arch-inspector")).to_contain_text("memini sources list")
    expect(page.locator(".arch-inspector")).to_contain_text("direct and agent")
    expect(page.locator('.arch-inspector .arch-peers [data-arg="raw"]')).to_have_count(1)
    page.get_by_role("button", name="Close details").click()
    page.locator('.arch-graph .arch-node[data-arg="dream"]').press("Enter")
    expect(page.locator(".arch-inspector")).to_contain_text("Current state review")
    expect(page.locator('.arch-inspector .arch-peers [data-arg="raw"]')).to_contain_text("prior matches for events and tasks")
    expect(page.locator(".arch-inspector")).to_contain_text("creates and updates event pages")
    expect(page.locator(".arch-inspector")).to_contain_text("Daily topic review")
    expect(page.locator(".arch-inspector")).to_contain_text("a later turn on the same topic")
    expect(page.locator(".arch-inspector")).to_contain_text("follow two hops")
    expect(page.locator(".arch-inspector")).to_contain_text("Manual link review")
    expect(page.locator('.arch-inspector .arch-peers [data-arg="db"]').filter(
        has_text="Rank current Wiki neighbors")).to_have_count(1)
    wiki_links = page.locator('.arch-inspector .arch-peers [data-arg="wiki"]')
    expect(wiki_links).to_have_count(2)
    expect(wiki_links.filter(has_text="Explore pinned Wiki links")).to_have_count(1)
    expect(page.locator(".arch-inspector")).to_contain_text("Topic upgrades share the daily limit")
    expect(page.locator(".arch-inspector")).to_contain_text("A second model call")
    expect(page.locator(".arch-inspector")).to_contain_text("People and project backfill")
    expect(page.locator(".arch-inspector")).to_contain_text("New title collisions")
    expect(page.locator(".arch-inspector")).to_contain_text("index highlights project overviews")
    page.get_by_role("button", name="Close details").click()
    page.locator('.arch-graph .arch-node[data-arg="projects"]').press("Enter")
    expect(page.locator(".arch-inspector")).to_contain_text("local clones on the Mac worker")
    page.locator('.arch-peers[aria-label="Related operations"] [data-arg="projectReads"]').click()
    for detail in ("local Git HEAD", "GitHub App", "GitHub CLI", "GitHub MCP", "never switches accounts"):
        expect(page.locator(".arch-inspector")).to_contain_text(detail)
    expect(page.locator('.arch-inspector .arch-peers [data-arg="dream"]').filter(
        has_text="Verify Git revision")).to_have_count(1)
    page.get_by_role("button", name="Close details").click()
    direction = page.get_by_role("group", name="Reading direction")
    expect(views.locator("button")).to_have_text(["Memory", "Ideas", "Deployment"])
    expect(page.locator(".arch-filters, [data-flow]")).to_have_count(0)
    hosts = {
        "Agents and identity": "chatgpt claudeai cli codex claudecode auth review",
        "Mac worker": "ext mail imports portfolio dream index hooks bridge mirror ideator skillWorker",
        "Public registries": "skillSources",
        "Private GitHub": "raw wiki projects observer ideas skillStore",
        "Supabase": "encoder mcp db api",
    }
    host_by_id = {key: host for host, keys in hosts.items() for key in keys.split()}
    shared = set("chatgpt claudeai cli codex claudecode mcp raw wiki db".split())
    expected = {
        "Memory": shared | set("mail imports portfolio ext capture hooks encoder projects observer index dream".split()),
        "Ideas": shared | set("review bridge api ideas mirror pairs ideator draft gates skillWorker skillStore skillSources".split()),
        "Deployment": set(host_by_id),
    }
    required = {
        "Memory": "ext:chatgpt ext:raw raw:dream dream:wiki wiki:index index:db mcp:wiki mcp:db hooks:capture capture:raw",
        "Ideas": "review:bridge bridge:api mcp:api api:ideas api:raw wiki:mirror db:pairs pairs:ideator ideator:draft api:draft draft:gates api:gates gates:api",
        "Deployment": "raw:dream dream:wiki index:db mcp:api mcp:raw bridge:api ideator:api api:ideator api:ideas api:raw",
    }
    toggle = page.get_by_role("button", name="Legend", exact=True)
    panel = page.get_by_role("dialog", name="Diagram legend")
    expect(panel).to_be_hidden()
    before = page.locator(".arch-graph").bounding_box()
    toggle.press("Enter")
    expect(panel).to_be_visible()
    assert page.locator(".arch-graph").bounding_box() == before
    expect(panel.get_by_role("group", name="Status legend").locator(".arch-legend-item")).to_have_text(
        ["Healthy", "Degraded", "Failed", "Unobserved"])
    legend = panel.get_by_role("group", name="Highlight component type")
    expect(legend.locator("button")).to_have_text(["Storage", "API / MCP", "Worker"])
    for kind in ("worker", "storage", "api", "", "worker"):
        if kind != "worker" or legend.locator("button[aria-pressed=true]").count() == 0:
            legend.locator(f'[data-arg="{kind or "api"}"]').press("Enter")
        expect(legend.locator("[aria-pressed=true]")).to_have_count(int(bool(kind)))
        colors = page.locator(".arch-graph").evaluate("""svg=>Object.fromEntries(
            ["api","storage","worker"].map(k=>[k,getComputedStyle(svg.querySelector(".kind-"+k+" .type-mark")).fill]))""")
        assert len(set(colors.values())) == (2 if kind else 1)
        if kind:
            assert list(colors.values()).count(colors[kind]) == 1
        expect(page.locator(".arch-graph .arch-node:visible")).to_have_count(len(expected["Memory"]))
    page.evaluate("refresh()")
    expect(legend.locator('[data-arg="worker"]')).to_be_focused()
    page.keyboard.press("Escape")
    expect(panel).to_be_hidden()
    expect(toggle).to_be_focused()
    assert page.locator(".arch-graph").bounding_box() == before

    for orientation in ("Top → bottom", "Left → right"):
        for view in ("Memory", "Ideas", "Deployment"):
            views.get_by_role("button", name=view, exact=True).click()
            button = direction.get_by_role("button", name=orientation)
            if view == "Ideas":
                expect(button).to_have_attribute("aria-pressed", "true")
            else:
                button.click()
                expect(button).to_be_focused()
            expect(page.locator(".arch-graph")).to_have_count(1)
            diagram = page.get_by_role("group", name=f"{view} diagram", exact=True)
            keys = diagram.locator(".arch-node").evaluate_all("ns=>ns.map(n=>n.dataset.arg)")
            assert len(keys) == len(set(keys)) and set(keys) == expected[view], keys
            expect(page.locator(".arch-page")).not_to_contain_text(re.compile("whatsapp", re.I))
            toggle.click()
            expect(legend.locator('[data-arg="worker"]')).to_have_attribute("aria-pressed", "true")
            panel.get_by_role("button", name="Close legend").click()
            expect(panel).to_be_hidden()
            edges = diagram.locator(".arch-edge").evaluate_all(
                "es=>es.map(e=>[e.dataset.from,e.dataset.to])")
            assert {"cli:mcp", *required[view].split()} <= {a + ":" + b for a, b in edges}
            connected = {"mcp"}
            for _ in keys:
                for a, b in edges:
                    if a in connected or b in connected:
                        connected.update((a, b))
            assert connected == set(keys), (view, connected)
            if view in ("Ideas", "Deployment"):
                assert ["skillSources", "skillWorker"] in edges
                assert ["bridge", "skillWorker"] in edges
                assert ["mirror", "skillWorker"] in edges and ["skillWorker", "skillStore"] in edges
                diagram.locator('.arch-node[data-arg="skillWorker"]').press("Enter")
                expect(page.locator('#arch-inspector a[href="#skills"]')).to_be_visible()
                expect(page.locator('#arch-inspector')).to_contain_text("Read cited spans only")
                expect(page.locator('#arch-inspector')).to_contain_text("Read public indexes")
                expect(page.locator('#arch-inspector')).to_contain_text("SkillEvaluator")
                expect(page.locator('#arch-inspector')).to_contain_text("static checks and usage counts")
                page.keyboard.press("Escape")
            if view == "Ideas":
                diagram.locator('.arch-node[data-arg="draft"]').press("Enter")
                expect(page.locator("#arch-inspector")).to_contain_text("generation preferences")
                page.keyboard.press("Escape")
                expect(diagram.locator('.arch-edge-label').filter(has_text="Only if accepted")).to_have_count(1)
                expect(diagram.locator('.arch-edge-label').filter(has_text="7 tools")).to_have_count(1)
            if view in ("Ideas", "Deployment"):
                target = "gates" if view == "Ideas" else "ideator"
                feedback = diagram.locator(f'.arch-edge[data-from="api"][data-to="{target}"] + .arch-edge-label')
                expect(feedback).to_have_text("Opt-in feedback")
            if view in ("Memory", "Deployment"):
                assert ("projects", "dream") in map(tuple, edges) or ("dream", "projects") in map(tuple, edges)
                expect(diagram.locator('.arch-edge-label').filter(has_text="Read Git")).to_have_count(1)
                edge = diagram.locator('.arch-edge[data-from="dream"][data-to="wiki"]')
                expect(edge).to_have_attribute("marker-start", "url(#arch-arrow-major)")
                expect(edge).to_have_attribute("marker-end", "url(#arch-arrow-major)")
                expect(diagram.locator('.arch-edge-label').filter(has_text="Read / edit")).to_have_count(1)
            errors = diagram.evaluate(ARCH_GEOMETRY)
            assert not errors, (view, orientation, errors)
            positions = diagram.evaluate("""svg=>{
              const zones=[...svg.querySelectorAll('.arch-zone')];
              return Object.fromEntries([...svg.querySelectorAll('.arch-node')].map(n=>{
                const b=n.querySelector('.arch-node-box').getBoundingClientRect();
                const hosts=zones.filter(z=>{const r=z.getBoundingClientRect();
                  return r.left<=b.left && r.right>=b.right && r.top<=b.top && r.bottom>=b.bottom});
                const touches=zones.some(z=>{const r=z.getBoundingClientRect();
                  return r.left<b.right && r.right>b.left && r.top<b.bottom && r.bottom>b.top});
                return [n.dataset.arg,[n.getAttribute('transform'),hosts.map(z=>z.nextElementSibling.textContent),
                    touches,n.classList.contains('kind-storage')]];
              }))
            }""")
            if view == "Deployment":
                assert {k: v[1] for k, v in positions.items()} == {k: [v] for k, v in host_by_id.items()}
            else:
                for key, (_, zones, touches, store) in positions.items():
                    assert (not touches if store else len(zones) == 1), (view, key)
                coords = {k: positions[k][0] for k in shared}
                if view == "Memory":
                    memory = coords
                else:
                    assert coords == memory
    views.get_by_role("button", name="Memory").click()

    drawer = page.get_by_role("region", name="Component details")
    cli = page.locator('.arch-node[data-arg="cli"]')
    cli.press("Enter")
    expect(drawer).to_contain_text("Check search separately")
    expect(drawer.locator('.arch-peers [data-arg="mcp"]')).to_contain_text("MCP")
    for job in ("dream", "index"):
        expect(drawer.locator(f'.arch-peers [data-arg="{job}"]')).to_contain_text("Local supervisor")
    page.keyboard.press("Escape")
    expect(cli).to_be_focused()
    for view in ("Deployment", "Memory"):
        views.get_by_role("button", name=view, exact=True).click()
        worker = page.locator('.arch-node[data-arg="dream"]')
        worker.press("Enter")
        drawer.get_by_role("region", name="Related operations").locator('[data-arg="docChecks"]').click()
        expect(drawer.get_by_role("heading", name="Document checks", exact=True)).to_be_visible()
        expect(drawer).to_contain_text("Mac worker discovers configured read-only tools")
        expect(drawer).to_contain_text("An unavailable page leaves its status unknown")
        peers = drawer.locator('.arch-peers [data-arg="dream"]')
        expect(peers).to_have_count(2)
        expect(peers.first).to_contain_text("Send approved lookup")
        expect(peers.last).to_contain_text("Return untrusted excerpt")
        check_document_activity(page)
        page.keyboard.press("Escape")
        expect(worker).to_be_focused()
    for key, phrase in [("hooks", "before reading or retrying"), ("raw", "historical aliases preserve evidence identity"), ("dream", "validates typed links"), ("dream", "optional progress receipts"), ("dream", "short-lived local page hashes"),
                      ("dream", "duplicates and mixed fragments"), ("wiki", "Capture outcomes stay outside pages and search"), ("wiki", "typed links by stable page ID"), ("wiki", "Only Wiki citations affect Atlas"),
                      ("wiki", "place whole islands"), ("wiki", "Inspector explains territory similarity"),
                      ("index", "Vectors stay on the host"),
                        ("wiki", "groups directly cited passages"),
                        ("wiki", "separates unresolved citations from unknown origins"),
                        ("index", "mutual neighbors for placement"), ("mcp", "type and direction of a Wiki link")]:
        page.locator(f'.arch-node[data-arg="{key}"]').press("Enter")
        expect(drawer).to_contain_text(phrase)
        page.keyboard.press("Escape")
    gateway = page.locator('.arch-node[data-arg="mcp"]')
    gateway.press("Enter")
    expect(drawer).to_contain_text("offers 13 tools")
    expect(drawer).to_contain_text("named mental model")
    expect(drawer).to_contain_text("Explain reads dated Wiki claims")
    expect(drawer).to_contain_text("retry once with the exact code and title")
    expect(drawer).to_contain_text("omit unused Git source definitions")
    expect(drawer).to_contain_text("clear E5 lead with matching excerpt terms")
    expect(drawer).to_contain_text("Relaxed hits still require verification")
    expect(drawer).to_contain_text("no background searches")
    expect(drawer).to_contain_text("Optional shadow comparisons use the same search filters")
    expect(drawer).to_contain_text("original search results stay unchanged")
    expect(drawer).to_contain_text("filters by effective date before the 24-claim limit")
    page.keyboard.press("Escape")
    expect(gateway).to_be_focused()
    gateway.press("Enter")
    drawer.locator('.arch-peers [data-arg="api"]').click()
    expect(drawer.get_by_role("heading", name="Ideas API", exact=True)).to_be_visible()
    expect(drawer.locator('.arch-peers [data-arg="raw"]')).to_contain_text("Only if accepted")
    page.keyboard.press("Escape")
    expect(gateway).to_be_focused()
    gateway.press("Enter")
    drawer.get_by_role("button", name="Show in Ideas").click()
    expect(page.get_by_role("group", name="Ideas diagram")).to_be_visible()
    expect(gateway).to_be_focused()
    page.locator('.arch-node[data-arg="gates"]').press("Enter")
    expect(drawer).to_contain_text("premises")
    expect(drawer).to_contain_text("Exploratory ideas need a fresh perspective")
    expect(drawer).to_contain_text("Practical ideas need feasibility")
    expect(drawer).to_contain_text("Optional extended review")
    for detail in ("BRAIN_EXTENDED_REVIEW=1", "BRAIN_IDEATOR_FEEDBACK=1", "Ideator and the gateway",
                   "private dismissal reasons", "review model"):
        expect(drawer).to_contain_text(detail)
    feedback = drawer.locator('.arch-peers [data-arg="api"]').filter(has_text="Dismissal reasons (opt-in)")
    expect(feedback).to_contain_text("← Ideas API")
    feedback.click()
    expect(drawer).to_contain_text("worker-only read")
    expect(drawer.locator('.arch-peers [data-arg="gates"]').filter(has_text="Dismissal reasons (opt-in)")).to_contain_text("→ Proposal checks")
    page.keyboard.press("Escape")
    for key, text, url in [
        ("api", "Shared MCP gateway totals", "#ideas"),
        ("ideator", "Independent checks", "#ideas"),
        ("rank", "multilingual concepts", "#monitoring/quality"),
        ("index", "Atlas keeps a private vector cache", "#monitoring/cloud"),
        ("sampler", "every six hours", "#monitoring/cloud"),
        ("benchmark", "ranking changes", "#monitoring/quality"),
    ]:
        view = "Ideas" if key in ("api", "ideator") else "Memory"
        views.get_by_role("button", name=view, exact=True).click()
        parent = {"rank": "db", "benchmark": "db", "sampler": "db"}.get(key, key)
        card = page.locator(f'.arch-node[data-arg="{parent}"]')
        card.press("Enter")
        if parent != key:
            drawer.get_by_role("region", name="Related operations").locator(f'[data-arg="{key}"]').click()
        expect(drawer).to_contain_text(text)
        expect(drawer.locator(f'a[href="{url}"]')).to_be_visible()
        if key == "rank":
            for detail in ("Exact person and project names", "word stems on up to 40 passages", "cannot override E5", "current interval",
                           "second exact match on the same page", "declared premise",
                           "Passage mode keeps the audit trail"):
                expect(drawer).to_contain_text(detail)
        if key == "benchmark":
            expect(drawer).to_contain_text("80.0%")
            expect(drawer).to_contain_text("Offline E5")
            expect(drawer).to_contain_text("all markers in one excerpt")
        if key == "index":
            expect(drawer).to_contain_text("bounded metadata refresh")
            expect(drawer).to_contain_text("direct citations for complete passages")
        if key == "ideator":
            expect(drawer).to_contain_text("current cited decisions and preferences")
            expect(drawer).to_contain_text("Ambiguous predecessors stay visible")
            expect(drawer).to_contain_text("1,400 characters per page")
            expect(drawer).to_contain_text("Review gets 3,500")
            expect(card.locator(".arch-dot")).to_have_count(0)
        drawer.get_by_role("button", name="Close details").click()
        expect(card).to_be_focused()
    page.goto(ORIGIN + "/#architecture/ideas")
    expect(page).to_have_url(ORIGIN + "/#architecture")
    expect(page.locator(".arch-graph")).to_have_count(1)



# Look for text outside a card, colliding labels and paths through text or cards.
ARCH_GEOMETRY = """svg=>{
    const all=sel=>Array.from(svg.querySelectorAll(sel));
    const box=e=>e.getBoundingClientRect();
    const overlap=(a,b,gap=2)=>a.right+gap>b.left&&b.right+gap>a.left&&a.bottom+gap>b.top&&b.bottom+gap>a.top;
    const nodes=all('.arch-node-box'), labels=all('.arch-edge-label,.arch-zone-name'), errors=[];
    for(const [i,n] of nodes.entries()){
        if(nodes.slice(i+1).some(m=>overlap(box(n),box(m),1)))errors.push('Cards overlap '+n.parentNode.dataset.arg);
        for(const text of n.parentNode.querySelectorAll('text')){
            const b=box(text),r=box(n);
            if(b.left<r.left+2||b.right>r.right-2||b.top<r.top||b.bottom>r.bottom)
                errors.push('Text leaves card '+text.textContent);
        }
    }
    for(const [i,label] of labels.entries()){
        const a=box(label), other=[...nodes,...labels.slice(i+1)].find(n=>overlap(a,box(n)));
        if(other)errors.push('Label '+label.textContent+' overlaps '+(other.parentNode.dataset.arg||other.textContent));
    }
    for(const edge of all('.arch-edge')){
        const ctm=edge.getScreenCTM(),length=edge.getTotalLength(),hit=new Set();
        const boxes=[...nodes,...labels].map(e=>[box(e),e.parentNode.dataset.arg||e.textContent]);
        for(let d=3;d<length-3;d+=2){
            const {x,y}=edge.getPointAtLength(d).matrixTransform(ctm);
            for(const [r,name] of boxes)if(x>r.left-1&&x<r.right+1&&y>r.top-1&&y<r.bottom+1)hit.add(name);
        }
        if(hit.size)errors.push('Line '+edge.getAttribute('d')+' through '+[...hit]);
    }
    return errors;
}"""


def check_architecture_scale(page, views):
    original=page.viewport_size
    for name in ("Memory","Ideas","Deployment"):
        views.get_by_role("button", name=name).click()
        viewport=page.get_by_role("region",name=f"{name} diagram viewport")
        for direction in ("Top → bottom", "Left → right"):
            page.get_by_role("button", name=direction).click()
            for width,height in ((800,900),(1280,930),(1400,960),(1516,830),(2200,1250),(2200,1900)):
                page.set_viewport_size({"width":width,"height":height})
                # A resize can replace the diagram between locator resolution and measurement.
                for _ in range(30):
                    metrics=viewport.evaluate("""element=>{
                        const svg=element.querySelector('svg'), main=element.closest('.workspace-main');
                        const r=svg.getBoundingClientRect(), box=svg.viewBox.baseVal;
                        const top=element.getBoundingClientRect().top-main.getBoundingClientRect().top+main.scrollTop;
                        return {width:r.width,height:r.height,sourceWidth:box.width,sourceHeight:box.height,
                            availableWidth:element.parentElement.clientWidth,
                            availableHeight:main.clientHeight-top-parseFloat(getComputedStyle(main).paddingBottom),
                            mainWidth:main.clientWidth,hasScroll:element.scrollWidth>element.clientWidth+1};
                    }""")
                    scale=max(.85,min(1,metrics["availableWidth"]/metrics["sourceWidth"],
                                      metrics["availableHeight"]/metrics["sourceHeight"]))
                    if metrics["mainWidth"] and abs(metrics["width"]-scale*metrics["sourceWidth"])<2:
                        break
                    time.sleep(.05)
                context=(name,direction,width,height,metrics,scale)
                assert abs(metrics["width"]-scale*metrics["sourceWidth"])<2,context
                assert abs(metrics["height"]-scale*metrics["sourceHeight"])<2,context
                if metrics["availableWidth"] >= .85*metrics["sourceWidth"]:
                    assert page.locator(".arch-board").evaluate("""board=>
                        board.scrollWidth <= board.clientWidth+1 &&
                        [...board.querySelectorAll('svg.arch-graph')].every(svg =>
                            svg.getBoundingClientRect().width <= board.clientWidth+1)"""),context
                if width==1516 and name=="Memory" and direction=="Left → right":
                    print("Architecture at 1516",metrics)
                    assert metrics["width"]<=metrics["mainWidth"]
                assert not metrics["hasScroll"],context
                assert page.evaluate("document.documentElement.scrollWidth <= window.innerWidth")
    page.set_viewport_size(original)
    views.get_by_role("button", name="Memory").click()
    rail=page.get_by_role("complementary",name="Workspace menu")
    toggle=page.get_by_role("button",name="Collapse sidebar")
    toggle.click()
    expect(page.get_by_role("button",name="Expand sidebar")).to_have_attribute("aria-expanded","false")
    assert rail.bounding_box()["width"]<=60
    page.reload()
    expect(page.get_by_role("button",name="Expand sidebar")).to_be_visible()
    assert rail.bounding_box()["width"]<=60
    page.set_viewport_size({"width":original["width"],"height":580})
    before=rail.bounding_box()
    page.locator(".workspace-main").evaluate("(e)=>e.scrollTop=e.scrollHeight")
    assert page.locator(".workspace-main").evaluate("(e)=>e.scrollTop")>0
    assert rail.bounding_box()==before
    assert page.evaluate("window.scrollY")==0
    page.set_viewport_size(original)
    page.get_by_role("button",name="Expand sidebar").click()
    assert rail.bounding_box()["width"]>180
    # Return to automatic responsive preference for remaining tests.
    page.evaluate("localStorage.removeItem('secondbrain-rail-collapsed')")
    page.reload()
    expect(page.get_by_role("button",name="Collapse sidebar")).to_be_visible()


def check_production_scale(context, record_page_error):
    page = context.new_page()
    page.on("pageerror", record_page_error)
    delayed = []
    fixture = production_scale_graph()
    # Hold only the first response. Slow runs also see the normal minute refresh.
    page.route("**/api/graph", lambda route: route.fulfill(json=fixture))
    page.route("**/api/graph", lambda route: delayed.append(route), times=1)
    failed_run = {**RUNS["runs"][0], "state": "Failed", "tone": "fail"}
    page.route("**/api/runs", lambda route: route.fulfill(json={**RUNS, "worker": "Running", "runs": [failed_run]}))
    page.goto(ORIGIN)
    # Force graph to arrive last. Atlas must still open on the initial render.
    expect(page.get_by_text(RAW[:7], exact=True)).to_be_visible()
    expect(page.get_by_role("navigation").get_by_role("status", name="Running")).to_be_visible()
    assert len(delayed) == 1
    relational_requests = []
    def relational_map(route):
        revision, mode, dims, depth, metric = relational_options(urlsplit(route.request.url).query)
        assert revision == fixture["revision"]
        relational_requests.append((mode, dims, depth, metric))
        route.fulfill(json=build_map(fixture, mode, dims, depth, metric))
    page.route(re.compile(r"/api/relational-map\?"), relational_map)
    preview_requests = []
    def page_preview(route):
        args=parse_qs(urlsplit(route.request.url).query)
        preview_requests.append(args["id"][0])
        route.fulfill(json={"revision":args["revision"][0],"id":args["id"][0],
                            "excerpt":"Curated fixture excerpt explaining the topic and its role in the knowledge base."})
    page.route(re.compile(r"/api/page-preview\?"),page_preview)

    delayed[0].fulfill(json=fixture)
    style = page.get_by_label("Atlas style", exact=True)
    expect(style).to_have_value("relational")
    expect(page.get_by_label("Color by",exact=True)).to_have_value("class:domain")
    atlas = page.get_by_role("group", name="Wiki page network")
    expect(atlas).to_have_attribute("data-territory-engine","relational",timeout=45000)
    expect(atlas.locator(".relational-page")).to_have_count(915)
    print("Relational canvas",atlas.bounding_box(),"viewport",page.viewport_size)
    assert atlas.bounding_box()["height"] > page.viewport_size["height"]*.75
    original_size=page.viewport_size
    page.set_viewport_size({"width":1280,"height":930})
    # Force many distinct keys even when the fixture has one domain.
    page.evaluate("""()=>{
        const list=document.querySelector('.relational-legend')
        for(let i=0;i<32;i++)list.append(list.lastElementChild.cloneNode(true))
        fitLegend()
    }""")
    expect(page.locator(".legend-more")).to_have_text(re.compile(r"\+\d+"))
    assert page.locator(".graph-legend").evaluate("""el=>{
        const r=el.getBoundingClientRect(), summary=el.querySelector('summary').getBoundingClientRect()
        const strip=el.querySelector('.legend-strip')
        return summary.top>=r.top && summary.bottom<=r.bottom && strip.scrollWidth<=strip.clientWidth+1 &&
            [...strip.querySelectorAll('span')].every(item=>getComputedStyle(item).visibility==='hidden' ||
                item.getBoundingClientRect().bottom<=r.bottom)
    }""")
    page.locator(".graph-legend summary").click()
    expect(page.locator(".relational-legend span").last).to_be_visible()
    page.locator(".graph-legend summary").click()
    page.set_viewport_size(original_size)
    assert relational_requests[0][0]=="none" and relational_requests[0][-1]=="relevance"
    # A shared project tag supplies a layout tie across the two islands.
    # Reuse the response, including the paths used for clipping and hit testing.
    islands = page.get_by_label("Island layout", exact=True)
    expect(islands).to_have_value("relations")
    controls = page.get_by_role("group", name="Visualization settings")
    expect(controls.get_by_label("Island layout", exact=True)).to_have_count(1)
    search = page.locator(".graph-search-row").bounding_box()
    group = controls.get_by_label("Group layout", exact=True).bounding_box()
    control = islands.bounding_box()
    color = controls.get_by_label("Color by", exact=True).bounding_box()
    assert abs(search["width"] - controls.bounding_box()["width"]) < 1
    assert search["y"] + search["height"] <= control["y"]
    assert group["y"] == control["y"] == color["y"]
    assert group["x"] < control["x"] < color["x"]
    page.set_viewport_size({"width":390, "height":844})
    settings = page.get_by_role("button", name="Map settings")
    expect(settings).to_be_visible()
    expect(islands).to_be_hidden()
    settings.click()
    expect(islands).to_be_visible()
    settings.click()
    page.set_viewport_size(original_size)
    expect(islands).to_be_visible()
    def placement():
        return atlas.evaluate("""svg => {
            const path = sel => svg.querySelector(sel).getAttribute('d');
            const clip = svg.querySelector('[data-r-label-id]');
            const shape = svg.querySelector('[data-r-id="'+clip.dataset.rLabelId+'"]');
            const ctx = document.createElement('canvas').getContext('2d');
            const paths = new Map([...svg.querySelectorAll('[data-r-id]')].map(e=>[e.dataset.rId,e.getAttribute('d')]));
            return {coast:path('.relational-coast'), page:path('.relational-page'),
                region:path('.relational-region'), country:path('.relational-country'),
                mini:document.querySelector('#r-minimap path').getAttribute('d'),
                clipped:shape.getAttribute('d')===clip.querySelector('clipPath path').getAttribute('d'),
                valid:[...relationalCache.features.values()].every(f=>{
                    const d = paths.get(f.id);
                    return d && ctx.isPointInPath(new Path2D(d),...f.anchor,'evenodd') &&
                        f.bounds[0]>=0 && f.bounds[1]>=0 && f.bounds[2]<=1000 && f.bounds[3]<=600;
                })};
        }""")
    related = placement()
    request_count = len(relational_requests)
    islands.select_option("size")
    compact = placement()
    assert related["clipped"] and related["valid"] and compact["clipped"] and compact["valid"]
    assert all(related[key] != compact[key] for key in ("coast", "country", "region", "page", "mini"))
    islands.select_option("relations")
    assert placement() == related and len(relational_requests) == request_count
    # The territory Inspector explains placement independently of Wiki links.
    atlas.locator(".relational-country").first.dispatch_event("click")
    page.get_by_role("button", name="Inspector", exact=True).click()
    explanation = page.get_by_role("region", name="Island placement")
    expect(explanation).to_contain_text("Shared project · Secondary")
    expect(explanation.locator("details")).to_have_js_property("open", True)
    expect(page.get_by_role("region", name="Territory pages")).to_be_visible()
    islands.select_option("size")
    expect(explanation).to_contain_text("Size packs islands by area")
    islands.select_option("relations")
    expect(explanation).to_contain_text("Shared project · Secondary")
    explanation.get_by_role("button").first.click()
    expect(explanation).to_have_count(0)
    page.get_by_role("button", name="Inspector", exact=True).click()
    expect(explanation).to_contain_text("Shared project · Secondary")
    page.get_by_role("button", name="Close inspector").click()
    page.get_by_role("button", name="Fit", exact=True).click()
    expect(atlas).to_have_attribute("data-zoom","1")
    assert len(relational_requests) == request_count
    expect(page.get_by_role("group", name="View", exact=True)).to_have_count(0)
    style.select_option("graph")
    expect(islands).to_have_count(0)
    expect(page.get_by_label("Color by",exact=True)).to_have_value("class:domain")
    expect(atlas.locator(".atlas-page")).to_have_count(420)
    key=page.locator(".graph-legend summary")
    expect(page.get_by_label("Classification coverage")).to_be_hidden()
    assert page.locator(".graph-legend").bounding_box()["height"] <= 35
    initial_height=atlas.bounding_box()["height"]
    key.click()
    expect(page.get_by_label("Classification coverage")).to_be_visible()
    assert atlas.bounding_box()["height"] == initial_height
    key.click()
    expect(page.get_by_label("Classification coverage")).to_contain_text("915 / 915 tagged · 910 reviewed by Dreamer · 0 pending · 5 owner-managed")
    expect(atlas.locator(".atlas-edge")).to_have_count(1077)
    expect(atlas.locator(".atlas-label").first).to_be_visible()
    # Theme colors cover the entire SVG rather than a finite world rectangle.
    for theme, color in (("Light", "rgb(248, 248, 248)"), ("Dark", "rgb(16, 16, 16)")):
        page.get_by_role("button", name=theme, exact=True).click()
        expect(atlas).to_have_css("background-color", color)
        expect(page.locator(".atlas-surface")).to_have_css("background-color", color)
        expect(atlas.locator(".atlas-label").first).to_have_css("stroke", color)
    # Each approved Mineral swatch has theme-specific RGB values and sufficient
    # contrast on the graph canvas. Check the real computed SVG fill.
    palette = page.evaluate("""() => {
      const probe=document.createElementNS('http://www.w3.org/2000/svg','circle');
      document.getElementById('wiki-atlas').append(probe);
      const root=document.documentElement;
      const domains=Object.keys(MINERAL_DOMAINS);
      const result={};
      const rgb=s=>s.match(/[0-9.]+/g).slice(0,3).map(Number);
      const lum=rgb=>rgb.map(v=>v/255).map(v=>v<=.04045?v/12.92:((v+.055)/1.055)**2.4)
        .reduce((n,v,i)=>n+v*[.2126,.7152,.0722][i],0);
      for(const dark of [false,true]){
        root.classList.toggle('dark',dark);
        const bg=lum(rgb(getComputedStyle(document.getElementById('wiki-atlas')).backgroundColor));
        result[dark?'dark':'light']=domains.map(domain=>{
          probe.style.fill=clusterColor({id:'classification-'+encodeURIComponent(JSON.stringify([['domain'],[domain]]))});
          const fill=getComputedStyle(probe).fill;
          const l=lum(rgb(fill));return [domain,fill,(Math.max(l,bg)+.05)/(Math.min(l,bg)+.05)];
        });
      }
      root.classList.add('dark');probe.remove();return result;
    }""")
    assert [r[:2] for r in palette["dark"]]==[
        ["technology","rgb(139, 170, 255)"],["finance","rgb(87, 207, 195)"],
        ["product","rgb(236, 184, 116)"],["personal","rgb(182, 155, 233)"],
        ["design","rgb(247, 149, 120)"],["learning","rgb(146, 198, 161)"],
        ["communication","rgb(230, 143, 186)"],["unclassified","rgb(164, 167, 195)"]],palette
    assert [r[:2] for r in palette["light"]]==[
        ["technology","rgb(39, 85, 162)"],["finance","rgb(0, 121, 105)"],
        ["product","rgb(150, 96, 0)"],["personal","rgb(115, 64, 172)"],
        ["design","rgb(180, 71, 41)"],["learning","rgb(98, 120, 0)"],
        ["communication","rgb(172, 54, 108)"],["unclassified","rgb(100, 102, 128)"]],palette
    assert all(r[2]>=3 for theme in palette.values() for r in theme),palette
    camera = atlas.get_attribute("viewBox")
    selected = atlas.locator(".atlas-page.selected .atlas-glyph")
    initial_width = selected.bounding_box()["width"]
    page.get_by_role("button", name="Zoom in").click()
    expect(atlas).to_have_attribute("data-zoom", "1.5")
    assert selected.bounding_box()["width"] <= initial_width * 1.15
    page.get_by_role("button", name="Fit", exact=True).click()
    expect(atlas).to_have_attribute("viewBox", camera)
    atlas.focus()
    atlas.press("ArrowRight")
    expect(atlas).not_to_have_attribute("viewBox", camera)
    page.get_by_role("button", name="Fit", exact=True).click()
    detail = page.get_by_label("Detail", exact=True)
    visible_links = atlas.locator(".atlas-edge:not(.atlas-culled)")
    detail.select_option("sparse")
    sparse_links = visible_links.count()
    detail.select_option("dense")
    assert visible_links.count() > sparse_links
    detail.select_option("auto")
    width = atlas.bounding_box()["width"]
    assert width > 1050
    canvas=atlas.bounding_box()
    print("Graph canvas",canvas,"viewport",page.viewport_size)
    assert canvas["height"] > page.viewport_size["height"]*.72,canvas
    expect(page.locator(".graph-search-row label")).to_have_css("border-radius","0px")
    assert canvas["y"]+canvas["height"] <= page.viewport_size["height"]+1,canvas
    page.get_by_role("button", name="Inspector", exact=True).click()
    drawer=page.get_by_role("complementary", name="Inspector")
    expect(drawer).to_be_visible()
    box=drawer.bounding_box()
    assert abs(box["x"]+box["width"]-page.viewport_size["width"])<2
    assert box["y"]==0 and box["height"]>=page.viewport_size["height"]-2 and abs(box["width"]-min(max(420,page.viewport_size["width"]*.44),680,page.viewport_size["width"]-58))<2
    assert abs(atlas.bounding_box()["width"] - width) < 1
    page.get_by_role("button", name="Close inspector").click()
    expand = page.get_by_role("button", name="Expand graph")
    expand.click()
    assert atlas.bounding_box()["width"] > width + 100
    page.get_by_role("button", name="Exit expanded view").click()
    page.get_by_role("checkbox", name="Unlinked pages (495)").check()
    expect(atlas.locator(".atlas-page")).to_have_count(915)
    page.get_by_role("checkbox", name="Unlinked pages (495)").uncheck()
    atlas.get_by_role("button", name="Scale page 120", exact=True).press("Enter")
    expect(page.get_by_role("heading", name="Scale page 120", exact=True)).to_be_visible()
    expect(style).to_have_value("graph")
    search = page.get_by_role("searchbox")
    search.fill("Scale page 271")
    search.press("Enter")
    expect(page).to_have_url(re.compile(r"#graph/atlas/scale-271$"))
    expect(page.get_by_role("heading", name="Scale page 271", exact=True)).to_be_visible()

    expect(atlas.get_by_role("button", name="Scale page 271", exact=True)).to_have_attribute("aria-pressed", "true")
    expect(atlas.locator(".atlas-edge.active").first).to_be_visible()
    page.get_by_role("button", name="Close inspector").click()
    expect(drawer).to_have_count(0)
    color_by = page.get_by_label("Color by")
    layout_by = page.get_by_label("Group layout", exact=True)
    cluster = page.get_by_label("Cluster", exact=True)
    member = atlas.locator('.atlas-page[data-arg="scale-000"]')
    baseline = member.get_attribute("transform")
    camera_zoom = atlas.get_attribute("data-zoom")
    outlines = page.get_by_role("checkbox", name="Cluster outlines")
    polygons = atlas.locator(".atlas-cluster-outline")
    node_labels = atlas.locator("#atlas-labels .atlas-label:not(.atlas-cluster-label)")
    cluster_labels = atlas.locator("#atlas-labels .atlas-cluster-label")
    expect(outlines).not_to_be_checked()
    outlines.check()
    expect(polygons).to_have_count(2)
    expect(node_labels).to_have_count(0)
    expect(member).to_have_attribute("transform", baseline)
    expect(atlas).to_have_attribute("data-zoom", camera_zoom)
    expect(layout_by).to_have_value("none")
    outlines.uncheck()
    expect(polygons).to_have_count(0)
    expect(node_labels.first).to_be_visible()

    color_by.select_option("community")
    expect(member).to_have_attribute("transform", baseline)
    expect(atlas).to_have_attribute("data-zoom", camera_zoom)
    expect(layout_by).to_have_value("none")
    expect(cluster).to_have_count(0)
    expect(atlas.locator(".atlas-edge.cross-cluster")).to_have_count(0)

    layout_by.select_option("community")
    expect(member).not_to_have_attribute("transform", baseline)
    assert atlas.locator(".atlas-edge.cross-cluster").count() > 0
    medium = member.get_attribute("transform")
    page.get_by_label("Grouping strength", exact=True).select_option("strong")
    expect(member).not_to_have_attribute("transform", medium)
    cluster.select_option("community-aa0011")
    expect(atlas.locator(".atlas-page")).to_have_count(3)
    expect(page.get_by_role("navigation", name="Representative pages").get_by_role("button")).to_have_count(3)
    outlines.check()
    expect(polygons).to_have_count(1)
    expect(cluster_labels).to_have_text(["Connected fixture"])
    expect(node_labels).to_have_count(0)
    hull = polygons.first.get_attribute("points")
    page.get_by_role("button", name="Zoom out").click()
    expect(polygons.first).to_have_attribute("points", hull)
    expect(node_labels).to_have_count(0)
    page.get_by_role("button", name="Fit", exact=True).click()
    outlines.uncheck()
    expect(cluster_labels).to_have_count(0)
    grouped_position = member.get_attribute("transform")
    grouped_camera = atlas.get_attribute("data-zoom")

    color_by.select_option("topic")
    expect(layout_by).to_have_value("community")
    expect(cluster).to_have_value("community-aa0011")
    expect(member).to_have_attribute("transform", grouped_position)
    expect(atlas).to_have_attribute("data-zoom", grouped_camera)

    layout_by.select_option("topic")
    cluster.select_option("topic-bb0022")
    expect(atlas.locator(".atlas-page")).to_have_count(3)
    expect(atlas.locator(".atlas-edge")).to_have_count(0)
    expect(atlas.get_by_role("button", name="Scale page 912")).to_have_attribute("aria-pressed", "true")
    expect(page.get_by_text("Independent fixture", exact=True).last).to_be_visible()
    outlines.check()
    expect(polygons).to_have_count(1)
    expect(cluster_labels).to_have_text(["Independent fixture"])
    expect(node_labels).to_have_count(0)
    outlines.uncheck()
    color_by.select_option("context")
    expect(cluster).to_have_value("topic-bb0022")
    layout_by.select_option("none")
    expect(member).to_have_attribute("transform", baseline)

    # Only the traditional graph and the approved relational map remain.
    style = page.get_by_label("Atlas style", exact=True)
    expect(style).to_have_value("graph")
    assert style.locator("option").evaluate_all("(options)=>options.map(o=>o.value)")==["graph","relational"]
    expect(member).to_have_attribute("transform", baseline)

    # The same page is assigned once per selected combination of dimensions.
    layout_by.select_option("classification")
    dims = page.get_by_role("group", name="Classification dimensions")
    expect(dims.get_by_role("checkbox", name="Domain", exact=True)).to_be_checked()
    expect(atlas.locator(".atlas-page")).to_have_count(915)
    assert page.evaluate("layoutClusters().groups.length") == 1
    page.get_by_label("Tag depth").select_option("2")
    assert page.evaluate("layoutClusters().groups.length") == 2
    dims.get_by_role("checkbox", name="Project", exact=True).check()
    assert page.evaluate("layoutClusters().groups.length") == 4
    assert page.evaluate("layoutClusters().groups.reduce((n,g)=>n+g.members.length,0)") == 915
    color_by.select_option("class:project")
    search.fill("Scale page 271")
    search.press("Enter")
    expect(page.get_by_role("heading", name="Scale page 271", exact=True)).to_be_visible()
    expect(page.get_by_role("complementary", name="Inspector").get_by_text("Secondary", exact=True)).to_be_visible()
    page.get_by_role("button", name="Close inspector").click()
    layout_by.select_option("none")

    # The approved relational style uses actual GEOS geometry, keeps all
    # page polygons and separates color/navigation from geometry requests.
    layout_by.select_option("classification")
    style.select_option("relational")
    expect(atlas).to_have_attribute("data-territory-engine", "relational", timeout=45000)
    expect(atlas.locator(".relational-page")).to_have_count(915)
    expect(atlas.locator(".relational-country")).to_have_count(4)
    expect(atlas.locator(".r-label-country").first).to_be_visible()
    assert atlas.locator("#r-grid").count() == 0
    original_geometry = atlas.locator(".relational-country").first.get_attribute("d")
    original_requests = len(relational_requests)
    for theme, color in (("Light", "rgb(248, 248, 248)"), ("Dark", "rgb(16, 16, 16)")):
        page.get_by_role("button", name=theme, exact=True).click()
        expect(atlas).to_have_css("background-color", color)
        expect(page.locator(".relational-surface")).to_have_css("background-color", color)
        expect(atlas.locator(".relational-country").first).to_have_attribute("d", original_geometry)
    assert len(relational_requests) == original_requests
    # Same exact semantic colour tokens and labels for both Atlas renderers,
    # including non-domain dimensions and categories added by the Dreamer.
    assert page.evaluate("""() => {
      const previous=S.colorBy;
      try{
        return ['class:domain','class:project','context','type','source','author','fresh','community','topic'].every(mode=>{
          if(!DIMS[mode])return true;
          S.colorBy=mode;
          return atlasPages.every(n=>rColorInfo(n).color===colorOf(n)&&rColorInfo(n).key===dimVal(n,mode));
        });
      }finally{S.colorBy=previous;}
    }""")
    # Tiny polygons must not show useless fragments such as "c…" or "op…".
    # Verify the actual canvas measurement and the rendered multiline title.
    typography=page.evaluate("""() => {
      if(!rMeasure)rMeasure=document.createElement('canvas').getContext('2d');
      const tokens=rTitleTokens('check · restoration · bounded');
      const measure=text=>[...text].length;
      const full=rTitleLayout(tokens,11,3,measure,false);
      const tiny=rTitleLayout(tokens,3,4,measure,true);
      const shortened=rTitleLayout(tokens,7,1,measure,true);
      const generic=rTitleLayout(rTitleTokens('in the knowledge base'),5,1,measure,true);
      const feature={id:'typography-fixture',kind:'country',label:'check · restoration · bounded',
        members:['one'],rects:[[91,115]],path:'M0 0H91V115H0Z'};
      const projection={position:()=>({x:300,y:250}),scale:1,left:0,top:0,w:800,h:600};
      const markup=rLabel(feature,projection,[]);
      const narrow=rLabel({...feature,rects:[[30,115]]},projection,[]);
      const el=document.createElementNS('http://www.w3.org/2000/svg','svg');
      el.innerHTML=markup||'';
      const lines=[...el.querySelectorAll('.r-label-country')].map(n=>n.textContent);
      const visible=[...document.querySelectorAll('#r-labels [data-r-label-id]')].every(g=>{
        const words=rTitleTokens([...g.querySelectorAll('.relational-label')].map(n=>n.textContent).join(' ').replace(/…$/,'')).map(t=>t.word);
        const source=rTitleTokens(g.getAttribute('aria-label')).map(t=>t.word);
        return words.every((word,i)=>word===source[i]) &&
          (g.dataset.rTitleComplete==='true'||words.some(rMeaningfulWord));
      });
      return {full:full?.lines,tiny,shortened:shortened?.lines,generic,lines,
        complete:el.querySelector('[data-r-title-complete]')?.dataset.rTitleComplete,narrow,visible};
    }""")
    assert typography["full"]==["check","restoration","bounded"],typography
    assert typography["tiny"] is None and typography["generic"] is None,typography
    assert typography["shortened"]==["check…"],typography
    assert typography["complete"]=="true" and len(typography["lines"])>=2,typography
    assert typography["narrow"] is None and typography["visible"],typography

    expect(page.get_by_label("Size by",exact=True)).to_have_value("relevance")
    page.get_by_label("Size by",exact=True).select_option("cites")
    expect(atlas).to_have_attribute("data-territory-engine","relational",timeout=45000)
    assert relational_requests[-1][-1]=="cites"
    page.get_by_label("Size by",exact=True).select_option("relevance")
    expect(atlas).to_have_attribute("data-territory-engine","relational",timeout=45000)
    request_count=len(relational_requests)
    geometry=atlas.locator(".relational-country").first.get_attribute("d")
    color_by.select_option("class:domain")
    expect(atlas.locator(".relational-country").first).to_have_attribute("d",geometry)
    page.get_by_role("button", name="Zoom in").click()
    page.get_by_role("button", name="Zoom in").click()
    assert len(relational_requests)==request_count
    search.fill("Scale page 271")
    search.press("Enter")
    expect(page.get_by_role("heading", name="Scale page 271", exact=True)).to_be_visible()
    expect(atlas.locator(".relational-page.selected")).to_have_count(1)
    # Native Chromium focus rings grow in SVG units. Trigger actual keyboard
    # focus and check the whole, often asymmetric cell beside the open sheet.
    cell = atlas.locator(".relational-page.selected")
    expect(cell).to_have_attribute("aria-pressed", "true")
    cell.focus()
    cell.press("Enter")
    expect(cell).to_be_focused()
    expect(cell).to_have_css("outline-style", "none")
    expect(atlas.locator("#r-highlight.keyboard")).to_have_count(1)
    assert cell.evaluate("""el => {
        const svg = el.ownerSVGElement, map = svg.getBoundingClientRect();
        const cut = document.querySelector('.atlas-inspector').getBoundingClientRect().left;
        const b = el.getBoundingClientRect();
        const rims = [...svg.querySelectorAll('#r-highlight path')];
        return b.width > 0 && b.height > 0 && b.left > map.left + 8 && b.right < cut - 8 &&
          b.top > map.top + 8 && b.bottom < map.bottom - 8 &&
          Math.abs((b.left + b.right - map.left - cut) / 2) < 3 &&
          rims.length === 2 && rims.every(p => p.getAttribute('d') === el.getAttribute('d') &&
            getComputedStyle(p).pointerEvents === 'none' &&
            getComputedStyle(p).vectorEffect === 'non-scaling-stroke' &&
            parseFloat(getComputedStyle(p).strokeWidth) <= 5);
    }""")
    cell.evaluate("el => el.blur()")
    expect(atlas.locator("#r-highlight.keyboard")).to_have_count(0)
    expect(atlas.locator("#r-highlight path").last).to_have_css("stroke-width", "2px")
    expect(page.locator(".wiki-reading")).to_be_in_viewport()
    placement = explanation.locator("details")
    expect(placement).to_have_js_property("open", False)
    expect(explanation.get_by_role("button")).to_have_count(0)
    placement.locator("summary").press("Enter")
    expect(explanation.get_by_role("button").first).to_be_visible()
    placement.locator("summary").press("Space")
    expect(placement).to_have_js_property("open", False)
    expect(explanation).to_contain_text("Shared project · Secondary")
    assert not page.get_by_role("complementary",name="Inspector").get_by_text(re.compile("^id:")).count()
    page.get_by_role("button", name="Close inspector").click()
    # Deep zoom into the selected polygon. It must fetch and display the
    # actual curated preview, without requesting a new map geometry.
    page.evaluate("""() => {
      const f=relationalCache.features.get('scale-271');
      Object.assign(relationalCamera,{x:f.anchor[0],y:f.anchor[1],zoom:Math.min(160,Math.max(20,360/Math.max(...f.rects.map(r=>Math.min(...r)))) )});
      document.getElementById('wiki-atlas').dispatchEvent(new Event('relational:camera'));
    }""")
    expect(atlas.locator('[data-r-label-id="scale-271"] .relational-excerpt').first).to_be_visible(timeout=10000)
    assert "scale-271" in preview_requests
    assert len(relational_requests)==request_count
    page.get_by_role("button", name="Fit", exact=True).click()
    expect(atlas).to_have_attribute("data-zoom","1")
    style.select_option("graph")
    layout_by.select_option("none")
    expect(atlas.locator(".relational-page")).to_have_count(0)

    page.set_viewport_size({"width": 800, "height": 900})
    search.fill("Scale page 271")
    search.press("Enter")
    expect(drawer.get_by_role("heading", name="Scale page 271", exact=True)).to_be_visible()
    box=drawer.bounding_box()
    assert abs(box["x"]+box["width"]-800)<2 and box["y"]==0 and box["height"]>=898
    assert abs(box["width"]-420)<2
    page.keyboard.press("Escape")
    expect(drawer).to_have_count(0)
    assert page.evaluate("document.documentElement.scrollWidth <= window.innerWidth")
    page.get_by_role("link", name=re.compile("^Monitoring")).click()
    page.get_by_role("link",name=re.compile("^Dreamer history")).click()
    expect(page.get_by_role("region", name="Selected execution").get_by_text("Failed", exact=True).first).to_be_visible()
    page.close()


if __name__ == "__main__":
    with tempfile.TemporaryDirectory() as directory:
        config = Path(directory) / "control-ui.json"
        config.touch(mode=0o600)
        config.write_text("{}\n", encoding="utf-8")
        command = [
            sys.executable, "-m", "secondbrain.control_ui",
            "--host", "127.0.0.1", "--port", str(PORT), "--config", str(config),
        ]
        with subprocess.Popen(command) as server:
            try:
                wait_for_http(server)
                check_read_only()
                check_app_icons()
                check_browser()
            finally:
                server.terminate()
                server.wait(timeout=10)
