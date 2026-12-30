from __future__ import annotations

import json
import shutil
import subprocess
from pathlib import Path

import pytest

REPO_ROOT = Path(__file__).resolve().parents[1]
MODULE = REPO_ROOT / "channel" / "bus-liveness-assert.mjs"

pytestmark = pytest.mark.skipif(
    shutil.which("node") is None,
    reason="node not available — the bridge liveness gate is Node-only",
)


def _probe(expr_lines: str) -> dict:
    script = (
        f"import {{ livenessAssertionStale, isOrphanedBridge }} "
        f"from {json.dumps(str(MODULE))}\n"
        f"const out = {{}}\n{expr_lines}\n"
        "process.stdout.write(JSON.stringify(out))\n"
    )
    proc = subprocess.run(
        ["node", "--input-type=module", "-e", script],
        capture_output=True, text=True, timeout=30,
    )
    assert proc.returncode == 0, f"probe failed:\n{proc.stderr}"
    return json.loads(proc.stdout)


def test_module_exists():
    assert MODULE.exists(), "判断を置く純粋モジュールが無い"


class TestLivenessAssertionStale:
    def test_fresh_heartbeat_keeps_asserting(self):
        out = _probe("out.r = livenessAssertionStale(1000, 1000 + 60_000, 600_000)")
        assert out["r"] is False

    def test_just_inside_limit_keeps_asserting(self):
        out = _probe("out.r = livenessAssertionStale(0, 600_000, 600_000)")
        assert out["r"] is False

    def test_past_limit_stops_asserting(self):
        out = _probe("out.r = livenessAssertionStale(0, 600_001, 600_000)")
        assert out["r"] is True

    def test_observed_zombie_stops_asserting(self):
        out = _probe(
            "out.r = livenessAssertionStale(0, 500 * 3600 * 1000, 600_000)")
        assert out["r"] is True

    def test_garbage_inputs_keep_asserting(self):
        out = _probe(
            "out.a = livenessAssertionStale(NaN, 1, 600_000)\n"
            "out.b = livenessAssertionStale(1, NaN, 600_000)\n"
            "out.c = livenessAssertionStale(0, 10_000_000, 0)\n"
            "out.d = livenessAssertionStale(0, 10_000_000, -1)\n"
            "out.e = livenessAssertionStale(undefined, undefined, undefined)"
        )
        assert out == {"a": False, "b": False, "c": False, "d": False, "e": False}


class TestIsOrphanedBridge:
    def test_reparented_to_pid1_is_orphan(self):
        out = _probe("out.r = isOrphanedBridge('darwin', 9772, 1)")
        assert out["r"] is True

    def test_parent_still_alive_is_not_orphan(self):
        out = _probe("out.r = isOrphanedBridge('darwin', 9772, 9772)")
        assert out["r"] is False

    def test_born_under_pid1_is_not_orphan(self):
        out = _probe("out.r = isOrphanedBridge('linux', 1, 1)")
        assert out["r"] is False

    def test_windows_never_detected(self):
        out = _probe("out.r = isOrphanedBridge('win32', 9772, 1)")
        assert out["r"] is False

    def test_unknown_ppid_is_not_orphan(self):
        out = _probe(
            "out.a = isOrphanedBridge('darwin', undefined, 1)\n"
            "out.b = isOrphanedBridge('darwin', 9772, undefined)\n"
            "out.c = isOrphanedBridge('darwin', NaN, 1)"
        )
        assert out == {"a": False, "b": False, "c": False}

    def test_other_reparent_target_is_not_orphan(self):
        out = _probe("out.r = isOrphanedBridge('linux', 9772, 4242)")
        assert out["r"] is False


BUS_MJS = REPO_ROOT / "channel" / "bus.mjs"


def _code_only(path: Path) -> str:
    out = []
    for line in path.read_text(encoding="utf-8").splitlines():
        stripped = line.strip()
        if stripped.startswith("//"):
            continue
        out.append(line.split("  // ")[0])
    return "\n".join(out)


def _region(code: str, start: str, end: str) -> str:
    assert start in code, f"領域の開始が見つからない: {start!r}"
    i = code.index(start)
    rest = code[i:]
    assert end in rest, f"領域の終了が見つからない: {end!r}"
    return rest[: rest.index(end) + len(end)]


@pytest.fixture(scope="module")
def bus_code() -> str:
    return _code_only(BUS_MJS)


class TestBusMjsWiring:
    def test_imports_the_pure_gate(self, bus_code):
        assert "./bus-liveness-assert.mjs" in bus_code, (
            "bus.mjs が判断モジュールを import していない = 門が存在しない")

    def test_orphan_gate_on_every_liveness_asserting_path(self, bus_code):
        for where in ("'ws-ping'", "'ws-reconnect'", "'poll-loop'"):
            assert f"maybeExitIfOrphaned({where})" in bus_code, (
                f"孤児判定が {where} の経路に無い — その経路からゾンビが生き残る")

    def test_ping_is_gated_by_heartbeat_freshness(self, bus_code):
        ping_block = _region(
            bus_code, "pingTimer = setInterval(", "}, 30000)")
        assert "isLivenessStaleNow()" in ping_block, (
            "ping タイマーの中に生存主張の門が無い — 心拍が止まっても ping が鳴り続ける")
        reconnect_block = _region(bus_code, "const openOnce = () => {", "let ws\n")
        assert "isLivenessStaleNow()" in reconnect_block, (
            "再接続経路に門が無い — 繋ぎ直して生存台帳に再登録され続ける")

    def test_pure_predicates_are_never_called_bare(self, bus_code):
        for pure in ("livenessAssertionStale", "isOrphanedBridge"):
            assert f"{pure}()" not in bus_code, (
                f"{pure} を引数なしで呼んでいる — 純関数は引数が要る。"
                f"状態込みの判定は wrapper (isLivenessStaleNow / isThisBridgeOrphaned) を使う")

    def test_orphan_exit_uses_the_stateful_wrapper(self, bus_code):
        block = _region(bus_code, "function maybeExitIfOrphaned(where) {", "\n}")
        assert "isThisBridgeOrphaned()" in block, (
            "孤児判定が wrapper を経由していない — 退場が発火しなくなる")

    def test_heartbeat_success_is_stamped_only_on_success(self, bus_code):
        stamp = "lastHeartbeatOkAt = Date.now()"
        assigns = bus_code.count(stamp) - bus_code.count("let " + stamp)
        assert assigns == 1, f"心拍成功の stamp が 1 箇所でない (={assigns})"
        put_idx = bus_code.index("\n      " + stamp)
        before = bus_code[:put_idx]
        assert "await apiPut(" in before, "stamp が apiPut より前にある"
        after = bus_code[put_idx:]
        assert after.index("} catch (e) {") < after.index("\n  }"), (
            "stamp が try の成功経路に無い (catch 側だと失敗でも主張が続く)")

    def test_ping_timer_is_unrefd(self, bus_code):
        assert "pingTimer.unref" in bus_code, "ping タイマーが unref されていない"

    def test_signal_handler_closes_the_socket(self, bus_code):
        assert "closeBusWs()" in bus_code, (
            "シグナル経路で WS を閉じていない = SIGTERM で落ちないままになる")
        sig_idx = bus_code.index("process.on('SIGTERM'")
        handler_region = bus_code[max(0, sig_idx - 1200):sig_idx + 400]
        assert "closeBusWs()" in handler_region, (
            "closeBusWs がシグナルハンドラの近傍で呼ばれていない")

    def test_reconnect_is_suppressed_while_stopping(self, bus_code):
        assert "if (wsStopping) return" in bus_code
