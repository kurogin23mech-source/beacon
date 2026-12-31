#!/usr/bin/env python3
import json
import os
import sys

from commands_shared import (
    _resolve_session_id,
    _extract_token,
    _get_cloud_config_path,
    _get_notes_path,
    _refuse_if_bus_origin,
    _resolve_active_api_url,
    load_project,
    resolve_worked_target_ids,
)


def _note_api_client():
    try:
        project_id = _cloud_project_id()
        if not project_id:
            return None, "local mode (cloud.json 無し)"
        from auth import load_credentials
        if load_credentials() is None:
            return None, "未認証 (beacon cloud login が必要)"
        from api_client import ApiClient

        def _token() -> str:
            from auth import load_credentials as _lc
            c = _lc()
            return _extract_token(c) if c else ""

        return ApiClient(_resolve_active_api_url(), _token), ""
    except Exception as exc:
        return None, f"{type(exc).__name__}: {exc}"


def _push_note_to_cloud_or_error(note: dict) -> str:
    client, error = _note_api_client()
    if error:
        return error
    try:
        client.add_note(_cloud_project_id(), note)
        return ""
    except Exception as exc:
        return f"{type(exc).__name__}: {exc}"


def _push_note_to_cloud(note: dict) -> None:
    _push_note_to_cloud_or_error(note)


def cmd_note_add():
    import datetime
    text = os.environ.get("BEACON_NOTE_TEXT", "")
    context = os.environ.get("BEACON_NOTE_CONTEXT", "")
    if not text:
        print("Error: note text required")
        sys.exit(1)
    if _refuse_if_bus_origin(
        "note_add",
        {"text_preview": text[:80], "context": context},
    ):
        sys.exit(1)
    note = {
        "ts": datetime.datetime.now().astimezone().strftime("%Y-%m-%dT%H:%M:%S%z"),
        "text": text,
    }
    if context:
        note["context"] = context
    session_id = _resolve_session_id()
    if session_id:
        note["session_id"] = session_id
    try:
        worked_ids = resolve_worked_target_ids(load_project(), entry_target_ids=[])
    except Exception as exc:
        worked_ids = []
        print(f"Warning: worked-target attribution failed ({exc}); "
              f"note recorded without target_ids", file=sys.stderr)
    if worked_ids:
        note["target_ids"] = worked_ids
        note["target_id"] = worked_ids[0]
    path = _get_notes_path()
    os.makedirs(os.path.dirname(path), exist_ok=True)
    with open(path, "a", encoding="utf-8") as f:
        f.write(json.dumps(note, ensure_ascii=False) + "\n")
    _push_note_to_cloud(note)
    print(f"Note: {text[:60]}{'...' if len(text) > 60 else ''}")


def _read_local_notes(path: str) -> list:
    notes = []
    if os.path.exists(path):
        with open(path, "r", encoding="utf-8") as f:
            for line in f:
                line = line.strip()
                if line:
                    try:
                        notes.append(json.loads(line))
                    except json.JSONDecodeError:
                        pass
    return notes


def _cloud_project_id() -> str:
    try:
        config_path = _get_cloud_config_path()
        if not os.path.exists(config_path):
            return ""
        with open(config_path, "r", encoding="utf-8") as f:
            return json.load(f).get("project_id", "") or ""
    except Exception:
        return ""


def _fetch_cloud_notes(project_id: str):
    client, error = _note_api_client()
    if error:
        return [], error
    try:
        notes = client.list_notes(project_id)
        return (notes if isinstance(notes, list) else []), ""
    except Exception as exc:
        return [], f"{type(exc).__name__}: {exc}"


def _cloud_backup_path() -> str:
    return _get_notes_path().replace(".jsonl", "") + ".cloud.bak"


def _note_key(note: dict):
    return (note.get("ts", ""), note.get("text", ""), note.get("session_id", ""))


