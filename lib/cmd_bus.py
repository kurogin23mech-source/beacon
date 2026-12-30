#!/usr/bin/env python3
import json
import os
import sys
import time
import urllib.parse
from typing import Callable, Optional

from commands_shared import (
    load_project,
    save_project,
    _resolve_session_id,
    _resolve_bus_project_id,
    _resolve_creator_identity,
    _get_api_client,
    _is_cloud_mode,
    _read_bus_budget,
    _write_bus_budget,
    _get_bus_budget_path,
    _bus_auto_execute_channels,
    _resolve_recipient_live,
    _make_notice,
    _read_bus_sent_log,
    _bus_dedup_window_seconds,
    _bus_send_fingerprint,
    _bus_find_recent_send,
    _bus_recent_send_record,
    dm_sent_rows,
)
import working_target


def _bus_resolve_recipient(default_fallback: str = "") -> str:
    rid = os.environ.get("BEACON_BUS_RECIPIENT", "").strip()
    if rid:
        return rid
    sid = _resolve_session_id()
    if sid:
        return sid
    if default_fallback:
        return default_fallback
    print(
        "bus: no recipient_id. Pass --recipient <id> or run inside a session.",
        file=sys.stderr,
    )
    sys.exit(1)


def _bus_budget_consume_one() -> tuple[bool, dict]:
    b = _read_bus_budget()
    if b is None:
        return True, {"total": 0, "used": 0, "armed": False}
    total = int(b.get("total", 0))
    used = int(b.get("used", 0))
    if total <= 0:
        return True, {**b, "armed": False}
    if used >= total:
        return False, {**b, "armed": True}
    b["used"] = used + 1
    _write_bus_budget(b)
    return True, {**b, "armed": True}


def _bus_channel_missing_reason(cwd: str) -> Optional[str]:
    mcp_path = os.path.join(cwd, ".mcp.json")
    if not os.path.exists(mcp_path):
        return "この cwd に .mcp.json がありません"
    try:
        with open(mcp_path, "r", encoding="utf-8") as f:
            servers = (json.load(f) or {}).get("mcpServers") or {}
    except (OSError, json.JSONDecodeError):
        return ".mcp.json が読めません (壊れている可能性)"
    if not isinstance(servers, dict) or "beacon-bus" not in servers:
        return ".mcp.json に beacon-bus エントリがありません"
    return None


def _bus_is_armed() -> bool:
    b = _read_bus_budget()
    return b is not None and int(b.get("total", 0)) > 0


def _bus_budget_refund_one() -> bool:
    b = _read_bus_budget()
    if b is None:
        return False
    total = int(b.get("total", 0))
    used = int(b.get("used", 0))
    if total <= 0 or used <= 0:
        return False
    b["used"] = used - 1
    _write_bus_budget(b)
    return True


def cmd_bus_budget_grant():
    if os.environ.get("BEACON_OPERATION_AUTO_EXECUTE", "") == "1" or \
       os.environ.get("BEACON_OPERATION_ENVELOPE_ID", "").strip():
        print(
            "Error: bus budget grant is T1-only (= human-signature required).\n"
            "  This process is running under an Operation auto-execute "
            "context (T2 envelope); structural禁止帯 forbids AI self-escalation.\n"
            "  See CORE doc QvyVwRU8otQEn5iMfP36 (= AI 自律 action の envelope "
            "tier framework). Run `beacon bus budget grant --turns N` "
            "interactively (= outside the Operation runner) to refresh.",
            file=sys.stderr,
        )
        sys.exit(1)
    import datetime
    raw = os.environ.get("BEACON_BUS_BUDGET_N", "").strip()
    try:
        total = int(raw)
    except ValueError:
        print(f"Error: --turns must be an integer (got: {raw!r})",
              file=sys.stderr)
        sys.exit(1)
    if total <= 0:
        print("Error: --turns must be > 0 (use `bus budget clear` to revoke)",
              file=sys.stderr)
        sys.exit(1)
    data = {
        "total": total,
        "used": 0,
        "granted_at": datetime.datetime.now(datetime.timezone.utc).strftime(
            "%Y-%m-%dT%H:%M:%S.%fZ"),
        "channels": [],
    }
    _write_bus_budget(data)
    if os.environ.get("BEACON_JSON", "") == "1":
        print(json.dumps(data, ensure_ascii=False))
    else:
        print(f"Budget granted: {total} outbound sends "
              f"(armed). Use `bus budget show` to inspect.")


def cmd_bus_budget_show():
    b = _read_bus_budget()
    if os.environ.get("BEACON_JSON", "") == "1":
        print(json.dumps(b or {"armed": False}, ensure_ascii=False))
        return
    if b is None:
        print("Budget: not granted (autonomous mode disabled).")
        return
    total = int(b.get("total", 0))
    used = int(b.get("used", 0))
    remaining = max(total - used, 0)
    state = "exhausted (re-grant required)" if total > 0 and used >= total else "armed"
    print(f"Budget: {used}/{total} used  →  {remaining} remaining  ({state})")
    if b.get("granted_at"):
        print(f"  granted_at: {b['granted_at']}")


def cmd_bus_budget_clear():
    path = _get_bus_budget_path()
    if os.path.exists(path):
        try:
            os.remove(path)
        except OSError as e:
            print(f"Error removing budget file: {e}", file=sys.stderr)
            sys.exit(1)
    print("Budget cleared.")


