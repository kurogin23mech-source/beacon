from __future__ import annotations

import json
import os
import re
import sys
from pathlib import Path
from typing import Optional, Tuple


_HEREDOC_OPENER_RE = re.compile(
    r"<<-?[ \t]*['\"]?([A-Za-z_][A-Za-z0-9_]*)['\"]?"
)


def _strip_heredoc_bodies(text: str) -> str:
    out_lines = []
    in_heredoc = False
    marker = ""
    for line in text.splitlines():
        if in_heredoc:
            trimmed = line.lstrip(" \t")
            if trimmed == marker:
                out_lines.append(line)
                in_heredoc = False
                marker = ""
            continue

        m = _HEREDOC_OPENER_RE.search(line)
        if m:
            marker = m.group(1)
            in_heredoc = True
            out_lines.append(line)
            continue

        out_lines.append(line)
    return "\n".join(out_lines)


_DQUOTE_RE = re.compile(r'"[^"]*"')
_SQUOTE_RE = re.compile(r"'[^']*'")


def _strip_quoted_strings(text: str) -> str:
    text = _DQUOTE_RE.sub("", text)
    text = _SQUOTE_RE.sub("", text)
    return text


def _bare_command(cmd: str) -> str:
    return _strip_quoted_strings(_strip_heredoc_bodies(cmd))


def _find_beacon_root(start: Path) -> Optional[Path]:
    try:
        cur = start.resolve()
    except OSError:
        cur = start
    while True:
        if (cur / ".beacon" / "project.json").is_file():
            return cur
        if cur.parent == cur:
            return None
        cur = cur.parent


def _resolve_command_cwd(tool_cwd: str) -> Path:
    if tool_cwd:
        if tool_cwd.startswith("~"):
            home = os.environ.get("HOME")
            if not (home and os.path.isabs(home) and os.path.isdir(home)):
                home = os.path.expanduser("~")
            tool_cwd = home + tool_cwd[1:]
        return Path(tool_cwd)
    return Path(os.getcwd())


_COMMIT_RE = re.compile(r"git commit ")
_PUSH_RE = re.compile(r"git push")
_PR_OPEN_RE = re.compile(r"beacon pr (add|create)|gh pr create", re.MULTILINE)
_TARGET_CLOSE_RE = re.compile(
    r"beacon (milestone (done|close|observe)|operation close)( |$)", re.MULTILINE
)
_DEPLOY_RES = [
    re.compile(r"gcloud run deploy|gcloud app deploy|scripts/deploy\.sh"),
    re.compile(
        r"aws s3 sync.*s3://|terraform apply|aws cloudfront create-invalidation"
    ),
    re.compile(
        r"vercel( --prod| deploy)|firebase deploy|fly deploy|flyctl deploy|netlify deploy"
    ),
    re.compile(
        r"kubectl apply|cdk deploy|serverless deploy|sls deploy|pulumi up|"
        r"eb deploy|az webapp deploy|az functionapp"
    ),
]


_PR_URL_RE = re.compile(r"https://[^ /]+/[^ /]+/[^ /]+/pull/[0-9]+")


def _pr_was_opened(payload: dict) -> bool:
    response = payload.get("tool_response")
    out = response.get("stdout") if isinstance(response, dict) else response
    return bool(_PR_URL_RE.search(out)) if isinstance(out, str) else True


