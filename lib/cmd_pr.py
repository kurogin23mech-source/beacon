#!/usr/bin/env python3
import os
import sys
import json
import re
import subprocess

import core
import gh_port
import git_read_port
import work_model

from commands_shared import (
    _session_kind_is_human,
    HUMAN_WAIVER_SIGNALS,
    _review_skip_gate_record,
    review_gate_mark_refusal,
    read_pr_review_skips,
    _fire_review_due_for_pr,
    REVIEW_GATE_CONTEXT,
    REVIEW_SKIP_AND_MERGE,
    post_review_gate_mark,
    review_gate_ci_description,
    resolve_pr_head,
    _check_ms_status_for_write,
    _clear_pr_open_review_triggers,
    _fire_pr_open_review_triggers,
    pr_review_obligations,
    format_pr_review_obligation_disclosure,
    format_review_head_unresolved_error,
    format_review_gate_block_error,
    review_blocking_types,
    _resolve_session_id,
    load_project,
    save_project,
)


def _pr_number_from_url(url: str) -> str:
    n = core._extract_pr_number_from_url(url)
    return str(n) if n is not None else ""

def _review_gate_check(pr_number: str, *, action: str, pr_repo: str = "") -> str:
    ob = pr_review_obligations(pr_number, pr_repo)

    if ob.get("passed"):
        disclosure = format_pr_review_obligation_disclosure(ob)
        if disclosure and ob.get("resolved"):
            print(f"ℹ PR #{pr_number} の独立レビューは現在の head "
                  f"({(ob.get('head_sha') or '')[:12]}) に対して充足しています:",
                  file=sys.stderr)
            for line in disclosure:
                print(line, file=sys.stderr)
        return str(ob.get("head_sha") or "")

    disclosure = format_pr_review_obligation_disclosure(ob)
    override = os.environ.get("BEACON_PR_REVIEW_OVERRIDE") == "1"

    if not ob.get("resolved"):
        if override:
            print(f"⚠ PR #{pr_number} の head を確かめられないまま {action} します "
                  f"({ob.get('head_error') or '理由不明'}) — この {action} は "
                  f"override であり監査対象です。現在の差分がレビュー済みである"
                  f"保証はありません。", file=sys.stderr)
            return ""
        print(format_review_head_unresolved_error(
            ob, action=action, pr_number=pr_number, pr_repo=pr_repo),
            file=sys.stderr)
        sys.exit(2)

    pending = review_blocking_types(ob)
    if override:
        print(f"⚠ 独立レビュー未実施のまま PR #{pr_number} を {action} します "
              f"(未実施: {', '.join(pending)}) — この {action} は override であり "
              f"監査対象です。", file=sys.stderr)
        for line in disclosure:
            print(line, file=sys.stderr)
        return str(ob.get("head_sha") or "")

    print(format_review_gate_block_error(ob, action=action, pr_number=pr_number),
          file=sys.stderr)
    for line in disclosure:
        print(line, file=sys.stderr)
    sys.exit(2)

def _fetch_gh_pr_info(url: str) -> dict:
    try:
        return gh_port.pr_view(url)
    except Exception as exc:
        print(f"Warning: PR の題名とコミットを GitHub から取れませんでした "
              f"({' '.join(str(exc).split())[:200]})", file=sys.stderr)
        return {}

