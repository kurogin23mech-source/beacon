#!/usr/bin/env python3
import contextlib
import hashlib
import io
import json
import subprocess
import logging
import os
import re
import sys
import time
from typing import Callable, Optional, Tuple

from store import get_store
import core
import work_model
import occupation
import terminal_gate as _terminal_gate
import transition_approval as _ta
import idempotency as _idem

def get_project_file():
    return os.environ.get("BEACON_PROJECT_FILE", ".beacon/project.json")


def _resolve_session_id() -> str:
    try:
        import session as _session
        return _session.resolve_active_session_id()
    except Exception:
        return ""


def _resolve_commit_source() -> str:
    if os.environ.get("BEACON_OPERATION_AUTO_EXECUTE", "") == "1":
        return "auto-op"
    if os.environ.get("BEACON_OPERATION_ENVELOPE_ID", "").strip():
        return "auto-op"
    return ""


def _user_home():
    home = os.environ.get("HOME")
    if home and os.path.isabs(home) and os.path.isdir(home):
        return home
    return os.path.expanduser("~")


def load_project():
    store = get_store()
    data = store.load_project()
    core.validate_project(data)
    return data


def load_project_unsafe():
    store = get_store()
    return store.load_project()


def _read_fork_target_ms_id() -> str:
    try:
        fork_path = os.path.join(
            os.path.dirname(get_project_file()), "fork.json")
        if not os.path.exists(fork_path):
            return ""
        with open(fork_path, "r", encoding="utf-8") as f:
            rec = json.load(f)
    except (OSError, ValueError):
        return ""
    if not isinstance(rec, dict):
        return ""
    target = rec.get("target_ms_id")
    return target.strip() if isinstance(target, str) else ""


def resolve_worked_target_ids(data, *, entry_target_ids=None) -> list:
    return occupation.resolve_worked_targets(
        data,
        entry_target_ids=entry_target_ids or [],
        fork_target_id=_read_fork_target_ms_id(),
    )["target_ids"]


def _local_date(iso_str: str) -> str:
    import datetime as _dt
    if not iso_str:
        return ""
    try:
        s = iso_str.replace("Z", "+00:00")
        dt = _dt.datetime.fromisoformat(s)
        if dt.tzinfo is None:
            dt = dt.replace(tzinfo=_dt.timezone.utc)
        return dt.astimezone().strftime("%Y-%m-%d")
    except (ValueError, TypeError):
        return iso_str[:10]


def _append_changelog(op: dict) -> None:
    import json as _json
    import datetime as _dt
    beacon_dir = os.path.dirname(get_project_file()) or ".beacon"
    changelog_path = os.path.join(beacon_dir, "changelog.jsonl")
    entry = {
        "ts": _dt.datetime.now(_dt.timezone.utc).strftime("%Y-%m-%dT%H:%M:%SZ"),
        **op,
    }
    try:
        with open(changelog_path, "a", encoding="utf-8") as f:
            f.write(_json.dumps(entry, ensure_ascii=False) + "\n")
    except OSError:
        pass


_ACKNOWLEDGED_REASON = _terminal_gate.ACKNOWLEDGED_REASON


def _require_reason_or_skip(verb: str) -> str:
    try:
        return _terminal_gate.require_audit_from_env(verb)
    except ValueError as exc:
        print(f"Error: {exc}", file=sys.stderr)
        sys.exit(1)


_WRITE_AUTHORISED_STATUSES = {"in_progress", "active", "observing"}


def _check_ms_status_for_write(ms: dict, op_desc: str) -> bool:
    status = ms.get("status", "todo")
    if status in _WRITE_AUTHORISED_STATUSES:
        return True

    if os.environ.get("BEACON_BYPASS_STATUS_GATE", "") == "1":
        return True

    title = work_model.target_label(ms)
    ms_id = ms.get("id", "")
    print(
        f"\n[ms-81 status gate] write to a {status} milestone\n"
        f"   target:      [{ms_id}] {title}\n"
        f"   status:      {status} (writes are discouraged — see CORE doc "
        f"DqIvAVzDprcq6hsq0AuF §1)\n"
        f"   operation:   {op_desc}\n"
        f"   suggestion:  transition to active via `beacon milestone start "
        f"{ms_id}` or to observing via `beacon milestone observe {ms_id} "
        f"--reason \"...\"` first.\n"
        f"   bypass:      set BEACON_BYPASS_STATUS_GATE=1 to silence this gate "
        f"(opt-out for hooks / bulk ops).",
        file=sys.stderr,
    )

    if not sys.stdin.isatty():
        print(
            f"   (non-interactive stdin — proceeding; the warning above is "
            f"the forcing function)",
            file=sys.stderr,
        )
        return True

    try:
        response = input("   Proceed anyway? [y/N]: ").strip().lower()
    except (EOFError, KeyboardInterrupt):
        print("\n   declined (no input)", file=sys.stderr)
        return False
    return response in ("y", "yes")


def save_project(data, op=None):
    core.validate_project(data)
    store = get_store()
    try:
        store.save_project(data)
    except RuntimeError as e:
        from store_api import ConflictError
        if isinstance(e, ConflictError):
            print(f"Error: {e}", file=sys.stderr)
            sys.exit(1)
        raise
    if op:
        _append_changelog(op)
    import decision_outbox
    decision_outbox.flush(data)


def verify_cloud_write_persisted(predicate, *, what: str, reader=None) -> None:
    if not _is_cloud_mode():
        return
    read = reader or load_project
    try:
        fresh = read()
    except SystemExit:
        raise
    except Exception as e:
        print(f"Error: {what} を書き込みましたが、cloud 読み戻しで反映を検証できませんでした "
              f"({e})。成功と断定できないため、反映を確認して再実行してください。",
              file=sys.stderr)
        sys.exit(1)
    if not predicate(fresh):
        print(f"Error: {what} は成功を返しましたが cloud 読み戻しに現れません — "
              f"transient な書き込み失敗の可能性があります。再実行してください "
              f"(ms-166 e-6036: 書き込み系の silent 失敗検知)。", file=sys.stderr)
        sys.exit(1)


def save_project_unsafe(data, op=None):
    store = get_store()
    store.save_project(data)
    if op:
        _append_changelog(op)


def _is_cloud_mode():
    if os.environ.get("BEACON_CLOUD") == "1":
        return True
    beacon_dir = os.path.dirname(get_project_file()) or ".beacon"
    cloud_path = os.path.join(beacon_dir, "cloud.json")
    return os.path.exists(cloud_path)

def _resolve_active_api_url() -> str:
    try:
        import profile as _profile
        return _profile.resolve_active_profile().api_url
    except Exception:
        env_url = os.environ.get("BEACON_API_URL")
        if env_url:
            return env_url
        api_url = "https://beacon-ai.dev"
        config_path = _get_cloud_config_path()
        if os.path.exists(config_path):
            try:
                with open(config_path, "r", encoding="utf-8") as f:
                    api_url = json.load(f).get("api_url", api_url)
            except Exception:
                pass
        return api_url

def _get_cloud_config_path():
    beacon_dir = os.path.dirname(get_project_file()) or ".beacon"
    return os.path.join(beacon_dir, "cloud.json")

def _extract_token(creds) -> str:
    if isinstance(creds, dict):
        return creds.get("token", "") or creds.get("id_token", "")
    return (creds.id_token or creds.token) if creds else ""

def _get_api_client():
    from auth import load_credentials
    creds = load_credentials()
    if creds is None:
        print("Not logged in. Run: beacon auth login")
        sys.exit(1)

    config_path = _get_cloud_config_path()
    if not os.path.exists(config_path):
        print("No cloud.json found. Run 'beacon cloud upload-initial' first.")
        sys.exit(1)

    with open(config_path, "r", encoding="utf-8") as f:
        config = json.load(f)

    api_url = _resolve_active_api_url()

    def _token_provider() -> str:
        from auth import load_credentials as _load
        _creds = _load()
        return _extract_token(_creds) if _creds else ""

    from api_client import ApiClient
    return ApiClient(api_url, _token_provider), config

def _resolve_bus_project_id(config: dict) -> str:
    override = os.environ.get("BEACON_BUS_PROJECT_ID", "").strip()
    if override:
        return _canonicalize_project_ref(override) or override
    return config.get("project_id", "")


def _canonicalize_project_ref(ref: str) -> str:
    if not ref:
        return ref
    try:
        from project_ref import resolve_project_ref as _resolve
    except ImportError:
        from lib.project_ref import resolve_project_ref as _resolve
    lister = None
    if _is_cloud_mode():
        try:
            client, _config = _get_api_client()

            def _list() -> list:
                try:
                    return client.list_projects() or []
                except Exception:
                    return []

            lister = _list
        except Exception:
            lister = None
    try:
        return _resolve(ref, db_or_lister=lister)
    except ValueError:
        return ref

PERSISTENCE_POISONING_AUDIT_FILE = "persistence_poisoning_audit.jsonl"

_BUS_ORIGIN_REFUSAL_MESSAGE = (
    "Error: writes from bus-origin payloads are not allowed "
    "(persistence poisoning defense)"
)


def _is_bus_origin_input() -> bool:
    raw = os.environ.get("BEACON_BUS_ORIGIN", "").strip().lower()
    return raw in ("1", "true", "yes")


def _persistence_poisoning_audit_path() -> str:
    beacon_dir = os.path.dirname(get_project_file()) or ".beacon"
    return os.path.join(beacon_dir, PERSISTENCE_POISONING_AUDIT_FILE)


def _record_persistence_poisoning_refusal(handler: str, details: dict) -> None:
    import datetime
    try:
        record = {
            "ts": datetime.datetime.now(datetime.timezone.utc).strftime(
                "%Y-%m-%dT%H:%M:%S.%fZ"
            ),
            "handler": handler,
            "verdict": "refused",
            "reason": "bus_origin_persistence_blocked",
            "session_id": _resolve_session_id(),
            "details": details,
        }
        path = _persistence_poisoning_audit_path()
        os.makedirs(os.path.dirname(path) or ".", exist_ok=True)
        with open(path, "a", encoding="utf-8") as f:
            f.write(json.dumps(record, ensure_ascii=False) + "\n")
    except OSError:
        pass


def _refuse_if_bus_origin(handler: str, details: dict) -> bool:
    if not _is_bus_origin_input():
        return False
    _record_persistence_poisoning_refusal(handler, details)
    print(_BUS_ORIGIN_REFUSAL_MESSAGE, file=sys.stderr)
    return True

def _get_notes_path():
    beacon_dir = os.path.dirname(get_project_file()) or ".beacon"
    return os.path.join(beacon_dir, "session_notes.jsonl")


def _project_id_for_ops() -> str:
    try:
        data = load_project()
    except Exception:
        return ""
    project_file = get_project_file()
    beacon_dir = os.path.dirname(project_file) or ".beacon"
    cloud_json = os.path.join(beacon_dir, "cloud.json")
    if os.path.exists(cloud_json):
        try:
            with open(cloud_json, "r", encoding="utf-8") as f:
                return json.load(f).get("project_id", "") or data.get("name", "")
        except (OSError, json.JSONDecodeError):
            pass
    return data.get("name", "")


def _read_credentials_for_identity() -> tuple[str, str]:
    import base64
    import json as _json
    try:
        import profile as _profile
        cred_path = _profile.resolve_active_profile().credentials_path
    except Exception:
        cred_path = None

    candidates = []
    if cred_path is not None:
        candidates.append(cred_path)
    beacon_home = os.environ.get("BEACON_HOME") or os.path.expanduser("~/.beacon")
    candidates.append(os.path.join(beacon_home, "credentials.json"))

    for path in candidates:
        try:
            if not os.path.exists(path):
                continue
            with open(path, "r", encoding="utf-8") as f:
                data = _json.load(f)
        except Exception:
            continue

        email = (data.get("email") or "").strip()
        token = (data.get("token") or "").strip()

        user_id = ""
        if token:
            tok = token
            is_bcli = False
            if tok.startswith("bcli."):
                tok = tok[5:]
                is_bcli = True
            segments = tok.split(".")
            payload_b64 = ""
            if is_bcli and len(segments) >= 1:
                payload_b64 = segments[0]
            elif len(segments) >= 2:
                payload_b64 = segments[1]
            if payload_b64:
                padding = "=" * (-len(payload_b64) % 4)
                try:
                    payload_bytes = base64.urlsafe_b64decode(
                        payload_b64 + padding
                    )
                    payload = _json.loads(payload_bytes.decode("utf-8"))
                    user_id = str(payload.get("sub") or "").strip()
                except Exception:
                    user_id = ""

        if email or user_id:
            return user_id, email
    return "", ""


def _resolve_creator_identity() -> tuple[str, str, str]:
    user_id = os.environ.get("BEACON_USER_ID", "").strip()
    email = os.environ.get("BEACON_USER_EMAIL", "").strip()
    session_id = os.environ.get("BEACON_SESSION_ID", "").strip()

    if not email or not user_id:
        cred_user_id, cred_email = _read_credentials_for_identity()
        if not email:
            email = cred_email
        if not user_id:
            user_id = cred_user_id

    if not user_id:
        try:
            import getpass
            user_id = getpass.getuser()
        except Exception:
            user_id = ""
    return user_id, email, session_id


