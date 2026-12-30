from __future__ import annotations

import json
import os
import subprocess
import sys
from pathlib import Path

import pytest

REPO = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(REPO / "lib"))

import commands as cmds
import tool_ledger as tl
import tool_usage_debt as debt

BEACON = REPO / "bin" / "beacon"


def _save_spec():
    return next(s for s in cmds.HOOK_MANIFEST if s["key"] == "save")


def _installed_as(spec, *, matcher, timeout=None, status=None):
    command = cmds._resolve_manifest_hook_command(spec)
    assert command, "the save hook's command must resolve in this checkout"
    entry = {"hooks": [{
        "type": "command", "command": command,
        "timeout": spec["timeout"] if timeout is None else timeout,
        "statusMessage": spec["statusMessage"] if status is None else status,
    }]}
    if matcher is not None:
        entry["matcher"] = matcher
    return {event: [json.loads(json.dumps(entry))] for event in spec["events"]}


def test_installer_rewrites_a_hook_whose_matcher_predates_the_manifest():
    spec = _save_spec()
    assert spec.get("matcher") == "*", (
        "this test is about the widened matcher; the manifest no longer "
        "declares `*` for the save hook, so it is stale")
    hooks = _installed_as(spec, matcher="mcp__")

    assert cmds._install_manifest_hook(hooks, spec) is True, (
        "the installer reported no change, so an existing install keeps the "
        "old matcher — the declaration changes and nothing happens")
    for event in spec["events"]:
        matchers = [e.get("matcher") for e in hooks[event]]
        assert "*" in matchers, (
            f"{event}: matcher is still {matchers}, so the hook goes on "
            f"filtering out the tool calls this version means to see")
    assert cmds._manifest_hook_drift(hooks, spec) == []


@pytest.mark.parametrize("field, installed", [
    ("matcher", {"matcher": "mcp__"}),
    ("timeout", {"timeout": 3}),
    ("statusMessage", {"status": "something older"}),
])
def test_every_declared_field_is_compared_not_just_the_command(field, installed):
    spec = _save_spec()
    kwargs = {"matcher": spec.get("matcher")}
    kwargs.update(installed)
    hooks = _installed_as(spec, **kwargs)

    drift = cmds._manifest_hook_drift(hooks, spec)
    assert any(f == field for _event, f in drift), (
        f"a stale {field} was not reported as drift: {drift}")
    assert cmds._install_manifest_hook(hooks, spec) is True
    assert cmds._manifest_hook_drift(hooks, spec) == [], (
        f"the installer did not bring {field} up to the declaration")


def test_an_install_matching_the_manifest_is_left_alone():
    spec = _save_spec()
    hooks = _installed_as(spec, matcher=spec.get("matcher"))
    assert cmds._manifest_hook_drift(hooks, spec) == []
    assert cmds._install_manifest_hook(hooks, spec) is False


def test_doctor_names_a_hook_that_is_wired_differently_than_declared():
    source = (REPO / "lib" / "commands.py").read_text(encoding="utf-8")
    assert "_manifest_hook_drift(_all_hooks, spec)" in source, (
        "doctor does not consult the drift check, so a stale matcher stays "
        "invisible until someone reads settings.json by hand")
    assert "are wired \nhistorically-impossible" not in source
    assert "wired " in source and "differently than declared" in source


def _run(args, cwd, env_extra=None):
    env = dict(os.environ)
    env.pop("BEACON_SURFACE_PROBE", None)
    env.pop("BEACON_HELP_ONLY", None)
    env.update(env_extra or {})
    return subprocess.run([str(BEACON)] + args, capture_output=True, text=True,
                          cwd=str(cwd), env=env, timeout=120,
                          stdin=subprocess.DEVNULL)


def _json(proc, what):
    assert proc.stdout.strip(), (
        f"{what} printed nothing on stdout (exit {proc.returncode})\n"
        f"--- stderr ---\n{proc.stderr}")
    try:
        return json.loads(proc.stdout)
    except json.JSONDecodeError as exc:
        raise AssertionError(
            f"{what} did not print JSON ({exc})\n"
            f"--- stdout ---\n{proc.stdout}\n--- stderr ---\n{proc.stderr}"
        ) from None


def _seed_debt(project, *rows):
    path = Path(debt.debt_path(str(project / ".beacon")))
    path.parent.mkdir(parents=True, exist_ok=True)
    path.write_text(json.dumps({"unregistered": list(rows)}, ensure_ascii=False),
                    encoding="utf-8")
    assert debt.load_debt(str(path)), "the seeded debt row is not readable back"


def _seed_degraded(project, name):
    import tool_turn
    path = Path(tool_turn.turn_path(str(project / ".beacon")))
    path.parent.mkdir(parents=True, exist_ok=True)
    path.write_text(json.dumps({"degraded": {
        name: {"count": 1, "last_seen": "2026-01-01T00:00:00Z"}}}),
        encoding="utf-8")
    assert [r["name"] for r in tool_turn.degraded_tools(str(path))] == [name]


@pytest.fixture
def project(tmp_path, monkeypatch):
    monkeypatch.delenv("BEACON_SESSION_KIND", raising=False)
    proc = _run(["init", "--name", "t", "--objective", "t",
                 "--retro-day", "friday", "--storage", "local"], tmp_path)
    assert proc.returncode == 0, f"init failed:\n{proc.stdout}\n{proc.stderr}"
    return tmp_path


