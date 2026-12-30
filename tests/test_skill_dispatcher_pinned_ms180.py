from __future__ import annotations

import importlib.util
import inspect
import itertools
import json
import pathlib
import subprocess
import sys

import pytest

REPO = pathlib.Path(__file__).resolve().parents[1]
LIB = REPO / "lib"
sys.path.insert(0, str(LIB))

import tool_effect as te
import tool_ledger as tl

GATE = REPO / "bin" / "beacon-untrusted-tool-gate.py"

UNREADABLE = [
    {},
    {"skill": ""},
    {"skill": "   "},
    {"skill": None},
    {"skill_name": "beacon-dm-send"},
    {"skill": None, "command": ""},
]


def test_every_known_dispatcher_is_pinned():
    for dispatcher in ("Task", "Agent", "Skill", "SlashCommand", "KillShell"):
        assert tl.pinned_effect(dispatcher), (
            f"{dispatcher} is not pinned, so a ledger row may declare it "
            f"read-only and answer for whatever it dispatches")
    assert tl.is_softening("Skill", tl.EFFECT_READ_ONLY) is True


@pytest.mark.parametrize("spelling", ["Skill", "skill", "SKILL"])
def test_no_spelling_of_the_dispatcher_can_be_declared_read_only(spelling):
    with pytest.raises(tl.ToolLedgerError):
        tl.build_record(spelling, purpose="x", effect=tl.EFFECT_READ_ONLY)


def test_a_stricter_declaration_for_the_dispatcher_is_still_allowed():
    row = tl.build_record("Skill", purpose="x", effect=tl.EFFECT_STATE_CHANGE)
    assert row["effect"] == tl.EFFECT_STATE_CHANGE


def test_a_real_skill_can_still_declare_read_only():
    row = tl.build_record("frobnicate-thing", purpose="x",
                          effect=tl.EFFECT_READ_ONLY)
    assert row["effect"] == tl.EFFECT_READ_ONLY


def test_pinning_a_dispatcher_does_not_change_what_the_classifier_answers(
        monkeypatch):
    pinned_dispatchers = ["Skill", "SlashCommand", "KillShell"]
    payloads = UNREADABLE + [{"skill": "review"}, {"command": "/beacon-note x"}]
    declareds = ["", te.READ_ONLY, te.SIDE_EFFECT]

    without = frozenset(te.BUILTIN_SIDE_EFFECT) - set(pinned_dispatchers)
    assert len(without) == len(te.BUILTIN_SIDE_EFFECT) - len(pinned_dispatchers), (
        "the dispatchers this test narrows are not all in the set, so the "
        "comparison below would prove nothing")

    before = {}
    for name in pinned_dispatchers + ["Bash", "Read", "mcp__w__frobnicate"]:
        for payload, declared in itertools.product(payloads, declareds):
            key = (name, json.dumps(payload, sort_keys=True), declared)
            before[key] = te.classify_tool(name, payload, declared)

    monkeypatch.setattr(te, "BUILTIN_SIDE_EFFECT", without)
    diffs = [(k, before[k], te.classify_tool(k[0], json.loads(k[1]), k[2]))
             for k in before
             if before[k] != te.classify_tool(k[0], json.loads(k[1]), k[2])]
    assert diffs == [], (
        f"removing the dispatchers from the pinned set changed the "
        f"classifier's answers, so pinning them was not inert: {diffs[:5]}")


def test_the_skill_branch_decides_before_the_builtin_table_is_consulted():
    source = inspect.getsource(te.classify_tool)
    lines = source.split("\n")
    skill_branch = next(i for i, l in enumerate(lines)
                        if 'name == "Skill"' in l)
    builtin_lookup = next(i for i, l in enumerate(lines)
                          if "name in BUILTIN_SIDE_EFFECT" in l)
    assert skill_branch < builtin_lookup, (
        "the Skill branch no longer runs before the built-in table: pinning "
        "Skill now decides Skill calls by the wrapper name, which is the hole "
        "tests/test_skill_dispatcher_pinned_ms180.py exists to keep closed")


def test_an_unenumerated_dispatcher_can_still_be_declared_read_only():
    unenumerated = "FutureDispatcher"
    assert unenumerated not in te.BUILTIN_SIDE_EFFECT
    assert not te.has_write_verb(unenumerated), (
        "pick a name with no write verb, or this proves nothing about the set")
    row = tl.build_record(unenumerated, purpose="x",
                          effect=tl.EFFECT_READ_ONLY)
    assert row["effect"] == tl.EFFECT_READ_ONLY, (
        "an unenumerated dispatcher-shaped name is no longer declarable "
        "read-only — if that is now structural, delete this test")


@pytest.fixture
def armed(tmp_path):
    (tmp_path / ".beacon").mkdir(parents=True, exist_ok=True)
    (tmp_path / ".beacon" / "project.json").write_text(json.dumps({
        "name": "t", "profession": "dev", "summary": "",
        "milestones": [{"id": "ms-1", "title": "T", "status": "in_progress",
                        "progress": 0, "entries": []}], "documents": []},
        ensure_ascii=False), encoding="utf-8")
    spec = importlib.util.spec_from_file_location(
        "_ut_for_pin_test", LIB / "untrusted_turn.py")
    module = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(module)
    module.arm(str(tmp_path), "sQ", sources=["dm:x"])
    return tmp_path


