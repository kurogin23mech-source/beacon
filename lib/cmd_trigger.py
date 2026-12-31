#!/usr/bin/env python3
import json
import os
import shutil
import subprocess
import sys

from store import get_store
import core

from commands_shared import (
    get_project_file,
    load_project,
    _get_triggers_dir,
    _get_retro_day,
    _last_reviewed_week,
    _most_recent_retro_day_on_or_before,
    _application_map_applies,
    _get_docs_dir,
    _read_local_doc,
    _spec_exists_for_ms,
    _fire_review_due_for_pr,
    _clear_review_due_for_pr,
    parse_review_due_filename,
    reviewed_marker_paths,
    _fire_pr_open_review_triggers,
    _pr_open_review_nudge_pending_types,
    _pr_open_reviewed_marker_path,
    reviewed_marker_sha,
    pr_review_obligations,
    review_blocking_types,
    _get_cloud_config_path,
    _resolve_active_api_url,
    _extract_token,
)


def _iso_week_string(date) -> str:
    year, week, _ = date.isocalendar()
    return f"{year}-W{week:02d}"


def _auto_fire_retro_trigger():
    import datetime
    today = datetime.date.today()
    retro_day = _get_retro_day()

    anchor = _most_recent_retro_day_on_or_before(today, retro_day)
    if anchor > today:
        return
    current_slot = _iso_week_string(anchor)

    last_reviewed = _last_reviewed_week()
    if last_reviewed and last_reviewed >= current_slot:
        return

    slots_overdue: list[str] = [current_slot]
    if last_reviewed:
        cursor = anchor
        while True:
            cursor = cursor - datetime.timedelta(days=7)
            slot = _iso_week_string(cursor)
            if slot <= last_reviewed:
                break
            slots_overdue.insert(0, slot)
            if len(slots_overdue) >= 12:
                break

    project_dir = os.path.dirname(get_project_file())
    triggers_dir = os.path.join(project_dir, "triggers")
    os.makedirs(triggers_dir, exist_ok=True)
    trigger_path = os.path.join(triggers_dir, "retro.json")

    if len(slots_overdue) == 1:
        message = (
            f"今週の振り返りがまだです（{current_slot}）。"
            "/beacon-retro で開始しますか？"
        )
    else:
        weeks_str = ", ".join(slots_overdue)
        message = (
            f"振り返り未完の週が {len(slots_overdue)} 件あります（{weeks_str}）。"
            "/beacon-retro で順に消化できます。"
        )

    created_at = today.isoformat()
    if os.path.exists(trigger_path):
        try:
            with open(trigger_path, "r", encoding="utf-8") as f:
                existing = json.load(f)
            if isinstance(existing.get("created_at"), str):
                created_at = existing["created_at"]
        except (json.JSONDecodeError, IOError, UnicodeDecodeError):
            pass

    trigger_data = {
        "name": "retro",
        "kind": "retro-due",
        "current_slot": current_slot,
        "overdue_slots": slots_overdue,
        "message": message,
        "created_at": created_at,
        "refreshed_at": today.isoformat(),
    }
    with open(trigger_path, "w", encoding="utf-8") as f:
        json.dump(trigger_data, f, ensure_ascii=False)
        f.write("\n")


_RELEASE_DUE_FEAT_THRESHOLD = 3
_RELEASE_DUE_FIX_THRESHOLD = 5


def _release_due_trigger_path() -> str:
    return os.path.join(_get_triggers_dir(), "release-due.json")


def _clear_release_due_trigger_if_exists() -> None:
    path = _release_due_trigger_path()
    if os.path.exists(path):
        try:
            os.remove(path)
        except OSError:
            pass