def cmd_bus_auto_execute_list():
    data = load_project()
    channels = _bus_auto_execute_channels(data)
    if os.environ.get("BEACON_JSON", "") == "1":
        print(json.dumps({"channels": channels}, ensure_ascii=False))
        return
    if not channels:
        print("Bus auto-execute allowlist: (empty) — every auto-execute event "
              "will be downgraded to propose-to-ai.")
        return
    print("Bus auto-execute allowlist:")
    for c in channels:
        print(f"  - {c}")


def cmd_bus_auto_execute_add():
    channel = os.environ.get("BEACON_BUS_AUTO_EXEC_CHANNEL", "").strip()
    if not channel:
        print("Error: --channel <name> required", file=sys.stderr)
        sys.exit(1)
    data = load_project()
    channels = _bus_auto_execute_channels(data)
    if channel in channels:
        if os.environ.get("BEACON_JSON", "") == "1":
            print(json.dumps({"channels": channels, "added": False},
                              ensure_ascii=False))
        else:
            print(f"Channel already in allowlist: {channel}")
        return
    channels.append(channel)
    data["bus_auto_execute_channels"] = channels
    save_project(data, op={
        "op": "bus_auto_execute_add",
        "channel": channel,
    })
    if os.environ.get("BEACON_JSON", "") == "1":
        print(json.dumps({"channels": channels, "added": True},
                          ensure_ascii=False))
    else:
        print(f"Added to bus auto-execute allowlist: {channel}")


def cmd_bus_auto_execute_remove():
    channel = os.environ.get("BEACON_BUS_AUTO_EXEC_CHANNEL", "").strip()
    if not channel:
        print("Error: --channel <name> required", file=sys.stderr)
        sys.exit(1)
    data = load_project()
    channels = _bus_auto_execute_channels(data)
    if channel not in channels:
        if os.environ.get("BEACON_JSON", "") == "1":
            print(json.dumps({"channels": channels, "removed": False},
                              ensure_ascii=False))
        else:
            print(f"Channel not in allowlist (no-op): {channel}")
        return
    channels = [c for c in channels if c != channel]
    data["bus_auto_execute_channels"] = channels
    save_project(data, op={
        "op": "bus_auto_execute_remove",
        "channel": channel,
    })
    if os.environ.get("BEACON_JSON", "") == "1":
        print(json.dumps({"channels": channels, "removed": True},
                          ensure_ascii=False))
    else:
        print(f"Removed from bus auto-execute allowlist: {channel}")


