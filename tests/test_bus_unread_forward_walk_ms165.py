from __future__ import annotations

import re
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]
BUS_MJS = ROOT / "channel" / "bus.mjs"
ROUTERS = ROOT / "server" / "routers_projects.py"


def _bus() -> str:
    return BUS_MJS.read_text(encoding="utf-8")


def _routers() -> str:
    return ROUTERS.read_text(encoding="utf-8")


class TestServerForwardWalk:
    def test_scan_cap_constant_is_env_overridable(self):
        src = _routers()
        assert "_UNREAD_SCAN_CAP" in src, (
            "The forward-walk must be bounded by a named constant so the "
            "per-request memory bound (2026-08-20 OOM fix) stays tunable."
        )
        assert "BEACON_BUS_UNREAD_SCAN_CAP" in src, (
            "Scan cap must read an env override for prod tuning."
        )

    def test_frontier_header_name_is_a_constant(self):
        src = _routers()
        assert "_UNREAD_FRONTIER_HEADER" in src
        assert "X-Bus-Unread-Frontier" in src, (
            "The scan frontier header name is a shared client/server contract."
        )

    def test_unread_handler_walks_forward_in_batches(self):
        src = _routers()
        assert "def _walk_unread_events(" in src, (
            "The forward-walk must be a standalone helper so the paging seam is "
            "unit-testable independently of HTTP/auth/redaction."
        )
        assert "while scanned < scan_cap" in src, (
            "The walk must page forward under the scan cap, not return one "
            "over-fetch window and give up (the deadlock)."
        )
        assert "scan_since = last_created" in src, (
            "The walk must advance its paging cursor by the batch's last "
            "created_at to make forward progress."
        )
        assert re.search(r"filtered,\s*frontier\s*=\s*_walk_unread_events\(", src), (
            "list_unread_bus_events must delegate the walk to _walk_unread_events."
        )

    def test_unread_handler_emits_frontier_header(self):
        src = _routers()
        assert re.search(
            r"_UNREAD_FRONTIER_HEADER\s*:\s*frontier", src
        ), "The /unread response must expose the scan frontier as a header."


class TestClientDeadlockBreak:
    def test_header_aware_get_helper_exists(self):
        src = _bus()
        assert "apiGetWithHeaders" in src, (
            "The bridge needs a header-aware GET so pollOnce can read the "
            "frontier header (plain apiGet drops headers)."
        )

    def test_frontier_header_name_is_a_named_constant(self):
        src = _bus()
        assert re.search(
            r"const\s+BUS_UNREAD_FRONTIER_HEADER\s*=\s*'x-bus-unread-frontier'", src
        ), "The frontier header name must be a named client-side constant."
        assert "headers.get(BUS_UNREAD_FRONTIER_HEADER)" in src, (
            "pollOnce must read the frontier header via the constant, not a "
            "bare string literal (avoids a silent client/server name drift)."
        )

    def test_pollonce_advances_watermark_forward_only_on_empty(self):
        src = _bus()
        assert re.search(r"frontier\s*>\s*bridgeLastSeen", src), (
            "Watermark advance must be forward-only (frontier > bridgeLastSeen)."
        )
        assert re.search(
            r"bridgeLastSeen\s*=\s*frontier", src
        ), "pollOnce must advance bridgeLastSeen to the frontier on empty scan."
        assert "persistDeliveryState()" in src
