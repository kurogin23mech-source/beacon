from __future__ import annotations

import re

_DAY_OR_COARSER = {"", "daily", "weekdays", "weekly", "monthly"}

_MIN_RE = re.compile(r"^(\d+)\s*(?:m|min|mins|minute|minutes)$")
_SEC_RE = re.compile(r"^(\d+)\s*(?:s|sec|secs|second|seconds)$")


def period_key(frequency: str, now) -> str:
    date_str = now.strftime("%Y-%m-%d")
    freq = (frequency or "").strip().lower()

    if freq in _DAY_OR_COARSER:
        return date_str

    if freq == "hourly":
        return now.strftime("%Y-%m-%dT%H")

    m = _MIN_RE.match(freq)
    if m:
        n = int(m.group(1))
        if n > 0:
            bucket = (now.hour * 60 + now.minute) // n
            return f"{date_str}-m{n}-{bucket}"

    s = _SEC_RE.match(freq)
    if s:
        n = int(s.group(1))
        if n > 0:
            secs = now.hour * 3600 + now.minute * 60 + now.second
            bucket = secs // n
            return f"{date_str}-s{n}-{bucket}"

    return date_str
