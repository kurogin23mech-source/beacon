from __future__ import annotations

import json
import os
import subprocess
import sys
from pathlib import Path

import pytest

REPO = Path(__file__).resolve().parents[1]
BEACON = REPO / "bin" / "beacon"
HOOK = REPO / "bin" / "beacon-save-hook.sh"


@pytest.fixture
def project(tmp_path):
    (tmp_path / ".beacon").mkdir(parents=True, exist_ok=True)
    (tmp_path / ".beacon" / "project.json").write_text(json.dumps({
        "name": "t", "profession": "dev", "summary": "",
        "milestones": [{"id": "ms-1", "title": "T", "status": "in_progress",
                        "progress": 0, "entries": []}],
        "documents": [],
    }, ensure_ascii=False), encoding="utf-8")
    return tmp_path


def bash(project: Path, *argv: str):
    return subprocess.run([str(BEACON), *argv], cwd=str(project),
                          capture_output=True, text=True, timeout=60)


def py(project: Path, *argv: str):
    code = (
        "import sys\n"
        "from pathlib import Path\n"
        "from beacon_cli.dispatch import dispatch\n"
        f"sys.exit(dispatch(Path({str(REPO)!r}), sys.argv[1:]))\n"
    )
    env = dict(os.environ, PYTHONPATH=str(REPO))
    return subprocess.run([sys.executable, "-c", code, *argv],
                          cwd=str(project), capture_output=True, text=True,
                          timeout=60, env=env)


def declare(project: Path, name: str, *extra: str) -> None:
    r = bash(project, "tool", "add", name, "--purpose", "用途", "--effect",
             "read-only", *extra)
    assert r.returncode == 0, r.stderr


def test_used_exits_nonzero_when_the_tool_is_unregistered(project):
    r = bash(project, "tool", "used", "mcp__never__registered",
             "--summary", "did a thing")
    assert r.returncode != 0, "a non-recorded use must not report success"


def test_used_exits_nonzero_when_the_record_sink_is_undecided(project):
    declare(project, "mcp__x__peek")
    r = bash(project, "tool", "used", "mcp__x__peek", "--summary", "peeked")
    assert r.returncode != 0


def test_used_exits_zero_when_recording_was_declined(project):
    declare(project, "Grep", "--no-record", "下調べは証跡ではない")
    r = bash(project, "tool", "used", "Grep", "--summary", "grepped")
    assert r.returncode == 0, r.stderr


def test_used_exits_zero_when_it_actually_recorded(project):
    r = bash(project, "tool", "add", "mcp__gmail__send_email", "--purpose",
             "送る", "--effect", "outward", "--record", "evidence")
    assert r.returncode == 0, r.stderr
    r = bash(project, "tool", "used", "mcp__gmail__send_email",
             "--summary", "sent")
    assert r.returncode == 0, r.stderr


@pytest.mark.parametrize("reason", ["unregistered", "undecided"])
def test_the_json_body_and_the_exit_code_never_disagree(project, reason):
    if reason == "undecided":
        declare(project, "mcp__x__peek")
        name = "mcp__x__peek"
    else:
        name = "mcp__never__registered"
    r = bash(project, "tool", "used", name, "--summary", "s", "--json")
    body = json.loads(r.stdout)
    assert body["recorded"] is False and body["reason"] == reason
    assert r.returncode != 0, (
        "the process said success while the body said recorded=false")


def test_the_sink_flag_is_spelled_record_on_both_subcommands(project):
    assert bash(project, "tool", "add", "mcp__a__thing", "--purpose", "p",
                "--effect", "read-only", "--record", "evidence").returncode == 0
    assert bash(project, "tool", "used", "mcp__a__thing", "--record",
                "evidence", "--summary", "s").returncode == 0


def test_the_old_recorder_spelling_is_gone_from_both_frontends(project):
    declare(project, "mcp__a__thing", "--record", "evidence")
    assert bash(project, "tool", "used", "mcp__a__thing", "--recorder",
                "evidence", "--summary", "s").returncode != 0
    assert py(project, "tool", "used", "mcp__a__thing", "--recorder",
              "evidence", "--summary", "s").returncode != 0


@pytest.mark.parametrize("argv,label", [
    (("tool", "add", "mcp__b__thing", "--purpose", "p", "--effect",
      "read-only", "--summary", "oops"), "add + used's --summary"),
    (("tool", "add", "mcp__b__thing", "--purpose", "p", "--effect",
      "read-only", "--clear"), "add + unregistered's --clear"),
    (("tool", "list", "--purpose", "p"), "list + add's --purpose"),
    (("tool", "unregistered", "--grain", "turn"), "unregistered + add's --grain"),
])
def test_a_sibling_subcommands_flag_is_rejected_by_both_frontends(project, argv,
                                                                  label):
    assert bash(project, *argv).returncode != 0, f"bash accepted {label}"
    assert py(project, *argv).returncode != 0, f"python accepted {label}"


