from __future__ import annotations

import os
import subprocess
from dataclasses import dataclass, field
from typing import Optional


def _git(*args: str, cwd: Optional[str] = None,
         check: bool = False) -> subprocess.CompletedProcess:
    return subprocess.run(
        ["git", *args],
        cwd=cwd,
        capture_output=True,
        text=True,
        check=check,
    )


@dataclass
class RepoState:
    working_tree_dirty: bool = False
    working_tree_files: list[str] = field(default_factory=list)
    local_commits_ahead: int = 0
    upstream_branch: str = ""
    head_hash: str = ""
    branch: str = ""


def inspect_repo_state(cwd: Optional[str] = None) -> RepoState:
    state = RepoState()

    r = _git("rev-parse", "--short=7", "HEAD", cwd=cwd)
    if r.returncode != 0:
        return state
    state.head_hash = r.stdout.strip()

    r = _git("rev-parse", "--abbrev-ref", "HEAD", cwd=cwd)
    branch = r.stdout.strip() if r.returncode == 0 else ""
    state.branch = branch if branch != "HEAD" else ""

    r = _git("status", "--porcelain", cwd=cwd)
    if r.returncode == 0 and r.stdout.strip():
        lines = [ln for ln in r.stdout.splitlines() if ln.strip()]
        state.working_tree_dirty = True
        for ln in lines:
            if len(ln) > 3:
                state.working_tree_files.append(ln[3:].strip())

    r = _git("rev-parse", "--abbrev-ref", "--symbolic-full-name", "@{u}",
             cwd=cwd)
    if r.returncode == 0 and r.stdout.strip():
        state.upstream_branch = r.stdout.strip()
        r = _git(
            "rev-list", "--count", f"{state.upstream_branch}..HEAD",
            cwd=cwd,
        )
        if r.returncode == 0:
            try:
                state.local_commits_ahead = int(r.stdout.strip() or "0")
            except ValueError:
                state.local_commits_ahead = 0
    else:
        r = _git("rev-list", "--count", "HEAD", cwd=cwd)
        if r.returncode == 0:
            try:
                state.local_commits_ahead = int(r.stdout.strip() or "0")
            except ValueError:
                state.local_commits_ahead = 0

    return state


DEFAULT_MAX_AUTO_COMMITS = 5


@dataclass
class RollbackPlan:
    stash_working_tree: bool = False
    reset_commits: int = 0
    pushed_warning: bool = False
    compensation_options: list[str] = field(default_factory=list)
    state: RepoState = field(default_factory=RepoState)
    reason: str = ""
    requested_commits: int = 0


def plan_rollback(
    state: RepoState,
    *,
    commits: int = 0,
    reason: str = "",
    max_auto_commits: int = DEFAULT_MAX_AUTO_COMMITS,
) -> RollbackPlan:
    plan = RollbackPlan(state=state, reason=reason)

    if state.working_tree_dirty:
        plan.stash_working_tree = True

    if commits < 0:
        commits = 0
    if commits == 0:
        if state.upstream_branch:
            target = min(state.local_commits_ahead, max_auto_commits)
        else:
            target = 0
    else:
        target = min(commits, state.local_commits_ahead, max_auto_commits)
    plan.reset_commits = target
    plan.requested_commits = commits

    if commits and commits > state.local_commits_ahead:
        plan.pushed_warning = True
        surplus = commits - state.local_commits_ahead
        plan.compensation_options.append(
            f"open a revert PR for {surplus} commit(s) past upstream "
            f"({state.upstream_branch or '(no upstream)'}): "
            "use `git revert <hash>` + `gh pr create`"
        )

    cap_overflow = (
        state.local_commits_ahead > max_auto_commits
        and (commits == 0 or commits > max_auto_commits)
    )
    if cap_overflow:
        excess = state.local_commits_ahead - max_auto_commits
        plan.compensation_options.append(
            f"{excess} additional local commit(s) beyond the auto cap "
            f"of {max_auto_commits}: re-run `beacon rollback --commits N` "
            "with a larger N if you are sure, or step through manually"
        )

    return plan


