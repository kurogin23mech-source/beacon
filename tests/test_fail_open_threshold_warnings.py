from __future__ import annotations

import re
from pathlib import Path

import pytest

APP = Path(__file__).resolve().parents[1] / "server" / "app.py"

EXPECTED = {
    "BEACON_WS_ZOMBIE_POLL_AGE_S",
    "BEACON_WS_ZOMBIE_NO_HISTORY_AGE_S",
    "BEACON_RUNNING_DECL_STALE_AGE_S",
}


@pytest.fixture(scope="module")
def src() -> str:
    return APP.read_text(encoding="utf-8")


def _registered(src: str) -> set:
    i = src.index("_FAIL_OPEN_THRESHOLDS = (")
    block = src[i:src.index(")\n", i)]
    return set(re.findall(r'\("([A-Z_]+)",', block))


class TestFailOpenCoverage:
    def test_registry_exists(self, src):
        assert "_FAIL_OPEN_THRESHOLDS = (" in src, (
            "fail-open 閾値の登録先が無い — 手で警告ループに足す運用に戻っている")

    def test_every_expected_threshold_is_registered(self, src):
        missing = EXPECTED - _registered(src)
        assert not missing, (
            f"fail-open 閾値 {sorted(missing)} が未登録 — 0 以下にしても起動時に警告が出ず、"
            "ガードが黙って無効化される")

    def test_no_unexpected_registration(self, src):
        extra = _registered(src) - EXPECTED
        assert not extra, (
            f"{sorted(extra)} が登録されているが EXPECTED に無い — 本テストの表を更新せよ")

    def test_warning_loop_iterates_the_registry(self, src):
        assert "for _name, _val in _FAIL_OPEN_THRESHOLDS:" in src

    def test_each_registered_threshold_is_actually_fail_open(self, src):
        for name in _registered(src):
            m = re.search(rf'os\.environ\.get\("{name}", "(\d+)"\)', src)
            assert m, f"{name} の既定値が読めない (env から読む形になっていない)"
            assert int(m.group(1)) > 0, f"{name} の既定が 0 以下 = 既定で無効"
