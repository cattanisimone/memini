"""Synthetic tests shared by workers and operator deployments."""
from datetime import datetime, timezone, timedelta
import json

import pytest

from secondbrain.extractors import framework as fw
from secondbrain.extractors.instances import load_instances
from secondbrain.gitstore import Conflict, git_blob_id
from secondbrain.dreamer_inputs import raw_paths

END = datetime(2026, 3, 12, 12, tzinfo=timezone.utc)
START = END - timedelta(days=1)
ITEM = fw.Evidence("a", "v1", START, "station:a", "status", "Open")
MARKER = "extractors/survey/daily/state.json"


class Raw:
    def __init__(self):
        self.data = {}
        self.commits = 0
        self.race = None

    def head(self):
        return str(self.commits)

    def files(self, base):
        return {p: git_blob_id(v) for p, v in self.data.items()}

    def read(self, path, base):
        return self.data[path]

    def commit(self, base, changes, message):
        assert base == self.head()
        self.commits += 1
        if self.race:
            self.data[self.race] = b"concurrent write"
            self.race = None
            raise Conflict()
        self.data.update(changes)

    def close(self):
        pass


def test_atomic_windows_dedup_and_isolation():
    raw = Raw()
    raw.race = "mcp/other/note/capture.json"
    calls = []

    def collect(start, end, old):
        calls.append((start, end, old))
        return [ITEM, ITEM], {"revision": "r1"}

    assert fw.collect_and_publish(raw, "survey", collect, END) == 1
    assert raw.commits == 2 and calls == [(START, END, {})]
    assert fw.collect_and_publish(raw, "survey", collect, END) == 0
    assert len(calls) == 1
    state = {"schema": 1, "through": END.isoformat(), "revision": "r1"}
    assert json.loads(raw.data[MARKER]) == state
    assert fw.collect_and_publish(raw, "survey", collect, END + timedelta(hours=1)) == 0
    assert calls[-1] == (END, END + timedelta(hours=1), state)
    assert fw.collect_and_publish(raw, "other", collect, END) == 1
    assert calls[-1] == (START, END, {})
    assert set(raw_paths(raw.data)) == {ITEM.document(s)[0] for s in ("survey", "other")} | {
        "mcp/other/note/capture.json"}


def test_concurrent_writer_never_overwritten():
    for path in (MARKER, ITEM.document("survey")[0]):
        raw = Raw()
        raw.race = path
        with pytest.raises(Conflict):
            fw.collect_and_publish(raw, "survey", lambda *_: ([ITEM], {}), END)
        assert raw.data == {path: b"concurrent write"}


def test_bad_input_and_partial_collection_cannot_advance_state():
    raw = Raw()

    def partial():
        yield ITEM
        raise RuntimeError()

    for records, extra in ((partial(), {}), ([ITEM], {"through": ""}), ([], {"schema": 2}),
                           ([ITEM, fw.Evidence("a", "v1", START, "station:a", "status", "Closed")], {})):
        with pytest.raises((ValueError, RuntimeError)):
            fw.collect_and_publish(raw, "survey", lambda *_: (records, extra), END)
        assert raw.data == {}
    raw.data[MARKER] = b"{}"
    with pytest.raises(ValueError):
        fw.collect_and_publish(raw, "survey", lambda *_: pytest.fail("read source"), END)
    assert raw.commits == 0


def test_instance_policy_and_civil_time(tmp_path):
    path = tmp_path / "jobs.yaml"
    entry = dict(id="survey", type="file-import", options={"path": "rows.json"}, enabled=True,
                 timezone="Asia/Tokyo", schedule="0 21 * * *")

    def read(*items):
        path.write_text(json.dumps(dict(version=1, extractors=items)))
        return load_instances(path)

    spec = read(entry)["survey"]
    assert spec.due(END) and not spec.due(END + timedelta(minutes=1))
    for changes in ({"id": "../survey"}, {"id": "chatgpt"}, {"enabled": "false"},
                    {"type": "unknown"}, {"options": {"token": "private"}},
                    {"schedule": "60 25 * * *"}, {"timezone": "Moon/Sun"}, {"adapter": "os.system"},
                    {"processing": {"mode": "ai-assisted", "provider": "missing"}}):
        with pytest.raises((ValueError, KeyError)):
            read(entry | changes)
    with pytest.raises(ValueError):
        read(entry, entry)
    path.write_text("version: 1\nextractors: []\nextractors: []\n")
    with pytest.raises(ValueError):
        load_instances(path)


def test_failed_first_window_survives_retry(tmp_path, monkeypatch):
    raw = Raw()
    monkeypatch.setattr(fw.GitStore, "from_env", lambda *a, **k: raw)
    path = tmp_path / "config.yaml"
    path.write_text("version: 1\nextractors:\n- {id: survey, type: file-import, enabled: true, options: {path: a.json}}")
    spec = load_instances(path)["survey"]
    with pytest.raises(TimeoutError):
        fw.publish(spec, lambda *_: (_ for _ in ()).throw(TimeoutError()), END, tmp_path)
    assert raw.data == {}
    starts = []
    assert fw.publish(spec, lambda a, *_: (starts.append(a) or [], {}), END + timedelta(days=2), tmp_path) == 0
    assert starts == [START]
    assert not (tmp_path / "survey.start").exists()
