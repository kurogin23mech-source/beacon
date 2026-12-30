#!/usr/bin/env python3
import json
import os
import re
import sys
from typing import Optional

from store import get_store
import core
import work_model

from commands_shared import (
    get_project_file,
    load_project,
    save_project,
    _get_api_client,
    _get_notes_path,
    _refuse_if_bus_origin,
    _resolve_bus_project_id,
    _maybe_record_milestone_occupation_event,
)


def _session_logs_dir() -> str:
    beacon_dir = os.path.dirname(get_project_file()) or ".beacon"
    return os.path.join(beacon_dir, "session_logs")


def _session_log_path(session_id: str) -> str:
    safe = re.sub(r"[^A-Za-z0-9._-]", "_", session_id) or "unknown"
    return os.path.join(_session_logs_dir(), f"{safe}.json")


def _read_local_session_log(session_id: str) -> Optional[dict]:
    path = _session_log_path(session_id)
    if not os.path.exists(path):
        return None
    try:
        with open(path, "r", encoding="utf-8") as f:
            return json.load(f)
    except (OSError, json.JSONDecodeError):
        return None


def _write_local_session_log(payload: dict) -> None:
    sid = payload.get("session_id", "")
    if not sid:
        return
    path = _session_log_path(sid)
    os.makedirs(os.path.dirname(path), exist_ok=True)
    existing = _read_local_session_log(sid) or {}
    existing.update(payload)
    tmp = path + ".tmp"
    with open(tmp, "w", encoding="utf-8") as f:
        json.dump(existing, f, ensure_ascii=False, indent=2, sort_keys=True)
        f.write("\n")
    os.replace(tmp, path)


def _push_session_log_to_cloud(payload: dict) -> bool:
    sid = payload.get("session_id", "")
    if not sid:
        return False
    body = {k: v for k, v in payload.items()
            if k != "session_id" and v is not None}
    try:
        return get_store().upsert_session_log(sid, body)
    except BaseException:
        if os.environ.get("BEACON_DEBUG") == "1":
            import traceback as _tb
            _tb.print_exc()
        return False


def _stamp_cloud_session_shutdown(session_id: str) -> bool:
    if not session_id:
        return False
    store = get_store()
    if not store.is_cloud():
        return False
    import datetime
    now_iso = datetime.datetime.now(datetime.timezone.utc).strftime(
        "%Y-%m-%dT%H:%M:%S.%f")[:-3] + "Z"
    body = {
        "last_active": now_iso,
        "last_poll_at": now_iso,
        "shutdown": True,
    }
    try:
        from auth import load_credentials
        if load_credentials() is None:
            return False
        client, cfg = _get_api_client()
        pid = cfg.get("project_id", "")
        if not pid:
            return False
        client.upsert_session(pid, session_id, body)
        return True
    except BaseException:
        if os.environ.get("BEACON_DEBUG") == "1":
            import traceback as _tb
            _tb.print_exc()
        return False


def _list_other_session_ids() -> list:
    seen = set()
    try:
        import session as _session
        current = _session.get_session_id()
    except Exception:
        current = ""

    try:
        data = load_project()
    except Exception:
        data = {"milestones": []}

    def _walk(entries):
        for e in entries or []:
            sid = (e.get("meta") or {}).get("session_id")
            if sid and sid != current:
                seen.add(sid)
            _walk(e.get("entries", []))

    for ms in data.get("milestones", []) or []:
        _walk(ms.get("entries", []))

    notes_path = _get_notes_path()
    if os.path.exists(notes_path):
        try:
            with open(notes_path, "r", encoding="utf-8") as f:
                for line in f:
                    line = line.strip()
                    if not line:
                        continue
                    try:
                        note = json.loads(line)
                    except json.JSONDecodeError:
                        continue
                    sid = note.get("session_id")
                    if sid and sid != current:
                        seen.add(sid)
        except OSError:
            pass

    try:
        for sid in get_store().list_session_ids():
            if sid and sid != current:
                seen.add(sid)
    except BaseException:
        if os.environ.get("BEACON_DEBUG") == "1":
            import traceback as _tb
            _tb.print_exc()

    return sorted(seen)


