from __future__ import annotations

import argparse
import io
import json
import os
import shutil
import subprocess
import sys
from pathlib import Path

import pytest

ROOT = Path(__file__).resolve().parent.parent

WATCHED = ("BEACON_BUS_RECIPIENT_CONFIRMED", "BEACON_BUS_RECIPIENT_USER",
           "BEACON_BUS_RECIPIENT_SESSION", "BEACON_BUS_MANUAL",
           "BEACON_BUS_CHANNEL")

_STUB = '''\
import json, os, sys
keys = {k: v for k, v in os.environ.items() if k.startswith("BEACON_BUS_")}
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


def _run_bash(stub_tree, argv, *, _noise_before_exec=None):
    env = dict(os.environ)
    env.pop("BEACON_PROJECT_FILE", None)
    own_err = stub_tree / "frontend-own.stderr"
    env["BEACON_TEST_FRONTEND_STDERR"] = str(own_err)
    preexec = None
    if _noise_before_exec is not None:
        payload = _noise_before_exec.encode()

        def preexec():
            os.write(2, payload)

    proc = subprocess.run(
        ["bash", "-c", 'exec 2>"$BEACON_TEST_FRONTEND_STDERR"; exec bash "$@"',
         "bash", str(stub_tree / "bin" / "beacon"), *argv],
        capture_output=True, text=True, cwd=str(stub_tree), env=env,
        preexec_fn=preexec)
    return subprocess.CompletedProcess(
        proc.args, proc.returncode, proc.stdout,
        own_err.read_text(encoding="utf-8") if own_err.exists() else "")


def _run_python(stub_tree, argv):
    sys.path.insert(0, str(ROOT))
    import beacon_cli.dispatch as d
    captured = {}

    def _fake(root, subcmd, env_overrides, *, extra_args=None):
        captured["subcmd"] = subcmd
        captured["env"] = dict(env_overrides)
        return 0

    real, real_ensure = d._run_commands_py, d._ensure_project
    d._run_commands_py = _fake
    d._ensure_project = lambda: None
    buf = io.StringIO()
    real_stderr = sys.stderr
    sys.stderr = buf
    try:
        rc = d.dispatch(stub_tree, list(argv))
    finally:
        sys.stderr = real_stderr
        d._run_commands_py = real
        d._ensure_project = real_ensure
    captured["stderr"] = buf.getvalue()
    return rc, captured


def _bash_env(proc):
    for line in proc.stdout.splitlines():
        line = line.strip()
        if line.startswith("{"):
            return json.loads(line)["env"]
    raise AssertionError("stub produced no JSON: " + proc.stdout + proc.stderr)


CASES = [
    (["bus", "send", "--channel", "dm", "--to", "sv-1",
      "--payload", '{"text":"x"}', "--recipient-confirmed"],
     {"BEACON_BUS_RECIPIENT_CONFIRMED": "1", "BEACON_BUS_RECIPIENT_SESSION": "sv-1"}),

    (["bus", "send", "--channel", "dm", "--to-user", "uid-9",
      "--payload", '{"text":"x"}'],
     {"BEACON_BUS_RECIPIENT_USER": "uid-9", "BEACON_BUS_RECIPIENT_CONFIRMED": ""}),

    (["bus", "send", "--channel", "dm", "--to", "sv-1",
      "--payload", '{"text":"x"}', "--manual", "--recipient-confirmed"],
     {"BEACON_BUS_MANUAL": "1", "BEACON_BUS_RECIPIENT_CONFIRMED": "1"}),

    (["bus", "send", "--channel", "dm", "--to", "sv-1", "--payload", '{"text":"x"}'],
     {"BEACON_BUS_RECIPIENT_CONFIRMED": ""}),
]


@pytest.mark.parametrize("argv,expected", CASES, ids=[c[0][3] + "/" + "+".join(
    a for a in c[0] if a.startswith("--")) for c in CASES])
def test_python_frontend_passes_the_cross_user_flags(stub_tree, argv, expected):
    rc, cap = _run_python(stub_tree, argv)
    assert rc == 0, cap
    for k, v in expected.items():
        assert cap["env"].get(k, "") == v, (k, cap["env"].get(k), cap["env"])


@pytest.mark.parametrize("argv,expected", CASES, ids=[c[0][3] + "/" + "+".join(
    a for a in c[0] if a.startswith("--")) for c in CASES])
def test_both_frontends_agree_on_the_cross_user_flags(stub_tree, argv, expected):
    bash_env = _bash_env(_run_bash(stub_tree, argv))
    _, cap = _run_python(stub_tree, argv)
    for k in expected:
        assert bash_env.get(k, "") == cap["env"].get(k, ""), (
            k, "bash=" + repr(bash_env.get(k)), "python=" + repr(cap["env"].get(k)))


def test_to_and_to_user_are_mutually_exclusive_on_both_frontends(stub_tree):
    argv = ["bus", "send", "--channel", "dm", "--to", "sv-1",
            "--to-user", "uid-9", "--payload", "{}"]
    proc = _run_bash(stub_tree, argv)
    rc, cap = _run_python(stub_tree, argv)
    assert proc.returncode == 2, proc.stdout + proc.stderr
    assert rc == 2
    assert "相互排他" in proc.stderr, proc.stderr
    assert proc.stderr.strip() == cap["stderr"].strip(), (
        "両フロントの拒否文が食い違っています:\n"
        "  bash  : " + repr(proc.stderr.strip()) + "\n"
        "  python: " + repr(cap["stderr"].strip()))


def test_the_flags_the_server_gate_depends_on_are_read_by_the_implementation():
    src = (ROOT / "lib" / "cmd_bus.py").read_text(encoding="utf-8")
    assert "BEACON_BUS_RECIPIENT_CONFIRMED" in src
    assert "BEACON_BUS_RECIPIENT_USER" in src

DM_SEND_CASES = [
    (["dm", "send", "--to", "sv-1", "--payload", '{"text":"x"}',
      "--recipient-confirmed"],
     {"BEACON_BUS_RECIPIENT_CONFIRMED": "1", "BEACON_BUS_RECIPIENT_SESSION": "sv-1",
      "BEACON_BUS_CHANNEL": "dm"}),
    (["dm", "send", "--to-user", "uid-9", "--payload", '{"text":"x"}'],
     {"BEACON_BUS_RECIPIENT_USER": "uid-9", "BEACON_BUS_CHANNEL": "dm"}),
]


@pytest.mark.parametrize("argv,expected", DM_SEND_CASES,
                         ids=["dm-send/recipient-confirmed", "dm-send/to-user"])
def test_canonical_dm_send_takes_the_cross_user_flags_too(stub_tree, argv, expected):
    rc, cap = _run_python(stub_tree, argv)
    assert rc == 0, cap
    for k, v in expected.items():
        assert cap["env"].get(k, "") == v, (k, cap["env"].get(k), cap["env"])


def test_dm_send_and_bus_send_declare_the_same_flag_surface():
    sys.path.insert(0, str(ROOT))
    from beacon_cli import dispatch as d
    parser = d.build_parser()

    def _flags(path):
        node = parser
        for token in path:
            sub = next(a for a in node._actions
                       if isinstance(a, argparse._SubParsersAction))
            node = sub.choices[token]
        return {o for a in node._actions for o in a.option_strings}

    bus = _flags(["bus", "send"])
    dm = _flags(["dm", "send"])
    assert bus - dm == {"--channel"}, (
        "bus send にあって dm send に無い旗 (--channel 以外): " + repr(bus - dm - {"--channel"}))
    assert dm - bus == set(), "dm send にあって bus send に無い旗: " + repr(dm - bus)


@pytest.mark.parametrize("argv", [
    ["bus", "send", "--help"],
    ["bus", "listen", "-h"],
    ["dm", "send", "--help"],
])
def test_help_explains_instead_of_crashing(stub_tree, argv):
    rc, cap = _run_python(stub_tree, argv)
    assert rc == 0, cap


def test_both_frontends_describe_bus_send_the_same_way():
    bash_src = (ROOT / "bin" / "beacon").read_text(encoding="utf-8")
    line = next(l for l in bash_src.splitlines()
                if l.strip().startswith("Usage: beacon bus send"))
    for flag in ("--to-user", "--recipient-confirmed", "--manual"):
        assert flag in line, "bash の usage が " + flag + " を載せていません: " + line


def test_fanout_states_the_empty_recipient_user(stub_tree):
    env = dict(os.environ)
    env.pop("BEACON_PROJECT_FILE", None)
    env["BEACON_BUS_RECIPIENT_USER"] = "stale-leak"
    proc = subprocess.run(
        ["bash", str(stub_tree / "bin" / "beacon"), "bus", "send",
         "--channel", "dm", "--to", "sv-1", "--to", "sv-2",
         "--payload", '{"text":"x"}'],
        capture_output=True, text=True, cwd=str(stub_tree), env=env)
    seen = [json.loads(l)["env"] for l in proc.stdout.splitlines()
            if l.strip().startswith("{")]
    assert seen, proc.stdout + proc.stderr
    for e in seen:
        assert e.get("BEACON_BUS_RECIPIENT_USER", "") == "", (
            "呼び出し元の古い値が漏れています: " + repr(e.get("BEACON_BUS_RECIPIENT_USER")))


_POSIX_ONLY = "preexec_fn (fork 後 exec 前に子で走る口) は POSIX のみ"


@pytest.mark.skipif(os.name != "posix", reason=_POSIX_ONLY)
def test_the_bash_capture_excludes_noise_written_before_exec(stub_tree):
    noise = ("I1005 15:24:48.603009 67430876 ev_poll_posix.cc:593] "
             "FD from fork parent still in poll list: fd(23, generation: 1)\n")
    argv = ["bus", "send", "--channel", "dm", "--to", "sv-1",
            "--to-user", "uid-9", "--payload", "{}"]
    proc = _run_bash(stub_tree, argv, _noise_before_exec=noise)
    assert "ev_poll_posix" not in proc.stderr, (
        "exec 前のノイズが beacon の出力として捕まっている:\n" + repr(proc.stderr))
    assert "相互排他" in proc.stderr, (
        "ノイズを除くついでに beacon 自身の出力まで落としている:\n"
        + repr(proc.stderr))
    assert proc.returncode == 2, proc.stdout


@pytest.mark.skipif(os.name != "posix", reason=_POSIX_ONLY)
def test_the_two_frontends_still_agree_when_the_child_is_noisy(stub_tree):
    noise = "I1005 ev_poll_posix.cc:593] FD from fork parent still in poll list\n"
    argv = ["bus", "send", "--channel", "dm", "--to", "sv-1",
            "--to-user", "uid-9", "--payload", "{}"]
    proc = _run_bash(stub_tree, argv, _noise_before_exec=noise)
    _rc, cap = _run_python(stub_tree, argv)
    assert proc.stderr.strip() == cap["stderr"].strip(), (
        "ノイズ下で両フロントの一致判定が壊れている:\n"
        "  bash  : " + repr(proc.stderr.strip()) + "\n"
        "  python: " + repr(cap["stderr"].strip()))
