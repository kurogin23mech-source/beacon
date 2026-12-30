from __future__ import annotations

import tool_ledger as _tl
from commands_shared import rewrite_document_body

MIRROR_DOC_ID = "tool-ledger"
MIRROR_TITLE = "道具台帳 (tool-ledger)"

MIRROR_SCOPE = "memo"

_BANNER = (
    "> ⚙ **この文書は自動生成です（手編集禁止）。** 道具台帳 "
    "(`.beacon/tools.json`) の写しで、`beacon tool add` / `beacon tool remove` の"
    "度に再生成されます。**真値はローカルのファイル側**で、この文書は監査と他"
    "セッションからの参照のための一方向ミラーです。ここを書き換えても台帳は"
    "変わらず、次の登録で上書きされます。道具を変えるには "
    "`beacon tool ...` を使ってください。\n"
)

_EFFECT_JA = {
    _tl.EFFECT_READ_ONLY: "読み取りだけ",
    _tl.EFFECT_STATE_CHANGE: "状態を変える",
    _tl.EFFECT_OUTWARD: "外に送る",
}

_GRAIN_JA = {
    _tl.GRAIN_EACH: "毎回",
    _tl.GRAIN_TURN: "1ターン1件",
}


def describe_record(row: dict) -> str:
    block = row.get("record") if isinstance(row.get("record"), dict) else {}
    sink = block.get("sink")
    if sink == _tl.SINK_SPECIFIED:
        grain = _GRAIN_JA.get(block.get("grain"), str(block.get("grain") or ""))
        return f"`{block.get('recorder')}` に記録 ({grain})"
    if sink == _tl.SINK_DECLINED:
        return f"記録しない — {block.get('reason') or '(理由未記載)'}"
    return "⚠ 未判断"


def render_mirror(ledger: dict) -> str:
    rows = sorted(ledger.get("tools") or [],
                  key=lambda r: str(r.get("name") or ""))
    lines = [_BANNER, "", "# 道具台帳", ""]
    if not rows:
        lines += ["登録されている道具はまだありません "
                  "(`beacon tool add <道具名> --purpose ... --effect ...`)。", ""]
        return "\n".join(lines)

    undecided = _tl.undecided_tools(ledger)
    lines += [f"登録 {len(rows)} 件"
              + (f" / うち記録先が未判断 **{len(undecided)} 件**" if undecided else "")
              + "", ""]
    lines += ["| 道具 | 用途 | 作用 | 記録先 |", "|---|---|---|---|"]
    for row in rows:
        effect = row.get("effect")
        lines.append(
            f"| `{row.get('name')}` "
            f"| {row.get('purpose') or '—'} "
            f"| {_EFFECT_JA.get(effect, str(effect or '—'))} "
            f"| {describe_record(row)} |")
    lines.append("")
    if undecided:
        lines += [
            "## 記録先が未判断の道具",
            "",
            "この道具は台帳に在るが、使ったことを証跡として残すかを誰も判断していない。"
            "「残さない」と決めたのではなく、問いが開いたまま。",
            "",
        ]
        for row in undecided:
            lines.append(
                f"- `{row.get('name')}` — "
                f"`beacon tool add {row.get('name')} --record <recorder>` か "
                f"`--no-record \"<理由>\"` で閉じる")
        lines.append("")
    return "\n".join(lines)


def sync_mirror(ledger: dict) -> bool:
    return rewrite_document_body(
        MIRROR_DOC_ID, render_mirror(ledger),
        create_as={"title": MIRROR_TITLE, "scope": MIRROR_SCOPE})


__all__ = ["MIRROR_DOC_ID", "MIRROR_TITLE", "MIRROR_SCOPE",
           "describe_record", "render_mirror", "sync_mirror"]