def _rename_local_project_json_for_cloud_cutover(project_file: str) -> Optional[str]:
    if not os.path.exists(project_file):
        return None
    import datetime as _dt
    stamp = _dt.datetime.now(_dt.timezone.utc).strftime("%Y%m%d")
    base_dir = os.path.dirname(project_file) or ".beacon"
    base_name = os.path.basename(project_file)
    dest = os.path.join(base_dir, f"{base_name}.before-cloud-{stamp}")
    if os.path.exists(dest):
        suffix = 1
        while os.path.exists(f"{dest}.{suffix}"):
            suffix += 1
        dest = f"{dest}.{suffix}"
    try:
        os.rename(project_file, dest)
    except OSError as exc:
        print(
            f"Warning: failed to rename {project_file} → {dest}: {exc}\n"
            f"  The cloud cut-over succeeded but the local cache is still on disk.\n"
            f"  Rename it manually to prevent drift confusion.",
            file=sys.stderr,
        )
        return None
    _append_changelog({
        "op": "cloud_cutover_rename",
        "from": project_file,
        "to": dest,
    })
    return dest


_HUMAN_UNTRIAGED_REFUSED_MSG = (
    "Priority is required. '--untriaged' is a machine-only sentinel (issue "
    "import / review-derived / roadmap / dispatch); a human session cannot use "
    "it to defer the judgement. Choose one of: highest, high, medium, low, "
    "lowest (highest = 大目的への寄与が最大 / lowest = 最小). "
    "(If this IS an automated / AI caller running at a terminal, declare it "
    "with BEACON_SESSION_KIND=ai, or run non-interactively.)"
)


def _caller_is_human_for_untriaged() -> bool:
    kind = (os.environ.get("BEACON_SESSION_KIND", "") or "").strip().lower()
    if kind == "human":
        return True
    if kind:
        return False
    try:
        return bool(sys.stdin) and sys.stdin.isatty()
    except Exception:
        return False


def _human_untriaged_bypass_refused() -> bool:
    allow_untriaged = os.environ.get("BEACON_ALLOW_UNTRIAGED", "") == "1"
    return allow_untriaged and _caller_is_human_for_untriaged()


def _print_residual_dups(dup_report: dict) -> None:
    remaining: list[str] = []
    for category, dupes in dup_report.items():
        for did, n in dupes.items():
            remaining.append(f"{category[:-1]} '{did}' x{n}")
    print("  Note: residual duplicates remain — " + ", ".join(remaining))
    print("  Run `beacon doctor` to inspect and purge the next one.")


def _resolve_current_author(data: Optional[dict] = None) -> dict:
    user_id = (os.environ.get("BEACON_USER_ID") or "").strip()
    email = (os.environ.get("BEACON_USER_EMAIL") or "").strip()
    display_name = (os.environ.get("BEACON_DISPLAY_NAME") or "").strip()

    if not email or not user_id:
        try:
            cred_user_id, cred_email = _read_credentials_for_identity()
            if not email:
                email = cred_email
            if not user_id:
                user_id = cred_user_id
        except Exception:
            pass

    if not display_name and isinstance(data, dict):
        try:
            members = data.get("members")
            if isinstance(members, list):
                for m in members:
                    if not isinstance(m, dict):
                        continue
                    m_uid = (m.get("user_id") or m.get("id") or "").strip()
                    m_email = (m.get("email") or "").strip()
                    if user_id and m_uid == user_id:
                        display_name = (m.get("display_name") or m.get("name")
                                        or "").strip()
                        break
                    if email and m_email and m_email == email:
                        display_name = (m.get("display_name") or m.get("name")
                                        or "").strip()
                        break
        except Exception:
            pass

    return core._clean_author({
        "user_id": user_id,
        "email": email,
        "display_name": display_name,
    })


def _get_triggers_dir():
    project_dir = os.path.dirname(get_project_file())
    return os.path.join(project_dir, "triggers")


_SPEC_LINK_FIELDS = {"milestone": "milestone", "operation": "operation"}
_SPEC_LINK_FIELD_DESCRIPTOR = "target"


def _spec_doc_for_target(target_id: str, kind: "Optional[str]") -> Optional[dict]:
    if not target_id:
        return None
    if kind is None:
        fields = (_SPEC_LINK_FIELDS["milestone"], _SPEC_LINK_FIELDS["operation"],
                  _SPEC_LINK_FIELD_DESCRIPTOR)
    else:
        fields = (_SPEC_LINK_FIELDS.get(kind, _SPEC_LINK_FIELD_DESCRIPTOR),)
    try:
        docs = get_store().list_documents()
    except Exception:
        return None
    for doc in docs:
        if doc.get("scope") != "spec":
            continue
        if any(doc.get(f) == target_id for f in fields):
            return doc
    return None


def _spec_exists_for_op(op_id: str) -> bool:
    return _spec_doc_for_target(op_id, "operation") is not None


def _fire_review_due_trigger(target_id: str, target_kind: str, old_state: str,
                             new_state: str, *, target_title: str = "",
                             has_spec: bool = False, gated: bool = False,
                             is_completion: "Optional[bool]" = None) -> None:
    import review_spine
    if is_completion is None:
        bindings = review_spine.review_bindings_for_transition(
            target_kind, old_state, new_state, has_spec=has_spec, gated=gated)
    elif is_completion:
        bindings = review_spine.review_bindings_for_completion(
            has_spec=has_spec, gated=gated)
    else:
        bindings = []
    if not bindings:
        return
    triggers_dir = _get_triggers_dir()
    os.makedirs(triggers_dir, exist_ok=True)
    addressable = True
    try:
        core._find_approval_target(load_project(), target_id)
    except BaseException:
        addressable = False
    parts = []
    for b in bindings:
        if b["review"] == review_spine.REVIEW_ATTAINMENT:
            if not addressable:
                parts.append(
                    f"目的達成レビュー: {target_id} は目的達成レビューの承認経路が"
                    f"引けない種類の target なので、`/beacon-review-run --type "
                    f"attainment --target <この種類に対応したら使えます>` は今は"
                    f"実行できません (完了主張の記録は残っています)。")
            elif b.get("gated"):
                parts.append(
                    f"目的達成レビュー (target が目的を果たしたか、証拠は独立 judge・"
                    f"verdict は人間): {target_id} の完了は承認待ちです。"
                    f"`/beacon-review-run --type attainment --target {target_id}` で"
                    f"文脈ゼロの独立 judge に SPEC × 実コードを検証させ証拠を作り、"
                    f"人間が `beacon target approve` で確定してください。")
            else:
                parts.append(
                    f"目的達成レビュー (target が目的を果たしたか、証拠は独立 judge・"
                    f"verdict は人間): 完了主張がゲートを経ずに適用されました。"
                    f"`/beacon-review-run --type attainment --target {target_id}` で"
                    f"独立 judge に振り返り証拠を作らせ、次からは `beacon milestone done "
                    f"{target_id} --review` でゲート経由に。")
        elif b["review"] == review_spine.REVIEW_PHILOSOPHY:
            spec_doc = _spec_doc_for_target(target_id, target_kind)
            doc_id = (spec_doc or {}).get("doc_id", "")
            if doc_id and addressable:
                parts.append(
                    f"思想レビュー (実装が原典 = SPEC / vision の精神通りか、助言・非 "
                    f"blocking): `/beacon-review-run --type philosophy --origin-doc "
                    f"{doc_id} --target {target_id}` で文脈ゼロの独立 judge に SPEC を"
                    f"渡し {target_id} の実装 drift を確認してください。")
            elif not doc_id:
                parts.append(
                    f"思想レビュー (実装が原典 = SPEC / vision の精神通りか、助言・非 "
                    f"blocking): {target_id} の SPEC doc を解決できなかったため完全な"
                    f"呼び出しを組み立てられません。`beacon doc list --scope spec` で"
                    f"原典の doc-id を確認し、`/beacon-review-run --type philosophy "
                    f"--origin-doc <その doc-id> --target {target_id}` を実行して"
                    f"ください。")
            else:
                parts.append(
                    f"思想レビュー (実装が原典 = SPEC / vision の精神通りか、助言・非 "
                    f"blocking): 原典は {doc_id} ですが、{target_id} は `--target` で"
                    f"差分を集められない種類の target なので、そのまま実行できる"
                    f"呼び出しを組み立てられません。artifact 源を自分で選んで "
                    f"`/beacon-review-run --type philosophy --origin-doc {doc_id} "
                    f"--diff-ref <base...head>` のように実行してください "
                    f"(whole-target 収集の対応種類を広げるのは別の作業)。")
    import datetime
    trigger_data = {
        "name": f"review-due-{target_id}",
        "kind": "review-due",
        "target_id": target_id,
        "target_kind": target_kind,
        "old_state": old_state,
        "new_state": new_state,
        "bindings": [b["review"] for b in bindings],
        "gated": gated,
        "message": f"{target_id} \"{target_title}\" が {old_state} -> {new_state} "
                   f"(完了主張) に遷移しました。節目のレビュー: " + " / ".join(parts),
        "created_at": datetime.datetime.now().isoformat(),
    }
    trigger_path = os.path.join(triggers_dir, f"review-due-{target_id}.json")
    with open(trigger_path, "w", encoding="utf-8") as f:
        json.dump(trigger_data, f, ensure_ascii=False)
        f.write("\n")


def _stdin_is_a_terminal() -> bool:
    try:
        return bool(sys.stdin) and sys.stdin.isatty()
    except Exception:
        return False


def _ai_runtime_marker_present() -> bool:
    return bool((os.environ.get("CLAUDECODE", "") or "").strip())


def _human_claim_corroborated() -> bool:
    return (_session_kind_is_human() and _stdin_is_a_terminal()
            and not _ai_runtime_marker_present())


def human_session_signal() -> str:
    return "human-session" if _human_claim_corroborated() else "human-session-unverified"


def human_claim_provenance() -> dict:
    tty = _stdin_is_a_terminal()
    marker = _ai_runtime_marker_present()
    corroborated = _session_kind_is_human() and tty and not marker
    return {"signal": "human-session" if corroborated else "human-session-unverified",
            "stdin_tty": tty, "ai_runtime_marker": marker}


def _session_kind_is_human() -> bool:
    return (os.environ.get("BEACON_SESSION_KIND", "") or "").strip().lower() == "human"


def _ai_session_direct_completion_ban_active() -> bool:
    if os.environ.get("BEACON_TARGET_COMPLETE_USER_OVERRIDE", "") == "1":
        return False
    return not _session_kind_is_human()


def _self_close_ban_refuse(target_id: str, action: str, retry_cmd: str) -> None:
    print(
        f"Error: {action} directly from an AI session is refused "
        "(ms-142 T3 anti-self-close gate — completion needs a human signal).\n"
        "  Paths forward (= one of these):\n"
        f"    1. BEACON_TARGET_COMPLETE_USER_OVERRIDE=1 {retry_cmd}\n"
        "       (explicit one-off user opt-in for this completion)\n"
        "    2. BEACON_SESSION_KIND=human — declare the session human-driven, "
        "then re-run.",
        file=sys.stderr,
    )
    sys.exit(2)


def _gate_target_class(data: dict, kind: str) -> None:
    try:
        occupation.assert_target_class_owned(data, kind)
    except occupation.TargetClassProfessionError as e:
        print(f"Error: {e}", file=sys.stderr)
        sys.exit(1)


def _get_bus_budget_path() -> str:
    override = os.environ.get("BEACON_BUS_BUDGET_PATH", "").strip()
    if override:
        return override
    beacon_dir = os.path.dirname(get_project_file()) or ".beacon"
    return os.path.join(beacon_dir, "bus-budget.json")


def _read_bus_budget() -> Optional[dict]:
    path = _get_bus_budget_path()
    if not os.path.exists(path):
        return None
    try:
        with open(path, "r", encoding="utf-8") as f:
            return json.load(f)
    except (OSError, json.JSONDecodeError):
        return None


def _write_bus_budget(data: dict) -> None:
    path = _get_bus_budget_path()
    os.makedirs(os.path.dirname(path), exist_ok=True)
    with open(path, "w", encoding="utf-8") as f:
        json.dump(data, f, ensure_ascii=False, indent=2)


_BUS_DEDUP_WINDOW_DEFAULT = 90
_BUS_SENT_LOG_MAX = 30


def _get_bus_sent_log_path() -> str:
    override = os.environ.get("BEACON_BUS_SENT_LOG_PATH", "").strip()
    if override:
        return override
    beacon_dir = os.path.dirname(get_project_file()) or ".beacon"
    return os.path.join(beacon_dir, "bus-sent-log.json")


def _read_bus_sent_log() -> list:
    path = _get_bus_sent_log_path()
    if not os.path.exists(path):
        return []
    try:
        with open(path, "r", encoding="utf-8") as f:
            data = json.load(f)
        return data if isinstance(data, list) else []
    except (OSError, json.JSONDecodeError):
        return []