def _classify(bare_cmd: str) -> Optional[Tuple[str, str, str]]:
    if _COMMIT_RE.search(bare_cmd):
        return (
            "/beacon-log",
            "BEACON: Commit detected. You MUST now run /beacon-log Skill to record this commit.",
            "",
        )
    if _PUSH_RE.search(bare_cmd):
        return (
            "/beacon-push",
            "BEACON: Push detected. You MUST now run /beacon-push Skill to record this push.",
            "",
        )
    if _PR_OPEN_RE.search(bare_cmd):
        return (
            "/beacon-review-run",
            "BEACON: PR opened. AX + maintainability review are due (文脈ゼロの独立 "
            "judge に原典+差分を渡す節目). まず 'beacon trigger check' を実行し、出てくる "
            "ax-review-due / maintainability-review-due トリガーの message から実際の "
            "PR 番号を得る (message に PR# が入っている)。次にその PR# で /beacon-review-run "
            "を 2 回、別々に実行する: (1) /beacon-review-run --type ax --pr <PR#>、続けて "
            "(2) /beacon-review-run --type maintainability --pr <PR#>。--type both は "
            "ax+philosophy を指し maintainability を含まないので使わないこと。approve/merge "
            "は両レビュー実施まで beacon pr approve でブロックされる。",
            "pr-open",
        )
    if _TARGET_CLOSE_RE.search(bare_cmd):
        return (
            "/beacon-review-run",
            "BEACON: Target close command detected (成否は未確認). 思想(philosophy) + "
            "目的達成(attainment) review may be due. まず 'beacon trigger check' を実行"
            "する。<type>-review-due トリガーが出ていれば、その message に対象 target-id が"
            "入っている。出ていれば 2 つを実行する: (1) /beacon-review-run --type "
            "philosophy --target <target-id> で思想レビュー、続けて (2) 'beacon target "
            "review-request <target-id>' で目的達成の証拠を集めて人間承認へ (SPEC 方針2: "
            "attainment verdict は人間所有)。review-due トリガーが無ければ何もしなくてよい "
            "(close 失敗 / 誤マッチ含む)。",
            "target-close",
        )
    for rx in _DEPLOY_RES:
        if rx.search(bare_cmd):
            return (
                "/beacon-deploy",
                "BEACON: Deploy detected. You MUST now run /beacon-deploy Skill to record this deployment.",
                "",
            )
    return None


def _emit(message: str, beacon_root: Path) -> None:
    payload = {
        "hookSpecificOutput": {
            "hookEventName": "PostToolUse",
            "additionalContext": f"{message} (project: {beacon_root})",
        }
    }
    sys.stdout.write(json.dumps(payload, ensure_ascii=False))


def _debug_log(decision: str, beacon_root: Optional[Path], cmd: str) -> None:
    if os.environ.get("BEACON_HOOK_DEBUG") != "1":
        return
    try:
        home = os.environ.get("HOME")
        if not (home and os.path.isabs(home) and os.path.isdir(home)):
            home = os.path.expanduser("~")
        from datetime import datetime, timezone

        log_dir = Path(home) / ".beacon"
        log_dir.mkdir(parents=True, exist_ok=True)
        ts = datetime.now(timezone.utc).strftime("%Y-%m-%dT%H:%M:%SZ")
        root = str(beacon_root) if beacon_root else "-"
        snippet = (cmd or "").replace("\n", " ")[:80]
        with (log_dir / "hook-debug.log").open("a", encoding="utf-8") as f:
            f.write(f"{ts} post-commit {decision} root={root} cmd={snippet}\n")
    except Exception:
        return


def main(argv: Optional[list] = None) -> int:
    try:
        raw = sys.stdin.read()
        try:
            payload = json.loads(raw) if raw.strip() else {}
        except json.JSONDecodeError:
            _debug_log("malformed", None, raw)
            return 0

        tool_input = payload.get("tool_input") or {}
        cmd = tool_input.get("command", "") or ""
        tool_cwd = tool_input.get("cwd", "") or ""

        cwd = _resolve_command_cwd(tool_cwd)
        beacon_root = _find_beacon_root(cwd)
        if beacon_root is None:
            _debug_log("no-root", None, cmd)
            return 0

        bare = _bare_command(cmd)
        classified = _classify(bare)
        if classified is None:
            _debug_log("no-match", beacon_root, cmd)
            return 0
        skill, message, node_id = classified
        if node_id == "pr-open" and not _pr_was_opened(payload):
            _debug_log("no-match", beacon_root, cmd)
            return 0
        _emit(message, beacon_root)
        label = f"matched:{skill}:{node_id}" if node_id else f"matched:{skill}"
        _debug_log(label, beacon_root, cmd)
        return 0
    except Exception:
        _debug_log("error", None, "")
        return 0


if __name__ == "__main__":
    raise SystemExit(main())
