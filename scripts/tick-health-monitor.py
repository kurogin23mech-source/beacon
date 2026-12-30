#!/usr/bin/env python3
from __future__ import annotations

import argparse
import datetime
import json
import os
import subprocess
import sys
import urllib.request
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parents[1] / "lib"))
import tick_health as th
import deploy_health as dh


def fetch_tick_health(prod_url: str, timeout: float = 8.0) -> tuple:
    url = prod_url.rstrip("/") + "/api/system/tick-health"
    try:
        with urllib.request.urlopen(url, timeout=timeout) as resp:
            if resp.status // 100 != 2:
                return (False, {})
            data = json.loads(resp.read().decode("utf-8"))
        return (True, data if isinstance(data, dict) else {})
    except Exception:
        return (False, {})


def fetch_live_sessions() -> list:
    try:
        out = subprocess.run(
            ["beacon", "bus", "directory", "--live", "--json"],
            capture_output=True, text=True, timeout=20,
        ).stdout.strip()
        data = json.loads(out) if out else []
        return data if isinstance(data, list) else []
    except Exception:
        return []


def send_alert_dm(recipient: dict, text: str) -> bool:
    if recipient.get("mode") != "session" or not recipient.get("session_id"):
        return False
    cmd = ["beacon", "bus", "send", "--channel", "dm",
           "--to", recipient["session_id"],
           "--payload", json.dumps({"text": text})]
    try:
        return subprocess.run(cmd, capture_output=True, text=True,
                              timeout=25).returncode == 0
    except Exception:
        return False


def _read_state(state_file: str) -> str:
    try:
        return Path(state_file).read_text(encoding="utf-8").strip()
    except Exception:
        return ""


def _write_state(state_file: str, key: str) -> None:
    try:
        p = Path(state_file)
        p.parent.mkdir(parents=True, exist_ok=True)
        p.write_text(key, encoding="utf-8")
    except Exception:
        pass


def decide_and_alert(
    *,
    reachable: bool,
    payload: dict,
    now: datetime.datetime,
    prod_url: str,
    owner_user_id: str,
    live_sessions: list,
    last_alerted_key: str,
    send,
    stale_after_seconds: int = th.DEFAULT_STALE_AFTER_SECONDS,
) -> dict:
    if reachable:
        uptime = payload.get("uptime_seconds")
        health = th.evaluate_tick_health(
            str(payload.get("last_tick_at", "")), now,
            stale_after_seconds=stale_after_seconds,
            uptime_seconds=uptime if isinstance(uptime, (int, float)) else None,
        )
    else:
        health = {"status": "unreachable", "seconds_since": None,
                  "last_tick_at": "", "stale_after_seconds": stale_after_seconds}

    _report = payload.get("last_tick_report") if reachable else None
    sources = th.evaluate_scheduled_sources(
        payload.get("scheduled_sources") if reachable else None,
        fire_summary=(_report or {}).get("scheduled_by_source")
        if isinstance(_report, dict) else None,
    )

    verdict = {"reachable": reachable, "health": health,
               "sources": sources, "alerted": False}

    if not th.should_alert(health, reachable, sources):
        return verdict

    dedup_key = th.alert_dedup_key(reachable, health, sources)
    if last_alerted_key == dedup_key:
        verdict["dedup"] = True
        verdict["dedup_key"] = dedup_key
        return verdict

    recipient = dh.resolve_alert_recipient(live_sessions, "", owner_user_id)
    text = th.format_alert_message(reachable, health, prod_url, sources)
    verdict["recipient"] = recipient
    verdict["dedup_key"] = dedup_key
    verdict["sent"] = bool(send(recipient, text))
    verdict["alerted"] = verdict["sent"]
    return verdict


def main(argv=None) -> int:
    ap = argparse.ArgumentParser()
    ap.add_argument("--prod-url", default=os.environ.get(
        "BEACON_PROD_URL", "https://beacon-ai.dev"))
    ap.add_argument("--owner-user-id", default=os.environ.get(
        "BEACON_OWNER_USER_ID", ""))
    ap.add_argument("--stale-after-seconds", type=int, default=int(
        os.environ.get("BEACON_TICK_STALE_SECONDS",
                       str(th.DEFAULT_STALE_AFTER_SECONDS))))
    ap.add_argument("--state-file", default=os.environ.get(
        "BEACON_TICK_STATE_FILE", ".beacon/.tick-health-alerted"))
    args = ap.parse_args(argv)

    reachable, payload = fetch_tick_health(args.prod_url)
    live = fetch_live_sessions()
    last = _read_state(args.state_file)
    now = datetime.datetime.now(datetime.timezone.utc)

    verdict = decide_and_alert(
        reachable=reachable, payload=payload, now=now,
        prod_url=args.prod_url, owner_user_id=args.owner_user_id,
        live_sessions=live, last_alerted_key=last, send=send_alert_dm,
        stale_after_seconds=args.stale_after_seconds,
    )
    if verdict.get("alerted"):
        _write_state(args.state_file, verdict.get("dedup_key", ""))

    print(json.dumps(verdict, ensure_ascii=False))
    _faulty = (verdict.get("health", {}).get("status") in ("stale", "unreachable")
               or verdict.get("sources", {}).get("status") == "missing")
    if _faulty and verdict.get("sent") is False and not verdict.get("dedup"):
        return 2
    return 0


if __name__ == "__main__":
    sys.exit(main())