def cmd_pr_add():
    import datetime
    url = os.environ.get("BEACON_URL", "")
    ms_id = os.environ.get("BEACON_MS_ID", "")
    intent = os.environ.get("BEACON_INTENT", "")
    author = os.environ.get("BEACON_AUTHOR", "")
    json_mode = os.environ.get("BEACON_JSON", "") == "1"
    date = os.environ.get("BEACON_DATE", "") or datetime.datetime.now(datetime.timezone.utc).strftime("%Y-%m-%dT%H:%M:%SZ")

    if not url:
        print("Error: GitHub URL required", file=sys.stderr)
        sys.exit(1)

    gh_info = _fetch_gh_pr_info(url)

    _num, _canonical = core.identify_pr(url)
    if _canonical is None:
        gh_url = (gh_info or {}).get("url", "")
        if gh_url and core.identify_pr(gh_url)[0] is not None:
            print(f"Note: PR の指定 {url!r} を GitHub が言う URL に揃えました: {gh_url}",
                  file=sys.stderr)
            url = gh_url
        else:
            print(
                f"Error: {url!r} がどの PR を指すか決められません。\n"
                "  PR の URL を渡してください (例: "
                "https://github.com/<owner>/<repo>/pull/123)。\n"
                "  裸の番号でも、その番号が GitHub 上で引ける場所 (対象リポジトリの中) で\n"
                "  実行すれば URL に揃えます。いまは gh から URL を取得できませんでした\n"
                "  (gh 未設定 / リポジトリ外 / その番号の PR が無い)。\n"
                "  読めない値をそのまま記録すると、後の突合がこの記録を識別できず\n"
                "  『すべて整合』と誤って報告します (ms-166 e-6871)。",
                file=sys.stderr)
            sys.exit(1)

    title = gh_info.get("title", "")
    pr_body = gh_info.get("body", "") or ""
    commits = gh_info.get("commits", [])
    if gh_info and not title:
        print("Warning: could not fetch PR title from GitHub", file=sys.stderr)

    if not intent:
        try:
            if pr_body.strip():
                print(f"PR body (prefill):\n  {pr_body.strip()[:300]}")
                prefill_hint = f" [{pr_body.strip()[:120]}]" if len(pr_body.strip()) <= 120 else ""
                raw = input(f"Intent (why was this PR created?){prefill_hint}: ").strip()
                intent = raw if raw else pr_body.strip()
            else:
                intent = input("Intent (why was this PR created?): ").strip()
        except (EOFError, KeyboardInterrupt):
            intent = pr_body.strip() if pr_body.strip() else ""

    data = load_project()
    try:
        target_ms = core.find_target_milestone(data, ms_id)
    except ValueError:
        target_ms = None
    if target_ms is not None:
        if not _check_ms_status_for_write(
            target_ms, f"pr add {url}"
        ):
            sys.exit(1)
    if core.url_has_unparseable_repo(url):
        print(
            f"Error: {url!r} は PR の URL の形 "
            f"(https://<host>/<owner>/<repo>/pull/<番号>) ではありません。\n"
            f"  番号は読めますが、どのリポジトリの PR かが読めません。\n"
            f"  リポジトリが分からない記録は、レビュー未実施の印をリポジトリ無しで\n"
            f"  発火させ、その印は別リポジトリの同じ番号からも消せてしまうため、\n"
            f"  一度もレビューしていない PR の取り込み関門が開く経路になります\n"
            f"  (ms-166 e-6971)。正しい形の URL を渡してください。",
            file=sys.stderr)
        sys.exit(1)
    _new_repo = core.extract_pr_repo_from_url(url)
    existing = _entries_for_pr_identity(data, _pr_number_from_url(url), _new_repo)
    _same = [e for e in existing if e["repo_match"] == REPO_SAME]
    _unknown = [e for e in existing if e["repo_match"] == REPO_UNKNOWN]
    if _same or _unknown:
        blocking = _same + _unknown
        rows = _capped_rows(
            blocking,
            lambda e: (f"    [{e['eid']}] {e.get('status') or '?'}"
                       + f" / {e.get('repo') or 'リポジトリ不明'}"
                       + (f" — {e['title'][:60]}" if e.get("title") else "")),
            cap=5)
        if _same:
            headline = (f"Error: {_new_repo or 'このリポジトリ'} の PR "
                        f"#{_pr_number_from_url(url)} の記録は既に "
                        f"{len(_same)} 件あります")
        else:
            headline = (f"Error: PR #{_pr_number_from_url(url)} の記録が "
                        f"{len(_unknown)} 件ありますが、同じリポジトリの PR かを"
                        f"判定できません")
        detail = (
            "  同じ PR を指す記録が複数あると、突合はどちらを残すかを機械で決め\n"
            "  られず、人が判断するまで状態が揃いません (ms-166 e-6903: 実測で\n"
            "  50 組 / 状態不一致 18 件がこの経路で作られていました)。\n"
            if _same else
            "  どちらかの記録でリポジトリが分からない (url 欄が壊れている / 構造化\n"
            "  フィールドが無い) ため、同じ PR なのか別リポジトリの同番号なのかを\n"
            "  機械で決められません。推測で通すと二重登録ガードが黙って効かなく\n"
            "  なるので止めます (ms-166 e-6972: 判定できないものは判定できないと\n"
            "  分かる形にする)。既存記録の url を直せば判定できるようになります。\n")
        print(
            f"{headline}:\n{rows}\n{detail}"
            f"  既存の記録を使ってください。捨てるなら "
            f"`beacon task cancel <entry-id> --reason ...` で理由を残します。",
            file=sys.stderr)
        sys.exit(2)
    try:
        eid = core.pr_add(data, ms_id=ms_id, url=url, author=author,
                          intent=intent, date=date, title=title, commits=commits,
                          session_id=_resolve_session_id())
    except ValueError as e:
        print(str(e), file=sys.stderr)
        sys.exit(1)
    save_project(data)

    _derive_pr_intent_decision(_pr_number_from_url(url), title, intent)

    _fire_pr_open_review_triggers(_pr_number_from_url(url), title, url,
                                  pr_repo=_new_repo)

    conflicts = _detect_pr_claim_conflict(data, ms_id, eid)

    if json_mode:
        out = {"entry_id": eid, "url": url, "title": title, "intent": intent,
               "commits": len(commits)}
        if conflicts:
            out["claim_conflicts"] = conflicts
        print(json.dumps(out, ensure_ascii=False))
    else:
        print(f"Added PR [{eid}]: {title or url}")
        if commits:
            print(f"  Commits: {len(commits)} linked")
        if intent:
            print(f"  Intent: {intent}")
        if conflicts:
            print(f"")
            print(f"⚠ 同じ {ms_id} に並列で open な PR が {len(conflicts)} 件あります (= claim 競合の可能性):")
            for c in conflicts[:5]:
                author_str = f" by {c['author']}" if c.get("author") else ""
                intent_str = f" — {c['intent'][:60]}" if c.get("intent") else ""
                print(f"  [{c['eid']}] {c['title'] or c['url']}{author_str}{intent_str}")
            if len(conflicts) > 5:
                print(f"  (... and {len(conflicts) - 5} more)")
            print(f"  推奨: `beacon claim` で作業範囲を調整、または各 PR の intent を見直して重複を解消してください。")

def _recorded_pr_number(entry: dict) -> str:
    meta = entry.get("meta") or {}
    num = meta.get("pr_number")
    if isinstance(num, int) or (isinstance(num, str) and num.strip()):
        return str(num).strip()
    return _pr_number_from_url(str(entry.get("url") or meta.get("url") or ""))


def _capped_rows(items: list, render, cap: int = 10) -> str:
    lines = [render(a) for a in items[:cap]]
    if len(items) > cap:
        lines.append(f"  … 他 {len(items) - cap} 件")
    return "\n".join(lines)


def _recorded_pr_repo(entry: dict) -> str:
    return core.recorded_pr_repo(entry)


REPO_SAME = "same"
REPO_DIFFERENT = "different"
REPO_UNKNOWN = "unknown"


def _classify_repo_match(recorded_repo: str, new_repo: str) -> str:
    if not recorded_repo or not new_repo:
        return REPO_UNKNOWN
    return REPO_SAME if core.same_repo(recorded_repo, new_repo) else REPO_DIFFERENT


def _entries_for_pr_identity(data: dict, pr_number: str, pr_repo: str) -> list:
    if not pr_number:
        return []
    out: list = []

    def _walk(entries):
        for e in entries or []:
            if not isinstance(e, dict):
                continue
            if e.get("type") == "pr" and not work_model.is_cancelled(e):
                num = _recorded_pr_number(e)
                if num and num == pr_number:
                    repo = _recorded_pr_repo(e)
                    out.append({"eid": e.get("id", ""),
                                "status": e.get("status", ""),
                                "title": e.get("description", ""),
                                "repo": repo,
                                "repo_match": _classify_repo_match(repo, pr_repo)})
            _walk(e.get("entries"))

    for ms in data.get("milestones", []) or []:
        if isinstance(ms, dict):
            _walk(ms.get("entries"))
    return out


def _detect_pr_claim_conflict(data: dict, ms_id: str, new_eid: str) -> list:
    if not ms_id:
        return []
    conflicts = []
    for ms in data.get("milestones", []):
        if ms.get("id") != ms_id:
            continue
        for e in ms.get("entries", []):
            if e.get("type") != "pr":
                continue
            if e.get("id") == new_eid:
                continue
            if e.get("status") not in ("in_review", "open"):
                continue
            meta = e.get("meta") or {}
            if meta.get("pr_status") not in ("in_review", "open", None):
                continue
            conflicts.append({
                "eid": e.get("id"),
                "title": e.get("description", ""),
                "url": meta.get("url", ""),
                "author": meta.get("author", ""),
                "intent": meta.get("intent", ""),
                "date": e.get("date", ""),
            })
        break
    return conflicts

