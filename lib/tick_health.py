from __future__ import annotations

import datetime
from typing import Optional


DEFAULT_STALE_AFTER_SECONDS = 600

DEFAULT_NEVER_GRACE_SECONDS = 300


def _parse_iso(value: str) -> Optional[datetime.datetime]:
    if not value:
        return None
    cleaned = value.replace("Z", "+00:00")
    try:
        dt = datetime.datetime.fromisoformat(cleaned)
    except (ValueError, TypeError):
        return None
    if dt.tzinfo is None:
        dt = dt.replace(tzinfo=datetime.timezone.utc)
    return dt


def evaluate_tick_health(
    last_tick_at: str,
    now: datetime.datetime,
    stale_after_seconds: int = DEFAULT_STALE_AFTER_SECONDS,
    uptime_seconds: Optional[float] = None,
    never_grace_seconds: int = DEFAULT_NEVER_GRACE_SECONDS,
) -> dict:
    parsed = _parse_iso(last_tick_at)
    if parsed is None:
        overdue = (
            uptime_seconds is not None
            and never_grace_seconds is not None
            and uptime_seconds > never_grace_seconds
        )
        return {
            "status": "stale" if overdue else "never",
            "seconds_since": None,
            "last_tick_at": "",
            "stale_after_seconds": stale_after_seconds,
            "never_grace_seconds": never_grace_seconds,
            "uptime_seconds": uptime_seconds,
            "detail": (
                "reachable but never ticked and past the grace window "
                "(driver not installed / dead)"
                if overdue else "never ticked yet (within boot grace window)"
            ),
        }
    seconds_since = (now - parsed).total_seconds()
    status = "stale" if seconds_since > stale_after_seconds else "ok"
    return {
        "status": status,
        "seconds_since": seconds_since,
        "last_tick_at": parsed.strftime("%Y-%m-%dT%H:%M:%S.%fZ"),
        "stale_after_seconds": stale_after_seconds,
        "uptime_seconds": uptime_seconds,
        "detail": "",
    }


REQUIRED_SCHEDULED_SOURCES = ("operation", "deadline")

UNATTRIBUTED_SOURCE = "unattributed"


def summarize_scheduled_fires(report, source_names=()) -> dict:
    summary = {name: {"fired": 0, "skipped": 0, "error": 0, "total": 0}
               for name in (source_names or ())}
    for entry in (report or []):
        if not isinstance(entry, dict):
            continue
        name = str(entry.get("source") or UNATTRIBUTED_SOURCE)
        bucket = summary.setdefault(
            name, {"fired": 0, "skipped": 0, "error": 0, "total": 0})
        bucket["total"] += 1
        if entry.get("error"):
            bucket["error"] += 1
        elif entry.get("fired"):
            bucket["fired"] += 1
        else:
            bucket["skipped"] += 1
    return summary


def failing_scheduled_sources(fire_summary, required_sources) -> list:
    if not isinstance(fire_summary, dict):
        return []
    failing = []
    for name in tuple(required_sources or ()):
        bucket = fire_summary.get(name)
        if not isinstance(bucket, dict):
            continue
        try:
            errors = int(bucket.get("error") or 0)
            fired = int(bucket.get("fired") or 0)
        except (TypeError, ValueError):
            continue
        if errors > 0 and fired == 0:
            failing.append(name)
    return failing


def evaluate_scheduled_sources(
    reported_sources,
    required_sources=REQUIRED_SCHEDULED_SOURCES,
    fire_summary=None,
) -> dict:
    required = tuple(required_sources or ())
    if reported_sources is None:
        return {"status": "unknown", "reported": None, "missing": [],
                "failing": [],
                "detail": "server does not report scheduled_sources "
                          "(deployment predates ms-185 e-7066)"}
    if not isinstance(reported_sources, (list, tuple, set)):
        return {"status": "unknown", "reported": None, "missing": [],
                "failing": [],
                "detail": "scheduled_sources is not a list"}
    reported = [str(x) for x in reported_sources]
    missing = [name for name in required if name not in reported]
    if missing:
        return {
            "status": "missing", "reported": reported, "missing": missing,
            "failing": [],
            "detail": ("required scheduled source(s) no longer driven by the "
                       "tick: " + ", ".join(missing)),
        }
    failing = failing_scheduled_sources(fire_summary, required)
    if failing:
        return {
            "status": "failing", "reported": reported, "missing": [],
            "failing": failing,
            "detail": ("required scheduled source(s) ran but failed every "
                       "attempt on the last tick: " + ", ".join(failing)),
        }
    return {"status": "ok", "reported": reported, "missing": [],
            "failing": [], "detail": ""}