def cmd_bus_send():
    json_mode = os.environ.get("BEACON_JSON", "") == "1"
    _advisories: list[str] = []

    def _advise(msg: str) -> None:
        if json_mode:
            _advisories.append(msg)
        else:
            print(msg, file=sys.stderr)

    channel = os.environ.get("BEACON_BUS_CHANNEL", "").strip()
    if not channel:
        print("Error: --channel <name> required", file=sys.stderr)
        sys.exit(1)
    payload_raw = os.environ.get("BEACON_BUS_PAYLOAD", "")
    payload: dict = {}
    if payload_raw:
        try:
            parsed = json.loads(payload_raw)
        except json.JSONDecodeError as e:
            print(f"Error: --payload must be JSON ({e})", file=sys.stderr)
            sys.exit(1)
        if not isinstance(parsed, dict):
            print("Error: --payload must be a JSON object", file=sys.stderr)
            sys.exit(1)
        payload = parsed
    sender = os.environ.get("BEACON_BUS_SENDER", "").strip() or _resolve_session_id()
    delivery = os.environ.get("BEACON_BUS_DELIVERY", "").strip() or "propose-to-ai"
    in_reply_to = os.environ.get("BEACON_BUS_IN_REPLY_TO", "").strip()
    dec_context = os.environ.get("BEACON_BUS_CONTEXT", "").strip()
    dec_rationale = os.environ.get("BEACON_BUS_RATIONALE", "").strip()
    client_event_id = os.environ.get("BEACON_BUS_CLIENT_EVENT_ID", "").strip()
    is_retry = os.environ.get("BEACON_BUS_IS_RETRY", "") == "1"
    if is_retry and not client_event_id:
        print(
            "Error: --retry requires --client-event-id. Resend with the SAME"
            " client_event_id the first attempt used so the server can dedup"
            " (idempotent send, e-4289). The first send's JSON output carries"
            " it under the \"client_event_id\" key.",
            file=sys.stderr,
        )
        sys.exit(2)
    recipient = os.environ.get("BEACON_BUS_RECIPIENT_SESSION", "").strip()
    recipient_user = os.environ.get("BEACON_BUS_RECIPIENT_USER", "").strip()
    if recipient and recipient_user:
        print(
            "Error: --to (session-scoped) と --to-user (user-scoped) は相互排他"
            " です。 どちらか片方のみ指定してください。",
            file=sys.stderr,
        )
        sys.exit(1)
    if recipient_user and "@" in recipient_user:
        print(
            "Error: --to-user は現在 user_id のみ受け付けます (email 解決は"
            " 未実装)。 `beacon member list --json` で受信者の user_id を"
            " 引いて指定してください。",
            file=sys.stderr,
        )
        sys.exit(1)
    if recipient:
        payload = {**payload, "recipient_session_id": recipient}
    elif recipient_user:
        payload = {**payload, "recipient_user_id": recipient_user}
    elif channel == "dm" and not payload.get("recipient_session_id") \
            and not payload.get("recipient_user_id"):
        _advise(
            "Warning: sending to channel 'dm' without --to <session_id> or "
            "--to-user <user_id>. After e-1209 the server drops unaddressed "
            "DM events rather than broadcasting them — pass --to or --to-user "
            "or use a different channel for broadcasts."
        )

    manual = os.environ.get("BEACON_BUS_MANUAL", "").strip() == "1"
    armed = _bus_is_armed()
    autonomous = bool(in_reply_to) or armed
    gate_applies = autonomous and not manual

    budget: dict = {"armed": False}
    _budget_slot_consumed = False
    if gate_applies:
        b = _read_bus_budget()
        if b is None:
            print(
                "Error: this is an autonomous send (--in-reply-to set) but no "
                "auto-reply budget is granted. Default state requires human "
                "approval. Run `beacon bus budget grant <N>` to authorize N "
                "auto-sends, or pass --manual for an explicit human-approved "
                "one-off send.",
                file=sys.stderr,
            )
            sys.exit(1)
        allowed, budget = _bus_budget_consume_one()
        if not allowed:
            total = int(budget.get("total", 0))
            used = int(budget.get("used", 0))
            print(
                f"Error: auto-reply budget exhausted ({used}/{total} used). "
                "Run `beacon bus budget grant <N>` to re-grant, or pass "
                "--manual for an explicit human-approved one-off send.",
                file=sys.stderr,
            )
            sys.exit(1)
        _budget_slot_consumed = bool(budget.get("armed"))
    elif manual and armed:
        payload = {**payload, "manual_override": True}
        _advise(
            "Note: --manual override — this send bypasses the armed auto-reply "
            "gate (recorded as a human-approved override)."
        )

    if in_reply_to:
        payload = {**payload, "in_reply_to": in_reply_to}

    client, config = _get_api_client()
    project_id = _resolve_bus_project_id(config)

    if not payload.get("source_project"):
        cwd_project_id = str((config or {}).get("project_id") or "").strip()
        source_project = cwd_project_id or project_id
        if source_project:
            payload = {**payload, "source_project": source_project}
    project_id = _validate_recipient_project(
        recipient, project_id, channel, advise=_advise)
    swapped_recipient, swap_notice, _recipient_email = _resolve_recipient_live(
        recipient, channel, advise=_advise)
    if swap_notice is not None and swapped_recipient != recipient:
        recipient = swapped_recipient
        payload = {**payload, "recipient_session_id": recipient}
        project_id = _validate_recipient_project(
            recipient, project_id, channel, advise=_advise)

    allow_duplicate = os.environ.get("BEACON_BUS_ALLOW_DUPLICATE", "") == "1"
    _local_guard_active = (
        channel == "dm"
        and not allow_duplicate
        and not client_event_id
        and not is_retry
    )
    _send_fingerprint = ""
    if _local_guard_active:
        _window_raw = os.environ.get("BEACON_BUS_DEDUP_WINDOW_SEC", "").strip()
        if _window_raw:
            try:
                int(_window_raw)
            except ValueError:
                _advise(
                    f"Warning: BEACON_BUS_DEDUP_WINDOW_SEC={_window_raw!r} is not"
                    f" an integer; using the default recent-send window. Set 0 to"
                    f" disable the guard."
                )
        _send_fingerprint = _bus_send_fingerprint(
            project_id=project_id, channel=channel, recipient=recipient,
            recipient_user=recipient_user, payload_raw=payload_raw,
        )
        _window = _bus_dedup_window_seconds()
        _prior = _bus_find_recent_send(
            _read_bus_sent_log(), _send_fingerprint, _window, time.time())
        if _prior is not None:
            prior_event = _prior.get("event") or {}
            prior_id = prior_event.get("event_id", _prior.get("event_id", "?"))
            note = (
                f"同一宛先・同一本文の DM を直近 {_window}s 以内に送信済みのため、"
                f"初回送信 (event {prior_id}) を冪等に返しました (重複送信は"
                f"行っていません)。意図的に再送する場合は --allow-duplicate を"
                f"付けてください。"
            )
            if json_mode:
                out = dict(prior_event)
                out["local_idempotent_replay"] = True
                out["notes"] = _advisories + [note]
                print(json.dumps(out, ensure_ascii=False))
                return
            _advise(note)
            print(
                f"Replayed (idempotent, no new message sent; --allow-duplicate "
                f"to force): [{prior_id}] {channel} → prior send returned; no "
                f"duplicate posted."
            )
            return

    _sender_email_resolved = ""
    try:
        _, _sender_email_resolved, _ = _resolve_creator_identity()
    except Exception:
        _sender_email_resolved = ""
    import dm_consent
    _xuser_note = dm_consent.cross_user_send_advisory(
        sender_email=_sender_email_resolved,
        recipient_email=_recipient_email,
        channel=channel,
        is_reply=bool(in_reply_to),
        recipient_confirmed=(
            os.environ.get("BEACON_BUS_RECIPIENT_CONFIRMED", "") == "1"),
    )
    if _xuser_note:
        _advise(_xuser_note)

    envelope_obj: dict | None = None
    requested_action: str | None = None
    no_envelope = os.environ.get("BEACON_BUS_NO_ENVELOPE", "") == "1"

    _consent_claim: dict | None = None
    if os.environ.get("BEACON_BUS_RECIPIENT_CONFIRMED", "") == "1":
        import dm_consent
        try:
            _cid_user, _cid_email, _ = _resolve_creator_identity()
        except Exception:
            _cid_user, _cid_email = "", ""
        if not _cid_user:
            print(
                "Error: --recipient-confirmed requires a resolvable sender"
                " identity (could not determine your user_id).",
                file=sys.stderr,
            )
            sys.exit(1)
        if no_envelope:
            print(
                "Error: --recipient-confirmed needs an envelope to carry the"
                " confirmation, but --no-envelope was set. Retry without"
                " --no-envelope.",
                file=sys.stderr,
            )
            sys.exit(1)
        try:
            _consent_claim = dm_consent.build_recipient_confirmed_claim(
                confirmed_by_user_id=_cid_user,
                confirmed_by_email=_cid_email or "",
                recipient_session_id=recipient or "",
                recipient_user_id=recipient_user or "",
                recipient_project_id=project_id or "",
                channel=channel,
            )
        except ValueError as e:
            print(
                f"Error: cannot build recipient confirmation ({e}).",
                file=sys.stderr,
            )
            sys.exit(1)

    if not no_envelope:
        actions_raw = os.environ.get("BEACON_BUS_ACTION", "").strip()
        actions_authorized = [
            a.strip() for a in actions_raw.split(",") if a.strip()
        ] if actions_raw else []
        if len(actions_authorized) == 1:
            requested_action = actions_authorized[0]
        import cloud_write_guard
        try:
            _issue_kwargs = {}
            if _consent_claim is not None:
                _issue_kwargs["consent_claim"] = _consent_claim
            envelope_obj = client.issue_bus_envelope(
                project_id,
                tier="T1",
                actions_authorized=actions_authorized,
                data_class="free",
                **_issue_kwargs,
            )
        except cloud_write_guard.ProdWriteBlocked:
            raise
        except RuntimeError as e:
            msg = str(e)
            if "API error 404" in msg or "API error 400" in msg:
                _advise(
                    f"Note: envelope issuance unavailable ({msg.split(':', 1)[0]});"
                    " falling back to legacy bus path."
                )
            else:
                _advise(
                    f"Note: envelope issuance error, falling back to legacy"
                    f" bus path: {msg}"
                )
            envelope_obj = None
            requested_action = None
        except (ConnectionError, OSError) as e:
            _advise(
                f"Note: envelope issuance network error, falling back to"
                f" legacy bus path: {e}"
            )
            envelope_obj = None
            requested_action = None

    if _consent_claim is not None and envelope_obj is None:
        print(
            "Error: --recipient-confirmed needs a signed envelope to carry the"
            " confirmation, but envelope issuance failed (server fell back to"
            " the legacy path). The cross-user send would be rejected. Retry"
            " once envelope issuance is available.",
            file=sys.stderr,
        )
        sys.exit(1)

    if channel == "dm" and not in_reply_to and not dec_context:
        _advise(
            "Note: 背景なしで DM を発信します。この相談で『どんな問題に直面したか』を"
            " --context \"...\" で添えると、意思決定の記録 (decision-event) が"
            " 問題駆動の相談として残ります (任意、送信は止めません)。"
        )

    if (
        _budget_slot_consumed
        and os.environ.get("BEACON_QUALGATE_OFF") != "1"
    ):
        import dm_qualgate
        _sender_proj = str((config or {}).get("project_id") or "").strip()
        _actions = [
            a for a in os.environ.get("BEACON_BUS_ACTION", "").split(",")
            if a.strip()
        ]
        _sender_email = _sender_email_resolved
        _cat = dm_qualgate.classify_outbound_reply(
            channel=channel,
            sender_project_id=_sender_proj,
            recipient_project_id=project_id,
            actions_authorized=_actions,
            confidential=False,
            sender_user_id=_sender_email,
            recipient_user_id=_recipient_email,
        )
        _q = dm_qualgate.evaluate_outbound_qual_gate(_cat, armed=True)
        if _q["hold"]:
            _bus_budget_refund_one()
            print(dm_qualgate.qual_hold_message(_q["category"]), file=sys.stderr)
            sys.exit(1)

    try:
        event = client.post_bus_event(
            project_id, channel,
            sender_session_id=sender,
            payload=payload,
            delivery=delivery,
            envelope=envelope_obj,
            requested_action=requested_action,
            context=dec_context,
            rationale=dec_rationale,
            client_event_id=client_event_id,
            is_retry=is_retry,
        )
    except BaseException:
        if _budget_slot_consumed:
            _bus_budget_refund_one()
        raise
    if _local_guard_active and _send_fingerprint:
        _bus_recent_send_record(_send_fingerprint, event)
    if os.environ.get("BEACON_JSON", "") == "1":
        out = dict(event)
        if budget.get("armed"):
            out["_budget"] = {
                "total": int(budget.get("total", 0)),
                "used": int(budget.get("used", 0)),
                "remaining": max(int(budget.get("total", 0))
                                  - int(budget.get("used", 0)), 0),
            }
        out["notes"] = list(_advisories)
        print(json.dumps(out, ensure_ascii=False))
        return
    line = (
        f"Sent: [{event.get('event_id', '?')}] {channel} "
        f"from={sender or '(anonymous)'} delivery={event.get('delivery', delivery)}"
    )
    if budget.get("armed"):
        total = int(budget.get("total", 0))
        used = int(budget.get("used", 0))
        remaining = max(total - used, 0)
        line += f"  (budget: {used}/{total}, {remaining} remaining)"
    print(line)
    if event.get("recipient_wedged"):
        print(
            "⚠ recipient is LIVE but NOT draining its inbox (delivery "
            "uncertain): it is polling yet not consuming addressed messages. "
            "Your DM was enqueued but may sit undelivered — the receiver likely "
            "needs a `/mcp` reconnect to resume consuming.",
            file=sys.stderr,
        )


