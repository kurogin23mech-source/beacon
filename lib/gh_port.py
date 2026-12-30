#!/usr/bin/env python3
from __future__ import annotations

import argparse
import json
import re
import subprocess
import sys
import time
from typing import Protocol


class GhAdapter(Protocol):
    def issue_view(self, number: int) -> dict: ...

    def issue_list(self, state: str = "open") -> list: ...

    def pr_view(self, url: str) -> dict: ...

    def pr_head(self, ref: str, repo: str = "") -> dict: ...

    def pr_base_head(self, number: str, repo: str = "") -> tuple: ...

    def pr_merge(self, number: str, repo: str, sha: str) -> "subprocess.CompletedProcess": ...

    def pr_list_all(self) -> list: ...

    def pr_list_open(self) -> list: ...

    def repo_slug(self) -> str: ...

    def commit_status(self, repo: str, sha: str, context: str) -> str: ...

    def run(self, argv: list) -> "subprocess.CompletedProcess": ...


_GRAPHQL_REFUSED = re.compile(r"\b403\b[^\n]*\bGraphQL is not available\b", re.IGNORECASE)


def _graphql_refused(result) -> bool:
    return result.returncode != 0 and bool(_GRAPHQL_REFUSED.search(result.stderr or ""))


_MERGEABLE = frozenset({"clean", "unstable", "has_hooks"})
_NOT_MERGEABLE = {
    "blocked": "取り込みの条件 (必須の試験・承認・解決していない会話など) が揃っていません。PR の画面で足りないものを"
               "確かめ、揃ってから打ち直してください",
    "behind": "取り込み先より遅れています。取り込み先の最新を合わせてから打ち直してください",
    "dirty": "取り込み先とぶつかっています。直してから打ち直してください",
    "draft": "下書きの PR です。下書きを外してから打ち直してください",
    "unknown": "GitHub がまだ計算中です。少し待って打ち直してください",
}
_MERGEABLE_WAITS = (1, 2, 4)


def _not_merged(argv: list, why: str) -> subprocess.CompletedProcess:
    return subprocess.CompletedProcess(argv, 1, "", " ".join(why.split()))


def _rest_pull(number: str, repo: str) -> str:
    return f"repos/{repo or '{owner}/{repo}'}/pulls/{number}"


PR_HEAD_FIELDS = ("headRefOid", "state", "url")


_REST_PAGE = 100


def _rest_list(path: str, limit: int, keep=lambda row: True, repo: str = "") -> list:
    rows: list = []
    page = 1
    while len(rows) < limit:
        sep = "&" if "?" in path else "?"
        result = subprocess.run(
            ["gh", "api", f"repos/{repo or '{owner}/{repo}'}/{path}{sep}per_page={_REST_PAGE}&page={page}"],
            capture_output=True, text=True, timeout=30)
        if result.returncode != 0:
            raise RuntimeError(result.stderr.strip() or f"gh api {path} failed")
        got = json.loads(result.stdout or "[]")
        rows += [row for row in got if keep(row)]
        if len(got) < _REST_PAGE:
            break
        page += 1
    return rows[:limit]


def _issue_from_rest(row: dict) -> dict:
    return {"number": row.get("number"), "title": row.get("title") or "", "body": row.get("body") or "",
            "url": row.get("html_url") or "", "labels": row.get("labels") or [],
            "state": str(row.get("state") or "").upper()}


def _pr_from_rest(row: dict) -> dict:
    return {"number": row.get("number"), "title": row.get("title") or "", "url": row.get("html_url") or "",
            "state": "MERGED" if row.get("merged_at") else str(row.get("state") or "").upper(),
            "mergedAt": row.get("merged_at"),
            "headRefOid": (row.get("head") or {}).get("sha") or "",
            "author": {"login": (row.get("user") or {}).get("login") or ""}}


ISSUE_FIELDS = ("number", "title", "body", "url", "labels", "state")
PR_LIST_FIELDS = ("number", "title", "url", "state", "mergedAt", "headRefOid", "author")
_ISSUE_LIMIT = 200
_OPEN_PR_LIMIT = 200
_ALL_PR_LIMIT = 1000


_PR_REF = re.compile(r"(?:https?://[^/]+/([^/]+/[^/]+)/pull/)?(\d+)/?")
_PR_COMMIT_LIMIT = 250


def _pr_ref(ref: str) -> tuple:
    m = _PR_REF.fullmatch(str(ref).strip())
    if not m:
        raise RuntimeError(f"PR の URL か番号として読めません: {ref!r}")
    return m.group(1) or "", m.group(2)


