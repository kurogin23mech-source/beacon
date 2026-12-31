from __future__ import annotations

import datetime
import re
from typing import Optional, Tuple

IN_WINDOW = "in_window"
OUT_OF_WINDOW = "out_of_window"
UNDATED = "undated"

_END_OF_DAY = "~"

_DATE_ONLY = re.compile(r"^\d{4}-\d{2}-\d{2}$")


def is_calendar_date(value: str) -> bool:
    value = (value or "").strip()
    if not _DATE_ONLY.match(value):
        return False
    try:
        datetime.date(int(value[0:4]), int(value[5:7]), int(value[8:10]))
    except ValueError:
        return False
    return True

CREATION_STAMPS = ("created_at", "date", "pushed_at")

MOVEMENT_STAMPS = ("done_at", "created_at", "date", "pushed_at",
                   "deployed_at", "updated_at", "approved_at")

RETRO_ENTRY_STAMPS = ("created_at", "date")


def stamps_of(record, fields) -> list:
    out = []
    for f in fields or ():
        v = record.get(f) if isinstance(record, dict) else None
        if isinstance(v, str) and v.strip():
            out.append(v.strip())
    return out



def normalize_bound(value: str, *, end: bool) -> str:
    value = (value or "").strip()
    if not value:
        return ""
    if end and _DATE_ONLY.match(value):
        return value + _END_OF_DAY
    return value


def validate_range(from_date: str, to_date: str, *,
                   lower_flag: str = "--from",
                   upper_flag: str = "--to") -> str:
    lo, hi = (from_date or "").strip(), (to_date or "").strip()
    for value, flag in ((lo, lower_flag), (hi, upper_flag)):
        if value and _DATE_ONLY.match(value) and not is_calendar_date(value):
            return f"{flag} {value} is not a real calendar date."
    if lo and hi and lo > hi:
        return f"{lower_flag} {lo} is after {upper_flag} {hi}."
    return ""


def classify(value: str, from_date: str = "", to_date: str = "") -> str:
    has_window = bool((from_date or "").strip() or (to_date or "").strip())
    value = (value or "").strip()
    if not has_window:
        return IN_WINDOW
    if not value:
        return UNDATED
    lower = normalize_bound(from_date, end=False)
    upper = normalize_bound(to_date, end=True)
    if lower and value < lower:
        return OUT_OF_WINDOW
    if upper and value > upper:
        return OUT_OF_WINDOW
    return IN_WINDOW


def classify_any(values, from_date: str = "", to_date: str = "") -> str:
    verdicts = [classify(v, from_date, to_date) for v in (values or [])]
    if not verdicts:
        return classify("", from_date, to_date)
    if IN_WINDOW in verdicts:
        return IN_WINDOW
    if OUT_OF_WINDOW in verdicts:
        return OUT_OF_WINDOW
    return UNDATED


def latest_in_window(values, from_date: str = "", to_date: str = "") -> str:
    inside = [
        (v or "").strip()
        for v in (values or [])
        if (v or "").strip() and classify(v, from_date, to_date) == IN_WINDOW
    ]
    return max(inside) if inside else ""


_RELATIVE = re.compile(r"^(\d+)\s*([dwhm])$", re.I)

SINCE_FORMS = (
    "today", "yesterday", "this-week", "last-week", "this-month",
    "<N>d (N days back, e.g. 3d)", "<N>w (N weeks back)", "<N>h (N hours back)",
    "<N>m (N months back)", "YYYY-MM-DD (that day)",
    "YYYY-MM-DD..YYYY-MM-DD (explicit range)",
)


def parse_since(spec: str, *, today: Optional[datetime.date] = None) -> Tuple[str, str]:
    raw = (spec or "").strip().lower()
    if not raw:
        raise ValueError("empty period spec")
    base = today or datetime.date.today()

    def _d(day: datetime.date) -> str:
        return day.isoformat()

    if raw in ("today", "今日"):
        return _d(base), _d(base)
    if raw in ("yesterday", "昨日"):
        y = base - datetime.timedelta(days=1)
        return _d(y), _d(y)
    if raw in ("this-week", "week", "今週"):
        start = base - datetime.timedelta(days=base.weekday())
        return _d(start), _d(base)
    if raw in ("last-week", "先週"):
        this_start = base - datetime.timedelta(days=base.weekday())
        last_start = this_start - datetime.timedelta(days=7)
        return _d(last_start), _d(this_start - datetime.timedelta(days=1))
    if raw in ("this-month", "month", "今月"):
        return _d(base.replace(day=1)), _d(base)

    if ".." in raw:
        lo, _, hi = raw.partition("..")
        lo, hi = lo.strip(), hi.strip()
        if is_calendar_date(lo) and is_calendar_date(hi):
            if lo > hi:
                raise ValueError(f"period start {lo} is after end {hi}")
            return lo, hi
        raise ValueError(f"unparseable range {spec!r}; expected YYYY-MM-DD..YYYY-MM-DD")

    if _DATE_ONLY.match(raw):
        if not is_calendar_date(raw):
            raise ValueError(
                f"{raw!r} is not a real calendar date "
                f"(month 1-12, and a day that exists in that month)")
        return raw, raw

    m = _RELATIVE.match(raw)
    if m:
        n = int(m.group(1))
        if n < 1:
            raise ValueError(f"period length must be at least 1 (got {spec!r})")
        unit = m.group(2).lower()
        if unit == "d":
            return _d(base - datetime.timedelta(days=n - 1)), _d(base)
        if unit == "w":
            return _d(base - datetime.timedelta(weeks=n)), _d(base)
        if unit == "h":
            now = datetime.datetime.now()
            lo = now - datetime.timedelta(hours=n)
            return lo.replace(microsecond=0).isoformat(), _d(base)
        if unit == "m":
            month_index = (base.year * 12 + base.month - 1) - n
            year, month = divmod(month_index, 12)
            return _d(datetime.date(year, month + 1, 1)), _d(base)

    raise ValueError(
        f"unparseable period {spec!r}. Accepted: " + "; ".join(SINCE_FORMS)
    )


def is_duration_spec(spec: str) -> bool:
    return bool(_RELATIVE.match((spec or "").strip().lower()))


def undated_block(tally) -> dict:
    tally = tally or {}
    return {"excluded": sum(tally.values()),
            "by_type": dict(sorted(tally.items()))}


__all__ = [
    "IN_WINDOW", "OUT_OF_WINDOW", "UNDATED", "SINCE_FORMS",
    "CREATION_STAMPS", "MOVEMENT_STAMPS", "RETRO_ENTRY_STAMPS", "stamps_of",
    "classify", "classify_any", "latest_in_window", "validate_range",
    "normalize_bound", "parse_since", "is_calendar_date", "is_duration_spec",
    "undated_block",
]
