#!/usr/bin/env python3
from __future__ import annotations

import argparse
import json
import os
import sys
from pathlib import Path
from typing import Optional


def _resolve_lib_dir(install_root: Path) -> Path:
    from _install_paths import resolve_lib_dir
    return resolve_lib_dir(install_root)


def _import_modules(install_root: Path):
    lib_dir = str(_resolve_lib_dir(install_root))
    if lib_dir not in sys.path:
        sys.path.insert(0, lib_dir)
    try:
        import stop_signal as ss
    except Exception:
        ss = None
    try:
        import codex_receive_loop as crl
    except Exception:
        crl = None
    return ss, crl


def _find_beacon_root(start: Path) -> Optional[Path]:
    try:
        cur = start.resolve()
    except Exception:
        return None
    while True:
        if (cur / ".beacon" / "project.json").exists():
            return cur
        if cur == cur.parent:
            return None
        cur = cur.parent


def _resolve_codex_sid(root: Path) -> str:
    pointer = root / ".beacon" / "codex" / "receive-loop.session.json"
    try:
        if pointer.is_file():
            with pointer.open("r", encoding="utf-8") as f:
                data = json.load(f)
            return (data.get("session_id") or "").strip()
    except Exception:
        return ""
    return ""


def _resolve_cwd(args_cwd: str, hook_input: dict) -> str:
    if args_cwd:
        return args_cwd
    cwd = hook_input.get("cwd")
    if not cwd:
        tool_input = hook_input.get("tool_input") or {}
        if isinstance(tool_input, dict):
            cwd = tool_input.get("cwd")
    return cwd or os.getcwd()


def _emit_inject(message: str) -> None:
    payload = {
        "hookSpecificOutput": {
            "hookEventName": "PostToolUse",
            "additionalContext": message,
        }
    }
    sys.stdout.write(json.dumps(payload, ensure_ascii=False))


def main(argv: Optional[list] = None) -> int:
    try:
        parser = argparse.ArgumentParser(
            description="Codex PostToolUse halt-check hook (= ms-160 / e-5856).",
        )
        parser.add_argument("--cwd", default="", help="Override working directory.")
        parser.add_argument(
            "--install-root", default="",
            help="Beacon source checkout (defaults to script-relative).",
        )
        args = parser.parse_args(argv)

        raw = sys.stdin.read()
        try:
            hook_input = json.loads(raw) if raw.strip() else {}
        except json.JSONDecodeError:
            hook_input = {}
        if not isinstance(hook_input, dict):
            hook_input = {}

        cwd = Path(_resolve_cwd(args.cwd, hook_input))
        root = _find_beacon_root(cwd)
        if root is None:
            sys.stdout.write("{}")
            return 0

        session_id = _resolve_codex_sid(root)
        if not session_id:
            sys.stdout.write("{}")
            return 0

        install_root = Path(
            args.install_root or Path(__file__).resolve().parent.parent
        )
        ss, crl = _import_modules(install_root)
        if ss is None:
            _emit_inject(
                "⚠ BEACON HALT-CHECK DEGRADED: stop_signal module を import できず、"
                "remote STOP (緊急停止) を検知できません。自律ループを続行せず、"
                "停止要求が来ていないか人間に確認してから進めてください "
                "(module 修復までこの警告が毎回出ます)。"
            )
            return 0

        beacon_dir = str(root / ".beacon")

        if crl is not None:
            try:
                entries = crl.list_inbox_events(cwd=str(root))
                stop_entries = [
                    e for e in entries
                    if str((e.get("event") or {}).get("channel") or "")
                    == ss.STOP_CHANNEL
                ]
                if stop_entries:
                    ss.process_inbox_events(
                        [e["event"] for e in stop_entries],
                        session_id=session_id,
                        beacon_dir=beacon_dir,
                    )
                    for e in stop_entries:
                        try:
                            crl.archive_inbox_event(e["path"], cwd=str(root))
                        except Exception:
                            pass
            except Exception:
                pass

        request = ss.read_halt_request(session_id, beacon_dir=beacon_dir)
        if not ss.halt_inject_needed(request):
            sys.stdout.write("{}")
            return 0

        message = ss.render_halt_inject(request)
        if not message:
            sys.stdout.write("{}")
            return 0
        _emit_inject(message)

        try:
            ss.acknowledge_halt_request(
                session_id, beacon_dir=beacon_dir,
                note="surfaced via Codex PostToolUse",
            )
        except Exception:
            pass
        return 0
    except Exception:
        try:
            sys.stdout.write("{}")
        except Exception:
            pass
        return 0


if __name__ == "__main__":
    raise SystemExit(main())
