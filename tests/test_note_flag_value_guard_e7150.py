from __future__ import annotations

import json
import pathlib
import subprocess
import sys

import pytest

ROOT = pathlib.Path(__file__).resolve().parent.parent
BEACON = ROOT / "bin" / "beacon"

VALUE_FLAGS = [
    ("note", "list", "--since-days"),
    ("note", "list", "--limit"),
    ("note", "reap", "--since-min"),
]


@pytest.fixture
def project(tmp_path):
    beacon = tmp_path / ".beacon"
    beacon.mkdir()
    (beacon / "project.json").write_text(
        json.dumps({"name": "t", "milestones": []}), encoding="utf-8")
    (beacon / "session_notes.jsonl").write_text(
        json.dumps({"ts": "2026-10-25T00:00:00+00:00", "text": "x"}) + "\n",
        encoding="utf-8")
    import os
    env = dict(os.environ)
    env["BEACON_PROJECT_FILE"] = str(beacon / "project.json")
    return tmp_path, env


def _run(project, args):
    cwd, env = project
    return subprocess.run([sys.executable and str(BEACON)] + args,
                          cwd=str(cwd), env=env, capture_output=True,
                          text=True, timeout=120)


@pytest.mark.skipif(not BEACON.exists(), reason="bin/beacon がない")
@pytest.mark.parametrize("noun,sub,flag", VALUE_FLAGS)
def test_missing_value_is_diagnosed_not_silent(project, noun, sub, flag):
    r = _run(project, [noun, sub, flag])
    assert r.returncode != 0, "値なしのフラグが受理された"
    combined = r.stdout + r.stderr
    assert combined.strip(), "exit だけして何も言っていない (旧実装の挙動)"
    assert flag in combined, combined
    assert "値がありません" in combined, combined


@pytest.mark.skipif(not BEACON.exists(), reason="bin/beacon がない")
def test_following_flag_is_not_swallowed_as_a_value(project):
    r = _run(project, ["note", "reap", "--since-min", "--yes"])
    combined = r.stdout + r.stderr
    assert r.returncode != 0, "フラグを値として食ったまま続行した"
    assert "--yes" in combined and "--since-min" in combined, combined
    assert "別のフラグを値として読み込んでいます" in combined, combined


@pytest.mark.skipif(not BEACON.exists(), reason="bin/beacon がない")
@pytest.mark.parametrize("extra_args", [
    ["note", "list", "oops"],
    ["note", "list", "--json", "oops"],
])
def test_stray_positional_is_rejected_not_swallowed(project, extra_args):
    r = _run(project, extra_args)
    combined = r.stdout + r.stderr
    assert r.returncode != 0, "余分な位置引数を飲んで成功した: " + combined
    assert "oops" in combined, combined
    assert "unexpected argument" in combined, combined


@pytest.mark.skipif(not BEACON.exists(), reason="bin/beacon がない")
def test_a_stray_positional_does_not_dump_the_notes(project):
    r = _run(project, ["note", "list", "oops"])
    assert '"text": "x"' not in r.stdout, "拒否する前にメモを吐いた: " + r.stdout
    assert "x" not in r.stdout.replace("unexpected argument", ""), r.stdout


@pytest.mark.skipif(not BEACON.exists(), reason="bin/beacon がない")
def test_guarded_flags_still_accept_a_real_value(project):
    r = _run(project, ["note", "list", "--limit", "5", "--json"])
    assert r.returncode == 0, r.stdout + r.stderr
    json.loads(r.stdout.strip() or "[]")


@pytest.mark.skipif(not BEACON.exists(), reason="bin/beacon がない")
def test_every_new_value_flag_goes_through_the_guard():
    lines = BEACON.read_text(encoding="utf-8").splitlines()
    start = next(i for i, l in enumerate(lines) if l.strip() == "note)")
    end = next(i for i in range(start + 1, len(lines))
               if lines[i].startswith("    ") and lines[i].strip().endswith(")")
               and not lines[i].startswith("     ")
               and lines[i].strip() not in ("note)",))
    block = lines[start + 1:end]

    flag_cases = [
        (start + 1 + n, l.strip()) for n, l in enumerate(block)
        if l.strip().startswith("--") and "shift 2" in l
    ]
    assert flag_cases, "note ブロックに値取りフラグの case が見つからない (検査が空振り)"

    unguarded = [(ln, text) for ln, text in flag_cases
                 if "_need_flag_value" not in text]
    assert unguarded == [], (
        "note ブロックに値取りフラグのガード漏れ: %s" % unguarded)
