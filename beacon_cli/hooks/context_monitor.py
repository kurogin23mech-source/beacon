from __future__ import annotations

import json
import os
import re
import shutil
import subprocess
import sys
from datetime import datetime, timedelta
from pathlib import Path
from typing import Any, List, Optional, Tuple


THRESHOLDS: Tuple[int, ...] = (20, 40, 60, 80, 100)
"""Context-usage thresholds (percent) at which the hook fires."""

DEFAULT_CONTEXT_LIMIT_200K: int = 200_000
DEFAULT_CONTEXT_LIMIT_1M: int = 1_000_000
"""Model-class denominators. ``[1m]`` suffix in the model id forces 1M."""

_LEGACY_200K_RE = re.compile(r"claude-[0-3][.\-]", re.IGNORECASE)

STATE_FILE_REL = Path(".claude") / "context-usage-state.json"
"""LEGACY per-cwd state file (pre e-6588). **Neither written nor read** — it is
deleted when found; see ``_remove_legacy_state_file`` for why and for the scope
of that deletion (ms-166 e-6919).

The reasoning lives THERE and not here on purpose. This constant briefly had
three descriptions of the same rule — a comment above it, this docstring, and
the helper's docstring — and the independent review of PR #792 caught this one
still asserting the opposite ("Still WRITTEN for one release ... remove the
write once every deployed bridge reads STATE_DIR_REL"), i.e. naming as a future
task the very thing that commit had just done. One address for the rule, the
rest are pointers."""

STATE_DIR_REL = Path(".claude") / "context-usage"
"""Per-session state directory (ms-159 / e-6588).

Why a directory of ``<session_id>.json`` files and not one shared file:

* The threshold dedup key is the Claude Code ``session_id``. A single per-cwd
  file can remember only ONE session, so with two Claude sessions running in
  the same folder each Stop hook saw "session changed" and reset the other's
  notified list — the 20/40 % note request re-fired on every alternation
  (observed 2026-09-23/24). Keying the FILE by session makes that reset path
  structurally impossible: a session can only ever read and write its own
  record, so no other writer can touch its dedup state.
* A dict inside one shared file would still leave two hooks racing on one
  write (read-modify-write with no lock) — the same interleaving that caused
  the reset, just one level down. One file per writer has no shared write.
* The bridge (channel/bus-context-usage.mjs) reads this directory too and
  must pick the record of ITS OWN terminal. Each record therefore carries the
  hook's ancestor pids + ``BEACON_PARENT_PID`` (see ``_identity_fields``); the
  bridge matches its ``process.ppid`` (= the Claude Code process, a common
  ancestor of both the hook and the MCP bridge) against ``pids``.
"""

ABANDONED_AFTER_DAYS = 7
"""Age after which a sibling record is prunable without a liveness probe.

Reached whenever the pid probe cannot answer — off POSIX (where it must never
run), and ALSO on POSIX when a record carries no ``pids`` at all. The Stop hook
refreshes ``updated_at`` every turn, so this bound sits far from any live
session (ms-166 / e-6917: before this, pruning returned immediately on
non-POSIX and the folder grew forever on Windows).

The exact rule is ``_record_is_abandoned``; this note explains the number."""

DEDUP_DIR_NAME = "context-usage-dedup"
"""Folder name for the THRESHOLD DEDUP record (ms-166 / e-6917).

Two different facts were living in one file and only one of them is per-cwd:

* "what % is this terminal at" — per TERMINAL. The bridge
  (``channel/bus-context-usage.mjs``) reads it from the cwd it was started in
  to paint that terminal's badge, so it must stay at ``STATE_DIR_REL``.
* "which thresholds has this SESSION already been notified about" — per
  SESSION. Its key is the Claude Code ``session_id``, which does not change
  when the session walks into a git worktree.

Keying the dedup record by session but STORING it per cwd split the dedup
state the moment one session crossed cwds: each copy independently held
``notified_thresholds`` and re-fired every threshold (observed 2026-10-09 by a
peer session — 40 % and 60 % delivered twice, one extra note set written).
``/beacon-session-fork`` makes worktree hopping normal, so the people who use
Beacon most were the ones who hit it. The dedup record therefore lives under a
base that is the SAME for every worktree of one repository (see
``_worktree_shared_base``) and the per-cwd record keeps serving the bridge."""