def should_alert(health: dict, reachable: bool, sources: Optional[dict] = None) -> bool:
    if not reachable:
        return True
    if health.get("status") == "stale":
        return True
    return bool(sources) and sources.get("status") in ("missing", "failing")


def alert_dedup_key(reachable: bool, health: dict,
                    sources: Optional[dict] = None) -> str:
    if not reachable:
        return "unreachable"
    if health.get("status") == "stale":
        return f"stale:{health.get('status', '')}"
    if sources and sources.get("status") == "missing":
        return "missing-sources:" + ",".join(sorted(sources.get("missing") or []))
    if sources and sources.get("status") == "failing":
        return "failing-sources:" + ",".join(sorted(sources.get("failing") or []))
    return f"stale:{health.get('status', '')}"


def format_alert_message(reachable: bool, health: dict, prod_url: str,
                         sources: Optional[dict] = None) -> str:
    if not reachable:
        return (
            f"⚠ 本番の定期ティックが確認できません ({prod_url}/api/system/"
            f"tick-health が unreachable)。Operation の自律発火と締切リマインドが "
            f"止まっている恐れ。beacon-tick.timer / beacon-api.service を確認して "
            f"ください。"
        )
    if not health.get("last_tick_at"):
        up = health.get("uptime_seconds")
        up_min = f"{up / 60:.0f}分" if isinstance(up, (int, float)) else "?"
        return (
            f"⚠ 本番の定期ティックが一度も発火していません (server 起動から "
            f"{up_min} 経過、tick 0 回)。beacon-tick.timer が未設置 / 停止の "
            f"恐れ (= VPS 移行で driver を配線し忘れた形)。Operation の自律発火と "
            f"締切リマインドが駆動されていません。"
            f"{prod_url}/api/system/tick-health を確認してください。"
        )
    if health.get("status") != "stale" and sources and sources.get("status") == "missing":
        missing = ", ".join(sources.get("missing") or [])
        reported = ", ".join(sources.get("reported") or []) or "(なし)"
        return (
            f"⚠ 本番の定期ティックは動いていますが、相乗りしている定期発火の "
            f"source が欠けています (欠落: {missing} / 報告された source: "
            f"{reported})。該当する自律 (operation=Operation の発火 / "
            f"deadline=締切リマインド) が無音で止まっています。"
            f"{prod_url}/api/system/tick-health を確認してください。"
        )
    if health.get("status") != "stale" and sources and sources.get("status") == "failing":
        failing = ", ".join(sources.get("failing") or [])
        return (
            f"⚠ 本番の定期ティックは動いていますが、相乗りしている定期発火の "
            f"source が直前のティックで全試行失敗しています (失敗: {failing})。"
            f"該当する自律 (operation=Operation の発火 / deadline=締切リマインド) "
            f"は呼ばれてはいるものの 1 件も成功していません。"
            f"{prod_url}/api/system/tick-health の last_tick_report."
            f"scheduled_by_source に source ごとの内訳があります。"
            f"driver (beacon-tick.timer) ではなく発火側の例外を確認してください。"
        )
    secs = health.get("seconds_since")
    mins = f"{secs / 60:.0f}分" if isinstance(secs, (int, float)) else "?"
    return (
        f"⚠ 本番の定期ティックが {mins} 停止しています "
        f"(last_tick_at={health.get('last_tick_at') or 'never'}、閾値 "
        f"{health.get('stale_after_seconds')}s)。beacon-tick.timer が停止 or "
        f"beacon-api が unresponsive の恐れ。Operation の自律発火と締切リマインドが "
        f"駆動されていません。"
    )