def _aggregate_and_persist(session_id: str, *, recovered: bool,
                            summary_override: Optional[str] = None) -> dict:
    import session_log as _slog
    from pathlib import Path as _Path
    beacon_dir = _Path(os.path.dirname(get_project_file()) or ".beacon")

    data = load_project()
    existing_local = _read_local_session_log(session_id)

    store = get_store()
    remote = store.get_session_log(session_id)
    if remote and (not existing_local
                   or remote.get("last_aggregated_at", "")
                      >= existing_local.get("last_aggregated_at", "")):
        existing_local = remote

    cloud_client = None
    cloud_pid = ""
    if store.is_cloud():
        try:
            from auth import load_credentials
            if load_credentials() is not None:
                cloud_client, cfg = _get_api_client()
                cloud_pid = cfg.get("project_id", "")
        except BaseException:
            if os.environ.get("BEACON_DEBUG") == "1":
                import traceback as _tb
                _tb.print_exc()

    payload = _slog.aggregate_session(
        project_data=data,
        beacon_dir=beacon_dir,
        session_id=session_id,
        recovered=recovered,
        summary_override=summary_override,
        cloud_client=cloud_client,
        cloud_project_id=cloud_pid,
        existing_log=existing_local,
    )
    _write_local_session_log(payload)
    _push_session_log_to_cloud(payload)
    return payload


def cmd_session_end():
    json_mode = os.environ.get("BEACON_JSON", "") == "1"
    summary_override = os.environ.get("BEACON_SUMMARY", "").strip() or None
    explicit_sid = os.environ.get("BEACON_SESSION_ID", "").strip()

    if _refuse_if_bus_origin(
        "session_end",
        {
            "session_id": explicit_sid,
            "summary_preview": (summary_override or "")[:80],
        },
    ):
        sys.exit(1)
    try:
        import session as _session
        sid = explicit_sid or _session.get_session_id()
    except Exception:
        sid = explicit_sid
    if not sid:
        print("Error: no session id (no .beacon/session.json and BEACON_SESSION_ID unset)",
              file=sys.stderr)
        sys.exit(1)

    _released_count = _release_all_occupations_for_session(sid)
    if _released_count:
        print(
            f"  released {_released_count} occupation claim(s) held by this "
            f"session (status unchanged)",
            file=sys.stderr,
        )

    _stamped = _stamp_cloud_session_shutdown(sid)
    if _stamped and os.environ.get("BEACON_DEBUG") == "1":
        print(f"  cloud session {sid} marked shutdown=true", file=sys.stderr)

    payload = _aggregate_and_persist(sid, recovered=False,
                                      summary_override=summary_override)
    if json_mode:
        print(json.dumps(payload, ensure_ascii=False))
    else:
        print(f"Session log upserted: {sid}")
        print(f"  notes: {len(payload.get('note_ids', []))}, "
              f"commits: {len(payload.get('commit_ids', []))}, "
              f"prs: {len(payload.get('pr_ids', []))}")


def cmd_session_rescue():
    json_mode = os.environ.get("BEACON_JSON", "") == "1"
    sids = _list_other_session_ids()
    results = []
    for sid in sids:
        try:
            payload = _aggregate_and_persist(sid, recovered=True)
            _stamp_cloud_session_shutdown(sid)
            results.append({"session_id": sid, "status": "ok",
                            "notes": len(payload.get("note_ids", [])),
                            "commits": len(payload.get("commit_ids", [])),
                            "prs": len(payload.get("pr_ids", [])),
                            "recovered": payload.get("recovered", False)})
        except BaseException as e:
            results.append({"session_id": sid, "status": "error", "error": str(e)})
    if json_mode:
        print(json.dumps(results, ensure_ascii=False))
    else:
        if not results:
            print("No other sessions to rescue.")
        else:
            for r in results:
                if r["status"] == "ok":
                    print(f"  {r['session_id']}: rescued "
                          f"(notes={r['notes']}, commits={r['commits']}, prs={r['prs']}, "
                          f"recovered={r['recovered']})")
                else:
                    print(f"  {r['session_id']}: error — {r.get('error','')}")


def cmd_session_log_list():
    json_mode = os.environ.get("BEACON_JSON", "") == "1"
    try:
        limit = int(os.environ.get("BEACON_LIMIT", "0") or 0)
    except ValueError:
        limit = 0

    entries = _list_session_logs_with_fallback(limit)

    if json_mode:
        print(json.dumps(entries, ensure_ascii=False))
        return
    if not entries:
        print("(no session logs)")
        return
    for e in entries:
        sid = e.get("session_id", "?")
        when = e.get("last_aggregated_at", "")
        summary = (e.get("summary") or "")[:120]
        print(f"  {sid} [{when}]: {summary}")


