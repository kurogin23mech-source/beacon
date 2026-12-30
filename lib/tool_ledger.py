from __future__ import annotations

import json
import os
from typing import Optional

import tool_effect as _tool_effect

LEDGER_RELPATH = (".beacon", "tools.json")

LEDGER_VERSION = 1

EFFECT_READ_ONLY = "read-only"
EFFECT_STATE_CHANGE = "state-change"
EFFECT_OUTWARD = "outward"
EFFECTS = (EFFECT_READ_ONLY, EFFECT_STATE_CHANGE, EFFECT_OUTWARD)

SINK_SPECIFIED = "specified"
SINK_DECLINED = "declined"
SINK_UNDECIDED = "undecided"
SINKS = (SINK_SPECIFIED, SINK_DECLINED, SINK_UNDECIDED)

GRAIN_EACH = "each"
GRAIN_TURN = "turn"
GRAINS = (GRAIN_EACH, GRAIN_TURN)

RECORDER_SAVE = "save"
RECORDER_EVIDENCE = "evidence"
RECORDERS = (RECORDER_SAVE, RECORDER_EVIDENCE)


class ToolLedgerError(ValueError):
    pass


_PINNED_OUTWARD = frozenset({"WebFetch"})

NON_SOFTENABLE_EFFECT = {
    name: (EFFECT_OUTWARD if name in _PINNED_OUTWARD else EFFECT_STATE_CHANGE)
    for name in _tool_effect.BUILTIN_SIDE_EFFECT
}


def _collapsed(name: str) -> str:
    return "".join(ch for ch in str(name or "").casefold() if ch.isalnum())


def pinned_canonical_name(name: str) -> str:
    target = _collapsed(name)
    if not target:
        return ""
    for pinned in NON_SOFTENABLE_EFFECT:
        if _collapsed(pinned) == target:
            return pinned
    return ""


def pinned_effect(name: str) -> str:
    canonical = pinned_canonical_name(name)
    return NON_SOFTENABLE_EFFECT.get(canonical, "") if canonical else ""


def is_softening(name: str, effect: str) -> bool:
    if effect != EFFECT_READ_ONLY:
        return False
    if pinned_effect(name):
        return True
    return _tool_effect.has_write_verb(name)


def ledger_path(root: "str | os.PathLike" = ".") -> str:
    return os.path.join(str(root), *LEDGER_RELPATH)


def empty_ledger() -> dict:
    return {"version": LEDGER_VERSION, "tools": []}


def load_ledger(path: str) -> dict:
    try:
        with open(path, "r", encoding="utf-8") as fh:
            data = json.load(fh)
    except Exception:
        return empty_ledger()
    if not isinstance(data, dict):
        return empty_ledger()
    tools = data.get("tools")
    if not isinstance(tools, list):
        return empty_ledger()
    return {
        "version": data.get("version", LEDGER_VERSION),
        "tools": [t for t in tools if isinstance(t, dict) and t.get("name")],
    }


def save_ledger(path: str, ledger: dict) -> None:
    directory = os.path.dirname(path)
    if directory:
        os.makedirs(directory, exist_ok=True)
    payload = {
        "version": LEDGER_VERSION,
        "tools": sorted(ledger.get("tools") or [],
                        key=lambda t: str(t.get("name") or "")),
    }
    tmp = path + ".tmp"
    with open(tmp, "w", encoding="utf-8") as fh:
        json.dump(payload, fh, ensure_ascii=False, indent=2)
        fh.write("\n")
    os.replace(tmp, path)