def _auto_fire_release_due_trigger() -> None:
    try:
        import version_rules
    except Exception:
        return

    project_dir = os.path.dirname(get_project_file())
    repo_root = os.path.dirname(project_dir) or "."

    try:
        current_tag = version_rules.get_current_tag(prefix="v", repo_path=repo_root)
    except Exception:
        return
    if not current_tag:
        return

    rev_range = f"{current_tag}..HEAD"
    try:
        result = subprocess.run(
            ["git", "log", rev_range, "--pretty=format:%H%x00%s%x00%b%x1e"],
            capture_output=True, text=True, cwd=repo_root, check=False,
        )
    except (FileNotFoundError, OSError):
        return
    if result.returncode != 0:
        return
    log_output = result.stdout

    commits = []
    for entry in log_output.split("\x1e"):
        entry = entry.strip()
        if not entry:
            continue
        parts = entry.split("\x00")
        if len(parts) >= 2:
            subject = parts[1]
            body = parts[2] if len(parts) > 2 else ""
            full_message = subject + ("\n\n" + body if body else "")
            commits.append({"hash": parts[0][:7], "message": full_message})

    if not commits:
        _clear_release_due_trigger_if_exists()
        return

    try:
        info = version_rules.propose_next_version(
            commits, axis="push", repo_path=repo_root
        )
    except Exception:
        return
    counts = info.get("counts", {})
    feat = int(counts.get("feat", 0) or 0)
    fix = int(counts.get("fix", 0) or 0)

    above_threshold = (
        feat >= _RELEASE_DUE_FEAT_THRESHOLD
        or fix >= _RELEASE_DUE_FIX_THRESHOLD
    )
    if not above_threshold:
        _clear_release_due_trigger_if_exists()
        return

    triggers_dir = _get_triggers_dir()
    os.makedirs(triggers_dir, exist_ok=True)
    trigger_path = _release_due_trigger_path()

    existing = None
    if os.path.exists(trigger_path):
        try:
            with open(trigger_path, "r", encoding="utf-8") as f:
                existing = json.load(f)
        except (json.JSONDecodeError, IOError, UnicodeDecodeError):
            existing = None

    import datetime
    now_iso = datetime.datetime.now().isoformat()
    if existing and existing.get("since_tag") == current_tag:
        created_at = existing.get("created_at", now_iso)
    else:
        created_at = now_iso

    next_version = info.get("next") or ""
    summary_parts = []
    if feat:
        summary_parts.append(f"feat {feat} 件")
    if fix:
        summary_parts.append(f"fix {fix} 件")
    summary = " / ".join(summary_parts) if summary_parts else f"{len(commits)} 件"

    hint_path = "`gh workflow run release.yml -f dry_run=true` または `/beacon-push`"
    message = (
        f"前回 release {current_tag} 以降 {summary} が積み上がっています "
        f"(合計 {len(commits)} commits)。次バージョン候補: {next_version}。"
        f"{hint_path} で release.yml 経路の起動を検討してください "
        f"(CORE doc rMlHx9n0LYFJ2kWIQELi: 5 配信チャネル整合の原則)。"
    )

    trigger_data = {
        "name": "release-due",
        "kind": "release-due",
        "since_tag": current_tag,
        "next_version_hint": next_version,
        "feat_count": feat,
        "fix_count": fix,
        "commit_count": len(commits),
        "message": message,
        "created_at": created_at,
        "refreshed_at": now_iso,
    }
    with open(trigger_path, "w", encoding="utf-8") as f:
        json.dump(trigger_data, f, ensure_ascii=False)
        f.write("\n")


_MAP_DRIFT_RELEASE_THRESHOLD = 1


def _map_drift_trigger_path() -> str:
    return os.path.join(_get_triggers_dir(), "map-drift.json")


def _clear_map_drift_trigger_if_exists() -> None:
    path = _map_drift_trigger_path()
    if os.path.exists(path):
        try:
            os.remove(path)
        except OSError:
            pass


def _count_releases_since(data: dict, since_iso: str) -> int:
    n = 0
    for rel in data.get("releases", []):
        rel_date = str(rel.get("date") or "")
        if rel_date and rel_date > since_iso:
            n += 1
    return n


def _auto_fire_map_drift_trigger() -> None:
    if not _application_map_applies():
        _clear_map_drift_trigger_if_exists()
        return
    try:
        store = get_store()
        doc = store.get_document("application-map")
    except Exception:
        return
    if not doc:
        _clear_map_drift_trigger_if_exists()
        return
    updated_at = str(doc.get("updated_at") or "")
    if not updated_at:
        return

    try:
        data = store.load_project()
    except Exception:
        return
    n = _count_releases_since(data, updated_at)

    if n < _MAP_DRIFT_RELEASE_THRESHOLD:
        _clear_map_drift_trigger_if_exists()
        return

    triggers_dir = _get_triggers_dir()
    os.makedirs(triggers_dir, exist_ok=True)
    trigger_path = _map_drift_trigger_path()

    existing = None
    if os.path.exists(trigger_path):
        try:
            with open(trigger_path, "r", encoding="utf-8") as f:
                existing = json.load(f)
        except (json.JSONDecodeError, IOError, UnicodeDecodeError):
            existing = None

    import datetime
    now_iso = datetime.datetime.now().isoformat()
    if existing and existing.get("map_updated_at") == updated_at:
        created_at = existing.get("created_at", now_iso)
    else:
        created_at = now_iso

    message = (
        f"全貌マップ (application-map) の最終更新以降に {n} 件のリリースが出荷されています。"
        f"出荷時に surface (= 機能の入口) が増減して地図が古い可能性があります。"
        f"本来は出荷フロー (/beacon-deploy・/beacon-push) で reconcile を促しますが、"
        f"取りこぼした場合の安全網です。`/beacon-map` で reconcile (= 足す＆消す) してください。"
    )
    trigger_data = {
        "name": "map-drift",
        "kind": "map-drift",
        "map_updated_at": updated_at,
        "release_count": n,
        "message": message,
        "created_at": created_at,
        "refreshed_at": now_iso,
    }
    with open(trigger_path, "w", encoding="utf-8") as f:
        json.dump(trigger_data, f, ensure_ascii=False)
        f.write("\n")