@pytest.mark.parametrize("argv", [
    ("tool", "list", "--undecided", "--json"),
    ("tool", "unregistered", "--json"),
])
def test_a_subcommands_own_flags_still_work_in_both_frontends(project, argv):
    assert bash(project, *argv).returncode == 0
    assert py(project, *argv).returncode == 0


def test_an_unquoted_multiword_purpose_fails_instead_of_truncating(project):
    r = bash(project, "tool", "add", "mcp__cal__confirm", "--purpose",
             "confirm", "a", "meeting", "--effect", "state-change")
    assert r.returncode != 0
    assert "mcp__cal__confirm" not in bash(
        project, "tool", "list").stdout, "the bad row must not be stored"


def test_the_excess_positional_error_names_the_token_and_the_fix(project):
    r = bash(project, "tool", "add", "mcp__cal__confirm", "--purpose",
             "confirm", "a", "meeting", "--effect", "state-change")
    assert "'a'" in r.stderr
    assert "引用符" in r.stderr
    assert "flag" not in r.stderr.lower()


def test_a_quoted_multiword_purpose_is_stored_whole(project):
    assert bash(project, "tool", "add", "mcp__cal__ok", "--purpose",
                "confirm a meeting", "--effect", "state-change").returncode == 0
    body = json.loads(bash(project, "tool", "show", "mcp__cal__ok",
                           "--json").stdout)
    assert body["tool"]["purpose"] == "confirm a meeting"


def test_an_unquoted_lookup_query_fails_instead_of_narrowing(project):
    r = bash(project, "tool", "lookup", "send", "a", "mail")
    assert r.returncode != 0


@pytest.mark.parametrize("sub", ["add", "show", "remove", "used", "lookup",
                                  "list", "unregistered"])
def test_every_tool_subcommand_rejects_an_excess_positional(project, sub):
    argv = ["tool", sub]
    if sub in ("add", "show", "remove", "used", "lookup"):
        argv.append("mcp__some__tool")
    argv.append("STRAY")
    assert bash(project, *argv).returncode != 0, f"{sub} swallowed a stray token"


@pytest.mark.parametrize("sub", ["add", "show", "remove", "used", "lookup"])
def test_help_still_works_on_the_guarded_subcommands(project, sub):
    r = bash(project, "tool", sub, "-h")
    assert r.returncode == 0


@pytest.mark.parametrize("argv", [("tool",), ("tool", "bogus")])
def test_missing_or_unknown_subcommand_fails_in_both_frontends(project, argv):
    assert bash(project, *argv).returncode != 0
    assert py(project, *argv).returncode != 0


def test_explicit_help_is_still_a_success(project):
    assert bash(project, "tool", "--help").returncode == 0
    assert py(project, "tool", "--help").returncode == 0


def _entries(project: Path) -> list:
    data = json.loads((project / ".beacon" / "project.json").read_text(
        encoding="utf-8"))
    return data["milestones"][0]["entries"]


@pytest.mark.parametrize("recorder", ["save", "evidence"])
def test_both_recorder_paths_stamp_meta_tool(project, recorder):
    name = f"mcp__drive__upload_{recorder}"
    assert bash(project, "tool", "add", name, "--purpose", "保管する",
                "--effect", "state-change", "--record",
                recorder).returncode == 0
    assert bash(project, "tool", "used", name, "--record", recorder,
                "--summary", "did it").returncode == 0
    entries = _entries(project)
    assert len(entries) == 1
    assert (entries[0].get("meta") or {}).get("tool") == name


def test_the_hook_path_also_stamps_meta_tool_for_the_save_recorder(project):
    assert bash(project, "tool", "add", "mcp__drive__upload", "--purpose",
                "保管する", "--effect", "state-change", "--record",
                "save").returncode == 0
    payload = json.dumps({"hook_event_name": "PostToolUse", "session_id": "s",
                          "cwd": str(project),
                          "tool_name": "mcp__drive__upload",
                          "tool_input": {"title": "report.pdf"}})
    r = subprocess.run([str(HOOK)], input=payload, capture_output=True,
                       text=True, timeout=60, cwd=str(project))
    assert r.returncode == 0, r.stderr
    entries = _entries(project)
    assert len(entries) == 1
    assert (entries[0].get("meta") or {}).get("tool") == "mcp__drive__upload"


def test_the_tool_is_not_carried_only_as_prose_in_the_description(project):
    assert bash(project, "tool", "add", "mcp__drive__upload", "--purpose",
                "保管する", "--effect", "state-change", "--record",
                "save").returncode == 0
    assert bash(project, "tool", "used", "mcp__drive__upload", "--record",
                "save", "--summary", "uploaded y").returncode == 0
    entry = _entries(project)[0]
    assert entry["meta"]["tool"] == "mcp__drive__upload"
    assert "[tool:" not in entry["description"]


def _declare_turn_tool(project: Path, name: str = "mcp__turn__tool") -> None:
    r = bash(project, "tool", "add", name, "--purpose", "確認する",
             "--effect", "read-only", "--record", "save", "--grain", "turn")
    assert r.returncode == 0, r.stderr


