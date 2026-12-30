from __future__ import annotations

import json
from datetime import datetime, timedelta, timezone

import pytest

import session as session_mod

TTL = 300


def _iso(dt):
    return dt.strftime("%Y-%m-%dT%H:%M:%SZ")


@pytest.fixture
def cwd(tmp_path, monkeypatch):
    (tmp_path / ".beacon").mkdir()
    monkeypatch.chdir(tmp_path)
    monkeypatch.setenv("BEACON_SESSION_CLOUD_MINT_TTL_SECONDS", str(TTL))
    return tmp_path


def _seed(cwd, **over):
    now = datetime.now(timezone.utc) - timedelta(seconds=2)
    payload = {
        "session_id": "sv-test-1",
        "machine_id": "mc-1",
        "parent_pid": 4242,
        "source": "server_minted",
        "last_active": _iso(now),
        "last_cloud_heartbeat_sent_at": _iso(now),
    }
    payload.update(over)
    (cwd / ".beacon" / "session.json").write_text(
        json.dumps(payload), encoding="utf-8")
    return payload


def _hit(cwd):
    return session_mod._cloud_mint_cache_hit("p1", "mc-1", 4242)


class TestThrottleClock:
    def test_fresh_heartbeat_stamp_hits_the_cache(self, cwd):
        _seed(cwd)
        assert _hit(cwd) is not None

    def test_stale_heartbeat_stamp_misses_even_when_last_active_is_fresh(self, cwd):
        now = datetime.now(timezone.utc)
        _seed(cwd,
              last_active=_iso(now),
              last_cloud_heartbeat_sent_at=_iso(now - timedelta(seconds=TTL + 60)))
        assert _hit(cwd) is None

    def test_missing_stamp_misses_the_cache(self, cwd):
        p = _seed(cwd)
        del p["last_cloud_heartbeat_sent_at"]
        (cwd / ".beacon" / "session.json").write_text(
            json.dumps(p), encoding="utf-8")
        assert _hit(cwd) is None

    def test_last_active_alone_can_no_longer_satisfy_the_gate(self, cwd):
        now = datetime.now(timezone.utc)
        p = _seed(cwd, last_active=_iso(now))
        del p["last_cloud_heartbeat_sent_at"]
        (cwd / ".beacon" / "session.json").write_text(
            json.dumps(p), encoding="utf-8")
        assert _hit(cwd) is None, (
            "last_active が新しいだけで cache が当たっている = 時計が他人の活動に戻った")

    def test_other_gates_still_apply(self, cwd):
        _seed(cwd, machine_id="mc-OTHER")
        assert _hit(cwd) is None
        _seed(cwd, parent_pid=9999)
        assert _hit(cwd) is None
        _seed(cwd, source="local")
        assert _hit(cwd) is None

    def test_ttl_zero_disables_the_cache(self, cwd, monkeypatch):
        monkeypatch.setenv("BEACON_SESSION_CLOUD_MINT_TTL_SECONDS", "0")
        _seed(cwd)
        assert _hit(cwd) is None


class TestStampIsWrittenOnlyBySender:
    def test_bridge_does_not_write_the_stamp(self):
        from pathlib import Path
        repo = Path(session_mod.__file__).resolve().parents[1]
        for rel in ("channel/bus.mjs", "channel/bus-local-heartbeat.mjs"):
            txt = (repo / rel).read_text(encoding="utf-8")
            assert "last_cloud_heartbeat_sent_at" not in txt, (
                f"{rel} が throttle の時計を書いている (e-6776 の再発)")