_UNTRIAGED_ACTIVE_STATUSES = {"todo", "in_progress"}


def _untriaged_backlog_trigger_path() -> str:
    return os.path.join(_get_triggers_dir(), "untriaged-backlog.json")


def _clear_untriaged_backlog_trigger_if_exists() -> None:
    path = _untriaged_backlog_trigger_path()
    if os.path.exists(path):
        try:
            os.remove(path)
        except OSError:
            pass


def _count_untriaged_active(data: dict) -> tuple[int, int]:
    _UNTRIAGED = core.UNTRIAGED_PRIORITY
    ms_count = 0
    task_count = 0
    for ms in data.get("milestones", []):
        if ms.get("status") in _UNTRIAGED_ACTIVE_STATUSES:
            if ms.get("priority") == _UNTRIAGED:
                ms_count += 1
        for entry in ms.get("entries", []):
            if entry.get("type") != "task":
                continue
            if entry.get("status") not in _UNTRIAGED_ACTIVE_STATUSES:
                continue
            if (entry.get("meta") or {}).get("priority") == _UNTRIAGED:
                task_count += 1
    return ms_count, task_count


def _auto_fire_untriaged_backlog_trigger() -> None:
    try:
        data = get_store().load_project()
    except Exception:
        return
    ms_count, task_count = _count_untriaged_active(data)
    total = ms_count + task_count
    if total <= 0:
        _clear_untriaged_backlog_trigger_if_exists()
        return

    triggers_dir = _get_triggers_dir()
    os.makedirs(triggers_dir, exist_ok=True)
    trigger_path = _untriaged_backlog_trigger_path()

    existing = None
    if os.path.exists(trigger_path):
        try:
            with open(trigger_path, "r", encoding="utf-8") as f:
                existing = json.load(f)
        except (json.JSONDecodeError, IOError, UnicodeDecodeError):
            existing = None

    import datetime
    now_iso = datetime.datetime.now().isoformat()
    created_at = (existing or {}).get("created_at", now_iso)

    parts = []
    if ms_count:
        parts.append(f"マイルストーン {ms_count} 件")
    if task_count:
        parts.append(f"タスク {task_count} 件")
    breakdown = " / ".join(parts)
    message = (
        f"優先度が未 triage (= 機械が起票し人がまだ優先度を判断していない) の "
        f"active な項目が {total} 件あります ({breakdown})。"
        f"`beacon status` で確認し、`beacon milestone update <id> --priority <P>` / "
        f"`beacon task update <id> --priority <P>` で 5 段階 "
        f"(highest / high / medium / low / lowest) のいずれかを付けてください。"
    )
    trigger_data = {
        "name": "untriaged-backlog",
        "kind": "untriaged-backlog",
        "ms_count": ms_count,
        "task_count": task_count,
        "total": total,
        "message": message,
        "created_at": created_at,
        "refreshed_at": now_iso,
    }
    with open(trigger_path, "w", encoding="utf-8") as f:
        json.dump(trigger_data, f, ensure_ascii=False)
        f.write("\n")


def _count_commits_between_tags(repo_root: str, prev_tag: str, tag: str) -> int:
    try:
        if prev_tag:
            rev_range = f"{prev_tag}..{tag}"
        else:
            rev_range = tag
        result = subprocess.run(
            ["git", "log", rev_range, "--oneline"],
            capture_output=True, text=True, cwd=repo_root, check=False,
        )
        if result.returncode != 0:
            return 0
        return len([line for line in result.stdout.splitlines() if line.strip()])
    except (FileNotFoundError, OSError):
        return 0