def cmd_pr_show():
    ident = (os.environ.get("BEACON_PR_IDENT", "") or "").strip()
    json_mode = os.environ.get("BEACON_JSON", "") == "1"

    if not ident:
        print("Error: PR identifier required (e-id, PR number, or URL)", file=sys.stderr)
        sys.exit(1)

    data = load_project()

    found = None
    found_ms_id = ""
    for ms in data.get("milestones", []):
        if not isinstance(ms, dict):
            continue
        for ent in ms.get("entries", []) or []:
            if not isinstance(ent, dict) or ent.get("type") != "pr":
                continue
            meta = ent.get("meta") or {}
            if ent.get("id") == ident:
                found, found_ms_id = ent, ms.get("id", "")
                break
            try:
                if ident.isdigit() and int(ident) == meta.get("pr_number"):
                    found, found_ms_id = ent, ms.get("id", "")
                    break
            except (ValueError, AttributeError):
                pass
            if meta.get("url") and (meta["url"] == ident or meta["url"].rstrip("/") == ident.rstrip("/")):
                found, found_ms_id = ent, ms.get("id", "")
                break
        if found:
            break

    if not found:
        print(f"Error: no PR entry matches '{ident}'", file=sys.stderr)
        sys.exit(1)

    meta = found.get("meta") or {}
    payload = {
        "entry_id": found.get("id"),
        "ms_id": found_ms_id,
        "description": found.get("description"),
        "status": found.get("status"),
        "url": meta.get("url"),
        "pr_number": meta.get("pr_number"),
        "author": meta.get("author"),
        "intent": meta.get("intent") or "",
        "pr_status": meta.get("pr_status"),
        "review_status": meta.get("review_status"),
        "review_rationale": meta.get("review_rationale"),
        "review_history": meta.get("review_history") or [],
        "commits": [
            {
                "id": c.get("id"),
                "hash": (c.get("meta") or {}).get("hash"),
                "message": c.get("description"),
            }
            for c in (found.get("entries") or [])
            if isinstance(c, dict) and c.get("type") == "commit"
        ],
    }

    if json_mode:
        print(json.dumps(payload, ensure_ascii=False, indent=2))
        return

    print(f"PR {payload['entry_id']} (ms: {found_ms_id})")
    if payload["url"]:
        print(f"  URL:    {payload['url']}")
    print(f"  Title:  {payload['description']}")
    print(f"  Status: {payload['status']} / review: {payload['review_status']}")
    if payload["intent"]:
        print(f"  Intent: {payload['intent']}")
    else:
        print(f"  Intent: (none recorded — /review cannot do intent-vs-impl check)")
    if payload["review_rationale"]:
        print(f"  Rationale: {payload['review_rationale']}")
    if payload["review_history"]:
        roundtrips = sum(
            1 for i, h in enumerate(payload["review_history"][1:], 1)
            if h["status"] == "pending"
        )
        print(f"  Review history ({len(payload['review_history'])} transitions, "
              f"{roundtrips} round-trip(s)):")
        for h in payload["review_history"]:
            at = h.get("at", "")[:19]
            tail = f" — {h['rationale'][:60]}" if h.get("rationale") else ""
            print(f"    {at}  {h.get('status', '?'):<19}{tail}")
    if payload["commits"]:
        print(f"  Commits ({len(payload['commits'])}):")
        for c in payload["commits"]:
            print(f"    {c['hash']}  {c['message']}")

def cmd_pr_close():
    entry_id = os.environ.get("BEACON_ENTRY_ID", "")
    json_mode = os.environ.get("BEACON_JSON", "") == "1"

    if not entry_id:
        print("Error: entry ID required", file=sys.stderr)
        sys.exit(1)

    data = load_project()
    try:
        ms, entry = core.pr_close(data, entry_id)
    except ValueError as e:
        print(str(e), file=sys.stderr)
        sys.exit(1)
    save_project(data)
    _clear_pr_open_review_triggers(
        _pr_number_from_url(entry.get("meta", {}).get("url", "")),
        pr_repo=_recorded_pr_repo(entry))

    if json_mode:
        print(json.dumps({"entry_id": entry_id, "pr_status": "closed"}, ensure_ascii=False))
    else:
        print(f"Closed PR [{entry_id}]: {entry.get('description', '')}")

def _collect_pr_bound_task_ids(pr_entry: dict, data: dict) -> list:
    bound: list = []
    seen: set = set()

    def _record(tid: str):
        if tid and tid not in seen:
            seen.add(tid)
            bound.append(tid)

    hash_to_resolves: dict = {}
    for ms in data.get("milestones", []):
        if not isinstance(ms, dict):
            continue
        for ent in ms.get("entries", []) or []:
            if not isinstance(ent, dict) or ent.get("type") != "commit":
                continue
            meta = ent.get("meta") or {}
            h = (meta.get("hash") or "")[:7]
            r = (meta.get("resolves") or "").strip()
            if h and r:
                hash_to_resolves[h] = r

    for child in pr_entry.get("entries", []) or []:
        if not isinstance(child, dict) or child.get("type") != "commit":
            continue
        meta = child.get("meta") or {}
        h = (meta.get("hash") or "")[:7]
        if h and h in hash_to_resolves:
            _record(hash_to_resolves[h])
        r_direct = (meta.get("resolves") or "").strip()
        if r_direct:
            _record(r_direct)
        msg = child.get("description", "") or ""
        for m in re.findall(r"e-\d+", msg):
            _record(m)

    return bound

