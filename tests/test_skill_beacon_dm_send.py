from __future__ import annotations

import json
import os
import sys
from pathlib import Path

import pytest

REPO = Path(__file__).resolve().parent.parent
sys.path.insert(0, str(REPO))

from beacon_cli.skills_helpers import dm_send


SKILL_PATH = REPO / "skills" / "beacon-dm-send.md"


def test_skill_file_exists():
    assert SKILL_PATH.exists(), (
        "skills/beacon-dm-send.md must exist — the Skill is invoked via "
        "the markdown filename, not via a Python entry-point."
    )


def test_skill_has_well_formed_frontmatter():
    body = SKILL_PATH.read_text(encoding="utf-8")
    assert body.startswith("---\n"), "frontmatter must start at line 1"
    end = body.find("\n---\n", 4)
    assert end > 0, "frontmatter must close with --- on its own line"
    fm = body[4:end]
    assert "name: beacon-dm-send" in fm
    assert "description:" in fm
    assert "/beacon-dm-send" in fm


def test_skill_documents_key_workflow_steps():
    body = SKILL_PATH.read_text(encoding="utf-8")
    assert "bus directory" in body
    assert "--healthy" in body, (
        "the Skill must mention the Option C healthy filter; falling "
        "back silently means the user can't tell when delivery is risky."
    )
    assert "beacon member list" in body
    assert "project_id" in body
    assert "cross-project" in body.lower() or "cross project" in body.lower()
    assert "JSON" in body or "json" in body
    assert "yes" in body.lower() and "cancel" in body.lower()
    assert "--verify" in body


def test_skill_documents_unified_one_confirm_path():
    body = SKILL_PATH.read_text(encoding="utf-8")
    assert "e-2181" in body, "consolidation must reference its driving task"
    assert "1 prompt" in body or "1 confirm" in body or "統合" in body, (
        "Skill must document that send-confirmation is one merged prompt"
    )
    assert "## Step 6: 送信確認" not in body, (
        "old standalone Step 6 must not be re-introduced — that brings back "
        "the redundant two-prompt UX from before ms-92 e-2181"
    )


def test_skill_documents_skip_dialog_when_launch_message_is_complete():
    body = SKILL_PATH.read_text(encoding="utf-8")
    assert "Step 5a" in body, "Step 5a (= 入力経路判定) must be present"
    assert "recipient" in body and "content" in body, (
        "Skill must explain that recipient + content are the gating fields"
    )
    assert "skip" in body.lower(), (
        "Skill must mention the skip path for fully-specified launch messages"
    )


def test_skill_documents_inline_warnings_in_single_prompt():
    body = SKILL_PATH.read_text(encoding="utf-8")
    assert "live check" in body, "live check warning must be inline in draft"
    assert "cross-project" in body, "cross-project warning must be inline"
    assert "budget" in body, "budget status must be inline"
    assert "template" in body or "テンプレート" in body, (
        "template selection must be inline"
    )
    assert "inline" in body, (
        "Skill must explicitly state warnings/status are rendered inline "
        "in the single draft prompt"
    )


def test_skill_documents_force_confirm_for_dangerous_paths():
    body = SKILL_PATH.read_text(encoding="utf-8")
    assert "Step 5d" in body, "Step 5d (= force-confirm for dangerous paths) must exist"
    assert "cross-project" in body
    assert "外部 user 初回" in body or "外部 user" in body
    assert "sensitivity high" in body or "sensitivity" in body
    assert "risk understood" in body, (
        "dangerous paths must require an explicit force-yes phrase to "
        "prevent silent dispatch under cross-project / first-time external / "
        "sensitivity-high conditions"
    )


def test_skill_preserves_receipt_verify_step():
    body = SKILL_PATH.read_text(encoding="utf-8")
    assert "sent" in body.lower()
    assert "delivered" in body.lower()
    assert "opened" in body.lower()
    assert "bus status" in body, (
        "receipt verification via `beacon bus status` must remain part of "
        "the post-send flow (Step 8) — e-2181 consolidates Step 5/6 only, "
        "not the receipt path"
    )


def _session(sid: str, *, email="", machine="", agent="", age=None,
              healthy=None, project_id=""):
    s = {
        "session_id": sid,
        "actor": {"email": email, "machine": machine, "agent": agent,
                  "project_id": project_id},
        "last_active": "2026-06-09T00:00:01.000000Z",
    }
    if age is not None or healthy is not None:
        s["poll_health"] = {}
        if age is not None:
            s["poll_health"]["age_seconds"] = age
        if healthy is not None:
            s["poll_health"]["healthy"] = healthy
    return s