_SAFE_SESSION_ID_RE = re.compile(r"[^A-Za-z0-9._-]")


def _log(msg: str) -> None:
    sys.stderr.write(f"[context-monitor] {msg}\n")


def _latest_assistant_usage(transcript_path: str) -> Tuple[Optional[dict], str]:
    try:
        with open(transcript_path, encoding="utf-8") as f:
            lines = f.readlines()
    except OSError:
        return (None, "")

    for line in reversed(lines):
        try:
            d = json.loads(line)
        except (ValueError, json.JSONDecodeError):
            continue
        msg = d.get("message") or {}
        if msg.get("role") == "assistant" and "usage" in msg:
            return (msg.get("usage") or {}, msg.get("model", "") or "")
    return (None, "")


def _resolve_context_limit(model_name: str) -> int:
    env_limit = os.environ.get("BEACON_CONTEXT_LIMIT", "").strip()
    if env_limit:
        try:
            return int(env_limit)
        except ValueError:
            pass
    if model_name and _LEGACY_200K_RE.search(model_name):
        return DEFAULT_CONTEXT_LIMIT_200K
    return DEFAULT_CONTEXT_LIMIT_1M


def _current_context_tokens(usage: dict) -> int:
    def _i(v) -> int:
        try:
            return int(v or 0)
        except (TypeError, ValueError):
            return 0

    return (
        _i(usage.get("input_tokens"))
        + _i(usage.get("cache_read_input_tokens"))
        + _i(usage.get("cache_creation_input_tokens"))
    )


def _classify_thresholds(
    percent: int, notified: List[int]
) -> Tuple[Optional[int], List[int]]:
    notified_set = set(notified)
    all_crossed = [t for t in THRESHOLDS if percent >= t]
    new = [t for t in all_crossed if t not in notified_set]
    triggered = max(new) if new else None
    return triggered, all_crossed


def _load_state(state_path: Path, current_session: str) -> Tuple[str, List[int]]:
    try:
        raw = state_path.read_text(encoding="utf-8")
        data = json.loads(raw)
    except (OSError, ValueError, json.JSONDecodeError):
        return ("", [])

    prev_session = data.get("session_id", "") or ""
    if prev_session != current_session:
        _log(f"state record belongs to {prev_session!r}, not {current_session!r} — starting fresh")
        return (prev_session, [])

    raw_thresholds = data.get("notified_thresholds")
    if isinstance(raw_thresholds, list):
        try:
            return (prev_session, sorted({int(t) for t in raw_thresholds}))
        except (TypeError, ValueError):
            return (prev_session, [])
    if isinstance(raw_thresholds, str):
        try:
            arr = json.loads(raw_thresholds)
            return (prev_session, sorted({int(t) for t in arr}))
        except (TypeError, ValueError, json.JSONDecodeError):
            return (prev_session, [])
    return (prev_session, [])


def _save_state(
    state_path: Path,
    session_id: str,
    notified: List[int],
    *,
    context_pct: Optional[int] = None,
    context_used: Optional[int] = None,
    context_limit: Optional[int] = None,
    extra: Optional[dict] = None,
) -> None:
    try:
        state_path.parent.mkdir(parents=True, exist_ok=True)
        payload = {"session_id": session_id, "notified_thresholds": sorted(set(notified))}
        if context_pct is not None:
            payload["context_pct"] = int(context_pct)
        if context_used is not None:
            payload["context_used"] = int(context_used)
        if context_limit is not None:
            payload["context_limit"] = int(context_limit)
        if extra:
            payload.update(extra)
        state_path.write_text(json.dumps(payload), encoding="utf-8")
    except OSError:
        pass


def _state_path_for(session_id: str, state_dir: Optional[Path] = None) -> Path:
    base = state_dir if state_dir is not None else Path(STATE_DIR_REL)
    safe = _SAFE_SESSION_ID_RE.sub("_", session_id)[:128] or "unknown"
    return base / f"{safe}.json"