def _judge_pr_approve_auto_done(pr_entry: dict, data: dict) -> list:
    pr_meta = pr_entry.get("meta") or {}
    pr_title = pr_entry.get("description", "") or ""
    pr_intent = pr_meta.get("intent", "") or ""
    commit_msgs = [
        (c.get("description") or "")
        for c in (pr_entry.get("entries") or [])
        if isinstance(c, dict) and c.get("type") == "commit"
    ]
    corpus_text = " \n".join([pr_title, pr_intent, *commit_msgs])
    corpus_lower = corpus_text.lower()
    corpus_tokens = core._tokenize(corpus_text)

    bound = _collect_pr_bound_task_ids(pr_entry, data)
    judgements: list = []

    for tid in bound:
        result = core.find_entry(data, tid)
        if not result:
            continue
        _ms, _parent, task_entry, _idx = result
        if task_entry.get("type") != "task":
            continue
        if task_entry.get("status") in ("done", "cancelled"):
            continue

        task_desc = task_entry.get("description", "") or ""
        ac_text = task_entry.get("acceptance_criteria", "") or ""
        motivation = task_entry.get("motivation", "") or ""
        task_side_text = " ".join([task_desc, ac_text, motivation])
        task_tokens = core._tokenize(task_side_text)
        overlap = task_tokens & corpus_tokens
        ac_matched = sorted(overlap)[:5]

        explicit_mention = tid in re.findall(r"e-\d+", corpus_text)
        if explicit_mention and overlap:
            confidence = "HIGH"
        elif overlap:
            confidence = "MID"
        elif explicit_mention:
            confidence = "MID"
        else:
            confidence = "LOW"

        if confidence == "LOW":
            continue

        pr_num = pr_meta.get("pr_number")
        pr_label = f"#{pr_num}" if pr_num else pr_entry.get("id", "")
        kw_list = ", ".join(ac_matched) if ac_matched else "(no AC keywords)"
        reason = (
            f"Auto-done from PR approve [{pr_label}]: "
            f"{(pr_title or '').strip()[:120]}. "
            f"AC keywords matched: {kw_list}"
        )
        judgements.append({
            "task_id": tid,
            "confidence": confidence,
            "description": task_desc,
            "ac_matched": ac_matched,
            "reason": reason,
        })

    return judgements


def _decided_by_for_review() -> str:
    from commands_shared import decided_by_for_review
    return decided_by_for_review()


def _review_evidence_from_env() -> list:
    raw = os.environ.get("BEACON_EVIDENCE", "")
    return [ln.strip() for ln in raw.splitlines() if ln.strip()]


def _record_review_decision(entry_id: str, verdict: str, rationale: str,
                            decided_by: str = "autonomous-AI",
                            evidence=None) -> None:
    from commands_shared import (best_effort_decision_write, _is_cloud_mode,
                                 _get_api_client)
    with best_effort_decision_write(
            f"review-adjudication for PR entry={entry_id or '?'} verdict={verdict}",
            recovery_hint="the adjudication itself is applied — do not re-adjudicate"):
        if not _is_cloud_mode():
            return
        client, config = _get_api_client()
        project_id = config.get("project_id", "")
        if not project_id:
            return
        client.record_decision(project_id, {
            "kind": "review-adjudication",
            "decision": verdict,
            "rationale": rationale or None,
            "decided_by": decided_by,
            "evidence": [ln for ln in (evidence or []) if ln],
            "related": {"task_id": entry_id},
        })


def _derive_pr_intent_decision(pr_number, title: str, intent: str) -> None:
    import decision_derive
    payload = decision_derive.build_pr_intent_decision(
        pr_number, title, intent, decided_by=_decided_by_for_review())
    if payload is None:
        return
    from commands_shared import (best_effort_decision_write, _is_cloud_mode,
                                 _get_api_client)
    with best_effort_decision_write(f"pr-intent for PR #{pr_number}"):
        if not _is_cloud_mode():
            return
        client, config = _get_api_client()
        project_id = config.get("project_id", "")
        if project_id:
            client.record_decision(project_id, payload)


def _auto_done_evidence(pr_entry: dict, judgement: dict) -> list:
    out = []
    pr_num = _pr_number_from_url((pr_entry.get("meta") or {}).get("url", ""))
    if pr_num:
        out.append(f"pr:{pr_num}")
    for child in (pr_entry.get("entries") or []):
        if not isinstance(child, dict) or child.get("type") != "commit":
            continue
        h = ((child.get("meta") or {}).get("hash") or "")[:7]
        if h:
            out.append(f"commit:{h}")
    return out


def cmd_pr_approve():
    entry_id = os.environ.get("BEACON_ENTRY_ID", "")
    rationale = os.environ.get("BEACON_RATIONALE", "")
    json_mode = os.environ.get("BEACON_JSON", "") == "1"
    no_auto_done = os.environ.get("BEACON_NO_AUTO_DONE", "") == "1"

    if not entry_id:
        print("Error: entry ID required", file=sys.stderr)
        sys.exit(1)

    if not rationale:
        try:
            rationale = input("承認の根拠・受け入れたトレードオフは？ (Rationale for approval): ").strip()
        except (EOFError, KeyboardInterrupt):
            pass

    if not rationale:
        print("Error: rationale is required for approve. Decision trail must be complete.", file=sys.stderr)
        sys.exit(1)

    data = load_project()
    try:
        ms, entry = core.pr_approve(data, entry_id, rationale=rationale)
    except ValueError as e:
        print(str(e), file=sys.stderr)
        sys.exit(1)

    _review_gate_check(_pr_number_from_url(entry.get("meta", {}).get("url", "")),
                       pr_repo=_recorded_pr_repo(entry),
                       action="approve")

    auto_done_results: list = []
    mid_warnings: list = []
    if not no_auto_done:
        try:
            judgements = _judge_pr_approve_auto_done(entry, data)
        except Exception:
            judgements = []
        for j in judgements:
            if j["confidence"] == "HIGH":
                try:
                    core.task_done(
                        data, j["task_id"], reason=j["reason"],
                        decided_by="autonomous-AI",
                        evidence=_auto_done_evidence(entry, j),
                        capture_decision=True,
                        ac_waive=(
                            "PR 承認による自動完了。この経路は機械が解決を推定して"
                            "閉じるため、受入条件の節ごとの充足は判定していない "
                            "(ms-166 e-6898)。突合が要るなら人 / AI が別途行う"),
                    )
                    auto_done_results.append(j)
                except ValueError as exc:
                    print(f"Warning: 自動完了を飛ばしました ({j['task_id']}): {exc}",
                          file=sys.stderr)
            elif j["confidence"] == "MID":
                mid_warnings.append(j)

    save_project(data)
    _record_review_decision(entry_id, "approve", rationale,
                            decided_by=_decided_by_for_review(),
                            evidence=_review_evidence_from_env())

    if json_mode:
        out = {
            "entry_id": entry_id,
            "review_status": "approved",
            "review_rationale": rationale,
            "auto_done": [
                {"task_id": j["task_id"], "reason": j["reason"],
                 "acceptance_criteria_checked": False,
                 "acceptance_criteria_state": "waived"}
                for j in auto_done_results
            ],
            "mid_candidates": [
                {"task_id": j["task_id"], "description": j["description"]}
                for j in mid_warnings
            ],
        }
        print(json.dumps(out, ensure_ascii=False))
    else:
        print(f"Approved PR [{entry_id}]: {entry.get('description', '')}")
        if rationale:
            print(f"  Rationale: {rationale}")
        for j in auto_done_results:
            print(
                f"  ✓ Auto-done: {j['task_id']} ({j['description'][:60]}) "
                f"— HIGH confidence (受入条件は未照合 / waived)"
            )
        for j in mid_warnings:
            print(
                f"  ⚠ Candidate: {j['task_id']} ({j['description'][:60]}) "
                f"— MID confidence, run "
                f"'beacon task done {j['task_id']} --reason ...' if AC is met"
            )

