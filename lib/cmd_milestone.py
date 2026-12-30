#!/usr/bin/env python3
import os
import sys
import json
import subprocess

import core
import work_model
import occupation
import root_target
import deliverable_capture
import transition_approval as _ta

from commands_shared import (
    Optional,
    _HUMAN_UNTRIAGED_REFUSED_MSG,
    _actor_str,
    _ai_session_direct_completion_ban_active,
    _append_changelog,
    _fire_review_due_trigger,
    _gate_target_class,
    _get_triggers_dir,
    _human_untriaged_bypass_refused,
    _local_date,
    _print_evidence_guidance,
    _release_occupation_for_transition,
    _require_reason_or_skip,
    _resolve_current_author,
    _resolve_session_id,
    _spec_exists_for_ms,
    _spec_updated_at_for_target,
    get_store,
    load_project,
    save_project,
    verify_cloud_write_persisted,
)


def cmd_milestone_add():
    title = os.environ.get("BEACON_TITLE", "")
    target_date = os.environ.get("BEACON_TARGET_DATE", "")
    description = os.environ.get("BEACON_DESCRIPTION", "")
    priority = os.environ.get("BEACON_PRIORITY", "")
    objective = os.environ.get("BEACON_OBJECTIVE", "")
    acceptance_criteria = os.environ.get("BEACON_ACCEPTANCE_CRITERIA", "")
    owner = os.environ.get("BEACON_OWNER", "")
    assignee = os.environ.get("BEACON_ASSIGNEE", "")
    allow_untriaged = os.environ.get("BEACON_ALLOW_UNTRIAGED", "") == "1"
    if _human_untriaged_bypass_refused():
        print(f"Error: {_HUMAN_UNTRIAGED_REFUSED_MSG}", file=sys.stderr)
        sys.exit(1)
    data = load_project()
    _gate_target_class(data, "milestone")
    author = _resolve_current_author(data)
    try:
        ms_id = core.milestone_add(data, title, target_date, description=description,
                                   priority=priority, objective=objective,
                                   acceptance_criteria=acceptance_criteria,
                                   owner=owner, assignee=assignee,
                                   author=author or None,
                                   allow_untriaged=allow_untriaged)
    except ValueError as e:
        print(f"Error: {e}", file=sys.stderr)
        sys.exit(1)
    save_project(data)
    def _milestone_persisted(fresh: dict) -> bool:
        try:
            occupation.resolve_target(fresh, ms_id)
            return True
        except ValueError:
            return False

    verify_cloud_write_persisted(_milestone_persisted,
                                 what=f"milestone {ms_id} ({title})")
    print(f"Added milestone {ms_id}: {title}")
    if owner or assignee:
        if owner:
            print(f"  owner: {owner}")
        if assignee:
            print(f"  assignee: {assignee}")

    try:
        _fire_spec_needed_trigger(ms_id, title)
    except Exception:
        pass

    if not _is_bulk_milestone_add(data, ms_id):
        print(
            f"\n  Hint: SPEC (要求書 / 判断軌跡) を作成すると、サブエージェントや retrospection が"
            f"機能しやすくなります。`/beacon-spec {ms_id}` を実行するか、後で session-start で"
            f"warning が出たときに作成してください。"
        )
def _is_bulk_milestone_add(data: dict, current_ms_id: str) -> bool:
    import datetime as _dt
    try:
        now = _dt.datetime.now(_dt.timezone.utc)
        import occupation
        records = occupation.target_records(data, "milestone")
        prior = None
        for ms in reversed(records):
            if ms.get("id") == current_ms_id:
                continue
            prior = ms
            break
        if prior is None:
            return False
        prior_created = prior.get("created_at", "") or ""
        if not prior_created:
            return False
        prior_dt = _dt.datetime.fromisoformat(prior_created.replace("Z", "+00:00"))
        delta = (now - prior_dt).total_seconds()
        return delta < 60.0
    except Exception:
        return False
