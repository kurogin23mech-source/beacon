#!/usr/bin/env python3
import json
import os
import sys

import occupation
import work_model
from commands_shared import (
    load_project,
    _extract_token,
    _is_cloud_mode,
    _resolve_active_api_url,
    _get_cloud_config_path,
    _get_api_client,
    _resolve_bus_project_id,
    _resolve_session_id,
)


def _claims_register_provider() -> None:
    import claims as _claims

    def _provider():
        try:
            if not _is_cloud_mode():
                return None
            client, config = _get_api_client()
        except Exception:
            return None
        project_id = (config or {}).get("project_id") or ""
        if not project_id:
            return None
        return client, project_id

    _claims.register_cloud_provider(_provider)


def _claim_parse_target_env() -> tuple[str, str]:
    tk = os.environ.get("BEACON_CLAIM_TARGET_KIND", "").strip()
    ti = os.environ.get("BEACON_CLAIM_TARGET_ID", "").strip()
    if not tk or not ti:
        import claims as _claims
        print(
            "Error: --target <kind>:<id> is required "
            f"(kind = {'|'.join(sorted(_claims.valid_target_kinds()))})",
            file=sys.stderr,
        )
        sys.exit(1)
    return tk, ti


def _claim_post_event(payload: dict) -> dict:
    import claims as _claims
    client, config = _get_api_client()
    project_id = _resolve_bus_project_id(config)
    sender = payload.get("from_session_id", "")
    event = client.post_bus_event(
        project_id, _claims.CLAIM_CHANNEL,
        sender_session_id=sender,
        payload=payload,
        delivery="propose-to-ai",
        envelope=None,
        requested_action=None,
    )
    return event


def _claim_issue(claim_kind: str):
    import claims as _claims

    tk, ti = _claim_parse_target_env()
    intent = os.environ.get("BEACON_CLAIM_INTENT", "")
    to_sid = os.environ.get("BEACON_CLAIM_TO", "").strip()
    expires_at = os.environ.get("BEACON_CLAIM_EXPIRES_AT", "").strip()
    json_mode = os.environ.get("BEACON_JSON", "") == "1"

    sender = _resolve_session_id()
    if not sender:
        print("Error: cannot resolve current session_id", file=sys.stderr)
        sys.exit(1)

    try:
        payload = _claims.build_claim_payload(
            claim_kind=claim_kind,
            from_session_id=sender,
            target_kind=tk,
            target_id=ti,
            intent=intent,
            to_session_id=to_sid,
            expires_at=expires_at,
        )
    except ValueError as e:
        print(f"Error: {e}", file=sys.stderr)
        sys.exit(1)

    event = _claim_post_event(payload)

    _claims_register_provider()
    try:
        _claims.record_claim(payload)
    except (OSError, ValueError) as e:
        print(f"Note: could not persist claim: {e}",
              file=sys.stderr)

    if json_mode:
        print(json.dumps(event, ensure_ascii=False))
        return

    kind_label = {
        "request": "REQUEST (recipient must accept)",
        "handoff": "HANDOFF (recipient must accept)",
        "claim": "CLAIM (broadcast, first-publisher-wins)",
    }.get(claim_kind, claim_kind.upper())
    print(f"{kind_label} on {tk}:{ti} by {sender}")
    print(f"  claim_id: {payload['claim_id']}")
    print(f"  event_id: {event.get('event_id', '?')}")
    if to_sid:
        print(f"  recipient: {to_sid}")
    if intent:
        print(f"  intent: {intent}")
    print(f"  Release with: beacon claim release {payload['claim_id']}")


def cmd_claim_request():
    _claim_issue("request")


def cmd_claim_handoff():
    _claim_issue("handoff")


def cmd_claim_post():
    _claim_issue("claim")


def cmd_claim_respond():
    import claims as _claims

    claim_id = os.environ.get("BEACON_CLAIM_ID", "").strip()
    decision = os.environ.get("BEACON_CLAIM_DECISION", "").strip()
    reason = os.environ.get("BEACON_CLAIM_REASON", "")
    json_mode = os.environ.get("BEACON_JSON", "") == "1"

    if not claim_id:
        print("Error: claim_id is required", file=sys.stderr)
        sys.exit(1)
    if decision not in ("accept", "decline"):
        print("Error: pass --accept or --decline", file=sys.stderr)
        sys.exit(1)

    sender = _resolve_session_id()
    if not sender:
        print("Error: cannot resolve current session_id", file=sys.stderr)
        sys.exit(1)

    try:
        payload = _claims.build_response_payload(
            claim_id=claim_id,
            decision=decision,
            from_session_id=sender,
            reason=reason,
        )
    except ValueError as e:
        print(f"Error: {e}", file=sys.stderr)
        sys.exit(1)

    event = _claim_post_event(payload)

    if json_mode:
        print(json.dumps(event, ensure_ascii=False))
        return
    label = "ACCEPTED" if decision == "accept" else "DECLINED"
    print(f"{label} claim {claim_id} by {sender}")
    print(f"  event_id: {event.get('event_id', '?')}")


