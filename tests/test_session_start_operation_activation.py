from __future__ import annotations

import json
import os
import subprocess
import sys
import tempfile

import pytest

sys.path.insert(
    0, os.path.join(os.path.dirname(__file__), "..", "lib")
)

import operation_activation as oa


REPO_ROOT = os.path.abspath(os.path.join(os.path.dirname(__file__), ".."))
BEACON_BIN = os.path.join(REPO_ROOT, "bin", "beacon")


def test_verdict_vocabulary_is_closed():
    assert set(oa.VALID_VERDICTS) == {
        "activate-now",
        "needs-ai-judgement",
        "prep-first",
        "unparseable",
    }
    assert oa.VERDICT_ACTIVATE_NOW == "activate-now"
    assert oa.VERDICT_NEEDS_AI_JUDGEMENT == "needs-ai-judgement"
    assert oa.VERDICT_PREP_FIRST == "prep-first"
    assert oa.VERDICT_UNPARSEABLE == "unparseable"


def test_header_and_hint_literals_are_stable():
    assert oa.PENDING_OP_HEADER == "Pending Operation 活性化議論:"
    assert "beacon operation show" in oa.PENDING_OP_DETAIL_HINT
    assert "beacon operation set-status" in oa.PENDING_OP_DETAIL_HINT
    assert "/beacon-operation-setup" in oa.PENDING_OP_DETAIL_HINT


def test_classify_unparseable_when_no_activation_hint():
    op = {
        "id": "op-1",
        "title": "Service health monitoring",
        "status": "todo",
        "entries": [],
    }
    r = oa.classify_pending_operation(op)
    assert r["verdict"] == oa.VERDICT_UNPARSEABLE
    assert r["activation_hint"] == ""
    assert "activation_hint 未設定" in r["reason"]
    assert "/beacon-operation-setup" in r["reason"]


def test_classify_unparseable_when_hint_is_whitespace_only():
    op = {
        "id": "op-1",
        "title": "",
        "status": "todo",
        "activation_hint": "   \n  ",
        "entries": [],
    }
    r = oa.classify_pending_operation(op)
    assert r["verdict"] == oa.VERDICT_UNPARSEABLE


def test_classify_prep_first_when_operation_tasks_remain():
    op = {
        "id": "op-2",
        "title": "Cost watch",
        "status": "in_progress",
        "activation_hint": "Cloud Run 本番稼働後に有効化",
        "entries": [
            {"type": "operation_task", "id": "e-100", "status": "done"},
            {"type": "operation_task", "id": "e-101", "status": "todo"},
            {"type": "operation_task", "id": "e-102", "status": "todo"},
        ],
    }
    r = oa.classify_pending_operation(op)
    assert r["verdict"] == oa.VERDICT_PREP_FIRST
    assert r["open_tasks"] == 2
    assert r["total_tasks"] == 3
    assert "2/3" in r["reason"]


def test_classify_prep_gate_beats_hint_even_when_hint_present():
    op = {
        "id": "op-2",
        "title": "Cost watch",
        "status": "todo",
        "activation_hint": "Always activate",
        "entries": [
            {"type": "operation_task", "id": "e-100", "status": "todo"},
        ],
    }
    r = oa.classify_pending_operation(op)
    assert r["verdict"] == oa.VERDICT_PREP_FIRST


def test_classify_needs_ai_judgement_when_hint_present_and_tasks_done():
    op = {
        "id": "op-3",
        "title": "Service health monitoring",
        "status": "todo",
        "activation_hint": "Cloud Run 本番稼働後に有効化",
        "entries": [
            {"type": "operation_task", "id": "e-200", "status": "done"},
            {"type": "operation_task", "id": "e-201", "status": "done"},
        ],
    }
    r = oa.classify_pending_operation(op)
    assert r["verdict"] == oa.VERDICT_NEEDS_AI_JUDGEMENT
    assert r["open_tasks"] == 0
    assert r["total_tasks"] == 2
    assert r["activation_hint"] == "Cloud Run 本番稼働後に有効化"