def render_report(plan: RollbackPlan) -> str:
    lines: list[str] = []
    state = plan.state

    lines.append("Beacon rollback plan")
    if plan.reason:
        lines.append(f"  reason: {plan.reason}")
    lines.append(f"  branch: {state.branch or '(detached HEAD)'}")
    lines.append(f"  HEAD:   {state.head_hash or '(no commits)'}")
    if state.upstream_branch:
        lines.append(f"  upstream: {state.upstream_branch}")
    else:
        lines.append("  upstream: (none configured)")
    lines.append(f"  local commits ahead: {state.local_commits_ahead}")
    lines.append("")

    lines.append("Auto-rollback actions (safe — no external side effects):")
    if not plan.stash_working_tree and plan.reset_commits == 0:
        lines.append("  (nothing — working tree clean and no local commits to undo)")
    if plan.stash_working_tree:
        files_preview = ", ".join(state.working_tree_files[:3])
        more = "" if len(state.working_tree_files) <= 3 else f" +{len(state.working_tree_files) - 3} more"
        lines.append(
            f"  • git stash push -u  (= save {len(state.working_tree_files)} dirty path(s): "
            f"{files_preview}{more})"
        )
    if plan.reset_commits > 0:
        lines.append(
            f"  • git reset --soft HEAD~{plan.reset_commits}  "
            f"(= undo {plan.reset_commits} local commit(s), keep changes staged)"
        )
    lines.append("")

    if plan.pushed_warning or plan.compensation_options:
        lines.append("Report-only items (need human review — NOT auto-executed):")
        if plan.pushed_warning:
            lines.append(
                "  ⚠ requested rollback extends past upstream; auto-undo would "
                "require `git push --force` which can destroy other developers' work."
            )
        for opt in plan.compensation_options:
            lines.append(f"  - {opt}")
        lines.append("")

    return "\n".join(lines).rstrip() + "\n"


@dataclass
class RollbackResult:
    stashed: bool = False
    stash_ref: str = ""
    reset_commits: int = 0
    errors: list[str] = field(default_factory=list)


def execute_rollback(
    plan: RollbackPlan,
    *,
    cwd: Optional[str] = None,
) -> RollbackResult:
    result = RollbackResult()

    if plan.stash_working_tree:
        msg = f"beacon rollback: {plan.reason or 'unspecified reason'}"
        r = _git("stash", "push", "-u", "-m", msg, cwd=cwd)
        if r.returncode != 0:
            result.errors.append(
                f"git stash failed: {r.stderr.strip() or 'unknown error'}"
            )
        else:
            result.stashed = True
            ls = _git("stash", "list", "-n", "1", cwd=cwd)
            if ls.returncode == 0 and ls.stdout.strip():
                result.stash_ref = ls.stdout.splitlines()[0].strip()

    if plan.reset_commits > 0:
        r = _git(
            "reset", "--soft", f"HEAD~{plan.reset_commits}", cwd=cwd,
        )
        if r.returncode != 0:
            result.errors.append(
                f"git reset --soft HEAD~{plan.reset_commits} failed: "
                f"{r.stderr.strip() or 'unknown error'}"
            )
        else:
            result.reset_commits = plan.reset_commits

    return result


def rollback(
    *,
    cwd: Optional[str] = None,
    commits: int = 0,
    reason: str = "",
    dry_run: bool = True,
    max_auto_commits: int = DEFAULT_MAX_AUTO_COMMITS,
) -> tuple[RollbackPlan, Optional[RollbackResult], str]:
    state = inspect_repo_state(cwd=cwd)
    plan = plan_rollback(
        state, commits=commits, reason=reason,
        max_auto_commits=max_auto_commits,
    )
    if dry_run:
        return plan, None, render_report(plan)
    result = execute_rollback(plan, cwd=cwd)
    return plan, result, render_report(plan)