def cmd_pr_reject():
    entry_id = os.environ.get("BEACON_ENTRY_ID", "")
    rationale = os.environ.get("BEACON_RATIONALE", "")
    json_mode = os.environ.get("BEACON_JSON", "") == "1"

    if not entry_id:
        print("Error: entry ID required", file=sys.stderr)
        sys.exit(1)

    if not rationale:
        try:
            rationale = input("却下の理由・懸念点は？ (Rationale for rejection): ").strip()
        except (EOFError, KeyboardInterrupt):
            pass

    if not rationale:
        print("Error: rationale is required for reject. Decision trail must be complete.", file=sys.stderr)
        sys.exit(1)

    data = load_project()
    try:
        ms, entry = core.pr_reject(data, entry_id, rationale=rationale)
    except ValueError as e:
        print(str(e), file=sys.stderr)
        sys.exit(1)
    save_project(data)
    _record_review_decision(entry_id, "reject", rationale,
                            decided_by=_decided_by_for_review(),
                            evidence=_review_evidence_from_env())

    if json_mode:
        print(json.dumps({"entry_id": entry_id, "review_status": "rejected",
                          "review_rationale": rationale}, ensure_ascii=False))
    else:
        print(f"Rejected PR [{entry_id}]: {entry.get('description', '')}")
        if rationale:
            print(f"  Rationale: {rationale}")

def cmd_pr_request_review():
    entry_id = os.environ.get("BEACON_ENTRY_ID", "")
    json_mode = os.environ.get("BEACON_JSON", "") == "1"
    if not entry_id:
        print("Error: entry ID required", file=sys.stderr)
        sys.exit(1)
    data = load_project()
    try:
        ms, entry = core.pr_request_review(data, entry_id)
    except ValueError as e:
        print(str(e), file=sys.stderr)
        sys.exit(1)
    save_project(data)
    if json_mode:
        print(json.dumps({"entry_id": entry_id, "pr_status": "in_review"}, ensure_ascii=False))
    else:
        print(f"In review: [{entry_id}]: {entry.get('description', '')}")

def cmd_pr_request_changes():
    entry_id = os.environ.get("BEACON_ENTRY_ID", "")
    rationale = os.environ.get("BEACON_RATIONALE", "")
    json_mode = os.environ.get("BEACON_JSON", "") == "1"

    if not entry_id:
        print("Error: entry ID required", file=sys.stderr)
        sys.exit(1)

    if not rationale:
        try:
            rationale = input("修正要求の理由・具体的な懸念点は？ (Reason for requesting changes): ").strip()
        except (EOFError, KeyboardInterrupt):
            pass

    if not rationale:
        print("Error: rationale is required for request-changes. Decision trail must be complete.", file=sys.stderr)
        sys.exit(1)

    data = load_project()
    try:
        ms, entry = core.pr_request_changes(data, entry_id, rationale=rationale)
    except ValueError as e:
        print(str(e), file=sys.stderr)
        sys.exit(1)
    save_project(data)
    _record_review_decision(entry_id, "re-work", rationale,
                            decided_by=_decided_by_for_review(),
                            evidence=_review_evidence_from_env())

    if json_mode:
        print(json.dumps({"entry_id": entry_id, "review_status": "changes_requested"}, ensure_ascii=False))
    else:
        print(f"Changes requested on PR [{entry_id}]: {entry.get('description', '')}")
        if rationale:
            print(f"  Reason: {rationale}")

def _ai_session_merge_ban_active() -> bool:
    if os.environ.get("BEACON_PR_MERGE_USER_OVERRIDE", "") == "1":
        return False
    kind = (os.environ.get("BEACON_SESSION_KIND", "") or "").strip().lower()
    if kind == "human":
        return False
    return True

def cmd_pr_merge():
    entry_id = os.environ.get("BEACON_ENTRY_ID", "")
    json_mode = os.environ.get("BEACON_JSON", "") == "1"
    if not entry_id:
        print("Error: entry ID required", file=sys.stderr)
        sys.exit(1)
    if _ai_session_merge_ban_active():
        print(
            "Error: individual PR merge from an AI session is refused "
            "(ms-92 / e-2169 structural ban).\n"
            "  See CORE doc `pr-review-autonomy-boundary` for the role "
            "split (= AI approves, the user merges, the user releases).\n"
            "  Bypass paths (= one of these makes the merge proceed):\n"
            "    1. BEACON_PR_MERGE_USER_OVERRIDE=1 — explicit user "
            "opt-in for one-off merges.\n"
            "    2. BEACON_SESSION_KIND=human — declare the calling "
            "session is human-driven (= straight terminal use).\n"
            "  1 は、人間が会話でこの PR の取り込みをはっきり頼んだときに付けます。",
            file=sys.stderr,
        )
        sys.exit(2)
    _skip_reason = (os.environ.get("BEACON_SKIP_REVIEWS_REASON", "") or "").strip()
    if os.environ.get("BEACON_SKIP_REVIEWS", "") == "1" and (
            not _skip_reason or _skip_reason.startswith("--")):
        print(f"Error: --skip-reviews には、レビューを省く理由が要ります (受け取った値: {_skip_reason!r})。"
              f"何も記録せず、取り込んでもいません。\n"
              f"  使い方: beacon pr merge <entry-id> --skip-reviews \"理由\"", file=sys.stderr)
        sys.exit(2)
    import datetime
    today = datetime.datetime.now(datetime.timezone.utc).strftime("%Y-%m-%dT%H:%M:%SZ")
    data = load_project()
    try:
        ms, entry = core.pr_merge(data, entry_id, date=today)
    except ValueError as e:
        print(str(e), file=sys.stderr)
        sys.exit(1)
    _pr_num = _pr_number_from_url(entry.get("meta", {}).get("url", ""))
    _pr_repo = _recorded_pr_repo(entry)
    if _skip_reason:
        _skip_owed_reviews(_pr_num, _pr_repo, entry, _skip_reason)
    _gated_head = _review_gate_check(_pr_num, pr_repo=_pr_repo, action="merge")
    _ensure_review_gate_mark(_pr_num, _pr_repo, _gated_head)
    _github_outcome = _merge_on_github(_pr_num, _pr_repo, _gated_head)
    save_project(data)
    _clear_pr_open_review_triggers(_pr_num, pr_repo=_pr_repo)
    if json_mode:
        print(json.dumps({"entry_id": entry_id, "pr_status": "merged",
                          "github": _github_outcome}, ensure_ascii=False))
    else:
        _how = ("GitHub で取り込みました"
                if _github_outcome == "merged-now"
                else "GitHub では既に取り込み済みだったので、記録を揃えました")
        print(f"Merged PR [{entry_id}]: {entry.get('description', '')}")
        print(f"  ({_how}。GitHub 上で MERGED を確認済み)")


