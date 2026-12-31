import json
import os
import sys

import pytest

sys.path.insert(0, os.path.join(os.path.dirname(__file__), "..", "lib"))
import commands
import cmd_target
import cmd_milestone
import commands_shared as cs

MS = "ms-7440"


def _project(tmp_path, status="in_progress"):
    (tmp_path / ".beacon").mkdir(exist_ok=True)
    (tmp_path / ".beacon" / "project.json").write_text(json.dumps({
        "name": "t",
        "milestones": [{"id": MS, "title": "テスト target", "status": status,
                        "progress": 90, "entries": []}],
        "operations": [],
    }, ensure_ascii=False), encoding="utf-8")
    return tmp_path / ".beacon" / "project.json"


class _Store:
    def __init__(self, proj_file):
        self._proj = proj_file

    def load_project(self):
        return json.loads(self._proj.read_text(encoding="utf-8"))

    def save_project(self, data):
        self._proj.write_text(json.dumps(data, ensure_ascii=False),
                              encoding="utf-8")

    def list_documents(self):
        return [{"doc_id": "spec-7440", "scope": "spec", "milestone": MS,
                 "updated_at": "2026-11-11T00:00:00"}]

    def get_document(self, doc_id):
        return {"content": "# SPEC\n"} if doc_id == "spec-7440" else None


@pytest.fixture
def env(tmp_path, monkeypatch):
    proj = _project(tmp_path)
    monkeypatch.setenv("BEACON_PROJECT_FILE", str(proj))
    store = _Store(proj)
    for mod in (cs, commands, cmd_target, cmd_milestone):
        monkeypatch.setattr(mod, "get_store", lambda: store, raising=False)
    monkeypatch.setattr(cmd_target, "_actor_str", lambda: "m/a")
    monkeypatch.setattr(cmd_milestone, "_actor_str", lambda: "m/a",
                        raising=False)
    for k in ("BEACON_TARGET_ID", "BEACON_NEW_STATE", "BEACON_OLD_STATE",
              "BEACON_INTENT", "BEACON_EVIDENCE", "BEACON_MS_ID",
              "BEACON_REASON", "BEACON_REVIEW"):
        monkeypatch.delenv(k, raising=False)
    return tmp_path, monkeypatch


def _review_due(tmp_path):
    p = tmp_path / ".beacon" / "triggers" / f"review-due-{MS}.json"
    if not p.exists():
        return None
    return json.loads(p.read_text(encoding="utf-8"))


def test_review_request_fires_the_review_due(env, capsys):
    tmp_path, monkeypatch = env
    monkeypatch.setenv("BEACON_TARGET_ID", MS)
    monkeypatch.setenv("BEACON_NEW_STATE", "observing")
    cmd_target.cmd_target_review_request()
    capsys.readouterr()
    fired = _review_due(tmp_path)
    assert fired is not None, "review-due が発火していない"
    assert "philosophy" in (fired.get("bindings") or []), fired


def test_both_entries_raise_the_same_obligation(tmp_path, monkeypatch, capsys):
    def _run(which):
        d = tmp_path / which
        d.mkdir()
        proj = _project(d)
        monkeypatch.setenv("BEACON_PROJECT_FILE", str(proj))
        store = _Store(proj)
        for mod in (cs, commands, cmd_target, cmd_milestone):
            monkeypatch.setattr(mod, "get_store", lambda: store, raising=False)
        monkeypatch.setattr(cmd_target, "_actor_str", lambda: "m/a")
        monkeypatch.setattr(cmd_milestone, "_actor_str", lambda: "m/a",
                            raising=False)
        if which == "via-target":
            monkeypatch.setenv("BEACON_TARGET_ID", MS)
            monkeypatch.setenv("BEACON_NEW_STATE", "observing")
            cmd_target.cmd_target_review_request()
        else:
            cmd_milestone._route_completion_to_review(
                store.load_project(), MS, reason="", new_state="observing")
        capsys.readouterr()
        fired = _review_due(d)
        return sorted((fired or {}).get("bindings") or [])

    via_target = _run("via-target")
    via_milestone = _run("via-milestone")
    assert via_target == via_milestone, (
        f"入口で立つ義務が違います: review-request={via_target} / "
        f"milestone done --review={via_milestone}")
    assert via_target, "どちらの入口でも義務が立っていない (前提が崩れている)"


def test_recorded_review_is_accepted_after_review_request(env, capsys):
    tmp_path, monkeypatch = env
    monkeypatch.setenv("BEACON_TARGET_ID", MS)
    monkeypatch.setenv("BEACON_NEW_STATE", "observing")
    cmd_target.cmd_target_review_request()
    capsys.readouterr()
    monkeypatch.setattr(commands, "_record_review_adjudication_decision",
                        lambda *a, **k: None)
    monkeypatch.setattr(commands, "record_review_done_across_worktrees",
                        lambda *a, **k: commands.RECORDED_CWD_ONLY)
    commands._emit_review_done_for_target(
        "philosophy", MS, adj_summary="", adjudications=[], no_findings=True)
    out = capsys.readouterr().out
    assert "レビュー実施を記録" in out, out
    fired = _review_due(tmp_path)
    assert "philosophy" not in ((fired or {}).get("bindings") or []), fired
