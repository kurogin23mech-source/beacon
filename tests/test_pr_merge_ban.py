from __future__ import annotations

import os
import sys
from pathlib import Path

REPO = Path(__file__).resolve().parent.parent
sys.path.insert(0, str(REPO / "lib"))

import commands
import cmd_pr


def _with_env(env: dict):
    return _EnvOverride(env)


class _EnvOverride:
    def __init__(self, env: dict):
        self._wanted = env
        self._prior: dict = {}

    def __enter__(self):
        for k, v in self._wanted.items():
            self._prior[k] = os.environ.get(k)
            if v is None:
                if k in os.environ:
                    del os.environ[k]
            else:
                os.environ[k] = v
        return self

    def __exit__(self, *_):
        for k, v in self._prior.items():
            if v is None:
                if k in os.environ:
                    del os.environ[k]
            else:
                os.environ[k] = v


def test_merge_ban_default_active_for_ai_session():
    with _with_env({
        "BEACON_TREK_FINALIZE_CONSENT": None,
        "BEACON_PR_MERGE_USER_OVERRIDE": None,
        "BEACON_SESSION_KIND": None,
    }):
        assert cmd_pr._ai_session_merge_ban_active() is True


def test_merge_ban_bypassed_by_user_override():
    with _with_env({
        "BEACON_TREK_FINALIZE_CONSENT": None,
        "BEACON_PR_MERGE_USER_OVERRIDE": "1",
        "BEACON_SESSION_KIND": None,
    }):
        assert cmd_pr._ai_session_merge_ban_active() is False


def test_merge_ban_bypassed_by_human_session_kind():
    with _with_env({
        "BEACON_TREK_FINALIZE_CONSENT": None,
        "BEACON_PR_MERGE_USER_OVERRIDE": None,
        "BEACON_SESSION_KIND": "human",
    }):
        assert cmd_pr._ai_session_merge_ban_active() is False


def test_merge_ban_session_kind_case_insensitive():
    with _with_env({
        "BEACON_TREK_FINALIZE_CONSENT": None,
        "BEACON_PR_MERGE_USER_OVERRIDE": None,
        "BEACON_SESSION_KIND": "Human",
    }):
        assert cmd_pr._ai_session_merge_ban_active() is False
    with _with_env({
        "BEACON_TREK_FINALIZE_CONSENT": None,
        "BEACON_PR_MERGE_USER_OVERRIDE": None,
        "BEACON_SESSION_KIND": "  HUMAN  ",
    }):
        assert cmd_pr._ai_session_merge_ban_active() is False


def test_merge_ban_unknown_session_kind_still_blocks():
    for kind in ("claude", "anthropic", "ai", "bot", "agent", ""):
        with _with_env({
            "BEACON_TREK_FINALIZE_CONSENT": None,
            "BEACON_PR_MERGE_USER_OVERRIDE": None,
            "BEACON_SESSION_KIND": kind,
        }):
            assert cmd_pr._ai_session_merge_ban_active() is True, kind


def test_trek_finalize_consent_bypass_is_gone():
    assert not hasattr(cmd_pr, "_trek_finalize_consent_active")
    with _with_env({
        "BEACON_TREK_FINALIZE_CONSENT": "1",
        "BEACON_PR_MERGE_USER_OVERRIDE": None,
        "BEACON_SESSION_KIND": "ai",
    }):
        assert cmd_pr._ai_session_merge_ban_active() is True


