from __future__ import annotations

import io
import json
import os
import sys
from contextlib import redirect_stdout, redirect_stderr

import pytest

sys.path.insert(0, os.path.join(os.path.dirname(__file__), "..", "lib"))

import commands
import cmd_pr
import core
import _pr_obligations_stub


def _make_project(*, with_resolves: bool = True,
                  with_id_mention: bool = True,
                  task_status: str = "todo",
                  task_desc: str = "implement email validator helper",
                  ac: str = "email validator helper rejects malformed addresses",
                  pr_title: str = "feat(ms-1): e-300 add email validator helper",
                  commit_msg: str = "feat(ms-1): e-300 add email validator helper"):
    commit_meta = {"hash": "abc1234"}
    if with_resolves:
        commit_meta["resolves"] = "e-300"

    return {
        "name": "t",
        "summary": "",
        "milestones": [{
            "id": "ms-1",
            "title": "milestone 1",
            "status": "in_progress",
            "entries": [
                {
                    "id": "e-300",
                    "type": "task",
                    "description": task_desc,
                    "acceptance_criteria": ac,
                    "status": task_status,
                },
                {
                    "id": "e-310",
                    "type": "commit",
                    "description": commit_msg if with_id_mention
                                   else commit_msg.replace("e-300 ", ""),
                    "status": "done",
                    "meta": commit_meta,
                },
                {
                    "id": "e-400",
                    "type": "pr",
                    "description": pr_title if with_id_mention
                                   else pr_title.replace("e-300 ", ""),
                    "status": "in_review",
                    "meta": {
                        "url": "https://github.com/x/y/pull/42",
                        "pr_number": 42,
                        "pr_status": "in_review",
                        "review_status": "pending",
                        "intent": "ship the validator",
                    },
                    "entries": [{
                        "id": "e-401",
                        "type": "commit",
                        "description": commit_msg if with_id_mention
                                       else commit_msg.replace("e-300 ", ""),
                        "status": "done",
                        "meta": {"hash": "abc1234"},
                    }],
                },
            ],
        }],
    }


def _run_pr_approve(data, *, entry_id="e-400", rationale="LGTM",
                     no_auto_done=False, json_mode=False):
    captured = {"saved": None}
    orig_load = cmd_pr.load_project
    orig_save = cmd_pr.save_project
    cmd_pr.load_project = lambda: data
    cmd_pr.save_project = lambda d: captured.__setitem__("saved", d)

    orig_ob = cmd_pr.pr_review_obligations
    _stub_ob = _pr_obligations_stub.obligations()
    cmd_pr.pr_review_obligations = (
        lambda pr_number, pr_repo="", **kw: _stub_ob)

    env_backup = {
        k: os.environ.get(k)
        for k in ("BEACON_ENTRY_ID", "BEACON_RATIONALE",
                  "BEACON_JSON", "BEACON_NO_AUTO_DONE")
    }
    os.environ["BEACON_ENTRY_ID"] = entry_id
    os.environ["BEACON_RATIONALE"] = rationale
    os.environ["BEACON_JSON"] = "1" if json_mode else ""
    os.environ["BEACON_NO_AUTO_DONE"] = "1" if no_auto_done else ""

    out = io.StringIO()
    err = io.StringIO()
    rc = 0
    try:
        with redirect_stdout(out), redirect_stderr(err):
            try:
                commands.cmd_pr_approve()
            except SystemExit as e:
                rc = e.code if isinstance(e.code, int) else 1
    finally:
        cmd_pr.load_project = orig_load
        cmd_pr.save_project = orig_save
        cmd_pr.pr_review_obligations = orig_ob
        for k, v in env_backup.items():
            if v is None:
                os.environ.pop(k, None)
            else:
                os.environ[k] = v

    return {
        "stdout": out.getvalue(),
        "stderr": err.getvalue(),
        "rc": rc,
        "data": data,
    }


def _task(data, tid):
    for ms in data["milestones"]:
        for ent in ms.get("entries", []):
            if ent.get("id") == tid:
                return ent
    return None


def test_collect_bound_ids_hash_join():
    data = _make_project(with_resolves=True, with_id_mention=False)
    pr_entry = data["milestones"][0]["entries"][2]
    ids = cmd_pr._collect_pr_bound_task_ids(pr_entry, data)
    assert ids == ["e-300"]


def test_collect_bound_ids_regex_fallback():
    data = _make_project(with_resolves=False, with_id_mention=True)
    pr_entry = data["milestones"][0]["entries"][2]
    ids = cmd_pr._collect_pr_bound_task_ids(pr_entry, data)
    assert "e-300" in ids


def test_collect_bound_ids_dedupe():
    data = _make_project(with_resolves=True, with_id_mention=True)
    pr_entry = data["milestones"][0]["entries"][2]
    ids = cmd_pr._collect_pr_bound_task_ids(pr_entry, data)
    assert ids == ["e-300"]


