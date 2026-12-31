import subprocess
from typing import Optional

_FINDING_PREFIX = "finding:"
_NO_FINDINGS = "findings:none"
_DECISION_LIMIT = 200

FOLLOWUP_CONTRACT = (
    "これは 2 回目以降のレビューです。artifact は、前回レビューした版 (previous_sha) からの"
    "差分だけです。見るのは次の 2 つだけにしてください。"
    "(1) previous_findings のうち accepted の指摘が直っているか。直っていなければ、もう一度 "
    "findings に挙げる。(2) この差分で新しく壊れたところ。"
    "declined と deferred の指摘は、人が決めたことなので挙げ直さない。"
    "差分に無い部分の問題は、見つけても挙げない。"
)


def finding_evidence(adjudications: list, *, no_findings: bool = False) -> list:
    out = [_NO_FINDINGS] if no_findings else []
    for item in adjudications or []:
        if not isinstance(item, dict):
            continue
        finding = " ".join(str(item.get("finding") or "").split())
        disposition = str(item.get("disposition") or "").strip()
        if finding:
            out.append(f"{_FINDING_PREFIX}{disposition}:{finding}")
    return out


def _tagged(evidence: list, tag: str) -> str:
    return next((e[len(tag):] for e in evidence if e.startswith(tag)), "")


def latest_review(decisions: list, *, review_type: str, pr: str, pr_repo: str) -> Optional[dict]:
    wanted = {f"review:{review_type}", f"pr:{pr}", f"repo:{pr_repo}"}
    matches = [d for d in decisions or []
               if wanted <= set(d.get("evidence") or []) and _tagged(d["evidence"], "sha:")]
    if not matches:
        return None
    last = max(matches, key=lambda d: str(d.get("created_at") or ""))
    findings = []
    for entry in last["evidence"]:
        if entry.startswith(_FINDING_PREFIX):
            disposition, _, text = entry[len(_FINDING_PREFIX):].partition(":")
            findings.append({"finding": text, "disposition": disposition})
    return {"previous_sha": _tagged(last["evidence"], "sha:"),
            "previous_findings": findings,
            "findings_known": bool(findings) or _NO_FINDINGS in last["evidence"]}


def fetch_latest_review(*, review_type: str, pr: str, pr_repo: str) -> Optional[dict]:
    from commands_shared import _get_api_client, _is_cloud_mode
    if not _is_cloud_mode() or not pr_repo:
        return None
    client, config = _get_api_client()
    result = client.list_decisions(config["project_id"], kind="review-adjudication", limit=_DECISION_LIMIT)
    return latest_review(result.get("decisions") or [], review_type=review_type, pr=pr, pr_repo=pr_repo)


def carried_findings(*, review_type: str, pr: str, pr_repo: str, head_sha: str, base_sha: str,
                     run_diff) -> dict:
    previous = fetch_latest_review(review_type=review_type, pr=pr, pr_repo=pr_repo)
    if not previous:
        raise ValueError("この PR の、この種別の前回のレビューの記録がありません")
    if previous["previous_sha"] == head_sha:
        return {"already_recorded": True, "evidence": [],
                "message": "この版は、この種別で記録済みです。judge は要りません。"}
    argv, reason = followup_diff_argv(
        previous_sha=previous["previous_sha"], head_sha=head_sha, base_sha=base_sha)
    if not argv:
        raise ValueError(reason)
    diff, _dropped, error = run_diff(argv, tolerate_failure=True)
    if error:
        raise ValueError(f"前回の版との差分を取れません ({error})")
    if diff.strip():
        raise ValueError("前回レビューした版から、PR に変更があります")
    findings = previous["previous_findings"]
    evidence = finding_evidence(findings, no_findings=previous["findings_known"] and not findings)
    message = (f"PR に変更が無いので judge を起動せず、前回の指摘 {len(findings)} 件と採否を引き継ぎました。"
               if previous["findings_known"] else
               "PR に変更が無いので judge を起動していません。前回の指摘の中身は記録に無く、引き継げませんでした "
               "(0 件という意味ではありません)。")
    return {"already_recorded": False, "evidence": evidence, "message": message}


def adjudication_error(adjudications: list) -> str:
    from commands_shared import ADJUDICATION_DISPOSITIONS
    if not adjudications:
        return "指摘の中身がありません"
    for number, item in enumerate(adjudications, 1):
        if not isinstance(item, dict) or not str(item.get("finding") or "").strip():
            return f"{number} 件目に finding (どこで何が起きるか) がありません"
        if item.get("disposition") not in ADJUDICATION_DISPOSITIONS:
            return (f"{number} 件目の disposition が {item.get('disposition')!r} です "
                    f"({' / '.join(ADJUDICATION_DISPOSITIONS)} のどれかにしてください)")
    return ""


def _git(*args: str) -> subprocess.CompletedProcess:
    return subprocess.run(["git", *args], capture_output=True, text=True, timeout=60)


def _has_commit(sha: str) -> bool:
    return _git("cat-file", "-e", f"{sha}^{{commit}}").returncode == 0


def followup_diff_argv(*, previous_sha: str, head_sha: str, base_sha: str) -> tuple:
    if not head_sha:
        return None, "いまの版が分かりません"
    if previous_sha == head_sha:
        return None, "前回と同じ版です"
    missing = [s for s in (previous_sha, head_sha, base_sha) if not _has_commit(s)]
    if missing:
        _git("fetch", "--quiet", "--no-tags", "origin", *missing)
    if not all(_has_commit(s) for s in (previous_sha, head_sha, base_sha)):
        return None, "前回の版、いまの版、取り込み先のどれかを手元の git に取れません"
    if _git("merge-base", "--is-ancestor", previous_sha, head_sha).returncode != 0:
        return None, "前回の版が、いまの版の履歴にありません (履歴が書き換えられています)"
    fork_point = _git("merge-base", base_sha, head_sha).stdout.strip()
    if not fork_point:
        return None, "取り込み先との分岐点が分かりません"
    merged = _git("merge-tree", "--write-tree", previous_sha, fork_point)
    tree = merged.stdout.split("\n", 1)[0].strip()
    if merged.returncode not in (0, 1) or not tree:
        return None, f"前回の版に取り込み先の変更を重ねられません ({merged.stderr.strip()[:200]})"
    return ["git", "diff", tree, head_sha], ""
