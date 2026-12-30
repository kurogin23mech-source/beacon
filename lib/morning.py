from __future__ import annotations

from dataclasses import dataclass, field
from datetime import datetime, timezone
from typing import Optional

import stop_signal as _stop
import claims as _claims


BUCKET_COMPLETED = "completed"
BUCKET_HALTED = "halted"
BUCKET_SKIPPED = "skipped"
BUCKET_NEEDS_ATTENTION = "needs_attention"

BUCKETS = (
    BUCKET_COMPLETED,
    BUCKET_HALTED,
    BUCKET_SKIPPED,
    BUCKET_NEEDS_ATTENTION,
)


@dataclass
class BriefingEntry:
    bucket: str
    title: str
    detail: str = ""
    at: str = ""
    source: str = ""
    ref: str = ""


@dataclass
class Briefing:
    since: str = ""
    until: str = ""
    entries: list[BriefingEntry] = field(default_factory=list)
    counts: dict[str, int] = field(default_factory=dict)

    def by_bucket(self, bucket: str) -> list[BriefingEntry]:
        return [e for e in self.entries if e.bucket == bucket]


def _parse_iso(ts: str) -> Optional[datetime]:
    if not ts:
        return None
    s = ts.strip()
    if s.endswith("Z"):
        s = s[:-1] + "+00:00"
    try:
        dt = datetime.fromisoformat(s)
    except (ValueError, TypeError):
        return None
    if dt.tzinfo is None:
        dt = dt.replace(tzinfo=timezone.utc)
    return dt


def _in_window(ts: str, *, since: Optional[datetime],
               until: Optional[datetime]) -> bool:
    dt = _parse_iso(ts)
    if dt is None:
        return False
    if since and dt < since:
        return False
    if until and dt > until:
        return False
    return True


def build_briefing(
    events: list[dict],
    *,
    since: Optional[datetime] = None,
    until: Optional[datetime] = None,
    extra_entries: Optional[list[BriefingEntry]] = None,
) -> Briefing:
    entries: list[BriefingEntry] = []

    for ev in events or []:
        if not isinstance(ev, dict):
            continue
        ts = ev.get("created_at") or ""
        if not _in_window(ts, since=since, until=until):
            continue

        channel = ev.get("channel") or ""

        if channel == _stop.STOP_CHANNEL:
            stop = _stop.parse_stop_event(ev)
            if stop:
                bucket = (
                    BUCKET_NEEDS_ATTENTION
                    if stop.get("reason_kind") == "stuck"
                    else BUCKET_HALTED
                )
                target = stop.get("target") or {}
                if stop.get("scope") == _stop.SCOPE_GLOBAL:
                    tag = "GLOBAL"
                else:
                    tag = f"{target.get('kind', '?')}:{target.get('id', '?')}"
                title = (
                    f"STOP signal on {tag} "
                    f"({stop.get('reason_kind', '?')})"
                )
                entries.append(BriefingEntry(
                    bucket=bucket,
                    title=title,
                    detail=stop.get("reason") or "",
                    at=stop.get("issued_at") or ts,
                    source="stop-signal",
                    ref=stop.get("event_id") or "",
                ))
                continue
            continue

        if channel == _claims.CLAIM_CHANNEL:
            release = _claims.parse_release_event(ev)
            if release:
                outcome = release.get("outcome")
                if outcome == _claims.OUTCOME_COMPLETED:
                    bucket = BUCKET_COMPLETED
                    verb = "claim released as completed"
                elif outcome == _claims.OUTCOME_ABANDONED:
                    bucket = BUCKET_SKIPPED
                    verb = "claim released as abandoned"
                else:
                    continue
                entries.append(BriefingEntry(
                    bucket=bucket,
                    title=f"{verb} ({release.get('claim_id', '?')})",
                    detail=release.get("reason") or "",
                    at=release.get("issued_at") or ts,
                    source="claim-release",
                    ref=release.get("event_id") or "",
                ))
                continue
            continue

    if extra_entries:
        for e in extra_entries:
            if not isinstance(e, BriefingEntry):
                continue
            if e.bucket not in BUCKETS:
                continue
            if not _in_window(e.at, since=since, until=until):
                continue
            entries.append(e)

    entries.sort(key=lambda e: e.at or "")

    counts = {b: 0 for b in BUCKETS}
    for e in entries:
        counts[e.bucket] = counts.get(e.bucket, 0) + 1

    return Briefing(
        since=since.strftime("%Y-%m-%dT%H:%M:%SZ") if since else "",
        until=until.strftime("%Y-%m-%dT%H:%M:%SZ") if until else "",
        entries=entries,
        counts=counts,
    )


_BUCKET_LABELS = {
    BUCKET_COMPLETED: ("✓ 完了 (Completed)", "✓"),
    BUCKET_HALTED: ("⚠ 停止 (Halted)", "⚠"),
    BUCKET_SKIPPED: ("✗ Skip", "✗"),
    BUCKET_NEEDS_ATTENTION: ("⏱ 介入要望 (Needs attention)", "⏱"),
}


def render_briefing(briefing: Briefing) -> str:
    lines: list[str] = []
    lines.append("Beacon morning briefing")
    if briefing.since or briefing.until:
        lines.append(f"  window: {briefing.since or '(start)'} → {briefing.until or '(now)'}")
    counts = briefing.counts or {}
    summary = "  summary: " + "  ".join(
        f"{_BUCKET_LABELS[b][1]} {counts.get(b, 0)}" for b in BUCKETS
    )
    lines.append(summary)
    lines.append("")

    for bucket in BUCKETS:
        label, _ = _BUCKET_LABELS[bucket]
        bucket_entries = briefing.by_bucket(bucket)
        lines.append(f"{label} — {len(bucket_entries)} item(s)")
        if not bucket_entries:
            lines.append("  (none)")
        for e in bucket_entries:
            line = f"  - [{e.at or '?'}] {e.title}"
            if e.source:
                line += f"  (source: {e.source})"
            lines.append(line)
            if e.detail:
                lines.append(f"      {e.detail}")
        lines.append("")

    return "\n".join(lines).rstrip() + "\n"