def _previous_v_tag(repo_root: str, tag: str) -> str:
    try:
        result = subprocess.run(
            ["git", "tag", "--list", "v*", "--sort=v:refname"],
            capture_output=True, text=True, cwd=repo_root, check=False,
        )
        if result.returncode != 0:
            return ""
        prev = ""
        for line in result.stdout.splitlines():
            t = line.strip()
            if not t:
                continue
            if t == tag:
                return prev
            prev = t
        return prev
    except (FileNotFoundError, OSError):
        return ""


def _auto_fire_release_marker_trigger() -> None:
    try:
        import version_rules
    except Exception:
        return

    project_dir = os.path.dirname(get_project_file())
    repo_root = os.path.dirname(project_dir) or "."

    try:
        latest_tag = version_rules.get_current_tag(prefix="v", repo_path=repo_root)
    except Exception:
        return
    if not latest_tag:
        return

    version_str = latest_tag[1:] if latest_tag.startswith("v") else latest_tag
    trigger_name = f"release-{version_str}"

    triggers_dir = _get_triggers_dir()
    trigger_path = os.path.join(triggers_dir, f"{trigger_name}.json")
    if os.path.exists(trigger_path):
        return

    prev_tag = _previous_v_tag(repo_root, latest_tag)
    commit_count = _count_commits_between_tags(repo_root, prev_tag, latest_tag)

    os.makedirs(triggers_dir, exist_ok=True)
    import datetime
    message = (
        f"beacon {latest_tag} released ({commit_count} commits). "
        f"Use /discord-post to share."
    )
    trigger_data = {
        "name": trigger_name,
        "kind": "release-marker",
        "tag": latest_tag,
        "previous_tag": prev_tag,
        "commit_count": commit_count,
        "message": message,
        "created_at": datetime.datetime.now().isoformat(),
        "source": "auto-from-tag",
    }
    with open(trigger_path, "w", encoding="utf-8") as f:
        json.dump(trigger_data, f, ensure_ascii=False)
        f.write("\n")


def _retire_satisfied_pr_review_nudges(open_prs: list) -> None:
    if not open_prs:
        return
    try:
        triggers_dir = _get_triggers_dir()
        existing = os.listdir(triggers_dir)
    except OSError:
        return
    for pr in open_prs:
        num = str(pr.get("number") or "").strip()
        head = str(pr.get("headRefOid") or "").strip()
        if not num:
            continue
        if not head:
            print(f"ℹ {core.extract_pr_repo_from_url(pr.get('url') or '') or 'PR'}"
                  f"#{num} の促しは据え置きました — いまの差分 (head) を確かめられず、"
                  f"関門を止めているかを判定できませんでした。",
                  file=sys.stderr)
            continue
        repo = core.extract_pr_repo_from_url(pr.get("url") or "")
        try:
            ob = pr_review_obligations(num, repo, head_sha=head)
        except Exception:
            continue
        if not ob.get("resolved"):
            continue
        blocking = set(review_blocking_types(ob))
        for fn in existing:
            parsed = parse_review_due_filename(fn)
            if parsed is None:
                continue
            rtype, fn_pr, fn_repo = parsed
            if fn_pr != num:
                continue
            if fn_repo and repo and fn_repo != repo:
                continue
            if rtype in blocking:
                continue
            try:
                os.remove(os.path.join(triggers_dir, fn))
            except OSError:
                continue
            print(f"ℹ {repo or 'PR'}#{num} の {rtype} の促しを下げました "
                  f"({head[:12]} に対して関門を止めていません — 別の作業フォルダで"
                  f"実施された / 理由付きで免除された)。", file=sys.stderr)


def nudge_types_to_fire_for_pr(pr_number: str, pr_repo: str, head_sha: str,
                               present_types: set):
    num = str(pr_number or "").strip()
    if not num:
        return None
    try:
        ob = pr_review_obligations(num, pr_repo, head_sha=head_sha)
        owed = set(ob.get("owed") or [])
    except Exception:
        return None
    missing = owed - set(present_types or ())
    if not missing:
        return []
    import review_spine
    descs = review_spine.judge_run_review_types()
    return [(tid, (descs.get(tid) or {}).get("label", tid))
            for tid in sorted(missing)]


