from __future__ import annotations

import os
import sys
from pathlib import Path

REPO = Path(__file__).resolve().parent.parent
sys.path.insert(0, str(REPO / "lib"))

import commands
import cmd_target


class _EnvOverride:
    def __init__(self, env: dict):
        self._wanted = env
        self._prior: dict = {}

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


def _with_env(env: dict):
    return _EnvOverride(env)


def test_approve_ban_default_active_for_ai_session():
    with _with_env({
        "BEACON_TARGET_APPROVE_USER_OVERRIDE": None,
        "BEACON_SESSION_KIND": None,
    }):
        assert cmd_target._ai_session_attainment_approve_ban_active() is True


def test_approve_ban_bypassed_by_user_override():
    with _with_env({
        "BEACON_TARGET_APPROVE_USER_OVERRIDE": "1",
        "BEACON_SESSION_KIND": None,
    }):
        assert cmd_target._ai_session_attainment_approve_ban_active() is False


def test_approve_ban_bypassed_by_human_session_kind():
    with _with_env({
        "BEACON_TARGET_APPROVE_USER_OVERRIDE": None,
        "BEACON_SESSION_KIND": "human",
    }):
        assert cmd_target._ai_session_attainment_approve_ban_active() is False


def test_approve_ban_human_kind_case_insensitive():
    for kind in ("Human", "  HUMAN  "):
        with _with_env({
            "BEACON_TARGET_APPROVE_USER_OVERRIDE": None,
            "BEACON_SESSION_KIND": kind,
        }):
            assert cmd_target._ai_session_attainment_approve_ban_active() is False, kind


def test_approve_ban_unknown_kind_still_blocks():
    for kind in ("claude", "ai", "bot", "agent", ""):
        with _with_env({
            "BEACON_TARGET_APPROVE_USER_OVERRIDE": None,
            "BEACON_SESSION_KIND": kind,
        }):
            assert cmd_target._ai_session_attainment_approve_ban_active() is True, kind


def test_completion_ban_default_active_for_ai_session():
    with _with_env({
        "BEACON_TARGET_COMPLETE_USER_OVERRIDE": None,
        "BEACON_SESSION_KIND": None,
    }):
        assert commands._ai_session_direct_completion_ban_active() is True


def test_completion_ban_bypassed_by_user_override():
    with _with_env({
        "BEACON_TARGET_COMPLETE_USER_OVERRIDE": "1",
        "BEACON_SESSION_KIND": None,
    }):
        assert commands._ai_session_direct_completion_ban_active() is False


def test_completion_ban_bypassed_by_human_session_kind():
    with _with_env({
        "BEACON_TARGET_COMPLETE_USER_OVERRIDE": None,
        "BEACON_SESSION_KIND": "human",
    }):
        assert commands._ai_session_direct_completion_ban_active() is False


def test_completion_ban_unknown_kind_still_blocks():
    for kind in ("claude", "ai", "bot", ""):
        with _with_env({
            "BEACON_TARGET_COMPLETE_USER_OVERRIDE": None,
            "BEACON_SESSION_KIND": kind,
        }):
            assert commands._ai_session_direct_completion_ban_active() is True, kind


def test_two_overrides_are_independent():
    with _with_env({
        "BEACON_TARGET_APPROVE_USER_OVERRIDE": "1",
        "BEACON_TARGET_COMPLETE_USER_OVERRIDE": None,
        "BEACON_SESSION_KIND": None,
    }):
        assert cmd_target._ai_session_attainment_approve_ban_active() is False
        assert commands._ai_session_direct_completion_ban_active() is True
    with _with_env({
        "BEACON_TARGET_APPROVE_USER_OVERRIDE": None,
        "BEACON_TARGET_COMPLETE_USER_OVERRIDE": "1",
        "BEACON_SESSION_KIND": None,
    }):
        assert cmd_target._ai_session_attainment_approve_ban_active() is True
        assert commands._ai_session_direct_completion_ban_active() is False