DEFAULT_LIST_SINCE_DAYS = 3
DEFAULT_LIST_LIMIT = 20
DEFAULT_REAP_LIVENESS_WINDOW_MIN = 5


def _int_or_notice(env_name: str, flag_name: str, default: int) -> int:
    raw = os.environ.get(env_name, "").strip()
    if not raw:
        return default
    try:
        return int(raw)
    except ValueError:
        print("Note: %s に数値でない値 %r が渡されたので、既定の %d を使います。"
              % (flag_name, raw, default), file=sys.stderr)
        return default


def _list_window():
    if os.environ.get("BEACON_NOTE_LIST_ALL") == "1":
        return None, None
    days = _int_or_notice("BEACON_NOTE_LIST_SINCE_DAYS", "--since-days",
                          DEFAULT_LIST_SINCE_DAYS)
    limit = _int_or_notice("BEACON_NOTE_LIST_LIMIT", "--limit",
                           DEFAULT_LIST_LIMIT)
    return (days if days > 0 else None), (limit if limit > 0 else None)


def _parse_note_ts(raw: str):
    import re
    from datetime import datetime, timezone

    if not raw:
        return None
    s = str(raw).strip()
    if s.endswith("Z"):
        s = s[:-1] + "+00:00"
    s = re.sub(r"([+-]\d{2})(\d{2})$", r"\1:\2", s)
    try:
        parsed = datetime.fromisoformat(s)
    except (ValueError, TypeError):
        return None
    if parsed.tzinfo is None:
        parsed = parsed.replace(tzinfo=timezone.utc)
    return parsed


def _apply_list_window(notes, days, limit):
    if days is None and limit is None:
        return list(notes), 0

    kept = list(notes)
    if days is not None:
        from datetime import datetime, timedelta, timezone
        cutoff = datetime.now(timezone.utc) - timedelta(days=days)
        windowed = []
        for note in kept:
            parsed = _parse_note_ts(note.get("ts") or "")
            if parsed is None or parsed >= cutoff:
                windowed.append(note)
        kept = windowed
    if limit is not None and len(kept) > limit:
        kept = kept[-limit:]
    return kept, len(notes) - len(kept)


def _format_omitted_notice(omitted, days, limit):
    bounds = []
    if days is not None:
        bounds.append("直近 %d 日" % days)
    if limit is not None:
        bounds.append("最大 %d 件" % limit)
    scope = " / ".join(bounds) if bounds else "既定の範囲"
    return ("… 他 %d 件は省略しました (%s で表示中)。"
            "全件は `beacon note list --all`、範囲変更は "
            "`--since-days <N>` / `--limit <N>`。" % (omitted, scope))


def cmd_note_list():
    path = _get_notes_path()
    json_mode = os.environ.get("BEACON_JSON", "") == "1"
    local = _read_local_notes(path)

    project_id = _cloud_project_id()
    cloud, cloud_error = ([], "")
    if project_id:
        cloud, cloud_error = _fetch_cloud_notes(project_id)

    merged = []
    seen = {}
    for n in local:
        item = dict(n)
        item["origin"] = "local"
        seen[_note_key(n)] = item
        merged.append(item)
    for n in cloud:
        key = _note_key(n)
        if key in seen:
            seen[key]["origin"] = "both"
            continue
        item = dict(n)
        item["origin"] = "cloud"
        seen[key] = item
        merged.append(item)
    merged.sort(key=lambda n: n.get("ts", ""))

    days, limit = _list_window()
    total_before = len(merged)
    merged, omitted = _apply_list_window(merged, days, limit)

    if json_mode:
        print(json.dumps(merged, ensure_ascii=False))
        if omitted:
            print(_format_omitted_notice(omitted, days, limit), file=sys.stderr)
        if cloud_error:
            print(f"Warning: cloud のメモを取得できませんでした ({cloud_error})。"
                  f"下の一覧はこの作業フォルダのローカル分のみで、"
                  f"他セッションのメモが欠けている可能性があります。", file=sys.stderr)
        return

    if cloud_error:
        print(f"Warning: cloud のメモを取得できませんでした ({cloud_error})。"
              f"表示はローカル分のみです — 「メモなし」= 存在しない、とは判断できません。",
              file=sys.stderr)
    if not merged:
        if total_before:
            print("(表示範囲内のメモはありません — %s)"
                  % _format_omitted_notice(omitted, days, limit))
        elif project_id and not cloud_error:
            print("(メモなし — この作業フォルダも cloud も空です)")
        else:
            print("(メモなし)")
        return
    if project_id and not local and cloud:
        print(f"(この作業フォルダのメモはありません。以下 {len(cloud)} 件は"
              f"cloud にある他セッション由来のメモです)")
    if omitted:
        print("  " + _format_omitted_notice(omitted, days, limit))
    for n in merged:
        ctx = f" [{n['context']}]" if n.get("context") else ""
        mark = " (他セッション)" if n.get("origin") == "cloud" else ""
        print(f"  {n['ts'][:16]}{ctx}: {n['text']}{mark}")



