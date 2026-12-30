#!/usr/bin/env bash
set -euo pipefail

main() {
  local TICK_URL="${BEACON_TICK_URL:-http://127.0.0.1:8000/api/system/tick}"
  local KEY="${BEACON_SCHEDULER_INTERNAL_KEY:-}"
  local TIMEOUT="${BEACON_TICK_TIMEOUT:-30}"

  log() { logger -t beacon-tick -- "$*" 2>/dev/null || true; echo "[beacon-tick] $*"; }

  if [[ -z "$KEY" ]]; then
    log "ERROR: BEACON_SCHEDULER_INTERNAL_KEY is empty; tick endpoint will 403. Refusing to run."
    exit 1
  fi

  local body http_code
  body=$(curl -fsS \
    --max-time "$TIMEOUT" \
    -X POST \
    --config <(printf 'header = "X-Beacon-Scheduler-Key: %s"\n' "$KEY") \
    -H "Content-Type: application/json" \
    -w $'\n%{http_code}' \
    -d '{}' \
    "$TICK_URL") || {
      log "ERROR: tick request failed (curl exit) against ${TICK_URL}"
      exit 1
    }

  http_code="${body##*$'\n'}"
  body="${body%$'\n'*}"
  log "tick ok (HTTP ${http_code}): ${body}"
}

main "$@"
