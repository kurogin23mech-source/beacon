#!/usr/bin/env python3
import argparse
import json
import os
import re
import subprocess
import sys
import time

sys.path.insert(0, os.path.join(
    os.path.dirname(os.path.dirname(os.path.abspath(__file__))), "lib"))
import gh_port
import review_spine

GATE_CONTEXT = "beacon-review-gate"


def required_review_types():
    return review_spine.required_pr_open_review_types()


def status_payload(state, *, pr="", description=""):
    reviews = required_review_types()
    if not description:
        if state == "pending":
            description = ("独立レビュー (%s) 未記録 — /beacon-review-run で実行"
                           % ", ".join(reviews))
        elif state == "success":
            description = "独立レビュー (%s) 記録済み" % ", ".join(reviews)
        else:
            description = "独立レビュー gate: %s" % state
    return {
        "context": GATE_CONTEXT,
        "state": state,
        "description": description[:140],
        "required_reviews": reviews,
        "pr": pr,
    }


def _post_status(sha, payload, target_url=""):
    argv = ["gh", "api", "-X", "POST", _api_path(f"/statuses/{sha}")]
    argv += ["-f", f"state={payload['state']}",
             "-f", f"context={payload['context']}",
             "-f", f"description={payload['description']}"]
    if target_url:
        argv += ["-f", f"target_url={target_url}"]
    rc, out, err = _run_gh(argv)
    return "" if rc == 0 else _one_line(err or out or f"gh exited {rc}")


DISPATCH_EVENT = "beacon-review-gate"
_MARK_WAIT_SECONDS = 90
_MARK_POLL_SECONDS = 3


def _one_line(text):
    return " ".join(str(text).split())[:300]


def _request_mark(sha, payload):
    argv = ["gh", "api", "-X", "POST", _api_path("/dispatches"),
            "-f", f"event_type={DISPATCH_EVENT}",
            "-f", f"client_payload[pr]={payload['pr']}",
            "-f", f"client_payload[sha]={sha}",
            "-f", f"client_payload[description]={payload['description']}"]
    rc, out, err = _run_gh(argv)
    if rc != 0:
        return f"Actions への合図も送れませんでした: {_one_line(err or out)}"
    deadline = time.monotonic() + _MARK_WAIT_SECONDS
    while time.monotonic() < deadline:
        time.sleep(_MARK_POLL_SECONDS)
        if _mark_state(sha) == "success":
            return ""
    return (f"Actions に合図を送りましたが、{_MARK_WAIT_SECONDS} 秒待っても印が付きません。"
            f"GitHub の Actions の画面で「Review gate」の実行を確かめてください。実行が無いか "
            f"skipped なら、既定のブランチの review-gate.yml に apply-request が無いか、リポジトリの変数 "
            f"BEACON_REVIEW_GATE_CI が 1 ではありません")


def _mark_state(sha):
    try:
        return gh_port.commit_status(os.environ.get("GITHUB_REPOSITORY", "").strip(), sha, GATE_CONTEXT)
    except (RuntimeError, ValueError, OSError, subprocess.SubprocessError):
        return ""


def _not_reviewed(pr, sha):
    import commands_shared
    repo = os.environ.get("GITHUB_REPOSITORY", "").strip() or gh_port.repo_slug()
    return commands_shared.review_gate_mark_refusal(
        commands_shared.pr_review_obligations(pr, repo, head_sha=sha))


def set_mark(state, sha, payload):
    error = _post_status(sha, payload)
    if not error:
        return True, "direct", ""
    if state != "success" or "403" not in error or os.environ.get("GITHUB_ACTIONS") == "true":
        return False, "direct", error
    if not payload["pr"]:
        return False, "direct", f"{error} — --pr <PR 番号> を付けると、代わりに GitHub Actions に頼めます"
    error = _not_reviewed(payload["pr"], sha)
    if error:
        return False, "actions", error
    error = _request_mark(sha, payload)
    return not error, "actions", error