_COMMANDS_PY = os.path.join(os.path.dirname(os.path.abspath(__file__)), "commands.py")


def _skip_owed_reviews(pr_number: str, pr_repo: str, entry: dict, reason: str) -> None:
    if _review_skip_gate_record()["signal"] not in HUMAN_WAIVER_SIGNALS:
        print("Error: --skip-reviews (レビューの免除) は人間の判断です。何も記録せず、取り込んでもいません。\n"
              "  人間がこの PR のレビューを省くと言ったときだけ、BEACON_REVIEW_SKIP_USER_OVERRIDE=1 を付けて"
              "打ち直してください。\n"
              "  言われていなければ、レビューを実行してください: /beacon-review-run", file=sys.stderr)
        sys.exit(2)
    obligations = pr_review_obligations(pr_number, pr_repo)
    if not obligations.get("resolved"):
        return
    head = obligations.get("head_sha")
    usable = {r["review_type"] for r in read_pr_review_skips(pr_number, pr_repo)
              if r["signal"] in HUMAN_WAIVER_SIGNALS and r["skipped_at_sha"] == head}
    owed = review_blocking_types(obligations) + [
        s["review"] for s in obligations.get("skipped") or [] if s["review"] not in usable]
    if not owed:
        print("ℹ 免除するレビューはありません (いまの版に必要なものは済んでいます)。", file=sys.stderr)
        return
    for review_type in owed:
        _fire_review_due_for_pr(review_type, review_type, pr_number, entry.get("description", ""),
                                entry.get("meta", {}).get("url", ""), pr_repo=pr_repo)
        env = {**os.environ, "BEACON_REVIEW_TYPE": review_type, "BEACON_PR_NUMBER": pr_number,
               "BEACON_PR_REPO": pr_repo, "BEACON_TARGET_ID": "", "BEACON_REASON": reason,
               "BEACON_JSON": "",
               "BEACON_REVIEW_GATE_CI": ""}
        done = subprocess.run([sys.executable, _COMMANDS_PY, "review_skip"], env=env,
                              capture_output=True, text=True)
        if done.returncode != 0:
            print(done.stdout + done.stderr, file=sys.stderr)
            earlier = owed[:owed.index(review_type)]
            print(f"Error: {review_type} の免除を記録できなかったので、取り込んでいません。"
                  + (f"先に記録した {', '.join(earlier)} の免除は残っています。" if earlier else ""),
                  file=sys.stderr)
            sys.exit(done.returncode)
    print(f"レビューを免除しました (未実施: {', '.join(owed)})。理由: {reason}\n"
          f"  この後の取り込みに失敗しても、免除の記録は残ります。コミットを積んだら、GitHub の印には"
          f"使えなくなるので、もう一度人間に確かめてください。", file=sys.stderr)


def _ensure_review_gate_mark(pr_number: str, pr_repo: str, head: str) -> None:
    if not (head and pr_repo):
        return
    try:
        state = gh_port.commit_status(pr_repo, head, REVIEW_GATE_CONTEXT)
    except Exception as exc:
        print(f"⚠ GitHub の印 ({REVIEW_GATE_CONTEXT}) を読めませんでした: {exc}", file=sys.stderr)
        return
    if state in ("", "success"):
        return
    obligations = pr_review_obligations(pr_number, pr_repo)
    if obligations.get("pr_state") != "OPEN" or obligations.get("head_sha") != head:
        return
    refusal = review_gate_mark_refusal(obligations)
    if refusal:
        print(f"⚠ GitHub の印 ({REVIEW_GATE_CONTEXT}) は付けていません: {refusal}\n"
              f"  レビューを実行する (/beacon-review-run) か、人間が省くと決めたときだけ "
              f"{REVIEW_SKIP_AND_MERGE}", file=sys.stderr)
        return
    print(f"GitHub に印 ({REVIEW_GATE_CONTEXT}) を付けています…", file=sys.stderr)
    error = post_review_gate_mark(pr_number, pr_repo, head, review_gate_ci_description(obligations))
    if error:
        print(f"⚠ GitHub の印を付けられませんでした: {error}", file=sys.stderr)