def cmd_session_log_show():
    json_mode = os.environ.get("BEACON_JSON", "") == "1"
    sid = os.environ.get("BEACON_SESSION_ID", "").strip()
    if not sid:
        print("Error: session id required", file=sys.stderr)
        sys.exit(1)
    entry = _read_local_session_log(sid)
    if entry is None:
        entry = get_store().get_session_log(sid)
    if entry is None:
        print(f"Session log not found: {sid}", file=sys.stderr)
        sys.exit(1)
    if json_mode:
        print(json.dumps(entry, ensure_ascii=False))
    else:
        print(f"Session: {entry.get('session_id','')}")
        print(f"Aggregated: {entry.get('last_aggregated_at','')}")
        print(f"Summary: {entry.get('summary','')}")
        print(f"Notes: {len(entry.get('note_ids', []))}")
        print(f"Commits: {len(entry.get('commit_ids', []))}")
        print(f"PRs: {len(entry.get('pr_ids', []))}")
        if entry.get("recovered"):
            print("(recovered)")


def _list_session_logs_with_fallback(limit: int) -> "list[dict]":
    entries: list[dict] = get_store().list_session_logs(limit=limit)
    if entries:
        return entries
    d = _session_logs_dir()
    if not os.path.isdir(d):
        return []
    for name in os.listdir(d):
        if not name.endswith(".json"):
            continue
        try:
            with open(os.path.join(d, name), "r", encoding="utf-8") as f:
                entries.append(json.load(f))
        except (OSError, json.JSONDecodeError):
            continue
    entries.sort(key=lambda e: e.get("last_aggregated_at", ""), reverse=True)
    return entries[:limit] if limit else entries


def cmd_session_log_handoff():
    import session_handoff

    json_mode = os.environ.get("BEACON_JSON", "") == "1"

    entries = _list_session_logs_with_fallback(1)

    if not entries:
        if json_mode:
            print(json.dumps({"session_id": None, "last_aggregated_at": None,
                              "required": None, "optional": [],
                              "missing": [session_handoff.REQUIRED_HEADING],
                              "note": "no session logs"}, ensure_ascii=False))
        else:
            print("引き継ぎがまだありません (session log が 1 件も無い"
                  " — 新しいプロジェクト、または前セッションが"
                  " /beacon-session-end を通っていない)。")
        return

    entry = entries[0]
    extracted = session_handoff.extract_handoff(entry.get("summary") or "")
    if json_mode:
        out = {
            "session_id": entry.get("session_id"),
            "last_aggregated_at": entry.get("last_aggregated_at"),
            "required": extracted["required"],
            "optional": extracted["optional"],
            "missing": extracted["missing"],
        }
        print(json.dumps(out, ensure_ascii=False))
        return
    print(session_handoff.format_handoff(entry, extracted))


def cmd_session_id():
    try:
        import session as _session
        sid = _session.resolve_active_session_id() or _session.get_session_id()
        if not sid:
            print("Error: failed to materialise session_id", file=sys.stderr)
            sys.exit(1)
        print(sid)
    except Exception as e:
        print(f"Error: {e}", file=sys.stderr)
        sys.exit(1)


def _resolve_current_session_id() -> str:
    try:
        import session as _session
        return _session.resolve_active_session_id() or ""
    except Exception:
        return ""


def cmd_session_focus():
    show = os.environ.get("BEACON_SESSION_FOCUS_SHOW", "") == "1"
    clear = os.environ.get("BEACON_SESSION_FOCUS_CLEAR", "") == "1"
    text = os.environ.get("BEACON_SESSION_FOCUS_TEXT", "")
    json_out = os.environ.get("BEACON_JSON", "") == "1"

    client, config = _get_api_client()
    project_id = _resolve_bus_project_id(config)
    session_id = _resolve_current_session_id()
    if not session_id:
        print("Error: could not resolve current session_id "
              "(run `beacon session id` first)", file=sys.stderr)
        sys.exit(1)

    if show:
        s = client.get_session(project_id, session_id)
        intent = s.get("intent") or {}
        if json_out:
            print(json.dumps(intent, ensure_ascii=False))
        else:
            txt = intent.get("text") or "(no intent set)"
            attn = intent.get("attention_required")
            print(f"focus: {txt}")
            if attn is not None:
                print(f"  attention_required: {attn}")
        return

    if clear:
        result = client.upsert_session_intent(
            project_id, session_id, text="", attention_required=None,
        )
    else:
        if not text:
            print("Usage: beacon session focus \"<text>\" "
                  "| --clear | --show [--json]", file=sys.stderr)
            sys.exit(2)
        result = client.upsert_session_intent(
            project_id, session_id, text=text, attention_required=None,
        )

    if json_out:
        print(json.dumps(result, ensure_ascii=False))
    else:
        intent = (result.get("intent") or {}).get("text") or "(cleared)"
        print(f"focus: {intent}")