def _auto_fire_pr_open_review_triggers_for_open_prs() -> None:
    if os.environ.get("PYTEST_CURRENT_TEST") or os.environ.get("BEACON_TEST_MODE"):
        return
    if not shutil.which("gh"):
        return
    try:
        import gh_port
        open_prs = gh_port.pr_list_open()
    except Exception:
        return None
    for pr in open_prs:
        num = str(pr.get("number") or "").strip()
        if not num:
            continue
        try:
            existing = os.listdir(_get_triggers_dir())
        except OSError:
            existing = []
        _repo = core.extract_pr_repo_from_url(pr.get("url") or "")
        _head = str(pr.get("headRefOid") or "").strip()
        _present = set()
        for fn in existing:
            _p = parse_review_due_filename(fn)
            if _p is not None and _p[1] == num and _p[2] == _repo:
                _present.add(_p[0])
        _to_fire = nudge_types_to_fire_for_pr(num, _repo, _head, _present)
        if _to_fire is not None:
            for _tid, _label in _to_fire:
                _fire_review_due_for_pr(
                    _tid, _label, num, pr.get("title") or "",
                    pr.get("url") or "", pr_repo=_repo)
            continue

        if _present:
            continue
        if _reviewed_marker_covers_head(num, _repo, _head):
            continue
        _fire_pr_open_review_triggers(num, pr.get("title") or "",
                                      pr.get("url") or "", pr_repo=_repo)
    return open_prs


def _reviewed_marker_covers_head(pr_number: str, pr_repo: str,
                                 head_sha: str) -> bool:
    marker = reviewed_marker_sha(pr_number, pr_repo)
    if marker is None or not marker:
        return False
    head_sha = str(head_sha or "").strip()
    if not head_sha:
        return False
    return marker == head_sha


def _cleanup_spec_needed_triggers() -> None:
    triggers_dir = _get_triggers_dir()
    if not os.path.isdir(triggers_dir):
        return
    try:
        data = load_project()
    except Exception:
        return
    valid_ms_ids = {ms.get("id") for ms in data.get("milestones", [])
                    if ms.get("status") not in ("cancelled",)}
    for fname in os.listdir(triggers_dir):
        if not fname.startswith("spec-needed-"):
            continue
        if not fname.endswith(".json"):
            continue
        ms_id = fname[len("spec-needed-"):-len(".json")]
        if ms_id not in valid_ms_ids or _spec_exists_for_ms(ms_id):
            try:
                os.remove(os.path.join(triggers_dir, fname))
            except OSError:
                pass


def _cleanup_review_due_triggers() -> None:
    import datetime
    today = datetime.date.today()
    triggers_dir = _get_triggers_dir()
    if not os.path.isdir(triggers_dir):
        return
    try:
        data = load_project()
    except Exception:
        return
    import occupation
    status_by_id = {}
    pending_targets = set()
    for c in occupation.iter_target_records(data):
        status_by_id[c.get("id")] = c.get("status")
        for e in c.get("entries", []):
            if (e.get("type") == "target-transition-approval"
                    and e.get("meta", {}).get("approval_status") == "pending"):
                pending_targets.add(e.get("meta", {}).get("target_id"))
    for fname in os.listdir(triggers_dir):
        if not fname.startswith("review-due-") or not fname.endswith(".json"):
            continue
        fpath = os.path.join(triggers_dir, fname)
        try:
            with open(fpath, "r", encoding="utf-8") as f:
                trig = json.load(f)
        except (json.JSONDecodeError, IOError, UnicodeDecodeError):
            continue
        tid = trig.get("target_id")
        remove = False
        if tid not in status_by_id:
            remove = True
        elif trig.get("gated"):
            if tid not in pending_targets:
                remove = True
        else:
            try:
                aged = datetime.date.fromisoformat(
                    trig.get("created_at", "")[:10]) < today
            except ValueError:
                aged = False
            if status_by_id.get(tid) not in ("done", "closed") or aged:
                remove = True
        if remove:
            try:
                os.remove(fpath)
            except OSError:
                pass


def _cleanup_stale_triggers():
    import datetime
    today = datetime.date.today()
    triggers_dir = _get_triggers_dir()
    if not os.path.isdir(triggers_dir):
        return
    _cleanup_spec_needed_triggers()
    _cleanup_review_due_triggers()
    for fname in os.listdir(triggers_dir):
        if not fname.startswith("operation_check_") or not fname.endswith(".json"):
            continue
        fpath = os.path.join(triggers_dir, fname)
        try:
            with open(fpath, "r", encoding="utf-8") as f:
                trigger = json.load(f)
            created = datetime.date.fromisoformat(trigger["created_at"][:10])
            if today > created:
                os.remove(fpath)
        except (json.JSONDecodeError, KeyError, ValueError, IOError):
            pass

    _cleanup_old_release_marker_triggers()


