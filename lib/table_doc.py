from __future__ import annotations

import json

TABLE_FORMAT = "table"
FORMAT_MARKDOWN = "markdown"

_FENCE_TAG = "beacon-table"
_FENCE_OPEN = "```" + _FENCE_TAG
_FENCE_CLOSE = "```"

OP_ADD_ROW = "add_row"
OP_SET_CELL = "set_cell"
OP_RM_ROW = "rm_row"


class TableDocError(ValueError):
    pass


def _frontmatter_format(content: str) -> str:
    if not content.startswith("---"):
        return FORMAT_MARKDOWN
    end = content.find("\n---", 3)
    if end == -1:
        return FORMAT_MARKDOWN
    header = content[4:end]
    for line in header.splitlines():
        stripped = line.strip()
        if not stripped or stripped.startswith("#") or ":" not in stripped:
            continue
        key, val = stripped.split(":", 1)
        if key.strip() == "format":
            return val.strip() or FORMAT_MARKDOWN
    return FORMAT_MARKDOWN


def is_table_content(content: str) -> bool:
    return _frontmatter_format(content or "") == TABLE_FORMAT


def normalize_columns(columns) -> list:
    if not isinstance(columns, list) or not columns:
        raise TableDocError("table には最低 1 列の定義が必要です (columns)")
    seen = set()
    normalized = []
    for i, col in enumerate(columns):
        if not isinstance(col, dict):
            raise TableDocError(f"列定義 [{i}] は object である必要があります")
        key = str(col.get("key", "")).strip()
        if not key:
            raise TableDocError(f"列定義 [{i}] に 'key' が必要です")
        if key in seen:
            raise TableDocError(f"列 key が重複しています: {key!r}")
        seen.add(key)
        ctype = str(col.get("type", "text")).strip() or "text"
        out = {
            "key": key,
            "label": str(col.get("label", "") or key),
            "type": ctype,
        }
        for k, v in col.items():
            if k not in out:
                out[k] = v
        normalized.append(out)
    return normalized


def column_keys(table: dict) -> list:
    return [c["key"] for c in table.get("columns", [])]


def column_map(table: dict) -> dict:
    return {c["key"]: c for c in table.get("columns", [])}


_CELL_VALIDATOR = None


def set_cell_validator(fn) -> None:
    global _CELL_VALIDATOR
    _CELL_VALIDATOR = fn


def validate_cell(column: dict, value):
    if _CELL_VALIDATOR is not None:
        return _CELL_VALIDATOR(column, value)
    return value


def _check_cells(table: dict, cells: dict) -> dict:
    if not isinstance(cells, dict):
        raise TableDocError("cells は object である必要があります")
    cols = column_map(table)
    out = {}
    for key, value in cells.items():
        if key not in cols:
            raise TableDocError(f"未知の列です: {key!r} (定義済: {', '.join(cols) or '(なし)'})")
        out[key] = validate_cell(cols[key], value)
    return out


def new_table(columns) -> dict:
    return {"columns": normalize_columns(columns), "rows": []}


def active_rows(table: dict) -> list:
    return [r for r in table.get("rows", []) if not r.get("removed_at")]


def get_row(table: dict, row_id: str) -> dict:
    for row in table.get("rows", []):
        if row.get("id") == row_id:
            return row
    raise TableDocError(f"行が見つかりません: {row_id}")


def _next_row_id(table: dict) -> str:
    max_n = 0
    for row in table.get("rows", []):
        rid = str(row.get("id", ""))
        if rid.startswith("r") and rid[1:].isdigit():
            max_n = max(max_n, int(rid[1:]))
    return f"r{max_n + 1}"


def add_row(table: dict, cells: dict, *, actor: str, at: str,
            row_id: str | None = None) -> str:
    checked = _check_cells(table, cells)
    rid = row_id or _next_row_id(table)
    if any(r.get("id") == rid for r in table.get("rows", [])):
        raise TableDocError(f"行 id が重複しています: {rid}")
    table.setdefault("rows", []).append({
        "id": rid,
        "cells": checked,
        "history": [{
            "at": at,
            "actor": actor,
            "op": OP_ADD_ROW,
            "cells": dict(checked),
        }],
    })
    return rid


def set_cell(table: dict, row_id: str, key: str, value, *,
             actor: str, at: str) -> None:
    row = get_row(table, row_id)
    if row.get("removed_at"):
        raise TableDocError(f"削除済みの行は更新できません: {row_id}")
    cols = column_map(table)
    if key not in cols:
        raise TableDocError(f"未知の列です: {key!r} (定義済: {', '.join(cols) or '(なし)'})")
    new_value = validate_cell(cols[key], value)
    old_value = row.get("cells", {}).get(key)
    row.setdefault("cells", {})[key] = new_value
    row.setdefault("history", []).append({
        "at": at,
        "actor": actor,
        "op": OP_SET_CELL,
        "key": key,
        "old": old_value,
        "new": new_value,
    })


def rm_row(table: dict, row_id: str, *, actor: str, at: str) -> None:
    row = get_row(table, row_id)
    if row.get("removed_at"):
        raise TableDocError(f"既に削除済みの行です: {row_id}")
    row["removed_at"] = at
    row["removed_by"] = actor
    row.setdefault("history", []).append({
        "at": at,
        "actor": actor,
        "op": OP_RM_ROW,
    })


def build_table_block(table: dict) -> str:
    payload = {
        "columns": table.get("columns", []),
        "rows": table.get("rows", []),
    }
    body = json.dumps(payload, ensure_ascii=False, indent=2)
    return f"{_FENCE_OPEN}\n{body}\n{_FENCE_CLOSE}"


def serialize_table_body(title: str, table: dict) -> str:
    heading = f"# {title.strip()}" if title and title.strip() else "# (untitled)"
    return f"{heading}\n\n{build_table_block(table)}\n"


def _extract_block(content: str) -> str:
    lines = content.splitlines()
    start = None
    for i, line in enumerate(lines):
        if line.strip() == _FENCE_OPEN:
            start = i + 1
            break
    if start is None:
        raise TableDocError("beacon-table ブロックが本文に見つかりません")
    collected = []
    for line in lines[start:]:
        if line.strip() == _FENCE_CLOSE:
            return "\n".join(collected)
        collected.append(line)
    raise TableDocError("beacon-table ブロックが閉じられていません (``` が不足)")


def parse_table(content: str) -> dict:
    if not is_table_content(content):
        raise TableDocError("このドキュメントは format: table ではありません")
    raw = _extract_block(content)
    try:
        payload = json.loads(raw)
    except (ValueError, TypeError) as exc:
        raise TableDocError(f"beacon-table ペイロードが不正な JSON です: {exc}")
    if not isinstance(payload, dict):
        raise TableDocError("beacon-table ペイロードは object である必要があります")
    columns = normalize_columns(payload.get("columns"))
    rows = payload.get("rows", [])
    if not isinstance(rows, list):
        raise TableDocError("rows は list である必要があります")
    return {"columns": columns, "rows": rows}


def render_table(table: dict) -> str:
    cols = table.get("columns", [])
    if not cols:
        return "(空のテーブル)"
    header = "| " + " | ".join(c.get("label") or c["key"] for c in cols) + " |"
    sep = "| " + " | ".join("---" for _ in cols) + " |"
    lines = [header, sep]
    for row in active_rows(table):
        cells = row.get("cells", {})
        rendered = []
        for c in cols:
            val = cells.get(c["key"], "")
            rendered.append("" if val is None else str(val))
        lines.append("| " + " | ".join(rendered) + " |")
    return "\n".join(lines)
