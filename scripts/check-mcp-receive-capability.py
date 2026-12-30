#!/usr/bin/env python3
from __future__ import annotations

import json
import os
import sys


def detect_status(cwd: str = ".") -> str:
    path = os.path.join(cwd, ".mcp.json")
    if not os.path.exists(path):
        return "NO_MCP_JSON"
    try:
        with open(path) as f:
            d = json.load(f)
        servers = d.get("mcpServers") or {}
        if not isinstance(servers, dict) or "beacon-bus" not in servers:
            return "NO_BEACON_BUS_ENTRY"
    except Exception:
        return "MCP_JSON_MALFORMED"
    return "OK"


def format_warning(status: str) -> str:
    if status in ("OK", "UNKNOWN"):
        return ""
    return (
        "⚠ この cwd は「送信専用」の恐れ (受信 bridge 未設置、ms-93 recipient-stability)\n"
        f"  detail: {status}\n"
        "  非対称に注意: `beacon bus send` は CLI push なので効きます (= 繋がって見える) が、\n"
        "    他セッションからの DM は live-wake せず、次回 prompt の catch-up でのみ届きます。\n"
        "  よくある原因: git worktree に手で cd した等で、起動 cwd と別の .beacon session\n"
        "    (別 session_id) になり、その session に受信 bridge が無い状態。\n"
        "  対処: この cwd で `beacon channel install` を実行して受信を有効化してください。"
    )


def main() -> int:
    try:
        status = detect_status(".")
    except Exception:
        return 0
    band = format_warning(status)
    if band:
        print(band)
    return 0


if __name__ == "__main__":
    sys.exit(main())