def _write_bus_sent_log(entries: list) -> None:
    path = _get_bus_sent_log_path()
    os.makedirs(os.path.dirname(path), exist_ok=True)
    with open(path, "w", encoding="utf-8") as f:
        json.dump(entries[-_BUS_SENT_LOG_MAX:], f, ensure_ascii=False, indent=2)


def _bus_dedup_window_seconds() -> int:
    raw = os.environ.get("BEACON_BUS_DEDUP_WINDOW_SEC", "").strip()
    if raw:
        try:
            return int(raw)
        except ValueError:
            return _BUS_DEDUP_WINDOW_DEFAULT
    return _BUS_DEDUP_WINDOW_DEFAULT


def _bus_send_fingerprint(
    *, project_id: str, channel: str, recipient: str,
    recipient_user: str, payload_raw: str,
) -> str:
    basis = "|".join([
        project_id or "", channel or "", recipient or "",
        recipient_user or "", payload_raw or "",
    ])
    return hashlib.sha256(basis.encode("utf-8")).hexdigest()[:16]


def _bus_find_recent_send(
    entries: list, fingerprint: str, window_sec: int, now: float,
) -> Optional[dict]:
    if window_sec <= 0 or not fingerprint:
        return None
    for e in reversed(entries):
        if e.get("fingerprint") != fingerprint:
            continue
        try:
            ts = float(e.get("ts") or 0)
        except (TypeError, ValueError):
            return None
        return e if (now - ts) <= window_sec else None
    return None


def _bus_recent_send_record(fingerprint: str, event: dict) -> None:
    if not fingerprint:
        return
    try:
        log = _read_bus_sent_log()
        log.append({
            "fingerprint": fingerprint,
            "ts": time.time(),
            "event": event,
            "event_id": (event or {}).get("event_id", ""),
        })
        _write_bus_sent_log(log)
    except Exception:
        pass


def dm_sent_rows(events: list, my_sid: str, limit: int = 20) -> list:
    mine = [
        e for e in (events or [])
        if str((e or {}).get("sender_session_id") or "") == (my_sid or "")
    ]
    mine.sort(key=lambda e: str((e or {}).get("created_at") or ""), reverse=True)
    mine = mine[: max(int(limit), 0)] if limit else mine
    rows = []
    for e in mine:
        p = (e or {}).get("payload") or {}
        _rsid = p.get("recipient_session_id") or ""
        _ruid = p.get("recipient_user_id") or ""
        rows.append({
            "event_id": (e or {}).get("event_id", ""),
            "recipient_session_id": _rsid,
            "recipient_user_id": _ruid,
            "recipient": _rsid or _ruid or "",
            "text": p.get("text") or "",
            "created_at": (e or {}).get("created_at", ""),
            "delivered_at": (e or {}).get("delivered_at", ""),
            "opened_at": (e or {}).get("opened_at", ""),
            "duplicate": False,
        })
    seen: dict = {}
    for r in rows:
        seen[(r["recipient"], r["text"])] = seen.get(
            (r["recipient"], r["text"]), 0) + 1
    for r in rows:
        if seen.get((r["recipient"], r["text"]), 0) > 1:
            r["duplicate"] = True
    return rows


def _bus_auto_execute_channels(data: dict) -> list:
    raw = data.get("bus_auto_execute_channels")
    if not isinstance(raw, list):
        return []
    return [c for c in raw if isinstance(c, str) and c]


def _row_owner_identity(row: dict) -> Tuple[str, str]:
    uid = str(row.get("user_id") or "").strip()
    actor = row.get("actor") if isinstance(row.get("actor"), dict) else {}
    email = str(actor.get("email") or "").strip()
    return (uid, email)


def _identity_matches(a: Tuple[str, str], b: Tuple[str, str]) -> bool:
    a_uid, a_email = a
    b_uid, b_email = b
    if a_uid and b_uid and a_uid == b_uid:
        return True
    if a_email and b_email and a_email == b_email:
        return True
    return False


def _find_stale_recipient_identity(
    recipient: str, helpers
) -> Optional[Tuple[str, str]]:
    try:
        rows = helpers.discover_and_aggregate(healthy=False, since_min=1440)
    except Exception:
        return None
    for row in rows:
        if row.get("session_id") == recipient:
            ident = _row_owner_identity(row)
            if ident[0] or ident[1]:
                return ident
            return None
    return None


def _find_swap_candidate(
    stale_recipient: str,
    healthy_rows: list,
    helpers,
) -> Optional[dict]:
    stale_ident = _find_stale_recipient_identity(stale_recipient, helpers)
    if stale_ident is None:
        return None
    matches = []
    for row in healthy_rows:
        if row.get("session_id") == stale_recipient:
            continue
        if _identity_matches(_row_owner_identity(row), stale_ident):
            matches.append(row)
    if len(matches) == 1:
        return matches[0]
    return None


def _resolve_recipient_email_via_self_sessions(recipient: str) -> str:
    if not recipient:
        return ""
    try:
        client, _config = _get_api_client()
    except BaseException:
        return ""
    try:
        my_sessions = client.list_user_sessions(since_minutes=1440)
    except Exception:
        return ""
    try:
        caller_uid, caller_email, _ = _resolve_creator_identity()
    except Exception:
        caller_uid, caller_email = "", ""
    caller_uid = str(caller_uid or "").strip()
    caller_email = str(caller_email or "").strip()
    for s in my_sessions or []:
        if s.get("session_id") != recipient:
            continue
        row_uid = str(s.get("user_id") or "").strip()
        row_email = str((s.get("actor") or {}).get("email") or "").strip()
        if caller_uid and row_uid and row_uid == caller_uid:
            return row_email or caller_email or ""
        return row_email
    return ""


def _make_notice(
    advise: Optional[Callable[[str], None]],
) -> Callable[[str], None]:
    return advise if advise is not None else (
        lambda m: print(m, file=sys.stderr))


_BACKLOG_STALE_SECONDS = int(
    os.environ.get("BEACON_BUS_BACKLOG_STALE_SECONDS", "180") or "180")
_BACKLOG_LOOKBACK_HOURS = int(
    os.environ.get("BEACON_BUS_BACKLOG_LOOKBACK_HOURS", "48") or "48")


def _recipient_backlog_advisory(
    recipient: str, project_id: str, *, now=None,
) -> Optional[str]:
    if os.environ.get("BEACON_BUS_NO_BACKLOG_CHECK", "") == "1" or not project_id:
        return None
    import datetime as _dt
    if now is None:
        now = _dt.datetime.now(_dt.timezone.utc)
    try:
        client, _config = _get_api_client()
        since = (now - _dt.timedelta(hours=_BACKLOG_LOOKBACK_HOURS)).strftime(
            "%Y-%m-%dT%H:%M:%S.%fZ")
        events = client.list_unread_bus_events(
            project_id, recipient, since=since, limit=100)
    except (Exception, SystemExit):
        return None
    if not isinstance(events, list):
        return None
    stale = []
    for e in events:
        if not isinstance(e, dict) or e.get("opened_at"):
            continue
        created = str(e.get("created_at") or "")
        if not created:
            continue
        try:
            age = (now - _dt.datetime.fromisoformat(
                created.replace("Z", "+00:00"))).total_seconds()
        except Exception:
            continue
        if age > _BACKLOG_STALE_SECONDS:
            stale.append(created)
    if not stale:
        return None
    stale.sort()
    return (
        f"⚠ recipient session {recipient[:24]}… is LIVE but not draining its "
        f"inbox: {len(stale)} message(s) addressed to it are unopened and older "
        f"than {_BACKLOG_STALE_SECONDS}s (oldest {stale[0]}). It is polling but "
        f"not consuming — your DM may sit undelivered (sent✓ delivered✗). The "
        f"receiver likely needs a `/mcp` reconnect to resume consuming its "
        f"inbox. (Set BEACON_BUS_NO_BACKLOG_CHECK=1 to suppress this check.)"
    )


def _resolve_recipient_live(
    recipient: str, channel: str,
    advise: Optional[Callable[[str], None]] = None,
) -> Tuple[str, Optional[str]]:
    _notice = _make_notice(advise)
    if channel != "dm" or not recipient:
        return (recipient, None, "")
    if os.environ.get("BEACON_BUS_NO_LIVE_CHECK", "") == "1":
        return (recipient, None, _resolve_recipient_email_via_self_sessions(recipient))

    try:
        import importlib
        helpers = importlib.import_module(
            "beacon_cli.skills_helpers.dm_discover"
        )
    except Exception:
        return (recipient, None, _resolve_recipient_email_via_self_sessions(recipient))

    _diag = io.StringIO()
    try:
        with contextlib.redirect_stdout(_diag), contextlib.redirect_stderr(_diag):
            rows = helpers.discover_and_aggregate(healthy=True, since_min=10)
    except (Exception, SystemExit) as exc:
        if isinstance(exc, SystemExit):
            _detail = (_diag.getvalue().strip().splitlines() or [""])[0]
            _notice(
                "生存確認を省きました (相手が今も居るかは未確認): "
                + (_detail or type(exc).__name__)
                + " — 送信そのものは続行します。")
        return (recipient, None, _resolve_recipient_email_via_self_sessions(recipient))

    for row in rows:
        if row.get("session_id") == recipient:
            row_email = str((row.get("actor") or {}).get("email") or "")
            if not row_email:
                row_email = _resolve_recipient_email_via_self_sessions(recipient)
            _backlog = _recipient_backlog_advisory(
                recipient, str(row.get("project_id") or ""))
            if _backlog:
                _notice(_backlog)
            return (recipient, None, row_email)

    swap_disabled = os.environ.get("BEACON_BUS_NO_AUTO_SWAP", "") == "1"
    candidate = None
    if not swap_disabled:
        candidate = _find_swap_candidate(recipient, rows, helpers)

    if candidate is not None:
        new_sid = str(candidate.get("session_id") or "")
        actor = candidate.get("actor") or {}
        ident_hint = (
            actor.get("email")
            or actor.get("machine")
            or actor.get("agent")
            or "(unknown owner)"
        )
        notice = (
            f"recipient {recipient[:24]}… is stale; auto-swapped to "
            f"{new_sid[:24]}… (owner={ident_hint}, single live match)"
        )
        _notice(f"⇄ {notice}")
        swap_email = str(actor.get("email") or "")
        if not swap_email:
            swap_email = _resolve_recipient_email_via_self_sessions(new_sid)
        return (new_sid, notice, swap_email)

    if os.environ.get("BEACON_BUS_REFUSE_STALE", "") == "1":
        print(
            f"Error: recipient session {recipient[:24]}… is not in the "
            f"live+healthy directory and BEACON_BUS_REFUSE_STALE=1 is set."
            f" Refusing to send into a dead or unreachable session. Use "
            f"`/beacon-dm-send` Skill to re-discover a live recipient, or"
            f" unset the env to fall back to soft-warn.",
            file=sys.stderr,
        )
        sys.exit(1)

    _notice(
        f"⚠ recipient session {recipient[:24]}… is not in the live+healthy "
        f"directory. The send will proceed, but the target may be dead or "
        f"unreachable. Consider `/beacon-dm-send` Skill which re-discovers "
        f"on every send. (Set BEACON_BUS_NO_LIVE_CHECK=1 to suppress, "
        f"BEACON_BUS_REFUSE_STALE=1 to hard-refuse instead.)"
    )
    return (recipient, None, _resolve_recipient_email_via_self_sessions(recipient))


DAY_NAMES = {"mon": 0, "tue": 1, "wed": 2, "thu": 3, "fri": 4, "sat": 5, "sun": 6,
             "monday": 0, "tuesday": 1, "wednesday": 2, "thursday": 3,
             "friday": 4, "saturday": 5, "sunday": 6}


def _get_retro_day():
    try:
        data = load_project()
        day_str = data.get("retro_day", "friday").lower()
        return DAY_NAMES.get(day_str, 4)
    except Exception:
        return 4


def _last_reviewed_week() -> Optional[str]:
    project_dir = os.path.dirname(get_project_file())
    reviewed_path = os.path.join(project_dir, "retro", ".reviewed")
    try:
        with open(reviewed_path, "r", encoding="utf-8") as f:
            return f.read().strip() or None
    except (FileNotFoundError, IOError):
        return None


def _most_recent_retro_day_on_or_before(today, retro_day_idx: int):
    import datetime as _dt
    delta = (today.weekday() - retro_day_idx) % 7
    return today - _dt.timedelta(days=delta)


def _resolve_content_input(content: str) -> str:
    if content == "-":
        if sys.stdin.isatty():
            print("Error: --content - は stdin からの読み込みを意味します", file=sys.stderr)
            print("       pipe で渡してください: cat file.md | beacon doc update <id>", file=sys.stderr)
            print("       または --content フラグを省略して stdin から渡してください", file=sys.stderr)
            sys.exit(1)
        return sys.stdin.read()
    if not content and not sys.stdin.isatty():
        return sys.stdin.read()
    return content