def cmd_claim_release():
    import claims as _claims

    claim_id = os.environ.get("BEACON_CLAIM_ID", "").strip()
    outcome = os.environ.get("BEACON_CLAIM_OUTCOME", "completed").strip() or "completed"
    reason = os.environ.get("BEACON_CLAIM_REASON", "")
    json_mode = os.environ.get("BEACON_JSON", "") == "1"

    if not claim_id:
        print("Error: claim_id is required", file=sys.stderr)
        sys.exit(1)

    sender = _resolve_session_id()
    if not sender:
        print("Error: cannot resolve current session_id", file=sys.stderr)
        sys.exit(1)

    try:
        payload = _claims.build_release_payload(
            claim_id=claim_id,
            outcome=outcome,
            from_session_id=sender,
            reason=reason,
        )
    except ValueError as e:
        print(f"Error: {e}", file=sys.stderr)
        sys.exit(1)

    event = _claim_post_event(payload)

    _claims_register_provider()
    try:
        _claims.release_claim(claim_id)
    except OSError as e:
        print(f"Note: could not update claim cache: {e}",
              file=sys.stderr)

    if json_mode:
        print(json.dumps(event, ensure_ascii=False))
        return
    print(f"RELEASED claim {claim_id} ({outcome}) by {sender}")
    print(f"  event_id: {event.get('event_id', '?')}")


def cmd_claim_list():
    import claims as _claims

    mine_flag = os.environ.get("BEACON_CLAIM_MINE", "") == "1"
    tk = os.environ.get("BEACON_CLAIM_TARGET_KIND", "").strip() or None
    ti = os.environ.get("BEACON_CLAIM_TARGET_ID", "").strip() or None
    json_mode = os.environ.get("BEACON_JSON", "") == "1"

    mine = _resolve_session_id() if mine_flag else None
    if mine_flag and not mine:
        print("Error: --mine requires a resolvable session_id",
              file=sys.stderr)
        sys.exit(1)

    _claims_register_provider()
    out = _claims.list_claims(
        mine=mine, target_kind=tk, target_id=ti,
    )

    if json_mode:
        print(json.dumps(out, ensure_ascii=False))
        return

    if not out:
        print("No active claims in the local cache.")
        return

    print(f"Local active claims ({len(out)}):")
    for rec in out:
        target = rec.get("target") or {}
        tag = f"{target.get('kind', '?')}:{target.get('id', '?')}"
        intent = rec.get("intent") or ""
        intent_suffix = f"  intent: {intent}" if intent else ""
        print(
            f"  [{rec.get('claim_kind', '?')}] {tag}  "
            f"id={rec.get('claim_id', '?')}  "
            f"by={rec.get('from_session_id', '?')}  "
            f"at={rec.get('issued_at', '?')}"
        )
        if intent_suffix:
            print(f"   {intent_suffix.strip()}")


def _resolve_healthy_session_ids():
    try:
        if not os.path.exists(_get_cloud_config_path()):
            return None
        client, config = _get_api_client()
        project_id = _resolve_bus_project_id(config)
        if not project_id:
            return None
        sessions = client.list_sessions(
            project_id, live_only=True, healthy_only=True, since_minutes=5)
    except (Exception, SystemExit):
        return None
    ids = {s.get("session_id") for s in (sessions or []) if s.get("session_id")}
    return ids


def _invert_focus_directory(sessions):
    directory: dict = {}
    for s in sessions or ():
        if not isinstance(s, dict):
            continue
        sid = s.get("session_id")
        if not sid:
            continue
        focus = s.get("focus") or {}
        milestone = (focus.get("milestone") or {}) if isinstance(focus, dict) else {}
        target_id = (milestone.get("id") or "").strip() if isinstance(milestone, dict) else ""
        if not target_id:
            continue
        actor = s.get("actor") or {}
        directory.setdefault(target_id, []).append({
            "session_id": sid,
            "machine": actor.get("machine") or "",
            "agent": actor.get("agent") or "",
            "focused_at": s.get("last_heartbeat_at") or s.get("last_active") or "",
        })
    return directory