def _fetch_pending_dm_lookup(client, project_id: str) -> dict:
    try:
        from dm_pending import build_pending_lookup
    except Exception:
        return {}
    try:
        rows = client.get(
            f"/api/projects/{project_id}/dm/pending"
            f"?receiver_user_id=&limit=200"
        )
    except Exception:
        return {}
    if not isinstance(rows, list):
        return {}
    try:
        return build_pending_lookup(rows)
    except Exception:
        return {}


def _print_event_with_banner(ev: dict, pending_lookup: dict) -> None:
    if pending_lookup:
        eid = ev.get("event_id")
        if eid and eid in pending_lookup:
            try:
                from dm_pending import format_inline_dm_banner
                row = pending_lookup[eid]
                banner = format_inline_dm_banner(
                    eid,
                    sender_user_id=row.get("sender_user_id", ""),
                    created_at=row.get("created_at", ""),
                )
                print(banner, flush=True)
            except Exception:
                pass
    print(json.dumps(ev, ensure_ascii=False), flush=True)


def cmd_bus_listen():
    import socket
    import ssl
    import time
    import urllib.error
    recipient = _bus_resolve_recipient()
    channel = os.environ.get("BEACON_BUS_CHANNEL", "").strip()
    auto_ack = os.environ.get("BEACON_BUS_AUTO_ACK", "") == "1"
    once = os.environ.get("BEACON_BUS_ONCE", "") == "1"
    interval = float(os.environ.get("BEACON_BUS_INTERVAL", "2") or "2")
    if interval < 0.25:
        interval = 0.25

    client, config = _get_api_client()
    project_id = _resolve_bus_project_id(config)

    backoff_seconds = 1
    backoff_cap = 30

    if not once:
        try:
            _chan_reason = _bus_channel_missing_reason(os.getcwd())
            if _chan_reason:
                print(
                    "[bus listen] Note: beacon-bus channel が未設置です "
                    f"({_chan_reason})。この explicit listen は動きますが、"
                    "止めると他セッションからの DM で自動起床 (idle-wake) しません "
                    "(= 送信専用の非対称、e-1173)。回復: この cwd で "
                    "`beacon channel install` を実行してください。",
                    file=sys.stderr,
                    flush=True,
                )
        except Exception:
            pass

    try:
        while True:
            try:
                events = client.list_unread_bus_events(
                    project_id, recipient, channel=channel,
                )
            except (urllib.error.URLError, ssl.SSLError,
                    TimeoutError, socket.timeout) as net_err:
                print(
                    f"[bus listen] transient network error: "
                    f"{type(net_err).__name__}: {net_err} "
                    f"(retry in {backoff_seconds}s)",
                    file=sys.stderr,
                    flush=True,
                )
                time.sleep(backoff_seconds)
                backoff_seconds = min(backoff_seconds * 2, backoff_cap)
                continue
            backoff_seconds = 1
            if events:
                pending_lookup = _fetch_pending_dm_lookup(client, project_id)
                for ev in events:
                    _print_event_with_banner(ev, pending_lookup)
                if auto_ack:
                    last_ts = events[-1].get("created_at", "")
                    if last_ts:
                        client.advance_bus_cursor(project_id, recipient, last_ts)
                if once:
                    return
            time.sleep(interval)
    except KeyboardInterrupt:
        return