class _PrCreateArgs(argparse.ArgumentParser):
    def error(self, message):
        raise ValueError(message)


def _pr_create_args(flags: list) -> argparse.Namespace:
    p = _PrCreateArgs(add_help=False, allow_abbrev=False)
    p.add_argument("-t", "--title")
    p.add_argument("-b", "--body")
    p.add_argument("-F", "--body-file")
    p.add_argument("-B", "--base")
    p.add_argument("-H", "--head")
    p.add_argument("-R", "--repo", default="")
    p.add_argument("-d", "--draft", action="store_true")
    args, unknown = p.parse_known_args(flags)
    if unknown:
        raise ValueError(f"この環境では使えない指定です: {' '.join(unknown)}。外して PR を作り、レビュアーは "
                         f"`gh api -X POST repos/<owner>/<repo>/pulls/<番号>/requested_reviewers "
                         f"-f 'reviewers[]=<名前>'`、ラベルは `gh api -X POST "
                         f"repos/<owner>/<repo>/issues/<番号>/labels -f 'labels[]=<名前>'` で足してください")
    if not args.title or (args.body is None and args.body_file is None):
        raise ValueError("--title と、--body か --body-file を渡してください")
    return args


def _body_from_stdin(argv: list) -> bool:
    return any(flag in ("--body-file=-", "-F-") or (flag in ("--body-file", "-F") and value == "-")
               for flag, value in zip(argv, [*argv[1:], ""]))


