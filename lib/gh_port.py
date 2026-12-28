#!/usr/bin/env python3
"""gh_port.py — the GitHub forge port (ms-142 e-5527, spine §5 hexagonal split).

Part of the C10 thin-action decomposition. A thin-action verb (issue import,
pr create, …) used to braid three concerns in one function: record (L2 ledger
append), the business decision (L3), and the outward tool call (adapter = the
`gh` subprocess). This module is the *port* for the `gh` forge — the thin
interface Beacon *declares*. Beacon owns the declaration; the concrete adapter
(here a subprocess shell-out to the `gh` CLI) is swappable via ``set_adapter``
for tests (a fake) or a future MCP adapter.

§5 (line 142): "Beacon's responsibility = declare / verify / record, not *do*
the outward effect." So handlers call ``gh_port.issue_view(...)`` and drop the
result into ``core.issue_import`` (the record); the subprocess lives behind the
port, never inside the L3 handler.

The port grows one thin-action vine at a time (e-5527 strangler order:
issue → … → pr). Issue read verbs land first; pr verbs join when cmd_pr is
split.
"""
from __future__ import annotations

import argparse
import json
import re
import subprocess
import sys
import time
from typing import Protocol


class GhAdapter(Protocol):
    """The gh forge interface Beacon declares. Implementations shell out to
    `gh`, call an MCP server, or return canned data in tests."""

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


# --- GraphQL が使えない環境 (クラウドの Claude Code など) ------------------
#
# ``gh pr view`` / ``gh pr merge`` は中で GitHub の GraphQL を使う。REST だけを通す中継の
# 後ろでは HTTP 403 で断られ、独立レビューの関門が「head を確かめられない」で閉じたままに
# なり、レビュー済みの PR も取り込めない。**断りの理由が GraphQL のときだけ**、同じことを
# REST (``gh api``) で行う。ほかの失敗 (認証・権限・head が動いた等) は言い換えない。
#
# **REST に替わるのは、このファイルの PR と Issue の口と、``run`` で渡される ``gh pr create`` (e-7606) だけ。**
# ほかの gh の呼び出し (``run`` で渡される別のコマンドや、ここを通らない直の gh) は断られたままになる。

# **「graphql」の語だけで見分けない。** gh は権限・SSO・回数制限の 403 にも、頼んだ先の URL
# (https://api.github.com/graphql) を付けるので、別の理由の断りまで言い換えてしまう。
# 断りの書き出しは gh の副コマンドで違う (``pr view`` は "HTTP 403: …"、``pr merge`` は
# "non-200 OK status code: 403 Forbidden body: …"。2026-12-25 に実物で確かめた) ので、書き出しには頼らない。
_GRAPHQL_REFUSED = re.compile(r"\b403\b[^\n]*\bGraphQL is not available\b", re.IGNORECASE)


def _graphql_refused(result) -> bool:
    return result.returncode != 0 and bool(_GRAPHQL_REFUSED.search(result.stderr or ""))


#: ``gh pr merge`` が ``--admin`` なしで取り込む状態。unstable は、必須でない試験だけが通っていない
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
    """取り込まずに返す結果。**理由は 1 行にする** — 呼び手 (cmd_pr) は最後の 1 行だけを人に見せる。"""
    return subprocess.CompletedProcess(argv, 1, "", " ".join(why.split()))


def _rest_pull(number: str, repo: str) -> str:
    """PR 1 件の REST のパス。repo が空なら、gh がいまの作業フォルダのリポジトリを埋める
    (``gh pr view`` に --repo を渡さないときと同じ)。"""
    return f"repos/{repo or '{owner}/{repo}'}/pulls/{number}"


#: ``pr_head`` が返す鍵。足すときは REST の経路の組み立てにも足す (一致は試験が確かめる)
PR_HEAD_FIELDS = ("headRefOid", "state", "url")


#: REST の 1 ページの件数 (GitHub の上限)
_REST_PAGE = 100


def _rest_list(path: str, limit: int, keep=lambda row: True, repo: str = "") -> list:
    """リポジトリ (空なら、いまの作業フォルダのもの) の一覧を、REST で ``limit`` 件まで読む。

    **途中のページで失敗したら、読めた分だけを返さずに失敗する。** 欠けた一覧を返すと、呼び手は
    載っていないものを「GitHub に無い」と読む。``gh api --paginate`` に任せないのは、中継によっては
    1 ページ目で黙って止まるため。"""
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
    # 一覧の REST には merged が無い。取り込み済みかは merged_at で分かる
    return {"number": row.get("number"), "title": row.get("title") or "", "url": row.get("html_url") or "",
            "state": "MERGED" if row.get("merged_at") else str(row.get("state") or "").upper(),
            "mergedAt": row.get("merged_at"),
            "headRefOid": (row.get("head") or {}).get("sha") or "",
            "author": {"login": (row.get("user") or {}).get("login") or ""}}