def _worktree_shared_base(cwd: Optional[Path] = None) -> Optional[Path]:
    base_cwd = cwd if cwd is not None else Path.cwd()
    try:
        out = subprocess.run(
            ["git", "rev-parse", "--git-common-dir"],
            cwd=str(base_cwd), capture_output=True, text=True, timeout=5,
        )
    except (OSError, subprocess.SubprocessError) as exc:
        _log(f"worktree-shared base unavailable: git rev-parse failed "
             f"({type(exc).__name__}); dedup record falls back to per-cwd")
        return None
    if out.returncode != 0:
        detail = (out.stderr or "").strip().splitlines()
        _log("worktree-shared base unavailable: git rev-parse exited "
             f"{out.returncode} ({detail[0] if detail else 'no stderr'}); "
             "dedup record falls back to per-cwd")
        return None
    raw = (out.stdout or "").strip()
    if not raw:
        _log("worktree-shared base unavailable: git rev-parse returned nothing; "
             "dedup record falls back to per-cwd")
        return None
    common = Path(raw)
    if not common.is_absolute():
        common = base_cwd / common
    try:
        return common.resolve()
    except OSError:
        return None


def _dedup_path_for(
    session_id: str,
    exact_dir: Optional[Path] = None,
    *,
    cwd: Optional[Path] = None,
) -> Path:
    if exact_dir is not None:
        base = exact_dir
    else:
        shared = _worktree_shared_base(cwd)
        base = (shared / DEDUP_DIR_NAME) if shared is not None else Path(STATE_DIR_REL)
    safe = _SAFE_SESSION_ID_RE.sub("_", session_id)[:128] or "unknown"
    return base / f"{safe}.json"


def _ancestor_pids(max_depth: int = 20) -> List[int]:
    pids: List[int] = [os.getpid()]
    try:
        ppid = os.getppid()
        if ppid > 1:
            pids.append(ppid)
    except OSError:
        return pids
    pid = pids[-1]
    for _ in range(max_depth):
        try:
            result = subprocess.run(
                ["ps", "-o", "ppid=", "-p", str(pid)],
                capture_output=True, text=True, timeout=2,
            )
            ppid_str = result.stdout.strip()
            ppid = int(ppid_str) if ppid_str else 0
        except (OSError, subprocess.SubprocessError, ValueError):
            break
        if ppid <= 1 or ppid in pids:
            break
        pids.append(ppid)
        pid = ppid
    return pids


def _identity_fields() -> dict:
    fields: dict = {"pids": _ancestor_pids()}
    raw = os.environ.get("BEACON_PARENT_PID", "").strip()
    if raw.isdigit() and int(raw) > 0:
        fields["parent_pid"] = int(raw)
    return fields


def _pid_alive(pid: int) -> bool:
    try:
        os.kill(pid, 0)
        return True
    except ProcessLookupError:
        return False
    except PermissionError:
        return True
    except OSError:
        return True


def _remove_legacy_state_file(path: Path) -> None:
    try:
        path.unlink()
    except (OSError, ValueError):
        return


def _prune_stale_state_files(
    state_dir: Path, keep: Path, *, posix: Optional[bool] = None,
) -> None:
    try:
        candidates = list(state_dir.glob("*.json"))
    except OSError:
        return
    for f in candidates:
        if f == keep:
            continue
        try:
            data = json.loads(f.read_text(encoding="utf-8"))
            if not isinstance(data, dict):
                continue
            if _record_is_abandoned(data, posix=posix):
                f.unlink()
        except (OSError, ValueError, TypeError):
            continue


def _all_recorded_pids_are_dead(pids: List[Any]) -> bool:
    if os.name != "posix":
        return False
    return not any(
        _pid_alive(int(pid)) for pid in pids if isinstance(pid, int) and pid > 0
    )


def _record_is_abandoned(
    data: dict, *, posix: Optional[bool] = None,
) -> bool:
    on_posix = (os.name == "posix") if posix is None else posix
    pids = data.get("pids")
    if on_posix and isinstance(pids, list) and pids:
        return _all_recorded_pids_are_dead(pids)
    raw = data.get("updated_at")
    if not isinstance(raw, str) or not raw:
        return False
    try:
        stamped = datetime.strptime(raw, "%Y-%m-%dT%H:%M:%SZ")
    except ValueError:
        return False
    return (datetime.utcnow() - stamped) > timedelta(days=ABANDONED_AFTER_DAYS)