class SubprocessGhAdapter:
    def issue_view(self, number: int) -> dict:
        result = subprocess.run(
            ["gh", "issue", "view", str(number),
             "--json", ",".join(ISSUE_FIELDS)],
            capture_output=True, text=True,
        )
        if _graphql_refused(result):
            result = subprocess.run(["gh", "api", f"repos/{{owner}}/{{repo}}/issues/{number}"],
                                    capture_output=True, text=True, timeout=30)
            if result.returncode == 0:
                return _issue_from_rest(json.loads(result.stdout))
        if result.returncode != 0:
            raise RuntimeError(result.stderr.strip() or f"gh issue view {number} failed")
        return json.loads(result.stdout)

    def issue_list(self, state: str = "open") -> list:
        result = subprocess.run(
            ["gh", "issue", "list", "--state", state, "--limit", str(_ISSUE_LIMIT),
             "--json", ",".join(ISSUE_FIELDS)],
            capture_output=True, text=True,
        )
        if _graphql_refused(result):
            return [_issue_from_rest(row) for row in _rest_list(
                f"issues?state={state}", _ISSUE_LIMIT, keep=lambda row: not row.get("pull_request"))]
        if result.returncode != 0:
            raise RuntimeError(result.stderr.strip() or "gh issue list failed")
        return json.loads(result.stdout)

    def pr_view(self, url: str) -> dict:
        result = subprocess.run(
            ["gh", "pr", "view", url, "--json", "title,body,commits,url"],
            capture_output=True, text=True, timeout=15,
        )
        if _graphql_refused(result):
            repo, number = _pr_ref(url)
            result = subprocess.run(["gh", "api", _rest_pull(number, repo)],
                                    capture_output=True, text=True, timeout=30)
            if result.returncode == 0:
                got = json.loads(result.stdout)
                commits = _rest_list(f"pulls/{number}/commits", _PR_COMMIT_LIMIT, repo=repo)
                return {"title": got.get("title") or "", "body": got.get("body") or "",
                        "url": got.get("html_url") or "",
                        "commits": [{"oid": c.get("sha") or "",
                                     "messageHeadline": ((c.get("commit") or {}).get("message") or "").split("\n")[0]}
                                    for c in commits]}
        if result.returncode != 0:
            raise RuntimeError(result.stderr.strip() or f"gh pr view {url} failed")
        return json.loads(result.stdout)

    def pr_head(self, ref: str, repo: str = "") -> dict:
        argv = ["gh", "pr", "view", str(ref), "--json", ",".join(PR_HEAD_FIELDS)]
        if repo:
            argv += ["--repo", repo]
        result = subprocess.run(argv, capture_output=True, text=True, timeout=30)
        via_rest = _graphql_refused(result)
        if via_rest:
            if not str(ref).isdigit():
                raise RuntimeError(f"この環境では GitHub の GraphQL が使えないので、PR は番号で渡してください "
                                   f"(来たのは {ref!r})。リポジトリは --repo で渡します")
            result = subprocess.run(["gh", "api", _rest_pull(ref, repo)],
                                    capture_output=True, text=True, timeout=30)
        if result.returncode != 0:
            raise RuntimeError(result.stderr.strip()
                               or f"PR {ref} の head を読めませんでした")
        got = json.loads(result.stdout)
        if not via_rest:
            return got
        return {"headRefOid": (got.get("head") or {}).get("sha") or "",
                "state": "MERGED" if got.get("merged") else str(got.get("state") or "").upper(),
                "url": got.get("html_url") or ""}

    def pr_base_head(self, number: str, repo: str = "") -> tuple:
        argv = ["gh", "pr", "view", str(number), "--json", "baseRefOid,headRefOid"]
        result = subprocess.run(argv + (["--repo", repo] if repo else []), capture_output=True, text=True)
        if _graphql_refused(result):
            result = subprocess.run(["gh", "api", _rest_pull(number, repo), "--jq",
                                     "{baseRefOid: .base.sha, headRefOid: .head.sha}"],
                                    capture_output=True, text=True, timeout=30)
        if result.returncode != 0:
            raise RuntimeError(result.stderr.strip() or f"PR {number} の base と head を読めませんでした")
        got = json.loads(result.stdout)
        return str(got.get("baseRefOid") or ""), str(got.get("headRefOid") or "")

    def pr_merge(self, number: str, repo: str, sha: str) -> subprocess.CompletedProcess:
        argv = ["gh", "pr", "merge", str(number), "--merge", "--match-head-commit", sha, "--repo", repo]
        result = subprocess.run(argv, capture_output=True, text=True)
        if not _graphql_refused(result):
            return result
        state, error = self._mergeable_state(number, repo)
        if error:
            return _not_merged(argv, f"取り込める状態かを GitHub に確かめられませんでした。打ち直してください: {error}")
        if state not in _MERGEABLE:
            return _not_merged(argv, (f"GitHub の側で取り込める状態になっていません (mergeable_state={state})。"
                                      f"{_NOT_MERGEABLE.get(state, 'PR の画面で、足りない条件を確かめてください')}"))
        return subprocess.run(
            ["gh", "api", "-X", "PUT", _rest_pull(number, repo) + "/merge",
             "-f", "merge_method=merge", "-f", f"sha={sha}"], capture_output=True, text=True)

    def _mergeable_state(self, number: str, repo: str) -> tuple:
        for wait in (*_MERGEABLE_WAITS, None):
            got = subprocess.run(["gh", "api", _rest_pull(number, repo)],
                                 capture_output=True, text=True, timeout=30)
            if got.returncode != 0:
                return "", got.stderr.strip()[:200] or f"gh api が {got.returncode} で終わりました"
            state = str(json.loads(got.stdout).get("mergeable_state") or "unknown")
            if state != "unknown" or wait is None:
                return state, ""
            time.sleep(wait)
        return "unknown", ""

    def pr_list_all(self) -> list:
        return self._pr_list("all", _ALL_PR_LIMIT)

    def pr_list_open(self) -> list:
        return self._pr_list("open", _OPEN_PR_LIMIT)

    def _pr_list(self, state: str, limit: int) -> list:
        result = subprocess.run(
            ["gh", "pr", "list", "--state", state, "--limit", str(limit),
             "--json", ",".join(PR_LIST_FIELDS)],
            capture_output=True, text=True, timeout=30,
        )
        if _graphql_refused(result):
            return [_pr_from_rest(row) for row in _rest_list(f"pulls?state={state}", limit)]
        if result.returncode != 0:
            raise RuntimeError(result.stderr.strip() or "gh pr list failed")
        return json.loads(result.stdout or "[]")

    def run(self, argv: list) -> subprocess.CompletedProcess:
        if argv[:3] != ["gh", "pr", "create"]:
            return subprocess.run(argv, capture_output=True, text=True)
        piped = sys.stdin.read() if _body_from_stdin(argv) else None
        result = subprocess.run(argv, capture_output=True, text=True, input=piped)
        return self._pr_create_by_rest(argv, piped) if _graphql_refused(result) else result

    def _pr_create_by_rest(self, argv: list, piped: str = None) -> subprocess.CompletedProcess:
        def failed(why: str) -> subprocess.CompletedProcess:
            return subprocess.CompletedProcess(
                argv, 1, "", f"Error: GitHub の GraphQL が使えない環境なので、PR を REST で作ろうとしましたが、"
                             f"作れませんでした。{why}\n")
        try:
            args = _pr_create_args(argv[3:])
            body = args.body
            if args.body_file == "-":
                body = piped or ""
            elif args.body_file is not None:
                with open(args.body_file, encoding="utf-8") as f:
                    body = f.read()
        except (ValueError, OSError) as exc:
            return failed(str(exc))
        repo = args.repo or "{owner}/{repo}"
        head = args.head
        if not head:
            head = subprocess.run(["git", "branch", "--show-current"],
                                  capture_output=True, text=True).stdout.strip()
            if not head:
                return failed("いまのブランチが分かりません。--head を渡してください")
        base = args.base
        if not base:
            got = subprocess.run(["gh", "api", f"repos/{repo}", "--jq", ".default_branch"],
                                 capture_output=True, text=True, timeout=30)
            base = got.stdout.strip()
            if got.returncode != 0 or not base:
                return failed(f"取り込み先が分かりません。--base を渡してください: {got.stderr.strip()}")
        made = subprocess.run(
            ["gh", "api", "-X", "POST", f"repos/{repo}/pulls", "--input", "-"],
            input=json.dumps({"title": args.title, "body": body, "head": head, "base": base,
                              "draft": args.draft}),
            capture_output=True, text=True, timeout=60)
        if made.returncode != 0:
            hint = f"ブランチ {head} を push してから打ち直してください。" if '"field":"head"' in made.stdout else ""
            if "already exists" in made.stdout:
                hint = self._existing_pr_hint(repo, head)
            return failed(f"{hint}{made.stderr.strip()} {made.stdout.strip()}")
        return subprocess.CompletedProcess(argv, 0, json.loads(made.stdout)["html_url"] + "\n", "")

    def _existing_pr_hint(self, repo: str, head: str) -> str:
        try:
            for row in _rest_list("pulls?state=open", _OPEN_PR_LIMIT, repo="" if "{" in repo else repo):
                if (row.get("head") or {}).get("ref") == head.split(":")[-1]:
                    return (f"このブランチの PR はもう在ります: {row.get('html_url')}。Beacon に記録が無ければ "
                            f"`beacon pr add {row.get('html_url')} -m <ms-id> --intent \"<作るときに渡した意図>\"` で足してください。")
        except (RuntimeError, OSError, subprocess.SubprocessError):
            pass
        return ""

    def repo_slug(self) -> str:
        result = subprocess.run(["gh", "repo", "view", "--json", "nameWithOwner", "-q", ".nameWithOwner"],
                                capture_output=True, text=True)
        if _graphql_refused(result):
            result = subprocess.run(["gh", "api", "repos/{owner}/{repo}", "--jq", ".full_name"],
                                    capture_output=True, text=True, timeout=30)
        return result.stdout.strip() if result.returncode == 0 else ""

    def commit_status(self, repo: str, sha: str, context: str) -> str:
        result = subprocess.run(["gh", "api", f"repos/{repo or '{owner}/{repo}'}/commits/{sha}/status?per_page=100"],
                                capture_output=True, text=True, timeout=30)
        if result.returncode != 0:
            raise RuntimeError(result.stderr.strip() or "commit の状態を読めませんでした")
        for row in json.loads(result.stdout).get("statuses") or []:
            if row.get("context") == context:
                return str(row.get("state") or "")
        return ""