def _cleanup_old_release_marker_triggers():
    try:
        import version_rules
    except Exception:
        return
    triggers_dir = _get_triggers_dir()
    if not os.path.isdir(triggers_dir):
        return

    project_dir = os.path.dirname(get_project_file())
    repo_root = os.path.dirname(project_dir) or "."
    try:
        latest_tag = version_rules.get_current_tag(prefix="v", repo_path=repo_root)
    except Exception:
        return
    if not latest_tag:
        return
    version_str = latest_tag[1:] if latest_tag.startswith("v") else latest_tag
    keep_name = f"release-{version_str}"

    for fname in os.listdir(triggers_dir):
        if not fname.startswith("release-") or not fname.endswith(".json"):
            continue
        if fname == "release-due.json":
            continue
        if fname == f"{keep_name}.json":
            continue
        fpath = os.path.join(triggers_dir, fname)
        try:
            with open(fpath, "r", encoding="utf-8") as f:
                trigger = json.load(f)
            if trigger.get("kind") != "release-marker":
                continue
            os.remove(fpath)
        except (json.JSONDecodeError, IOError, OSError, ValueError):
            pass


def _auto_fire_operation_triggers():
    import datetime
    today = datetime.date.today()
    day_abbr = ["mon", "tue", "wed", "thu", "fri", "sat", "sun"][today.weekday()]
    today_str = today.isoformat()
    try:
        data = load_project()
    except Exception:
        return
    triggers_dir = _get_triggers_dir()
    for op in data.get("operations", []):
        if op.get("status") != "open":
            continue
        if core.operation_execution_phase(op) == core.EXECUTION_PHASE_PAUSED:
            continue
        op_id = op["id"]
        days = op.get("schedule", {}).get("days", [])
        if day_abbr not in days:
            continue
        has_today_run = any(
            e.get("type") == "run_record" and e.get("date", "").startswith(today_str)
            for e in op.get("entries", [])
        )
        if has_today_run:
            continue
        trigger_name = f"operation_check_{op_id}"
        trigger_path = os.path.join(triggers_dir, f"{trigger_name}.json")
        if os.path.exists(trigger_path):
            continue
        log_source = op.get("log_source", op_id)
        spec_ref = ""
        spec_doc_id = ""
        try:
            docs_dir = _get_docs_dir()
            if os.path.isdir(docs_dir):
                for fname in sorted(os.listdir(docs_dir)):
                    if not fname.endswith(".md"):
                        continue
                    doc = _read_local_doc(os.path.join(docs_dir, fname))
                    if doc.get("operation") == op_id and doc.get("scope") == "spec":
                        spec_doc_id = doc["doc_id"]
                        spec_ref = f" (doc: {spec_doc_id} 参照)"
                        break
        except Exception:
            pass
        os.makedirs(triggers_dir, exist_ok=True)
        trigger_data = {
            "name": trigger_name,
            "message": f"{op_id} ({log_source}) のバッチ確認が必要です{spec_ref}。/beacon-operation-review で記録してください。",
            "created_at": today_str,
        }
        with open(trigger_path, "w", encoding="utf-8") as f:
            json.dump(trigger_data, f, ensure_ascii=False)
            f.write("\n")
        if not _claim_operation_fire_for_bus_push(op_id):
            continue
        _push_operation_trigger_to_bus(op_id, log_source, trigger_data, spec_doc_id)


def _push_trigger_to_bus(trigger_data: dict) -> None:
    try:
        config_path = _get_cloud_config_path()
        if not os.path.exists(config_path):
            return
        with open(config_path, "r", encoding="utf-8") as f:
            config = json.load(f)
        project_id = config.get("project_id")
        if not project_id:
            return
        from auth import load_credentials
        creds = load_credentials()
        if creds is None:
            return
        from api_client import ApiClient
        api_url = _resolve_active_api_url()
        client = ApiClient(api_url, _extract_token(creds))
        client.post_bus_event(
            project_id, "trigger",
            sender_session_id="",
            payload={
                "trigger_name": trigger_data.get("name", ""),
                "message": trigger_data.get("message", ""),
                "created_at": trigger_data.get("created_at", ""),
            },
            delivery="propose-to-ai",
        )
    except Exception as exc:
        sys.stderr.write(
            f"[beacon] trigger bus mirror failed silently: "
            f"{type(exc).__name__}: {exc}\n"
        )