def _merge_on_github(pr_number: str, pr_repo: str, gated_head: str = "") -> str:
    def _fail(msg: str) -> None:
        print(f"Error: {msg}\n  beacon の記録は変えていません (merged にしていません)。",
              file=sys.stderr)
        sys.exit(1)

    if not pr_number:
        _fail("この記録の URL から PR 番号を読めないため、GitHub で取り込めません。")
    if not pr_repo:
        _fail(f"この記録 (PR #{pr_number}) がどのリポジトリの PR かを読み取れないため、"
              f"GitHub で取り込めません (いまの作業フォルダのリポジトリで補うと、"
              f"同じ番号の別の PR を取り込みかねません)。`beacon pr sync` で記録の"
              f"URL を揃えるか、gh で取り込んでから記録してください。")
    _head, state, err = resolve_pr_head(pr_number, pr_repo)
    where = f"{pr_repo}#{pr_number}" if pr_repo else f"PR #{pr_number}"
    if state == "MERGED":
        return "already-merged"
    if state == "CLOSED":
        _fail(f"{where} は GitHub で取り込まれずに閉じられています。")
    if state != "OPEN":
        _fail(f"{where} の状態を GitHub で確かめられませんでした ({err or state or '不明'})。"
              f"確かめられないまま取り込み・記録はしません。")
    pin = gated_head or _head
    if gated_head and _head and gated_head != _head:
        _fail(f"{where} の head が関門の判定 ({gated_head[:12]}) の後に "
              f"{_head[:12]} へ動きました。新しい版はレビューを通っていないので"
              f"取り込みません。関門からやり直してください。")
    if not pin:
        _fail(f"{where} の head を確かめられないため、取り込む版を固定できません。")
    try:
        result = gh_port.pr_merge(str(pr_number), pr_repo, pin)
    except Exception as exc:
        _fail(f"{where} を GitHub で取り込めませんでした ({type(exc).__name__}: {exc})。")
    if result.returncode != 0:
        detail = (result.stderr or result.stdout or "").strip().splitlines()
        _fail(f"{where} を GitHub で取り込めませんでした "
              f"({detail[-1] if detail else f'exit {result.returncode}'})。")
    _head2, state2, err2 = resolve_pr_head(pr_number, pr_repo)
    if state2 != "MERGED":
        _fail(f"gh pr merge は成功を返しましたが、{where} は GitHub 上でまだ "
              f"{state2 or '不明'} です ({err2 or '取り込みの予約になった可能性'})。"
              f"取り込まれたのを確かめてから beacon pr merge を打ち直してください。")
    return "merged-now"

_SILENT_ACTION_KINDS = frozenset({"skip"})


def _print_pr_sync_plan(actions: list) -> None:
    by_kind: dict = {}
    for a in actions or []:
        by_kind.setdefault(a.get("action", ""), []).append(a)
    moves = by_kind.get("merge", []) + by_kind.get("close", [])
    unreadable = by_kind.get("unreadable", [])
    unmatched = by_kind.get("unmatched", [])
    outside = by_kind.get("out_of_window", [])
    other_repo = by_kind.get("other_repo", [])
    blocked = by_kind.get("blocked_by_duplicate", [])
    human_decided_dups = by_kind.get("duplicate_human_decided", [])
    dups = by_kind.get("duplicate", [])
    repairs = [a for a in (actions or []) if a.get("needs_repair")]

    def _lines(rows: list, render, cap: int = 10) -> None:
        out = _capped_rows(rows, render, cap=cap)
        if out:
            print(out)

    if not (moves or unreadable or unmatched or dups or repairs or blocked
            or human_decided_dups or other_repo):
        tail = (f"、照合した範囲の外 {len(outside)} 件" if outside else "")
        print("beacon の PR 記録は GitHub と整合しています "
              f"(照合した記録 {len(actions or []) - len(outside)} 件、"
              f"判別できなかった記録 0 件{tail})。")
        return

    if moves:
        print(f"状態を揃える記録 ({len(moves)} 件):")
        _lines(moves, lambda a: (f"  [{a['entry_id']}] PR#{a['pr_number']}: "
                                 f"{a['from_status']} → {a['to_status']} ({a['reason']})"))
    if repairs:
        print(f"識別の形を揃える記録 ({len(repairs)} 件 — 裸の番号 / 整数キー欠落):")
        _lines(repairs, lambda a: (f"  [{a['entry_id']}] PR#{a['pr_number']}"
                                   + (f" → {a['canonical_url']}"
                                      if a.get("canonical_url") else "")))
    if unreadable:
        print(f"⚠ どの PR か判別できない記録 ({len(unreadable)} 件) "
              "— 突合はこれらを見ていません:")
        _lines(unreadable, lambda a: f"  [{a['entry_id']}] {a['reason']}")
    if unmatched:
        print(f"⚠ GitHub 側に見つからない記録 ({len(unmatched)} 件) "
              "— 整合ではなく照合できていない状態です:")
        _lines(unmatched,
               lambda a: f"  [{a['entry_id']}] PR#{a['pr_number']}: {a['reason']}")
    if outside:
        print(f"照合した範囲の外にある記録: {len(outside)} 件 "
              "(取得件数を増やせば照合できます)")
    if other_repo:
        print(f"⚠ 別リポジトリの PR なので照合していない記録 ({len(other_repo)} 件) "
              "— このプロジェクトのリポジトリしか見ていません。GitHub で状態を確かめてください:")
        _lines(other_repo,
               lambda a: f"  [{a['entry_id']}] PR#{a['pr_number']}: {a['reason']}")
    if blocked:
        print(f"⚠ 二重登録のため自動では動かさなかった記録 ({len(blocked)} 件) "
              "— 人が下した判断 (重複として捨てた等) を上書きしないため:")
        _lines(blocked, lambda a: (f"  [{a['entry_id']}] PR#{a['pr_number']}: "
                                   f"{a['from_status']} のまま "
                                   f"(本来は {a.get('intended_to_status')} に揃う)"))
    if human_decided_dups:
        print(f"二重登録だが人が判断済みの記録: {len(human_decided_dups)} 件 "
              "(理由つきで取り消されているため動かしません)")
        _lines(human_decided_dups,
               lambda a: (f"  [{a['entry_id']}] PR#{a['pr_number']}: "
                          f"{a['from_status']} のまま"))
    if dups:
        print(f"⚠ 同じ PR を指す記録が複数ある ({len(dups)} 組) "
              "— どちらを残すかは人の判断です:")
        _lines(dups, lambda a: (f"  PR#{a['pr_number']}: "
                                f"{', '.join(a.get('duplicate_entry_ids', []))}"))


def _print_pr_sync_outcome(actions: list, summary: dict) -> None:
    unresolved = [a for a in actions
                  if a.get("action") in ("unreadable", "unmatched", "other_repo",
                                         "duplicate", "blocked_by_duplicate",
                                         "duplicate_human_decided")]
    if summary["merged"] == 0 and summary["closed"] == 0 and not unresolved:
        print("All beacon PR entries are already aligned with GitHub.")
        return
    if summary["merged"] == 0 and summary["closed"] == 0:
        print("状態を動かした記録はありません。残っている論点:")
        _print_pr_sync_plan(actions)
        return
    print(f"PR sync: {summary['merged']} merged, "
          f"{summary['closed']} closed, "
          f"{summary['skipped']} skipped.")
    for a in actions:
        if a.get("action") in ("merge", "close"):
            print(f"  [{a['entry_id']}] PR#{a['pr_number']}: "
                  f"{a['from_status']} → {a['to_status']}")
    if unresolved:
        _print_pr_sync_plan(actions)


