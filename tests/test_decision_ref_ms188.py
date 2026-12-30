import importlib.util
import json
import os
import subprocess
import sys
import types

import pytest

REPO = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
sys.path.insert(0, os.path.join(REPO, "lib"))
import cmd_decision
import commands_shared
import decision_ref

ROW = {"decision_id": "dec-1a2b3c4d5e6f7081", "decision": "REST を使う", "rationale": "GraphQL が断られる",
       "evidence": ["file:lib/gh_port.py"], "decided_by": "autonomous-AI"}
OTHER = {"decision_id": "dec-1a2b3c4f00000000", "decision": "別の決定", "evidence": []}


@pytest.mark.parametrize("text", [
    "dec-1a2b3c4d", "dec-1a2b3c4d5e6f7081", "1a2b3c4d", "test_dec_1a2b3c4d_uses_rest",
    "tests/test_gh_port.py::test_dec_1a2b3c4d_uses_rest"])
def test_a_reference_in_any_form_finds_the_one_decision(text):
    assert decision_ref.find([ROW, OTHER], text) == [ROW]


@pytest.mark.parametrize("text", ["", "dec-1a2", "dec-zz", "test_uses_rest"])
def test_text_without_a_reference_is_refused(text):
    with pytest.raises(ValueError):
        decision_ref.find([ROW], text)


def test_the_suggested_test_name_leads_back_to_the_decision():
    assert decision_ref.find([ROW, OTHER], decision_ref.test_name(ROW["decision_id"]) + "uses_rest") == [ROW]


def test_paths_outside_the_project_are_refused(tmp_path):
    with pytest.raises(ValueError):
        decision_ref.normalize_path(str(tmp_path.parent / "x.py"), str(tmp_path))


def test_the_cache_is_used_then_refreshed_and_survives_an_outage(tmp_path):
    (tmp_path / ".beacon").mkdir()
    calls = []

    def load():
        calls.append(1)
        return [ROW]

    def offline():
        raise OSError("offline")

    root = str(tmp_path)
    assert decision_ref.cached_reasons(root, load, now=0) == [ROW]
    assert decision_ref.cached_reasons(root, load, now=10) == [ROW] and len(calls) == 1
    assert decision_ref.cached_reasons(root, offline, now=10_000) == [ROW]
    decision_ref.cached_reasons(root, load, now=20_000)
    assert len(calls) == 2


@pytest.fixture
def cloud(tmp_path, monkeypatch):
    (tmp_path / ".beacon").mkdir()
    (tmp_path / ".beacon" / "project.json").write_text(json.dumps({"name": "t", "milestones": []}))
    monkeypatch.setenv("BEACON_PROJECT_FILE", str(tmp_path / ".beacon" / "project.json"))
    monkeypatch.chdir(tmp_path)
    rows = [ROW, OTHER]
    client = types.SimpleNamespace(
        list_decisions=lambda _pid, **k: {"decisions": list(rows)},
        record_decision=lambda _pid, body: rows.append({**body, "decision_id": "dec-99887766aabbccdd"})
        or {"decision_id": "dec-99887766aabbccdd"})
    for module in (cmd_decision, commands_shared):
        monkeypatch.setattr(module, "_is_cloud_mode", lambda: True)
        monkeypatch.setattr(module, "_get_api_client", lambda: (client, {"project_id": "p"}))
    for name in ("WHAT", "KIND", "RATIONALE", "EVIDENCE", "FILE", "REF", "RELATED_TASK", "RELATED_TARGET",
                 "DECIDED_BY", "LIMIT", "SESSION", "TARGET", "SUPERSEDES"):
        monkeypatch.delenv(f"BEACON_DECISION_{name}", raising=False)
    monkeypatch.delenv("BEACON_JSON", raising=False)
    monkeypatch.delenv("BEACON_INVOCATION_CWD", raising=False)
    (tmp_path / "lib").mkdir()
    for name in ("api.py", "gh_port.py"):
        (tmp_path / "lib" / name).write_text("")
    return rows


def _record(monkeypatch, **env):
    values = {"WHAT": "2 回呼ぶ", "RATIONALE": "1 回目は空が返る", "FILE": "lib/api.py", **env}
    for name, value in values.items():
        monkeypatch.setenv(f"BEACON_DECISION_{name}", value)
    try:
        cmd_decision.cmd_decision_record()
    except SystemExit as exc:
        return exc.code
    return 0


def test_a_mistyped_file_is_refused_with_the_near_name(cloud, monkeypatch, capsys):
    assert _record(monkeypatch, FILE="lib/gh_prot.py") == 1
    assert "gh_port.py" in capsys.readouterr().err and len(cloud) == 2


def test_a_relative_path_is_read_from_where_the_command_was_typed(cloud, monkeypatch, tmp_path):
    monkeypatch.setenv("BEACON_INVOCATION_CWD", str(tmp_path / "lib"))
    assert _record(monkeypatch, FILE="api.py") == 0
    assert cloud[-1]["evidence"] == ["file:lib/api.py"]


@pytest.mark.parametrize("env", [{"KIND": "log-backstop"}, {"KIND": "log-backstop", "FILE": "", "SUPERSEDES": "dec-1a2b3c4d"}])
def test_a_file_reason_cannot_hide_under_another_kind(cloud, monkeypatch, env):
    assert _record(monkeypatch, EVIDENCE="x", **env) == 1 and len(cloud) == 2


