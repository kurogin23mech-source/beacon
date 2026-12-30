from __future__ import annotations

import sys
from pathlib import Path
from typing import Any, Dict

import pytest

ROOT = Path(__file__).resolve().parent.parent
sys.path.insert(0, str(ROOT))

from beacon_cli import dispatch, main as main_mod


@pytest.fixture
def captured_call(monkeypatch):
    box: Dict[str, Any] = {"cmd": None, "env": None, "calls": []}

    def fake_call(cmd, env=None, **kwargs):
        box["cmd"] = list(cmd)
        box["env"] = dict(env) if env is not None else None
        box["calls"].append({"cmd": list(cmd),
                              "env": dict(env) if env is not None else None})
        return 0

    monkeypatch.setattr(dispatch.subprocess, "call", fake_call)
    return box


@pytest.fixture
def project_dir(tmp_path, monkeypatch):
    (tmp_path / ".beacon").mkdir()
    (tmp_path / ".beacon" / "project.json").write_text(
        '{"name": "test", "milestones": []}'
    )
    monkeypatch.chdir(tmp_path)
    monkeypatch.setenv("BEACON_PROJECT_FILE", ".beacon/project.json")
    yield tmp_path


@pytest.fixture
def no_bash(monkeypatch):
    monkeypatch.setattr(main_mod, "_find_bash", lambda: None)
    monkeypatch.setattr(main_mod, "_find_bin_beacon", lambda root: None)


def test_envelope_verify_translates_positional_args(
    project_dir, no_bash, captured_call
):
    rc = main_mod.main([
        "operation", "envelope", "verify",
        "op-test-1", "extract:profile:user-1",
        "--json",
    ])
    assert rc == 0
    env = captured_call["env"]
    assert env["BEACON_OPERATION_ID"] == "op-test-1"
    assert env["BEACON_ACTION"] == "extract:profile:user-1"
    assert env["BEACON_JSON"] == "1"
    assert captured_call["cmd"][-1] == "operation_envelope_verify"


def test_envelope_verify_without_json_flag(project_dir, no_bash, captured_call):
    rc = main_mod.main([
        "operation", "envelope", "verify",
        "op-test-2", "read:doc:abc",
    ])
    assert rc == 0
    assert captured_call["env"]["BEACON_JSON"] == ""


def test_envelope_verify_missing_op_id_rejected(
    project_dir, no_bash, captured_call, capsys
):
    rc = main_mod.main(["operation", "envelope", "verify"])
    assert rc == 2
    err = capsys.readouterr().err
    assert "envelope verify" in err
    assert captured_call["cmd"] is None


def test_envelope_verify_missing_action_rejected(
    project_dir, no_bash, captured_call, capsys
):
    rc = main_mod.main(["operation", "envelope", "verify", "op-test-1"])
    assert rc == 2
    err = capsys.readouterr().err
    assert "envelope verify" in err
    assert captured_call["cmd"] is None


def test_envelope_subcommand_without_verb_rejected(
    project_dir, no_bash, captured_call, capsys
):
    rc = main_mod.main(["operation", "envelope"])
    assert rc == 2
    out = capsys.readouterr().out
    assert "verify" in out
    assert captured_call["cmd"] is None


def test_envelope_verify_multi_action_round_trip(
    project_dir, no_bash, captured_call
):
    actions = [
        ("op-skill-1", "search:doc:public"),
        ("op-skill-1", "send:dm:approved-target"),
        ("op-skill-1", "delete:project:beacon"),
    ]
    for op_id, action in actions:
        rc = main_mod.main([
            "operation", "envelope", "verify",
            op_id, action, "--json",
        ])
        assert rc == 0
    calls = captured_call["calls"]
    assert len(calls) == 3
    seen = [(c["env"]["BEACON_OPERATION_ID"], c["env"]["BEACON_ACTION"])
            for c in calls]
    assert seen == actions


def test_envelope_verify_emits_only_documented_env_keys(
    project_dir, no_bash, captured_call
):
    rc = main_mod.main([
        "operation", "envelope", "verify",
        "op-mode-1", "x:y",
    ])
    assert rc == 0
    env = captured_call["env"]
    documented = {"BEACON_OPERATION_ID", "BEACON_ACTION", "BEACON_JSON"}
    actual = set(env.keys())
    missing = documented - actual
    assert not missing, f"Missing keys: {missing}"


def test_operation_help_lists_envelope_verify(project_dir, no_bash, capsys):
    rc = main_mod.main(["operation", "--help"])
    assert rc == 0
    out = capsys.readouterr().out
    assert "envelope verify" in out