def apply_request(request):
    pr, sha = str(request.get("pr") or ""), str(request.get("sha") or "")
    if not re.fullmatch(r"[0-9]+", pr) or not re.fullmatch(r"[0-9a-f]{40}", sha):
        return f"合図の形が違います (pr={pr[:20]!r}, sha={sha[:50]!r})"
    rc, out, err = _run_gh(["gh", "api", _api_path(f"/pulls/{pr}")])
    if rc != 0:
        return f"PR #{pr} を読めませんでした: {_one_line(err)}"
    pull = json.loads(out)
    head = (pull.get("head") or {}).get("sha")
    if pull.get("state") != "open":
        return f"PR #{pr} は開いていません ({pull.get('state')})。印は要りません"
    if head != sha:
        return (f"PR #{pr} の先頭は {str(head)[:12]} で、頼まれた {sha[:12]} と違います。レビューしていない版には印を付けません")
    payload = status_payload("success", pr=pr, description=_one_line(request.get("description") or ""))
    return _post_status(sha, payload, target_url=os.environ.get("GATE_RUN_URL", ""))


def _run_gh(argv, stdin=None, timeout=30):
    try:
        proc = subprocess.run(argv, capture_output=True, text=True,
                              input=stdin, timeout=timeout)
        return proc.returncode, proc.stdout, proc.stderr
    except (OSError, subprocess.SubprocessError) as exc:
        return 1, "", str(exc)


def _api_path(suffix):
    repo = os.environ.get("GITHUB_REPOSITORY", "").strip()
    return (f"/repos/{repo}{suffix}" if repo
            else f"repos/{{owner}}/{{repo}}{suffix}")


def _extract_contexts(required_status_checks):
    if not isinstance(required_status_checks, dict):
        return []
    ctx = required_status_checks.get("contexts")
    if ctx is None:
        ctx = [c.get("context") for c in (required_status_checks.get("checks") or [])
               if isinstance(c, dict)]
    return [c for c in (ctx or []) if c]


def gate_status(branch="main"):
    rc, out, _ = _run_gh(["gh", "variable", "get", "BEACON_REVIEW_GATE_CI"])
    var_val = out.strip() if rc == 0 else None
    rc, out, _ = _run_gh(
        ["gh", "api", _api_path(f"/branches/{branch}/protection/required_status_checks")])
    if rc == 0:
        protected = True
        try:
            contexts = _extract_contexts(json.loads(out))
        except (ValueError, TypeError):
            contexts = []
    else:
        protected = False
        contexts = []
    gate_required = GATE_CONTEXT in contexts
    return {
        "branch": branch,
        "variable_BEACON_REVIEW_GATE_CI": var_val,
        "branch_protected": protected,
        "required_checks": contexts,
        "gate_required": gate_required,
        "active": var_val == "1" and gate_required,
    }


def _protection_put_payload(*, contexts, enforce_admins, require_pr_reviews):
    return {
        "required_status_checks": {"strict": False,
                                    "contexts": sorted(set(contexts))},
        "enforce_admins": bool(enforce_admins),
        "required_pull_request_reviews": (
            {"required_approving_review_count": int(require_pr_reviews)}
            if require_pr_reviews else None),
        "restrictions": None,
    }


def build_activate_plan(status, *, branch="main", enforce_admins=False,
                        require_pr_reviews=0):
    plan = []
    if status.get("variable_BEACON_REVIEW_GATE_CI") != "1":
        plan.append({
            "label": "set repo variable BEACON_REVIEW_GATE_CI=1",
            "argv": ["gh", "variable", "set", "BEACON_REVIEW_GATE_CI",
                     "--body", "1"],
        })
    if not status.get("gate_required"):
        if status.get("branch_protected"):
            merged = sorted(set(status.get("required_checks") or []) | {GATE_CONTEXT})
            plan.append({
                "label": f"add '{GATE_CONTEXT}' to existing branch protection",
                "argv": ["gh", "api", "--method", "PATCH",
                         _api_path(f"/branches/{branch}/protection/required_status_checks"),
                         "--input", "-"],
                "stdin": json.dumps({"contexts": merged}),
            })
        else:
            payload = _protection_put_payload(
                contexts=[GATE_CONTEXT], enforce_admins=enforce_admins,
                require_pr_reviews=require_pr_reviews)
            plan.append({
                "label": f"create branch protection on '{branch}' "
                         f"requiring '{GATE_CONTEXT}'",
                "argv": ["gh", "api", "--method", "PUT",
                         _api_path(f"/branches/{branch}/protection"),
                         "--input", "-"],
                "stdin": json.dumps(payload),
            })
    return plan


