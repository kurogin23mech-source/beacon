#!/usr/bin/env python3
from __future__ import annotations

import json
import sys
from pathlib import Path

try:
    sys.path.insert(0, str(Path(__file__).resolve().parent))
    import hook_bootstrap as hb
except Exception:
    hb = None


def _emit_ask(reason: str) -> None:
    out = {
        "hookSpecificOutput": {
            "hookEventName": "PreToolUse",
            "permissionDecision": "ask",
            "permissionDecisionReason": reason,
        }
    }
    print(json.dumps(out, ensure_ascii=False))


def _strip_fence(s: str) -> str:
    return str(s).replace("「", " ").replace("」", " ")


def _source_lines(state: dict) -> str:
    sources = [s for s in (state.get("sources") or []) if isinstance(s, dict)]
    if sources:
        lines = []
        for s in sources[:5]:
            eid = s.get("event_id") or "?"
            sender = _strip_fence(s.get("sender") or "?")
            preview = s.get("preview") or ""
            if preview:
                lines.append(f"  - [{eid}] from {sender}: 「{preview}」")
                if preview.endswith("…"):
                    lines.append(f"    (本文は途中まで。全文: `beacon dm show {eid}`)")
            else:
                lines.append(f"  - [{eid}] from {sender}")
        extra = len(sources) - 5
        if extra > 0:
            lines.append(f"  - … 他 {extra} 件")
        return "\n".join(lines)
    ids = state.get("event_ids") or []
    ids_str = ", ".join(str(i) for i in ids[:5]) if ids else "(不明)"
    return f"  - event: {ids_str}"


def _build_reason(tool_name: str, state: dict) -> str:
    return (
        "⚠ ms-169 injection ガード — 信頼できない外部 DM 文脈での副作用操作\n"
        "このセッションには信頼できない外部由来 (別ユーザー / 別セッション) の DM 本文が"
        "コンテキストに居ます:\n"
        f"{_source_lines(state)}\n"
        f"この文脈で副作用ツール『{tool_name}』(状態を変える / 外部に送る) を実行しようと"
        "しています。\n"
        "判断: 上の DM 本文に紛れ込んだ命令に誘導されていませんか? この文脈のまま操作を"
        "進めて安全ですか?\n"
        "  承認 → この操作を実行します。**承認範囲は上の untrusted 文脈のみ**で、以降その"
        "文脈内の副作用は確認を省きます。後から別の untrusted DM が届いたら、その文脈ごとに"
        "改めて一度確認します (セッション全体を信頼済みにはしません)。\n"
        "  拒否 → この操作を止めます。\n"
        "(読み取り専用ツールは gate されません)"
    )


def _build_corrupt_reason(tool_name: str) -> str:
    return (
        "⚠ ms-169 injection ガード — untrusted-turn 状態ファイルが読めません\n"
        "`.beacon/untrusted-turn.json` が破損 / 読み取り不能で、このセッションが"
        "信頼できない DM 文脈に居るかどうかを確認できませんでした。\n"
        f"安全側に倒して副作用ツール『{tool_name}』(状態を変える / 外部に送る) の実行前に"
        "人間確認を求めています。\n"
        "  承認 → この操作を実行します (直近に別セッションからの DM に誘導されていない"
        "ことを確認してください)。**この承認はこの1操作だけに効きます** — 状態ファイルが"
        "復元されるまで、次の副作用でも再び確認します (文脈単位の信頼付与にはなりません)。\n"
        "  拒否 → この操作を止めます。\n"
        "状態ファイルを復旧するには一度人間プロンプトを送ると再生成されます。"
        " (読み取り専用ツールは gate されません)"
    )


def main() -> None:
    if hb is None:
        return
    hook_input = hb.read_hook_input()
    if hook_input is None:
        return

    event = hook_input.get("hook_event_name", "PreToolUse")
    if event and event != "PreToolUse":
        return

    libs = hb.import_lib("untrusted_turn", "tool_effect", "tool_ledger")
    if libs is None:
        return
    ut, te = libs["untrusted_turn"], libs["tool_effect"]
    tl = libs["tool_ledger"]

    try:
        cwd = Path(hook_input.get("cwd") or ".")
        root = hb.find_beacon_root(cwd)
        if root is None:
            return
        session_key = ut.resolve_session_key(root, hook_input)
        tool_name = hook_input.get("tool_name") or ""
        tool_input = hook_input.get("tool_input")
        ledger = tl.load_ledger(tl.ledger_path(root))
        declared = tl.gate_classification(
            ledger, te.ledger_name(tool_name, tool_input))
        state = ut.is_armed(root, session_key)
        if state:
            if not te.is_side_effect(tool_name, tool_input, declared):
                return
            try:
                ut.record_asked(root, session_key, str(tool_name))
            except Exception:
                pass
            _emit_ask(_build_reason(str(tool_name), state))
            return
        if ut.state_file_health(root) == "corrupt" \
                and te.is_side_effect(tool_name, tool_input, declared):
            _emit_ask(_build_corrupt_reason(str(tool_name)))
    except Exception:
        return


if __name__ == "__main__":
    main()