def test_recording_drops_the_cache_in_json_mode_too(cloud, monkeypatch, tmp_path):
    cache = tmp_path / ".beacon" / "implementation-reasons.json"
    cache.write_text("{}")
    monkeypatch.setenv("BEACON_JSON", "1")
    assert _record(monkeypatch) == 0 and not cache.exists()


def test_a_replaced_reason_is_no_longer_shown_for_the_file(cloud, monkeypatch, capsys):
    assert _record(monkeypatch, FILE="lib/gh_port.py", SUPERSEDES="dec-1a2b3c4d") == 0
    assert [d["decision"] for d in decision_ref.for_file(cloud, "lib/gh_port.py")] == ["2 回呼ぶ"]
    capsys.readouterr()
    monkeypatch.setenv("BEACON_DECISION_REF", "dec-1a2b3c4d")
    cmd_decision.cmd_decision_show()
    assert "dec-99887766 に置き換えられています" in capsys.readouterr().out


def test_the_limit_keeps_the_newest_reasons_of_the_file(cloud, monkeypatch, capsys):
    assert _record(monkeypatch, FILE="lib/gh_port.py") == 0
    capsys.readouterr()
    monkeypatch.setenv("BEACON_DECISION_LIMIT", "1")
    cmd_decision.cmd_decision_list()
    listed = capsys.readouterr().out
    assert "2 回呼ぶ" in listed and "REST" not in listed


def test_without_the_cloud_a_file_reason_is_a_failure(cloud, monkeypatch, capsys):
    monkeypatch.setattr(cmd_decision, "_is_cloud_mode", lambda: False)
    assert _record(monkeypatch) == 1
    assert "消さないで" in capsys.readouterr().err


def test_a_reason_is_recorded_for_the_file_and_found_from_it(cloud, monkeypatch, capsys):
    monkeypatch.setenv("BEACON_DECISION_WHAT", "2 回呼ぶ")
    monkeypatch.setenv("BEACON_DECISION_RATIONALE", "1 回目は空が返る")
    monkeypatch.setenv("BEACON_DECISION_FILE", "lib/api.py")
    cmd_decision.cmd_decision_record()
    assert cloud[-1]["kind"] == "implementation-reason"
    assert cloud[-1]["evidence"] == ["file:lib/api.py"]
    assert "test_dec_99887766_" in capsys.readouterr().out
    cmd_decision.cmd_decision_list()
    listed = capsys.readouterr().out
    assert "2 回呼ぶ" in listed and "REST" not in listed


def test_a_reason_without_a_why_is_refused(cloud, monkeypatch):
    monkeypatch.setenv("BEACON_DECISION_WHAT", "2 回呼ぶ")
    monkeypatch.setenv("BEACON_DECISION_FILE", "lib/api.py")
    with pytest.raises(SystemExit) as stopped:
        cmd_decision.cmd_decision_record()
    assert stopped.value.code == 1 and len(cloud) == 2


def test_show_prints_the_reason(cloud, monkeypatch, capsys):
    monkeypatch.setenv("BEACON_DECISION_REF", "test_dec_1a2b3c4d_uses_rest")
    cmd_decision.cmd_decision_show()
    assert "GraphQL が断られる" in capsys.readouterr().out


def test_show_refuses_an_ambiguous_reference(cloud, monkeypatch, capsys):
    monkeypatch.setenv("BEACON_DECISION_REF", "dec-1a2b3c")
    with pytest.raises(SystemExit):
        cmd_decision.cmd_decision_show()
    assert "2 件" in capsys.readouterr().err


def _hook():
    path = os.path.join(REPO, "scripts", "beacon-decision-edit-hook.py")
    spec = importlib.util.spec_from_file_location("decision_edit_hook", path)
    module = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(module)
    return module


def test_the_edit_hook_shows_reasons_only_for_files_that_have_them(tmp_path):
    (tmp_path / ".beacon").mkdir()
    (tmp_path / "lib").mkdir()
    (tmp_path / "lib" / "gh_port.py").write_text("")
    hook = _hook()
    shown = hook.message_for(str(tmp_path / "lib/gh_port.py"), lambda: [ROW], str(tmp_path))
    assert "dec-1a2b3c4d" in shown and "GraphQL が断られる" in shown
    assert hook.message_for(str(tmp_path / "lib/other.py"), lambda: [ROW], str(tmp_path)) == ""


def test_a_reason_whose_file_is_gone_is_reported_until_it_is_moved(tmp_path):
    (tmp_path / ".beacon").mkdir()
    (tmp_path / "lib").mkdir()
    (tmp_path / "lib" / "new.py").write_text("")
    hook = _hook()
    edited = str(tmp_path / "lib" / "new.py")
    lost = hook.message_for(edited, lambda: [ROW], str(tmp_path))
    assert "dec-1a2b3c4d" in lost and "lib/gh_port.py" in lost and "--supersedes" in lost
    moved = {"decision_id": "dec-ffff0000ffff0000", "decision": "REST を使う",
             "evidence": ["file:lib/new.py", "supersedes:dec-1a2b3c4d5e6f7081"]}
    decision_ref.forget_cache(str(tmp_path))
    assert "見つからない" not in hook.message_for(edited, lambda: [ROW, moved], str(tmp_path))


def test_the_edit_hook_never_blocks_an_edit():
    script = os.path.join(REPO, "scripts", "beacon-decision-edit-hook.py")
    done = subprocess.run([sys.executable, script], input="broken", capture_output=True, text=True)
    assert done.returncode == 0
    said = json.loads(done.stdout)["hookSpecificOutput"]["additionalContext"]
    assert "確かめられませんでした" in said and "decision list --file" in said