def cmd_session_attention():
    set_val = os.environ.get("BEACON_SESSION_ATTENTION_SET", "")
    json_out = os.environ.get("BEACON_JSON", "") == "1"
    if set_val not in ("true", "false"):
        print("Usage: beacon session attention --set true|false [--json]",
              file=sys.stderr)
        sys.exit(2)

    client, config = _get_api_client()
    project_id = _resolve_bus_project_id(config)
    session_id = _resolve_current_session_id()
    if not session_id:
        print("Error: could not resolve current session_id", file=sys.stderr)
        sys.exit(1)

    flag = (set_val == "true")
    result = client.upsert_session_intent(
        project_id, session_id, text=None, attention_required=flag,
    )
    if json_out:
        print(json.dumps(result, ensure_ascii=False))
    else:
        print(f"attention_required: {flag}")


_WORKING_KIND_ALIASES = {
    "ms": "milestone", "milestone": "milestone",
    "task": "task", "e": "task",
    "opp": "opportunity", "opportunity": "opportunity",
}


def _parse_working_target(spec: str):
    spec = (spec or "").strip()
    if not spec:
        return None, None
    if ":" in spec:
        raw_kind, ident = spec.split(":", 1)
        kind = _WORKING_KIND_ALIASES.get(raw_kind.strip().lower(), raw_kind.strip().lower())
        return (kind or None), (ident.strip() or None)
    low = spec.lower()
    if low.startswith("ms-"):
        return "milestone", spec
    if low.startswith("e-"):
        return "task", spec
    return None, spec


def cmd_session_working():
    show = os.environ.get("BEACON_SESSION_WORKING_SHOW", "") == "1"
    clear = os.environ.get("BEACON_SESSION_WORKING_CLEAR", "") == "1"
    target_spec = os.environ.get("BEACON_SESSION_WORKING_TARGET", "")
    title = os.environ.get("BEACON_SESSION_WORKING_TITLE", "")
    json_out = os.environ.get("BEACON_JSON", "") == "1"

    modes = [m for m, on in
             (("--show", show), ("--clear", clear), ("--target", bool(target_spec)))
             if on]
    if len(modes) > 1:
        print(f"Error: {' and '.join(modes)} are mutually exclusive "
              "(pick one of --show / --clear / --target).", file=sys.stderr)
        sys.exit(2)

    client, config = _get_api_client()
    project_id = _resolve_bus_project_id(config)
    session_id = _resolve_current_session_id()
    if not session_id:
        print("Error: could not resolve current session_id "
              "(run `beacon session id` first)", file=sys.stderr)
        sys.exit(1)

    if show:
        s = client.get_session(project_id, session_id)
        wt = (s.get("intent") or {}).get("working_target") or {}
        if json_out:
            print(json.dumps(wt, ensure_ascii=False))
        else:
            tgt = (wt or {}).get("target") or {}
            if tgt.get("id"):
                title_s = f" ({tgt.get('title')})" if tgt.get("title") else ""
                print(f"working_target: {tgt.get('kind')}:{tgt.get('id')}{title_s}")
            else:
                print("working_target: (not declared — server derives from branch/cwd)")
        return

    if clear:
        result = client.upsert_session_intent(
            project_id, session_id, working_target={})
    else:
        kind, ident = _parse_working_target(target_spec)
        if not ident:
            print("Usage: beacon session working --target <kind:id> "
                  "[--title \"<t>\"] | --clear | --show [--json]\n"
                  "  kinds: ms|milestone, task|e, opp|opportunity "
                  "(bare ms-XX / e-XXXX infers kind)", file=sys.stderr)
            sys.exit(2)
        working_target = {
            "target": {"kind": kind or "", "id": ident, "title": title.strip()},
        }
        result = client.upsert_session_intent(
            project_id, session_id, working_target=working_target)

    if json_out:
        print(json.dumps(result, ensure_ascii=False))
    else:
        wt = (result.get("intent") or {}).get("working_target") or {}
        tgt = (wt or {}).get("target") or {}
        if tgt.get("id"):
            print(f"working_target: {tgt.get('kind')}:{tgt.get('id')}")
        else:
            print("working_target: (cleared)")


