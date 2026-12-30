from __future__ import annotations

import re
from pathlib import Path

import pytest

ROOT = Path(__file__).resolve().parents[1]
APP = ROOT / "server" / "app.py"
BUS_MJS = ROOT / "channel" / "bus.mjs"

BRIDGE_ENV = "BEACON_BUS_LIVENESS_STALL_MS"

SERVER_ENVS = (
    "BEACON_WS_ZOMBIE_POLL_AGE_S",
    "BEACON_WS_ZOMBIE_NO_HISTORY_AGE_S",
    "BEACON_RUNNING_DECL_STALE_AGE_S",
)

NOT_ORDERING_THRESHOLDS = {
    "BEACON_ATTENTIVE_MAX_AGE_S",
}


def _server_default_seconds(src: str, env: str) -> int:
    m = re.search(
        r'os\.environ\.get\(\s*"' + env + r'"\s*,\s*"(\d+)"\s*\)', src)
    assert m, f"{env} の既定値を {APP.name} から構造的に抽出できない"
    return int(m.group(1))


def _bridge_default_ms(src: str) -> int:
    m = re.search(
        r"process\.env\." + BRIDGE_ENV + r"\s*\|\|\s*'(\d+)'", src)
    assert m, f"{BRIDGE_ENV} の既定値を {BUS_MJS.name} から構造的に抽出できない"
    return int(m.group(1))


@pytest.fixture(scope="module")
def app_src() -> str:
    return APP.read_text(encoding="utf-8")


@pytest.fixture(scope="module")
def bus_src() -> str:
    return BUS_MJS.read_text(encoding="utf-8")


class TestThresholdPairOrdering:
    def test_both_defaults_are_extractable(self, app_src, bus_src):
        assert _bridge_default_ms(bus_src) > 0
        for env in SERVER_ENVS:
            assert _server_default_seconds(app_src, env) > 0

    @pytest.mark.parametrize("env", SERVER_ENVS)
    def test_bridge_falls_silent_before_the_server_stops_believing(
            self, app_src, bus_src, env):
        bridge_ms = _bridge_default_ms(bus_src)
        server_ms = _server_default_seconds(app_src, env) * 1000
        assert bridge_ms < server_ms, (
            f"生存判定の閾値の順序が逆転している: {BRIDGE_ENV}={bridge_ms}ms "
            f"(bridge, channel/bus.mjs) は {env}={server_ms}ms "
            f"(server, server/app.py) より小さくなければならない。\n"
            "逆転すると bridge が自分で黙る前に server が not-live にしてしまい、"
            "健全なセッションを誤って落とす。片方だけ変えないこと — どちらかを"
            "変えるなら両方を見直して、この順序を保ったまま調整する。"
        )

    def test_registry_covers_every_server_side_age_threshold(self, app_src):
        found = set(re.findall(r'os\.environ\.get\(\s*"(BEACON_[A-Z_]*_AGE_S)"',
                               app_src))
        missing = found - set(SERVER_ENVS) - NOT_ORDERING_THRESHOLDS
        assert not missing, (
            f"server/app.py に順序未検査の閾値がある: {sorted(missing)} — "
            "bridge 側より後に発動すべきなら SERVER_ENVS に追加し、"
            "別の契約なら NOT_ORDERING_THRESHOLDS に理由付きで除外する")

    def test_each_side_points_at_the_other(self, app_src, bus_src):
        assert BRIDGE_ENV in app_src, (
            f"{APP.name} が相方 {BRIDGE_ENV} に言及していない — "
            "名前の語彙が分かれているので、言及が唯一の導線になる")
        for env in SERVER_ENVS:
            assert env in bus_src, (
                f"{BUS_MJS.name} が相方 {env} に言及していない — "
                "名前の語彙が分かれているので、言及が唯一の導線になる")
