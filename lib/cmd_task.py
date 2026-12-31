#!/usr/bin/env python3
import json
import os
import sys
from typing import Optional

from store import get_store
import core
import next_action
import occupation
import work_model

from commands_shared import (
    load_project,
    save_project,
    _append_changelog,
    _check_ms_status_for_write,
    _require_reason_or_skip,
    _resolve_current_author,
    _human_untriaged_bypass_refused,
    _HUMAN_UNTRIAGED_REFUSED_MSG,
    _print_residual_dups,
)


def cmd_entry_purge():
    entry_id = os.environ.get("BEACON_ENTRY_ID", "")
    reason = os.environ.get("BEACON_REASON", "")
    index_str = os.environ.get("BEACON_INDEX", "")
    json_mode = os.environ.get("BEACON_JSON", "") == "1"

    if not entry_id:
        print("Error: entry-id is required.", file=sys.stderr)
        print("  Usage: beacon entry purge <e-id> --reason \"...\" [--index <n>]",
              file=sys.stderr)
        sys.exit(1)
    if not reason:
        print("Error: --reason is required for entry purge "
              "(audit trail per CORE doc data-immutability-principle).",
              file=sys.stderr)
        sys.exit(1)
    index: Optional[int] = None
    if index_str:
        try:
            index = int(index_str)
        except ValueError:
            print(f"Error: --index must be an integer, got '{index_str}'.",
                  file=sys.stderr)
            sys.exit(1)

    store = get_store()
    try:
        data = store.load_project()
    except (RuntimeError, ConnectionError) as e:
        print(f"Error loading project: {e}", file=sys.stderr)
        sys.exit(1)
    matches = core.find_entries(data, entry_id)
    if not matches:
        print(f"Entry not found: {entry_id}", file=sys.stderr)
        sys.exit(1)
    if len(matches) > 1 and index is None:
        print(f"Entry '{entry_id}' has {len(matches)} duplicate records. "
              "Re-run with --index <n>:", file=sys.stderr)
        for i, e in enumerate(matches, 1):
            desc = e.get("description", "(no description)")
            etype = e.get("type", "?")
            print(f"  --index {i}  type={etype}  desc={desc[:60]}", file=sys.stderr)
        sys.exit(1)

    try:
        result = store.purge_entry(entry_id, reason=reason, index=index)
    except ValueError as e:
        print(f"Error: {e}", file=sys.stderr)
        sys.exit(1)

    purged = result["purged"]
    still_dirty = result["still_dirty"]
    dup_report = result["dup_report"]

    if not store.is_cloud():
        _append_changelog({
            "op": "entry_purge",
            "entry_id": entry_id,
            "index": index,
            "reason": reason,
            "purged_desc": purged.get("description", ""),
        })

    if json_mode:
        print(json.dumps({
            "id": purged.get("id", entry_id),
            "description": purged.get("description", ""),
            "purged": True,
            "still_dirty": still_dirty,
        }, ensure_ascii=False))
    else:
        print(f"Purged entry: [{purged.get('id', entry_id)}] "
              f"{purged.get('description', '')[:80]}")
        print(f"  Reason: {reason}")
        if still_dirty:
            _print_residual_dups(dup_report)


