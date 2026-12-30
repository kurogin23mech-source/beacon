from __future__ import annotations

import json
import os
import sys
from pathlib import Path
from typing import Optional

import pytest

ROOT = Path(__file__).resolve().parent.parent
if str(ROOT) not in sys.path:
    sys.path.insert(0, str(ROOT))

from beacon_cli.hooks import context_monitor as cm


@pytest.mark.parametrize(
    "model,expected",
    [
        ("claude-opus-4-7[1m]", cm.DEFAULT_CONTEXT_LIMIT_1M),
        ("claude-sonnet-4-6[1m]", cm.DEFAULT_CONTEXT_LIMIT_1M),
        ("claude-sonnet-4-5", cm.DEFAULT_CONTEXT_LIMIT_1M),
        ("claude-opus-4", cm.DEFAULT_CONTEXT_LIMIT_1M),
        ("claude-opus-4-8", cm.DEFAULT_CONTEXT_LIMIT_1M),
        ("claude-sonnet-5", cm.DEFAULT_CONTEXT_LIMIT_1M),
        ("claude-fable-5", cm.DEFAULT_CONTEXT_LIMIT_1M),
        ("", cm.DEFAULT_CONTEXT_LIMIT_1M),
        ("foo-1m-bar", cm.DEFAULT_CONTEXT_LIMIT_1M),
        ("claude-3-5-sonnet-20241022", cm.DEFAULT_CONTEXT_LIMIT_200K),
        ("claude-3-opus-20240229", cm.DEFAULT_CONTEXT_LIMIT_200K),
        ("claude-3-7-sonnet-20250219", cm.DEFAULT_CONTEXT_LIMIT_200K),
        ("claude-2.1", cm.DEFAULT_CONTEXT_LIMIT_200K),
    ],
)
def test_resolve_context_limit_model_inference(monkeypatch, model, expected):
    monkeypatch.delenv("BEACON_CONTEXT_LIMIT", raising=False)
    assert cm._resolve_context_limit(model) == expected


def test_reported_bug_scenario_opus_4_8_not_over_100(monkeypatch):
    monkeypatch.delenv("BEACON_CONTEXT_LIMIT", raising=False)
    limit = cm._resolve_context_limit("claude-opus-4-8")
    assert limit == cm.DEFAULT_CONTEXT_LIMIT_1M
    tokens = 588_965
    percent = tokens * 100 // limit
    assert percent == 58
    assert percent < 100


def test_resolve_context_limit_env_var_overrides_model(monkeypatch):
    monkeypatch.setenv("BEACON_CONTEXT_LIMIT", "500000")
    assert cm._resolve_context_limit("claude-opus-4-7[1m]") == 500_000


def test_resolve_context_limit_env_var_malformed_falls_through(monkeypatch):
    monkeypatch.setenv("BEACON_CONTEXT_LIMIT", "not-a-number")
    assert cm._resolve_context_limit("claude-opus-4-7[1m]") == cm.DEFAULT_CONTEXT_LIMIT_1M
    assert cm._resolve_context_limit("") == cm.DEFAULT_CONTEXT_LIMIT_1M


def test_current_context_sums_three_buckets():
    usage = {
        "input_tokens": 1000,
        "cache_read_input_tokens": 2000,
        "cache_creation_input_tokens": 3000,
        "output_tokens": 9999,
    }
    assert cm._current_context_tokens(usage) == 6000


def test_current_context_handles_missing_fields():
    assert cm._current_context_tokens({}) == 0
    assert cm._current_context_tokens({"input_tokens": None}) == 0
    assert cm._current_context_tokens({"input_tokens": "12"}) == 12


def test_classify_thresholds_first_threshold_fires_at_20():
    triggered, crossed = cm._classify_thresholds(20, [])
    assert triggered == 20
    assert crossed == [20]


def test_classify_thresholds_jump_to_67_marks_all_below_and_triggers_highest():
    triggered, crossed = cm._classify_thresholds(67, [])
    assert triggered == 60
    assert crossed == [20, 40, 60]


def test_classify_thresholds_already_notified_returns_none():
    triggered, crossed = cm._classify_thresholds(25, [20])
    assert triggered is None
    assert crossed == [20]


def test_classify_thresholds_below_first_threshold_is_silent():
    triggered, crossed = cm._classify_thresholds(15, [])
    assert triggered is None
    assert crossed == []


def test_classify_thresholds_100_percent_included():
    assert 100 in cm.THRESHOLDS
    triggered, crossed = cm._classify_thresholds(100, [20, 40, 60, 80])
    assert triggered == 100
    assert 100 in crossed