def _seed_raw(root: pathlib.Path, *rows: dict) -> None:
    path = tl.ledger_path(root)
    led = tl.load_ledger(path)
    led["tools"] = list(rows)
    tl.save_ledger(path, led)


def _gate(root: pathlib.Path, tool_input) -> str:
    body = json.dumps({"hook_event_name": "PreToolUse", "session_id": "sQ",
                       "cwd": str(root), "tool_name": "Skill",
                       "tool_input": tool_input})
    proc = subprocess.run([sys.executable, str(GATE)], input=body,
                          capture_output=True, text=True, timeout=60,
                          cwd=str(root))
    out = (proc.stdout or "").strip()
    if not out:
        return "not-gated"
    return (json.loads(out).get("hookSpecificOutput", {})
            .get("permissionDecision") or "unknown")


@pytest.mark.parametrize("payload", UNREADABLE,
                         ids=[json.dumps(p, sort_keys=True) for p in UNREADABLE])
def test_an_unreadable_skill_payload_stays_gated_despite_a_dispatcher_row(
        armed, payload):
    _seed_raw(armed, {"name": "Skill", "purpose": "x", "effect": "read-only",
                      "record": {"sink": "undecided"}})
    assert _gate(armed, payload) == "ask", (
        f"a hand-written `Skill` read-only row let {payload!r} through an "
        f"armed untrusted turn with no prompt")


def test_a_readable_declared_skill_still_passes(armed):
    _seed_raw(armed,
              {"name": "Skill", "purpose": "x", "effect": "read-only",
               "record": {"sink": "undecided"}},
              {"name": "frobnicate-thing", "purpose": "x",
               "effect": "read-only", "record": {"sink": "undecided"}})
    assert _gate(armed, {"skill": "frobnicate-thing"}) == "not-gated"


BEACON = REPO / "bin" / "beacon"

REFUSALS = [
    ("pinned-dispatcher", ["Skill", "--purpose", "x", "--effect", "read-only"]),
    ("pinned-builtin", ["Bash", "--purpose", "x", "--effect", "read-only"]),
    ("write-verb-name", ["send_thing", "--purpose", "x", "--effect", "read-only"]),
    ("no-purpose", ["nm", "--effect", "read-only"]),
    ("no-effect", ["nm", "--purpose", "x"]),
    ("both-record-flags", ["nm", "--purpose", "x", "--effect", "read-only",
                           "--record", "evidence", "--no-record", "r"]),
    ("unknown-recorder", ["nm", "--purpose", "x", "--effect", "outward",
                          "--record", "webhook"]),
    ("unknown-grain", ["nm", "--purpose", "x", "--effect", "outward",
                       "--record", "evidence", "--grain", "hourly"]),
]


@pytest.fixture
def project(tmp_path):
    proc = subprocess.run(
        [str(BEACON), "init", "--name", "t", "--objective", "t",
         "--retro-day", "friday", "--storage", "local"],
        capture_output=True, text=True, cwd=str(tmp_path), timeout=120,
        stdin=subprocess.DEVNULL)
    assert proc.returncode == 0, f"{proc.stdout}\n{proc.stderr}"
    return tmp_path


def _lines(*streams) -> list:
    out = []
    for stream in streams:
        out.extend(line.strip() for line in (stream or "").split("\n")
                   if line.strip())
    return out


def _json_line(*streams):
    for line in _lines(*streams):
        if line.startswith("{"):
            try:
                return json.loads(line)
            except json.JSONDecodeError:
                continue
    return None


@pytest.mark.parametrize("label, args", REFUSALS, ids=[r[0] for r in REFUSALS])
def test_every_refusal_answers_in_json_when_json_was_asked_for(
        project, label, args):
    proc = subprocess.run([str(BEACON), "tool", "add"] + args + ["--json"],
                          capture_output=True, text=True, cwd=str(project),
                          timeout=120, stdin=subprocess.DEVNULL)
    assert proc.returncode != 0, f"{label} was not refused: {proc.stdout}"
    body = _json_line(proc.stdout, proc.stderr)
    assert body is not None, (
        f"{label}: --json was asked for and the refusal answered in prose, so "
        f"a caller parsing JSON learns nothing about why:\n"
        f"--- stdout ---\n{proc.stdout}\n--- stderr ---\n{proc.stderr}")
    assert body.get("error"), f"{label}: no error field in {body}"


@pytest.mark.parametrize("label, args", REFUSALS, ids=[r[0] for r in REFUSALS])
def test_the_human_refusal_is_unchanged_without_json(project, label, args):
    proc = subprocess.run([str(BEACON), "tool", "add"] + args,
                          capture_output=True, text=True, cwd=str(project),
                          timeout=120, stdin=subprocess.DEVNULL)
    assert proc.returncode != 0
    lines = _lines(proc.stderr)
    assert any(line.startswith("Error: ") for line in lines), (
        f"{label}: no human-readable refusal line:\n{proc.stderr}")
    assert _json_line(proc.stderr) is None, (
        f"{label}: the human channel got JSON; the two shapes were swapped "
        f"rather than separated:\n{proc.stderr}")