def test_build_candidates_minimal_no_member_info():
    sessions = [_session("aa60cc21-foo", machine="DESKTOP", agent="DESKTOP")]
    rows = dm_send.build_candidates(sessions, members=[])
    assert len(rows) == 1
    assert rows[0]["index"] == 1
    assert rows[0]["session_id"] == "aa60cc21-foo"
    assert rows[0]["machine"] == "DESKTOP"
    assert rows[0]["email"] == ""
    assert rows[0]["member_role"] == ""


def test_build_candidates_cross_references_member_by_email():
    sessions = [_session("aa60cc21", email="dolphin.orca@gmail.com", machine="MAC")]
    members = [
        {"id": "dolphin", "email": "dolphin.orca@gmail.com", "role": "editor",
         "name": "Dolphin"},
    ]
    rows = dm_send.build_candidates(sessions, members=members)
    assert rows[0]["email"] == "dolphin.orca@gmail.com"
    assert rows[0]["member_role"] == "editor"


def test_build_candidates_member_match_by_machine_id_when_email_missing():
    sessions = [_session("aa60", machine="DESKTOP-CHG6PAT")]
    members = [{"id": "DESKTOP-CHG6PAT", "email": "", "role": "owner"}]
    rows = dm_send.build_candidates(sessions, members=members)
    assert rows[0]["member_id"] == "DESKTOP-CHG6PAT"
    assert rows[0]["member_role"] == "owner"


def test_build_candidates_option_c_poll_health():
    sessions = [_session("aa60", machine="MAC", age=3, healthy=True)]
    rows = dm_send.build_candidates(sessions)
    assert rows[0]["healthy"] is True
    assert rows[0]["age_seconds"] == 3
    assert rows[0]["age_str"] == "age 3s"


def test_build_candidates_pre_option_c_defaults_to_healthy():
    sessions = [_session("aa60", machine="MAC")]
    rows = dm_send.build_candidates(sessions)
    assert rows[0]["healthy"] is True
    assert rows[0]["age_seconds"] is None
    assert rows[0]["age_str"] == "age=?"


def test_build_candidates_stale_session():
    sessions = [_session("aa60", machine="MAC", age=900, healthy=False)]
    rows = dm_send.build_candidates(sessions)
    assert rows[0]["healthy"] is False
    assert rows[0]["age_str"] == "age 15m"


def test_render_candidate_line_includes_session_machine_health():
    sessions = [_session("aa60cc21-abc", machine="DESKTOP", age=3, healthy=True)]
    row = dm_send.build_candidates(sessions)[0]
    line = dm_send.render_candidate_line(row)
    assert "1." in line
    assert "machine=DESKTOP" in line
    assert "aa60cc21" in line
    assert "healthy" in line
    assert "age 3s" in line


def test_render_candidate_line_marks_stale_explicitly():
    sessions = [_session("aa60", machine="MAC", age=900, healthy=False)]
    row = dm_send.build_candidates(sessions)[0]
    line = dm_send.render_candidate_line(row)
    assert "stale" in line
    assert "healthy" not in line


def test_render_candidate_line_appends_email_when_known():
    sessions = [_session("aa60", machine="MAC", email="user@x.com")]
    members = [{"id": "user", "email": "user@x.com", "role": "editor"}]
    row = dm_send.build_candidates(sessions, members=members)[0]
    line = dm_send.render_candidate_line(row)
    assert "user@x.com" in line
    assert "editor" in line


def test_build_directory_cmd_includes_healthy_by_default():
    argv = dm_send.build_directory_cmd()
    assert argv[:3] == ["beacon", "bus", "directory"]
    assert "--live" in argv
    assert "--healthy" in argv
    assert "--json" in argv
    assert "--since-min" in argv


def test_build_directory_cmd_fallback_omits_healthy():
    argv = dm_send.build_directory_cmd(healthy=False)
    assert "--healthy" not in argv
    assert "--live" in argv


def test_build_directory_cmd_cross_project():
    argv = dm_send.build_directory_cmd(project_id="other-project-id-123")
    assert "--project" in argv
    assert "other-project-id-123" in argv


def test_build_send_cmd_minimal_dm():
    argv = dm_send.build_send_cmd(
        recipient_session_id="aa60cc21-target",
        text="hello",
    )
    assert "--channel" in argv and "dm" in argv
    to_idx = argv.index("--to")
    assert argv[to_idx + 1] == "aa60cc21-target"
    payload_idx = argv.index("--payload")
    payload = json.loads(argv[payload_idx + 1])
    assert payload == {"text": "hello"}
    assert "--in-reply-to" not in argv
    assert "--no-envelope" not in argv


def test_build_send_cmd_rejects_missing_recipient():
    with pytest.raises(ValueError, match="recipient_session_id"):
        dm_send.build_send_cmd(recipient_session_id="", text="hello")


