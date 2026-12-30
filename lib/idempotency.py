from __future__ import annotations

CANONICAL = "idempotent_no_op"

LEGACY_FLAGS = {
    "already_set": "受信記録のスタンプ: 同じ (event_id, stage) を二度押した",
    "idempotent_replay": "bus の送信: 同じ client_event_id を二度投げた",
    "deduplicated": "判断記録: 同じ内容 (what / 対象 / 時刻窓) を二度宣言した",
}

ALL_FLAGS = frozenset({CANONICAL} | set(LEGACY_FLAGS))


def disclose(payload: dict, *, no_op: bool, legacy: str = "") -> dict:
    if legacy and legacy not in LEGACY_FLAGS:
        raise ValueError(
            f"未登録の冪等 no-op フラグ名: {legacy!r}。"
            f"同じ意味の名前を増やす前に、LEGACY_FLAGS の表と "
            f"このモジュールの docstring を読んでください "
            f"(3 つに割れた原因は鍵の違いを名前に織り込んだことでした)")
    payload[CANONICAL] = bool(no_op)
    if legacy:
        payload[legacy] = bool(no_op)
    return payload


def was_no_op(result) -> bool:
    if not isinstance(result, dict):
        return False
    if CANONICAL in result:
        return bool(result[CANONICAL])
    return any(bool(result.get(name)) for name in LEGACY_FLAGS)
