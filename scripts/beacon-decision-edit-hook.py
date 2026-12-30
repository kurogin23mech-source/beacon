#!/usr/bin/env python3
import json
import os
import sys

SHOWN_LOST = 5
REPO = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
sys.path.insert(0, os.path.join(REPO, "lib"))


def _load_reasons():
    import decision_ref
    from commands_shared import _get_api_client, _is_cloud_mode
    if not _is_cloud_mode():
        return []
    client, config = _get_api_client()
    return decision_ref.fetch(client, config["project_id"], kind=decision_ref.IMPLEMENTATION_REASON)


def message_for(file_path: str, load=_load_reasons, root: str = REPO) -> str:
    import decision_ref
    path = decision_ref.normalize_path(file_path, root)
    reasons = decision_ref.cached_reasons(root, load)
    parts = []
    rows = decision_ref.for_file(reasons, path)
    if rows:
        parts.append(f"{path} には、コードから分からない理由が決定ログにあります。変える前に読んでください。\n"
                     + "\n".join(decision_ref.describe(r) for r in rows))
    lost = decision_ref.lost_files(reasons, root)
    if lost:
        shown = "、".join(f"[{decision_ref.short_ref(r['decision_id'])}] {f}" for r, f in lost[:SHOWN_LOST])
        rest = f" ほか {len(lost) - SHOWN_LOST} 件" if len(lost) > SHOWN_LOST else ""
        parts.append(f"決定ログの理由のうち、結びつけたファイルが見つからないものがあります: {shown}{rest}。"
                     "名前を変えたか分けたなら、いまのファイルに付け直してください: "
                     "beacon decision record --file <いまの path> --supersedes <dec-xxxxxxxx> "
                     '--what "<決定>" --rationale "<なぜ>"')
    return "\n\n".join(parts)


def main() -> int:
    try:
        payload = json.load(sys.stdin)
        file_path = (payload.get("tool_input") or {}).get("file_path") or ""
        os.chdir(REPO)
        os.environ.pop("BEACON_INVOCATION_CWD", None)
        message = message_for(file_path) if file_path else ""
    except Exception as exc:
        message = (f"このファイルの理由を決定ログで確かめられませんでした ({exc})。"
                   "変える前に `beacon decision list --file <path>` で確かめてください。")
    if message:
        print(json.dumps({"hookSpecificOutput": {
            "hookEventName": "PreToolUse", "additionalContext": message}}, ensure_ascii=False))
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