def cmd_milestone_list():
    json_mode = os.environ.get("BEACON_JSON", "") == "1"
    show_all = os.environ.get("BEACON_ALL", "") == "1"
    ms_filter_str = os.environ.get("BEACON_MS_FILTER", "")
    data = load_project()

    milestones = occupation.target_records(data, "milestone")
    if not show_all:
        milestones = [ms for ms in milestones if ms.get("status") != "cancelled"]

    if ms_filter_str:
        ms_ids = [m.strip() for m in ms_filter_str.split(",") if m.strip()]
        all_ids = {ms["id"] for ms in occupation.target_records(data, "milestone")}
        for ms_id in ms_ids:
            if ms_id not in all_ids:
                print(f"Error: milestone not found: {ms_id}", file=sys.stderr)
                sys.exit(1)
        milestones = [ms for ms in milestones if ms["id"] in ms_ids]

    if json_mode:
        output = {
            "name": data.get("name", ""),
            "summary": data.get("summary", ""),
            "profession": occupation.resolve_profession(data),
            "root": root_target.project_as_root_target(data),
            "owned_target_classes": list(occupation.owned_target_classes(data)),
            "target_advancement_frame": work_model.target_advancement_frame(data),
            "targets": occupation.project_targets(data),
            "stop_signals": occupation.stop_signal_rows(data),
            "milestones": [],
            "operations": [],
            "pending_operations": [],
        }
        _ms_out = []
        for ms in milestones:
            entries = ms.get("entries", [])
            total_tasks, done_tasks = core.count_task_status(entries)
            ms_item = {
                "id": ms["id"],
                "title": work_model.target_label(ms),
                "status": ms.get("status", "todo"),
                "progress": ms.get("progress", 0),
                "target_date": ms.get("target_date", ""),
                "total_tasks": total_tasks,
                "done_tasks": done_tasks,
            }
            for f in ("priority", "objective", "acceptance_criteria", "description"):
                if ms.get(f):
                    ms_item[f] = ms[f]
            _ms_out.append(ms_item)
        output["milestones"] = _ms_out
        import datetime as _dt
        today_str = _dt.date.today().isoformat()
        for op in data.get("operations", []):
            if op.get("status") == "open":
                entries = op.get("entries", [])
                runs = [e for e in entries if e.get("type") == "run_record"]
                open_incidents = [e for e in entries if e.get("type") == "incident" and e.get("status") == "open"]
                recent_runs = []
                for r in runs[-3:]:
                    recent_runs.append({"date": _local_date(r.get("date", "")), "status": r.get("status", "")})
                output["operations"].append({
                    "id": op["id"],
                    "title": work_model.target_label(op),
                    "status": op.get("status", "open"),
                    "log_source": op.get("log_source", ""),
                    "schedule": op.get("schedule", {}),
                    "recent_runs": recent_runs,
                    "open_incidents": open_incidents,
                })
            elif op.get("status") in ("todo", "in_progress"):
                entries = op.get("entries", [])
                op_tasks = [e for e in entries if e.get("type") == "operation_task"]
                op_tasks_done = sum(1 for t in op_tasks if t.get("status") == "done")
                output["pending_operations"].append({
                    "id": op["id"],
                    "title": work_model.target_label(op),
                    "status": op.get("status", ""),
                    "log_source": op.get("log_source", ""),
                    "schedule": op.get("schedule", {}),
                    "activation_hint": op.get("activation_hint", ""),
                    "objective": op.get("objective", ""),
                    "operation_tasks_total": len(op_tasks),
                    "operation_tasks_done": op_tasks_done,
                    "entries": entries,
                })
        print(json.dumps(output, ensure_ascii=False))
        return

    icons = {"done": "\u25cf", "in_progress": "\u25d1", "todo": "\u25cb",
             "waiting": "\u25cc", "in_review": "\u25d5", "observing": "\u25d5",
             "cancelled": "\u2718"}
    print(f"\u25a0 \u524d\u9032\u306e\u67a0\u7d44\u307f: {work_model.target_advancement_frame(data)}\n")
    _owned = occupation.owned_target_classes(data)
    if occupation.resolve_profession(data) != "dev" and _owned:
        print(f"  \u3053\u306e\u8077\u7a2e\u3067\u4f5c\u308c\u308b\u5bfe\u8c61: {', '.join(_owned)} "
              f"(\u4ed6\u8077\u7a2e\u306e\u5bfe\u8c61\u306f\u4f5c\u6210\u3067\u304d\u307e\u305b\u3093)\n")
    if occupation.resolve_profession(data) == "dev":
        for ms in milestones:
            icon = icons.get(ms["status"], "?")
            active = " \u25c0 ACTIVE" if ms["status"] == "in_progress" else ""
            progress = ms.get("progress", 0)
            print(f"  {icon} [{ms['id']}] {work_model.target_label(ms)} ({progress}%){active}")
    else:
        for t in occupation.project_targets(data):
            icon = icons.get(t["status"], "•")
            phase = t.get("detail", {}).get("phase", "")
            phase_note = f" [{phase}]" if phase else ""
            done = t["work_items_done"]
            total = t["work_items_total"]
            print(f"  {icon} [{t['id']}] {t['label']} ({t['status']}){phase_note} "
                  f"{done}/{total}")

    _stops = occupation.stop_signal_rows(data)
    if _stops:
        print("\n■ そろそろ切り上げでは？ (機構からの提示 — 続けるかはあなたの判断です)")
        for _row in _stops:
            print(f"  [{_row['id']}] {_row['label']}")
            for _sig in _row["signals"]:
                print(f"    - {_sig['message']}")


def cmd_milestone_start():
    ms_id = os.environ.get("BEACON_MS_ID", "")
    no_branch = os.environ.get("BEACON_NO_BRANCH", "") == "1"
    no_assignee = os.environ.get("BEACON_NO_ASSIGNEE", "") == "1"

    data = load_project()
    ms = core.milestone_start(data, ms_id)

    if not no_branch and not no_assignee:
        try:
            import agent as _agent_for_claim
            actor_for_claim = _agent_for_claim.get_actor()
        except Exception:
            actor_for_claim = {}
        sid_for_claim = _resolve_session_id() or ""
        _ms_claim, previous_claim = core.milestone_claim_occupation(
            data, ms_id,
            session_id=sid_for_claim,
            machine=actor_for_claim.get("machine", ""),
            agent=actor_for_claim.get("agent", ""),
        )
        if previous_claim and previous_claim.get("session_id") != sid_for_claim:
            prev_sid = previous_claim.get("session_id", "?")
            prev_machine = previous_claim.get("machine", "?")
            print(
                f"  [ms-81 occupation] previous claim by session "
                f"{prev_sid[:12]}... on {prev_machine} (claimed_at: "
                f"{previous_claim.get('claimed_at', '?')}). Proceeding with "
                f"takeover; if that session crashed, this is normal — if it is "
                f"still actively working, coordinate via beacon dm.",
                file=sys.stderr,
            )
            core.milestone_record_occupation_event(
                data, ms_id=ms_id, event_type="takeover",
                session_id=sid_for_claim,
                machine=actor_for_claim.get("machine", ""),
                agent=actor_for_claim.get("agent", ""),
                reason=f"superseded session {prev_sid[:12]}",
            )
        else:
            core.milestone_record_occupation_event(
                data, ms_id=ms_id, event_type="claim",
                session_id=sid_for_claim,
                machine=actor_for_claim.get("machine", ""),
                agent=actor_for_claim.get("agent", ""),
            )

    actor_str = ""
    if not no_assignee:
        try:
            import agent as _agent
            actor = _agent.get_actor()
            actor_str = actor.get("agent", "") or actor.get("machine", "")
            if actor_str:
                _ms_unused, _added = core.milestone_assignee_add(
                    data, ms_id, actor_str
                )
        except Exception as e:
            print(f"  warning: could not auto-add assignee: {e}", file=sys.stderr)

    branch_name = ""
    branch_msg = ""
    workspace_path = ""
    non_git_skip = False
    if not no_branch:
        if not _is_git_project():
            non_git_skip = True
        else:
            try:
                import branch as _branch
                branch_name = _branch.ms_branch_name(ms_id, ms.get("title", ""))
                if _is_in_main_project_root():
                    import worktree as _worktree
                    workspace_path = os.path.join(".worktrees", branch_name)
                    try:
                        wt = _worktree.create_workspace(workspace_path, branch_name)
                        branch_msg = "worktree created" if wt["created"] else "worktree exists"
                    except _worktree.GitNotInstalledError:
                        branch_name = ""
                        workspace_path = ""
                    except _worktree.WorktreeCreateError as exc:
                        print(f"  warning: could not create worktree: {exc}", file=sys.stderr)
                        branch_name = ""
                        workspace_path = ""
                else:
                    branch_msg = _ensure_on_branch(branch_name)
            except _NotAGitRepoError:
                branch_name = ""
            except Exception as e:
                print(f"  warning: could not create/switch branch: {e}", file=sys.stderr)

    save_project(data)
    print(f"Activated: {work_model.target_label(ms)}")
    if actor_str and not no_assignee:
        print(f"  assignee: {actor_str}")
    if branch_name and branch_msg:
        print(f"  branch: {branch_name} ({branch_msg})")
    if workspace_path:
        print(f"  next: cd {workspace_path} && bclaude")
        print(f"        (新しいセッションをこの worktree で開いて作業してください — "
              f"同 cwd で並走すると別マイルストーンの作業を同じ branch に書く事故が起きるため)")
    if non_git_skip:
        print("  workspace: non-git project, worktree step skipped "
              "(logical occupation only)")