def _clear_backup_desc(local, cloud, project_id) -> str:
    path = _get_notes_path()
    os.makedirs(os.path.dirname(path) or ".", exist_ok=True)
    with open(path + ".bak", "w", encoding="utf-8") as f:
        for n in local:
            f.write(json.dumps(n, ensure_ascii=False) + "\n")
    if project_id:
        cb = _cloud_backup_path()
        os.makedirs(os.path.dirname(cb) or ".", exist_ok=True)
        with open(cb, "w", encoding="utf-8") as f:
            for n in cloud:
                f.write(json.dumps(n, ensure_ascii=False) + "\n")
        return path + ".bak + " + cb
    return path + ".bak"


def _combined_backup_desc(local, cloud, project_id) -> str:
    dest = _purge_backup_path()
    os.makedirs(os.path.dirname(dest) or ".", exist_ok=True)
    with open(dest, "w", encoding="utf-8") as f:
        for n in local:
            f.write(json.dumps(dict(n, origin="local"), ensure_ascii=False) + "\n")
        for n in cloud:
            f.write(json.dumps(dict(n, origin="cloud"), ensure_ascii=False) + "\n")
    return dest


UNCONFIRMED_REFUSE = "refuse"
UNCONFIRMED_PREVIEW = "preview"


def _net_doomed(local, local_go, cloud_go, cloud_error):
    if cloud_error:
        return len(local_go), False
    local_keys = {_note_key(n) for n in local}
    only_in_cloud = sum(1 for n in cloud_go
                        if _note_key(n) not in local_keys)
    return len(local_go) + only_in_cloud, True