def _load_local_documents() -> list[dict]:
    docs: list[dict] = []
    project_file = get_project_file()
    docs_dir = os.path.join(os.path.dirname(project_file), "documents")
    if not os.path.isdir(docs_dir):
        return docs
    for fname in os.listdir(docs_dir):
        if not fname.endswith(".md"):
            continue
        path = os.path.join(docs_dir, fname)
        try:
            with open(path, "r", encoding="utf-8") as f:
                raw = f.read()
        except OSError:
            continue
        meta: dict[str, str] = {}
        content = raw
        if raw.startswith("---\n"):
            try:
                _, fm, body = raw.split("---\n", 2)
                for line in fm.splitlines():
                    if ":" in line:
                        k, v = line.split(":", 1)
                        meta[k.strip()] = v.strip().strip('"').strip("'")
                content = body
            except ValueError:
                pass
        doc_id = meta.get("doc_id") or fname[:-3]
        docs.append({
            "doc_id": doc_id,
            "title": meta.get("title", fname[:-3]),
            "scope": meta.get("scope", "memo"),
            "milestone": meta.get("milestone", ""),
            "operation": meta.get("operation", ""),
            "content": content,
            "created_at": meta.get("created_at", ""),
            "updated_at": meta.get("updated_at", ""),
        })
    return docs


def _application_map_applies() -> bool:
    try:
        data = get_store().load_project()
    except Exception:
        return True
    return any((d.get("kind") or "") == "feature-map"
               for d in occupation.project_deliverables(data))


def _current_project_id() -> str:
    try:
        data = load_project()
    except Exception:
        data = {}
    pid = (data.get("id") or data.get("project_id") or "").strip()
    if pid:
        return pid
    try:
        cloud_path = _get_cloud_config_path()
        if os.path.exists(cloud_path):
            with open(cloud_path, "r", encoding="utf-8") as f:
                cloud_cfg = json.load(f)
            return (cloud_cfg.get("project_id") or "").strip()
    except Exception:
        pass
    return ""


DEFAULT_SCOPE = "memo"
VALID_SCOPES = ("core", "spec", "memo", "retro", "report")


def _get_docs_dir():
    project_dir = os.path.dirname(get_project_file()) or ".beacon"
    return os.path.join(project_dir, "documents")


def _parse_frontmatter(text):
    if not text.startswith("---"):
        return {}, text
    end = text.find("\n---", 3)
    if end == -1:
        return {}, text
    header = text[4:end]
    body = text[end + 4:].lstrip("\n")
    meta = {}
    lines = header.split("\n")
    i = 0
    while i < len(lines):
        line = lines[i]
        stripped = line.strip()
        i += 1
        if not stripped or stripped.startswith("#"):
            continue
        if stripped.startswith("- "):
            continue
        if ":" not in stripped:
            continue
        key, val = stripped.split(":", 1)
        key = key.strip()
        val = val.strip()
        if val:
            if val.startswith("[") and val.endswith("]"):
                inner = val[1:-1].strip()
                if not inner:
                    meta[key] = []
                else:
                    meta[key] = [
                        s.strip().strip('"').strip("'")
                        for s in inner.split(",")
                        if s.strip()
                    ]
            else:
                meta[key] = val
            continue
        items: list[str] = []
        while i < len(lines):
            next_stripped = lines[i].strip()
            if not next_stripped:
                i += 1
                continue
            if next_stripped.startswith("- "):
                items.append(next_stripped[2:].strip().strip('"').strip("'"))
                i += 1
                continue
            break
        meta[key] = items if items else ""
    return meta, body


def _read_local_doc(fpath):
    import datetime
    fname = os.path.basename(fpath)
    with open(fpath, "r", encoding="utf-8") as f:
        content = f.read()
    meta, body = _parse_frontmatter(content)
    scope = meta.get("scope", DEFAULT_SCOPE)
    milestone = meta.get("milestone", "")
    first_line = ""
    for line in body.split("\n"):
        line = line.strip()
        if line:
            first_line = line
            break
    title = first_line.lstrip("# ") if first_line.startswith("#") else fname[:-3]
    stat = os.stat(fpath)
    updated = datetime.datetime.fromtimestamp(stat.st_mtime).isoformat()
    operation = meta.get("operation", "")
    trek_id = meta.get("trek_id", "")
    result = {
        "doc_id": fname[:-3],
        "title": title,
        "scope": scope,
        "content": content,
        "updated_at": updated,
    }
    if milestone:
        result["milestone"] = milestone
    if operation:
        result["operation"] = operation
    if trek_id:
        result["trek_id"] = trek_id
    if meta.get("format"):
        result["format"] = meta["format"]
    if meta.get("status"):
        result["status"] = meta["status"]
    for k in ("trashed_at", "trashed_by", "trash_reason"):
        if meta.get(k):
            result[k] = meta[k]
    return result



def _doc_slug(title):
    slug = re.sub(r"[^\w]+", "-", title.lower()).strip("-")
    slug = re.sub(r"-+", "-", slug)
    return slug or "untitled"

def _add_frontmatter(content, scope, milestone="", operation="", trek_id="",
                     drop_milestone=False, drop_operation=False, target="",
                     doc_format="", drop_target=False):
    import work_model
    meta, body = _parse_frontmatter(content)
    meta["scope"] = scope
    if doc_format and doc_format != "markdown":
        meta["format"] = doc_format
    if drop_milestone:
        meta.pop("milestone", None)
    elif milestone:
        meta["milestone"] = milestone
    if drop_operation:
        meta.pop("operation", None)
    elif operation:
        meta["operation"] = operation
    if trek_id:
        meta["trek_id"] = trek_id
    if drop_target:
        prior = meta.pop("target", "")
        prior_legacy = work_model.legacy_link_key_for(prior)
        if prior_legacy:
            meta.pop(prior_legacy, None)
    elif target:
        meta["target"] = target
        legacy_key = work_model.legacy_link_key_for(target)
        if legacy_key:
            meta[legacy_key] = target
    lines = ["---"]
    for k, v in meta.items():
        if isinstance(v, list):
            quoted = ", ".join(f'"{item}"' for item in v)
            lines.append(f"{k}: [{quoted}]")
        else:
            lines.append(f"{k}: {v}")
    lines.append("---")
    lines.append("")
    return "\n".join(lines) + body


def rewrite_document_body(doc_id, new_body, create_as=None):
    existing = get_store().get_document(doc_id)
    if not existing:
        if not create_as:
            return False
        title = create_as.get("title") or doc_id
        content = _add_frontmatter(new_body,
                                   create_as.get("scope") or DEFAULT_SCOPE)
        if _is_cloud_mode():
            client, config = _get_api_client()
            client.put_document(config["project_id"], doc_id, title, content)
        else:
            docs_dir = _get_docs_dir()
            os.makedirs(docs_dir, exist_ok=True)
            with open(os.path.join(docs_dir, f"{doc_id}.md"), "w",
                      encoding="utf-8") as f:
                f.write(content)
        return True
    title = existing.get("title", "") or doc_id
    content = _add_frontmatter(
        new_body,
        existing.get("scope", DEFAULT_SCOPE),
        existing.get("milestone", "") or "",
        existing.get("operation", "") or "",
        existing.get("trek_id", "") or "",
        target=existing.get("target", "") or "",
    )
    if _is_cloud_mode():
        client, config = _get_api_client()
        client.update_document(config["project_id"], doc_id, title, content)
    else:
        docs_dir = _get_docs_dir()
        with open(os.path.join(docs_dir, f"{doc_id}.md"), "w", encoding="utf-8") as f:
            f.write(content)
    return True


def _validate_link_target_exists(target: str) -> None:
    if target and not occupation.is_valid_link_target(load_project(), target):
        kind = work_model.target_kind(target or "")
        print(f"Error: {kind} not found: {target}. "
              f"Run 'beacon {kind} list' to see valid IDs.", file=sys.stderr)
        sys.exit(1)

def _now_iso() -> str:
    import datetime
    return datetime.datetime.now(datetime.timezone.utc).strftime("%Y-%m-%dT%H:%M:%SZ")

def _split_frontmatter_raw(content: str) -> tuple[str, str]:
    if not content.startswith("---"):
        return "", content
    end = content.find("\n---", 3)
    if end == -1:
        return "", content
    body_start = end + 4
    raw = content[:body_start]
    body = content[body_start:]
    stripped = body.lstrip("\n")
    raw += body[: len(body) - len(stripped)]
    return raw, stripped

def _load_table_model(doc_id: str):
    import table_doc
    existing = get_store().get_document(doc_id)
    if not existing:
        print(f"Document not found: {doc_id}", file=sys.stderr)
        sys.exit(3)
    content = existing.get("content", "")
    if not table_doc.is_table_content(content):
        print(f"Error: {doc_id} は table-doc ではありません (format: table のみ対応)",
              file=sys.stderr)
        sys.exit(1)
    try:
        model = table_doc.parse_table(content)
    except table_doc.TableDocError as exc:
        print(f"Error: table 構造が壊れています: {exc}", file=sys.stderr)
        sys.exit(1)
    return content, existing.get("title", doc_id), model

def _write_table_model(doc_id: str, title: str, old_content: str, model) -> None:
    import table_doc
    raw_fm, _ = _split_frontmatter_raw(old_content)
    new_body = table_doc.serialize_table_body(title, model)
    new_content = raw_fm + new_body if raw_fm else new_body
    if _is_cloud_mode():
        client, config = _get_api_client()
        client.update_document(config["project_id"], doc_id, title, new_content)
    else:
        docs_dir = _get_docs_dir()
        fpath = os.path.join(docs_dir, f"{doc_id}.md")
        with open(fpath, "w", encoding="utf-8") as f:
            f.write(new_content)

def _persist_table_doc(*, title, columns, scope, milestone="", operation="",
                       trek_id="", target="", doc_id=""):
    import table_doc
    import table_type
    import work_model
    table_type.validate_column_types(columns if isinstance(columns, list) else [])
    model = table_doc.new_table(columns)
    if target:
        _validate_link_target_exists(target)
    if scope == "core":
        milestone = milestone or None
    body = table_doc.serialize_table_body(title, model)
    content = _add_frontmatter(body, scope, milestone or "", operation or "",
                               trek_id or "", target=target or "",
                               doc_format=table_doc.TABLE_FORMAT)
    if _is_cloud_mode():
        client, config = _get_api_client()
        if doc_id:
            result = client.update_document(config["project_id"], doc_id, title, content)
        else:
            result = client.create_document(config["project_id"], title, content)
        doc_id = result["doc_id"]
    else:
        docs_dir = _get_docs_dir()
        os.makedirs(docs_dir, exist_ok=True)
        if not doc_id:
            doc_id = _doc_slug(title)
        fpath = os.path.join(docs_dir, f"{doc_id}.md")
        with open(fpath, "w", encoding="utf-8") as f:
            f.write(content)
    data = load_project()
    today = _now_iso()
    if scope != "core":
        link = target or operation or milestone or ""
        if link:
            rec = occupation.record_target_entry(
                data, link, description=f"table-doc create: {title} ({scope})",
                source="auto", date=today, revision_id=doc_id or "")
            if rec.get("recorded"):
                save_project(data)
    return doc_id, model


def _actor_str() -> str:
    try:
        import agent as _agent_for_actor
        act = _agent_for_actor.get_actor()
        m, a = act.get("machine", ""), act.get("agent", "")
        return f"{m}/{a}" if (m or a) else ""
    except Exception:
        return ""

def _sales_skill_nudge(what: str, skill: str, detail: str) -> None:
    if os.environ.get("BEACON_SALES_SKILL_CALL") == "1":
        return
    print(f"💡 {what}は {skill} で対話的に進めると{detail}。"
          f"このまま直接続行します (master=人間)。", file=sys.stderr)


def _today_iso() -> str:
    return _now_iso()[:10]


def _parse_number(raw: str, flag: str):
    if not raw or not raw.strip():
        return None
    try:
        val = float(raw)
        return int(val) if val.is_integer() else val
    except ValueError:
        print(f"Error: {flag} must be a number, got {raw!r}", file=sys.stderr)
        sys.exit(1)

def _maybe_record_milestone_occupation_event(
        data, target_id, *, event_type, session_id, machine, agent, reason=""):
    if work_model.target_kind(target_id) != "milestone":
        return
    core.milestone_record_occupation_event(
        data, ms_id=target_id, event_type=event_type, session_id=session_id,
        machine=machine, agent=agent, reason=reason)


def _release_occupation_for_transition(data, target_id, *, reason):
    sid = _resolve_session_id() or ""
    try:
        import agent as _agent_for_release
        actor = _agent_for_release.get_actor()
    except Exception:
        actor = {}
    try:
        _rec, released = core.release_occupation(data, target_id, reason=reason)
    except ValueError:
        return
    if released:
        _maybe_record_milestone_occupation_event(
            data, target_id, event_type="release", session_id=sid,
            machine=actor.get("machine", ""), agent=actor.get("agent", ""),
            reason=reason)
        if released.get("session_id") and released.get("session_id") == sid:
            _clear_working_target_declaration(target_id, sid)