def _is_git_project() -> bool:
    candidates = [os.getcwd()]
    beacon_root = os.environ.get("BEACON_ROOT", "")
    if beacon_root and beacon_root not in candidates:
        candidates.append(beacon_root)
    for root in candidates:
        if os.path.exists(os.path.join(root, ".git")):
            return True
    try:
        r = subprocess.run(
            ["git", "rev-parse", "--git-dir"],
            capture_output=True, text=True, timeout=5,
        )
        return r.returncode == 0
    except (FileNotFoundError, OSError):
        return False
def _is_in_main_project_root() -> bool:
    try:
        gd = subprocess.run(
            ["git", "rev-parse", "--git-dir"],
            capture_output=True, text=True, timeout=5,
        )
        cd = subprocess.run(
            ["git", "rev-parse", "--git-common-dir"],
            capture_output=True, text=True, timeout=5,
        )
    except (FileNotFoundError, OSError):
        return True
    if gd.returncode != 0 or cd.returncode != 0:
        return True
    return os.path.abspath(gd.stdout.strip()) == os.path.abspath(cd.stdout.strip())
class _NotAGitRepoError(RuntimeError):
    pass
def _ensure_on_branch(branch_name: str) -> str:
    try:
        check = subprocess.run(
            ["git", "rev-parse", "--is-inside-work-tree"],
            capture_output=True, text=True, timeout=5,
        )
    except (FileNotFoundError, OSError) as e:
        raise _NotAGitRepoError("git not available") from e
    if check.returncode != 0 or check.stdout.strip() != "true":
        raise _NotAGitRepoError("not inside a git work tree")

    cur = subprocess.run(
        ["git", "branch", "--show-current"],
        capture_output=True, text=True, timeout=5,
    )
    current = cur.stdout.strip() if cur.returncode == 0 else ""
    if current == branch_name:
        return "already on it"

    exists = subprocess.run(
        ["git", "show-ref", "--verify", "--quiet",
         f"refs/heads/{branch_name}"],
        capture_output=True, text=True, timeout=5,
    )
    if exists.returncode == 0:
        sw = subprocess.run(
            ["git", "checkout", branch_name],
            capture_output=True, text=True, timeout=10,
        )
        if sw.returncode != 0:
            err = sw.stderr.strip() or "checkout failed"
            print(f"  warning: branch {branch_name} exists but checkout failed: {err}",
                  file=sys.stderr)
            return "preserved"
        return "switched"

    create = subprocess.run(
        ["git", "checkout", "-b", branch_name],
        capture_output=True, text=True, timeout=10,
    )
    if create.returncode != 0:
        err = create.stderr.strip() or "create failed"
        print(f"  warning: could not create {branch_name}: {err}", file=sys.stderr)
        return "preserved"
    return "created"
def _prompt_close_leftover_worktree(ms_id: str, transition: str) -> None:
    try:
        data = load_project()
    except Exception:
        return
    ms = next((m for m in occupation.target_records(data, "milestone") if m.get("id") == ms_id), None)
    if ms is None:
        return
    try:
        import branch as _branch
        branch_name = _branch.ms_branch_name(ms_id, ms.get("title", ""))
    except Exception:
        return
    workspace_path = os.path.join(".worktrees", branch_name)
    if not os.path.exists(workspace_path):
        return
    msg = (
        f"\n[ms-81 transition prompt] worktree still present at "
        f"{workspace_path} after {transition} of [{ms_id}].\n"
        f"   Leftover worktrees can be (re-)entered by other sessions; "
        f"cleanup keeps the audit trail tight."
    )
    print(msg, file=sys.stderr)
    if not sys.stdin.isatty():
        print(
            "   (non-interactive — leaving the worktree in place; clean up "
            "with `beacon milestone workspace-cleanup " + ms_id + "` when "
            "convenient.)",
            file=sys.stderr,
        )
        return
    try:
        choice = input("   Auto-close worktree? [y/N]: ").strip().lower()
    except (EOFError, KeyboardInterrupt):
        choice = "n"
    if choice in ("y", "yes"):
        os.environ["BEACON_MS_ID"] = ms_id
        cmd_milestone_workspace_cleanup()
    else:
        print(
            f"   leaving worktree in place; run `beacon milestone "
            f"workspace-cleanup {ms_id}` to remove later.",
            file=sys.stderr,
        )