def cmd_task_add():
    description = os.environ.get("BEACON_DESCRIPTION", "")
    ms_id = os.environ.get("BEACON_MS_ID", "")
    entry_type = os.environ.get("BEACON_TYPE", "task")
    date = os.environ.get("BEACON_DATE", "")
    detail = os.environ.get("BEACON_DETAIL", "")
    requested_by = os.environ.get("BEACON_REQUESTED_BY", "")
    priority = os.environ.get("BEACON_PRIORITY", "")
    motivation = os.environ.get("BEACON_MOTIVATION", "")
    acceptance_criteria = os.environ.get("BEACON_ACCEPTANCE_CRITERIA", "")
    deadline = os.environ.get("BEACON_DEADLINE", "")
    allow_untriaged = os.environ.get("BEACON_ALLOW_UNTRIAGED", "") == "1"
    if _human_untriaged_bypass_refused():
        print(f"Error: {_HUMAN_UNTRIAGED_REFUSED_MSG}", file=sys.stderr)
        sys.exit(1)

    data = load_project()
    target = occupation.resolve_target(data, ms_id)

    if target.get("status") == "done":
        if sys.stdin.isatty():
            print(
                f"\n[ms-81 re-open prompt] [{target['id']}] {work_model.target_label(target)} "
                f"is done. Adding a task here will leave it stuck (the "
                f"write gate blocks commit / done on done milestones).",
                file=sys.stderr,
            )
            print(
                "   Options: (o) re-open as observing, (a) re-open as active, "
                "(s) skip prompt and add anyway, (n) abort",
                file=sys.stderr,
            )
            try:
                choice = input("   Choice [o/a/s/N]: ").strip().lower()
            except (EOFError, KeyboardInterrupt):
                choice = "n"
            if choice == "o":
                core.milestone_update(
                    data, ms_id, status="observing",
                    reason="re-opened to add task",
                )
                print(f"  re-opened {ms_id} as observing", file=sys.stderr)
            elif choice == "a":
                core.milestone_start(data, ms_id)
                print(f"  re-opened {ms_id} as active", file=sys.stderr)
            elif choice in ("", "n"):
                print("  aborted (no task added)", file=sys.stderr)
                sys.exit(1)
        else:
            print(
                f"[ms-81 re-open warning] adding to done MS [{target['id']}] "
                f"{work_model.target_label(target)} — task will be stuck (write gate blocks "
                f"future commits / done). Re-open with `beacon milestone start "
                f"{ms_id}` or `beacon milestone observe {ms_id}` first.",
                file=sys.stderr,
            )

    author = _resolve_current_author(data)
    try:
        eid = core.task_add(data, ms_id, description, entry_type=entry_type,
                            date=date, detail=detail, requested_by=requested_by,
                            priority=priority, motivation=motivation,
                            acceptance_criteria=acceptance_criteria,
                            deadline=deadline, author=author or None,
                            allow_untriaged=allow_untriaged)
    except ValueError as e:
        print(f"Error: {e}", file=sys.stderr)
        sys.exit(1)
    save_project(data)
    from_str = f" (from {requested_by})" if requested_by else ""
    print(f"Added {entry_type} [{eid}] to {work_model.target_label(target)}: {description}{from_str}")


def cmd_task_done():
    entry_id = os.environ.get("BEACON_ENTRY_ID", "")
    progress = os.environ.get("BEACON_PROGRESS", "")
    reason = _require_reason_or_skip("task done")
    outcome = os.environ.get("BEACON_OUTCOME", "")
    import terminal_gate as _tg
    ac_verdicts = _tg.ac_verdicts_from_env()
    ac_waive = _tg.ac_waive_from_env()
    import datetime
    today = datetime.datetime.now(datetime.timezone.utc).strftime("%Y-%m-%dT%H:%M:%SZ")

    data = load_project()
    import occupation
    result = occupation.find_target_entry(data, entry_id)
    if result:
        parent_ms, _, entry, _ = result
        if not _check_ms_status_for_write(
            parent_ms, f"task done {entry_id}"
        ):
            sys.exit(1)
        if entry.get("type") == "pr":
            from commands_shared import resolve_pr_head
            _num = core._extract_pr_number_from_url(
                (entry.get("meta") or {}).get("url", ""))
            _repo = core.recorded_pr_repo(entry)
            _state = ""
            if _num is not None and _repo:
                _head, _state, _err = resolve_pr_head(str(_num), _repo)
            if _state != "MERGED":
                print(
                    f"Error: PR [{entry_id}] は GitHub 上で取り込み済み (MERGED) と"
                    f"確かめられないため、task done では記録しません "
                    f"(GitHub の状態: {_state or '不明'})。\n"
                    "  取り込むなら `beacon pr merge` (関門を確かめて GitHub で取り込み、"
                    "確認してから記録する)、取り込まずに閉じるなら `beacon pr close` を"
                    "使ってください。",
                    file=sys.stderr,
                )
                sys.exit(1)
            ms, entry = core.pr_merge(data, entry_id, date=today)
            core.update_progress(ms, progress)
            save_project(data)
            print(f"Merged PR [{entry_id}]: {entry['description']}")
            print("  (GitHub 上で取り込み済みを確認して記録しました。GitHub は"
                  "変えていません)")
            if progress:
                print(f"  Progress: {ms.get('progress', 0)}%")
            return
    _decided_by = os.environ.get("BEACON_DECIDED_BY", "").strip()
    _evidence = [ln.strip() for ln in
                 os.environ.get("BEACON_DONE_EVIDENCE", "").splitlines() if ln.strip()]
    try:
        ms, entry = core.task_done(data, entry_id, date=today, reason=reason,
                                   outcome=outcome, ac_verdicts=ac_verdicts,
                                   ac_waive=ac_waive, decided_by=_decided_by,
                                   evidence=_evidence,
                                   capture_decision=True)
    except _tg.AcceptanceAdjudicationRequired as exc:
        print(f"Error: {exc}", file=sys.stderr)
        sys.exit(1)
    except ValueError as exc:
        print(f"Error: {exc}", file=sys.stderr)
        sys.exit(1)
    core.update_progress(ms, progress)
    save_project(data, op={"op": "task_done", "entry_id": entry_id, "reason": reason})
    print(f"Done: [{entry_id}] {entry['description']}")
    import acceptance as _acceptance
    unmet = _acceptance.format_unmet_warning(
        (entry.get("meta") or {}).get("ac_adjudication"))
    if unmet:
        print(unmet, file=sys.stderr)
    if reason:
        print(f"  Reason: {reason}")
    if outcome:
        print(f"  Outcome: {outcome}")
    if progress:
        print(f"  Progress: {ms.get('progress', 0)}%")
    issue_number = entry.get("meta", {}).get("issue_number")
    if issue_number:
        print(f"  Linked Issue: #{issue_number} — close it with: gh issue close {issue_number}")


