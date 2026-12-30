from __future__ import annotations

import json
import os
import time
from datetime import datetime, timezone
from pathlib import Path

import bus_protocol as bp


INBOX_DIR_REL = Path(".beacon") / "codex" / "inbox"


def _now_iso() -> str:
    return datetime.now(timezone.utc).strftime("%Y-%m-%dT%H:%M:%SZ")


def heartbeat_to_server(
    api,
    *,
    project_id: str,
    session_id: str,
    actor: dict,
    poll_interval_ms: int = 2000,
    shutdown: bool = False,
    cwd: str = "",
) -> bool:
    body = bp.heartbeat_body(
        _now_iso(),
        poll_interval_ms=poll_interval_ms,
        shutdown=shutdown,
        transport={"ws_state": bp.WS_STATE_POLL_ONLY, "effective_poll_ms": int(poll_interval_ms)},
    )
    if actor:
        body["actor"] = actor
        kind = str(actor.get("agent_kind") or "").strip()
        if kind:
            body["agent"] = {"kind": kind}
        cwd = str(cwd or "").strip()
        if cwd:
            body["cwd"] = cwd
    try:
        api.put(bp.heartbeat_path(project_id, session_id), body)
        return True
    except Exception:
        return False


def inbox_dir(cwd: str = "") -> Path:
    return (Path(cwd) if cwd else Path.cwd()) / INBOX_DIR_REL


def persist_inbox_event(event: dict, cwd: str = "") -> Path | None:
    event_id = (event or {}).get("event_id", "")
    if not event_id:
        return None
    target = inbox_dir(cwd) / f"{event_id}.json"
    target.parent.mkdir(parents=True, exist_ok=True)
    with target.open("w", encoding="utf-8") as f:
        json.dump(event, f, ensure_ascii=False, indent=2)
    return target


def ack_event(api, *, project_id: str, event_id: str, stage: str,
              recipient_session_id: str) -> bool:
    if not event_id:
        return False
    try:
        body = bp.ack_body(stage, recipient_session_id)
    except ValueError:
        return False
    try:
        api.post(bp.ack_path(project_id, event_id), body)
        return True
    except Exception as exc:
        import sys as _sys
        _sys.stderr.write(
            f"beacon-bus: ack {stage} for {event_id} failed "
            f"({type(exc).__name__}): {exc}\n"
        )
        _sys.stderr.flush()
        return False


def should_persist_kept(*, has_app_server: bool, armed: bool) -> bool:
    return (not has_app_server) or (not armed)


def merge_allowed_channels(cwd: str = "", *,
                           base: tuple = bp.DEFAULT_ALLOWED_CHANNELS,
                           environ: "dict | None" = None) -> tuple:
    environ = os.environ if environ is None else environ
    merged = list(base)

    def _add(items) -> None:
        for it in items:
            ch = str(it).strip()
            if ch and ch not in merged:
                merged.append(ch)

    env_raw = str(environ.get("BEACON_CHANNEL_ALLOWLIST", "") or "")
    if env_raw:
        _add(env_raw.split(","))

    if cwd:
        pj = Path(cwd) / ".beacon" / "project.json"
        try:
            data = json.loads(pj.read_text(encoding="utf-8"))
            raw = data.get("bus_auto_execute_channels")
            if isinstance(raw, list):
                _add(raw)
        except Exception:
            pass

    return tuple(merged)


def poll_inbox_once(
    api,
    *,
    project_id: str,
    session_id: str,
    since: str,
    cwd: str = "",
    allowed_channels: tuple = bp.DEFAULT_ALLOWED_CHANNELS,
    on_kept_event=None,
    persist_kept: bool = True,
) -> tuple:
    url = bp.poll_unread_path(project_id, session_id, since)
    try:
        events = api.get(url)
    except Exception:
        return (since, 0)
    if not isinstance(events, list):
        return (since, 0)

    config = bp.FilterConfig(
        our_session_id=session_id,
        allowed_channels=allowed_channels,
        watermark=since,
    )

    latest_seen = since
    persisted = 0
    for evt in events:
        if not isinstance(evt, dict):
            continue
        created_at = str(evt.get("created_at") or "")
        verdict = bp.filter_event(evt, config)
        if verdict == bp.FILTER_DROP_WATERMARK:
            continue
        ack_event(
            api,
            project_id=project_id,
            event_id=str(evt.get("event_id") or ""),
            stage=bp.ACK_STAGE_DELIVERED,
            recipient_session_id=session_id,
        )
        if verdict != bp.FILTER_KEEP:
            continue
        if str(evt.get("channel") or "") == bp.STOP_SIGNAL_CHANNEL:
            path = persist_inbox_event(evt, cwd=cwd)
            if path is not None:
                persisted += 1
            if created_at > latest_seen:
                latest_seen = created_at
            continue
        if persist_kept:
            path = persist_inbox_event(evt, cwd=cwd)
            if path is not None:
                persisted += 1
                if on_kept_event is not None:
                    try:
                        on_kept_event(evt)
                    except Exception:
                        pass
        elif on_kept_event is not None:
            try:
                on_kept_event(evt)
            except Exception:
                path = persist_inbox_event(evt, cwd=cwd)
                if path is not None:
                    persisted += 1
        if created_at > latest_seen:
            latest_seen = created_at
    return (latest_seen, persisted)


