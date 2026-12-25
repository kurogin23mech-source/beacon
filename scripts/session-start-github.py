#!/usr/bin/env python3
"""GitHub の PR と Issue の見落としを session-start で知らせる (ms-67 e-7599).

以前は Skill の手順書が ``gh pr list … 2>/dev/null`` を直接叩き、AI が Beacon の記録と突き合わせていた。
GitHub の GraphQL を断る環境 (クラウドの Claude Code) では全部失敗し、しかも失敗を捨てていたので
「見落としは無い」と読めた。取得は ``gh_port`` (GraphQL が断られたら REST に替える) に、突き合わせは
ここに寄せる。

Output contract (読み取り専用。常に exit 0):
  * 見落としがあれば、種類ごとの節を空行区切りで print する。
  * **確かめられなかったら、理由つきで 1 行出す。** 黙って省かない。
  * どちらも無ければ何も print しない (= 確かめたうえで、見落としが無い)。
  * GitHub に聞かずに済ませるのは、git の remote が無いか、remote がすべて GitHub 以外の
    サービスだと URL で分かるときだけ。そのときも、Beacon の記録で分かるレビュー待ちは出す。
  * git と gh は呼ばれたフォルダで動かす。Beacon のルートへ移るのは記録を読むときだけ
    (ルートの下に別のリポジトリを置く配置があるため)。

Call sites:
  * /beacon-session-start Skill (Step 1g)
"""
from __future__ import annotations

import os
import re
import subprocess
import sys
from concurrent.futures import ThreadPoolExecutor

_HERE = os.path.dirname(os.path.abspath(__file__))
if _HERE not in sys.path:
    sys.path.insert(0, _HERE)

from _install_paths import resolve_lib_dir  # noqa: E402

sys.path.insert(0, str(resolve_lib_dir(os.path.dirname(_HERE))))

import core  # noqa: E402
import gh_port  # noqa: E402
import work_model  # noqa: E402

_ISSUES_SHOWN = 2
#: GitHub ではないと言い切れるホスト。SSH の別名や自社の GitHub はここに無いので、黙らずに理由を出す
_OTHER_FORGES = frozenset({"gitlab.com", "bitbucket.org", "codeberg.org", "dev.azure.com", "ssh.dev.azure.com"})
_HOST_RE = re.compile(r"^(?:[a-z+]+://)?(?:[^@/]+@)?([^/:]+)", re.IGNORECASE)


def _find_root() -> str:
    """Beacon プロジェクトの場所。無ければ空文字。"""
    return subprocess.run(["beacon-find-root"], capture_output=True, text=True, timeout=10).stdout.strip()


def _load_project(root: str) -> dict:
    from commands_shared import load_project_unsafe
    os.chdir(root)
    return load_project_unsafe()


def _remote_urls() -> list:
    out = subprocess.run(["git", "remote", "-v"], capture_output=True, text=True, timeout=10)
    return [line.split()[1] for line in out.stdout.splitlines() if len(line.split()) > 1]


def _uses_github(urls: list) -> bool:
    """GitHub に聞くか。**言い切れないものは聞く** (だめなら理由が出る)。"""
    hosts = [m.group(1).lower() if (m := _HOST_RE.match(url)) else "" for url in urls]
    return any(host not in _OTHER_FORGES for host in hosts)


def _ask(fetch) -> tuple:
    """``(一覧, 読めなかった理由)``。どちらか片方だけが入る。"""
    try:
        return fetch(), ""
    except FileNotFoundError:
        return None, "gh コマンドが見つかりません"
    except Exception as exc:
        return None, " ".join(str(exc).split())[:160] or type(exc).__name__


def _pr_entries(data: dict) -> list:
    return [e for ms in data.get("milestones") or []
            for e in core._iter_all_entries(ms.get("entries") or [])
            if e.get("type") == "pr"]