_DONE_BAN_ERROR = (
    "Error: completing {ms_id} directly (without the review gate) from "
    "an AI session is refused (ms-119 / e-4008 structural guard).\n"
    "  『構造発火・非迂回』requires the completion gate to be "
    "non-bypassable for AI sessions — a bare `done` skipped the review.\n"
    "  Paths forward (= one of these):\n"
    "    1. beacon milestone done {ms_id} --review — route through the "
    "目的達成 gate (AI assembles evidence, human approves).\n"
    "    2. BEACON_TARGET_COMPLETE_USER_OVERRIDE=1 — explicit user opt-in "
    "for a one-off straight completion.\n"
    "    3. BEACON_SESSION_KIND=human — declare the calling session is "
    "human-driven (= straight terminal use)."
)
_OBSERVE_BAN_ERROR = (
    "Error: moving {ms_id} to observing directly (without the review gate) "
    "from an AI session is refused (ms-119 / e-4008 structural guard).\n"
    "  observing は『基本目的は達成済み・運用に回してよい』という完了主張なので、"
    "done と同じくゲートを迂回できません (observe で素通り着地する抜け穴を塞ぐ)。\n"
    "  Paths forward (= one of these):\n"
    "    1. beacon milestone observe {ms_id} --review — route through the "
    "目的達成 gate (AI assembles evidence, human approves).\n"
    "    2. BEACON_TARGET_COMPLETE_USER_OVERRIDE=1 — explicit user opt-in "
    "for a one-off straight observe.\n"
    "    3. BEACON_SESSION_KIND=human — declare the calling session is "
    "human-driven (= straight terminal use)."
)
def _milestone_status(data: dict, ms_id: str) -> str:
    for _m in occupation.target_records(data, "milestone"):
        if _m.get("id") == ms_id:
            return _m.get("status", "")
    return ""
def _completion_gate_or_route(data: dict, ms_id: str, *, old_state: str,
                              new_state: str, reason: str, ban_error: str) -> bool:
    if not _ta.is_attainment_transition("milestone", old_state, new_state):
        return False
    if os.environ.get("BEACON_REVIEW", "") == "1":
        _route_completion_to_review(data, ms_id, reason=reason,
                                    new_state=new_state)
        return True
    if _ai_session_direct_completion_ban_active():
        print(ban_error.format(ms_id=ms_id), file=sys.stderr)
        sys.exit(2)
    return False
def cmd_milestone_done():
    ms_id = os.environ.get("BEACON_MS_ID", "")
    reason = _require_reason_or_skip("milestone done")
    data = load_project()
    old_state = _milestone_status(data, ms_id)
    if _completion_gate_or_route(data, ms_id, old_state=old_state,
                                 new_state="done", reason=reason,
                                 ban_error=_DONE_BAN_ERROR):
        return
    ms = core.milestone_done(data, ms_id, reason=reason)
    _release_occupation_for_transition(data, ms_id, reason="done")
    deliverable_capture.capture_target_completion(data, ms, reason=reason)
    save_project(data, op={"op": "milestone_done", "ms_id": ms_id, "reason": reason})
    _fire_review_due_trigger(ms_id, "milestone", old_state, "done",
                             target_title=work_model.target_label(ms),
                             has_spec=_spec_exists_for_ms(ms_id), gated=False)
    _prompt_close_leftover_worktree(ms_id, "done")
    print(f"Completed: {work_model.target_label(ms)}")
    if reason:
        print(f"  Reason: {reason}")
def _route_completion_to_review(data: dict, ms_id: str, *, reason: str,
                                new_state: str = "done") -> None:
    try:
        target = core._find_approval_target(data, ms_id)
    except ValueError as e:
        print(f"Error: {e}", file=sys.stderr)
        sys.exit(1)
    old_state = target.get("status", "")
    if not _ta.requires_spine_approval("milestone", old_state, new_state):
        print(
            f"Error: {ms_id} の {old_state} → {new_state} は目的達成レビュー対象外です "
            f"(完了主張の遷移ではありません)。",
            file=sys.stderr)
        sys.exit(1)
    eid = core.target_transition_approval_add(
        data, ms_id, old_state=old_state, new_state=new_state,
        intent=reason, actor=_actor_str(),
        session_id=_resolve_session_id() or "")
    save_project(data, op={"op": "target_transition_approval_add",
                           "target_id": ms_id, "entry_id": eid})
    _fire_review_due_trigger(ms_id, "milestone", old_state, new_state,
                             target_title=target.get("title", ""),
                             has_spec=_spec_exists_for_ms(ms_id), gated=True)
    print(f"目的達成レビュー依頼を作成: {eid}")
    print(f"  {ms_id}: {old_state} -> {new_state} (完了主張、人間承認待ち)")
    if reason:
        print(f"  intent: {reason}")
    _gap = _ta.format_criteria_gap(
        _ta.assess_completion_criteria(
            has_spec=_spec_exists_for_ms(ms_id),
            objective=target.get("objective", ""),
            acceptance=target.get("acceptance_criteria", ""),
            intent=reason),
        target_id=ms_id)
    if _gap:
        print(_gap)
    _bgap = _ta.format_backlog_gap(
        core.unstarted_priority_tasks(target), target_id=ms_id,
        spec_updated_at=_spec_updated_at_for_target(ms_id))
    if _bgap:
        print(_bgap)
    _print_evidence_guidance(eid, ms_id)
    print(f"  確定 (= 遷移実行): beacon target approve {eid} [--rationale <text>]")
    print(f"  却下 (= 遷移せず): beacon target reject {eid} [--rationale <text>]")