def cmd_bus_receive():
    import time
    recipient = _bus_resolve_recipient()
    channel = os.environ.get("BEACON_BUS_CHANNEL", "").strip()
    auto_ack = os.environ.get("BEACON_BUS_AUTO_ACK", "") == "1"
    timeout_raw = os.environ.get("BEACON_BUS_TIMEOUT", "0")
    try:
        timeout = float(timeout_raw or "0")
    except ValueError:
        timeout = 0.0
    interval = float(os.environ.get("BEACON_BUS_INTERVAL", "2") or "2")
    if interval < 0.25:
        interval = 0.25

    client, config = _get_api_client()
    project_id = _resolve_bus_project_id(config)

    started = time.monotonic()
    while True:
        events = client.list_unread_bus_events(
            project_id, recipient, channel=channel,
        )
        if events:
            pending_lookup = _fetch_pending_dm_lookup(client, project_id)
            for ev in events:
                _print_event_with_banner(ev, pending_lookup)
            if auto_ack:
                last_ts = events[-1].get("created_at", "")
                if last_ts:
                    client.advance_bus_cursor(project_id, recipient, last_ts)
            return
        if timeout > 0 and (time.monotonic() - started) >= timeout:
            sys.exit(2)
        time.sleep(interval)


def cmd_bus_ack():
    recipient = _bus_resolve_recipient()
    last_seen_at = os.environ.get("BEACON_BUS_LAST_SEEN_AT", "").strip()
    event_id = os.environ.get("BEACON_BUS_ACK_EVENT_ID", "").strip()

    if last_seen_at and event_id:
        print("Error: pass either --last-seen-at or --event, not both",
              file=sys.stderr)
        sys.exit(1)
    if not last_seen_at and not event_id:
        print("Error: --last-seen-at <iso8601> or --event <event_id> required",
              file=sys.stderr)
        sys.exit(1)

    client, config = _get_api_client()
    project_id = _resolve_bus_project_id(config)

    if event_id:
        try:
            event = client.get_bus_event(project_id, event_id)
        except Exception as e:
            msg = str(e)
            if "404" in msg:
                print(f"Error: bus event {event_id!r} not found in project "
                      f"{project_id!r}", file=sys.stderr)
                sys.exit(1)
            print(f"Error: {msg}", file=sys.stderr)
            sys.exit(1)
        last_seen_at = (event or {}).get("created_at", "").strip()
        if not last_seen_at:
            print(f"Error: bus event {event_id!r} has no created_at "
                  f"(cannot derive cursor target)", file=sys.stderr)
            sys.exit(1)

    result = client.advance_bus_cursor(project_id, recipient, last_seen_at)
    if os.environ.get("BEACON_JSON", "") == "1":
        print(json.dumps(result, ensure_ascii=False))
    else:
        print(f"Cursor: {recipient} → {result.get('last_seen_at', '(unchanged)')}")