def test_judge_high_when_explicit_id_and_keyword_overlap():
    data = _make_project(with_resolves=True, with_id_mention=True)
    pr_entry = data["milestones"][0]["entries"][2]
    j = cmd_pr._judge_pr_approve_auto_done(pr_entry, data)
    assert len(j) == 1
    assert j[0]["task_id"] == "e-300"
    assert j[0]["confidence"] == "HIGH"
    assert j[0]["ac_matched"]


def test_judge_mid_when_keyword_overlap_only():
    data = _make_project(
        with_resolves=True,
        with_id_mention=False,
        pr_title="feat: add email validator helper",
        commit_msg="feat: add email validator helper",
    )
    pr_entry = data["milestones"][0]["entries"][2]
    j = cmd_pr._judge_pr_approve_auto_done(pr_entry, data)
    assert len(j) == 1
    assert j[0]["confidence"] == "MID"


def test_judge_skips_done_tasks():
    data = _make_project(task_status="done")
    pr_entry = data["milestones"][0]["entries"][2]
    j = cmd_pr._judge_pr_approve_auto_done(pr_entry, data)
    assert j == []


def test_judge_skips_unknown_task_id():
    data = _make_project(with_resolves=True, with_id_mention=True)
    data["milestones"][0]["entries"] = [
        e for e in data["milestones"][0]["entries"] if e.get("id") != "e-300"
    ]
    pr_entry = data["milestones"][0]["entries"][1]
    j = cmd_pr._judge_pr_approve_auto_done(pr_entry, data)
    assert j == []


def test_high_confidence_auto_dones_task():
    data = _make_project(with_resolves=True, with_id_mention=True)
    res = _run_pr_approve(data)
    assert res["rc"] in (0, None)
    assert _task(data, "e-300")["status"] == "done"
    done_reason = _task(data, "e-300")["meta"].get("done_reason", "")
    assert "Auto-done from PR approve" in done_reason
    assert "#42" in done_reason
    assert "AC keywords matched" in done_reason
    assert "✓ Auto-done: e-300" in res["stdout"]


def test_mid_confidence_warns_only():
    data = _make_project(
        with_resolves=True,
        with_id_mention=False,
        pr_title="feat: add email validator helper",
        commit_msg="feat: add email validator helper",
    )
    res = _run_pr_approve(data)
    assert _task(data, "e-300")["status"] == "todo"
    assert "⚠ Candidate: e-300" in res["stdout"]
    assert "MID confidence" in res["stdout"]


def test_low_confidence_silent():
    data = _make_project(with_resolves=False, with_id_mention=False,
                          pr_title="feat: unrelated change",
                          commit_msg="feat: tweak readme")
    res = _run_pr_approve(data)
    assert _task(data, "e-300")["status"] == "todo"
    assert "Auto-done" not in res["stdout"]
    assert "Candidate" not in res["stdout"]


def test_no_auto_done_flag_bypasses_helper():
    data = _make_project(with_resolves=True, with_id_mention=True)
    res = _run_pr_approve(data, no_auto_done=True)
    assert _task(data, "e-300")["status"] == "todo"
    assert "Auto-done" not in res["stdout"]
    pr = data["milestones"][0]["entries"][2]
    assert pr["meta"]["review_status"] == "approved"


def test_pr_with_no_commits_is_noop():
    data = _make_project(with_resolves=False, with_id_mention=False)
    pr = data["milestones"][0]["entries"][2]
    pr["entries"] = []
    res = _run_pr_approve(data)
    assert _task(data, "e-300")["status"] == "todo"
    assert "Auto-done" not in res["stdout"]
    assert pr["meta"]["review_status"] == "approved"


def test_pr_not_found_fails_soft():
    data = _make_project(with_resolves=True, with_id_mention=True)
    res = _run_pr_approve(data, entry_id="e-9999")
    assert res["rc"] != 0
    assert "Entry not found" in res["stderr"]


def test_json_mode_includes_auto_done_payload():
    data = _make_project(with_resolves=True, with_id_mention=True)
    res = _run_pr_approve(data, json_mode=True)
    parsed = json.loads(res["stdout"].strip())
    assert parsed["review_status"] == "approved"
    assert any(a["task_id"] == "e-300" for a in parsed["auto_done"])


def test_approve_still_sets_status_and_history():
    data = _make_project()
    _run_pr_approve(data)
    pr = data["milestones"][0]["entries"][2]
    assert pr["meta"]["pr_status"] == "approved"
    assert pr["meta"]["review_status"] == "approved"
    assert pr["status"] == "approved"
    assert pr["meta"].get("review_history")
    assert pr["meta"]["review_history"][-1]["status"] == "approved"