def _fetch_gh_pr_list_all() -> tuple[list, str]:
    try:
        rows = gh_port.pr_list_all()
    except Exception as exc:
        return [], " ".join(str(exc).split())[:200] or type(exc).__name__
    return (rows, "") if isinstance(rows, list) else ([], "unexpected output from gh")

def cmd_pr_sync():
    json_mode = os.environ.get("BEACON_JSON", "") == "1"
    dry_run = os.environ.get("BEACON_DRY_RUN", "") == "1"

    gh_prs, fetch_error = _fetch_gh_pr_list_all()
    if not gh_prs:
        msg = (f"Warning: could not fetch GitHub PR list: {fetch_error}" if fetch_error
               else "Warning: GitHub has no PRs for this repository.")
        if json_mode:
            print(json.dumps({"actions": [], "summary": {
                "merged": 0, "closed": 0, "skipped": 0, "errors": []
            }, "warning": msg}, ensure_ascii=False))
        else:
            print(msg, file=sys.stderr)
        return

    data = load_project()
    actions = core.plan_pr_sync(data, gh_prs, fetched_floor=core.pr_fetched_floor(gh_prs))

    actions_sorted = sorted(
        actions, key=lambda a: (0 if a.get("action") != "skip" else 1, a.get("pr_number", 0))
    )

    if dry_run:
        if json_mode:
            print(json.dumps({"dry_run": True, "actions": actions_sorted},
                             ensure_ascii=False))
        else:
            _print_pr_sync_plan(actions_sorted)
        return

    summary = core.apply_pr_sync(data, actions_sorted)
    save_project(data)

    if json_mode:
        print(json.dumps({"actions": actions_sorted, "summary": summary},
                         ensure_ascii=False))
    else:
        _print_pr_sync_outcome(actions_sorted, summary)
        if summary["errors"]:
            print(f"  ⚠ {len(summary['errors'])} errors:", file=sys.stderr)
            for err in summary["errors"]:
                print(f"    [{err['entry_id']}] {err['error']}", file=sys.stderr)

def _infer_pr_ms_id(data: dict) -> tuple[str, str]:
    if not isinstance(data, dict):
        return "", ""

    ms_ids = {m.get("id") for m in data.get("milestones", []) if isinstance(m, dict)}

    try:
        branch = git_read_port.branch_show_current()
    except Exception:
        branch = ""
    if branch:
        m = re.search(r"ms-(\d+)", branch)
        if m:
            cand = f"ms-{m.group(1)}"
            if cand in ms_ids:
                return cand, f"branch name `{branch}` → {cand}"

    try:
        subjects = git_read_port.log_subjects(5)
    except Exception:
        subjects = []
    for line in subjects:
        m = re.search(r"ms-(\d+)", line)
        if m:
            cand = f"ms-{m.group(1)}"
            if cand in ms_ids:
                return cand, f"recent commit `{line[:60]}` → {cand}"

    for line in subjects:
        m = re.search(r"\be-(\d+)\b", line)
        if m:
            eid = f"e-{m.group(1)}"
            for ms in data.get("milestones", []):
                if not isinstance(ms, dict):
                    continue
                for ent in ms.get("entries", []) or []:
                    if isinstance(ent, dict) and ent.get("id") == eid:
                        return ms.get("id", ""), f"task {eid} in commit `{line[:60]}` → {ms.get('id')}"

    active = [m for m in data.get("milestones", [])
              if isinstance(m, dict) and m.get("status") == "in_progress"]
    if len(active) == 1:
        return active[0].get("id", ""), f"sole active milestone ({active[0].get('id')})"

    return "", ""

def cmd_pr_create():
    ms_id = os.environ.get("BEACON_MS_ID", "")
    intent = os.environ.get("BEACON_INTENT", "")
    gh_args_json = os.environ.get("BEACON_GH_ARGS_JSON", "")
    gh_args = os.environ.get("BEACON_GH_ARGS", "")

    if not ms_id:
        try:
            _data_for_infer = load_project()
        except Exception:
            _data_for_infer = {}
        inferred, reason = _infer_pr_ms_id(_data_for_infer)
        if inferred:
            ms_id = inferred
            print(f"Beacon: inferred -m {ms_id} ({reason})", file=sys.stderr)
        else:
            print(
                "Beacon: -m was not given and no MS could be inferred from "
                "branch/commits/active state. PR record will be unattached.",
                file=sys.stderr,
            )

    cmd = ["gh", "pr", "create"]
    if gh_args_json:
        try:
            parsed = json.loads(gh_args_json)
        except json.JSONDecodeError as exc:
            print(f"Error: BEACON_GH_ARGS_JSON is invalid JSON: {exc}", file=sys.stderr)
            sys.exit(2)
        if not isinstance(parsed, list) or not all(isinstance(a, str) for a in parsed):
            print("Error: BEACON_GH_ARGS_JSON must be a JSON array of strings", file=sys.stderr)
            sys.exit(2)
        cmd += parsed[1:] if parsed[:1] == ["--"] else parsed
    elif gh_args:
        import shlex
        cmd += shlex.split(gh_args)

    result = gh_port.run(cmd)
    if result.stdout:
        sys.stdout.write(result.stdout)
    if result.stderr:
        sys.stderr.write(result.stderr)
    if result.returncode != 0:
        sys.exit(result.returncode)

    pr_url = ""
    for line in reversed(result.stdout.strip().splitlines()):
        line = line.strip()
        if line.startswith("https://github.com/") and "/pull/" in line:
            pr_url = line
            break

    if not pr_url:
        print("Warning: could not detect PR URL from gh output", file=sys.stderr)
        return

    if not intent:
        try:
            intent = input(f"Intent for beacon PR record (or Enter to skip): ").strip()
        except (EOFError, KeyboardInterrupt):
            intent = ""

    gh_info = _fetch_gh_pr_info(pr_url)
    title = gh_info.get("title", "")
    commits = gh_info.get("commits", [])

    date = __import__("datetime").date.today().isoformat()
    data = load_project()
    try:
        eid = core.pr_add(data, ms_id=ms_id, url=pr_url, intent=intent, date=date,
                          title=title, commits=commits,
                          session_id=_resolve_session_id())
    except ValueError as e:
        print(f"Warning: beacon pr record failed: {e}", file=sys.stderr)
        return
    save_project(data)
    print(f"Beacon: PR recorded [{eid}]: {title or pr_url}")
    if commits:
        print(f"  Commits: {len(commits)} linked")