def _declare_working_target_for_claim(target_id, rec) -> None:
    sid = _resolve_session_id() or ""
    if not sid:
        return
    title = ""
    if isinstance(rec, dict):
        title = str(rec.get("label") or rec.get("title") or "")
    try:
        client, config = _get_api_client()
        if _refuse_prod_write_from_tests(config):
            return
        project_id = _resolve_bus_project_id(config)
        if not project_id:
            return
        client.upsert_session_intent(project_id, sid, working_target={
            "target": {"kind": work_model.target_kind(target_id),
                       "id": target_id, "title": title},
        })
    except BaseException:
        return


def _clear_working_target_declaration(target_id, sid) -> None:
    try:
        client, config = _get_api_client()
        if _refuse_prod_write_from_tests(config):
            return
        project_id = _resolve_bus_project_id(config)
        if not project_id:
            return
        s = client.get_session(project_id, sid) or {}
        cur = ((((s.get("intent") or {}).get("working_target") or {})
                .get("target") or {}).get("id") or "")
        if cur == target_id:
            client.upsert_session_intent(project_id, sid, working_target={})
    except BaseException:
        return


def _refuse_prod_write_from_tests(config) -> bool:
    import cloud_write_guard
    return cloud_write_guard.prod_test_write_blocked(
        str((config or {}).get("api_url") or ""))


def _claim_occupation_for_work(data, target_id) -> bool:
    sid = _resolve_session_id() or ""
    if not sid:
        return False
    try:
        import agent as _agent_for_claim
        actor = _agent_for_claim.get_actor()
    except Exception:
        actor = {}
    try:
        _rec, previous = core.claim_occupation(
            data, target_id, session_id=sid,
            machine=actor.get("machine", ""), agent=actor.get("agent", ""))
    except ValueError:
        return False
    _declare_working_target_for_claim(target_id, _rec)
    if previous and previous.get("session_id") and \
            previous.get("session_id") != sid:
        prev_sid = previous.get("session_id", "?")
        prev_machine = previous.get("machine", "?")
        print(
            f"  [occupation] {target_id} は別セッション {prev_sid[:12]}... "
            f"({prev_machine}, claimed_at: {previous.get('claimed_at', '?')}) が "
            f"作業中でした。この claim を上書きしました (soft claim = last-writer-wins)。"
            f"旧セッションは自分の claim が有効と思っている可能性があります — "
            f"まだ動いているなら beacon dm で調整してください (二重作業防止)。",
            file=sys.stderr,
        )
    return True

def _print_evidence_guidance(eid: str, target_id: str) -> None:
    verdicts = "|".join(_ta.REVIEW_EVIDENCE_VERDICTS)
    print(f"  独立証拠 (= 承認の前提, ms-119/e-4205): "
          f"`beacon review context --type attainment --target {target_id}` で判定を"
          f"生成し、")
    print(f"    `beacon target attach-review-evidence {eid} --verdict <{verdicts}> "
          f"--summary <text>` で記録 (無ければ approve は --acknowledge-no-evidence を要求)")

def _spec_updated_at_for_target(target_id: str) -> Optional[str]:
    if not target_id:
        return None
    doc = _spec_doc_for_target(target_id, None)
    if not doc:
        return None
    return doc.get("updated_at") or None

def _spec_exists_for_ms(ms_id: str) -> bool:
    return _spec_doc_for_target(ms_id, "milestone") is not None

_REVIEW_DUE_REPO_SEP = "@"
_REVIEW_DUE_OWNER_SEP = "~"

LEGACY_REVIEW_DUE_TOLERANCE = (
    "リポジトリを名前に持たない旧式のトリガー / マーカーも受ける "
    "(既存のトリガーを孤児にしないため)。外してよいのは、.beacon/triggers/ に "
    "@ を含まない *-review-due-<数字>.json が 1 つも無くなったとき (dec-1fa0f755)。")


def review_due_filename(review_type: str, pr_number: str,
                        pr_repo: str = "") -> str:
    base = f"{review_type}-review-due-{pr_number}"
    repo = str(pr_repo or "").strip()
    if repo and not core.is_repo_slug(repo):
        repo = ""
    if not repo:
        return f"{base}.json"
    return (f"{base}{_REVIEW_DUE_REPO_SEP}"
            f"{repo.replace('/', _REVIEW_DUE_OWNER_SEP)}.json")


def parse_review_due_filename(filename: str):
    if not filename.endswith(".json"):
        return None
    stem = filename[: -len(".json")]
    repo = ""
    if _REVIEW_DUE_REPO_SEP in stem:
        stem, _sep, encoded = stem.partition(_REVIEW_DUE_REPO_SEP)
        repo = encoded.replace(_REVIEW_DUE_OWNER_SEP, "/")
    marker = _REVIEW_DUE_SUFFIX
    idx = stem.find(marker)
    if idx <= 0:
        return None
    review_type = stem[:idx]
    pr_number = stem[idx + len(marker):]
    if not review_type or not pr_number.isdigit():
        return None
    return (review_type, pr_number, repo)


def _fire_review_due_for_pr(review_type: str, label: str, pr_number: str,
                            pr_title: str, pr_url: str,
                            pr_repo: str = "") -> None:
    if not pr_number:
        return
    if not str(pr_number).strip().isdigit():
        print(f"Warning: PR 番号が数字ではないため review-due トリガーを書きません "
              f"({pr_number!r})。名前を読み戻せず、別の PR の関門に誤帰属する"
              f"ためです (ms-166 e-6971)。", file=sys.stderr)
        return
    try:
        triggers_dir = _get_triggers_dir()
        os.makedirs(triggers_dir, exist_ok=True)
        import datetime
        _name = review_due_filename(review_type, pr_number, pr_repo)
        trigger_data = {
            "name": _name[: -len(".json")],
            "kind": f"{review_type}-review-due",
            "pr_number": pr_number,
            "pr_repo": str(pr_repo or "").strip(),
            "pr_url": pr_url,
            "review": review_type,
            "message": (
                f"PR #{pr_number} \"{pr_title or pr_url}\" が作成されました "
                f"({label} の節目)。文脈ゼロの独立 judge に原典と差分を渡して "
                f"drift を確認してください: "
                f"`/beacon-review-run --type {review_type} --pr {pr_number}` "
                f"(または `beacon review context --type {review_type} --pr {pr_number}`)。"
            ),
            "created_at": datetime.datetime.now().isoformat(),
        }
        trigger_path = os.path.join(triggers_dir, _name)
        with open(trigger_path, "w", encoding="utf-8") as f:
            json.dump(trigger_data, f, ensure_ascii=False)
            f.write("\n")
    except OSError:
        return

def _clear_review_due_for_pr(review_type: str, pr_number: str,
                             pr_repo: str = "",
                             repo_confirmed: bool = False) -> None:
    if not pr_number:
        return
    repo = str(pr_repo or "").strip()
    triggers_dir = _get_triggers_dir()
    legacy = review_due_filename(review_type, pr_number, "")
    targets = []
    if repo:
        targets.append(review_due_filename(review_type, pr_number, repo))
    if (not repo) or repo_confirmed:
        targets.append(legacy)
    elif os.path.isfile(os.path.join(triggers_dir, legacy)):
        print(f"ℹ リポジトリを持たない旧式のレビュー未実施トリガー ({legacy}) は"
              f"残しました。この実行の {repo} は cwd から **推測した** 値なので、"
              f"旧式の印がこのリポジトリのものだと確かめられません。確かなら "
              f"`--repo {repo}` を明示して打ち直してください (ms-166 e-6971)。",
              file=sys.stderr)
    for name in targets:
        path = os.path.join(triggers_dir, name)
        try:
            if not os.path.isfile(path):
                continue
            os.remove(path)
        except OSError:
            continue
        if repo and name == legacy:
            print(f"ℹ リポジトリを持たない旧式のレビュー未実施トリガー "
                  f"({name}) を消しました。どのリポジトリの PR #{pr_number} に対して"
                  f"発火したものか記録が無いため、{repo} のものかは機械で区別でき"
                  f"ません (ms-166 e-6971)。", file=sys.stderr)

def _fire_pr_open_review_triggers(pr_number: str, pr_title: str, pr_url: str,
                                  pr_repo: str = "") -> None:
    if not pr_number:
        return
    import review_spine
    for tid, desc in review_spine.judge_run_review_types().items():
        if desc.get("fires_on") != "pr-open":
            continue
        _fire_review_due_for_pr(tid, desc.get("label", tid), pr_number, pr_title,
                                pr_url, pr_repo=pr_repo)


def _clear_pr_open_review_triggers(pr_number: str, pr_repo: str = "",
                                   repo_confirmed: bool = True) -> None:
    if not pr_number:
        return
    import review_spine
    for tid, desc in review_spine.judge_run_review_types().items():
        if desc.get("fires_on") != "pr-open":
            continue
        _clear_review_due_for_pr(tid, pr_number, pr_repo=pr_repo,
                                 repo_confirmed=repo_confirmed)
    forget_review_done_across_worktrees(pr_number)
    for marker in (reviewed_marker_paths(pr_number, pr_repo)
                   | issued_bundle_sha_paths(pr_number)):
        try:
            os.remove(marker)
        except OSError:
            continue


_REVIEW_DUE_SUFFIX = "-review-due-"

def _pr_open_review_nudge_pending_types(pr_number: str, pr_repo: str = "") -> list:
    pr_number = str(pr_number or "").strip()
    if not pr_number:
        return []
    pr_repo = str(pr_repo or "").strip()
    out: list = []
    try:
        for fn in sorted(os.listdir(_get_triggers_dir())):
            parsed = parse_review_due_filename(fn)
            if parsed is None:
                continue
            rtype, fn_pr, fn_repo = parsed
            if fn_pr != pr_number:
                continue
            if pr_repo and fn_repo and fn_repo != pr_repo:
                continue
            try:
                with open(os.path.join(_get_triggers_dir(), fn),
                          encoding="utf-8") as f:
                    rtype = json.load(f).get("review") or rtype
            except (OSError, ValueError):
                pass
            if rtype and rtype not in out:
                out.append(rtype)
    except OSError:
        return []
    done = _read_review_done_ledger().get((REF_KIND_PR, pr_number)) or []
    pr_repo = str(pr_repo or "").strip()
    if pr_repo:
        _repo_of = {str(r.get("review_type") or ""): str(r.get("pr_repo") or "").strip()
                    for r in review_done_provenance(pr_number)
                    if isinstance(r, dict)}
        done = [t for t in done
                if not _repo_of.get(t) or _repo_of.get(t) == pr_repo]
    subtracted = [t for t in out if t in done]
    if subtracted:
        _announce_review_ledger_subtraction(pr_number, subtracted)
        out = [t for t in out if t not in done]
    return out


def _announce_review_ledger_subtraction(pr_number: str, subtracted: list) -> None:
    prov = {r.get("review_type"): r for r in review_done_provenance(pr_number)
            if isinstance(r, dict)}
    _unknown_repo = [t for t in subtracted
                     if not str((prov.get(t) or {}).get("pr_repo") or "").strip()]
    _why = ("別の作業フォルダ、またはリポジトリ未記録の旧式の記録"
            if _unknown_repo else "別の作業フォルダ")
    lines = [f"ℹ PR #{pr_number} の独立レビュー {len(subtracted)} 件は、{_why}"
             f"で実施済みとして台帳に在るため関門から差し引きました:"]
    for t in sorted(subtracted):
        rec = prov.get(t) or {}
        who = rec.get("recorded_by") or "(出自不明)"
        when = rec.get("recorded_at") or "(時刻不明)"
        where = rec.get("recorded_in_cwd") or "(場所不明)"
        repo = rec.get("pr_repo") or "(リポジトリ未記録)"
        lines.append(f"    {t}: {repo} / {who} / {when} / {where}")
        if not rec:
            lines.append(f"      ⚠ この種別の記録に出自がありません "
                         f"(台帳ファイルが手で書かれた可能性)")
    print("\n".join(lines), file=sys.stderr)

def write_reviewed_marker(pr_number: str, pr_repo: str, reviewed_sha: str) -> None:
    reviewed_sha = str(reviewed_sha or "").strip()
    if not reviewed_sha:
        return
    try:
        os.makedirs(_get_triggers_dir(), exist_ok=True)
        path = _pr_open_reviewed_marker_path(pr_number, pr_repo)
        tmp = path + ".tmp"
        with open(tmp, "w", encoding="utf-8") as f:
            json.dump({"reviewed_sha": reviewed_sha,
                       "pr_number": str(pr_number or ""),
                       "pr_repo": str(pr_repo or "")}, f, ensure_ascii=False)
        os.replace(tmp, path)
    except OSError:
        return


def reviewed_marker_sha(pr_number: str, pr_repo: str = "") -> Optional[str]:
    for path in sorted(reviewed_marker_paths(pr_number, pr_repo)):
        try:
            with open(path, encoding="utf-8") as f:
                raw = f.read().strip()
        except OSError:
            continue
        try:
            rec = json.loads(raw)
        except ValueError:
            return ""
        if isinstance(rec, dict):
            return str(rec.get("reviewed_sha") or "").strip()
        return ""
    return None


