from __future__ import annotations

import re
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]
BUS_MJS = ROOT / "channel" / "bus.mjs"


def _read() -> str:
    return BUS_MJS.read_text(encoding="utf-8")


class TestBridgeClaimRefreshConstant:
    def test_constant_is_defined(self):
        src = _read()
        assert "BRIDGE_CLAIM_REFRESH_MS" in src, (
            "Refresh cadence must be a named constant so the disk-cost / "
            "recovery-latency tradeoff is tunable without editing source "
            "(e-1490)."
        )

    def test_constant_reads_env_override(self):
        src = _read()
        assert "BEACON_BUS_BRIDGE_CLAIM_REFRESH_MS" in src, (
            "Env override is required so a dogfood box can drop the "
            "refresh interval to e.g. 5000ms for fast verification without "
            "redeploying (e-1490)."
        )

    def test_constant_default_is_60_seconds(self):
        src = _read()
        m = re.search(
            r"BEACON_BUS_BRIDGE_CLAIM_REFRESH_MS\s*\|\|\s*['\"](\d+)['\"]",
            src,
        )
        assert m, "Could not locate BRIDGE_CLAIM_REFRESH_MS default"
        assert int(m.group(1)) == 60000, (
            "Default must stay at 60000ms — 5s would thrash the disk "
            "(every POLL_INTERVAL tick), >>60s lets stale claims linger "
            "long enough that directory --healthy false-prunes (e-1490)."
        )

    def test_constant_logged_at_startup(self):
        src = _read()
        assert "bridge_claim_refresh=" in src


class TestRefreshHelper:
    def test_refresh_helper_exists(self):
        src = _read()
        assert "function refreshBridgeClaim(" in src, (
            "refreshBridgeClaim() helper must exist as the named entry "
            "point from the poll loop (e-1490). loop() calls this, not "
            "writeBridgeClaim() directly, so the drift/timer gate is "
            "enforced in one place."
        )

    def test_refresh_gates_on_drift_and_timer(self):
        src = _read()
        m = re.search(
            r"function refreshBridgeClaim\([^)]*\)\s*{(.*?)\n  }\n",
            src,
            re.DOTALL,
        )
        assert m, "Could not locate refreshBridgeClaim function body"
        body = m.group(1)
        assert "process.pid" in body and "lastClaimPid" in body, (
            "Drift gate must compare process.pid vs lastClaimPid so a "
            "no-op iteration doesn't rewrite the same bytes (e-1490)."
        )
        assert "process.ppid" in body and "lastClaimPpid" in body
        assert "CWD" in body and "lastClaimCwd" in body
        assert "BRIDGE_CLAIM_REFRESH_MS" in body, (
            "Timer gate must consult BRIDGE_CLAIM_REFRESH_MS (e-1490)."
        )
        assert "lastBridgeClaimWriteAt" in body, (
            "Timer gate needs a write-time tracker to compare against "
            "Date.now() (e-1490)."
        )
        assert "writeBridgeClaim()" in body
        assert "try {" in body and "catch" in body, (
            "refreshBridgeClaim must wrap its logic in try/catch — a "
            "drift-check throw must not kill the poll loop (e-1490)."
        )

    def test_writer_updates_last_claim_tracker(self):
        src = _read()
        m = re.search(
            r"function writeBridgeClaim\([^)]*\)\s*{(.*?)\n  }\n",
            src,
            re.DOTALL,
        )
        assert m, "Could not locate writeBridgeClaim function body"
        body = m.group(1)
        assert "lastClaimPid = process.pid" in body, (
            "writeBridgeClaim must record what pid it wrote so the drift "
            "gate has a real signal (e-1490)."
        )
        assert "lastClaimPpid = process.ppid" in body
        assert "lastClaimCwd = CWD" in body
        assert "lastBridgeClaimWriteAt = Date.now()" in body, (
            "writeBridgeClaim must record when it wrote so the timer "
            "gate can compute elapsed time (e-1490)."
        )


class TestLoopIntegration:
    def test_loop_calls_refresh(self):
        src = _read()
        m = re.search(
            r"async function loop\(\)\s*{(.*?)\n  }\n",
            src,
            re.DOTALL,
        )
        assert m, "Could not locate loop() function body"
        body = m.group(1)
        assert "refreshBridgeClaim()" in body, (
            "loop() must call refreshBridgeClaim() once per iteration — "
            "this is the load-bearing wiring step. Without it, "
            "writeBridgeClaim still runs only at cold-start and the "
            "e-1482 stale-pid regression returns (e-1490)."
        )

    def test_refresh_call_is_inside_while(self):
        src = _read()
        m = re.search(
            r"while \(!stopping\) {(.*?)\n    }\n",
            src,
            re.DOTALL,
        )
        assert m, "Could not locate while(!stopping) body"
        body = m.group(1)
        assert "refreshBridgeClaim()" in body, (
            "refreshBridgeClaim() must be inside the while(!stopping) body "
            "so it runs every iteration. Placing it after the loop exits "
            "would defeat the periodic refresh (e-1490)."
        )

    def test_refresh_not_awaited(self):
        src = _read()
        m = re.search(
            r"while \(!stopping\) {(.*?)\n    }\n",
            src,
            re.DOTALL,
        )
        assert m, "Could not locate while(!stopping) body"
        body = m.group(1)
        assert re.search(r"\n      refreshBridgeClaim\(\)\n", body) \
            or re.search(r"\n      refreshBridgeClaim\(\) *\n", body), (
            "refreshBridgeClaim() should be called bare (sync). Wrapping "
            "in await / withWatchdog would imply network IO and is wrong "
            "for a local fs.writeFileSync call (e-1490)."
        )