def cmd_session_fork():
    import subprocess as _sp

    ms_id = os.environ.get("BEACON_SESSION_FORK_MS_ID", "").strip()
    json_out = os.environ.get("BEACON_JSON", "") == "1"
    if not ms_id:
        print("Usage: beacon session fork <ms-id> [--json]", file=sys.stderr)
        sys.exit(2)

    data = load_project()
    ms_title = ""
    for ms in data.get("milestones", []):
        if ms.get("id") == ms_id:
            ms_title = work_model.target_label(ms)
            break
    if not ms_title:
        print(f"Error: milestone not found: {ms_id}", file=sys.stderr)
        sys.exit(1)

    import session as _session
    parent_session_id = _session.resolve_active_session_id() or ""

    parent_repo_path = os.getcwd()
    proc = _sp.run(
        ["git", "rev-parse", "--abbrev-ref", "HEAD"],
        capture_output=True, text=True, check=False, cwd=parent_repo_path,
    )
    parent_branch = proc.stdout.strip() if proc.returncode == 0 else ""

    try:
        result = _session.fork_workspace(
            ms_id, ms_title,
            parent_session_id=parent_session_id,
            parent_branch=parent_branch,
            parent_repo_path=parent_repo_path,
        )
    except (ValueError, RuntimeError) as e:
        print(f"Error: {e}", file=sys.stderr)
        sys.exit(1)

    if json_out:
        print(json.dumps(result, ensure_ascii=False))
    else:
        wt = result["worktree_path"]
        branch = result["branch"]
        channel_ok = result["fork_record"]["channel_install"]["ok"]
        print(f"Forked worktree: {wt}")
        print(f"  branch:        {branch}")
        print(f"  target_ms:     {ms_id} {ms_title}")
        print(f"  parent_branch: {parent_branch or '(unresolved)'}")
        print(f"  parent_sid:    {parent_session_id or '(unresolved)'}")
        if not channel_ok:
            print("  channel install failed — re-run `beacon channel install` "
                  "from the worktree once you cd into it")
        print("")
        print(f"  next: cd {wt} && bclaude")


def cmd_session_fork_list():
    import session as _session

    json_out = os.environ.get("BEACON_JSON", "") == "1"
    repo_root = os.getcwd()
    forks = _session.list_forks(repo_root)

    if json_out:
        print(json.dumps(forks, ensure_ascii=False))
        return

    if not forks:
        print("No active forks")
        return

    for fk in forks:
        print(f"{fk['worktree_path']}")
        print(f"  target:        {fk['target_ms_id']} {fk['target_ms_title']}")
        print(f"  child_branch:  {fk['child_branch']}")
        print(f"  parent_sid:    {fk['parent_session_id'] or '(unknown)'}")
        print(f"  parent_branch: {fk['parent_branch'] or '(unknown)'}")
        print(f"  created:       {fk['created_at']}")
        idle = fk.get("idle_seconds")
        if idle is None:
            activity = "⚠ 作業中かどうか判定できません (空いているとは限りません)"
        elif idle < _session.fork_idle_threshold_seconds():
            activity = f"⚠ 作業中 ({idle/60:.0f} 分前まで活動)"
        else:
            activity = f"最終活動: {idle/3600:.1f} 時間前"
        print(f"  activity:      {activity}")
        n = int(fk.get("unpromoted_notes") or 0)
        if n:
            print(f"  ⚠ 未昇格の引き継ぎメモ: {n} 件 "
                  f"(消す前に /beacon-session-end で昇格を検討)")
        print("")