def test_a_failed_write_explains_itself_on_the_json_channel_too(project):
    add = _run(["tool", "add", "mcp__x__send_thing", "--purpose", "p",
                "--effect", "outward", "--record", "evidence"], project)
    assert add.returncode == 0, f"{add.stdout}\n{add.stderr}"

    used = _run(["tool", "used", "mcp__x__send_thing", "--summary", "s",
                 "--json"], project)
    body = _json(used, "`tool used --json`")
    assert body.get("recorded") is False, body
    assert body.get("message"), (
        f"the JSON body carries only the code {body.get('reason')!r} with no "
        f"sentence: {body}")

    text = _run(["tool", "used", "mcp__x__send_thing", "--summary", "s"],
                project)
    reason = body["reason"]
    sys.path.insert(0, str(REPO / "lib"))
    import cmd_tool
    assert body["message"] == cmd_tool.explain_write_failure(reason), (
        "the two channels explain the same failure differently")
    assert reason not in body["message"] or len(body["message"]) > len(reason)
    assert text.returncode == 1 and used.returncode == 1


def test_the_debt_list_explains_the_write_failure_on_both_channels(project):
    row = {"name": "mcp__x__send_thing", "count": 1,
           "last_seen": "2026-01-01T00:00:00Z",
           "reason": debt.REASON_WRITE_FAILED, "detail": "no-target"}
    _seed_debt(project, row)

    payload = _json(_run(["tool", "unregistered", "--json"], project),
                    "`tool unregistered --json`")
    assert debt.REASON_WRITE_FAILED in payload, (
        f"no bucket for {debt.REASON_WRITE_FAILED!r}; keys are "
        f"{sorted(payload)} (see the sibling test on the reason's spelling)")
    bucket = payload[debt.REASON_WRITE_FAILED]
    assert bucket, payload
    assert bucket[0].get("detail_message"), (
        f"the JSON row carries only detail={bucket[0].get('detail')!r}: "
        f"{bucket[0]}")


def test_the_debt_payload_is_keyed_by_the_reason_constant_itself(project):
    row = {"name": "t", "count": 1, "last_seen": "2026-01-01T00:00:00Z",
           "reason": debt.REASON_WRITE_FAILED, "detail": "no-target"}
    _seed_debt(project, row)

    payload = _json(_run(["tool", "unregistered", "--json"], project),
                    "`tool unregistered --json`")
    for reason in debt.REASONS:
        assert reason in payload, (
            f"{reason!r} has no bucket; the payload keys are "
            f"{sorted(payload)} — a second spelling of the reason")
        for entry in payload[reason]:
            assert entry.get("reason") == reason, (
                f"bucket {reason!r} holds a row whose own reason is "
                f"{entry.get('reason')!r}")


def test_no_second_machine_spelling_of_a_reason_exists():
    for reason, meta in debt.REASON_DISPLAY.items():
        assert "key" not in meta, (
            f"{reason!r} carries a separate machine name {meta.get('key')!r}; "
            f"two spellings of one concept is what drifted")


def test_a_filtered_listing_only_reports_on_what_it_returned(project):
    assert _run(["tool", "add", "mcp__a__undecided", "--purpose", "p",
                 "--effect", "read-only"], project).returncode == 0
    assert _run(["tool", "add", "mcp__b__decided", "--purpose", "p",
                 "--effect", "outward", "--record", "evidence",
                 "--grain", "turn"], project).returncode == 0
    _seed_degraded(project, "mcp__b__decided")

    full = _json(_run(["tool", "list", "--json"], project),
                 "`tool list --json`")
    assert any(r["name"] == "mcp__b__decided" for r in full.get("degraded", [])), (
        "the unfiltered view should still show the degraded-grain tool; "
        "otherwise this test proves nothing about scoping")

    narrowed = _json(_run(["tool", "list", "--undecided", "--json"], project),
                     "`tool list --undecided --json`")
    shown = {r["name"] for r in narrowed["tools"]}
    assert shown == {"mcp__a__undecided"}, shown
    for name in [r["name"] for r in narrowed.get("degraded", [])]:
        assert name in shown, (
            f"`degraded` names {name!r}, which this response never returned")


def test_every_record_plan_action_has_an_explanation():
    source = (REPO / "lib" / "cmd_tool.py").read_text(encoding="utf-8")
    start = source.index("            reasons = {")
    end = source.index("}", source.index("unregistered", start))
    block = source[start:end]
    explained = {a for a in tl.RECORD_PLAN_ACTIONS if f'"{a}":' in block}
    assert explained | {"record"} == set(tl.RECORD_PLAN_ACTIONS), (
        f"actions with no sentence: "
        f"{sorted(set(tl.RECORD_PLAN_ACTIONS) - explained - {'record'})} — "
        f"they would print the raw action word")


def test_the_action_vocabulary_matches_what_record_plan_can_return():
    source = (REPO / "lib" / "tool_ledger.py").read_text(encoding="utf-8")
    produced = set(__import__("re").findall(r'\{"action":\s*"([a-z]+)"', source))
    assert produced, "could not read the actions out of record_plan"
    assert produced <= set(tl.RECORD_PLAN_ACTIONS), (
        f"record_plan returns {sorted(produced - set(tl.RECORD_PLAN_ACTIONS))} "
        f"which RECORD_PLAN_ACTIONS does not list")
    assert tl.DEBT_ACTIONS <= tl.RECORD_PLAN_ACTIONS