def reviewed_marker_paths(pr_number: str, pr_repo: str = "") -> set:
    return {_pr_open_reviewed_marker_path(pr_number, pr_repo),
            _pr_open_reviewed_marker_path(pr_number)}


def _pr_open_reviewed_marker_path(pr_number: str, pr_repo: str = "") -> str:
    repo = str(pr_repo or "").strip()
    if not repo:
        return os.path.join(_get_triggers_dir(), f".reviewed-pr-{pr_number}")
    return os.path.join(
        _get_triggers_dir(),
        f".reviewed-pr-{pr_number}{_REVIEW_DUE_REPO_SEP}"
        f"{repo.replace('/', _REVIEW_DUE_OWNER_SEP)}")


_ISSUED_BUNDLE_DIR = "beacon-review-issued"


def _issued_bundle_dir() -> str:
    shared = _worktree_shared_dir()
    if shared:
        return os.path.join(shared, _ISSUED_BUNDLE_DIR)
    return _get_triggers_dir()


_ISSUER_SUBDIR_PREFIX = "from-"


def _issued_bundle_issuer_dir() -> str:
    origin = os.path.abspath(_get_triggers_dir())
    tag = hashlib.sha1(origin.encode("utf-8")).hexdigest()[:12]
    return os.path.join(_issued_bundle_dir(), f"{_ISSUER_SUBDIR_PREFIX}{tag}")


def _issued_bundle_prefix(pr_number: str) -> str:
    return f".issued-pr-{str(pr_number).strip()}."


def _issued_bundle_sha_path(pr_number: str, pr_repo: str = "",
                            review_type: str = "",
                            directory: Optional[str] = None) -> str:
    if directory is None:
        directory = _issued_bundle_issuer_dir()
    repo = str(pr_repo or "").strip()
    rt = str(review_type or "").strip() or "any"
    base = f"{_issued_bundle_prefix(pr_number)}{rt}"
    if not repo:
        return os.path.join(directory, base)
    return os.path.join(
        directory,
        f"{base}{_REVIEW_DUE_REPO_SEP}"
        f"{repo.replace('/', _REVIEW_DUE_OWNER_SEP)}")


def _issued_bundle_dirs_to_read() -> list:
    root = _issued_bundle_dir()
    dirs = []
    try:
        dirs = [os.path.join(root, n) for n in sorted(os.listdir(root))
                if n.startswith(_ISSUER_SUBDIR_PREFIX)
                and os.path.isdir(os.path.join(root, n))]
    except OSError:
        pass
    legacy = _get_triggers_dir()
    if legacy not in dirs:
        dirs.append(legacy)
    return dirs


def write_issued_bundle_sha(pr_number: str, pr_repo: str,
                            review_type: str, head_sha: str) -> None:
    sha = str(head_sha or "").strip()
    if not sha or not pr_number:
        return
    try:
        path = _issued_bundle_sha_path(pr_number, pr_repo, review_type)
        os.makedirs(os.path.dirname(path), exist_ok=True)
        with open(path, "w", encoding="utf-8") as f:
            f.write(sha + "\n" + os.path.abspath(_get_triggers_dir()) + "\n")
    except OSError:
        return


def issued_bundle_sha_paths(pr_number: str) -> set:
    num = str(pr_number or "").strip()
    if not num:
        return set()
    prefix = _issued_bundle_prefix(num)
    found: set = set()
    for tdir in _issued_bundle_dirs_to_read():
        try:
            found |= {os.path.join(tdir, name) for name in os.listdir(tdir)
                      if name.startswith(prefix)}
        except OSError:
            continue
    return found


def _read_issued_mark(path: str) -> tuple:
    try:
        with open(path, encoding="utf-8") as f:
            lines = f.read().splitlines()
    except (OSError, UnicodeDecodeError):
        return "", ""
    sha = lines[0].strip() if lines else ""
    if not (sha and is_commit_sha_shaped(sha)):
        return "", ""
    return sha, (lines[1].strip() if len(lines) > 1 else "")


def _issued_mark_in(directory: str, pr_number: str, pr_repo: str,
                    review_type: str) -> Optional[dict]:
    for repo in (pr_repo, ""):
        path = _issued_bundle_sha_path(pr_number, repo, review_type,
                                       directory=directory)
        sha, origin = _read_issued_mark(path)
        if not sha:
            continue
        try:
            mtime = os.path.getmtime(path)
        except OSError:
            mtime = 0.0
        return {"path": path, "sha": sha, "origin": origin, "mtime": mtime}
    return None


def issued_bundle_candidates(pr_number: str, pr_repo: str = "",
                             review_type: str = "") -> dict:
    found: dict = {}
    if not pr_number:
        return found
    for d in _issued_bundle_dirs_to_read():
        mark = _issued_mark_in(d, pr_number, pr_repo, review_type)
        if mark:
            found[d] = mark
    return found


def _own_issued_dirs() -> list:
    return [_issued_bundle_issuer_dir()]


def _describe_issued_mark(mark: dict) -> str:
    when = (time.strftime("%Y-%m-%d %H:%M", time.localtime(mark["mtime"]))
            if mark.get("mtime") else "時刻不明")
    origin = mark.get("origin") or ""
    if not origin:
        return f"{mark['sha'][:12]}  発行 {when} / 発行元不明 (旧い形式の印)"
    return f"{mark['sha'][:12]}  発行 {when} / {os.path.dirname(os.path.dirname(origin))}"


class IssuedBundleConflict(ValueError):
    pass


def _settle_issued_sha(pr_number: str, pr_repo: str,
                       review_type: str) -> tuple:
    cands = issued_bundle_candidates(pr_number, pr_repo, review_type)
    if not cands:
        return "", "", {}
    own_dirs = _own_issued_dirs()
    own = [cands[d] for d in own_dirs if d in cands]
    others = {d: m for d, m in cands.items() if d not in own_dirs}
    if own:
        mine = max(own, key=lambda m: m["mtime"])
        newer_elsewhere = {d: m for d, m in others.items()
                           if m["mtime"] > mine["mtime"] and m["sha"] != mine["sha"]}
        if newer_elsewhere:
            return "", "", {**{"(この作業フォルダ)": mine}, **newer_elsewhere}
        return mine["sha"], mine["path"], {}
    shas = {m["sha"] for m in others.values()}
    if len(shas) == 1:
        used = max(others.values(), key=lambda m: m["mtime"])
        return used["sha"], used["path"], {}
    return "", "", others


def consume_issued_bundle_mark(used_path: str) -> None:
    if not used_path:
        return
    try:
        os.remove(used_path)
    except OSError:
        return


def issued_bundle_sha(pr_number: str, pr_repo: str = "",
                      review_type: str = "") -> Optional[str]:
    sha, _used, conflict = _settle_issued_sha(pr_number, pr_repo, review_type)
    if conflict:
        raise IssuedBundleConflict(sorted({m["sha"] for m in conflict.values()}))
    return sha or None


_REVIEW_DONE_DIR = "beacon-review-done"

RECORDED_SHARED = "shared"
RECORDED_CWD_ONLY = "cwd-only"
RECORDED_FAILED = "failed"

TARGET_REVIEW_RECORD_EFFECT = (
    "--target 側は **助言としての記録** で、消えるのは促し (review-due) だけ "
    "—— 完了 / 承認はこの記録を読まない (完了を止める関門は目的達成レビューの"
    "人間承認だけ)"
)


def _worktree_shared_dir() -> Optional[str]:
    try:
        out = subprocess.run(
            ["git", "rev-parse", "--git-common-dir"],
            capture_output=True, text=True, timeout=5,
        )
    except (OSError, subprocess.SubprocessError) as exc:
        print(f"Warning: レビューの共有置き場 (実施台帳 / judge に渡した差分の印) を"
              f"解決できませんでした (git rev-parse 失敗: {type(exc).__name__})。"
              f"この cwd 限りの置き場に落ちます — fork で実施したレビューは親に"
              f"伝わりません。別の作業フォルダで review done を打つと、judge に"
              f"渡した差分ではなく「いまの PR head」が記録されます。",
              file=sys.stderr)
        return None
    if out.returncode != 0:
        return None
    path = (out.stdout or "").strip()
    if not path:
        return None
    return os.path.abspath(path)


def _review_done_dir() -> Tuple[str, bool]:
    shared = _worktree_shared_dir()
    if shared:
        return os.path.join(shared, _REVIEW_DONE_DIR), True
    return os.path.join(_get_triggers_dir(), _REVIEW_DONE_DIR), False


REF_KIND_PR = "pr"
REF_KIND_TARGET = "target"


def _review_done_marker_name(review_type: str, ref: str,
                             ref_kind: str = REF_KIND_PR) -> str:
    return f"{ref_kind}-{ref}-{review_type}.json"


def _read_review_done_ledger() -> dict:
    directory, _shared = _review_done_dir()
    out: dict = {}
    try:
        names = os.listdir(directory)
    except OSError:
        return {}
    for name in names:
        if not name.endswith(".json"):
            continue
        if not any(name.startswith(f"{k}-")
                   for k in (REF_KIND_PR, REF_KIND_TARGET)):
            continue
        try:
            with open(os.path.join(directory, name), encoding="utf-8") as f:
                rec = json.load(f)
        except (OSError, ValueError):
            continue
        if not isinstance(rec, dict):
            continue
        ref = str(rec.get("ref") or rec.get("pr") or "").strip()
        kind = str(rec.get("ref_kind") or REF_KIND_PR).strip() or REF_KIND_PR
        rtype = str(rec.get("review_type") or "").strip()
        if not ref or not rtype:
            continue
        types = out.setdefault((kind, ref), [])
        if rtype not in types:
            types.append(rtype)
    return out


def review_done_provenance(pr_number: str,
                           ref_kind: str = REF_KIND_PR) -> list:
    directory, _shared = _review_done_dir()
    pr_number = str(pr_number or "").strip()
    found = []
    try:
        names = sorted(os.listdir(directory))
    except OSError:
        return []
    prefix = f"{ref_kind}-{pr_number}-"
    for name in names:
        if not name.endswith(".json") or not name.startswith(prefix):
            continue
        try:
            with open(os.path.join(directory, name), encoding="utf-8") as f:
                rec = json.load(f)
        except (OSError, ValueError):
            continue
        if isinstance(rec, dict):
            found.append(rec)
    return found


def record_review_done_across_worktrees(review_type: str, pr_number: str,
                                        pr_repo: str = "",
                                        ref_kind: str = REF_KIND_PR,
                                        reviewed_sha: str = "") -> str:
    review_type = str(review_type or "").strip()
    pr_number = str(pr_number or "").strip()
    if not review_type or not pr_number:
        return RECORDED_FAILED
    directory, shared = _review_done_dir()
    path = os.path.join(
        directory, _review_done_marker_name(review_type, pr_number, ref_kind))
    record = {
        "ref": pr_number,
        "ref_kind": ref_kind,
        "pr": pr_number if ref_kind == REF_KIND_PR else "",
        "pr_repo": str(pr_repo or "").strip(),
        "reviewed_sha": str(reviewed_sha or "").strip(),
        "sha_pinned": bool(str(reviewed_sha or "").strip()),
        "review_type": review_type,
        "recorded_at": _now_iso_for_review_ledger(),
        "recorded_by": _actor_for_review_ledger(),
        "recorded_in_cwd": os.getcwd(),
        "shared": shared,
    }
    try:
        os.makedirs(directory, exist_ok=True)
        tmp = path + ".tmp"
        with open(tmp, "w", encoding="utf-8") as f:
            json.dump(record, f, ensure_ascii=False, indent=1, sort_keys=True)
        os.replace(tmp, path)
    except OSError as exc:
        print(f"Warning: レビュー実施を台帳に記録できませんでした ({exc})。"
              f"この cwd では review-due を解消しましたが、他の作業フォルダからは "
              f"未実施に見えます。", file=sys.stderr)
        return RECORDED_FAILED
    return RECORDED_SHARED if shared else RECORDED_CWD_ONLY


def _review_skips_log_path() -> str:
    return os.path.join(os.path.dirname(get_project_file()), "review-skips.jsonl")


def read_pr_review_skips(pr_number: str, pr_repo: str = "") -> list:
    pr_number = str(pr_number or "").strip()
    if not pr_number:
        return []
    pr_repo = str(pr_repo or "").strip()
    latest: dict = {}
    try:
        with open(_review_skips_log_path(), encoding="utf-8") as f:
            for line in f:
                line = line.strip()
                if not line:
                    continue
                try:
                    rec = json.loads(line)
                except ValueError:
                    continue
                if not isinstance(rec, dict):
                    continue
                if str(rec.get("ref_kind") or "pr").strip() != "pr":
                    continue
                if str(rec.get("ref") or "").strip() != pr_number:
                    continue
                rec_repo = str(rec.get("repo") or "").strip()
                if pr_repo and rec_repo and rec_repo != pr_repo:
                    continue
                rtype = str(rec.get("review_type") or "").strip()
                if not rtype:
                    continue
                if rec.get("waived_obligation") is False:
                    continue
                _gate = rec.get("gate") if isinstance(rec.get("gate"), dict) else {}
                if str(_gate.get("signal") or "") == "ai-session-unguarded":
                    continue
                latest[rtype] = {
                    "review_type": rtype,
                    "skipped_at_sha": str(rec.get("skipped_at_sha") or "").strip(),
                    "signal": str((rec.get("gate") or {}).get("signal") or ""),
                    "reason": str(rec.get("reason") or ""),
                    "actor": str(rec.get("actor") or ""),
                    "at": str(rec.get("at") or rec.get("recorded_at") or ""),
                }
    except OSError:
        return []
    return [latest[k] for k in sorted(latest)]


