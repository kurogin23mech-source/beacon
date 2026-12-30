from __future__ import annotations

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


def _run_monitor(transcript: Path, project_dir: Path, env_extra: dict | None = None) -> str:
    env = os.environ.copy()
    env.pop("BEACON_CONTEXT_LIMIT", None)
    if env_extra:
        env.update(env_extra)
    payload = json.dumps({
        "session_id": "test-session",
        "transcript_path": str(transcript),
    })
    result = subprocess.run(
        ["bash", str(SCRIPT)],
        input=payload,
        capture_output=True,
        text=True,
        cwd=str(project_dir),
        env=env,
        timeout=20,
    )
    return result.stderr + "\n" + result.stdout


@pytest.fixture
def project_dir(tmp_path):
    beacon = tmp_path / ".beacon"
    beacon.mkdir()
    (beacon / "project.json").write_text(json.dumps({"name": "t", "milestones": []}))
    (tmp_path / ".claude").mkdir()
    return tmp_path


def test_200k_model_uses_200000_denominator(project_dir, tmp_path):
    transcript = tmp_path / "transcript.jsonl"
    _write_transcript(transcript, model="claude-3-5-sonnet-20241022", input_tokens=100000)

    out = _run_monitor(transcript, project_dir)
    assert "context_limit=200000" in out
    assert "percent=50%" in out


def test_1m_model_uses_1000000_denominator(project_dir, tmp_path):
    transcript = tmp_path / "transcript.jsonl"
    _write_transcript(transcript, model="claude-opus-4-7[1m]", input_tokens=200000)

    out = _run_monitor(transcript, project_dir)
    assert "context_limit=1000000" in out
    assert "percent=20%" in out


def test_env_var_override_takes_precedence(project_dir, tmp_path):
    transcript = tmp_path / "transcript.jsonl"
    _write_transcript(transcript, model="claude-opus-4-7[1m]", input_tokens=100000)

    out = _run_monitor(transcript, project_dir, env_extra={"BEACON_CONTEXT_LIMIT": "500000"})
    assert "context_limit=500000" in out
    assert "percent=20%" in out


def test_fallback_to_1m_when_model_unknown(project_dir, tmp_path):
    transcript = tmp_path / "transcript.jsonl"
    _write_transcript(transcript, model="", input_tokens=80000)

    out = _run_monitor(transcript, project_dir)
    assert "context_limit=1000000" in out
    assert "percent=8%" in out


def test_no_skip_at_300k_with_1m_model(project_dir, tmp_path):
    transcript = tmp_path / "transcript.jsonl"
    _write_transcript(transcript, model="claude-opus-4-7[1m]", input_tokens=300000)

    out = _run_monitor(transcript, project_dir)
    assert "percent=30%" in out
    assert "post-compaction" not in out


def _run_monitor_split(transcript: Path, project_dir: Path,
                       env_extra: dict | None = None) -> subprocess.CompletedProcess:
    env = os.environ.copy()
    env.pop("BEACON_CONTEXT_LIMIT", None)
    if env_extra:
        env.update(env_extra)
    payload = json.dumps({
        "session_id": "test-session",
        "transcript_path": str(transcript),
    })
    return subprocess.run(
        ["bash", str(SCRIPT)],
        input=payload,
        capture_output=True,
        text=True,
        cwd=str(project_dir),
        env=env,
        timeout=20,
    )


def test_threshold_notification_uses_hook_specific_output(project_dir, tmp_path):
    transcript = tmp_path / "transcript.jsonl"
    _write_transcript(transcript, model="claude-opus-4-7[1m]", input_tokens=200000)

    result = _run_monitor_split(transcript, project_dir)
    assert result.returncode == 0
    json_line = next(
        (ln for ln in reversed(result.stdout.splitlines()) if ln.startswith("{")),
        "",
    )
    assert json_line, f"no JSON payload found on stdout:\n{result.stdout}"

    payload = json.loads(json_line)
    assert "systemMessage" not in payload, (
        "systemMessage is terminal-only; Claude won't see it. "
        "Use hookSpecificOutput.additionalContext instead."
    )
    assert "hookSpecificOutput" in payload
    hso = payload["hookSpecificOutput"]
    assert hso.get("hookEventName") == "Stop"
    add_ctx = hso.get("additionalContext", "")
    assert "beacon note" in add_ctx, (
        "additionalContext should still surface beacon note as an optional path"
    )