_adapter: GhAdapter = SubprocessGhAdapter()


def set_adapter(adapter: GhAdapter) -> None:
    global _adapter
    _adapter = adapter


def get_adapter() -> GhAdapter:
    return _adapter


def issue_view(number: int) -> dict:
    return _adapter.issue_view(number)


def issue_list(state: str = "open") -> list:
    return _adapter.issue_list(state)


def pr_view(url: str) -> dict:
    return _adapter.pr_view(url)


def pr_head(ref: str, repo: str = "") -> dict:
    return _adapter.pr_head(ref, repo)


def pr_base_head(number: str, repo: str = "") -> tuple:
    return _adapter.pr_base_head(number, repo)


def pr_merge(number: str, repo: str, sha: str) -> subprocess.CompletedProcess:
    if not (str(number).strip() and str(repo).strip() and str(sha).strip()):
        raise ValueError("pr_merge には PR 番号・リポジトリ・取り込む版 (sha) が全部要ります")
    return _adapter.pr_merge(str(number), repo, sha)


def pr_list_all() -> list:
    return _adapter.pr_list_all()


def pr_list_open() -> list:
    return _adapter.pr_list_open()


def repo_slug() -> str:
    return _adapter.repo_slug()


def commit_status(repo: str, sha: str, context: str) -> str:
    return _adapter.commit_status(repo, sha, context)


def run(argv: list) -> subprocess.CompletedProcess:
    return _adapter.run(argv)