def test_classify_needs_ai_judgement_when_no_tasks_at_all():
    op = {
        "id": "op-4",
        "title": "Weekly retro",
        "status": "todo",
        "activation_hint": "毎週金曜",
        "entries": [],
    }
    r = oa.classify_pending_operation(op)
    assert r["verdict"] == oa.VERDICT_NEEDS_AI_JUDGEMENT
    assert r["open_tasks"] == 0
    assert r["total_tasks"] == 0


def test_classify_returns_safe_defaults_on_empty_input():
    r = oa.classify_pending_operation({})
    assert r["verdict"] == oa.VERDICT_UNPARSEABLE
    assert r["op_id"] == "(unknown-op)"
    assert r["title"] == ""


def test_format_returns_empty_string_when_no_pending():
    assert oa.format_pending_activation_section([]) == ""
    assert oa.format_pending_activation_section(None) == ""
    assert oa.format_pending_activation_section([
        {"id": "op-1", "status": "open"},
        {"id": "op-2", "status": "closed"},
    ]) == ""


def test_filter_pending_only_drops_open_and_closed():
    ops = [
        {"id": "op-1", "status": "open"},
        {"id": "op-2", "status": "todo"},
        {"id": "op-3", "status": "closed"},
        {"id": "op-4", "status": "in_progress"},
        {"id": "op-5", "status": ""},
    ]
    result = oa.filter_pending_only(ops)
    assert [op["id"] for op in result] == ["op-2", "op-4"]


def test_format_renders_one_bullet_per_pending_op():
    ops = [
        {
            "id": "op-2",
            "title": "Cost watch",
            "status": "todo",
            "activation_hint": "",
            "entries": [],
        },
        {
            "id": "op-3",
            "title": "Service health",
            "status": "in_progress",
            "activation_hint": "Cloud Run 稼働後",
            "entries": [
                {"type": "operation_task", "status": "done"},
                {"type": "operation_task", "status": "done"},
            ],
        },
    ]
    out = oa.format_pending_activation_section(ops)
    assert out.startswith("Pending Operation 活性化議論: 2 件")
    assert out.count("\n  - [op-") == 2
    assert "verdict=unparseable" in out
    assert "verdict=needs-ai-judgement" in out
    assert "beacon operation show" in out


def test_format_omits_trailing_hint_when_disabled():
    ops = [
        {"id": "op-2", "title": "Cost watch", "status": "todo",
         "activation_hint": "", "entries": []},
    ]
    out = oa.format_pending_activation_section(ops, detail_hint=False)
    assert "Pending Operation 活性化議論: 1 件" in out
    assert "beacon operation show" not in out


def test_format_bullet_includes_op_id_title_and_status():
    ops = [
        {
            "id": "op-7",
            "title": "Daily cost watch",
            "status": "in_progress",
            "activation_hint": "本番稼働後",
            "entries": [],
        },
    ]
    out = oa.format_pending_activation_section(ops, detail_hint=False)
    assert "[op-7]" in out
    assert "\"Daily cost watch\"" in out
    assert "[in_progress]" in out


def test_format_filters_out_open_and_closed_in_mixed_input():
    ops = [
        {"id": "op-1", "title": "Live monitor", "status": "open",
         "activation_hint": "", "entries": []},
        {"id": "op-2", "title": "Cost watch", "status": "todo",
         "activation_hint": "", "entries": []},
        {"id": "op-3", "title": "Archived", "status": "closed",
         "activation_hint": "", "entries": []},
        {"id": "op-4", "title": "Health check", "status": "in_progress",
         "activation_hint": "Cloud Run 稼働後",
         "entries": [{"type": "operation_task", "status": "done"}]},
    ]
    out = oa.format_pending_activation_section(ops)
    assert "2 件" in out
    assert "[op-2]" in out
    assert "[op-4]" in out
    assert "[op-1]" not in out
    assert "[op-3]" not in out