def _persist_state(
    session_id: str,
    notified: List[int],
    *,
    context_pct: Optional[int] = None,
    context_used: Optional[int] = None,
    context_limit: Optional[int] = None,
    state_dir: Optional[Path] = None,
    legacy_path: Optional[Path] = None,
    dedup_dir: Optional[Path] = None,
) -> None:
    own = _state_path_for(session_id, state_dir)
    extra = _identity_fields()
    extra["updated_at"] = datetime.utcnow().strftime("%Y-%m-%dT%H:%M:%SZ")
    _save_state(own, session_id, notified, context_pct=context_pct,
                context_used=context_used, context_limit=context_limit,
                extra=extra)
    _prune_stale_state_files(own.parent, keep=own)
    dedup = _dedup_path_for(
        session_id, dedup_dir if dedup_dir is not None else state_dir
    )
    if dedup != own:
        _save_state(dedup, session_id, notified, context_pct=context_pct,
                    context_used=context_used, context_limit=context_limit,
                    extra=extra)
        _prune_stale_state_files(dedup.parent, keep=dedup)
    legacy = (legacy_path if legacy_path is not None
              else ((state_dir / STATE_FILE_REL.name) if state_dir is not None
                    else Path(STATE_FILE_REL)))
    _remove_legacy_state_file(legacy)


def _which_beacon() -> Optional[str]:
    found = shutil.which("beacon")
    if found:
        return found
    import glob as _glob
    patterns = [
        os.path.expandvars(r"%APPDATA%\Python\Python*\Scripts\beacon.exe"),
        os.path.expandvars(r"%LOCALAPPDATA%\Programs\Python\Python*\Scripts\beacon.exe"),
    ]
    for pat in patterns:
        matches = _glob.glob(pat)
        if matches:
            return sorted(matches)[-1]
    return None


def _run_capture(args: List[str], timeout: float = 5.0) -> str:
    try:
        result = subprocess.run(
            args,
            capture_output=True,
            text=True,
            encoding="utf-8",
            timeout=timeout,
        )
    except (OSError, subprocess.TimeoutExpired):
        return ""
    if result.returncode != 0:
        return ""
    return result.stdout or ""


def _build_location_text(status_raw: str) -> str:
    if not status_raw.strip():
        return ""
    try:
        d = json.loads(status_raw)
    except (ValueError, json.JSONDecodeError):
        return ""
    lines: List[str] = []
    for ms in (d.get("milestones") or []):
        if ms.get("status") == "in_progress":
            lines.append(
                f"- Active MS: {ms.get('id', '?')} \"{ms.get('title', '')}\""
                f" ({ms.get('progress', 0)}% / "
                f"{ms.get('done_tasks', 0)}/{ms.get('total_tasks', 0)}タスク完了)"
            )
    for op in (d.get("operations") or []):
        if op.get("status") == "open":
            lines.append(f"- Active Operation: {op.get('id', '?')} \"{op.get('title', '')}\"")
    return "\n".join(lines)


def _build_recent_commits_text(cwd: Path) -> str:
    fallback = "（直近6時間にコミットなし）"
    try:
        result = subprocess.run(
            ["git", "log", "--since=6 hours ago", "--pretty=format:- %h: %s"],
            capture_output=True,
            text=True,
            encoding="utf-8",
            cwd=str(cwd),
            timeout=5,
        )
    except (OSError, subprocess.TimeoutExpired):
        return fallback
    if result.returncode != 0 or not result.stdout.strip():
        return fallback
    lines = result.stdout.splitlines()[:10]
    return "\n".join(lines) if lines else fallback


