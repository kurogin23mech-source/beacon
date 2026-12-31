#!/bin/bash

INPUT=$(cat /dev/stdin)

_hook_debug() {
  [ "$BEACON_HOOK_DEBUG" = "1" ] || return 0
  local decision="$1" root="$2" cmd="$3"
  local home="${HOME:-$(cd ~ 2>/dev/null && pwd)}"
  local logdir="$home/.beacon"
  mkdir -p "$logdir" 2>/dev/null || return 0
  local ts
  ts=$(date -u +%Y-%m-%dT%H:%M:%SZ 2>/dev/null)
  cmd=$(printf '%s' "$cmd" | tr '\r\n' '  ')
  printf '%s post-commit %s root=%s cmd=%.80s\n' \
    "$ts" "$decision" "${root:--}" "$cmd" >> "$logdir/hook-debug.log" 2>/dev/null
}

if ! printf '%s' "$INPUT" | jq -e . >/dev/null 2>&1; then
  _hook_debug "malformed" "" "$INPUT"
  exit 0
fi

CMD=$(echo "$INPUT" | jq -r '.tool_input.command // ""')
TOOL_CWD=$(echo "$INPUT" | jq -r '.tool_input.cwd // empty')

CMD_BARE=$(printf '%s' "$CMD" | awk '
  BEGIN { in_heredoc = 0; marker = "" }
  {
    if (in_heredoc) {
      # End when the line (trimmed of leading tabs for <<-) equals marker
      line = $0
      trimmed = line
      sub(/^[ \t]+/, "", trimmed)
      if (trimmed == marker) {
        in_heredoc = 0
        marker = ""
        # Keep the marker line itself (its text is not user content)
        print line
      }
      # else: drop the heredoc body line
      next
    }
    # Detect heredoc opener anywhere on the line:
    #   <<[-]? optional whitespace, optional quote (single or double), MARKER, optional close-quote
    if (match($0, /<<-?[[:space:]]*[\x27"]?[A-Za-z_][A-Za-z0-9_]*[\x27"]?/)) {
      m = substr($0, RSTART, RLENGTH)
      # Strip the <<, optional dash, whitespace, and any surrounding quotes
      sub(/^<<-?[[:space:]]*[\x27"]?/, "", m)
      sub(/[\x27"]?$/, "", m)
      marker = m
      in_heredoc = 1
      print $0
      next
    }
    print $0
  }
' | sed "s/\"[^\"]*\"//g; s/'[^']*'//g")

if [ -n "$TOOL_CWD" ]; then
  TOOL_CWD="${TOOL_CWD/#\~/$HOME}"
  COMMAND_CWD="$TOOL_CWD"
else
  COMMAND_CWD="$(pwd)"
fi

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

BEACON_ROOT=$(find_beacon_root "$COMMAND_CWD")
if [ -z "$BEACON_ROOT" ]; then
  _hook_debug "no-root" "" "$CMD"
  exit 0
fi

emit() {
  local msg="$1"
  printf '{"hookSpecificOutput":{"hookEventName":"PostToolUse","additionalContext":"%s (project: %s)"}}' \
    "$msg" "$BEACON_ROOT"
}

SKILL=""
NODE=""
PR_OPENED=$(printf '%s' "$INPUT" | jq -r '
  (.tool_response | if type == "object" then .stdout else . end) as $out
  | if ($out | type) == "string" then ($out | test("https://[^ /]+/[^ /]+/[^ /]+/pull/[0-9]+")) else true end')
if echo "$CMD_BARE" | grep -qE 'git commit '; then
  emit "BEACON: Commit detected. You MUST now run /beacon-log Skill to record this commit."
  SKILL="/beacon-log"
elif echo "$CMD_BARE" | grep -qE 'git push'; then
  emit "BEACON: Push detected. You MUST now run /beacon-push Skill to record this push."
  SKILL="/beacon-push"
elif [ "$PR_OPENED" = "true" ] && echo "$CMD_BARE" | grep -qE 'beacon pr (add|create)|gh pr create'; then
  emit "BEACON: PR opened. AX + maintainability review are due (文脈ゼロの独立 judge に原典+差分を渡す節目). まず 'beacon trigger check' を実行し、出てくる ax-review-due / maintainability-review-due トリガーの message から実際の PR 番号を得る (message に PR# が入っている)。次にその PR# で /beacon-review-run を 2 回、別々に実行する: (1) /beacon-review-run --type ax --pr <PR#>、続けて (2) /beacon-review-run --type maintainability --pr <PR#>。--type both は ax+philosophy を指し maintainability を含まないので使わないこと。approve/merge は両レビュー実施まで beacon pr approve でブロックされる。"
  SKILL="/beacon-review-run"
  NODE="pr-open"
elif echo "$CMD_BARE" | grep -qE 'beacon (milestone (done|close|observe)|operation close)( |$)'; then
  emit "BEACON: Target close command detected (成否は未確認). 思想(philosophy) + 目的達成(attainment) review may be due. まず 'beacon trigger check' を実行する。<type>-review-due トリガーが出ていれば、その message に対象 target-id と、思想レビューの案内が入っている。案内が **穴の無い (プレースホルダを含まない) /beacon-review-run の行** ならそれをそのままコピーして実行する; 穴がある場合は message が何を自分で埋めるべきか言うので、それに従う (例: 差分を集められない種類の target では artifact 源を自分で選ぶ)。出ていれば 2 つを実行する: (1) 上のとおり思想レビュー、続けて (2) 'beacon target review-request <target-id>' で目的達成の証拠を集めて人間承認へ (SPEC 方針2: attainment verdict は人間所有)。review-due トリガーが無ければ何もしなくてよい (close 失敗 / 誤マッチ含む)。"
  SKILL="/beacon-review-run"
  NODE="target-close"
elif echo "$CMD_BARE" | grep -qE 'gcloud run deploy|gcloud app deploy|scripts/deploy\.sh'; then
  emit "BEACON: Deploy detected. You MUST now run /beacon-deploy Skill to record this deployment."
  SKILL="/beacon-deploy"
elif echo "$CMD_BARE" | grep -qE 'aws s3 sync.*s3://|terraform apply|aws cloudfront create-invalidation'; then
  emit "BEACON: Deploy detected. You MUST now run /beacon-deploy Skill to record this deployment."
  SKILL="/beacon-deploy"
elif echo "$CMD_BARE" | grep -qE 'vercel( --prod| deploy)|firebase deploy|fly deploy|flyctl deploy|netlify deploy'; then
  emit "BEACON: Deploy detected. You MUST now run /beacon-deploy Skill to record this deployment."
  SKILL="/beacon-deploy"
elif echo "$CMD_BARE" | grep -qE 'kubectl apply|cdk deploy|serverless deploy|sls deploy|pulumi up|eb deploy|az webapp deploy|az functionapp'; then
  emit "BEACON: Deploy detected. You MUST now run /beacon-deploy Skill to record this deployment."
  SKILL="/beacon-deploy"
fi

if [ -n "$SKILL" ]; then
  _hook_debug "matched:$SKILL${NODE:+:$NODE}" "$BEACON_ROOT" "$CMD"
else
  _hook_debug "no-match" "$BEACON_ROOT" "$CMD"
fi
