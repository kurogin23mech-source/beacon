import json
import re


def fake_rows(n: int, *, sk_prefix: str = "ev", **fields):
    out = []
    for i in range(n):
        payload = {"seq": i}
        payload.update({k: (v(i) if callable(v) else v) for k, v in fields.items()})
        out.append({"sk": f"{sk_prefix}-{i:08d}", "pk": "p1",
                    "data": json.dumps(payload, ensure_ascii=False)})
    return out


_LIMIT_RE = re.compile(r"\bLIMIT\s+(%s|\d+)", re.IGNORECASE)


class _Cursor:
    def __init__(self, table_rows, stat):
        self._table = table_rows
        self._stat = stat
        self._result = []

    def __enter__(self):
        return self

    def __exit__(self, *_a):
        return False

    def execute(self, sql, params=()):
        self._stat["queries"].append(sql)
        m = _LIMIT_RE.search(sql)
        n = None
        if m:
            tok = m.group(1)
            if tok == "%s":
                n = int(params[-1]) if params else None
            else:
                n = int(tok)
        self._result = self._table if n is None else self._table[:n]
        self._stat["rows_into_python"] += len(self._result)

    def fetchall(self):
        return list(self._result)

    def fetchone(self):
        return self._result[0] if self._result else None


class _Conn:
    def __init__(self, cursor):
        self._c = cursor

    def cursor(self):
        return self._c


def measure_rows_into_python(monkeypatch, mysql_module, call, *, table_rows):
    stat = {"rows_into_python": 0, "queries": []}
    monkeypatch.setattr(mysql_module, "_conn", lambda: _Conn(_Cursor(table_rows, stat)))
    result = call()
    return result, stat