def _resolve_operation_trigger_recipient(op_id: str) -> str:
    if os.environ.get("BEACON_OPERATION_TRIGGER_BROADCAST", "") == "1":
        return ""
    try:
        data = load_project()
    except Exception:
        return ""
    for op in data.get("operations", []):
        if op.get("id") != op_id:
            continue
        meta = op.get("meta", {}) or {}
        claimer = (meta.get("claimer_session_id") or "").strip()
        if claimer:
            return claimer
        owner = (meta.get("open_by") or "").strip()
        if owner:
            return owner
        break
    return ""


def _claim_operation_fire_for_bus_push(op_id: str) -> bool:
    try:
        config_path = _get_cloud_config_path()
        if not os.path.exists(config_path):
            return True
        with open(config_path, "r", encoding="utf-8") as f:
            config = json.load(f)
        project_id = config.get("project_id")
        if not project_id:
            return True
        from auth import load_credentials
        creds = load_credentials()
        if creds is None:
            return True
        from api_client import ApiClient
        api_url = _resolve_active_api_url()
        client = ApiClient(api_url, _extract_token(creds))
        session_id = ""
        try:
            import session as _session
            session_id = _session.get_session_id() or ""
        except Exception:
            pass
        result = client.claim_operation_fire(project_id, op_id, session_id)
        return bool(result.get("claimed", True))
    except Exception as exc:
        msg = str(exc)
        rate_limited = "429" in msg or "circuit open" in msg.lower()
        if rate_limited:
            sys.stderr.write(
                f"[beacon] operation fire claim skipped (rate-limited; "
                f"will retry next tick): {type(exc).__name__}: {exc}\n"
            )
            return False
        sys.stderr.write(
            f"[beacon] operation fire claim failed (fail-open, "
            f"may duplicate-fire): {type(exc).__name__}: {exc}\n"
        )
        return True


def _push_operation_trigger_to_bus(op_id: str, log_source: str,
                                   trigger_data: dict,
                                   spec_doc_id: str = "") -> None:
    try:
        config_path = _get_cloud_config_path()
        if not os.path.exists(config_path):
            return
        with open(config_path, "r", encoding="utf-8") as f:
            config = json.load(f)
        project_id = config.get("project_id")
        if not project_id:
            return
        from auth import load_credentials
        creds = load_credentials()
        if creds is None:
            return
        from api_client import ApiClient
        api_url = _resolve_active_api_url()
        client = ApiClient(api_url, _extract_token(creds))

        envelope_obj = None
        try:
            envelope_obj = client.issue_bus_envelope(
                project_id,
                tier="T2",
                actions_authorized=["operation.trigger.fire"],
                scope=f"op:{op_id}",
                data_class="free",
            )
        except Exception as env_exc:
            sys.stderr.write(
                f"[beacon] operation-trigger envelope mint failed "
                f"({type(env_exc).__name__}: {env_exc}); posting without "
                "envelope — delivery will be degraded to notify-user-only.\n"
            )

        recipient_session_id = _resolve_operation_trigger_recipient(op_id)
        payload = {
            "op_id": op_id,
            "log_source": log_source,
            "spec_doc_id": spec_doc_id,
            "trigger_name": trigger_data.get("name", ""),
            "message": trigger_data.get("message", ""),
            "created_at": trigger_data.get("created_at", ""),
        }
        if recipient_session_id:
            payload["recipient_session_id"] = recipient_session_id
        client.post_bus_event(
            project_id, "operation-trigger",
            sender_session_id="",
            payload=payload,
            delivery="auto-execute",
            envelope=envelope_obj,
        )
    except Exception as exc:
        sys.stderr.write(
            f"[beacon] operation-trigger bus mirror failed silently: "
            f"{type(exc).__name__}: {exc}\n"
        )


_TRIGGER_TICK_TTL_SECONDS = 300


def _trigger_tick_stamp_path() -> str:
    return os.path.join(_get_triggers_dir(), ".last_tick_at")


def _trigger_tick_lock_path() -> str:
    return os.path.join(_get_triggers_dir(), ".tick.lock")


def _trigger_tick_ttl_seconds() -> int:
    raw = os.environ.get("BEACON_TRIGGER_TICK_TTL", "")
    if raw.strip():
        try:
            return max(0, int(raw))
        except ValueError:
            pass
    return _TRIGGER_TICK_TTL_SECONDS


