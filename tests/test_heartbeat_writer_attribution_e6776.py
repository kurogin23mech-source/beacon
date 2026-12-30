"""ms-173 / e-6776 + 独立レビュー (AX-2) — 書き手の誤記を再発させない。

`last_heartbeat_at` を書くのは **CLI の session 解決** (lib/session の
get_or_mint_session_via_server が /api/me/heartbeat を叩く) の副産物。
**PostToolUse hook ではない。**

この誤記が散在していたせいで「hook が毎回書いている」と信じられ、throttle cache が
永久に当たって心拍が二度と出ない (= 健全性の「注目されているか」軸が構造的に死んでいる)
ことが長く見逃された。e-6776 で 2 箇所を訂正したが、独立レビュー (AX-2) が **同じ関数内に
もう 1 箇所、さらに別箇所に 1 箇所** 残っていることを指摘した。字面が残る限り同じ誤診が
再生産されるので、ガードで固定する。

却下した指摘 1 件: channel/bus.mjs の
「The previous heartbeat path (PostToolUse hook → `beacon session id` → upsert
last_active)」は **正確な履歴記述** (e-1318 以前の経路の説明) で、現在の書き手の誤記では
ない。だからこのガードは bus.mjs を対象にしない。
"""

from __future__ import annotations

from pathlib import Path

REPO = Path(__file__).resolve().parents[1]


class TestTimestampGlossary:
    """独立レビュー AX-1: 似た名前の時刻が 4 つあり書き手が違う。用語集を 1 箇所に置き、
    新設時に表の更新を強制する。"""

    #: session.json / session row に出る時刻フィールド。新設したら用語集も更新する。
    EXPECTED = (
        "last_cloud_heartbeat_sent_at",
        "last_active",
        "last_heartbeat_at",
        "last_poll_at",
    )

    def test_the_throttle_clock_name_says_it_was_sent(self):
        """名前だけで last_active と区別が付くこと (AX-1)。"""
        sess = (REPO / "lib" / "session.py").read_text(encoding="utf-8")
        assert "last_cloud_heartbeat_sent_at" in sess
        assert "last_cloud_heartbeat_at" not in sess.replace(
            "last_cloud_heartbeat_sent_at", ""), (
            "旧名が残っている — 近接同義語に戻っている")