def _run_beacon(args, *, cwd, env_extra=None):
    env = os.environ.copy()
    env.pop("BEACON_CLOUD", None)
    env["BEACON_OPERATIONS_BACKEND"] = "local"
    if env_extra:
        env.update(env_extra)
    return subprocess.run(
        [BEACON_BIN] + args,
        cwd=cwd, env=env, capture_output=True, text=True,
    )


@pytest.fixture
def beacon_tmp_project(tmp_path):
    proj = tmp_path / "proj"
    (proj / ".beacon").mkdir(parents=True)
    (proj / ".beacon" / "project.json").write_text(
        json.dumps({
            "name": "test-proj",
            "summary": "",
            "milestones": [],
            "operations": [],
        }),
        encoding="utf-8",
    )
    return proj


def test_cli_status_json_has_pending_operations_field_when_zero(beacon_tmp_project):
    r = _run_beacon(["status", "--json"], cwd=str(beacon_tmp_project))
    assert r.returncode == 0, r.stderr
    payload = json.loads(r.stdout)
    assert "pending_operations" in payload, (
        "ms-61 / e-1843: beacon status --json must always emit "
        "pending_operations[] so /beacon-session-start Step 3.7 has "
        "a structural place to read from"
    )
    assert payload["pending_operations"] == []
    assert "operations" in payload
    assert payload["operations"] == []


def test_cli_status_json_surfaces_pending_operation_when_created(beacon_tmp_project):
    r = _run_beacon(
        ["operation", "open", "Cost watch",
         "--status", "todo",
         "--activation-hint", "Cloud Run 本番稼働後"],
        cwd=str(beacon_tmp_project),
    )
    assert r.returncode == 0, r.stderr

    r = _run_beacon(["status", "--json"], cwd=str(beacon_tmp_project))
    assert r.returncode == 0, r.stderr
    payload = json.loads(r.stdout)

    assert len(payload["pending_operations"]) == 1
    op = payload["pending_operations"][0]
    assert op["status"] == "todo"
    assert op["title"] == "Cost watch"
    assert op["activation_hint"] == "Cloud Run 本番稼働後"
    assert op["operation_tasks_total"] == 0
    assert op["operation_tasks_done"] == 0
    assert "entries" in op
    assert payload["operations"] == []


def test_cli_status_json_separates_pending_and_open_in_mixed_state(beacon_tmp_project):
    r = _run_beacon(
        ["operation", "open", "Live monitor"],
        cwd=str(beacon_tmp_project),
    )
    assert r.returncode == 0, r.stderr
    r = _run_beacon(
        ["operation", "open", "Cost watch",
         "--status", "todo",
         "--activation-hint", "本番稼働後"],
        cwd=str(beacon_tmp_project),
    )
    assert r.returncode == 0, r.stderr

    r = _run_beacon(["status", "--json"], cwd=str(beacon_tmp_project))
    assert r.returncode == 0, r.stderr
    payload = json.loads(r.stdout)

    op_ids_open = [o["id"] for o in payload["operations"]]
    op_ids_pending = [o["id"] for o in payload["pending_operations"]]
    assert len(op_ids_open) == 1
    assert len(op_ids_pending) == 1
    assert set(op_ids_open).isdisjoint(set(op_ids_pending))
    assert payload["pending_operations"][0]["activation_hint"] == "本番稼働後"


def test_cli_status_pending_operations_round_trip_through_helper(beacon_tmp_project):
    _run_beacon(
        ["operation", "open", "Cost watch",
         "--status", "todo",
         "--activation-hint", "本番稼働後"],
        cwd=str(beacon_tmp_project),
    )
    r = _run_beacon(["status", "--json"], cwd=str(beacon_tmp_project))
    payload = json.loads(r.stdout)

    section = oa.format_pending_activation_section(payload["pending_operations"])
    assert section != ""
    assert "Pending Operation 活性化議論: 1 件" in section
    assert "Cost watch" in section
    assert "verdict=needs-ai-judgement" in section