_CONSENT_CARVE_OUTS_NOT_CHECKED = (
    ("operation_envelope", "Operation の事前承認経由"),
)


def cmd_bus_consent_check():
    import dm_consent

    recipient = os.environ.get("BEACON_BUS_RECIPIENT", "").strip()
    channel = os.environ.get("BEACON_BUS_CHANNEL", "").strip() or "dm"
    in_reply_to = os.environ.get("BEACON_BUS_IN_REPLY_TO", "").strip()
    as_json = os.environ.get("BEACON_JSON", "") == "1"

    if not recipient:
        print("Error: --to <session_id> required", file=sys.stderr)
        sys.exit(1)

    sender_email = ""
    try:
        _, sender_email, _ = _resolve_creator_identity()
    except Exception:
        sender_email = ""
    recipient_email = ""
    try:
        _, _, recipient_email = _resolve_recipient_live(
            recipient, channel, advise=lambda _m: None)
    except Exception:
        recipient_email = ""

    required, reason = dm_consent.classify_send_consent(
        sender_user_id=sender_email or "",
        recipient_user_id=recipient_email or "",
        channel=channel,
        is_reply=bool(in_reply_to),
        operation_envelope=False,
    )
    explanation = dm_consent.explain_consent_reason(reason)

    caveats = []
    identity_uncertain = not (sender_email and recipient_email)
    if identity_uncertain:
        caveats.append("身元が解決できていないため、サーバ側の判定と食い違う可能性が"
                       "あります (送信時にサーバが最終判定します)。")
    channel_recognized = dm_consent.channel_is_recognized(channel)
    if not channel_recognized:
        caveats.append(f"channel '{channel}' に見覚えがありません (綴り違いでは？)。"
                       "規則は channel を完全一致で見るので、綴りが違うと 'dm 以外' と"
                       "判定され、確認が要る送信を要らないと答えます。")

    if as_json:
        print(json.dumps({
            "recipient_confirmation_required": required,
            "reason": reason,
            "explanation": explanation,
            "channel": channel,
            "channel_recognized": channel_recognized,
            "is_reply": bool(in_reply_to),
            "sender_identity": sender_email,
            "recipient_identity": recipient_email,
            "identity_uncertain": identity_uncertain,
            "carve_outs_not_checked": [
                k for k, _ in _CONSENT_CARVE_OUTS_NOT_CHECKED],
            "caveats": caveats,
        }, ensure_ascii=False))
        return
    print(("必要: --recipient-confirmed を付ける" if required
           else "不要: --recipient-confirmed は付けない")
          + f"  [{reason}]")
    print(f"  {explanation}")
    for c in caveats:
        print(f"  ※ {c}")
    if required:
        _labels = [label for _, label in _CONSENT_CARVE_OUTS_NOT_CHECKED]
        _n = len(_labels)
        print(f"  ※ {' / '.join(_labels)}なら実際には不要です "
              f"(この {_n} 軸は判定していません)。")


