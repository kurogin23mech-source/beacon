#!/usr/bin/env python3
from __future__ import annotations

import json
import os
import subprocess
import sys

REPO = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
sys.path.insert(0, os.path.join(REPO, "lib"))

import deadline
import occupation


def _beacon_json(args):
    try:
        out = subprocess.run(
            ["beacon"] + args + ["--json"],
            capture_output=True, text=True, timeout=20,
        )
        if out.returncode != 0 or not out.stdout.strip():
            return None
        return json.loads(out.stdout)
    except Exception:
        return None


def _format(rows):
    if not rows:
        return ""
    lines = ["⏰ 締切超過 (overdue) work items:"]
    for r in rows:
        mark = "⚠ 超過" if r["temporal"] == deadline.TRANSITION_OVERDUE else "⏰ 本日"
        ctx = f" — {r['context']}" if r.get("context") else ""
        label = r.get("kind_label") or occupation.kind_display_label(None, r["kind"])
        lines.append(
            f"  [{label}] {r['label']} / "
            f"期日 {r['deadline']} {mark}{ctx}")
    lines.append("  → 済んだら完了/期日を延ばす/やめたら取消 で盤面から外してください。")
    return "\n".join(lines)


def main():
    due = _beacon_json(["deadline", "due"])
    rows = (due or {}).get("items", []) if isinstance(due, dict) else []
    text = _format(rows)
    if text:
        print(text)
    return 0


if __name__ == "__main__":
    sys.exit(main())