def _selective_delete(should_delete, *, label, write_backups, confirm,
                      rerun_hint, on_unconfirmed, preview=None,
                      scope_sentence=None):
    if on_unconfirmed not in (UNCONFIRMED_REFUSE, UNCONFIRMED_PREVIEW):
        raise ValueError("unknown on_unconfirmed policy: %r" % (on_unconfirmed,))
    path = _get_notes_path()
    project_id = _cloud_project_id()

    local = _read_local_notes(path)
    local_go = [n for n in local if should_delete(n)]
    local_keep = [n for n in local if not should_delete(n)]

    cloud, cloud_go, cloud_keep, cloud_error = [], [], [], ""
    if project_id:
        cloud, cloud_error = _fetch_cloud_notes(project_id)
        if cloud_error and confirm:
            print("Aborted: cloud のメモを取得できず退避が取れません "
                  "(%s)。" % cloud_error, file=sys.stderr)
            print("  何も削除していません (退避の取れない削除は行いません)。",
                  file=sys.stderr)
            sys.exit(1)
        cloud_go = [n for n in cloud if should_delete(n)]
        cloud_keep = [n for n in cloud if not should_delete(n)]

    total = len(local_go) + len(cloud_go)
    touches_other_sessions = scope_sentence is None
    net_total, net_total_known = _net_doomed(local, local_go, cloud_go,
                                             cloud_error)

    if total == 0 and on_unconfirmed == UNCONFIRMED_REFUSE:
        others = len(local) + len(cloud) - total
        print("%s はありません (削除するものなし)。" % label)
        if others and touches_other_sessions:
            print("  他セッション分が %d 件あります。消す必要があるなら "
                  "'beacon note clear --include-other-sessions --yes' を明示してください。" % others)
        elif others:
            print("  残り %d 件はこの口の対象外です (稼働中セッションのメモ / "
                  "セッション未記録のメモ)。" % others)
        return -1

    if not confirm and on_unconfirmed == UNCONFIRMED_REFUSE:
        if net_total_known:
            print("Refusing to clear %d session note(s) without confirmation (%s)."
                  % (net_total, label), file=sys.stderr)
        else:
            print("Refusing to clear at least %d session note(s) without "
                  "confirmation (%s) — cloud を読めないので総数は不明です。"
                  % (net_total, label), file=sys.stderr)
        print("  local: %s の %d 件 (moved to %s.bak, recoverable)"
              % (path, len(local_go), path), file=sys.stderr)
        if project_id and touches_other_sessions:
            if cloud_error:
                others = "件数不明 — cloud を確認できません"
            else:
                local_keys = {_note_key(n) for n in local}
                n_other = sum(1 for n in cloud_go
                              if _note_key(n) not in local_keys)
                others = ("他セッション分 %d 件を含む計 %d 件"
                          % (n_other, len(cloud_go)))
            print("  cloud: this project's notes are SHARED by every session "
                  "(%s) — clearing removes other sessions' handoff notes too. "
                  "Snapshotted to %s first; restore with 'beacon note restore'."
                  % (others, _cloud_backup_path()), file=sys.stderr)
        elif project_id:
            cloud_count = ("件数不明 — cloud を確認できません" if cloud_error
                           else "%d 件" % len(cloud_go))
            print("  cloud: %s — %s。退避は %s。"
                  % (scope_sentence, cloud_count, _cloud_backup_path()),
                  file=sys.stderr)
        if preview:
            preview(local_go, cloud_go, local_keep, cloud_keep)
        print("Re-run as '%s' to proceed." % rerun_hint, file=sys.stderr)
        sys.exit(1)

    if total == 0:
        print("%s は見つかりませんでした。削除するものはありません。" % label)
        return -1

    print("削除対象 (%s): local %d 件 / cloud %d 件"
          % (label, len(local_go), len(cloud_go)))
    print("残すメモ: local %d 件 / cloud %d 件"
          % (len(local_keep), len(cloud_keep)))
    if preview:
        preview(local_go, cloud_go, local_keep, cloud_keep)
    if not confirm:
        print()
        print("これは下見です (まだ何も変更していません)。")
        if project_id:
            print("  実行すると cloud のメモを一度すべて消してから、残すメモを"
                  "投稿し直します。")
            print("  この間に別セッションが書いたメモは失われます "
                  "(退避は取るので復元の手当ては可能)。")
        print("  実行する: %s" % rerun_hint)
        return -1

    try:
        backup_desc = write_backups(local, cloud, project_id)
    except OSError as exc:
        print("Aborted: 退避を書けません (%s)。何も削除していません。" % exc,
              file=sys.stderr)
        sys.exit(1)

    if local_go:
        if local_keep:
            os.makedirs(os.path.dirname(path) or ".", exist_ok=True)
            with open(path, "w", encoding="utf-8") as f:
                for n in local_keep:
                    f.write(json.dumps(n, ensure_ascii=False) + "\n")
        elif os.path.exists(path):
            os.remove(path)

    reposted, failed = 0, []
    if project_id and cloud_go:
        try:
            client, error = _note_api_client()
            if error:
                raise RuntimeError(error)
            client.clear_notes(project_id)
        except Exception as exc:
            print("Warning: cloud のメモを削除できませんでした (%s)。"
                  "ローカルのみクリアされ、cloud 側は残っています。" % exc,
                  file=sys.stderr)
            cloud_keep = []
        for n in cloud_keep:
            payload = {k: v for k, v in n.items() if k != "origin"}
            push_error = _push_note_to_cloud_or_error(payload)
            if push_error:
                failed.append((n, push_error))
                continue
            reposted += 1

    print("Session notes cleared.")
    print("  退避: %s" % backup_desc)
    if project_id:
        print("  cloud に戻したメモ: %d / %d 件" % (reposted, len(cloud_keep)))
    print("  復元: beacon note restore")
    if failed:
        print("Warning: cloud への再投稿に %d 件失敗しました。退避 %s に全文が"
              "残っています。" % (len(failed), backup_desc), file=sys.stderr)
        for n, why in failed[:5]:
            print("  - %s %s: %s" % ((n.get("ts") or "?")[:16],
                                     (n.get("text") or "")[:40], why),
                  file=sys.stderr)
        sys.exit(1)
    return total