def list_inbox_events(cwd: str = "") -> list:
    d = inbox_dir(cwd)
    if not d.is_dir():
        return []
    out = []
    for path in sorted(d.glob("*.json")):
        try:
            with path.open("r", encoding="utf-8") as f:
                out.append({"path": str(path), "event": json.load(f)})
        except (OSError, json.JSONDecodeError):
            continue
    return out


def archive_inbox_event(
    path: str,
    cwd: str = "",
    *,
    api=None,
    project_id: str = "",
    recipient_session_id: str = "",
) -> Path | None:
    src = Path(path)
    if not src.is_file():
        return None
    dest_dir = inbox_dir(cwd) / ".read"
    dest_dir.mkdir(parents=True, exist_ok=True)
    dest = dest_dir / src.name
    if dest.exists():
        suffix = f".{int(time.time() * 1000)}"
        dest = dest.with_suffix(dest.suffix + suffix)
    try:
        src.rename(dest)
    except OSError:
        return None

    if api is not None and project_id and recipient_session_id:
        event_id = Path(path).stem
        if event_id:
            ack_event(
                api,
                project_id=project_id,
                event_id=event_id,
                stage=bp.ACK_STAGE_OPENED,
                recipient_session_id=recipient_session_id,
            )
    return dest


def build_dm_reply_args(
    *,
    event: dict,
    agent_text: str,
    beacon_bin: str = "beacon",
) -> list[str] | None:
    text = (agent_text or "").strip()
    if not text:
        return None
    event_id = str((event or {}).get("event_id") or "").strip()
    sender_sid = str((event or {}).get("sender_session_id") or "").strip()
    if not event_id or not sender_sid:
        return None
    payload = json.dumps({"text": text}, ensure_ascii=False)
    return [
        beacon_bin,
        "bus",
        "send",
        "--channel",
        "dm",
        "--to",
        sender_sid,
        "--in-reply-to",
        event_id,
        "--payload",
        payload,
        "--json",
    ]


def _default_run_reply(argv, *, sender_session_id: str):
    import subprocess

    env = {**os.environ, "BEACON_BUS_SENDER": sender_session_id}
    return subprocess.run(
        argv, env=env, capture_output=True, text=True, timeout=15
    )


def dispatch_kept_event(
    evt,
    *,
    app_server_client,
    agent_text_fn,
    ack_fn,
    armed: bool,
    sender_session_id: str,
    beacon_bin: str = "beacon",
    run_reply=None,
    log=None,
) -> dict:
    if log is None:
        def log(_msg, *, err=False):
            return None
    if run_reply is None:
        run_reply = _default_run_reply

    event_id = str((evt or {}).get("event_id") or "")

    rsp = app_server_client.dispatch_dm_and_wait(
        evt, on_dispatched=lambda: ack_fn(event_id)
    )
    agent_text = agent_text_fn((rsp or {}).get("_notifications") or [])

    result = {
        "agent_text": agent_text,
        "acked": True,
        "replied": False,
        "reply_argv": None,
        "reason": "",
    }

    if not armed:
        result["reason"] = "not-armed"
        return result

    reply_argv = build_dm_reply_args(
        event=evt, agent_text=agent_text, beacon_bin=beacon_bin,
    )
    result["reply_argv"] = reply_argv
    if reply_argv is None:
        result["reason"] = "reply-skipped-empty-or-unaddressable"
        log(
            f"codex-receive-loop: armed reply skipped event={event_id} "
            "(= empty agent_text or missing event_id / sender_session_id)"
        )
        return result

    try:
        proc = run_reply(reply_argv, sender_session_id=sender_session_id)
    except Exception as exc:
        result["reason"] = f"reply-exception:{exc}"
        log(
            f"codex-receive-loop: armed reply exception event={event_id}: {exc}",
            err=True,
        )
        return result

    rc = getattr(proc, "returncode", 1)
    if rc == 0:
        result["replied"] = True
        result["reason"] = "replied"
        log(
            f"codex-receive-loop: armed reply sent event={event_id} "
            f"to={(evt or {}).get('sender_session_id')} (= in_reply_to)"
        )
    else:
        stderr_preview = (
            (getattr(proc, "stderr", "") or "").strip().replace("\n", " ")[:240]
        )
        result["reason"] = f"reply-failed-rc-{rc}"
        log(
            f"codex-receive-loop: armed reply failed event={event_id} "
            f"rc={rc} stderr={stderr_preview!r}",
            err=True,
        )
    return result


__all__ = [
    "ack_event",
    "archive_inbox_event",
    "build_dm_reply_args",
    "dispatch_kept_event",
    "heartbeat_to_server",
    "inbox_dir",
    "list_inbox_events",
    "persist_inbox_event",
    "poll_inbox_once",
]
