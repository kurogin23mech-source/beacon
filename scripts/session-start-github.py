#!/usr/bin/env python3
"""GitHub の PR と Issue の見落としを session-start で知らせる (ms-67 e-7599).

以前は Skill の手順書が ``gh pr list … 2>/dev/null`` を直接叩き、AI が Beacon の記録と突き合わせていた。
GitHub の GraphQL を断る環境 (クラウドの Claude Code) では全部失敗し、しかも失敗を捨てていたので
「見落としは無い」と読めた。取得は ``gh_port`` (GraphQL が断られたら REST に替える) に、突き合わせは
ここに寄せる。

Output contract (読み取り専用。常に exit 0):
  * 見落としがあれば、種類ごとの節を空行区切りで print する。
  * **確かめられなかったら、理由つきで 1 行出す。** 黙って省かない。
  * どちらも無ければ何も print しない。
  * GitHub を使っていないフォルダ (git の remote が無い / GitHub でない) では何も print しない。
    確かめる対象そのものが無いため。

Call sites:
  * /beacon-session-start Skill (Step 1g)
"""
from __future__ import annotations

import os
import subprocess
import sys
from concurrent.futures import ThreadPoolExecutor

REPO = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
sys.path.insert(0, os.path.join(REPO, "lib"))

import core  # noqa: E402
import gh_port  # noqa: E402

_TERMINAL = frozenset({"done", "cancelled", "merged", "closed"})
_ISSUES_SHOWN = 2


def _find_root() -> str:
    """Beacon プロジェクトの場所。無ければ空文字 (bin/beacon-find-root と同じ印を見る)。"""
    here = os.getcwd()
    while True:
        if any(os.path.isfile(os.path.join(here, ".beacon", mark))
               for mark in ("project.json", "cloud.json")):
            return here
        parent = os.path.dirname(here)
        if parent == here:
            return ""
        here = parent


def _load_project() -> dict:
    from commands_shared import load_project_unsafe
    return load_project_unsafe()


def _has_git_remote() -> bool:
    try:
        out = subprocess.run(["git", "remote"], capture_output=True, text=True, timeout=10)
    except Exception:
        return False
    return out.returncode == 0 and bool(out.stdout.strip())


def _ask(fetch) -> tuple:
    """``(一覧, 読めなかった理由)``。どちらか片方だけが入る。"""
    try:
        return fetch(), ""
    except FileNotFoundError:
        return None, "gh コマンドが見つかりません"
    except Exception as exc:
        return None, " ".join(str(exc).split())[:160] or type(exc).__name__


def _not_github(why: str) -> bool:
    return "known GitHub host" in why


def _pr_entries(data: dict) -> list:
    return [e for ms in data.get("milestones") or []
            for e in core._iter_all_entries(ms.get("entries") or [])
            if e.get("type") == "pr"]


def _recorded_key(entry: dict) -> tuple:
    meta = entry.get("meta") or {}
    number = meta.get("pr_number")
    if not isinstance(number, int) or number <= 0:
        number = core.identify_pr(meta.get("url") or "")[0]
    return number, core.recorded_pr_repo(entry)


def _same_pr(key: tuple, number: int, repo: str) -> bool:
    # 記録の側のリポジトリが分からないときは、同じ番号なら同じ PR とみなす
    return key[0] == number and (not key[1] or key[1].lower() == repo.lower())


def pr_sections(data: dict, prs: list | None) -> list:
    """PR の節。``prs`` が None (= 確かめられなかった) なら、Beacon の記録だけで分かる節を返す。"""
    entries = [(e, _recorded_key(e)) for e in _pr_entries(data)]
    live = [(e, key) for e, key in entries if e.get("status") not in _TERMINAL]
    unrecorded, finished, open_ids = [], [], set()
    for pr in prs or []:
        number, state = pr.get("number"), pr.get("state")
        repo = core.extract_pr_repo_from_url(pr.get("url") or "")
        if state == "OPEN":
            if not any(_same_pr(key, number, repo) for _e, key in entries):
                login = (pr.get("author") or {}).get("login") or "?"
                unrecorded.append(f"  - PR#{number}: {pr.get('title')} (author: {login}) "
                                  f"→ beacon pr add {pr.get('url')} で記録できます")
            open_ids |= {e.get("id") for e, key in live if _same_pr(key, number, repo)}
            continue
        for e, key in live:
            if _same_pr(key, number, repo):
                finished.append(f"  - [{e.get('id')}] PR#{number}: {pr.get('title')} — "
                                f"GitHub 上では {str(state).lower()}")
    # この節は /review の即時起動につながるので、GitHub で開いている PR だけを出す。終わった PR のほか、
    # 番号が読めない記録や GitHub に無い番号の記録も実在する (そちらは beacon pr sync が報告する)。
    # GitHub に聞けなかったときは絞れないので、番号が読める記録をすべて出す
    waiting = [f"  - [{e.get('id')}] PR#{key[0]}: {e.get('description')} "
               f"[review: {(e.get('meta') or {}).get('review_status')}]"
               for e, key in live
               if (e.get("meta") or {}).get("review_status") in ("pending", "changes_requested")
               and (e.get("id") in open_ids if prs is not None else key[0])]
    sections = []
    if unrecorded:
        sections.append(["未記録のPR:", *unrecorded])
    if finished:
        sections.append(["クローズ/マージ済みPR（beacon未更新）:", *finished,
                         "  → beacon pr sync でまとめて更新できます (--dry-run で先に確認)"])
    if waiting:
        sections.append(["レビュー待ちのPR:", *waiting])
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
    os.chdir(root)
    if not _has_git_remote():
        return ""
    with ThreadPoolExecutor(max_workers=2) as pool:
        asked_prs = pool.submit(_ask, gh_port.pr_list_all)
        asked_issues = pool.submit(_ask, lambda: gh_port.issue_list("open"))
        data, data_error = _ask(_load_project)
        prs, pr_error = asked_prs.result()
        issues, issue_error = asked_issues.result()
    if data is None:
        return f"⚠ Beacon の記録を読めず、PR と Issue の見落としを確認できませんでした: {data_error}"
    sections = pr_sections(data, prs)
    if issues is not None:
        sections.append(issue_section(data, issues))
    for what, why in (("PR", pr_error), ("Issue", issue_error)):
        if why and not _not_github(why):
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