def _session_label(note) -> str:
    sid = (note.get("session_id") or "").strip()
    return sid[-12:] if sid else "(セッション未記録)"


def cmd_note_clear():
    confirm = os.environ.get("BEACON_NOTE_CLEAR_YES") == "1"
    want_all = os.environ.get("BEACON_NOTE_CLEAR_ALL") == "1"
    session_id = (_resolve_session_id() or "").strip()

    if want_all:
        def _preview(local_go, cloud_go, local_keep, cloud_keep):
            by = {}
            for n in local_go + cloud_go:
                by[_session_label(n)] = by.get(_session_label(n), 0) + 1
            mine = _session_label({"session_id": session_id})
            out = sys.stderr if not confirm else sys.stdout
            print("  内訳 (セッション別):", file=out)
            for lab in sorted(by, key=lambda k: -by[k]):
                tag = " ← このセッション" if (lab == mine and session_id) else ""
                print("    %s: %d 件%s" % (lab, by[lab], tag), file=out)
            if session_id and any(k != mine for k in by):
                print("  ⚠ 他セッションの引き継ぎメモが含まれます。"
                      "自分の分だけなら --include-other-sessions を外してください。", file=out)

        _selective_delete(lambda n: True, label="全セッションのメモ",
                          write_backups=_clear_backup_desc, confirm=confirm,
                          rerun_hint="beacon note clear --include-other-sessions --yes",
                          on_unconfirmed=UNCONFIRMED_REFUSE, preview=_preview)
        return

    if not session_id:
        print("Error: このセッションの id が解決できないため、自分のメモだけを"
              "選べません。", file=sys.stderr)
        print("  全件消すなら 'beacon note clear --include-other-sessions --yes' を明示してください "
              "(他セッションのメモも消えます)。", file=sys.stderr)
        sys.exit(1)

    _selective_delete(
        lambda n: (n.get("session_id") or "").strip() == session_id,
        label="このセッション (%s) のメモ" % _session_label(
            {"session_id": session_id}),
        write_backups=_clear_backup_desc, confirm=confirm,
        rerun_hint="beacon note clear --yes",
        on_unconfirmed=UNCONFIRMED_REFUSE,
        scope_sentence="対象はこのセッションが書いたメモだけです "
                       "(他セッションの引き継ぎメモは消えません)")