def pr_sections(data: dict, prs: list | None) -> list:
    """PR の節。``prs`` が None (= 確かめていない) なら、Beacon の記録だけで分かる節を返す。

    記録がどの PR を指すか、状態を進めるべきかは ``core.plan_pr_sync`` の答えを使う。案内する
    ``beacon pr sync`` が実際に動かすものと、ここに出るものを食い違わせないため。"""
    rows = {pr.get("number"): pr for pr in prs or []}
    plan = core.plan_pr_sync(data, prs or [], fetched_floor=min(rows, default=None))
    number_of = {a["entry_id"]: a["pr_number"] for a in plan if a["action"] != "duplicate"}
    entries = [(e, number_of.get(e.get("id")), core.recorded_pr_repo(e).lower()) for e in _pr_entries(data)]
    repos = {core.extract_pr_repo_from_url(pr.get("url") or "").lower() for pr in prs or []} - {""}

    unrecorded = [
        f"  - PR#{pr['number']}: {pr.get('title')} (author: {(pr.get('author') or {}).get('login') or '?'}) "
        f"→ beacon pr add {pr.get('url')} で記録できます"
        for pr in prs or [] if pr.get("state") == "OPEN"
        # 記録の側のリポジトリが分からないときは、同じ番号なら同じ PR とみなす
        and not any(number == pr["number"] and (not repo or repo in repos) for _e, number, repo in entries)]
    finished = [f"  - [{a['entry_id']}] PR#{a['pr_number']}: {rows[a['pr_number']].get('title')} — "
                f"GitHub 上では {str(rows[a['pr_number']].get('state')).lower()}"
                for a in plan if a["action"] in ("merge", "close")]

    # 「レビュー待ち」は /review の即時起動につながるので、GitHub で開いていると確かめた PR だけを出す。
    # 番号が読めない記録や GitHub に無い番号の記録も実在する (そちらは beacon pr sync が報告する)。
    # 確かめていないもの (別リポジトリ / GitHub に聞けなかった) は、消さずに別の節に出す
    waiting, unchecked = [], []
    for e, number, repo in entries:
        review = (e.get("meta") or {}).get("review_status")
        if review not in ("pending", "changes_requested") or not number or not work_model.is_open(e):
            continue
        line = f"  - [{e.get('id')}] PR#{number}: {e.get('description')} [review: {review}]"
        if prs is None or (repo and repo not in repos):
            unchecked.append(line + (f" ({repo})" if repo else ""))
        elif (rows.get(number) or {}).get("state") == "OPEN":
            waiting.append(line)
    sections = []
    if unrecorded:
        sections.append(["未記録のPR:", *unrecorded])
    if finished:
        sections.append(["クローズ/マージ済みPR（beacon未更新）:", *finished,
                         "  → beacon pr sync でまとめて更新できます (--dry-run で先に確認)"])
    if waiting:
        sections.append(["レビュー待ちのPR:", *waiting])
    if unchecked:
        sections.append(["レビュー待ちの記録（GitHub での状態は未確認）:", *unchecked])
    return sections


def issue_section(data: dict, issues: list) -> list:
    imported = core._find_imported_issue_numbers(data)
    rows = [i for i in issues if i.get("number") not in imported]
    if not rows:
        return []
    lines = ["未インポートのIssue:"]
    lines += [f"  - #{i['number']}: {i.get('title')} → beacon issue import {i['number']} で取り込めます"
              for i in rows[:_ISSUES_SHOWN]]
    if len(rows) > _ISSUES_SHOWN:
        lines.append(f"  他{len(rows) - _ISSUES_SHOWN}件: beacon issue sync で一括インポート")
    return lines


def report() -> str:
    root = _find_root()
    if not root:
        return ""
    prs = issues = None
    pr_error = issue_error = ""
    if _uses_github(_remote_urls()):
        with ThreadPoolExecutor(max_workers=2) as pool:
            asked_prs = pool.submit(_ask, gh_port.pr_list_all)
            asked_issues = pool.submit(_ask, lambda: gh_port.issue_list("open"))
            prs, pr_error = asked_prs.result()
            issues, issue_error = asked_issues.result()
    # 記録を読むとフォルダを移るので、gh が終わってから読む
    data, data_error = _ask(lambda: _load_project(root))
    if data is None:
        return f"⚠ Beacon の記録を読めず、PR と Issue の見落としを確認できませんでした: {data_error}"
    sections = pr_sections(data, prs)
    if issues is not None:
        sections.append(issue_section(data, issues))
    for what, why in (("PR", pr_error), ("Issue", issue_error)):
        if why:
            sections.append([f"⚠ GitHub の {what} を確認できませんでした (見落としが無いとは限りません): {why}"])
    return "\n\n".join("\n".join(lines) for lines in sections if lines)


def main() -> int:
    try:
        text = report()
    except Exception as exc:  # session-start を止めない。ただし黙らない
        text = f"⚠ PR と Issue の見落としを確認できませんでした: {type(exc).__name__}: {exc}"
    if text:
        print(text)
    return 0


if __name__ == "__main__":
    sys.exit(main())