def cmd_milestone_wait():
    ms_id = os.environ.get("BEACON_MS_ID", "")
    reason = _require_reason_or_skip("milestone wait")
    if not ms_id:
        print("Usage: beacon milestone wait <ms-id> --reason <text>",
              file=sys.stderr)
        sys.exit(1)
    data = load_project()
    try:
        ms = core.milestone_wait(data, ms_id, reason=reason)
    except ValueError as e:
        print(f"Error: {e}", file=sys.stderr)
        sys.exit(1)
    _release_occupation_for_transition(data, ms_id, reason="wait")
    save_project(data, op={"op": "milestone_wait", "ms_id": ms_id,
                           "reason": reason})
    _prompt_close_leftover_worktree(ms_id, "wait")
    print(f"Waiting: [{ms['id']}] {work_model.target_label(ms)}")
    if reason:
        print(f"  Reason: {reason}")
def cmd_milestone_occupations():
    ms_filter = os.environ.get("BEACON_MS_ID", "").strip()
    json_mode = os.environ.get("BEACON_JSON", "") == "1"
    data = load_project()
    log = data.get("worktree_sessions", [])
    if ms_filter:
        log = [e for e in log if e.get("ms_id") == ms_filter]
    if json_mode:
        print(json.dumps(log, ensure_ascii=False))
        return
    if not log:
        print("(no occupation events recorded)")
        return
    for ev in log:
        ev_type = ev.get("event_type", "?")
        ev_ms = ev.get("ms_id", "?")
        ev_sid = (ev.get("session_id") or "?")[:14]
        ev_machine = ev.get("machine", "")
        ev_agent = ev.get("agent", "")
        ev_at = ev.get("at", "")
        ev_reason = ev.get("reason", "")
        actor_str = f"{ev_machine}/{ev_agent}" if ev_machine or ev_agent else "?"
        line = f"  {ev_at[:19]} [{ev_type:8}] {ev_ms:6} by {ev_sid}... ({actor_str})"
        if ev_reason:
            line += f"  — {ev_reason}"
        print(line)
def cmd_milestone_release():
    ms_id = os.environ.get("BEACON_MS_ID", "")
    if not ms_id:
        print("Usage: beacon milestone release <ms-id>", file=sys.stderr)
        sys.exit(1)
    data = load_project()
    try:
        _ms, released = core.milestone_release_occupation(
            data, ms_id, reason="manual"
        )
    except ValueError as e:
        print(f"Error: {e}", file=sys.stderr)
        sys.exit(1)
    if released:
        sid = _resolve_session_id() or ""
        try:
            import agent as _agent_for_release
            actor = _agent_for_release.get_actor()
        except Exception:
            actor = {}
        core.milestone_record_occupation_event(
            data, ms_id=ms_id, event_type="release",
            session_id=sid,
            machine=actor.get("machine", ""),
            agent=actor.get("agent", ""),
            reason="manual",
        )
        save_project(data, op={"op": "milestone_release", "ms_id": ms_id})
        prev_sid = released.get("session_id", "?")
        print(
            f"Released: [{ms_id}] (was claimed by session "
            f"{prev_sid[:12] if prev_sid else '?'}...)"
        )
    else:
        print(f"Released: [{ms_id}] (was not occupied; no-op)")
def cmd_milestone_observe():
    ms_id = os.environ.get("BEACON_MS_ID", "")
    reason = _require_reason_or_skip("milestone observe")
    if not ms_id:
        print("Usage: beacon milestone observe <ms-id> --reason <text> [--review]",
              file=sys.stderr)
        sys.exit(1)
    data = load_project()
    old_state = _milestone_status(data, ms_id)
    if _completion_gate_or_route(data, ms_id, old_state=old_state,
                                 new_state="observing", reason=reason,
                                 ban_error=_OBSERVE_BAN_ERROR):
        return
    try:
        ms = core.milestone_update(data, ms_id, status="observing",
                                   reason=reason)
    except ValueError as e:
        print(f"Error: {e}", file=sys.stderr)
        sys.exit(1)
    _release_occupation_for_transition(data, ms_id, reason="observe")
    save_project(data, op={"op": "milestone_observe", "ms_id": ms_id,
                           "reason": reason})
    _fire_review_due_trigger(ms_id, "milestone", old_state, "observing",
                             target_title=work_model.target_label(ms),
                             has_spec=_spec_exists_for_ms(ms_id), gated=False)
    _prompt_close_leftover_worktree(ms_id, "observe")
    print(f"Observing: [{ms['id']}] {work_model.target_label(ms)}")
    if reason:
        print(f"  Reason: {reason}")
def cmd_milestone_join():
    ms_id = os.environ.get("BEACON_MS_ID", "")
    do_checkout = os.environ.get("BEACON_CHECKOUT", "") == "1"

    if not ms_id:
        print("Usage: beacon ms join <ms-id> [--checkout]", file=sys.stderr)
        sys.exit(1)

    data = load_project()

    ms = next((m for m in occupation.target_records(data, "milestone") if m.get("id") == ms_id), None)
    if ms is None:
        print(f"Error: Milestone not found: {ms_id}", file=sys.stderr)
        sys.exit(1)

    import agent as _agent
    actor = _agent.get_actor()
    actor_str = actor.get("agent", "") or actor.get("machine", "")
    if not actor_str:
        print("Error: could not resolve agent identity (lib/agent.py)",
              file=sys.stderr)
        sys.exit(1)

    try:
        _ms, added = core.milestone_assignee_add(data, ms_id, actor_str)
    except ValueError as e:
        print(f"Error: {e}", file=sys.stderr)
        sys.exit(1)

    save_project(data)

    if added:
        print(f"Joined: [{ms_id}] {ms.get('title','')} as {actor_str}")
    else:
        print(f"Already on [{ms_id}] as {actor_str} (no-op)")

    if not do_checkout:
        return

    try:
        import branch as _branch
        branch_name = _branch.ms_branch_name(ms_id, ms.get("title", ""))
    except Exception as e:
        print(f"  warning: could not derive branch name: {e}", file=sys.stderr)
        return

    try:
        msg = _ensure_on_branch(branch_name)
        print(f"  branch: {branch_name} ({msg})")
        return
    except _NotAGitRepoError:
        print("  warning: not in a git repo; --checkout skipped",
              file=sys.stderr)
        return
    except Exception:
        pass

    fetch = subprocess.run(
        ["git", "fetch", "origin", branch_name],
        capture_output=True, text=True, timeout=30,
    )
    if fetch.returncode != 0:
        print(f"  warning: fetch origin {branch_name} failed; "
              f"branch may not exist yet on remote", file=sys.stderr)
        return
    co = subprocess.run(
        ["git", "checkout", "-B", branch_name,
         f"origin/{branch_name}"],
        capture_output=True, text=True, timeout=10,
    )
    if co.returncode == 0:
        print(f"  branch: {branch_name} (tracked from origin)")
    else:
        print(f"  warning: checkout {branch_name} failed: "
              f"{co.stderr.strip()}", file=sys.stderr)
