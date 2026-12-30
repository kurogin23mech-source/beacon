from __future__ import annotations

import itertools
import pathlib
import sys

import pytest

ROOT = pathlib.Path(__file__).resolve().parent.parent
sys.path.insert(0, str(ROOT / "lib"))

import session as S

SID_A = "852017d9-bdb9-4b72-b432-b66d2e06cc79"
SID_B = "11111111-2222-3333-4444-555555555555"


@pytest.fixture
def churning_ppid(monkeypatch):
    counter = itertools.count(40000)
    monkeypatch.setattr(S.os, "getppid", lambda: next(counter))
    return counter


def test_env_parent_pid_wins(monkeypatch, churning_ppid):
    monkeypatch.setenv(S.ENV_PARENT_PID, "12099")
    monkeypatch.setenv(S.ENV_SESSION_ID, SID_A)
    assert [S._resolve_parent_pid() for _ in range(5)] == [12099] * 5


def test_anchor_is_stable_across_calls(monkeypatch, churning_ppid):
    monkeypatch.delenv(S.ENV_PARENT_PID, raising=False)
    monkeypatch.setenv(S.ENV_SESSION_ID, SID_A)
    values = [S._resolve_parent_pid() for _ in range(5)]
    assert len(set(values)) == 1, values
    assert values[0] not in range(40000, 40010)


def test_anchor_discriminates_between_sessions(monkeypatch):
    monkeypatch.setattr(S.os, "getppid", lambda: 40000)
    monkeypatch.delenv(S.ENV_PARENT_PID, raising=False)
    monkeypatch.setenv(S.ENV_SESSION_ID, SID_A)
    a = S._resolve_parent_pid()
    monkeypatch.setenv(S.ENV_SESSION_ID, SID_B)
    b = S._resolve_parent_pid()
    assert a != b, "session id を変えても身元が変わらない (識別できていない)"


def test_anchor_cannot_collide_with_a_real_pid(monkeypatch, churning_ppid):
    monkeypatch.delenv(S.ENV_PARENT_PID, raising=False)
    for sid in (SID_A, SID_B, "x", "0", "a" * 64):
        monkeypatch.setenv(S.ENV_SESSION_ID, sid)
        anchor = S._resolve_parent_pid()
        assert anchor > 0x40000000, (sid, anchor)
        assert anchor <= 0x7FFFFFFF, (sid, anchor)


def test_posix_session_id_anchors_a_plain_terminal(monkeypatch, churning_ppid):
    monkeypatch.delenv(S.ENV_PARENT_PID, raising=False)
    monkeypatch.delenv(S.ENV_SESSION_ID, raising=False)
    monkeypatch.setattr(S.os, "getsid", lambda pid: 50717)
    values = [S._resolve_parent_pid() for _ in range(3)]
    assert values == [50717] * 3
    assert 40000 not in values


def test_unresolvable_returns_zero_not_a_guess(monkeypatch, churning_ppid):
    monkeypatch.delenv(S.ENV_PARENT_PID, raising=False)
    monkeypatch.delenv(S.ENV_SESSION_ID, raising=False)
    monkeypatch.delattr(S.os, "getsid", raising=False)
    assert S._resolve_parent_pid() == 0


def test_blank_env_values_fall_through(monkeypatch, churning_ppid):
    monkeypatch.setenv(S.ENV_PARENT_PID, "   ")
    monkeypatch.setenv(S.ENV_SESSION_ID, SID_A)
    anchor_from_sid = S._resolve_parent_pid()
    assert anchor_from_sid > 0x40000000

    monkeypatch.setenv(S.ENV_PARENT_PID, "not-a-number")
    assert S._resolve_parent_pid() == anchor_from_sid

    monkeypatch.setenv(S.ENV_PARENT_PID, "0")
    assert S._resolve_parent_pid() == anchor_from_sid

    monkeypatch.setenv(S.ENV_PARENT_PID, "-5")
    assert S._resolve_parent_pid() == anchor_from_sid


def test_cloud_mint_refuses_when_identity_unresolvable(
        monkeypatch, churning_ppid, fake_cloud_config):
    monkeypatch.delenv(S.ENV_PARENT_PID, raising=False)
    monkeypatch.delenv(S.ENV_SESSION_ID, raising=False)
    monkeypatch.delattr(S.os, "getsid", raising=False)
    monkeypatch.chdir(fake_cloud_config.parent)

    def _must_not_call(*a, **k):
        raise AssertionError("身元が解けないのにサーバへ mint を要求した")

    monkeypatch.setattr(S, "_read_machine_cache", lambda: {})
    monkeypatch.setattr(S, "_write_machine_cache", _must_not_call)

    with pytest.raises(RuntimeError, match="parent_pid"):
        S._get_or_mint_session_via_server_impl()


def test_stable_anchor_makes_the_server_lookup_key_stable(
        monkeypatch, churning_ppid):
    monkeypatch.delenv(S.ENV_PARENT_PID, raising=False)
    monkeypatch.setenv(S.ENV_SESSION_ID, SID_A)
    keys = {"mc-1_%d" % S._resolve_parent_pid() for _ in range(5)}
    assert len(keys) == 1, keys