def cmd_task_list():
    ms_id = os.environ.get("BEACON_MS_ID", "")
    json_mode = os.environ.get("BEACON_JSON", "") == "1"
    show_all = os.environ.get("BEACON_ALL", "") == "1"
    type_filter = os.environ.get("BEACON_TYPE_FILTER", "")
    data = load_project()
    target = occupation.resolve_target(data, ms_id)

    entries = core.filter_cancelled(target.get("entries", []), show_all)

    if type_filter:
        entries = [e for e in entries if e.get("type") == type_filter]

    if json_mode:
        output = {
            "milestone_id": target["id"],
            "milestone_title": target.get("title", ""),
            "entries": core.entries_to_json(entries),
        }
        print(json.dumps(output, ensure_ascii=False))
        return

    if not entries:
        print(f"No entries in {work_model.target_label(target)}")
        return

    icons = {"done": "\u25cf", "todo": "\u25cb", "cancelled": "\u2718"}
    for entry in entries:
        icon = icons.get(entry.get("status", "todo"), "?")
        etype = entry.get("type", "?")
        print(f"  {icon} [{entry['id']}] ({etype}) {entry['description']}")


def cmd_task_next():
    ms_id = os.environ.get("BEACON_MS_ID", "")
    json_mode = os.environ.get("BEACON_JSON", "") == "1"
    data = load_project()
    target = occupation.resolve_target(data, ms_id)
    entries = core.filter_cancelled(target.get("entries", []))
    ranked = next_action.rank_open_tasks(entries)

    if json_mode:
        chosen = ranked[0] if ranked else None
        output = {
            "milestone_id": target["id"],
            "milestone_title": work_model.target_label(target),
            "next": None,
            "alternatives": [],
            "open_task_count": len(ranked),
        }
        if chosen is not None:
            output["next"] = core.entries_to_json([chosen])[0]
            output["next"]["selection_reason"] = next_action.explain_choice(chosen)
            output["alternatives"] = [
                dict(core.entries_to_json([e])[0],
                     selection_reason=next_action.explain_choice(e))
                for e in ranked[1:3]
            ]
        print(json.dumps(output, ensure_ascii=False))
        return

    if not ranked:
        print(f"No open tasks in {work_model.target_label(target)}")
        return

    chosen = ranked[0]
    print(f"次の一手: [{chosen['id']}] {chosen.get('description', '')}")
    print(f"  根拠: {next_action.explain_choice(chosen)}")
    print(f"  対象: [{target['id']}] {work_model.target_label(target)}")
    if len(ranked) > 1:
        print(f"  別の選択肢 (残り {len(ranked) - 1} 件):")
        for entry in ranked[1:3]:
            print(f"    - [{entry['id']}] ({next_action.explain_choice(entry)}) "
                  f"{entry.get('description', '')}")


def cmd_task_show():
    entry_id = os.environ.get("BEACON_ENTRY_ID", "")
    json_mode = os.environ.get("BEACON_JSON", "") == "1"
    data = load_project()
    result = core.find_entry(data, entry_id)
    if not result:
        print(f"Entry not found: {entry_id}")
        sys.exit(1)
    ms, _, entry, _ = result

    if json_mode:
        output = {"milestone_id": ms["id"], "milestone_title": work_model.target_label(ms)}
        entry_json = core.entries_to_json([entry])[0]
        output.update(entry_json)
        print(json.dumps(output, ensure_ascii=False))
        return

    icons = {"done": "\u25cf", "todo": "\u25cb", "in_progress": "\u25d1",
             "waiting": "\u25cc", "in_review": "\u25d5", "observing": "\u25d5",
             "cancelled": "\u2718"}
    icon = icons.get(entry.get("status", "todo"), "?")
    print(f"{icon} [{entry['id']}] {entry.get('description', '')}")
    print(f"  Milestone: [{ms['id']}] {work_model.target_label(ms)}")
    print(f"  Type: {entry.get('type', '?')}  Status: {entry.get('status', '?')}")
    priority = entry.get("meta", {}).get("priority", "")
    if priority:
        print(f"  Priority: {priority}")
    print(f"  Created: {entry.get('created_at', '-')}  Done: {entry.get('done_at', '-')}")
    if entry.get("motivation"):
        print(f"  Why: {entry['motivation']}")
    if entry.get("acceptance_criteria"):
        print(f"  Done when: {entry['acceptance_criteria']}")
    if entry.get("behavior"):
        print(f"  Behavior: {entry['behavior']}")
    if entry.get("type") == "pr":
        meta = entry.get("meta", {})
        print(f"  PR status: {meta.get('pr_status', '-')}  Review: {meta.get('review_status', '-')}")
        if meta.get("url"):
            print(f"  URL: {meta['url']}")
        if meta.get("intent"):
            print(f"  Intent: {meta['intent']}")
        if meta.get("review_rationale"):
            print(f"  Rationale: {meta['review_rationale']}")
        if meta.get("author"):
            print(f"  Author: {meta['author']}")
    detail = entry.get("detail", "")
    if detail:
        print(f"\n{detail}")


