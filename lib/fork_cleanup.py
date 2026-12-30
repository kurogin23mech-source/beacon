from __future__ import annotations

import datetime
import os
from typing import Callable, NamedTuple, Optional

MERGED = "merged"
NOT_MERGED = "not-merged"
MERGE_UNKNOWN = "unknown"

CLEAN = "clean"
DIRTY = "dirty"
DIRTY_UNKNOWN = "unknown"


class GitFacts(NamedTuple):
    origin_main_found: bool
    merge_state: str
    merge_error: str
    dirty_state: str
    dirty_files: tuple
    dirty_error: str


class BackupResult(NamedTuple):
    path: str
    error: str


def evaluate(record: dict, *, force: bool, idle_threshold: float,
             facts: GitFacts,
             backup: Optional[Callable[[dict, str, int], BackupResult]] = None,
             branch: str = None) -> dict:
    if branch is None:
        branch = record.get("child_branch") or ""
    blockers: list = []
    hard_blockers: list = []

    if not branch:
        blockers.append(
            "この fork に紐づく branch 情報が読めません (fork.json の "
            "child_branch が空)。安全に取り込み確認ができないため削除しません")
    elif not facts.origin_main_found:
        blockers.append(
            "origin/main が見つかりません (git fetch 済みか、origin remote が "
            "あるかを確認してください)。取り込み確認ができないため削除しません")
    elif facts.merge_state == NOT_MERGED:
        blockers.append(
            f"branch '{branch}' はまだ origin/main に取り込まれていません "
            f"(取り込み前に消すとコミットが失われます)")
    elif facts.merge_state == MERGE_UNKNOWN:
        blockers.append(
            f"branch '{branch}' の取り込み確認に失敗しました "
            f"({facts.merge_error or 'git error'})。確認できないため削除しません")

    if facts.dirty_state == DIRTY_UNKNOWN:
        blockers.append(
            f"このフォークに未コミットの変更が残っているかを確認できませんでした "
            f"({facts.dirty_error or 'git error'})。確認できないため削除しません")
    elif facts.dirty_state == DIRTY:
        names = list(facts.dirty_files)
        shown = "、".join(names[:5]) + ("ほか" if len(names) > 5 else "")
        blockers.append(
            f"このフォークに未コミットの変更が {len(names)} 件あります ({shown})。"
            f"削除すると失われます (git の履歴に入っていないので取り込み確認では"
            f"検出できません)")

    idle = record.get("idle_seconds")
    if idle is None:
        blockers.append(
            "このフォークで作業中のセッションが居るかを判定できません "
            "(.beacon/session.json の活動記録が読めません)。"
            "『判定できない』は『空いている』ではありません")
    elif idle < idle_threshold:
        blockers.append(
            f"{idle/60:.0f} 分前まで作業されています "
            f"(セッション {record.get('own_session_id') or '(不明)'}、"
            f"作業中とみなす閾値 {idle_threshold/60:.0f} 分)。"
            f"作業中のフォークを消すと、そのセッションの足元が外れます")

    n_notes = record.get("unpromoted_notes")
    backup_path = ""
    if n_notes is None:
        hard_blockers.append(
            f"引き継ぎメモの件数を読めませんでした ({record.get('notes_path')})。"
            f"0 件と確定できないため削除しません")
    elif n_notes:
        res = (backup or _no_backup)(record, branch, n_notes)
        if res.error:
            hard_blockers.append(
                f"引き継ぎメモ {n_notes} 件の退避に失敗しました ({res.error})。"
                f"退避が取れないので削除しません (--force でも上書きできません)")
        else:
            backup_path = res.path

    return {
        "blockers": blockers,
        "hard_blockers": hard_blockers,
        "refusals": hard_blockers + ([] if force else blockers),
        "backup_path": backup_path,
    }


def _no_backup(record, branch, n_notes) -> BackupResult:
    return BackupResult("", "退避の口が配線されていません (呼び出し側の不具合)")


def collect_git_facts(repo_root: str, worktree_path: str, branch: str,
                      runner=None) -> GitFacts:
    import subprocess
    run = runner or (lambda argv, cwd: subprocess.run(
        argv, cwd=cwd, capture_output=True, text=True))

    if not branch:
        return GitFacts(False, MERGE_UNKNOWN, "", DIRTY_UNKNOWN, (), "")

    ref = run(["git", "rev-parse", "--verify", "--quiet", "origin/main"], repo_root)
    origin_found = ref.returncode == 0
    merge_state, merge_error = MERGE_UNKNOWN, ""
    if origin_found:
        m = run(["git", "merge-base", "--is-ancestor", branch, "origin/main"],
                repo_root)
        if m.returncode == 0:
            merge_state = MERGED
        elif m.returncode == 1:
            merge_state = NOT_MERGED
        else:
            merge_error = (m.stderr or "").strip() or f"git exit {m.returncode}"

    d = run(["git", "status", "--porcelain"], worktree_path)
    if d.returncode != 0:
        dirty_state, files, dirty_error = (
            DIRTY_UNKNOWN, (), (d.stderr or "").strip() or f"git exit {d.returncode}")
    else:
        files = tuple(ln[3:].strip() for ln in d.stdout.splitlines()
                      if ln[3:].strip())
        dirty_state = DIRTY if files else CLEAN
        dirty_error = ""
    return GitFacts(origin_found, merge_state, merge_error,
                    dirty_state, files, dirty_error)


def make_notes_backup(repo_root: str):
    def _backup(record, branch, n_notes) -> BackupResult:
        import shutil
        stamp = datetime.datetime.now().strftime("%Y%m%d-%H%M%S")
        safe_branch = (branch or "fork").replace("/", "-")
        backup_dir = os.path.join(repo_root, ".beacon", "fork-notes-backup")
        path = os.path.join(backup_dir, f"{safe_branch}-{stamp}.jsonl")
        try:
            os.makedirs(backup_dir, exist_ok=True)
            shutil.copyfile(record["notes_path"], path)
        except OSError as exc:
            return BackupResult("", str(exc))
        return BackupResult(path, "")
    return _backup
