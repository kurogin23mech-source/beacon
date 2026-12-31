#!/usr/bin/env python3
import json
import os
import sys

import core
import occupation
from commands_shared import (
    get_project_file,
    load_project,
    save_project,
    _resolve_session_id,
    _resolve_commit_source,
    _check_ms_status_for_write,
    _read_fork_target_ms_id,
)


def cmd_log():
    summary = os.environ.get("BEACON_SUMMARY", "")
    commit_hash = os.environ.get("BEACON_HASH", "")
    message = os.environ.get("BEACON_MESSAGE", "")
    date = os.environ.get("BEACON_DATE", "")
    ms_id = os.environ.get("BEACON_MS_ID", "")
    progress = os.environ.get("BEACON_PROGRESS", "")
    behavior = os.environ.get("BEACON_BEHAVIOR", "")
    resolves = os.environ.get("BEACON_RESOLVES", "")
    resolves_explicit = os.environ.get("BEACON_RESOLVES_SET", "") == "1"
    json_mode = os.environ.get("BEACON_JSON", "") == "1"

    try:
        import agent as _agent
        actor = _agent.get_actor()
    except Exception:
        actor = None

    session_id = _resolve_session_id()
    source = _resolve_commit_source()

    if not ms_id:
        fork_target = _read_fork_target_ms_id()
        if fork_target:
            data_check = load_project()
            if any(m.get("id") == fork_target for m in occupation.target_records(data_check, "milestone")):
                ms_id = fork_target

    data = load_project()

    _profession = occupation.resolve_profession(data)
    _active_ms = [m for m in occupation.target_records(data, "milestone")
                  if m.get("status") in ("todo", "in_progress", "observing")]
    if _profession != "dev" and not ms_id and not _active_ms:
        msg = (f"{_profession} project has no milestones — commit "
               f"{commit_hash[:7] or '(unknown)'} not milestone-bound.")
        if json_mode:
            print(json.dumps({"status": "skipped", "milestone_binding": "none",
                              "profession": _profession, "note": msg},
                             ensure_ascii=False))
        else:
            print(msg)
        return

    result = core.log_commit(
        data, ms_id=ms_id, commit_hash=commit_hash,
        message=message, date=date, summary=summary, progress=progress,
        behavior=behavior, resolves=resolves, resolves_explicit=resolves_explicit,
        actor=actor, session_id=session_id, source=source,
    )
    save_project(data)

    if json_mode:
        print(json.dumps(result, ensure_ascii=False))
    elif result["status"] == "duplicate":
        print(f"Already logged: {commit_hash}")
    else:
        loc = f"[{result['matched_task']}]" if "matched_task" in result else result["milestone_title"]
        print(f"Logged {commit_hash} to {loc}")
        if progress:
            print(f"  Progress: {result['progress']}%")


def cmd_log_prepare():
    commit_hash = os.environ.get("BEACON_HASH", "")
    message = os.environ.get("BEACON_MESSAGE", "")
    date = os.environ.get("BEACON_DATE", "")
    ms_id = os.environ.get("BEACON_MS_ID", "")
    summary_text = os.environ.get("BEACON_SUMMARY", "")

    data = load_project()

    _profession = occupation.resolve_profession(data)
    _active_ms = [m for m in occupation.target_records(data, "milestone")
                  if m.get("status") in ("todo", "in_progress", "observing")]
    if _profession != "dev" and not _active_ms:
        print(json.dumps({
            "commit": {"hash": commit_hash, "message": message,
                       "date": date, "summary": summary_text},
            "current_summary": data.get("summary", ""),
            "profession": _profession,
            "milestone_binding": "none",
            "note": (f"{_profession} project has no milestones; this commit is "
                     "not milestone-bound. Report it without selecting a "
                     "milestone and skip progress evaluation."),
        }, ensure_ascii=False))
        return

    fork_target_ms_id = ""
    if not ms_id:
        fork_target_ms_id = _read_fork_target_ms_id()

    effective_ms_id = ms_id or fork_target_ms_id

    if effective_ms_id:
        for ms in occupation.target_records(data, "milestone"):
            if ms["id"] == effective_ms_id:
                targets = [ms]
                break
        else:
            if fork_target_ms_id and not ms_id:
                targets = [ms for ms in occupation.target_records(data, "milestone")
                           if ms["status"] in ("todo", "in_progress", "observing")]
                if not targets:
                    print("No active milestone. Run: beacon milestone start <ms-id>")
                    sys.exit(1)
            else:
                print(f"Milestone not found: {effective_ms_id}")
                sys.exit(1)
    else:
        targets = [ms for ms in occupation.target_records(data, "milestone") if ms["status"] in ("todo", "in_progress", "observing")]
        if not targets:
            print("No active milestone. Run: beacon milestone start <ms-id>")
            sys.exit(1)

    output = {
        "commit": {"hash": commit_hash, "message": message, "date": date, "summary": summary_text},
        "current_summary": data.get("summary", ""),
    }
    if fork_target_ms_id and not ms_id:
        output["fork_target_ms_id"] = fork_target_ms_id

    if len(targets) == 1:
        output["milestone"] = core.milestone_prepare_info(targets[0])
    else:
        output["candidates"] = [core.milestone_prepare_info(ms) for ms in targets]

    print(json.dumps(output, ensure_ascii=False))