def build_record(name: str, *, purpose: str, effect: str,
                 recorder: str = "", grain: str = "",
                 decline_reason: str = "",
                 sink: str = "", at: str = "", by: str = "") -> dict:
    tool = str(name or "").strip()
    if not tool:
        raise ToolLedgerError("道具の名前が必要です (例: mcp__gmail__send_email)")
    purpose_txt = str(purpose or "").strip()
    if not purpose_txt:
        raise ToolLedgerError(
            "用途が必要です (--purpose \"<何のために使うか>\")。"
            "用途は後から「何のために登録したのか」を読む唯一の列なので、"
            "空のまま登録できる形にしていません "
            "(空欄だと『用途なし』と『書き忘れ』が区別できなくなります)。")
    if effect not in EFFECTS:
        raise ToolLedgerError(
            f"作用は {list(EFFECTS)} のいずれかです (指定: {effect!r})")
    if is_softening(tool, effect):
        if pinned_effect(tool):
            canonical = pinned_canonical_name(tool)
            collided = ("" if canonical == str(tool).strip()
                        else f"『{canonical}』と同じ名前として扱われ、")
            why = (f"この道具は{collided}ハーネス側で作用が既知で "
                   f"({pinned_effect(tool)})、推測ではありません")
        else:
            why = ("この名前は書き込み / 送信を表す動詞を含んでいます "
                   "(= 作用の積極的な証拠)。宣言が「読み取りだけ」と言っても"
                   "それは検知できる嘘になります")
        raise ToolLedgerError(
            f"『{tool}』を {EFFECT_READ_ONLY} として登録できません。{why}。"
            "ms-169 の承認ゲートがこの判定に依っているため、台帳の宣言で"
            "ゲートを緩めることはできません。厳しくする方向 "
            f"({EFFECT_STATE_CHANGE} / {EFFECT_OUTWARD}) の宣言は可能です。")
    grain_given = str(grain or "").strip()
    grain_source = "declared" if grain_given else "default"
    resolved_grain = grain_given or GRAIN_EACH
    if resolved_grain not in GRAINS:
        raise ToolLedgerError(
            f"粒度は {list(GRAINS)} のいずれかです (指定: {grain!r})")

    rec_name = (recorder or "").strip()
    reason = (decline_reason or "").strip()
    if rec_name and reason:
        raise ToolLedgerError(
            "記録先の指定 (--record) と記録しない宣言 (--no-record) は同時に"
            "指定できません。どちらか一方を選んでください。")
    if rec_name:
        if rec_name not in RECORDERS:
            raise ToolLedgerError(
                f"記録先は {list(RECORDERS)} のいずれかです (指定: {rec_name!r})")
        resolved_sink = SINK_SPECIFIED
    elif reason:
        resolved_sink = SINK_DECLINED
    else:
        resolved_sink = SINK_UNDECIDED
    if sink:
        if sink not in SINKS:
            raise ToolLedgerError(
                f"記録先の状態は {list(SINKS)} のいずれかです (指定: {sink!r})")
        if sink != resolved_sink:
            raise ToolLedgerError(
                f"記録先の状態 {sink!r} が指定内容と矛盾します "
                f"(指定内容からは {resolved_sink!r})")
    if resolved_sink == SINK_DECLINED and not reason:
        raise ToolLedgerError(
            "記録しないと決めた場合は理由が必要です "
            "(--no-record は理由とセットで指定してください)")

    record_block = {"sink": resolved_sink, "grain": resolved_grain,
                    "grain_source": grain_source}
    if resolved_sink == SINK_SPECIFIED:
        record_block["recorder"] = rec_name
    if resolved_sink == SINK_DECLINED:
        record_block["reason"] = reason

    row = {
        "name": tool,
        "purpose": purpose_txt,
        "effect": effect,
        "record": record_block,
    }
    if at:
        row["registered_at"] = at
    if by:
        row["registered_by"] = by
    return row


def upsert(ledger: dict, row: dict) -> dict:
    name = str(row.get("name") or "")
    tools = [t for t in _rows(ledger)
             if isinstance(t, dict) and str(t.get("name") or "") != name]
    tools.append(row)
    ledger["tools"] = tools
    ledger.setdefault("version", LEDGER_VERSION)
    return ledger


def remove(ledger: dict, name: str) -> bool:
    before = list(_rows(ledger))
    after = [t for t in before if str(t.get("name") or "") != str(name)]
    ledger["tools"] = after
    return len(after) != len(before)


def _rows(ledger) -> list:
    if not isinstance(ledger, dict):
        return []
    rows = ledger.get("tools")
    return rows if isinstance(rows, list) else []


def lookup(ledger: dict, name: str) -> Optional[dict]:
    target = str(name or "").strip()
    if not target:
        return None
    for row in _rows(ledger):
        if isinstance(row, dict) and str(row.get("name") or "").strip() == target:
            return row
    return None