_SHA_SHAPE = re.compile(r"\A[0-9a-fA-F]{7,64}\Z")


def is_commit_sha_shaped(value: str) -> bool:
    return bool(_SHA_SHAPE.match(str(value or "").strip()))


def resolve_full_commit_sha(value: str) -> Tuple[str, str]:
    value = str(value or "").strip()
    if not value:
        return "", "値が空です"
    try:
        out = subprocess.run(
            ["git", "rev-parse", "--verify", "--end-of-options",
             f"{value}^{{commit}}"],
            capture_output=True, text=True, timeout=15)
    except (OSError, subprocess.SubprocessError) as exc:
        return "", f"git rev-parse を呼べませんでした ({type(exc).__name__})"
    if out.returncode != 0:
        detail = (out.stderr or "").strip().splitlines()
        return "", (f"git がこの sha を解決できません"
                    f"{': ' + detail[-1] if detail else ''}")
    full = (out.stdout or "").strip()
    if not is_commit_sha_shaped(full):
        return "", f"git の応答が sha の形ではありません ({full!r})"
    return full, ""


def resolve_pr_head(pr_number: str, pr_repo: str = "") -> Tuple[str, str, str]:
    pr_number = str(pr_number or "").strip()
    if not pr_number:
        return "", "", "PR 番号が空です"
    try:
        import gh_port
    except ImportError as exc:
        return "", "", f"gh_port を import できません ({exc})"
    if (isinstance(gh_port.get_adapter(), gh_port.SubprocessGhAdapter)
            and (os.environ.get("PYTEST_CURRENT_TEST")
                 or os.environ.get("BEACON_TEST_MODE"))):
        return "", "", ("試験中は生きた GitHub を叩きません "
                        "(gh_port.set_adapter で差し替えてください)")
    try:
        info = gh_port.pr_head(pr_number, str(pr_repo or "").strip())
    except Exception as exc:
        return "", "", f"{type(exc).__name__}: {str(exc).strip()[:200]}"
    if not isinstance(info, dict):
        return "", "", "gh の応答が dict ではありません"
    sha = str(info.get("headRefOid") or "").strip()
    state = str(info.get("state") or "").strip().upper()
    if not sha:
        return "", state, "gh の応答に headRefOid がありません"
    return sha, state, ""


def pr_review_obligations(pr_number: str, pr_repo: str = "", *,
                          head_sha: Optional[str] = None) -> dict:
    import review_spine
    pr_number = str(pr_number or "").strip()
    pr_repo = str(pr_repo or "").strip()

    head_error = ""
    pr_state = ""
    if head_sha is None:
        head_sha, pr_state, head_error = resolve_pr_head(pr_number, pr_repo)
    else:
        head_sha = str(head_sha or "").strip()
        if not head_sha:
            head_error = "呼び出し側が head sha を解決できていません"

    provenance = []
    for rec in review_done_provenance(pr_number, REF_KIND_PR):
        if not isinstance(rec, dict):
            continue
        rec_repo = str(rec.get("pr_repo") or "").strip()
        if pr_repo and rec_repo and rec_repo != pr_repo:
            continue
        provenance.append(rec)

    performed = [{"review_type": str(r.get("review_type") or "").strip(),
                  "reviewed_sha": str(r.get("reviewed_sha") or "").strip(),
                  "sha_pinned": r.get("sha_pinned", None)}
                 for r in provenance]

    out = review_spine.derive_pr_review_obligations(
        required=review_spine.required_pr_open_review_types(),
        performed=performed,
        skipped=read_pr_review_skips(pr_number, pr_repo),
        head_sha=head_sha,
    )
    out["head_error"] = head_error
    out["pr_state"] = pr_state
    out["resolved"] = bool(head_sha) and not head_error
    out["provenance"] = provenance
    out["pr_number"] = pr_number
    out["pr_repo"] = pr_repo
    out["passed"] = _review_gate_passed(out)
    out["blocking"] = review_blocking_types(out)
    return out


HUMAN_WAIVER_SIGNALS = ("human-session", "user-override")


def _review_skip_gate_record() -> dict:
    override = os.environ.get("BEACON_REVIEW_SKIP_USER_OVERRIDE", "") == "1"
    _prov = None
    if override:
        signal = "user-override"
    elif _session_kind_is_human():
        _prov = human_claim_provenance()
        signal = _prov["signal"]
    else:
        signal = "ai-session-unguarded"
    return {
        "signal": signal,
        "session_kind": (os.environ.get("BEACON_SESSION_KIND", "") or "").strip() or "unset",
        **({k: v for k, v in _prov.items() if k != "signal"} if _prov else {}),
    }


def review_gate_mark_refusal(obligations: dict) -> str:
    owed = review_blocking_types(obligations)
    if owed:
        return f"{', '.join(owed)} のレビューが、この版に対して済んでいません"
    head = str(obligations.get("head_sha") or "")
    if not head:
        return "どの版に付けるかを確かめられません"
    waived = {s.get("review") for s in obligations.get("skipped") or []}
    records = {r["review_type"]: r for r in read_pr_review_skips(
        obligations.get("pr_number", ""), obligations.get("pr_repo", ""))} if waived else {}
    for review_type in sorted(waived):
        record = records.get(review_type) or {}
        if record.get("signal") not in HUMAN_WAIVER_SIGNALS:
            return f"{review_type} の免除に、人間が決めたという合図がありません"
        if record.get("skipped_at_sha") != head:
            return (f"{review_type} の免除は別の版 ({(record.get('skipped_at_sha') or '不明')[:12]}) に"
                    f"対するもので、いまの版 ({head[:12]}) はだれも見ていません")
    return ""


REVIEW_GATE_MARK_TIMEOUT = 150

REVIEW_GATE_CONTEXT = "beacon-review-gate"
REVIEW_SKIP_AND_MERGE = ("BEACON_PR_MERGE_USER_OVERRIDE=1 BEACON_REVIEW_SKIP_USER_OVERRIDE=1 "
                         "beacon pr merge <entry-id> --skip-reviews \"理由\"")
REVIEW_GATE_SCRIPT = os.path.join(
    os.path.dirname(os.path.dirname(os.path.abspath(__file__))),
    "scripts", "review-gate-ci.py")


def post_review_gate_mark(pr_number: str, pr_repo: str, sha: str, description: str) -> str:
    env = dict(os.environ)
    if pr_repo:
        env["GITHUB_REPOSITORY"] = pr_repo
    try:
        r = subprocess.run(["python3", REVIEW_GATE_SCRIPT, "set", "--state", "success",
                            "--sha", sha, "--pr", pr_number, "--desc", description],
                           capture_output=True, text=True,
                           timeout=REVIEW_GATE_MARK_TIMEOUT, env=env)
    except (OSError, subprocess.SubprocessError) as e:
        return str(e)
    if r.returncode == 0:
        return ""
    detail = (r.stderr or r.stdout or "").strip().splitlines()
    return detail[-1] if detail else f"exit {r.returncode}"


def review_gate_ci_description(obligations: dict) -> str:
    skipped = []
    for s in obligations.get("skipped") or []:
        name = s.get("review") if isinstance(s, dict) else s
        if name and name not in skipped:
            skipped.append(str(name))
    done = [t for t in (obligations.get("satisfied") or []) if t not in skipped]
    parts = []
    if done:
        parts.append("実施: " + ", ".join(done))
    if skipped:
        parts.append("人間の理由付き免除 (未実施): " + ", ".join(skipped))
    return "独立レビュー " + (" / ".join(parts) if parts else "充足")


def review_blocking_types(ob: dict) -> list:
    passed = ob.get("passed")
    if passed is None:
        passed = _review_gate_passed(ob)
    return [] if passed else list(ob.get("owed") or [])


def _review_gate_passed(ob: dict) -> bool:
    if str(ob.get("pr_state") or "") in ("MERGED", "CLOSED"):
        return True
    if not ob.get("resolved"):
        return False
    return not (ob.get("owed") or [])


def sha_is_ancestor_of(candidate: str, head: str) -> Optional[bool]:
    a, b = str(candidate or "").strip(), str(head or "").strip()
    if not a or not b:
        return None
    try:
        out = subprocess.run(
            ["git", "merge-base", "--is-ancestor", a, b],
            capture_output=True, text=True, timeout=15)
    except (OSError, subprocess.SubprocessError):
        return None
    if out.returncode == 0:
        return True
    if out.returncode == 1:
        return False
    return None


def resolve_reviewed_sha_for_done(*, explicit: str, pr_number: str,
                                  pr_repo: str, review_type: str) -> dict:
    out = {"sha": "", "source": "", "fatal": [], "notes": [], "sha_error": "",
           "mark_path": ""}
    value = str(explicit or "").strip()

    if value:
        if not is_commit_sha_shaped(value):
            out["fatal"] = [
                f"Error: --reviewed-sha は git の commit sha の形で渡してください "
                f"(受け取った値: {value!r})。16 進で 7〜64 桁です。\n"
                f"  形を検査するのは、桁を欠損した値でも「記録しました」と成功を"
                f"名乗ってしまい、記録が無意味だと気づけないためです。\n"
                f"  いまの PR head を使うなら --reviewed-sha を省いてください "
                f"(既定で、発行時に刻んだ差分か gh のいまの head を使います)。"]
            return out
        full, resolve_err = resolve_full_commit_sha(value)
        if not full:
            out["fatal"] = [
                f"Error: --reviewed-sha を完全な sha に解決できませんでした "
                f"({value!r}: {resolve_err})。\n"
                f"  関門は差分を **完全一致** で突き合わせるので、短縮や"
                f"間違った sha をそのまま記録すると、記録は残るのに関門が"
                f"一生開かない状態になります。\n"
                f"  このリポジトリに在る sha を渡してください。いまの PR head を"
                f"使うなら --reviewed-sha を省けば既定で解決します。"]
            return out
        if full != value:
            out["notes"] = [f"  (--reviewed-sha {value} を完全な sha "
                            f"{full[:12]}… に解決しました)"]
        out["sha"], out["source"] = full, "explicit"
        head, _state, _err = resolve_pr_head(pr_number, pr_repo)
        if head and sha_is_ancestor_of(full, head) is False:
            out["notes"].append(
                f"  ⚠ この sha は PR の head ({head[:12]}) から辿れません — "
                f"別の PR / ブランチの sha を渡していないか確認してください。\n"
                f"    記録は残します (関門は完全一致で比べるので、辿れない sha で"
                f"関門が開くことはありません) が、判断記録には「どの差分を見たか」"
                f"として この sha が残ります。")
        return out

    settled, used_path, candidates = _settle_issued_sha(
        pr_number, pr_repo, review_type)
    if settled:
        out["sha"], out["source"], out["mark_path"] = (
            settled, "issued-bundle", used_path)
        return out
    distinct = sorted({m["sha"] for m in candidates.values()})
    if candidates:
        out["fatal"] = [
            f"Error: PR #{pr_number} の {review_type} について、judge に渡した"
            f"差分の印が {len(distinct)} 通りあります — どれを judge が読んだかを"
            f"印から決められないので記録しません。",
            f"  (別の作業フォルダが同時に発行しているか、done されずに残った"
            f"古い発行のどちらかです)",
            *[f"  - {_describe_issued_mark(m)}"
              for _d, m in sorted(candidates.items(),
                                  key=lambda kv: kv[1]["mtime"])],
            f"  judge に渡した bundle の head_sha を --reviewed-sha <sha> で"
            f"明示して打ち直してください。",
        ]
        return out

    sha, _state, err = resolve_pr_head(pr_number, pr_repo)
    out["sha"], out["source"], out["sha_error"] = sha, "gh", err
    return out