def cmd_milestone_show():
    ms_id = os.environ.get("BEACON_MS_ID", "")
    json_mode = os.environ.get("BEACON_JSON", "") == "1"
    data = load_project()

    for ms in occupation.target_records(data, "milestone"):
        if ms["id"] == ms_id:
            entries = ms.get("entries", [])
            total_tasks, done_tasks = core.count_task_status(entries)
            if json_mode:
                output = {
                    "id": ms["id"],
                    "title": work_model.target_label(ms),
                    "description": ms.get("description", ""),
                    "status": ms.get("status", "todo"),
                    "progress": ms.get("progress", 0),
                    "target_date": ms.get("target_date", ""),
                    "total_tasks": total_tasks,
                    "done_tasks": done_tasks,
                    "entries": core.entries_to_json(entries),
                }
                for f in ("priority", "objective", "acceptance_criteria"):
                    if ms.get(f):
                        output[f] = ms[f]
                print(json.dumps(output, ensure_ascii=False))
            else:
                icons = {"done": "\u25cf", "in_progress": "\u25d1", "todo": "\u25cb",
                         "waiting": "\u25cc", "in_review": "\u25d5", "cancelled": "\u2718"}
                icon = icons.get(ms["status"], "?")
                print(f"{icon} [{ms['id']}] {work_model.target_label(ms)}")
                if ms.get("description"):
                    print(f"  {ms['description']}")
                print(f"  Status: {ms['status']}  Progress: {ms.get('progress', 0)}%")
                print(f"  Target: {ms.get('target_date') or '-'}")
                print(f"  Tasks: {done_tasks}/{total_tasks} done")
            return

    print(f"Milestone not found: {ms_id}")
    sys.exit(1)
def cmd_milestone_update():
    ms_id = os.environ.get("BEACON_MS_ID", "")
    json_mode = os.environ.get("BEACON_JSON", "") == "1"
    status = os.environ.get("BEACON_STATUS", "")
    reason = os.environ.get("BEACON_REASON", "")

    decision_fields = bool(
        status
        or os.environ.get("BEACON_OWNER", "")
        or os.environ.get("BEACON_ASSIGNEE", "")
    )
    if decision_fields and not reason:
        print(
            "Error: --reason is required when changing status / owner / "
            "assignee. These are team-visible decisions and the decision "
            "trail must record the 'why' (CORE doc data-immutability-principle).",
            file=sys.stderr,
        )
        print(
            "  Example: beacon milestone update ms-42 --status observing "
            "--reason 'merge after ms-43 lands'",
            file=sys.stderr,
        )
        sys.exit(1)

    data = load_project()
    try:
        ms = core.milestone_update(
            data, ms_id,
            title=os.environ.get("BEACON_TITLE", ""),
            progress=os.environ.get("BEACON_PROGRESS", ""),
            target_date=os.environ.get("BEACON_TARGET_DATE", ""),
            status=status,
            description=os.environ.get("BEACON_DESCRIPTION", ""),
            reason=reason,
            priority=os.environ.get("BEACON_PRIORITY", ""),
            objective=os.environ.get("BEACON_OBJECTIVE", ""),
            acceptance_criteria=os.environ.get("BEACON_ACCEPTANCE_CRITERIA", ""),
            owner=os.environ.get("BEACON_OWNER", ""),
            assignee=os.environ.get("BEACON_ASSIGNEE", ""),
        )
    except ValueError as e:
        print(str(e))
        sys.exit(1)
    changelog_op = {"op": f"milestone_{status}", "ms_id": ms_id, "reason": reason} if status else None
    save_project(data, op=changelog_op)
    if json_mode:
        print(json.dumps({"id": ms["id"], "title": work_model.target_label(ms),
                          "status": ms["status"], "progress": ms.get("progress", 0)},
                         ensure_ascii=False))
    else:
        print(f"Updated: [{ms['id']}] {work_model.target_label(ms)}")
def cmd_milestone_delete():
    ms_id = os.environ.get("BEACON_MS_ID", "")
    reason = os.environ.get("BEACON_REASON", "")
    json_mode = os.environ.get("BEACON_JSON", "") == "1"
    if not reason:
        print("Error: --reason is required for milestone delete.")
        print("  Example: beacon milestone delete <ms-id> --reason \"スコープアウト: 別MSに統合\"")
        sys.exit(1)
    data = load_project()
    try:
        ms = core.milestone_delete(data, ms_id, reason=reason)
    except ValueError as e:
        print(str(e))
        sys.exit(1)
    save_project(data, op={"op": "milestone_delete", "ms_id": ms_id, "reason": reason})
    if json_mode:
        print(json.dumps({"id": ms["id"], "status": "cancelled"}, ensure_ascii=False))
    else:
        print(f"Cancelled: [{ms['id']}] {work_model.target_label(ms)}")
        print(f"  Reason: {reason}")