def cmd_session_fork_cleanup():
    import subprocess
    import fork_cleanup as _fork_cleanup
    import session as _session

    json_out = os.environ.get("BEACON_JSON", "") == "1"
    raw_path = (os.environ.get("BEACON_FORK_PATH") or "").strip()
    force = os.environ.get("BEACON_FORK_CLEANUP_FORCE") == "1"
    idle_threshold = _session.fork_idle_threshold_seconds()

    if not raw_path:
        print("Error: worktree path required. Usage: beacon session fork cleanup "
              "<worktree-path> [--force]", file=sys.stderr)
        sys.exit(1)

    repo_root = os.getcwd()
    target = os.path.realpath(os.path.expanduser(raw_path))
    forks = _session.list_forks(repo_root)
    record = next((f for f in forks
                   if os.path.realpath(f["worktree_path"]) == target), None)
    if record is None:
        print(f"Error: {raw_path} is not an active fork worktree of this repo.",
              file=sys.stderr)
        print("  'beacon session fork list' shows the forks that can be cleaned up.",
              file=sys.stderr)
        sys.exit(1)

    branch = record.get("child_branch") or ""
    facts = _fork_cleanup.collect_git_facts(
        repo_root, record["worktree_path"], branch)
    verdict = _fork_cleanup.evaluate(
        record, force=force, idle_threshold=idle_threshold, facts=facts,
        backup=_fork_cleanup.make_notes_backup(repo_root), branch=branch)
    blockers = verdict["blockers"]
    hard_blockers = verdict["hard_blockers"]
    backup_path = verdict["backup_path"]
    n_notes = record.get("unpromoted_notes") or 0

    refusals = verdict["refusals"]
    if refusals:
        if json_out:
            print(json.dumps({"removed": False, "blockers": refusals,
                              "hard_blockers": hard_blockers,
                              "backup_failed": bool(hard_blockers),
                              "unpromoted_notes": n_notes,
                              "notes_backup": backup_path,
                              "forced": force,
                              "worktree_path": record["worktree_path"]},
                             ensure_ascii=False))
        else:
            print(f"削除しませんでした: {record['worktree_path']}", file=sys.stderr)
            for b in refusals:
                print(f"  - {b}", file=sys.stderr)
            if backup_path:
                print(f"  ℹ 削除はしていませんが、引き継ぎメモ {n_notes} 件の控えは "
                      f"取ってあります: {backup_path}", file=sys.stderr)
            if n_notes:
                print(f"  ℹ 引き継ぎメモが {n_notes} 件あります。このフォークで "
                      f"/beacon-session-end を走らせると、残す価値のあるものを "
                      f"ドキュメントへ昇格できます。", file=sys.stderr)
            if hard_blockers:
                print("  これはデータ保全の可否なので --force では通せません。"
                      "原因を解消してから再実行してください。", file=sys.stderr)
            elif not force:
                print("  承知の上で消すなら --force を付けてください。",
                      file=sys.stderr)
        sys.exit(1)

    errors = []
    worktree_removed = False
    branch_removed = False
    rm = subprocess.run(["git", "worktree", "remove", record["worktree_path"]],
                        cwd=repo_root, capture_output=True, text=True)
    if rm.returncode != 0 and force:
        rm = subprocess.run(
            ["git", "worktree", "remove", "--force", record["worktree_path"]],
            cwd=repo_root, capture_output=True, text=True)
    if rm.returncode != 0:
        errors.append(f"git worktree remove failed: {rm.stderr.strip()}")
    else:
        worktree_removed = True
        if branch:
            br = subprocess.run(["git", "branch", "-d", branch],
                                cwd=repo_root, capture_output=True, text=True)
            if br.returncode != 0:
                errors.append(f"git branch -d failed: {br.stderr.strip()}")
            else:
                branch_removed = True

    result = {
        "removed": worktree_removed,
        "branch_removed": branch_removed,
        "worktree_path": record["worktree_path"],
        "branch": branch,
        "unpromoted_notes": n_notes,
        "notes_backup": backup_path,
        "forced": force,
        "errors": errors,
    }
    if json_out:
        print(json.dumps(result, ensure_ascii=False))
    else:
        if worktree_removed:
            print(f"片付けました: {record['worktree_path']}")
            if branch_removed:
                print(f"  branch {branch} も削除しました")
            elif branch:
                print(f"  ⚠ branch {branch} は残っています "
                      f"(git branch -d が拒否しました)", file=sys.stderr)
        for e in errors:
            print(f"Error: {e}", file=sys.stderr)
        if backup_path:
            print(f"  引き継ぎメモ {n_notes} 件を退避: {backup_path}")
    if errors:
        sys.exit(1)


def _release_all_occupations_for_session(session_id: str) -> int:
    if not session_id:
        return 0
    import occupation as _occ
    data = load_project()
    try:
        import agent as _agent_for_se
        actor = _agent_for_se.get_actor()
    except Exception:
        actor = {}
    released = 0
    for coll in _occ.claim_target_collections(data):
        for rec in data.get(coll, []) or []:
            occ = rec.get("occupation")
            if not (occ and occ.get("session_id") == session_id):
                continue
            tid = rec.get("id", "")
            core.release_occupation(data, tid, reason="session-end")
            _maybe_record_milestone_occupation_event(
                data, tid, event_type="release", session_id=session_id,
                machine=actor.get("machine", ""), agent=actor.get("agent", ""),
                reason="session-end")
            released += 1
    if released:
        save_project(data, op={"op": "session_end_release", "count": released})
    return released