def test_load_state_returns_empty_when_file_missing(tmp_path):
    state_path = tmp_path / ".claude" / "context-usage-state.json"
    prev, notified = cm._load_state(state_path, "session-A")
    assert prev == ""
    assert notified == []


def test_load_state_resets_when_session_changed(tmp_path):
    state_path = tmp_path / ".claude" / "context-usage-state.json"
    state_path.parent.mkdir()
    state_path.write_text(json.dumps({"session_id": "old", "notified_thresholds": [20, 40]}))
    prev, notified = cm._load_state(state_path, "new")
    assert prev == "old"
    assert notified == []


def test_load_state_preserves_when_same_session(tmp_path):
    state_path = tmp_path / ".claude" / "context-usage-state.json"
    state_path.parent.mkdir()
    state_path.write_text(json.dumps({"session_id": "S", "notified_thresholds": [20, 40]}))
    prev, notified = cm._load_state(state_path, "S")
    assert prev == "S"
    assert notified == [20, 40]


def test_save_state_creates_parent_dir(tmp_path):
    state_path = tmp_path / "fresh" / "context-usage-state.json"
    cm._save_state(state_path, "S", [20, 40, 60])
    assert state_path.exists()
    data = json.loads(state_path.read_text())
    assert data["session_id"] == "S"
    assert data["notified_thresholds"] == [20, 40, 60]


def _write_jsonl(path: Path, entries: list[dict]) -> None:
    path.write_text("\n".join(json.dumps(e) for e in entries) + "\n", encoding="utf-8")


def test_latest_assistant_usage_picks_last_assistant_with_usage(tmp_path):
    transcript = tmp_path / "transcript.jsonl"
    _write_jsonl(
        transcript,
        [
            {"message": {"role": "user", "content": "hi"}},
            {
                "message": {
                    "role": "assistant",
                    "model": "claude-sonnet-4-5",
                    "usage": {"input_tokens": 100},
                }
            },
            {
                "message": {
                    "role": "assistant",
                    "model": "claude-opus-4-7[1m]",
                    "usage": {"input_tokens": 500_000},
                }
            },
        ],
    )
    usage, model = cm._latest_assistant_usage(str(transcript))
    assert usage == {"input_tokens": 500_000}
    assert model == "claude-opus-4-7[1m]"


def test_latest_assistant_usage_missing_file_returns_none(tmp_path):
    usage, model = cm._latest_assistant_usage(str(tmp_path / "nope.jsonl"))
    assert usage is None
    assert model == ""


def test_latest_assistant_usage_handles_garbage_lines(tmp_path):
    transcript = tmp_path / "transcript.jsonl"
    transcript.write_text(
        "this is not json\n"
        + json.dumps(
            {
                "message": {
                    "role": "assistant",
                    "model": "x",
                    "usage": {"input_tokens": 1},
                }
            }
        )
        + "\n",
        encoding="utf-8",
    )
    usage, model = cm._latest_assistant_usage(str(transcript))
    assert usage == {"input_tokens": 1}
    assert model == "x"


def test_build_note_body_has_three_auto_sections():
    body = cm._build_note_body(
        percent=20,
        note_date="2026-06-08 09:00",
        location_text="- Active MS: ms-44 \"x\" (50% / 1/2タスク完了)",
        recent_commits_text="- abc1234: test commit",
        pending_tasks_text="- [high   ] e-1: pending",
    )
    assert "## コンテキストサマリー（自動記録 20% / 2026-06-08 09:00）" in body
    assert "### 現在地" in body
    assert "### 直近のコミット" in body
    assert "### Active MS の未消化タスク" in body
    assert "（任意" not in body, "must not invite empty fills"
    assert "（Claudeが記述してください）" not in body


def test_build_note_body_uses_fallback_when_location_empty():
    body = cm._build_note_body(
        percent=40,
        note_date="2026-06-08 09:00",
        location_text="",
        recent_commits_text="（直近6時間にコミットなし）",
        pending_tasks_text="（active MS なし）",
    )
    assert "（取得失敗）" in body


def test_build_template_instruction_mentions_beacon_note():
    text = cm._build_template_instruction(
        percent=20,
        current_context=200_000,
        context_limit=1_000_000,
        triggered_threshold=20,
        note_date="2026-06-08 09:00",
    )
    assert "beacon note" in text
    assert "### 決定事項" in text
    assert "### 議論の要点" in text
    assert "### 次のアクション" in text


def test_build_template_instruction_formats_token_count_with_commas():
    text = cm._build_template_instruction(
        percent=20,
        current_context=200_000,
        context_limit=1_000_000,
        triggered_threshold=20,
        note_date="2026-06-08 09:00",
    )
    assert "1,000,000 tokens" in text