def cmd_milestone_purge():
    ms_id = os.environ.get("BEACON_MS_ID", "")
    reason = os.environ.get("BEACON_REASON", "")
    index_str = os.environ.get("BEACON_INDEX", "")
    json_mode = os.environ.get("BEACON_JSON", "") == "1"

    if not ms_id:
        print("Error: ms-id is required.", file=sys.stderr)
        print(
            "  Usage: beacon milestone purge <ms-id> --reason \"...\" [--index <n>]",
            file=sys.stderr,
        )
        sys.exit(1)
    if not reason:
        print(
            "Error: --reason is required for milestone purge "
            "(audit trail per CORE doc data-immutability-principle).",
            file=sys.stderr,
        )
        print(
            "  Example: beacon milestone purge ms-13 "
            "--reason \"duplicate ID — Issue #14 recovery\" --index 2",
            file=sys.stderr,
        )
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
    matches = core.find_milestones(data, ms_id)
    if not matches:
        print(f"Milestone not found: {ms_id}", file=sys.stderr)
        sys.exit(1)
    if len(matches) > 1 and index is None:
        print(
            f"Milestone '{ms_id}' has {len(matches)} duplicate records. "
            "Re-run with --index <n>:",
            file=sys.stderr,
        )
        for i, m in enumerate(matches, 1):
            title = m.get("title", "(no title)")
            status = m.get("status", "?")
            print(f"  --index {i}  status={status}  title={title}",
                  file=sys.stderr)
        sys.exit(1)

    try:
        result = store.purge_milestone(ms_id, reason=reason, index=index)
    except ValueError as e:
        print(f"Error: {e}", file=sys.stderr)
        sys.exit(1)

    purged = result["purged"]
    still_dirty = result["still_dirty"]
    dup_report = result["dup_report"]

    if not store.is_cloud():
        _append_changelog({
            "op": "milestone_purge",
            "ms_id": ms_id,
            "index": index,
            "reason": reason,
            "purged_title": purged.get("title", ""),
        })

    if json_mode:
        out = {
            "id": purged["id"],
            "title": purged.get("title", ""),
            "purged": True,
            "still_dirty": still_dirty,
        }
        print(json.dumps(out, ensure_ascii=False))
    else:
        print(f"Purged: [{purged['id']}] {purged.get('title', '')}")
        print(f"  Reason: {reason}")
        if still_dirty:
            remaining: list[str] = []
            for category, dupes in dup_report.items():
                for did, n in dupes.items():
                    remaining.append(f"{category[:-1]} '{did}' x{n}")
            print("  Note: residual duplicates remain — "
                  + ", ".join(remaining))
            print("  Run `beacon doctor` to inspect and purge the next one.")
def cmd_milestone_depends():
    ms_id = os.environ.get("BEACON_MS_ID", "")
    depends_on_str = os.environ.get("BEACON_DEPENDS_ON", "")
    clear = os.environ.get("BEACON_CLEAR", "") == "1"
    json_mode = os.environ.get("BEACON_JSON", "") == "1"

    if not ms_id:
        print("Error: milestone ID is required", file=sys.stderr)
        sys.exit(1)

    data = load_project()
    if clear:
        ms = core.milestone_depends(data, ms_id, [])
    else:
        if not depends_on_str:
            print("Error: --on is required (or use --clear)", file=sys.stderr)
            sys.exit(1)
        deps = [d.strip() for d in depends_on_str.split(",") if d.strip()]
        ms = core.milestone_depends(data, ms_id, deps)
    save_project(data)

    if json_mode:
        print(json.dumps({"id": ms["id"], "depends_on": ms.get("depends_on", [])}, ensure_ascii=False))
    else:
        deps = ms.get("depends_on", [])
        if deps:
            print(f"{ms_id} depends on: {', '.join(deps)}")
        else:
            print(f"{ms_id}: dependencies cleared")
def cmd_milestone_workspace():
    import subprocess
    from datetime import datetime, timezone

    ms_id = os.environ.get("BEACON_MS_ID", "")
    workspace = os.environ.get("BEACON_WORKSPACE", "")
    clear = os.environ.get("BEACON_CLEAR", "") == "1"
    json_mode = os.environ.get("BEACON_JSON", "") == "1"
    executor = os.environ.get("BEACON_EXECUTOR", "")
    no_git = os.environ.get("BEACON_NO_GIT", "") == "1"

    if not ms_id:
        print("Error: milestone ID is required", file=sys.stderr)
        sys.exit(1)

    data = load_project()

    if not clear and not no_git:
        print(
            "[ms-81 deprecation] `beacon milestone workspace` is being "
            "absorbed by `beacon milestone start` so that status / assignee "
            "/ worktree always activate together. Forwarding to "
            "`milestone start` now; please update callers to use "
            "`beacon milestone start " + ms_id + "` directly.",
            file=sys.stderr,
        )
        cmd_milestone_start()
        return

    if clear:
        ms = core.milestone_workspace(data, ms_id, "")
        save_project(data)
        if json_mode:
            print(json.dumps({"id": ms["id"], "workspace": ms.get("workspace")}, ensure_ascii=False))
        else:
            print(f"{ms_id}: workspace cleared")
        return

    if workspace and no_git:
        ms = core.milestone_workspace(data, ms_id, workspace)
        save_project(data)
        if json_mode:
            print(json.dumps({"id": ms["id"], "workspace": ms.get("workspace")}, ensure_ascii=False))
        else:
            print(f"{ms_id} workspace: {workspace}")
        return

    workspace_branch = f"{ms_id}/work"
    workspace_path = os.path.join(".worktrees", ms_id)

    import worktree as _worktree
    try:
        wt = _worktree.create_workspace(workspace_path, workspace_branch)
    except _worktree.GitNotInstalledError:
        print("Error: git not found in PATH", file=sys.stderr)
        sys.exit(1)
    except _worktree.WorktreeCreateError as exc:
        print(str(exc), file=sys.stderr)
        sys.exit(1)
    if not wt["created"]:
        print(f"Worktree already exists at {workspace_path}", file=sys.stderr)

    assigned_at = datetime.now(timezone.utc).strftime("%Y-%m-%dT%H:%M:%SZ")
    effective_executor = executor or "ai"

    ms = core.milestone_worktree_set(
        data, ms_id,
        workspace_branch=workspace_branch,
        workspace_path=workspace_path,
        executor=effective_executor,
        executor_assigned_at=assigned_at,
    )
    ms = core.milestone_workspace(data, ms_id, workspace_path)
    save_project(data)

    if effective_executor.startswith("human"):
        user_part = effective_executor[len("human:"):] if ":" in effective_executor else ""
        user_label = f" ({user_part})" if user_part else ""
        msg = (
            f"ブランチ {workspace_branch} をチェックアウトして作業開始: "
            f"git checkout {workspace_branch}"
        )
        try:
            subprocess.run(
                ["beacon", "trigger", "fire", f"{ms_id}-workspace", msg],
                capture_output=True, text=True
            )
        except FileNotFoundError:
            pass

    if json_mode:
        print(json.dumps({
            "id": ms_id,
            "workspace_branch": workspace_branch,
            "workspace_path": workspace_path,
            "executor": effective_executor,
            "executor_assigned_at": assigned_at,
        }, ensure_ascii=False))
    else:
        print(f"{ms_id} worktree: {workspace_path}  branch: {workspace_branch}  executor: {effective_executor}")