def cmd_note_restore():
    path = _get_notes_path()
    local_bak = path + ".bak"
    cloud_bak = _cloud_backup_path()
    if not os.path.exists(local_bak) and not os.path.exists(cloud_bak):
        print(f"復元できる退避がありません ({local_bak} / {cloud_bak})。",
              file=sys.stderr)
        sys.exit(1)

    current = _read_local_notes(path)
    restored_local = 0
    if os.path.exists(local_bak):
        have = {_note_key(n) for n in current}
        merged = list(current)
        for n in _read_local_notes(local_bak):
            if _note_key(n) not in have:
                have.add(_note_key(n))
                merged.append(n)
                restored_local += 1
        if restored_local:
            merged.sort(key=lambda n: n.get("ts", ""))
            os.makedirs(os.path.dirname(path) or ".", exist_ok=True)
            with open(path, "w", encoding="utf-8") as f:
                for n in merged:
                    f.write(json.dumps(n, ensure_ascii=False) + "\n")

    restored_cloud = 0
    project_id = _cloud_project_id()
    if project_id and os.path.exists(cloud_bak):
        live, cloud_error = _fetch_cloud_notes(project_id)
        if cloud_error:
            print(f"Warning: cloud の現状を取得できず cloud への復元は行いません "
                  f"({cloud_error})。退避 {cloud_bak} は残っているので接続回復後に"
                  f"再実行してください。", file=sys.stderr)
        else:
            have = {_note_key(n) for n in live}
            failed = []
            for n in _read_local_notes(cloud_bak):
                if _note_key(n) in have:
                    continue
                payload = {k: v for k, v in n.items() if k != "origin"}
                push_error = _push_note_to_cloud_or_error(payload)
                if push_error:
                    failed.append((n, push_error))
                    continue
                have.add(_note_key(n))
                restored_cloud += 1
            if failed:
                print(f"Warning: cloud への再投稿に {len(failed)} 件失敗しました。"
                      f"退避 {cloud_bak} は残してあるので、原因を解消してから "
                      f"'beacon note restore' を再実行してください "
                      f"(復元済みの分は重複しません)。", file=sys.stderr)
                for n, why in failed[:5]:
                    print(f"  - {n.get('ts', '?')[:16]} "
                          f"{(n.get('text') or '')[:40]}: {why}", file=sys.stderr)

    print(f"復元しました: local {restored_local} 件 / cloud {restored_cloud} 件")
    if restored_local == 0 and restored_cloud == 0:
        print("  (どちらの退避も既に反映済みでした — 重複は作りません)")


def _purge_backup_path() -> str:
    return _get_notes_path().replace(".jsonl", "") + ".purge.bak"


def _is_probe_note(note: dict) -> bool:
    import cli_surface
    return (note.get("text") or "").strip() == cli_surface.SURFACE_PROBE_SENTINEL


def _collect_live_session_ids(since_minutes: int):
    import session as _session

    current_sid = (_resolve_session_id() or "").strip()
    session_json_sid = ((_session.read_session() or {}).get("session_id") or "").strip()

    bridge_sids = []
    bridge_error = ""
    try:
        for claim in _session.read_all_bridge_claims():
            pid = claim.get("pid")
            if pid and _session._pid_alive(pid):
                bridge_sids.append((claim.get("session_id") or "").strip())
    except Exception as exc:
        bridge_error = str(exc) or exc.__class__.__name__

    project_id = _cloud_project_id()
    server_sids, server_error = None, ""
    if project_id:
        client, err = _note_api_client()
        if err or client is None:
            server_error = err or "api client unavailable"
        else:
            try:
                rows = client.list_sessions(
                    project_id, live_only=True, since_minutes=since_minutes)
                server_sids = [
                    (r.get("session_id") or "").strip() for r in (rows or [])]
            except Exception as exc:
                server_error = str(exc) or exc.__class__.__name__

    return {
        "current_sid": current_sid,
        "session_json_sid": session_json_sid,
        "bridge_sids": bridge_sids,
        "bridge_error": bridge_error,
        "server_sids": server_sids,
        "server_error": server_error,
        "cloud_mode": bool(project_id),
    }