def decide_review_done_argument_error(*, review_type: str, pr_number: str,
                                      target_id: str, pr_repo: str,
                                      reviewed_sha: str, adj_summary: str,
                                      adjudications: list, no_findings: bool,
                                      usage_line: str, unchanged: bool = False) -> dict:
    if pr_number and target_id:
        return {"lines": [
            "Error: --pr と --target は同時に指定できません (どちらか一方)。"]}
    if pr_repo and target_id:
        return {"lines": [
            "Error: --repo は --pr と一緒に使ってください (PR 番号を解決する先を"
            "指す指定なので、--target では意味を持ちません)。"]}
    if target_id and reviewed_sha:
        return {"lines": [
            "Error: --reviewed-sha は --pr と一緒に使ってください (PR の head を"
            "指す指定なので、--target では意味を持ちません)。\n"
            "  target の完了節目は差分ではなく target 全体を見るので、pin する"
            "「その差分」が存在しません。"]}
    if not review_type or not (pr_number or target_id):
        return {"lines": ["Usage: " + usage_line]}
    if unchanged:
        if target_id or no_findings or adj_summary or adjudications:
            return {"lines": [
                "Error: --unchanged は --pr とだけ使えます (前回の指摘と採否をそのまま引き継ぐ"
                "指定なので、新しい採否や --no-findings、--target とは一緒に使えません)。"]}
        return {}
    if no_findings and (adj_summary or adjudications):
        return {"lines": [
            "Error: --no-findings は「findings が 0 件だった」の明示なので、"
            "--adjudication-summary / --adjudications と同時には使えません "
            "(どちらが本当かを機械が決められません)。"]}
    if not no_findings and not adj_summary and not adjudications:
        return {"lines": [
            "Error: 採否 (adjudication) が未記録のままでは関門を開けません "
            "(ms-166 e-6997)。judge の findings をどう採否したかは、最も監査が"
            "要る AI の判断です。次のどちらかを付けて再実行してください:\n"
            "  findings があった: --adjudications '<json>' "
            "(--target なら --adjudication-summary \"<総括 1 行>\" だけでもよい)\n"
            "  findings が 0 件だった: --no-findings\n"
            "関門はまだ開いていません (この呼び出しは何も変えていません)。"]}
    if pr_number and not no_findings:
        import review_followup
        reason = review_followup.adjudication_error(adjudications)
        if reason:
            return {"lines": [
                f"Error: PR のレビューの採否には --adjudications が要ります: {reason}。\n"
                "  --adjudications '[{\"finding\":\"<どこで何が起きるか>\","
                "\"disposition\":\"accepted|declined|deferred\",\"rationale\":\"<なぜ>\"}]'\n"
                "  次の回の judge に「前回の指摘」として渡るので、総括だけでは直ったかを確かめられません。\n"
                "関門はまだ開いていません (この呼び出しは何も変えていません)。"]}
    return {}


def decide_review_done_report(ob: dict, *, remaining: list, owed_before: list,
                             reviewed_sha: str, already_recorded: bool,
                             where: str) -> dict:
    gate_owed = review_blocking_types(ob)
    resolved = bool(ob.get("resolved"))
    head = str(ob.get("head_sha") or "")
    recorded_for_an_older_diff = bool(reviewed_sha and resolved
                                      and head != reviewed_sha)

    lines = []
    if remaining:
        lines.append(("out", f"  残りの未実施レビュー (ナッジ): "
                             f"{', '.join(remaining)}"))
    if gate_owed:
        _h = head[:12] if resolved else "いまの head (不明)"
        lines.append(("out", f"  関門がまだ要求している種別 ({_h} に対して): "
                             f"{', '.join(gate_owed)}"))
        for line in format_pr_review_obligation_disclosure(ob):
            lines.append(("out", line))

    if remaining:
        return {"lines": lines, "stamp_marker": False, "flip_gate": False,
                "exit_code": None}

    if not owed_before:
        lines.append(("err", f"  ℹ {where} には未実施のレビューが元から在りません"
                             f"でした (review-due が発火していない)。この記録は"
                             f"残りますが、どの PR の gate も新たに外れていません。"
                             f"--repo の指定が意図と合っているか確認してください "
                             f"(ms-166 e-6971)。"))
        return {"lines": lines, "stamp_marker": True,
                "flip_gate": already_recorded,
                "exit_code": None if already_recorded else 3}

    if gate_owed:
        _h = head[:12] if resolved else "いまの head (不明)"
        lines.append(("err", f"  ⚠ {where} のナッジは消えましたが、**関門はまだ"
                             f"開いていません** — {_h} に対して "
                             f"{', '.join(gate_owed)} が未実施です。"))
        if recorded_for_an_older_diff:
            lines.append(("err", f"      (この記録は {reviewed_sha[:12]} に対する"
                                 f"実施として残ります。いまの head は {head[:12]} "
                                 f"なので、現在の差分に対しては未実施です)"))
        return {"lines": lines, "stamp_marker": True, "flip_gate": True,
                "exit_code": None}

    lines.append(("out", f"  {where} の独立レビューは全て {head[:12] or '?'} に"
                         f"対して実施済み — approve/merge の gate を通過できます "
                         f"(この sha の上にコミットを積むと再度要ります)。"))
    return {"lines": lines, "stamp_marker": True, "flip_gate": True,
            "exit_code": None}


def format_review_head_unresolved_error(ob: dict, *, action: str,
                                        pr_number: str, pr_repo: str = "") -> str:
    where = f"`gh api repos/{pr_repo or '{owner}/{repo}'}/pulls/{pr_number}`"
    return (
        f"Error: PR #{pr_number} の head を確かめられないため {action} できません "
        f"({ob.get('head_error') or '理由不明'})。\n"
        f"  ms-119 e-6859: 独立レビューの関門は「**現在の差分** に対して全種別が"
        f"実施済みか」を問います。head が分からないと、台帳に在る実施記録が"
        f"いまの差分に対するものか判定できません —— 判定できないまま通すと"
        f"「レビュー済み」と表示しながら judge が見ていない差分を取り込む"
        f"ことになります (PR #785 で実際に起きた形)。\n"
        f"  復帰: gh の認証とリポジトリ指定を確認してください ({where})。\n"
        f"  やむを得ず飛ばす場合のみ: BEACON_PR_REVIEW_OVERRIDE=1 "
        f"(監査痕跡が残ります)。")


def format_review_stale_reason(ob: dict) -> str:
    stale = list(ob.get("stale") or []) + list(ob.get("stale_skipped") or [])
    if not stale:
        return ""
    return (f"\n  うち {len(stale)} 件は **一度実施 (または免除) 済みですが、その後"
            f"コミットが積まれた** ため再度要ります (どの種別がどの差分に対する実施だったかは"
            f"下の ↺ 行)。修正コミットこそ欠陥を作ることが実測されているので、"
            f"ここは省けません (ms-119 e-6859)。")


def format_review_gate_block_error(ob: dict, *, action: str,
                                   pr_number: str) -> str:
    pending = review_blocking_types(ob)
    runs = "\n".join(
        f"    /beacon-review-run --type {t} --pr {pr_number}" for t in pending)
    return (
        f"Error: PR #{pr_number} は独立レビューが未実施のため {action} できません "
        f"(未実施: {', '.join(pending)})。{format_review_stale_reason(ob)}\n"
        f"  ms-119 e-4060 / e-6859: レビューは PR-open の節目で発火し、"
        f"**現在の差分に対して** 実施するまで approve/merge を構造的に塞ぎます。\n"
        f"  文脈ゼロの独立 judge に原典+差分を渡して実行:\n{runs}\n"
        f"  実行後は `beacon review done --type <type> --pr {pr_number}` で解消 "
        f"(/beacon-review-run が最後に自動で叩きます)。\n"
        f"  人間が不要と判断したなら理由付きで免除 (人間のセッションのみ。"
        f"免除はいまの head にだけ効きます): "
        f"`beacon review skip --type <type> --pr {pr_number} --reason \"...\"`。\n"
        + (f"  人間が省いて取り込むと決めたときは、まとめて: {REVIEW_SKIP_AND_MERGE}\n"
           if action == "merge" else "") +
        f"  いまの関門の状態だけを見たい (何も変えたくない) なら: "
        f"`beacon review status --pr {pr_number}`。\n"
        f"  やむを得ず飛ばす場合のみ: BEACON_PR_REVIEW_OVERRIDE=1 "
        f"(監査痕跡が残ります)。")


def format_review_sha_unpinned_warning(sha_error: str) -> str:
    return (f"  ⚠ どの差分に対する実施かを pin できませんでした "
            f"({sha_error or '理由不明'})。この記録は監査には残りますが、"
            f"**関門は差し引きません** (「現在の差分をレビューした」と言えない"
            f"ため)。gh の認証とリポジトリ指定を直して打ち直すか、"
            f"`--reviewed-sha <sha>` で明示してください。")


def format_pr_review_obligation_disclosure(ob: dict) -> list:
    lines = []
    prov = {str(r.get("review_type") or ""): r for r in (ob.get("provenance") or [])
            if isinstance(r, dict)}
    for t in (ob.get("satisfied") or []):
        rec = prov.get(t) or {}
        lines.append(
            f"    ✓ {t}: {(rec.get('reviewed_sha') or '')[:12]} に対して実施 "
            f"({rec.get('recorded_by') or '(出自不明)'} / "
            f"{rec.get('recorded_at') or '(時刻不明)'})")
    for t in (ob.get("legacy_no_sha") or []):
        rec = prov.get(t) or {}
        lines.append(
            f"    ⚠ {t}: 実施記録に **どの差分に対する実施か** が無いため、"
            f"従来どおり差し引きました ({rec.get('recorded_by') or '(出自不明)'} / "
            f"{rec.get('recorded_at') or '(時刻不明)'})。"
            f"この緑は「現在の差分をレビューした」を意味しません。")
    for s in (ob.get("skipped") or []):
        at = s.get("skipped_at_sha") or ""
        lines.append(
            f"    ⊘ {s['review']}: いまの head ({at[:12]}) に対して人間が理由付きで"
            f"免除 (.beacon/review-skips.jsonl)。コミットを積むと免除は効かなく"
            f"なります")
    for u in (ob.get("unpinned") or []):
        lines.append(
            f"    ✘ {u['review']}: {u['reason']} — 差し引きません。"
            f"head を確かめられる環境で "
            f"`beacon review done` を打ち直すか、理由付きで免除してください。")
    for s in (ob.get("stale") or []):
        lines.append(
            f"    ↺ {s['review']}: 実施は {s['reviewed_sha'][:12]} に対するもので、"
            f"いまの head ({(ob.get('head_sha') or '?')[:12]}) ではありません "
            f"— もう一度要ります。")
    for s in (ob.get("stale_skipped") or []):
        at = s.get("skipped_at_sha") or ""
        at_txt = f"{at[:12]} に対するもので" if at else "どの差分に対するものか記録が無く"
        lines.append(
            f"    ↺ {s['review']}: 免除は {at_txt}、"
            f"いまの head ({(ob.get('head_sha') or '?')[:12]}) ではありません "
            f"— もう一度要ります (judge を走らせるか、人間が免除し直す)。")
    return lines


def forget_review_done_across_worktrees(pr_number: str,
                                        ref_kind: str = REF_KIND_PR) -> None:
    pr_number = str(pr_number or "").strip()
    if not pr_number:
        return
    directory, _shared = _review_done_dir()
    try:
        names = os.listdir(directory)
    except OSError:
        return
    prefix = f"{ref_kind}-{pr_number}-"
    for name in names:
        if not name.startswith(prefix):
            continue
        try:
            os.remove(os.path.join(directory, name))
        except OSError:
            continue


def _now_iso_for_review_ledger() -> str:
    import datetime
    return datetime.datetime.now(datetime.timezone.utc).strftime(
        "%Y-%m-%dT%H:%M:%SZ")


def _actor_for_review_ledger() -> str:
    try:
        import work_base
        return work_base.current_actor() or ""
    except Exception:
        return ""
        pass


@contextlib.contextmanager
def best_effort_decision_write(what: str, *, recovery_hint: str = ""):
    hint = f" ({recovery_hint})" if recovery_hint else ""
    import cloud_write_guard as _cwg
    try:
        yield
    except _cwg.ProdWriteBlocked as exc:
        logging.getLogger(__name__).warning(
            "decision write refused by the prod-test-write guard for %s "
            "(this is the guard working, not a failure — the record was NOT "
            "written): %s", what, exc)
    except Exception as exc:
        logging.getLogger(__name__).warning(
            "decision write failed for %s: %s%s", what, exc, hint)
    except SystemExit as exc:
        logging.getLogger(__name__).warning(
            "decision write skipped for %s: %s%s", what, exc, hint)


@contextlib.contextmanager
def best_effort_completion_decision(target_id: str, verdict: str):
    with best_effort_decision_write(
            f"completion-verdict for target={target_id or '?'} verdict={verdict}",
            recovery_hint="the completion itself is committed — do not re-approve"):
        yield


def record_completion_decision(client, project_id: str, payload: dict, *,
                               target_id: str, verdict: str) -> Optional[dict]:
    with best_effort_completion_decision(target_id, verdict):
        result = client.record_decision(project_id, payload) or {}
        if _idem.was_no_op(result):
            logging.getLogger(__name__).warning(
                "completion-verdict for target=%s verdict=%s was NOT appended — "
                "同じ対象・同じ結論の完遂判定が既に記録済みです (既存 %s に畳まれ、"
                "この呼び出しの rationale / evidence は残りません)。",
                target_id or "?", verdict, result.get("decision_id") or "?")
        return result
    return None


ADJUDICATION_DISPOSITIONS: tuple = ("accepted", "declined", "deferred")


def decided_by_for_review() -> str:
    return "human-delegated" if _human_claim_corroborated() else "autonomous-AI"


def decided_by_for_gate() -> str:
    return ("human-delegated" if _human_claim_corroborated()
            else "AI-proposed-human-chose")
