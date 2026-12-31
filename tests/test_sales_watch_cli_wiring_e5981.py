from __future__ import annotations

import json
import os
import shutil
import subprocess
import sys
from pathlib import Path

import pytest

ROOT = Path(__file__).resolve().parent.parent

WATCHED_PREFIXES = ("BEACON_SEND_", "BEACON_WATCH_", "BEACON_ACCOUNT_ID",
                    "BEACON_TS_", "BEACON_RFC822_MSGID", "BEACON_JSON")

_STUB = '''\
import json, os, sys
keys = {}
for k, v in os.environ.items():
    if k.startswith(("BEACON_SEND_", "BEACON_WATCH_", "BEACON_TS_")) or k in (
            "BEACON_ACCOUNT_ID", "BEACON_RFC822_MSGID", "BEACON_JSON"):
        keys[k] = v
print(json.dumps({"subcmd": sys.argv[1], "env": keys}, ensure_ascii=False))
'''


@pytest.fixture
def stub_tree(tmp_path):
    shutil.copytree(ROOT / "bin", tmp_path / "bin")
    lib = tmp_path / "lib"
    lib.mkdir()
    (lib / "commands.py").write_text(_STUB, encoding="utf-8")
    (tmp_path / ".beacon").mkdir()
    (tmp_path / ".beacon" / "project.json").write_text(
        json.dumps({"name": "probe", "milestones": []}), encoding="utf-8")
    return tmp_path


def _run_bash(stub_tree, argv):
    env = dict(os.environ)
    env.pop("BEACON_PROJECT_FILE", None)
    proc = subprocess.run(
        ["bash", str(stub_tree / "bin" / "beacon"), *argv],
        capture_output=True, text=True, cwd=str(stub_tree), env=env)
    return proc


def _run_python(stub_tree, argv):
    sys.path.insert(0, str(ROOT))
    import beacon_cli.dispatch as d

    captured = {}

    def _fake(root, subcmd, env_overrides, *, extra_args=None):
        captured["subcmd"] = subcmd
        captured["env"] = dict(env_overrides)
        return 0

    real = d._run_commands_py
    real_ensure = d._ensure_project
    d._run_commands_py = _fake
    d._ensure_project = lambda: None
    try:
        rc = d.dispatch(stub_tree, list(argv))
    finally:
        d._run_commands_py = real
        d._ensure_project = real_ensure
    return rc, captured


CASES = [
    (["watch", "set", "act-1", "--channel", "email",
      "--thread", "th-9", "--cadence", "30"],
     "watch_set",
     {"BEACON_WATCH_TARGET": "act-1", "BEACON_WATCH_CHANNEL": "email",
      "BEACON_WATCH_THREAD": "th-9", "BEACON_WATCH_CADENCE": "30"}),

    (["watch", "clear", "act-2"], "watch_clear",
     {"BEACON_WATCH_TARGET": "act-2"}),

    (["sales", "identity", "add", "会社", "--email", "a@example.com"],
     "sales_account_add",
     {"BEACON_SEND_LABEL": "会社", "BEACON_SEND_EMAIL": "a@example.com"}),

    (["sales", "identity", "remove", "会社"], "sales_account_remove",
     {"BEACON_SEND_LABEL": "会社"}),

    (["sales", "identity", "route", "会社", "--service", "calendar",
      "--namespace", "mcp__google-calendar", "--alias", "work"],
     "sales_account_route",
     {"BEACON_SEND_LABEL": "会社", "BEACON_SEND_SERVICE": "calendar",
      "BEACON_SEND_NAMESPACE": "mcp__google-calendar", "BEACON_SEND_ALIAS": "work"}),

    (["sales", "identity", "resolve", "会社", "--service", "gmail"],
     "sales_account_resolve",
     {"BEACON_SEND_LABEL": "会社", "BEACON_SEND_SERVICE": "gmail"}),

    (["sales", "identity", "signature", "会社", "--clear"],
     "sales_account_signature",
     {"BEACON_SEND_LABEL": "会社", "BEACON_SEND_SIGNATURE_CLEAR": "1"}),

    (["account", "transcript-source", "set", "acc-1",
      "--type", "drive_folder", "--folder-id", "F1", "--naming", "N", "--tool", "T"],
     "sales_account_transcript_source_set",
     {"BEACON_ACCOUNT_ID": "acc-1", "BEACON_TS_TYPE": "drive_folder",
      "BEACON_TS_FOLDER_ID": "F1", "BEACON_TS_NAMING": "N", "BEACON_TS_TOOL": "T"}),

    (["account", "transcript-source", "get", "acc-2"],
     "sales_account_transcript_source_get",
     {"BEACON_ACCOUNT_ID": "acc-2"}),

    (["sales", "identity", "set", "会社"], "sales_identity_set",
     {"BEACON_SEND_IDENTITY": "会社"}),

    (["sales", "identity", "check", "--from", "a@example.com", "--label", "会社"],
     "sales_identity_check",
     {"BEACON_SEND_FROM": "a@example.com", "BEACON_SEND_LABEL": "会社"}),

    (["sales", "gmail-permalink", "--from", "a@example.com",
      "--msgid", "<x@mail>"], "sales_gmail_permalink",
     {"BEACON_SEND_FROM": "a@example.com", "BEACON_RFC822_MSGID": "<x@mail>"}),
]


