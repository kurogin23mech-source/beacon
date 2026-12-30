from __future__ import annotations

import io
import os
import sys
from contextlib import redirect_stdout, redirect_stderr
from unittest import mock

import pytest

sys.path.insert(0, os.path.join(os.path.dirname(__file__), "..", "lib"))

import commands
import cmd_deploy


def _project_with_deploys(deploys):
    return {
        "name": "t",
        "summary": "",
        "milestones": [],
        "deployments": deploys,
    }


def deploy(id_, *, service="svc-prod", revision="rev-1",
           deployed_at="2026-05-28T10:00:00Z", voided=False):
    d = {
        "id": id_,
        "service": service,
        "revision": revision,
        "deployed_at": deployed_at,
    }
    if voided:
        d["voided"] = True
    return d


def _run_rollback(monkeypatch, *, project, execute=False, reason="oops",
                  service_override="", apply_op_fn=None):
    monkeypatch.setattr(cmd_deploy, "load_project", lambda: project)
    monkeypatch.setenv("BEACON_REASON", reason)
    monkeypatch.setenv("BEACON_EXECUTE", "1" if execute else "")
    monkeypatch.setenv("BEACON_SERVICE", service_override)
    monkeypatch.setenv("BEACON_JSON", "")

    call_log = []

    def fake_run(args, **kwargs):
        call_log.append(args)
        class R: returncode = 0
        return R()
    monkeypatch.setattr(commands.subprocess, "run", fake_run)

    captured = {"op_name": None, "reason": None}

    def default_apply_op(project_id, op, *, op_name="", actor="", reason="", project_file=None):
        captured["op_name"] = op_name
        captured["reason"] = reason
        new_data, result = op(project)
        return result

    fake = apply_op_fn or default_apply_op
    fake_ops_module = mock.MagicMock()
    fake_ops_module.apply_operation = fake
    monkeypatch.setitem(sys.modules, "operations", fake_ops_module)

    buf = io.StringIO()
    err = io.StringIO()
    code = None
    try:
        with redirect_stdout(buf), redirect_stderr(err):
            cmd_deploy.cmd_deploy_rollback()
    except SystemExit as e:
        code = e.code
    return code, buf.getvalue(), err.getvalue(), captured, call_log


def test_reason_required(monkeypatch):
    monkeypatch.setattr(cmd_deploy, "load_project",
                        lambda: _project_with_deploys([deploy("d-1")]))
    monkeypatch.setenv("BEACON_REASON", "")
    buf = io.StringIO()
    err = io.StringIO()
    code = None
    try:
        with redirect_stdout(buf), redirect_stderr(err):
            cmd_deploy.cmd_deploy_rollback()
    except SystemExit as e:
        code = e.code
    assert code == 1
    assert "--reason is required" in err.getvalue()


def test_only_one_deploy_refuses(monkeypatch):
    project = _project_with_deploys([deploy("d-1", deployed_at="2026-05-28T10:00:00Z")])
    code, out, err, captured, calls = _run_rollback(
        monkeypatch, project=project, execute=False,
    )
    assert code == 1
    assert "Roll forward" in err


def test_no_active_deploys_refuses(monkeypatch):
    project = _project_with_deploys([
        deploy("d-1", deployed_at="2026-05-28T10:00:00Z", voided=True),
    ])
    code, out, err, captured, calls = _run_rollback(
        monkeypatch, project=project, execute=False,
    )
    assert code == 1
    assert "no active deployments" in err


def test_two_deploys_picks_penultimate(monkeypatch):
    project = _project_with_deploys([
        deploy("d-1", revision="rev-1", deployed_at="2026-05-28T10:00:00Z"),
        deploy("d-2", revision="rev-2", deployed_at="2026-05-28T12:00:00Z"),
    ])
    code, out, err, captured, calls = _run_rollback(
        monkeypatch, project=project, execute=False,
    )
    assert code == 0
    assert "current  → d-2  rev=rev-2" in out
    assert "rollback → d-1  rev=rev-1" in out
    assert not any(c[:2] == ["gcloud", "run"] for c in calls)


def test_skips_voided_deploys_when_selecting_target(monkeypatch):
    project = _project_with_deploys([
        deploy("d-1", revision="rev-1", deployed_at="2026-05-28T10:00:00Z"),
        deploy("d-2", revision="rev-2", deployed_at="2026-05-28T11:00:00Z", voided=True),
        deploy("d-3", revision="rev-3", deployed_at="2026-05-28T12:00:00Z"),
    ])
    code, out, err, captured, calls = _run_rollback(
        monkeypatch, project=project, execute=False,
    )
    assert code == 0
    assert "current  → d-3" in out
    assert "rollback → d-1" in out


def test_dry_mode_does_not_void(monkeypatch):
    project = _project_with_deploys([
        deploy("d-1", deployed_at="2026-05-28T10:00:00Z"),
        deploy("d-2", deployed_at="2026-05-28T12:00:00Z"),
    ])
    code, out, err, captured, calls = _run_rollback(
        monkeypatch, project=project, execute=False, reason="reverting bad config",
    )
    assert code == 0
    assert captured["op_name"] is None
    assert "gcloud run services update-traffic" in out


def test_execute_runs_gcloud_and_voids(monkeypatch):
    project = _project_with_deploys([
        deploy("d-1", deployed_at="2026-05-28T10:00:00Z"),
        deploy("d-2", deployed_at="2026-05-28T12:00:00Z"),
    ])
    code, out, err, captured, calls = _run_rollback(
        monkeypatch, project=project, execute=True, reason="reverting bad config",
    )
    assert code is None
    assert any(c[:3] == ["gcloud", "run", "services"] for c in calls)
    assert captured["op_name"] == "deploy.rollback"
    assert "rolled back to d-1" in captured["reason"]


def test_refuses_when_previous_has_no_revision(monkeypatch):
    project = _project_with_deploys([
        deploy("d-1", revision="", deployed_at="2026-05-28T10:00:00Z"),
        deploy("d-2", revision="rev-2", deployed_at="2026-05-28T12:00:00Z"),
    ])
    code, out, err, captured, calls = _run_rollback(
        monkeypatch, project=project, execute=False,
    )
    assert code == 1
    assert "no `revision` recorded" in err
