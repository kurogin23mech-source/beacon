from __future__ import annotations

from pathlib import Path

REPO = Path(__file__).resolve().parents[1]


class TestTimestampGlossary:
    EXPECTED = (
        "last_cloud_heartbeat_sent_at",
        "last_active",
        "last_heartbeat_at",
        "last_poll_at",
    )

    def test_the_throttle_clock_name_says_it_was_sent(self):
        sess = (REPO / "lib" / "session.py").read_text(encoding="utf-8")
        assert "last_cloud_heartbeat_sent_at" in sess
        assert "last_cloud_heartbeat_at" not in sess.replace(
            "last_cloud_heartbeat_sent_at", ""), (
            "旧名が残っている — 近接同義語に戻っている")
