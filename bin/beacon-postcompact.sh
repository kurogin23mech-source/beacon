#!/bin/bash

set -euo pipefail

log() { echo "[postcompact] $*" >&2; }

find_beacon_root() {
  local dir="$1"
  while [ "$dir" != "/" ] && [ -n "$dir" ]; do
    if [ -f "$dir/.beacon/project.json" ]; then
      echo "$dir"
      return 0
    fi
    dir="$(dirname "$dir")"
  done
  return 1
}

BEACON_ROOT=$(find_beacon_root "$(pwd)" || true)
if [ -z "$BEACON_ROOT" ]; then
  exit 0
fi

if ! command -v beacon >/dev/null 2>&1; then
  log "beacon CLI not found — skipping"
  exit 0
fi

cd "$BEACON_ROOT"

STATUS_JSON=$(beacon status --json 2>/dev/null || echo "")
NOTES_JSON=$(beacon note list --json 2>/dev/null || echo "[]")

CONTEXT_TEXT=$(python3 - "$STATUS_JSON" "$NOTES_JSON" <<'PYEOF'
import json, sys

status_raw = sys.argv[1]
notes_raw = sys.argv[2]

lines = []

try:
    status = json.loads(status_raw) if status_raw else {}
except Exception:
    status = {}

name = status.get("name", "")
if name:
    lines.append(f"プロジェクト: {name}")

active_ms = []
for ms in status.get("milestones", []) or []:
    if ms.get("status") == "in_progress":
        active_ms.append(ms)

if active_ms:
    lines.append("Active MS:")
    for ms in active_ms:
        lines.append(
            f"  - {ms.get('id','?')} \"{ms.get('title','')}\""
            f" ({ms.get('progress',0)}% / {ms.get('done_tasks',0)}/{ms.get('total_tasks',0)}タスク完了)"
        )
else:
    lines.append("Active MS: なし")

active_ops = []
for op in status.get("operations", []) or []:
    if op.get("status") == "open":
        active_ops.append(op)

if active_ops:
    lines.append("Active Operation:")
    for op in active_ops:
        lines.append(f"  - {op.get('id','?')} \"{op.get('title','')}\"")

# Notes (heading line only, up to 3 most recent)
try:
    notes = json.loads(notes_raw) if notes_raw else []
except Exception:
    notes = []

# Pick up to 3 most recent notes' first heading lines.
recent_headings = []
for note in (notes or [])[-3:]:
    text = (note.get("text") or "").strip()
    first_line = text.split("\n", 1)[0].strip().lstrip("#").strip()
    if first_line:
        recent_headings.append(first_line)

if recent_headings:
    lines.append("直近 note 見出し:")
    for h in recent_headings:
        lines.append(f"  - {h}")

print("\n".join(lines))
PYEOF
)

if [ -z "$CONTEXT_TEXT" ]; then
  CONTEXT_TEXT="（beacon status の取得に失敗しました。/beacon-session-start で復元してください）"
fi

read -r -d '' MESSAGE <<EOM || true
BEACON [post-compaction orientation]
コンパクションが発生しました。summary は内容を保持していますが、具体ID・数値・直近の決定は抽象化されている可能性があります。下記は正源 (.beacon/project.json) から再取得した現在地です:

$CONTEXT_TEXT

判断指針:
- summary 内の具体ID (ms-XX / e-XX / op-XX)・数値・直近 1 セッションの決定は鵜呑みにせず、必要なら beacon コマンドで再 fetch してください。
- 細部 (タスク一覧・SPEC・直近コミット) が必要なら /beacon-session-start を実行してください。
- メモやサマリーで足りる範囲なら、そのまま作業を続けて構いません。
EOM

python3 - "$MESSAGE" <<'PYEOF'
import json, sys
output = {"systemMessage": sys.argv[1]}
print(json.dumps(output, ensure_ascii=False))
PYEOF