def cmd_log_finalize():
    commit_hash = os.environ.get("BEACON_HASH", "")
    message = os.environ.get("BEACON_MESSAGE", "")
    date = os.environ.get("BEACON_DATE", "")
    ms_id = os.environ.get("BEACON_MS_ID", "")
    summary_text = os.environ.get("BEACON_SUMMARY", "")
    progress = os.environ.get("BEACON_PROGRESS", "")
    legacy_new_summary = os.environ.get("BEACON_NEW_SUMMARY", "")
    behavior = os.environ.get("BEACON_BEHAVIOR", "")
    resolves = os.environ.get("BEACON_RESOLVES", "")
    resolves_explicit = os.environ.get("BEACON_RESOLVES_SET", "") == "1"
    json_mode = os.environ.get("BEACON_JSON", "") == "1"

    try:
        import agent as _agent
        actor = _agent.get_actor()
    except Exception:
        actor = None

    session_id = _resolve_session_id()
    source = _resolve_commit_source()

    data = load_project()

    _profession = occupation.resolve_profession(data)
    _active_ms = [m for m in occupation.target_records(data, "milestone")
                  if m.get("status") in ("todo", "in_progress", "observing")]
    if _profession != "dev" and not ms_id and not _active_ms:
        msg = (f"{_profession} project has no milestones — commit "
               f"{commit_hash[:7] or '(unknown)'} recorded no milestone binding.")
        if json_mode:
            print(json.dumps({"ok": True, "milestone_binding": "none",
                              "profession": _profession, "note": msg},
                             ensure_ascii=False))
        else:
            print(msg)
        return

    try:
        target_ms = occupation.resolve_target(data, ms_id)
    except ValueError:
        target_ms = None
    if target_ms is not None:
        if not _check_ms_status_for_write(
            target_ms, f"log commit {commit_hash[:7]}"
        ):
            sys.exit(1)
    result = core.log_commit(
        data, ms_id=ms_id, commit_hash=commit_hash,
        message=message, date=date, summary=summary_text, progress=progress,
        behavior=behavior, resolves=resolves, resolves_explicit=resolves_explicit,
        actor=actor, session_id=session_id, source=source,
    )

    summary_was_ignored = bool(legacy_new_summary)

    save_project(data)

    if json_mode:
        result["summary_updated"] = False
        if summary_was_ignored:
            result["summary_deprecated"] = True
        print(json.dumps(result, ensure_ascii=False))
    else:
        if result["status"] == "duplicate":
            print(f"Already logged: {commit_hash} (updated progress)")
        else:
            loc = f"[{result['matched_task']}]" if "matched_task" in result else result["milestone_title"]
            print(f"Logged {commit_hash} → {loc}")
        if progress:
            print(f"  Progress: {result['progress']}%")
        if summary_was_ignored:
            sys.stderr.write(
                "[deprecated] --summary was provided but is no longer written to "
                "the project. The project summary path was retired in e-1040 — "
                "use the `project-vision` CORE doc for human narrative and the "
                "session_logs subcollection for per-session context. This "
                "argument will be removed in a future release.\n"
            )