def cmd_note_reap():
    import note_reap

    confirm = os.environ.get("BEACON_NOTE_REAP_YES") == "1"
    include_untagged = os.environ.get("BEACON_NOTE_REAP_UNTAGGED") == "1"
    window_minutes = _int_or_notice(
        "BEACON_NOTE_REAP_SINCE_MIN", "--since-min",
        DEFAULT_REAP_LIVENESS_WINDOW_MIN)

    sources = _collect_live_session_ids(window_minutes)

    if (os.environ.get("BEACON_NOTE_REAP_SINCE_MIN", "").strip()
            and not sources["cloud_mode"]):
        print("Note: --since-min はサーバに稼働中セッションを問い合わせる"
              "ときだけ効きます。このプロジェクトはローカルなので、指定は結果を"
              "変えていません。", file=sys.stderr)

    live_ids, refusal = note_reap.resolve_live_ids(**sources)

    if refusal:
        detail, recovery = {
            note_reap.REFUSE_SERVER_UNREADABLE: (
                sources["server_error"] or "live session list unavailable",
                "ネットワーク / 認証を確認して再実行してください。"),
            note_reap.REFUSE_BRIDGE_UNREADABLE: (
                sources["bridge_error"] or "bridge claims unreadable",
                "この作業フォルダの .beacon/bridges/ が読めるか確認して"
                "再実行してください。"),
        }.get(refusal, (refusal, "再実行してください。"))
        print("Aborted: 稼働中セッションの一覧を取得できないため、どのメモが"
              "孤児かを判定できません (%s)。" % detail, file=sys.stderr)
        print("  何も削除していません。判定できないまま消すと、動いている"
              "セッションの引き継ぎメモを孤児として巻き込みます。",
              file=sys.stderr)
        print("  %s" % recovery, file=sys.stderr)
        sys.exit(1)

    path = _get_notes_path()
    project_id = _cloud_project_id()
    local = _read_local_notes(path)
    cloud, cloud_error = ([], "")
    if project_id:
        cloud, cloud_error = _fetch_cloud_notes(project_id)
    merged, seen = [], set()
    for note in list(local) + list(cloud):
        key = _note_key(note)
        if key in seen:
            continue
        seen.add(key)
        merged.append(note)

    verdict = note_reap.classify(merged, live_ids,
                                 include_untagged=include_untagged)

    def _preview(local_go, cloud_go, local_keep, cloud_keep):
        out = sys.stdout if confirm else sys.stderr
        print("  稼働中と判定したセッション: %d 件" % len(live_ids), file=out)
        print("  孤児 (どの稼働中セッションにも属さない): %d 件"
              % len(verdict["orphans"]), file=out)
        for sid in sorted(verdict["by_session"],
                          key=lambda k: -verdict["by_session"][k]):
            print("    %s: %d 件" % (_session_label({"session_id": sid}),
                                     verdict["by_session"][sid]), file=out)
        if verdict["kept"]:
            print("  残す (稼働中セッションのメモ): %d 件"
                  % len(verdict["kept"]), file=out)
        if verdict["untagged"]:
            state = "削除します" if include_untagged else "残します"
            print("  セッション未記録のメモ: %d 件 — %s "
                  "(--include-untagged で削除対象に含められます)"
                  % (len(verdict["untagged"]), state), file=out)

    removed = _selective_delete(
        lambda n: note_reap.is_doomed(n, live_ids,
                                      include_untagged=include_untagged),
        label="終了したセッションのメモ",
        write_backups=_clear_backup_desc, confirm=confirm,
        rerun_hint="beacon note reap --yes",
        on_unconfirmed=UNCONFIRMED_REFUSE, preview=_preview,
        scope_sentence="対象は終了したセッションが書いたメモだけです "
                       "(稼働中セッションの引き継ぎメモは消えません)")
    return removed


def cmd_note_purge_probes():
    import cli_surface
    _selective_delete(
        _is_probe_note,
        label="点検メモ (%s)" % cli_surface.SURFACE_PROBE_SENTINEL,
        write_backups=_combined_backup_desc,
        confirm=os.environ.get("BEACON_NOTE_PURGE_CONFIRM") == "1",
        rerun_hint="beacon note purge-probes --confirm",
        on_unconfirmed=UNCONFIRMED_PREVIEW)