#: Issue / PR の一覧が返す鍵。足すときは REST の組み立て (上の 2 つ) にも足す (一致は試験が確かめる)
ISSUE_FIELDS = ("number", "title", "body", "url", "labels", "state")
PR_LIST_FIELDS = ("number", "title", "url", "state", "mergedAt", "headRefOid", "author")
_ISSUE_LIMIT = 200
_OPEN_PR_LIMIT = 200
# limit は 100 では足りない。突合の対象は beacon に記録された全 PR で、このリポジトリは既に 780 件を
# 超えている。100 件 (= 最新のみ) だと窓の外になった記録が「GitHub に無い」と誤報される (実測 2026-10-07:
# 562 件が偽警報、ms-166 e-6871)。窓が足りない場合の扱いは plan_pr_sync 側が fetched_floor で表現する
# ので、ここは「十分広く取る」だけを担う。
_ALL_PR_LIMIT = 1000


_PR_REF = re.compile(r"(?:https?://[^/]+/([^/]+/[^/]+)/pull/)?(\d+)/?")
#: GitHub が 1 つの PR について返すコミットの上限
_PR_COMMIT_LIMIT = 250


def _pr_ref(ref: str) -> tuple:
    """PR の指定 (URL か番号) を ``(リポジトリ, 番号)`` に分ける。番号だけならリポジトリは空。"""
    m = _PR_REF.fullmatch(str(ref).strip())
    if not m:
        raise RuntimeError(f"PR の URL か番号として読めません: {ref!r}")
    return m.group(1) or "", m.group(2)


class _PrCreateArgs(argparse.ArgumentParser):
    def error(self, message):
        raise ValueError(message)


def _pr_create_args(flags: list) -> argparse.Namespace:
    """``gh pr create`` の旗のうち、REST で同じことができるものを読む。**ほかの旗は無視せずに断る**
    (``--reviewer`` を黙って落とすと、頼んだつもりのレビューが始まらない)。"""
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
    """``--body-file -`` (``-F -``、``--body-file=-``) が付いているか。"""
    return any(flag in ("--body-file=-", "-F-") or (flag in ("--body-file", "-F") and value == "-")
               for flag, value in zip(argv, [*argv[1:], ""]))