def _resolve_focus_directory(live_ids):
    if live_ids is None:
        return None
    try:
        client, config = _get_api_client()
        project_id = _resolve_bus_project_id(config)
        if not project_id:
            return None
        sessions = client.list_sessions(
            project_id, live_only=True, healthy_only=True, since_minutes=5)
    except Exception:
        return None
    return _invert_focus_directory(sessions)


def cmd_claim_view():
    import claim_view as _claim_view

    tk = os.environ.get("BEACON_CLAIM_TARGET_KIND", "").strip()
    ti = os.environ.get("BEACON_CLAIM_TARGET_ID", "").strip()
    json_mode = os.environ.get("BEACON_JSON", "") == "1"

    data = load_project()

    if ti and tk:
        _declared = occupation.canonical_claim_kind(tk, data)
        _actual = occupation.narrowing_kind_for_ref(ti, data) \
            or work_model.target_kind(ti)
        if _declared and _actual and _declared != _actual:
            print(f"Error: --target の kind '{tk}' が id '{ti}' (= {_actual}) と "
                  f"一致しません。<kind>:<id> は同じ対象を指してください。",
                  file=sys.stderr)
            sys.exit(1)
    my_session_id = _resolve_session_id()
    my_identities: set = set()
    try:
        import agent as _agent
        actor = _agent.get_actor()
        for key in ("agent", "machine", "email"):
            v = (actor.get(key) or "").strip()
            if v:
                my_identities.add(v)
    except Exception:
        pass
    try:
        import work_base
        my_identities.add(work_base.current_actor())
    except Exception:
        pass

    live_ids = _resolve_healthy_session_ids()
    focus_directory = _resolve_focus_directory(live_ids)

    views = _claim_view.build_claim_views(
        data,
        live_session_ids=live_ids,
        focus_directory=focus_directory,
        my_session_id=my_session_id,
        my_identities=my_identities,
    )

    if live_ids is None:
        focus_status = "unverified"
    elif focus_directory is None:
        focus_status = "unavailable"
    else:
        focus_status = "checked"
    for _v in views.values():
        _v["focus_source"] = focus_status
    _focus_note = ("  ※ focus source 取得不可 — 別セッションの focus 作業を取りこぼす"
                   "可能性 (occupation のみで判定)") if focus_status == "unavailable" else ""

    if ti:
        view = views.get(ti)
        if view is None:
            view = _claim_view.build_claim_view(
                {"id": ti},
                live_session_ids=live_ids,
                focus_sessions=(focus_directory or {}).get(ti),
                my_session_id=my_session_id,
                my_identities=my_identities,
                exists=False,
            )
            view["focus_source"] = focus_status
        if json_mode:
            print(json.dumps(view, ensure_ascii=False))
            return
        line = _claim_view.format_claim_line(view)
        label = view.get("label") or view.get("target_id")
        print(f"{view.get('target_id')} {label}")
        if not view.get("exists", True):
            _claimable = " / ".join(occupation.claim_target_kinds(data))
            _out = " / ".join(occupation.non_claimable_protocol_kinds(data))
            print(f"  ⚠ この id の target は見つかりません (claim 対象は {_claimable}。"
                  f"{_out} はこの view の対象外)。unclaimed とは扱いません。")
        else:
            print(f"  {line}" if line else "  (未 claim — 誰も作業中でなく担当も未設定)")
        if _focus_note:
            print(_focus_note)
        if live_ids is None:
            print("  ※ liveness 未確認 (local mode / directory 不通) — LIVE claim は"
                  "健全性未検証で表示")
        return

    if json_mode:
        print(json.dumps(views, ensure_ascii=False))
        return

    if not views:
        print("(no targets)")
        return
    shown = 0
    for tid, view in views.items():
        line = _claim_view.format_claim_line(view)
        if not line:
            continue
        label = view.get("label") or tid
        print(f"{tid} {label}: {line}")
        shown += 1
    if shown == 0:
        print("(claim 済みの target はありません — 全 target が未 claim)")
    if _focus_note:
        print(_focus_note.lstrip())
    if live_ids is None:
        print("※ liveness 未確認 (local mode / directory 不通)")
