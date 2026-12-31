from __future__ import annotations

import sys
from pathlib import Path

REPO = Path(__file__).resolve().parents[1]
LIB = REPO / "lib"
if str(LIB) not in sys.path:
    sys.path.insert(0, str(LIB))

import tool_effect as te


def test_builtin_read_only_tools_pass():
    for name in ("Read", "Grep", "Glob", "LS", "NotebookRead", "WebSearch"):
        assert te.classify_tool(name) == te.READ_ONLY, name
        assert te.is_side_effect(name) is False, name


def test_builtin_side_effect_tools_gate():
    for name in ("Write", "Edit", "MultiEdit", "NotebookEdit", "Bash",
                 "Task", "Agent"):
        assert te.classify_tool(name) == te.SIDE_EFFECT, name
        assert te.is_side_effect(name) is True, name


def test_webfetch_is_side_effect_as_outward_channel():
    assert te.is_side_effect("WebFetch") is True


def test_mcp_write_tools_gate():
    for name in (
        "mcp__gmail__send_email",
        "mcp__gmail__draft_email",
        "mcp__slack-ga__conversations_add_message",
        "mcp__salesforce__salesforce_dml_records",
        "mcp__google-drive__createFolder",
        "mcp__google-drive__updateGoogleDoc",
        "mcp__outlook__delete-event",
        "mcp__chatwork__post_room_message",
        "mcp__beacon-bus__reply",
    ):
        assert te.is_side_effect(name) is True, name


def test_mcp_read_tools_pass():
    for name in (
        "mcp__gmail__read_email",
        "mcp__gmail__search_emails",
        "mcp__slack-ga__channels_list",
        "mcp__salesforce__salesforce_query_records",
        "mcp__google-drive__search",
        "mcp__google-calendar__list-events",
        "mcp__google-calendar__get-event",
        "mcp__snowflake__describe_object",
    ):
        assert te.classify_tool(name) == te.READ_ONLY, name


def test_mixed_verb_name_classifies_as_write():
    assert te.is_side_effect("mcp__gmail__get_or_create_label") is True


def test_unknown_mcp_verb_defaults_to_gate():
    assert te.is_side_effect("mcp__weird__frobnicate_thing") is True


def test_degenerate_mcp_name_defaults_to_gate():
    assert te.is_side_effect("mcp__serveronly") is True


def test_skill_send_publish_deploy_gate():
    for skill in ("beacon-dm-send", "beacon-dm-reply", "discord-post",
                  "beacon-deploy", "beacon-push", "beacon-sales-email"):
        assert te.is_side_effect("Skill", {"skill": skill}) is True, skill


def test_skill_name_from_command_string():
    assert te.is_side_effect("Skill", {"command": "/beacon-dm-send foo"}) is True


def test_skill_without_resolvable_name_defaults_to_gate():
    assert te.is_side_effect("Skill", {}) is True
    assert te.is_side_effect("Skill", None) is True


def test_camel_case_verbs():
    assert te.classify_tool("listEvents") == te.READ_ONLY
    assert te.classify_tool("createEvent") == te.SIDE_EFFECT


def test_unknown_tool_defaults_to_gate():
    assert te.is_side_effect("SomeFutureTool") is True
    assert te.is_side_effect("frobnicate") is True


def test_empty_or_non_string_name_is_side_effect():
    assert te.is_side_effect("") is True
    assert te.is_side_effect("   ") is True
    assert te.is_side_effect(None) is True
    assert te.is_side_effect(123) is True
