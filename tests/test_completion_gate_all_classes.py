from __future__ import annotations

import os
import sys
from pathlib import Path

import pytest

REPO = Path(__file__).resolve().parent.parent
sys.path.insert(0, str(REPO / "lib"))

import cmd_acquisition
import cmd_target


class _Env:
    def __init__(self, env):
        self._wanted = env
        self._prior = {}

    def __enter__(self):
        for k, v in self._wanted.items():
            self._prior[k] = os.environ.get(k)
            if v is None:
                os.environ.pop(k, None)
            else:
                os.environ[k] = v
        return self

    def __exit__(self, *_):
        for k, v in self._prior.items():
            if v is None:
                os.environ.pop(k, None)
            else:
                os.environ[k] = v


_AI_SESSION = {"BEACON_TARGET_COMPLETE_USER_OVERRIDE": None,
               "BEACON_SESSION_KIND": None}


def test_acquisition_done_refused_for_ai_session():
    with _Env({**_AI_SESSION, "BEACON_ACQ_ID": "acq-1",
               "BEACON_ACQ_STATUS": "done"}):
        with pytest.raises(SystemExit) as exc:
            cmd_acquisition.cmd_acquisition_status()
        assert exc.value.code == 2


def test_acquisition_done_allowed_under_override(monkeypatch):
    monkeypatch.setattr(cmd_acquisition, "load_project",
                        lambda *a, **k: (_ for _ in ()).throw(RuntimeError("past-ban")))
    with _Env({"BEACON_TARGET_COMPLETE_USER_OVERRIDE": "1",
               "BEACON_SESSION_KIND": None,
               "BEACON_ACQ_ID": "acq-1", "BEACON_ACQ_STATUS": "done"}):
        with pytest.raises(RuntimeError, match="past-ban"):
            cmd_acquisition.cmd_acquisition_status()


def test_acquisition_non_terminal_skips_the_gate(monkeypatch):
    monkeypatch.setattr(cmd_acquisition, "load_project",
                        lambda *a, **k: (_ for _ in ()).throw(RuntimeError("past-ban")))
    with _Env({**_AI_SESSION, "BEACON_ACQ_ID": "acq-1",
               "BEACON_ACQ_STATUS": "in_progress"}):
        with pytest.raises(RuntimeError, match="past-ban"):
            cmd_acquisition.cmd_acquisition_status()


def test_descriptor_close_refused_for_ai_session():
    with _Env({**_AI_SESSION, "BEACON_TARGET_CLASS": "matter",
               "BEACON_TARGET_ID": "mat-1", "BEACON_REASON": ""}):
        with pytest.raises(SystemExit) as exc:
            cmd_target.cmd_target_close()
        assert exc.value.code == 2


def test_descriptor_close_allowed_under_human_session(monkeypatch):
    monkeypatch.setattr(cmd_target, "load_project",
                        lambda *a, **k: (_ for _ in ()).throw(RuntimeError("past-ban")))
    with _Env({"BEACON_TARGET_COMPLETE_USER_OVERRIDE": None,
               "BEACON_SESSION_KIND": "human",
               "BEACON_TARGET_CLASS": "matter", "BEACON_TARGET_ID": "mat-1",
               "BEACON_REASON": ""}):
        with pytest.raises(RuntimeError, match="past-ban"):
            cmd_target.cmd_target_close()