def _fire(project: Path, tool_name: str, *, event="PostToolUse",
          session="no-boundary") -> None:
    payload = json.dumps({"hook_event_name": event, "session_id": session,
                          "cwd": str(project), "tool_name": tool_name,
                          "tool_input": {}})
    r = subprocess.run([str(REPO / "bin" / "beacon-save-hook.sh")],
                       input=payload, capture_output=True, text=True,
                       timeout=60, cwd=str(project))
    assert r.returncode == 0, r.stderr


def test_json_output_discloses_a_degraded_turn_grain(project):
    _declare_turn_tool(project)
    for _ in range(2):
        _fire(project, "mcp__turn__tool")
    body = json.loads(bash(project, "tool", "list", "--json").stdout)
    assert body["degraded"], "--json hides the degradation the text output shows"
    assert body["degraded"][0]["name"] == "mcp__turn__tool"
    record = body["tools"][0]["record"]
    assert record["grain"] == "turn"
    assert record["grain_effective"] == "each"
    assert record["grain_degraded"] is True


def test_json_and_text_agree_on_which_tools_are_degraded(project):
    _declare_turn_tool(project)
    _fire(project, "mcp__turn__tool")
    body = json.loads(bash(project, "tool", "list", "--json").stdout)
    text = bash(project, "tool", "list").stdout
    assert ("mcp__turn__tool" in text) and ("縮退" in text)
    assert [r["name"] for r in body["degraded"]] == ["mcp__turn__tool"]


def test_a_working_fold_reports_no_degradation_in_either_mode(project):
    _declare_turn_tool(project, "mcp__turn__ok")
    _fire(project, "", event="UserPromptSubmit", session="s")
    for _ in range(2):
        _fire(project, "mcp__turn__ok", session="s")
    body = json.loads(bash(project, "tool", "list", "--json").stdout)
    assert body["degraded"] == []
    assert "grain_degraded" not in body["tools"][0]["record"]
    assert len(_entries(project)) == 1, "the fold stopped working"


def test_json_also_carries_the_other_two_advisory_counts(project):
    assert bash(project, "tool", "add", "mcp__a__thing", "--purpose", "p",
                "--effect", "read-only").returncode == 0
    body = json.loads(bash(project, "tool", "list", "--json").stdout)
    assert body["undecided_count"] == 1
    assert "purposeless_count" in body


@pytest.mark.parametrize("code,must_mention", [
    ("no-target", "milestone start"),
    ("empty-summary", "--summary"),
    ("no-milestone", "--target"),
    ("beacon-cli-not-found", "PATH"),
    ("milestone-no-evidence-arm", "milestone"),
    ("opportunity-arm-communications-no-writer", "writer"),
])
def test_every_known_write_failure_names_a_concrete_next_step(code,
                                                               must_mention):
    import sys as _sys
    _sys.path.insert(0, str(REPO / "lib"))
    import cmd_tool
    message = cmd_tool.explain_write_failure(code)
    assert code not in message or must_mention in message, message
    assert must_mention in message, f"{code} -> {message}"
    assert len(message) > 20, message


def test_an_unknown_write_failure_code_still_says_where_to_look():
    import sys as _sys
    _sys.path.insert(0, str(REPO / "lib"))
    import cmd_tool
    message = cmd_tool.explain_write_failure("something-brand-new")
    assert "something-brand-new" in message
    assert "occupation" in message, "the fallback should name where codes come from"


def test_the_write_failure_message_is_not_the_bare_reason_slug(tmp_path):
    (tmp_path / ".beacon").mkdir(parents=True)
    (tmp_path / ".beacon" / "project.json").write_text(json.dumps({
        "name": "t", "profession": "dev", "summary": "",
        "milestones": [], "documents": []}), encoding="utf-8")
    assert bash(tmp_path, "tool", "add", "mcp__x__send_thing", "--purpose",
                "送る", "--effect", "outward", "--record",
                "evidence").returncode == 0
    r = bash(tmp_path, "tool", "used", "mcp__x__send_thing", "--summary", "s")
    assert r.returncode != 0
    assert "記録しませんでした: no-target" not in r.stderr, (
        "the raw slug is still the whole message")
    assert "milestone start" in r.stderr


def test_the_debt_list_explains_the_write_failure_too(tmp_path):
    (tmp_path / ".beacon").mkdir(parents=True)
    (tmp_path / ".beacon" / "project.json").write_text(json.dumps({
        "name": "t", "profession": "dev", "summary": "",
        "milestones": [], "documents": []}), encoding="utf-8")
    assert bash(tmp_path, "tool", "add", "mcp__x__send_thing", "--purpose",
                "送る", "--effect", "outward", "--record",
                "evidence").returncode == 0
    payload = json.dumps({"hook_event_name": "PostToolUse", "session_id": "s",
                          "cwd": str(tmp_path),
                          "tool_name": "mcp__x__send_thing", "tool_input": {}})
    subprocess.run([str(REPO / "bin" / "beacon-save-hook.sh")], input=payload,
                   capture_output=True, text=True, timeout=60,
                   cwd=str(tmp_path))
    out = bash(tmp_path, "tool", "unregistered").stdout
    assert "milestone start" in out, out