def cmd_milestone_workspace_cleanup():
    import subprocess

    ms_id = os.environ.get("BEACON_MS_ID", "")
    merge_to = os.environ.get("BEACON_MERGE_TO", "")
    json_mode = os.environ.get("BEACON_JSON", "") == "1"

    if not ms_id:
        print("Error: milestone ID is required", file=sys.stderr)
        sys.exit(1)

    data = load_project()
    ms = next((m for m in occupation.target_records(data, "milestone") if m["id"] == ms_id), None)
    if ms is None:
        print(f"Error: milestone not found: {ms_id}", file=sys.stderr)
        sys.exit(1)

    workspace_path = ms.get("workspace_path") or ms.get("workspace")
    if not workspace_path:
        print(f"Error: {ms_id} has no workspace_path set", file=sys.stderr)
        sys.exit(1)

    abs_workspace_path = os.path.abspath(workspace_path)
    workspace_branch = ms.get("workspace_branch", "")

    errors = []

    if merge_to:
        if workspace_branch:
            merge_result = subprocess.run(
                ["git", "merge", workspace_branch],
                capture_output=True, text=True,
                cwd=os.path.abspath(".")
            )
        else:
            merge_result = subprocess.run(
                ["git", "merge", abs_workspace_path],
                capture_output=True, text=True
            )
        if merge_result.returncode != 0:
            errors.append(f"git merge failed: {merge_result.stderr.strip()}")

    if os.path.exists(abs_workspace_path):
        rm_result = subprocess.run(
            ["git", "worktree", "remove", abs_workspace_path, "--force"],
            capture_output=True, text=True
        )
        if rm_result.returncode != 0:
            errors.append(f"git worktree remove failed: {rm_result.stderr.strip()}")

    core.milestone_worktree_clear(data, ms_id)
    core.milestone_workspace(data, ms_id, "")
    save_project(data)

    if json_mode:
        print(json.dumps({
            "id": ms_id,
            "cleaned_up": True,
            "errors": errors,
        }, ensure_ascii=False))
    else:
        if errors:
            for e in errors:
                print(f"Warning: {e}", file=sys.stderr)
        print(f"{ms_id}: workspace cleaned up (path: {workspace_path})")
def cmd_milestone_graph():
    json_mode = os.environ.get("BEACON_JSON", "") == "1"

    data = load_project()
    graph = core.milestone_graph(data)

    if json_mode:
        print(json.dumps(graph, ensure_ascii=False))
    else:
        for wave_info in graph["waves"]:
            wave_num = wave_info["wave"]
            cycle_marker = " [CYCLE]" if wave_info.get("cycle") else ""
            ms_ids = wave_info["milestones"]
            lines = []
            for ms_id in ms_ids:
                node = next((n for n in graph["nodes"] if n["id"] == ms_id), None)
                if node:
                    deps = node.get("depends_on", [])
                    dep_str = f" <- {', '.join(deps)}" if deps else ""
                    status_icon = {"done": "●", "in_progress": "◐", "todo": "○",
                                   "waiting": "◌", "observing": "◔"}.get(node["status"], "?")
                    lines.append(f"  {status_icon} {ms_id} {work_model.target_label(node)} ({node['progress']}%){dep_str}")
            print(f"Wave {wave_num}{cycle_marker}:")
            for line in lines:
                print(line)
def _fire_spec_needed_trigger(ms_id: str, ms_title: str) -> None:
    if not ms_id:
        return
    if _spec_exists_for_ms(ms_id):
        return
    triggers_dir = _get_triggers_dir()
    os.makedirs(triggers_dir, exist_ok=True)
    trigger_path = os.path.join(triggers_dir, f"spec-needed-{ms_id}.json")
    if os.path.exists(trigger_path):
        return
    import datetime
    trigger_data = {
        "name": f"spec-needed-{ms_id}",
        "kind": "spec-needed",
        "ms_id": ms_id,
        "ms_title": ms_title,
        "message": f"{ms_id} \"{ms_title}\" に SPEC (要求書/判断軌跡) がありません。"
                   f"`/beacon-spec {ms_id}` で作成すると、サブエージェントや retrospection が機能しやすくなります。",
        "created_at": datetime.datetime.now().isoformat(),
    }
    with open(trigger_path, "w", encoding="utf-8") as f:
        json.dump(trigger_data, f, ensure_ascii=False)
        f.write("\n")