def build_deactivate_plan(status, *, branch="main"):
    plan = []
    if status.get("variable_BEACON_REVIEW_GATE_CI") not in (None, "0"):
        plan.append({
            "label": "set repo variable BEACON_REVIEW_GATE_CI=0",
            "argv": ["gh", "variable", "set", "BEACON_REVIEW_GATE_CI",
                     "--body", "0"],
        })
    if status.get("gate_required"):
        remaining = sorted(c for c in (status.get("required_checks") or [])
                           if c != GATE_CONTEXT)
        plan.append({
            "label": f"remove '{GATE_CONTEXT}' from branch protection",
            "argv": ["gh", "api", "--method", "PATCH",
                     _api_path(f"/branches/{branch}/protection/required_status_checks"),
                     "--input", "-"],
            "stdin": json.dumps({"contexts": remaining}),
        })
    return plan


def _execute_plan(plan, *, dry_run):
    results = []
    for step in plan:
        if dry_run:
            results.append({**{k: step[k] for k in ("label", "argv")},
                            "dry_run": True})
            continue
        rc, out, err = _run_gh(step["argv"], stdin=step.get("stdin"))
        ok = rc == 0
        results.append({"label": step["label"], "ok": ok,
                        "error": (err or "").strip()[:200] if not ok else ""})
        if not ok:
            break
    return results


def main(argv=None):
    ap = argparse.ArgumentParser(prog="review-gate-ci.py")
    sub = ap.add_subparsers(dest="cmd", required=True)
    p_plan = sub.add_parser("plan")
    p_plan.add_argument("--pr", default="")
    p_plan.add_argument("--state", default="pending")
    p_set = sub.add_parser("set")
    p_set.add_argument("--state", required=True)
    p_set.add_argument("--sha", required=True)
    p_set.add_argument("--pr", default="")
    p_set.add_argument("--desc", default="")
    sub.add_parser("apply-request")
    p_status = sub.add_parser("status")
    p_status.add_argument("--branch", default="main")
    p_activate = sub.add_parser("activate")
    p_activate.add_argument("--branch", default="main")
    p_activate.add_argument("--enforce-admins", dest="enforce_admins",
                            action="store_true")
    p_activate.add_argument("--require-pr-reviews", dest="require_pr_reviews",
                            type=int, default=0)
    p_activate.add_argument("--dry-run", dest="dry_run", action="store_true")
    p_deactivate = sub.add_parser("deactivate")
    p_deactivate.add_argument("--branch", default="main")
    p_deactivate.add_argument("--dry-run", dest="dry_run", action="store_true")
    args = ap.parse_args(argv)

    if args.cmd == "plan":
        print(json.dumps(status_payload(args.state, pr=args.pr), ensure_ascii=False))
        return 0
    if args.cmd == "set":
        payload = status_payload(args.state, pr=args.pr, description=args.desc)
        ok, via, error = set_mark(args.state, args.sha, payload)
        print(json.dumps({**payload, "posted": ok, "via": via}, ensure_ascii=False))
        if error:
            print(error, file=sys.stderr)
        return 0 if ok else 1
    if args.cmd == "apply-request":
        error = apply_request(json.loads(os.environ.get("GATE_REQUEST") or "{}"))
        if error:
            print(error, file=sys.stderr)
        return 1 if error else 0
    if args.cmd == "status":
        print(json.dumps(gate_status(args.branch), ensure_ascii=False))
        return 0
    if args.cmd == "activate":
        st = gate_status(args.branch)
        plan = build_activate_plan(
            st, branch=args.branch, enforce_admins=args.enforce_admins,
            require_pr_reviews=args.require_pr_reviews)
        if not plan:
            print(json.dumps({"already_active": True, **st}, ensure_ascii=False))
            return 0
        results = _execute_plan(plan, dry_run=args.dry_run)
        after = st if args.dry_run else gate_status(args.branch)
        ok = args.dry_run or all(r.get("ok") for r in results)
        print(json.dumps({"steps": results, "status": after}, ensure_ascii=False))
        return 0 if ok else 1
    if args.cmd == "deactivate":
        st = gate_status(args.branch)
        plan = build_deactivate_plan(st, branch=args.branch)
        if not plan:
            print(json.dumps({"already_inactive": True, **st}, ensure_ascii=False))
            return 0
        results = _execute_plan(plan, dry_run=args.dry_run)
        after = st if args.dry_run else gate_status(args.branch)
        ok = args.dry_run or all(r.get("ok") for r in results)
        print(json.dumps({"steps": results, "status": after}, ensure_ascii=False))
        return 0 if ok else 1
    return 2


if __name__ == "__main__":
    sys.exit(main())