def _maybe_auto_tick(*, verbose: bool = False) -> bool:
    try:
        triggers_dir = _get_triggers_dir()
        os.makedirs(triggers_dir, exist_ok=True)
    except OSError:
        return False

    ttl = _trigger_tick_ttl_seconds()
    if ttl <= 0:
        return False

    stamp = _trigger_tick_stamp_path()
    now = __import__("time").time()
    try:
        if os.path.exists(stamp) and (now - os.path.getmtime(stamp)) < ttl:
            return False
    except OSError:
        pass

    lock = _trigger_tick_lock_path()
    try:
        fd = os.open(lock, os.O_CREAT | os.O_EXCL | os.O_WRONLY, 0o644)
    except OSError:
        return False

    try:
        _auto_fire_retro_trigger()
        _auto_fire_operation_triggers()
        _auto_fire_release_due_trigger()
        _auto_fire_release_marker_trigger()
        _auto_fire_map_drift_trigger()
        _auto_fire_untriaged_backlog_trigger()
        _cleanup_stale_triggers()
        try:
            with open(stamp, "w", encoding="utf-8") as f:
                f.write(str(now))
        except OSError:
            pass
        if verbose:
            sys.stderr.write("[beacon] trigger tick ran (auto)\n")
        return True
    finally:
        try:
            os.close(fd)
        except OSError:
            pass
        try:
            os.remove(lock)
        except OSError:
            pass


def cmd_trigger_fire():
    trigger_name = os.environ.get("BEACON_TRIGGER_NAME", "")
    trigger_message = os.environ.get("BEACON_TRIGGER_MESSAGE", "")
    if not trigger_name:
        print("Error: trigger name required")
        sys.exit(1)
    triggers_dir = _get_triggers_dir()
    os.makedirs(triggers_dir, exist_ok=True)
    trigger_path = os.path.join(triggers_dir, f"{trigger_name}.json")
    if os.path.exists(trigger_path):
        return
    import datetime
    trigger_data = {
        "name": trigger_name,
        "message": trigger_message,
        "created_at": datetime.datetime.now().isoformat(),
    }
    with open(trigger_path, "w", encoding="utf-8") as f:
        json.dump(trigger_data, f, ensure_ascii=False)
        f.write("\n")
    _push_trigger_to_bus(trigger_data)


def cmd_trigger_check():
    _maybe_auto_tick()

    triggers_dir = _get_triggers_dir()
    if not os.path.isdir(triggers_dir):
        print("[]")
        return
    triggers = []
    for fname in sorted(os.listdir(triggers_dir)):
        if not fname.endswith(".json"):
            continue
        if fname.startswith("."):
            continue
        fpath = os.path.join(triggers_dir, fname)
        try:
            with open(fpath, "r", encoding="utf-8") as f:
                triggers.append(json.load(f))
        except (json.JSONDecodeError, IOError, UnicodeDecodeError) as exc:
            sys.stderr.write(
                f"[beacon] skipping malformed trigger file "
                f"{os.path.basename(fpath)}: {type(exc).__name__}\n"
            )
    print(json.dumps(triggers, ensure_ascii=False))


def cmd_trigger_tick():
    _auto_fire_retro_trigger()
    _auto_fire_operation_triggers()
    _auto_fire_release_due_trigger()
    _auto_fire_release_marker_trigger()
    _auto_fire_map_drift_trigger()
    _auto_fire_untriaged_backlog_trigger()
    _open_prs = _auto_fire_pr_open_review_triggers_for_open_prs()
    _retire_satisfied_pr_review_nudges(_open_prs or [])
    _cleanup_stale_triggers()
    try:
        stamp = _trigger_tick_stamp_path()
        os.makedirs(os.path.dirname(stamp), exist_ok=True)
        with open(stamp, "w", encoding="utf-8") as f:
            f.write(str(__import__("time").time()))
    except OSError:
        pass


def cmd_trigger_clear():
    trigger_name = os.environ.get("BEACON_TRIGGER_NAME", "")
    if not trigger_name:
        print("Error: trigger name required")
        sys.exit(1)
    triggers_dir = _get_triggers_dir()
    trigger_path = os.path.join(triggers_dir, f"{trigger_name}.json")
    if os.path.exists(trigger_path):
        os.remove(trigger_path)
        print(f"Cleared trigger: {trigger_name}")
    else:
        print(f"No trigger: {trigger_name}")
