from __future__ import annotations

import json
import os
from datetime import datetime, timezone
from pathlib import Path
from typing import Any, Optional


def _now_iso() -> str:
    return datetime.now(timezone.utc).strftime("%Y-%m-%dT%H:%M:%SZ")


def _iter_entries(entries: list) -> list:
    out = []
    for e in entries or []:
        out.append(e)
        nested = e.get("entries")
        if isinstance(nested, list):
            out.extend(_iter_entries(nested))
    return out


def collect_project_entries(data: dict, session_id: str) -> dict:
    commit_ids: list[str] = []
    commit_texts: list[str] = []
    pr_ids: list[str] = []
    pr_texts: list[str] = []
    target_ids: list[str] = []

    import occupation
    for tgt in occupation.iter_target_records(data):
        tid = tgt.get("id", "")
        matched = False
        for e in _iter_entries(tgt.get("entries", [])):
            meta = e.get("meta") or {}
            if meta.get("session_id") != session_id:
                continue
            etype = e.get("type")
            eid = e.get("id", "")
            if etype == "commit":
                commit_ids.append(eid)
                msg = meta.get("message") or e.get("description") or ""
                commit_texts.append(msg)
                matched = True
            elif etype == "pr":
                pr_ids.append(eid)
                title = e.get("description") or meta.get("url") or ""
                pr_texts.append(title)
                matched = True
        if matched and tid and tid not in target_ids:
            target_ids.append(tid)

    return {
        "commit_ids": commit_ids,
        "commit_texts": commit_texts,
        "pr_ids": pr_ids,
        "pr_texts": pr_texts,
        "target_ids": target_ids,
    }


def collect_local_notes(beacon_dir: Path, session_id: str) -> dict:
    note_ids: list[str] = []
    note_texts: list[str] = []
    path = beacon_dir / "session_notes.jsonl"
    if not path.exists():
        return {"note_ids": note_ids, "note_texts": note_texts}
    try:
        with path.open("r", encoding="utf-8") as f:
            for line in f:
                line = line.strip()
                if not line:
                    continue
                try:
                    note = json.loads(line)
                except json.JSONDecodeError:
                    continue
                if note.get("session_id") != session_id:
                    continue
                ts = note.get("ts", "")
                if ts:
                    note_ids.append(ts)
                text = note.get("text", "")
                if text:
                    note_texts.append(text)
    except OSError:
        pass
    return {"note_ids": note_ids, "note_texts": note_texts}


def collect_cloud_notes(client, project_id: str, session_id: str) -> dict:
    note_ids: list[str] = []
    note_texts: list[str] = []
    try:
        notes = client.list_notes(project_id)
    except Exception:
        return {"note_ids": note_ids, "note_texts": note_texts}
    for note in notes or []:
        if note.get("session_id") != session_id:
            continue
        ts = note.get("ts", "")
        if ts:
            note_ids.append(ts)
        text = note.get("text", "")
        if text:
            note_texts.append(text)
    return {"note_ids": note_ids, "note_texts": note_texts}


def mechanical_summary(
    *,
    note_texts: list[str],
    commit_texts: list[str],
    pr_texts: list[str],
    max_chars: int = 600,
) -> str:
    parts = []
    if note_texts:
        parts.append(f"{len(note_texts)} notes")
    if commit_texts:
        parts.append(f"{len(commit_texts)} commits")
    if pr_texts:
        parts.append(f"{len(pr_texts)} PRs")
    header = " / ".join(parts) if parts else "no entries"

    joined = " | ".join(
        [t for t in (note_texts + commit_texts + pr_texts) if t]
    )
    if len(joined) > max_chars:
        joined = joined[: max_chars - 1] + "…"
    return f"{header}: {joined}" if joined else header


def _read_fork_target_id(beacon_dir: Path) -> str:
    fork_path = beacon_dir / "fork.json"
    if not fork_path.exists():
        return ""
    try:
        fork = json.loads(fork_path.read_text(encoding="utf-8"))
    except (OSError, ValueError):
        return ""
    if not isinstance(fork, dict):
        return ""
    return (fork.get("target_ms_id") or "").strip()


def aggregate_session(
    *,
    project_data: dict,
    beacon_dir: Path,
    session_id: str,
    recovered: bool = False,
    summary_override: Optional[str] = None,
    cloud_client: Any = None,
    cloud_project_id: str = "",
    existing_log: Optional[dict] = None,
) -> dict:
    if cloud_client and cloud_project_id:
        notes = collect_cloud_notes(cloud_client, cloud_project_id, session_id)
    else:
        notes = collect_local_notes(beacon_dir, session_id)

    proj_entries = collect_project_entries(project_data, session_id)

    summary = summary_override or mechanical_summary(
        note_texts=notes["note_texts"],
        commit_texts=proj_entries["commit_texts"],
        pr_texts=proj_entries["pr_texts"],
    )

    import occupation
    worked = occupation.resolve_worked_targets(
        project_data,
        entry_target_ids=proj_entries.get("target_ids", []),
        fork_target_id=_read_fork_target_id(beacon_dir),
    )
    worked_ids = worked["target_ids"]

    now = _now_iso()
    payload = {
        "session_id": session_id,
        "summary": summary,
        "note_ids": notes["note_ids"],
        "commit_ids": proj_entries["commit_ids"],
        "pr_ids": proj_entries["pr_ids"],
        "target_ids": worked_ids,
        "target_id": worked_ids[0] if worked_ids else "",
        "target_source": worked["target_source"],
        "last_aggregated_at": now,
    }

    if existing_log is None:
        payload["created_at"] = now
        if recovered:
            payload["recovered"] = True
    else:
        if existing_log.get("recovered") is True:
            payload["recovered"] = True

    return payload


__all__ = [
    "aggregate_session",
    "collect_cloud_notes",
    "collect_local_notes",
    "collect_project_entries",
    "mechanical_summary",
]