def test_build_send_cmd_rejects_non_string_text():
    with pytest.raises(TypeError):
        dm_send.build_send_cmd(
            recipient_session_id="x", text={"bad": "shape"},
        )


def test_build_send_cmd_cross_project_adds_project_flag():
    argv = dm_send.build_send_cmd(
        recipient_session_id="aa60",
        text="hi",
        project_id="other-project-id",
    )
    proj_idx = argv.index("--project")
    assert argv[proj_idx + 1] == "other-project-id"


def test_build_send_cmd_payload_handles_unicode_and_quotes():
    text = 'こんにちは "world"\nline2'
    argv = dm_send.build_send_cmd(recipient_session_id="x", text=text)
    payload_idx = argv.index("--payload")
    payload = json.loads(argv[payload_idx + 1])
    assert payload["text"] == text


def test_build_send_cmd_with_action():
    argv = dm_send.build_send_cmd(
        recipient_session_id="x",
        text="hi",
        actions=["foo.update", "bar.read"],
    )
    action_positions = [i for i, a in enumerate(argv) if a == "--action"]
    assert len(action_positions) == 2
    assert argv[action_positions[0] + 1] == "foo.update"
    assert argv[action_positions[1] + 1] == "bar.read"


def test_build_send_cmd_with_in_reply_to_flag():
    argv = dm_send.build_send_cmd(
        recipient_session_id="x",
        text="hi",
        in_reply_to="parent-event-id",
    )
    irt_idx = argv.index("--in-reply-to")
    assert argv[irt_idx + 1] == "parent-event-id"


def test_build_send_cmd_no_envelope_optional():
    argv = dm_send.build_send_cmd(
        recipient_session_id="x", text="hi", no_envelope=True,
    )
    assert "--no-envelope" in argv


def test_build_send_cmd_json_output_default_true():
    argv = dm_send.build_send_cmd(recipient_session_id="x", text="hi")
    assert "--json" in argv


def test_cross_project_prompt_fires_when_ids_differ():
    assert dm_send.needs_cross_project_prompt(
        selected_session_project_id="other",
        cwd_project_id="mine",
    )


def test_cross_project_prompt_silent_when_ids_match():
    assert not dm_send.needs_cross_project_prompt(
        selected_session_project_id="mine",
        cwd_project_id="mine",
    )


def test_cross_project_prompt_silent_when_unknown():
    assert not dm_send.needs_cross_project_prompt(
        selected_session_project_id="",
        cwd_project_id="mine",
    )
    assert not dm_send.needs_cross_project_prompt(
        selected_session_project_id="other",
        cwd_project_id="",
    )


def test_fallback_directory_cmd_when_healthy_returns_empty():
    fb = dm_send.fallback_directory_cmd_if_no_healthy(
        sessions_with_healthy_filter=[],
        since_min=5,
    )
    assert fb is not None
    assert "--healthy" not in fb
    assert "--live" in fb


def test_no_fallback_when_healthy_has_results():
    fb = dm_send.fallback_directory_cmd_if_no_healthy(
        sessions_with_healthy_filter=[{"session_id": "x"}],
        since_min=5,
    )
    assert fb is None


def test_fallback_preserves_cross_project_id():
    fb = dm_send.fallback_directory_cmd_if_no_healthy(
        sessions_with_healthy_filter=[],
        since_min=5,
        project_id="other-proj",
    )
    assert fb is not None
    assert "--project" in fb
    assert "other-proj" in fb


def test_quote_argv_handles_spaces_and_quotes():
    argv = ["beacon", "bus", "send", "--payload", '{"text":"a b c"}']
    quoted = dm_send.quote_argv(argv)
    assert "beacon bus send --payload" in quoted
    import shlex
    re_split = shlex.split(quoted)
    assert re_split == argv


def test_check_local_mode_error_returns_none_when_cloud_mode():
    assert dm_send.check_local_mode_error(cwd_has_cloud_json=True) is None


def test_check_local_mode_error_returns_friendly_text_when_local():
    msg = dm_send.check_local_mode_error(cwd_has_cloud_json=False)
    assert msg is not None
    assert "cloud" in msg.lower() or "クラウド" in msg
    assert "beacon auth login" in msg
    assert "beacon cloud setup" in msg
    assert "rm" not in msg


def test_dm_discover_module_importable():
    from beacon_cli.skills_helpers import dm_discover
    assert hasattr(dm_discover, "discover_and_aggregate")
    assert hasattr(dm_discover, "discover_local_project_ids")
    assert hasattr(dm_discover, "list_bus_bridge_processes")


def test_dm_discover_aggregate_signature():
    from beacon_cli.skills_helpers import dm_discover
    import inspect

    sig = inspect.signature(dm_discover.discover_and_aggregate)
    params = sig.parameters
    assert "healthy" in params
    assert "since_min" in params