def effect_of(ledger: dict, name: str) -> Optional[str]:
    row = lookup(ledger, name)
    if row is None:
        return None
    effect = row.get("effect")
    if effect not in EFFECTS:
        return None
    if is_softening(str(name or "").strip(), effect):
        return None
    return effect


def gate_classification(ledger: dict, name: str) -> str:
    declared = effect_of(ledger, name)
    if declared == EFFECT_READ_ONLY:
        return _tool_effect.READ_ONLY
    if declared in (EFFECT_STATE_CHANGE, EFFECT_OUTWARD):
        return _tool_effect.SIDE_EFFECT
    return ""


def record_plan(ledger: dict, name: str) -> dict:
    row = lookup(ledger, name)
    if row is None:
        return {"action": "unregistered"}
    block = row.get("record")
    if not isinstance(block, dict):
        return {"action": "undecided"}
    sink = block.get("sink")
    if sink == SINK_SPECIFIED:
        recorder = block.get("recorder")
        if recorder not in RECORDERS:
            return {"action": "undecided"}
        grain = block.get("grain")
        return {
            "action": "record",
            "recorder": recorder,
            "grain": grain if grain in GRAINS else GRAIN_EACH,
        }
    if sink == SINK_DECLINED:
        return {"action": "skip", "reason": str(block.get("reason") or "")}
    return {"action": "undecided"}


def purposeless_tools(ledger: dict) -> list:
    return [row for row in _rows(ledger)
            if isinstance(row, dict) and not str(row.get("purpose") or "").strip()]


def grain_defaulted_tools(ledger: dict) -> list:
    out = []
    for row in _rows(ledger):
        if not isinstance(row, dict):
            continue
        block = row.get("record") if isinstance(row.get("record"), dict) else {}
        if block.get("grain_source") != "declared":
            out.append(row)
    return out


DEBT_ACTIONS = frozenset({"unregistered", "undecided"})

RECORD_PLAN_ACTIONS = frozenset({"record", "skip", "undecided", "unregistered"})


def is_debt_action(action: str) -> bool:
    return str(action or "") in DEBT_ACTIONS


def undecided_tools(ledger: dict) -> list:
    return [row for row in _rows(ledger)
            if isinstance(row, dict)
            and record_plan(ledger, row.get("name")).get("action") == "undecided"]


def find_by_purpose(ledger: dict, query: str) -> list:
    tokens = [t for t in _normalize(query).split() if t]
    if not tokens:
        return []
    scored = []
    for row in _rows(ledger):
        if not isinstance(row, dict):
            continue
        haystack = _normalize(
            f"{row.get('purpose') or ''} {row.get('name') or ''}")
        hits = sum(1 for t in tokens if t in haystack)
        if hits:
            scored.append((hits, str(row.get("name") or ""), row))
    scored.sort(key=lambda s: (-s[0], s[1]))
    return [row for _, _, row in scored]


def _normalize(text: str) -> str:
    import re
    spaced = re.sub(r"(?<=[a-z0-9])(?=[A-Z])", " ", str(text or ""))
    return re.sub(r"[^0-9A-Za-z぀-ヿ㐀-鿿]+", " ", spaced).lower()


__all__ = [
    "LEDGER_RELPATH", "LEDGER_VERSION",
    "EFFECT_READ_ONLY", "EFFECT_STATE_CHANGE", "EFFECT_OUTWARD", "EFFECTS",
    "SINK_SPECIFIED", "SINK_DECLINED", "SINK_UNDECIDED", "SINKS",
    "GRAIN_EACH", "GRAIN_TURN", "GRAINS",
    "RECORDER_SAVE", "RECORDER_EVIDENCE", "RECORDERS",
    "NON_SOFTENABLE_EFFECT", "pinned_effect",
    "pinned_canonical_name", "is_softening",
    "ToolLedgerError",
    "ledger_path", "empty_ledger", "load_ledger", "save_ledger",
    "build_record", "upsert", "remove",
    "lookup", "effect_of", "gate_classification", "record_plan",
    "DEBT_ACTIONS", "RECORD_PLAN_ACTIONS", "is_debt_action",
    "undecided_tools",
    "purposeless_tools", "grain_defaulted_tools", "find_by_purpose",
]