@pytest.fixture
def beacon_project(tmp_path, monkeypatch):
    beacon_dir = tmp_path / ".beacon"
    beacon_dir.mkdir()
    (beacon_dir / "project.json").write_text(
        json.dumps({"name": "dry-run-test", "milestones": []})
    )
    (tmp_path / ".claude").mkdir()
    monkeypatch.chdir(tmp_path)
    return tmp_path


def _run_main_with_payload(
    payload: dict, monkeypatch, stdout_buf=None, stderr_buf=None
) -> tuple[int, str, str]:
    import io

    monkeypatch.setattr(sys, "stdin", io.StringIO(json.dumps(payload)))
    out = stdout_buf or io.StringIO()
    err = stderr_buf or io.StringIO()
    monkeypatch.setattr(sys, "stdout", out)
    monkeypatch.setattr(sys, "stderr", err)
    rc = cm.main()
    return rc, out.getvalue(), err.getvalue()


def test_main_dry_run_emits_hook_output_but_no_side_effects(
    beacon_project, tmp_path, monkeypatch
):
    monkeypatch.setenv("BEACON_CONTEXT_MONITOR_DRY_RUN", "1")
    monkeypatch.delenv("BEACON_CONTEXT_LIMIT", raising=False)

    transcript = tmp_path / "transcript.jsonl"
    _write_jsonl(
        transcript,
        [
            {
                "message": {
                    "role": "assistant",
                    "model": "claude-sonnet-4-5",
                    "usage": {
                        "input_tokens": 200_000,
                        "cache_read_input_tokens": 0,
                        "cache_creation_input_tokens": 0,
                    },
                }
            }
        ],
    )

    rc, stdout, stderr = _run_main_with_payload(
        {"session_id": "S-dry", "transcript_path": str(transcript)},
        monkeypatch,
    )
    assert rc == 0

    state_path = beacon_project / ".claude" / "context-usage-state.json"
    assert not state_path.exists(), (
        "dry-run must not write the state file; saw side effect"
    )

    payload = json.loads(stdout.strip())
    assert payload["hookSpecificOutput"]["hookEventName"] == "Stop"
    assert "閾値 20%" in payload["hookSpecificOutput"]["additionalContext"]


def test_main_skips_when_no_beacon_project(tmp_path, monkeypatch):
    monkeypatch.chdir(tmp_path)
    monkeypatch.setenv("BEACON_CONTEXT_MONITOR_DRY_RUN", "1")
    rc, stdout, stderr = _run_main_with_payload(
        {"session_id": "S", "transcript_path": "/dev/null"},
        monkeypatch,
    )
    assert rc == 0
    assert stdout == ""


def test_main_skips_when_payload_missing_fields(beacon_project, monkeypatch):
    monkeypatch.setenv("BEACON_CONTEXT_MONITOR_DRY_RUN", "1")
    rc, stdout, stderr = _run_main_with_payload({}, monkeypatch)
    assert rc == 0
    assert stdout == ""


def test_main_skips_when_percent_over_100(beacon_project, tmp_path, monkeypatch):
    monkeypatch.setenv("BEACON_CONTEXT_MONITOR_DRY_RUN", "1")
    monkeypatch.delenv("BEACON_CONTEXT_LIMIT", raising=False)

    transcript = tmp_path / "transcript.jsonl"
    _write_jsonl(
        transcript,
        [
            {
                "message": {
                    "role": "assistant",
                    "model": "claude-3-5-sonnet-20241022",
                    "usage": {"input_tokens": 300_000},
                }
            }
        ],
    )
    rc, stdout, stderr = _run_main_with_payload(
        {"session_id": "S", "transcript_path": str(transcript)},
        monkeypatch,
    )
    assert rc == 0
    assert stdout == ""


def test_main_emits_no_output_when_already_notified(
    beacon_project, tmp_path, monkeypatch
):
    monkeypatch.setenv("BEACON_CONTEXT_MONITOR_DRY_RUN", "1")
    monkeypatch.delenv("BEACON_CONTEXT_LIMIT", raising=False)

    state_path = beacon_project / cm._state_path_for("S-rep")
    state_path.parent.mkdir(parents=True, exist_ok=True)
    state_path.write_text(
        json.dumps({"session_id": "S-rep", "notified_thresholds": [20]})
    )

    transcript = tmp_path / "transcript.jsonl"
    _write_jsonl(
        transcript,
        [
            {
                "message": {
                    "role": "assistant",
                    "model": "claude-sonnet-4-5",
                    "usage": {"input_tokens": 200_000},
                }
            }
        ],
    )
    rc, stdout, stderr = _run_main_with_payload(
        {"session_id": "S-rep", "transcript_path": str(transcript)},
        monkeypatch,
    )
    assert rc == 0
    assert stdout == ""