def _build_pending_tasks_text(beacon: Optional[str], cwd: Path) -> str:
    if not beacon:
        return "（beacon CLI 未検出）"

    status_raw = _run_capture([beacon, "status", "--json"])
    if not status_raw.strip():
        return "（beacon status 取得失敗）"
    try:
        d = json.loads(status_raw)
    except (ValueError, json.JSONDecodeError):
        return "（取得エラー: JSONDecodeError）"

    active = next(
        (ms for ms in (d.get("milestones") or []) if ms.get("status") == "in_progress"),
        None,
    )
    if not active:
        return "（active MS なし）"

    tasks_raw = _run_capture([beacon, "task", "list", "--ms", active["id"], "--json"])
    if not tasks_raw.strip():
        return "（タスク取得失敗）"
    try:
        tasks = json.loads(tasks_raw)
    except (ValueError, json.JSONDecodeError):
        return "（取得エラー: JSONDecodeError）"

    order = {"highest": 0, "high": 1, "middle": 2, "low": 3, "lowest": 4, "-": 5}
    pending: List[Tuple[str, str, str]] = []

    def _walk(entries):
        for e in entries or []:
            if e.get("type") == "task" and e.get("status") != "done":
                p = (e.get("meta") or {}).get("priority") or "-"
                desc = (e.get("description") or "")[:120]
                pending.append((p, e.get("id", ""), desc))
            _walk(e.get("entries") or [])

    _walk(tasks.get("entries") or [])
    if not pending:
        return "（未消化タスクなし）"

    pending.sort(key=lambda t: order.get(t[0], 9))
    lines = []
    for p, eid, desc in pending[:8]:
        lines.append(f"- [{p:7}] {eid}: {desc}")
    return "\n".join(lines)


def _build_note_body(
    *,
    percent: int,
    note_date: str,
    location_text: str,
    recent_commits_text: str,
    pending_tasks_text: str,
) -> str:
    loc = location_text or "（取得失敗）"
    return (
        f"## コンテキストサマリー（自動記録 {percent}% / {note_date}）\n"
        "\n"
        "### 現在地（自動取得）\n"
        f"{loc}\n"
        "\n"
        "### 直近のコミット（過去 6 時間 / 自動取得）\n"
        f"{recent_commits_text}\n"
        "\n"
        "### Active MS の未消化タスク（優先度順 / 自動取得）\n"
        f"{pending_tasks_text}\n"
    )


def _build_template_instruction(
    *,
    percent: int,
    current_context: int,
    context_limit: int,
    triggered_threshold: int,
    note_date: str,
) -> str:
    context_limit_fmt = f"{context_limit:,}"
    return (
        f"BEACON [コンテキスト {percent}% / {current_context}/{context_limit_fmt} tokens]\n"
        f"閾値 {triggered_threshold}% 到達 — session note の **意思決定追記** を依頼します。\n"
        "\n"
        "script が現在地 / 直近コミット / 未消化タスクは自動取得済 (beacon note list で確認可)。\n"
        "ただし auto-取得は **状態スナップショット** であり、引き継ぎの本質である\n"
        "『なぜそう判断したか・何を議論したか・次セッションで何をやるか』は AI が追記しないと\n"
        "ノートとしての価値が成立しません。空欄で session-end するのは避けてください。\n"
        "\n"
        "次の 3 セクションを **必ず別 note として** 追加してください:\n"
        "\n"
        f"beacon note \"## このセッションで決めたこと ({note_date})\n"
        "\n"
        "### 決定事項\n"
        "- (何を選んで何を捨てたか — 技術選定 / scope / 優先順位)\n"
        "- (設計判断 — アーキテクチャ / API 形 / データ構造)\n"
        "- (運用ルール / ガイドライン)\n"
        "\n"
        "### 議論の要点 (なぜそう判断したか)\n"
        "- (選んだ理由)\n"
        "- (代替案を退けた理由)\n"
        "- (ユーザー / 他 session からの指摘・フィードバック)\n"
        "- (想定外の発見)\n"
        "\n"
        "### 次のアクション / 残された論点\n"
        "- (次セッションで先に着手すべきこと)\n"
        "- (未解決の不確実性)\n"
        "- (post-merge で確認が必要なこと)\n"
        "\"\n"
        "\n"
        "書き方の質問:\n"
        "- このセッションで何を選んで何を捨てたか?\n"
        "- なぜその判断になったか? (代替案を退けた理由含む)\n"
        "- ユーザーから出た指摘・フィードバックは何?\n"
        "- 次セッションで先に着手すべきこと、未解決の不確実性は?\n"
        "- 自動取得の現在地・コミット・タスク一覧と同程度かそれ以上の情報量で書いてください。\n"
        "\n"
        "参考: CORE doc 'beacon-note-writing-principle' (良いノート / 悪いノートの例) を参照してください。"
    )


