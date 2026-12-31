from __future__ import annotations

import importlib.util
import json
import os
import subprocess
from pathlib import Path

import pytest


SCRIPT = Path(__file__).resolve().parent.parent / "bin" / "context-usage-monitor.sh"


def _write_transcript(path: Path, *, model: str, input_tokens: int) -> None:
    entry = {
        "message": {
            "role": "assistant",
            "model": model,
            "usage": {
                "input_tokens": input_tokens,
                "cache_read_input_tokens": 0,
                "cache_creation_input_tokens": 0,
            },
        }
    }
    path.write_text(json.dumps(entry) + "\n")


@pytest.fixture
def project_dir(tmp_path):
    beacon = tmp_path / ".beacon"
    beacon.mkdir()
    (beacon / "project.json").write_text(json.dumps({"name": "t", "milestones": []}))
    (tmp_path / ".claude").mkdir()
    return tmp_path


def _run(transcript: Path, project_dir: Path, session_id: str = "drift-sess"):
    env = os.environ.copy()
    env.pop("BEACON_CONTEXT_LIMIT", None)
    payload = json.dumps({"session_id": session_id,
                          "transcript_path": str(transcript)})
    return subprocess.run(
        ["bash", str(SCRIPT)],
        input=payload, capture_output=True, text=True,
        cwd=str(project_dir), env=env, timeout=30,
    )


def test_wired_sh_writes_context_pct(project_dir, tmp_path):
    transcript = tmp_path / "t.jsonl"
    _write_transcript(transcript, model="claude-opus-4-8", input_tokens=300_000)

    result = _run(transcript, project_dir)
    assert result.returncode == 0, result.stderr

    own = json.loads(
        (project_dir / ".claude" / "context-usage" / "drift-sess.json").read_text())
    assert own["context_pct"] == 30, own
    assert own["context_used"] == 300_000, own
    assert own["context_limit"] == 1_000_000, own
    assert own["session_id"] == "drift-sess"
    assert 20 in own["notified_thresholds"]
    assert isinstance(own.get("pids"), list) and own["pids"], own
    assert not (project_dir / ".claude" / "context-usage-state.json").exists(), (
        "旧式ファイルが配線経路から作られている")


def test_sh_delegates_not_reimplements():
    code_lines = [
        ln for ln in SCRIPT.read_text().splitlines()
        if ln.strip() and not ln.lstrip().startswith("#")
    ]
    code = "\n".join(code_lines)
    assert "exec" in code and "context-usage-monitor.py" in code, code
    for reimpl_marker in ("STATE_FILE=", "json.dump", "notified_thresholds",
                          "context-usage-state.json"):
        assert reimpl_marker not in code, (
            f"bash hook has executable code containing {reimpl_marker!r} — it "
            "looks like a reintroduced in-file reimplementation. Delegate to "
            "beacon_cli/hooks/context_monitor.py (the single canonical impl).")
    assert "pwd -P" in code, (
        "shim should resolve SCRIPT_DIR via `cd -- $(dirname -- $0) && pwd -P` "
        "so delegation is location-independent (bare-name invocation edge).")


def _load_standalone():
    path = Path(__file__).resolve().parent.parent / "bin" / "context-usage-monitor.py"
    spec = importlib.util.spec_from_file_location("cum_standalone_e6534", path)
    mod = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(mod)
    return mod


def test_standalone_no_op_is_loud_not_silent(monkeypatch, capsys):
    mod = _load_standalone()
    monkeypatch.setattr(mod, "_try_package_import", lambda: None)
    monkeypatch.setattr(mod, "_try_in_tree_import", lambda: None)

    rc = mod.main()
    captured = capsys.readouterr()

    assert rc == 0
    assert "beacon_cli" in captured.err
    payload = json.loads(captured.out)
    assert payload["hookSpecificOutput"]["hookEventName"] == "Stop"
    assert "beacon_cli" in payload["hookSpecificOutput"]["additionalContext"]