def cmd_bus_status():
    event_id = os.environ.get("BEACON_BUS_EVENT_ID", "").strip()
    if not event_id:
        print("Usage: beacon bus status <event_id> [--project <id>] [--json]",
              file=sys.stderr)
        sys.exit(2)
    client, config = _get_api_client()
    project_id = _resolve_bus_project_id(config)
    try:
        event = client.get_bus_event(project_id, event_id)
    except Exception as e:
        msg = str(e)
        if "404" in msg:
            print(f"Error: bus event {event_id!r} not found in project "
                  f"{project_id!r}", file=sys.stderr)
            sys.exit(1)
        print(f"Error: {msg}", file=sys.stderr)
        sys.exit(1)

    if os.environ.get("BEACON_JSON", "") == "1":
        print(json.dumps(event, ensure_ascii=False))
        return

    sent_at = event.get("created_at", "")
    delivered_at = event.get("delivered_at", "")
    delivered_by = event.get("delivered_by", "")
    opened_at = event.get("opened_at", "")
    opened_by = event.get("opened_by", "")

    def _fmt_by(sid, identity):
        if isinstance(identity, dict) and identity:
            email = identity.get("email") or ""
            attrs = [
                identity.get("machine") or "",
                identity.get("agent_kind") or "",
                identity.get("cwd") or "",
            ]
            attrs = [a for a in attrs if a]
            label = email or (sid or "")
            if attrs:
                label = f"{label} [{' / '.join(attrs)}]"
            return label
        return sid or ""

    def _row(mark, label, ts, by=""):
        ts_str = ts if ts else "(not yet)"
        by_str = f"  by {by}" if by else ""
        return f"  {mark} {label:<10} {ts_str}{by_str}"

    channel = event.get("channel", "")
    delivery = event.get("delivery", "")
    sender = event.get("sender_session_id", "")
    sender_by = _fmt_by(sender, event.get("sender_identity"))
    payload = event.get("payload", {})

    print(f"event: {event_id}")
    print(f"  channel: {channel}  delivery: {delivery}")
    print(f"  sender:  {sender_by}")
    try:
        print(f"  payload: {json.dumps(payload, ensure_ascii=False)}")
    except Exception:
        print(f"  payload: {payload!r}")
    print("  receipt:")
    print(_row("✓", "sent", sent_at))
    print(_row("✓" if delivered_at else "✗", "delivered", delivered_at,
               _fmt_by(delivered_by, event.get("delivered_by_identity"))))
    print(_row("✓" if opened_at else "✗", "opened", opened_at,
               _fmt_by(opened_by, event.get("opened_by_identity"))))
    if event.get("delivery_uncertain") or event.get("recipient_wedged"):
        print("  ⚠ recipient not draining at send time — delivery uncertain "
              "(live but not consuming its inbox; likely needs a /mcp reconnect)")


def cmd_dm_sent():
    json_mode = os.environ.get("BEACON_JSON", "") == "1"
    _limit_raw = os.environ.get("BEACON_DM_SENT_LIMIT", "").strip()
    try:
        limit = int(_limit_raw or "20")
    except ValueError:
        print(f"Warning: --limit {_limit_raw!r} is not an integer; using 20.",
              file=sys.stderr)
        limit = 20
    my_sid = _resolve_session_id()
    if not my_sid:
        print("Error: could not resolve this session's id. Run "
              "`beacon channel install` in this directory to bind a channel, "
              "then retry.", file=sys.stderr)
        sys.exit(1)
    client, config = _get_api_client()
    project_id = _resolve_bus_project_id(config)
    scan = min(max(limit * 5, 100), 500)
    events = client.list_bus_events(project_id, channel="dm", limit=scan)
    rows = dm_sent_rows(events, my_sid, limit=limit)
    if json_mode:
        print(json.dumps({"session_id": my_sid, "sent": rows},
                         ensure_ascii=False))
        return
    if not rows:
        print(f"No DMs sent from this session ({my_sid[:16]}…) found "
              f"in the last {scan} dm events.")
        return
    print(f"DMs sent from this session ({my_sid[:16]}…), newest first "
          f"(time = sent; deliv/open = receipt):")
    for r in rows:
        recv = str(r["recipient"])[:20]
        preview = " ".join(str(r["text"]).split())[:48]
        d = "✓" if r["delivered_at"] else "✗"
        o = "✓" if r["opened_at"] else "✗"
        dup = " ⚠dup" if r["duplicate"] else ""
        print(f"  [{r['event_id']}] {r['created_at']}  →{recv}…  "
              f"deliv:{d} open:{o}{dup}")
        print(f"      \"{preview}\"")
    if any(r["duplicate"] for r in rows):
        print("  ⚠dup = 同一宛先・同一本文がこの表示範囲内に複数あります "
              "(意図的でなければ二重送信の可能性、--limit で範囲を広げられます)。")


def _validate_recipient_project(
    recipient: str, target_project_id: str, channel: str,
    advise: Optional[Callable[[str], None]] = None,
):
    _notice = _make_notice(advise)
    if channel != "dm" or not recipient:
        return target_project_id
    if os.environ.get("BEACON_BUS_SKIP_TO_CHECK", "") == "1":
        return target_project_id

    client, _config = _get_api_client()

    same_project = False
    other_pid: Optional[str] = None
    lookup_failed = False

    try:
        target_sessions = client.list_sessions(
            target_project_id, since_minutes=1440,
        )
        for s in target_sessions:
            if s.get("session_id") == recipient:
                same_project = True
                break
    except Exception:
        lookup_failed = True

    if same_project:
        return target_project_id

    if not lookup_failed:
        try:
            my_sessions = client.list_user_sessions(since_minutes=1440)
            for s in my_sessions:
                if s.get("session_id") == recipient:
                    other_pid = s.get("project_id") or None
                    break
        except Exception:
            lookup_failed = True

    if other_pid and other_pid != target_project_id:
        if os.environ.get("BEACON_BUS_NO_AUTO_ROUTE", "") == "1":
            print(
                f"Error: recipient session {recipient!r} polls project "
                f"{other_pid!r}, not the target {target_project_id!r}. "
                f"Pass --project {other_pid} explicitly, or unset "
                f"BEACON_BUS_NO_AUTO_ROUTE to let the send auto-route.",
                file=sys.stderr,
            )
            sys.exit(1)
        _notice(
            f"⚠ recipient session {recipient[:24]}… polls project "
            f"{other_pid!r}, not the target {target_project_id!r}. "
            f"Auto-routing this DM via --project {other_pid}. "
            f"(Set BEACON_BUS_SKIP_TO_CHECK=1 to bypass this check, "
            f"or BEACON_BUS_NO_AUTO_ROUTE=1 to make the mismatch a "
            f"hard error.)"
        )
        return other_pid

    if lookup_failed:
        _notice(
            f"⚠ recipient session {recipient[:24]}… の project lookup が "
            f"API 経由で失敗しました。 Send proceeding against project "
            f"{target_project_id!r} as-is; verify the receipt afterwards "
            f"with `beacon bus status <event_id>`."
        )
        return target_project_id

    if os.environ.get("BEACON_BUS_ALLOW_UNKNOWN", "") == "1":
        _notice(
            f"⚠ recipient session {recipient[:24]}… is not visible in any "
            f"of your projects. Send proceeding against project "
            f"{target_project_id!r} as-is; verify the receipt afterwards "
            f"with `beacon bus status <event_id>`. (Set via "
            f"BEACON_BUS_ALLOW_UNKNOWN=1.)"
        )
        return target_project_id

    print(
        f"Error: recipient session {recipient[:24]}… は target project "
        f"{target_project_id!r} にも caller の他 project にも見つかりません。"
        f" silent misroute (= 誤 project に配信されない event を書く) を防ぐ"
        f"ため送信を refuse します。 ms-94 / e-2291 (2026-07-06 新挙動)。\n"
        f"  対処:\n"
        f"    (a) 相手が実在するなら `beacon bus directory` で live 状態と "
        f"project を確認、正しい sid を渡してください。\n"
        f"    (b) 相手が別マシンでオフラインなら user 単位で送る "
        f"`--to-user <user_id>` に切替 (= ms-54 / e-2934、 sid churn 耐性)。\n"
        f"    (c) 意図的に 「見つからなくても送りたい」 場合は "
        f"BEACON_BUS_ALLOW_UNKNOWN=1 で legacy soft-warn 経路に戻せます。",
        file=sys.stderr,
    )
    sys.exit(1)