def _is_dry_run() -> bool:
    return os.environ.get("BEACON_CONTEXT_MONITOR_DRY_RUN", "").strip() in ("1", "true", "yes")


def main(argv: Optional[list] = None) -> int:
    try:
        return _main_impl()
    except Exception:
        return 0


def _main_impl() -> int:
    if not Path(".beacon/project.json").is_file():
        return 0

    try:
        raw = sys.stdin.read()
    except OSError:
        return 0
    if not raw.strip():
        _log("empty stdin — skipping")
        return 0
    try:
        payload = json.loads(raw)
    except (ValueError, json.JSONDecodeError):
        _log("malformed stdin JSON — skipping")
        return 0

    session_id = (payload.get("session_id") or "").strip()
    transcript_path = (payload.get("transcript_path") or "").strip()
    if not session_id or not transcript_path:
        _log("session_id or transcript_path not found in payload — skipping")
        return 0
    if not Path(transcript_path).is_file():
        _log(f"transcript file not found: {transcript_path} — skipping")
        return 0

    usage, model_name = _latest_assistant_usage(transcript_path)
    if not usage:
        _log("no assistant usage data found in transcript — skipping")
        return 0

    context_limit = _resolve_context_limit(model_name)
    _log(f"context_limit={context_limit} (model={model_name or 'unknown'})")

    current_context = _current_context_tokens(usage)
    if current_context <= 0:
        _log("failed to parse usage tokens — skipping")
        return 0

    percent = int(current_context / context_limit * 100)

    if percent > 100:
        _log(f"percent={percent} > 100 (post-compaction continuation) — skipping")
        return 0

    _log(
        f"session={session_id} context={current_context}/{context_limit} "
        f"percent={percent}%"
    )

    state_path = _state_path_for(session_id)
    dedup_path = _dedup_path_for(session_id)
    prev_session, notified = _load_state(dedup_path, session_id)
    if not notified and dedup_path != state_path:
        _, carried = _load_state(state_path, session_id)
        if carried:
            notified = carried
            _log(f"seeded dedup record from per-cwd state: {carried}")

    triggered, all_crossed = _classify_thresholds(percent, notified)

    if triggered is None:
        if not _is_dry_run():
            _persist_state(session_id, notified,
                           context_pct=percent, context_used=current_context,
                           context_limit=context_limit)
        return 0

    note_date = datetime.now().strftime("%Y-%m-%d %H:%M")
    beacon = _which_beacon()
    status_raw = _run_capture([beacon, "status", "--json"]) if beacon else ""

    location_text = _build_location_text(status_raw)
    recent_commits_text = _build_recent_commits_text(Path.cwd())
    pending_tasks_text = _build_pending_tasks_text(beacon, Path.cwd())

    note_body = _build_note_body(
        percent=percent,
        note_date=note_date,
        location_text=location_text,
        recent_commits_text=recent_commits_text,
        pending_tasks_text=pending_tasks_text,
    )

    if not _is_dry_run():
        _persist_state(session_id, sorted(set(notified) | set(all_crossed)),
                       context_pct=percent, context_used=current_context,
                       context_limit=context_limit)

        if beacon:
            try:
                subprocess.run(
                    [beacon, "note", note_body],
                    capture_output=True,
                    text=True,
                    encoding="utf-8",
                    timeout=10,
                )
            except (OSError, subprocess.TimeoutExpired):
                pass

    _log(f"threshold {triggered}% triggered — sending notification")

    instruction = _build_template_instruction(
        percent=percent,
        current_context=current_context,
        context_limit=context_limit,
        triggered_threshold=triggered,
        note_date=note_date,
    )
    output = {
        "hookSpecificOutput": {
            "hookEventName": "Stop",
            "additionalContext": instruction,
        }
    }
    try:
        sys.stdout.reconfigure(encoding="utf-8")
    except Exception:
        pass
    sys.stdout.write(json.dumps(output, ensure_ascii=False))
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