def cmd_task_detail():
    entry_id = os.environ.get("BEACON_ENTRY_ID", "")
    detail = os.environ.get("BEACON_DETAIL", "")
    data = load_project()
    result = core.find_entry(data, entry_id)
    if not result:
        print(f"Entry not found: {entry_id}")
        sys.exit(1)
    _, _, entry, _ = result
    if detail:
        entry["detail"] = detail
        save_project(data)
        print(f"Updated detail for [{entry_id}] {entry.get('description', '')}")
    else:
        print(entry.get("detail", "(no detail)"))


def cmd_task_update():
    entry_id = os.environ.get("BEACON_ENTRY_ID", "")
    json_mode = os.environ.get("BEACON_JSON", "") == "1"
    ms_id = os.environ.get("BEACON_MS_ID", "")

    data = load_project()
    try:
        if ms_id:
            core.entry_move(data, entry_id, ms_id=ms_id)
        ms, entry = core.task_update(
            data, entry_id,
            description=os.environ.get("BEACON_DESCRIPTION", ""),
            status=os.environ.get("BEACON_STATUS", ""),
            detail=os.environ.get("BEACON_DETAIL", ""),
            motivation=os.environ.get("BEACON_MOTIVATION", ""),
            acceptance_criteria=os.environ.get("BEACON_ACCEPTANCE_CRITERIA", ""),
            behavior=os.environ.get("BEACON_BEHAVIOR", ""),
            priority=os.environ.get("BEACON_PRIORITY", ""),
            deadline=os.environ.get("BEACON_DEADLINE", ""),
        )
    except ValueError as e:
        print(str(e))
        sys.exit(1)
    save_project(data)
    if json_mode:
        print(json.dumps(core.entries_to_json([entry])[0], ensure_ascii=False))
    else:
        print(f"Updated: [{entry_id}] {entry.get('description', '')}")


def cmd_task_delete():
    print("Error: 'beacon task delete' is deprecated. Use 'beacon task cancel' instead.")
    print("  Physical deletion is not allowed — all cancellations are soft and traceable.")
    print("  Example: beacon task cancel <entry-id> --reason \"重複タスクのため\"")
    sys.exit(1)


def cmd_task_cancel():
    entry_id = os.environ.get("BEACON_ENTRY_ID", "")
    reason = _require_reason_or_skip("task cancel")
    json_mode = os.environ.get("BEACON_JSON", "") == "1"
    data = load_project()
    try:
        entry = core.task_delete(data, entry_id, reason=reason)
    except ValueError as e:
        print(str(e))
        sys.exit(1)
    save_project(data, op={"op": "task_cancel", "entry_id": entry_id, "reason": reason})
    if json_mode:
        print(json.dumps({"id": entry_id, "status": "cancelled"}, ensure_ascii=False))
    else:
        print(f"Cancelled: [{entry_id}] {entry.get('description', '')}")
        if reason:
            print(f"  Reason: {reason}")


def cmd_entry_move():
    entry_id = os.environ.get("BEACON_ENTRY_ID", "")
    task_id = os.environ.get("BEACON_TASK_ID", "")
    ms_id = os.environ.get("BEACON_MS_ID", "")

    if not entry_id or (not task_id and not ms_id):
        print("Usage: beacon entry move <entry-id> -t <task-id> | -m <ms-id>")
        sys.exit(1)

    data = load_project()
    try:
        core.entry_move(data, entry_id, task_id=task_id, ms_id=ms_id)
    except ValueError as e:
        print(str(e))
        sys.exit(1)
    save_project(data)
    if ms_id:
        print(f"Moved [{entry_id}] to {ms_id}")
    else:
        print(f"Moved [{entry_id}] under [{task_id}]")