def cmd_bus_directory():
    client, config = _get_api_client()

    cwd_only = os.environ.get("BEACON_DIR_CWD_ONLY", "") == "1"
    explicit_project = os.environ.get("BEACON_BUS_PROJECT_ID", "").strip()

    user_id = os.environ.get("BEACON_DIR_USER", "").strip()
    machine = os.environ.get("BEACON_DIR_MACHINE", "").strip()
    agent = os.environ.get("BEACON_DIR_AGENT", "").strip()
    live_only = os.environ.get("BEACON_DIR_LIVE", "") == "1"
    since_minutes = int(os.environ.get("BEACON_DIR_SINCE_MIN", "5") or "5")
    healthy_only = os.environ.get("BEACON_DIR_HEALTHY", "") == "1"

    if cwd_only or explicit_project:
        project_id = _resolve_bus_project_id(config)
        sessions = client.list_sessions(
            project_id,
            user_id=user_id,
            machine=machine,
            agent=agent,
            live_only=live_only,
            since_minutes=since_minutes,
            healthy_only=healthy_only,
        )
    else:
        sessions = client.list_user_sessions(
            live_only=live_only,
            since_minutes=since_minutes,
            healthy_only=healthy_only,
            machine=machine,
            agent=agent,
        )
        if user_id:
            print(
                "Note: --user filter は --cwd-only モード時のみ有効です "
                "(default 経路は auth caller 本人の全 project scope)。"
                " --cwd-only を追加してください。",
                file=sys.stderr,
            )
    sessions = working_target.enrich_rows(sessions)
    if os.environ.get("BEACON_JSON", "") == "1":
        print(json.dumps(sessions, ensure_ascii=False))
        return
    if not sessions:
        print("(no matching sessions)")
        return
    for s in sessions:
        actor = s.get("actor") or {}
        sid = s.get("session_id", "?")
        email = actor.get("email", "")
        machine = actor.get("machine", "")
        agent = actor.get("agent", "")
        last = (s.get("last_active") or "")[:19]
        ident = " / ".join(p for p in (email, machine, agent) if p) or "(anon)"

        ph = s.get("poll_health") or {}
        healthy = ph.get("healthy")
        age = ph.get("age_seconds")
        shutdown = ph.get("shutdown")
        if shutdown:
            health_tag = "  health=shutdown"
        elif healthy is True:
            age_str = f"{int(age)}s" if isinstance(age, (int, float)) else "?"
            health_tag = f"  health=ok({age_str})"
        elif healthy is False:
            age_str = f"{int(age)}s" if isinstance(age, (int, float)) else "?"
            health_tag = f"  health=stale({age_str})"
        else:
            health_tag = "  health=unknown"

        reach_tag = ("  ⚠詰まり(受信が進んでいない: 送っても読まれない恐れ)"
                     if s.get("reachable") is False else "")
        intent = s.get("intent") if isinstance(s.get("intent"), dict) else {}
        attn_tag = "  ⚠ATTN(判断待ち)" if intent.get("attention_required") else ""
        focus_txt = str(intent.get("text") or "").strip().replace("\n", " ")
        focus_tag = f'  focus="{focus_txt[:60]}"' if focus_txt else ""

        pid = s.get("project_id", "")
        pname = s.get("project_name", "") or pid
        if pname and not cwd_only and not explicit_project:
            print(f"  [{pname}]  {sid}  {ident}  last_active={last}"
                  f"{health_tag}{reach_tag}{attn_tag}{focus_tag}")
        else:
            print(f"  {sid}  {ident}  last_active={last}"
                  f"{health_tag}{reach_tag}{attn_tag}{focus_tag}")