@pytest.mark.parametrize("argv,subcmd,expected", CASES,
                         ids=[" ".join(c[0][:3]) for c in CASES])
def test_bash_frontend_maps_flags_to_env(stub_tree, argv, subcmd, expected):
    proc = _run_bash(stub_tree, argv)
    assert proc.returncode == 0, proc.stderr
    got = json.loads(proc.stdout.strip().splitlines()[-1])
    assert got["subcmd"] == subcmd
    for k, v in expected.items():
        assert got["env"].get(k) == v, f"{k}: {got['env'].get(k)!r} != {v!r}"


@pytest.mark.parametrize("argv,subcmd,expected", CASES,
                         ids=[" ".join(c[0][:3]) for c in CASES])
def test_python_frontend_maps_flags_to_env(stub_tree, argv, subcmd, expected):
    rc, cap = _run_python(stub_tree, argv)
    assert rc == 0, cap
    assert cap["subcmd"] == subcmd
    for k, v in expected.items():
        assert cap["env"].get(k) == v, f"{k}: {cap['env'].get(k)!r} != {v!r}"


@pytest.mark.parametrize("argv,subcmd,expected", CASES,
                         ids=[" ".join(c[0][:3]) for c in CASES])
def test_both_frontends_agree(stub_tree, argv, subcmd, expected):
    proc = _run_bash(stub_tree, argv)
    assert proc.returncode == 0, proc.stderr
    bash_env = json.loads(proc.stdout.strip().splitlines()[-1])["env"]
    _, cap = _run_python(stub_tree, argv)
    py_env = {k: v for k, v in cap["env"].items()
              if k.startswith(WATCHED_PREFIXES[:-1]) or k in
              ("BEACON_ACCOUNT_ID", "BEACON_RFC822_MSGID", "BEACON_JSON")}
    for k in set(bash_env) | set(py_env):
        assert bash_env.get(k, "") == py_env.get(k, ""), (
            f"{k}: bash={bash_env.get(k)!r} python={py_env.get(k)!r}")


MISSING = [
    (["watch", "set", "act-1"], "--channel なし"),
    (["watch", "clear"], "work-item-id なし"),
    (["sales", "identity", "add", "会社"], "--email なし"),
    (["sales", "identity", "remove"], "label なし"),
    (["sales", "identity", "route", "会社", "--service", "gmail"], "--namespace なし"),
    (["sales", "identity", "resolve"], "--service なし"),
    (["sales", "identity", "signature"], "label なし"),
    (["account", "transcript-source", "get"], "acc-id なし"),
    (["sales", "identity", "set"], "identity なし"),
    (["sales", "identity", "check"], "--from なし"),
    (["sales", "gmail-permalink", "--msgid", "<x@mail>"], "--from なし"),
]


@pytest.mark.parametrize("argv,why", MISSING, ids=[m[1] for m in MISSING])
def test_bash_refuses_when_a_required_argument_is_missing(stub_tree, argv, why):
    proc = _run_bash(stub_tree, argv)
    assert proc.returncode != 0, f"{why}: 黙って通ってしまった ({proc.stdout!r})"
    assert "Usage:" in proc.stdout + proc.stderr


@pytest.mark.parametrize("argv,why", MISSING, ids=[m[1] for m in MISSING])
def test_python_refuses_when_a_required_argument_is_missing(stub_tree, argv, why):
    rc, cap = _run_python(stub_tree, argv)
    assert rc != 0, f"{why}: 黙って通ってしまった ({cap!r})"
    assert "subcmd" not in cap, f"{why}: 拒否したはずが commands.py を呼んでいる"
