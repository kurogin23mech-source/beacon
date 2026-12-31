from __future__ import annotations

import datetime
import re

from table_doc import TableDocError

TEXT = "text"
NUMBER = "number"
DATE = "date"
BOOL = "bool"
REF = "ref"
ENUM = "enum"
VALID_COLUMN_TYPES = (TEXT, NUMBER, DATE, BOOL, REF, ENUM)

_REF_RE = re.compile(r"^[A-Za-z][A-Za-z0-9]*-[A-Za-z0-9_]+$")

_TRUE_STRINGS = {"true", "1", "yes", "y"}
_FALSE_STRINGS = {"false", "0", "no", "n"}


def _is_empty(value) -> bool:
    return value is None or (isinstance(value, str) and value.strip() == "")


def _check_number(column, value):
    if isinstance(value, bool):
        raise TableDocError(f"列 '{column['key']}' は number 型です: 真偽値は不可")
    if isinstance(value, (int, float)):
        return value
    if isinstance(value, str):
        text = value.strip()
        try:
            return int(text)
        except ValueError:
            pass
        try:
            return float(text)
        except ValueError:
            pass
    raise TableDocError(f"列 '{column['key']}' は number 型です: 数値でない値 {value!r}")


def _check_date(column, value):
    if not isinstance(value, str):
        raise TableDocError(f"列 '{column['key']}' は date 型です: YYYY-MM-DD 文字列が必要 ({value!r})")
    text = value.strip()
    try:
        datetime.date.fromisoformat(text)
    except ValueError:
        raise TableDocError(
            f"列 '{column['key']}' は date 型です: YYYY-MM-DD 形式の実在日付が必要 ({value!r})")
    return text


def _check_bool(column, value):
    if isinstance(value, bool):
        return value
    if isinstance(value, int) and value in (0, 1):
        return bool(value)
    if isinstance(value, str):
        low = value.strip().lower()
        if low in _TRUE_STRINGS:
            return True
        if low in _FALSE_STRINGS:
            return False
    raise TableDocError(f"列 '{column['key']}' は bool 型です: 真偽に解釈できない値 {value!r}")


def _check_enum(column, value):
    allowed = column.get("values")
    if not isinstance(allowed, list) or not allowed:
        raise TableDocError(
            f"enum 列 '{column['key']}' に許可値集合 (values) が定義されていません")
    allowed_str = [str(a) for a in allowed]
    if str(value) not in allowed_str:
        raise TableDocError(
            f"列 '{column['key']}' は enum 型です: 許可値 {allowed_str} 以外の {value!r}")
    return value


def _check_ref(column, value):
    if not isinstance(value, str) or not _REF_RE.match(value.strip()):
        raise TableDocError(
            f"列 '{column['key']}' は ref 型です: '<prefix>-<id>' 形式の参照 id が必要 ({value!r})")
    ref = value.strip()
    expected = column.get("ref")
    if expected:
        prefix = ref.split("-", 1)[0]
        if prefix != str(expected):
            raise TableDocError(
                f"列 '{column['key']}' は {expected}-* を参照します: prefix 不一致の {value!r}")
    return ref


_CHECKERS = {
    NUMBER: _check_number,
    DATE: _check_date,
    BOOL: _check_bool,
    ENUM: _check_enum,
    REF: _check_ref,
}


def validate_value(column: dict, value):
    if _is_empty(value):
        return value
    ctype = (column.get("type") or TEXT).strip() or TEXT
    checker = _CHECKERS.get(ctype)
    if checker is None:
        return value if isinstance(value, str) else str(value)
    return checker(column, value)


def validate_column_types(columns) -> None:
    for col in columns:
        ctype = (col.get("type") or TEXT).strip() or TEXT
        if ctype not in VALID_COLUMN_TYPES:
            raise TableDocError(
                f"列 '{col.get('key')}' の type '{ctype}' は未知です "
                f"(有効: {' / '.join(VALID_COLUMN_TYPES)})")
        if ctype == ENUM:
            allowed = col.get("values")
            if not isinstance(allowed, list) or not allowed:
                raise TableDocError(
                    f"enum 列 '{col.get('key')}' には values (許可値集合) が必要です")


def install() -> None:
    import table_doc
    table_doc.set_cell_validator(validate_value)


def uninstall() -> None:
    import table_doc
    table_doc.set_cell_validator(None)