class SubprocessGhAdapter:
    """Default adapter: shells out to the `gh` CLI. Moved verbatim from
    cmd_issue._gh_issue_fetch / _gh_issues_list (behavior unchanged)."""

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
            # REST の Issue の一覧には PR も混ざる
            return [_issue_from_rest(row) for row in _rest_list(
                f"issues?state={state}", _ISSUE_LIMIT, keep=lambda row: not row.get("pull_request"))]
        if result.returncode != 0:
            raise RuntimeError(result.stderr.strip() or "gh issue list failed")
        return json.loads(result.stdout)

    def pr_view(self, url: str) -> dict:
        result = subprocess.run(
            # url も聞く: gh は URL でも裸の番号でも受けるので、番号で呼ばれたとき
            # 「どのリポジトリの何番か」を知っているのは gh だけ。これを聞かないと
            # 呼び出し側がリポジトリ名を推測するしかなくなる (ms-166 e-6871)。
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
        # REST は取り込み済みの PR も state=closed と返す。GraphQL と同じ 3 つに分ける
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
        # **REST の取り込みは、必須の試験やレビューが揃っていなくても、管理者の鍵なら通る。** ``gh pr merge`` は
        # ``--admin`` を付けないかぎり先に断るので、同じ確かめをここでする
        state, error = self._mergeable_state(number, repo)
        if error:
            # 聞けなかっただけのときに「揃っていない」と言うと、CI や承認を調べに行かせてしまう
            return _not_merged(argv, f"取り込める状態かを GitHub に確かめられませんでした。打ち直してください: {error}")
        if state not in _MERGEABLE:
            return _not_merged(argv, (f"GitHub の側で取り込める状態になっていません (mergeable_state={state})。"
                                      f"{_NOT_MERGEABLE.get(state, 'PR の画面で、足りない条件を確かめてください')}"))
        return subprocess.run(
            ["gh", "api", "-X", "PUT", _rest_pull(number, repo) + "/merge",
             "-f", "merge_method=merge", "-f", f"sha={sha}"], capture_output=True, text=True)

    def _mergeable_state(self, number: str, repo: str) -> tuple:
        """``(GitHub が見た、取り込めるかの状態, 聞けなかった理由)``。どちらか片方だけが入る。GitHub は聞かれてから計算するので、出るまで少し待って聞き直す。"""
        for wait in (*_MERGEABLE_WAITS, None):
            got = subprocess.run(["gh", "api", _rest_pull(number, repo)],
                                 capture_output=True, text=True, timeout=30)
            if got.returncode != 0:
                return "", got.stderr.strip()[:200] or f"gh api が {got.returncode} で終わりました"
            state = str(json.loads(got.stdout).get("mergeable_state") or "unknown")
            if state != "unknown" or wait is None:
                return state, ""
            time.sleep(wait)
        return "unknown", ""                                       # pragma: no cover - 上の輪が必ず返す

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
        """Execute a prepared gh argv (e.g. a fully-built `gh pr create …`).
        The caller owns the argv (incl. user-forwarded flags); the port owns
        only the outward execution. Captures stdout/stderr as text.

        Exception: ``gh pr create`` refused for GraphQL is redone over REST, which
        accepts only the flags in ``_pr_create_args``. A flag added by the caller
        must be added there too, or it fails in cloud sessions only."""
        if argv[:3] != ["gh", "pr", "create"]:
            return subprocess.run(argv, capture_output=True, text=True)
        # 標準入力は 1 回しか読めない。gh に読ませてから REST に替えると、本文が空の PR ができる
        piped = sys.stdin.read() if _body_from_stdin(argv) else None
        result = subprocess.run(argv, capture_output=True, text=True, input=piped)
        return self._pr_create_by_rest(argv, piped) if _graphql_refused(result) else result

    def _pr_create_by_rest(self, argv: list, piped: str = None) -> subprocess.CompletedProcess:
        """PR を REST で作る。成功したら ``gh pr create`` と同じく、stdout は PR の URL。"""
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
            # push していないブランチ・既に在る PR などの理由は、stdout の応答に入る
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
    """L4 wiring / tests: swap the concrete adapter behind the port."""
    global _adapter
    _adapter = adapter


def get_adapter() -> GhAdapter:
    return _adapter


# --- port surface: the thin IF Beacon declares ----------------------------

def issue_view(number: int) -> dict:
    """Fetch a single GitHub issue. Returns gh's JSON dict, raises RuntimeError."""
    return _adapter.issue_view(number)


def issue_list(state: str = "open") -> list:
    """List GitHub issues in ``state``. Returns a list of dicts, raises RuntimeError."""
    return _adapter.issue_list(state)


def pr_view(url: str) -> dict:
    """Fetch a PR's title/body/commits. Returns gh's JSON dict, raises on failure."""
    return _adapter.pr_view(url)


def pr_head(ref: str, repo: str = "") -> dict:
    """PR の **いまの head sha と状態** を返す (ms-119 e-6859)。
    ``{"headRefOid", "state", "url"}``、失敗したら RuntimeError。

    独立レビューの関門が「現在の差分に対して実施済みか」を問うために要る。
    ``pr_view`` と分けてあるのは、あちらが title/body/commits を重く取るのに
    対してここは関門が毎回聞く軽い問い (sha と状態の 2 つ) だから。
    ``state`` も同じ呼び出しで返すのが要点 —— merge / close 済みの PR に
    ひっかかる義務は無いので、関門が 2 回問い合わせずに済む。
    """
    return _adapter.pr_head(ref, repo)


def pr_base_head(number: str, repo: str = "") -> tuple:
    """PR の ``(取り込み先の先頭, PR の先頭)`` の sha。読めなければ RuntimeError。"""
    return _adapter.pr_base_head(number, repo)


def pr_merge(number: str, repo: str, sha: str) -> subprocess.CompletedProcess:
    """PR を merge commit で取り込む。**いまの head が ``sha`` のときだけ** — 動いていれば GitHub が断る。

    ``repo`` と ``sha`` は必ず要る。repo が空だと、いまの作業フォルダの同じ番号の別の PR を取り込みうる。
    sha が空だと、レビューしていない版を取り込みうる。
    """
    if not (str(number).strip() and str(repo).strip() and str(sha).strip()):
        raise ValueError("pr_merge には PR 番号・リポジトリ・取り込む版 (sha) が全部要ります")
    return _adapter.pr_merge(str(number), repo, sha)


def pr_list_all() -> list:
    """List all PRs (the keys are PR_LIST_FIELDS). Returns list, raises on failure."""
    return _adapter.pr_list_all()


def pr_list_open() -> list:
    """List OPEN PRs (the keys are PR_LIST_FIELDS). Returns list, raises on failure."""
    return _adapter.pr_list_open()


def repo_slug() -> str:
    """いまの作業フォルダのリポジトリ (``owner/name``)。分からなければ空。"""
    return _adapter.repo_slug()


def commit_status(repo: str, sha: str, context: str) -> str:
    """commit に付いた印 ``context`` の状態。付いていなければ空。読めなければ RuntimeError。"""
    return _adapter.commit_status(repo, sha, context)


def run(argv: list) -> subprocess.CompletedProcess:
    """Execute a prepared gh argv, CAPTURING stdout/stderr as text (so the caller
    can parse e.g. the created PR URL). Returns CompletedProcess. Note: this
    captures, whereas cloud_run_port.execute() streams to the terminal — the two
    are intentionally different, hence the different names (PR #690 review)."""
    return _adapter.run(argv)
