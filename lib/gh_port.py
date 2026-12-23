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

import json
import re
import subprocess
from typing import Optional, Protocol


class GhAdapter(Protocol):
    """The gh forge interface Beacon declares. Implementations shell out to
    `gh`, call an MCP server, or return canned data in tests."""

    def issue_view(self, number: int) -> dict: ...

    def issue_list(self, state: str = "open") -> list: ...

    def pr_view(self, url: str) -> dict: ...

    def pr_head(self, ref: str, repo: str = "") -> dict: ...

    def pr_list_all(self) -> list: ...

    def run(self, argv: list) -> "subprocess.CompletedProcess": ...


# --- GraphQL が使えない環境 (クラウドの Claude Code など) ------------------
#
# ``gh pr view`` / ``gh pr merge`` は中で GitHub の GraphQL を使う。REST だけを通す中継の
# 後ろでは、どちらも HTTP 403 で断られ、独立レビューの関門が「head を確かめられない」で閉じた
# ままになり、レビュー済みの PR も取り込めない。**断りの理由が GraphQL のときだけ**、同じことを
# REST (``gh api``) で行う。ほかの失敗 (認証・権限・head が動いた等) は言い換えずにそのまま返す。

_GRAPHQL_REFUSED = re.compile(r"\b403\b.*graphql", re.IGNORECASE | re.DOTALL)
_PR_URL = re.compile(r"^https://github\.com/([^/]+/[^/]+)/pull/(\d+)")


def _graphql_refused(result) -> bool:
    return result.returncode != 0 and bool(_GRAPHQL_REFUSED.search(result.stderr or ""))


def _rest_pull(ref: str, repo: str) -> str:
    """PR 1 件の REST のパス。repo が空なら、gh がいまの作業フォルダのリポジトリを埋める
    (``gh pr view`` に --repo を渡さないときと同じ)。"""
    m = _PR_URL.match(str(ref))
    if m:
        repo, ref = m.group(1), m.group(2)
    if not str(ref).isdigit():
        raise RuntimeError(f"PR の番号を読めません: {ref!r}")
    return f"repos/{repo or '{owner}/{repo}'}/pulls/{ref}"


def _rest_merge(argv: list) -> Optional[list]:
    """``gh pr merge <n> --merge --match-head-commit <sha> --repo <r>`` と同じことをする REST の argv。

    **この形ちょうどのときだけ** 返す。知らない旗が 1 つでも在れば None (旗を黙って落とすと、
    頼まれていない取り込み方になる)。sha は必ず要る — 無いと、レビューしていない版を取り込みうる。
    """
    if len(argv) != 9 or argv[:3] != ["gh", "pr", "merge"] or argv[4] != "--merge" \
            or argv[5] != "--match-head-commit" or argv[7] != "--repo" or not (argv[6] and argv[8]):
        return None
    return ["gh", "api", "-X", "PUT", _rest_pull(argv[3], argv[8]) + "/merge",
            "-f", "merge_method=merge", "-f", f"sha={argv[6]}"]


class SubprocessGhAdapter:
    """Default adapter: shells out to the `gh` CLI. Moved verbatim from
    cmd_issue._gh_issue_fetch / _gh_issues_list (behavior unchanged)."""

    def issue_view(self, number: int) -> dict:
        result = subprocess.run(
            ["gh", "issue", "view", str(number),
             "--json", "number,title,body,url,labels,state"],
            capture_output=True, text=True,
        )
        if result.returncode != 0:
            raise RuntimeError(result.stderr.strip() or f"gh issue view {number} failed")
        return json.loads(result.stdout)

    def issue_list(self, state: str = "open") -> list:
        result = subprocess.run(
            ["gh", "issue", "list", "--state", state, "--limit", "200",
             "--json", "number,title,body,url,labels,state"],
            capture_output=True, text=True,
        )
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
        if result.returncode != 0:
            raise RuntimeError(result.stderr.strip() or f"gh pr view {url} failed")
        return json.loads(result.stdout)

    def pr_head(self, ref: str, repo: str = "") -> dict:
        argv = ["gh", "pr", "view", str(ref), "--json", "headRefOid,state,url"]
        if repo:
            argv += ["--repo", repo]
        result = subprocess.run(argv, capture_output=True, text=True, timeout=30)
        rest = _graphql_refused(result)
        if rest:
            result = subprocess.run(["gh", "api", _rest_pull(ref, repo)],
                                    capture_output=True, text=True, timeout=30)
        if result.returncode != 0:
            raise RuntimeError(result.stderr.strip()
                               or f"gh pr view {ref} (headRefOid) failed")
        got = json.loads(result.stdout)
        if not rest:
            return got
        # REST は取り込み済みの PR も state=closed と返す。GraphQL と同じ 3 つに分ける
        return {"headRefOid": (got.get("head") or {}).get("sha") or "",
                "state": "MERGED" if got.get("merged") else str(got.get("state") or "").upper(),
                "url": got.get("html_url") or ""}

    def pr_list_all(self) -> list:
        result = subprocess.run(
            # limit は 100 では足りない。突合の対象は beacon に記録された全 PR で、
            # このリポジトリは既に 780 件を超えている。100 件 (= 最新のみ) だと窓の外に
            # なった記録が「GitHub に無い」と誤報される (実測 2026-10-07: 562 件が
            # 偽警報、ms-166 e-6871)。窓が足りない場合の扱いは plan_pr_sync 側が
            # fetched_floor で表現するので、ここは「十分広く取る」だけを担う。
            ["gh", "pr", "list", "--state", "all", "--limit", "1000",
             "--json", "number,state,url,mergedAt,title"],
            capture_output=True, text=True, timeout=15,
        )
        if result.returncode != 0:
            raise RuntimeError(result.stderr.strip() or "gh pr list failed")
        return json.loads(result.stdout or "[]")

    def run(self, argv: list) -> subprocess.CompletedProcess:
        """Execute a prepared gh argv (e.g. a fully-built `gh pr create …`).
        The caller owns the argv (incl. user-forwarded flags); the port owns
        only the outward execution. Captures stdout/stderr as text."""
        result = subprocess.run(argv, capture_output=True, text=True)
        rest = _rest_merge(argv) if _graphql_refused(result) else None
        return subprocess.run(rest, capture_output=True, text=True) if rest else result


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


def pr_list_all() -> list:
    """List all PRs (number/state/url/mergedAt/title). Returns list, raises on failure."""
    return _adapter.pr_list_all()


def run(argv: list) -> subprocess.CompletedProcess:
    """Execute a prepared gh argv, CAPTURING stdout/stderr as text (so the caller
    can parse e.g. the created PR URL). Returns CompletedProcess. Note: this
    captures, whereas cloud_run_port.execute() streams to the terminal — the two
    are intentionally different, hence the different names (PR #690 review)."""
    return _adapter.run(argv)
