#!/usr/bin/env bash
set -euo pipefail

main() {
  local REPO="${BEACON_REPO_DIR:-/opt/beacon}"
  local SERVICE="${BEACON_SERVICE:-beacon-api.service}"
  local BRANCH="${BEACON_DEPLOY_BRANCH:-main}"
  local HEALTH_URL="${BEACON_HEALTH_URL:-https://beacon-ai.dev/health}"

  local UNIT_SRC="${BEACON_UNIT_SOURCE_DIR:-${REPO}/deploy/systemd}/${SERVICE}"
  local UNIT_DST="${BEACON_SYSTEMD_UNIT_DEST_DIR:-/etc/systemd/system}/${SERVICE}"

  log() { logger -t beacon-deploy -- "$*" 2>/dev/null || true; echo "[beacon-deploy] $*"; }

  cd "$REPO"

  git fetch --quiet --prune origin "$BRANCH"
  local LOCAL REMOTE
  LOCAL="$(git rev-parse HEAD)"
  REMOTE="$(git rev-parse "origin/${BRANCH}")"

  local DEPLOYED_STAMP="${REPO}/.venv/.beacon-deployed-rev"
  local DEPLOYED=""
  [ -f "$DEPLOYED_STAMP" ] && DEPLOYED="$(cat "$DEPLOYED_STAMP" 2>/dev/null || true)"

  local QUAR_STAMP="${REPO}/.venv/.beacon-quarantine-rev"
  local FAIL_STAMP="${REPO}/.venv/.beacon-deploy-fail"
  local ROLLBACK_AFTER="${BEACON_ROLLBACK_AFTER:-3}"
  local QUARANTINE=""
  [ -f "$QUAR_STAMP" ] && QUARANTINE="$(cat "$QUAR_STAMP" 2>/dev/null || true)"

  local SETTLE="${BEACON_RESTART_SETTLE:-2}"
  local HEALTH_RETRIES="${BEACON_HEALTH_RETRIES:-15}"
  local HEALTH_INTERVAL="${BEACON_HEALTH_INTERVAL:-2}"

  pip_gate() {
    local REQ_FILES=(requirements.txt server/requirements.txt pyproject.toml)
    local STAMP="${REPO}/.venv/.beacon-req-stamp"
    local NEW_HASH OLD_HASH=""
    NEW_HASH="$(cat "${REQ_FILES[@]}" 2>/dev/null | sha256sum | awk '{print $1}')"
    [ -f "$STAMP" ] && OLD_HASH="$(cat "$STAMP" 2>/dev/null || true)"
    if [ "$NEW_HASH" != "$OLD_HASH" ]; then
      log "dependencies changed — pip install"
      "${REPO}/.venv/bin/pip" install --quiet -r requirements.txt -r server/requirements.txt
      echo "$NEW_HASH" > "$STAMP"
    else
      log "dependencies unchanged — skip pip"
    fi
  }

  reconcile_unit() {
    [ -f "$UNIT_SRC" ] || return 0
    if cmp -s "$UNIT_SRC" "$UNIT_DST" 2>/dev/null; then
      return 0
    fi
    if sudo install -m 0644 "$UNIT_SRC" "$UNIT_DST" 2>/dev/null \
       && sudo systemctl daemon-reload 2>/dev/null; then
      log "reconciled ${SERVICE} unit from repo (${UNIT_SRC} -> ${UNIT_DST}); daemon-reload done"
    else
      log "ERROR ${SERVICE} unit を repo から適用できませんでした (sudo install / systemctl daemon-reload 権限を確認) — /etc/systemd/system の unit が repo と乖離したまま。手動 cp が必要"
    fi
  }

  restart_and_health() {
    local target="$1"
    local cur; cur="$(git rev-parse HEAD)"
    [ "$cur" != "$target" ] && git reset --hard "$target"
    reconcile_unit
    pip_gate
    log "restarting ${SERVICE} for ${target:0:7}"
    sudo systemctl restart "$SERVICE"
    sleep "$SETTLE"
    if ! systemctl is-active --quiet "$SERVICE"; then
      log "ERROR ${SERVICE} not active after applying ${target:0:7}"
      return 1
    fi
    local i
    for i in $(seq 1 "$HEALTH_RETRIES"); do
      if curl -fsS --max-time 5 "$HEALTH_URL" >/dev/null 2>&1; then
        echo "$target" > "$DEPLOYED_STAMP"
        log "serving ${target:0:7} — ${SERVICE} active, health OK"
        return 0
      fi
      sleep "$HEALTH_INTERVAL"
    done
    log "ERROR health check failed for ${target:0:7} (${HEALTH_URL})"
    return 1
  }

  if [ -n "$QUARANTINE" ] && [ "$QUARANTINE" != "$REMOTE" ]; then
    log "main advanced past quarantined ${QUARANTINE:0:7} -> ${REMOTE:0:7}; clearing quarantine"
    : > "$QUAR_STAMP"; : > "$FAIL_STAMP"
    QUARANTINE=""
  fi

  local TARGET="$REMOTE"
  if [ -n "$QUARANTINE" ]; then
    if [ -n "$DEPLOYED" ]; then
      TARGET="$DEPLOYED"
    else
      log "WARN quarantined ${REMOTE:0:7} but no known-good rev; retrying target"
      : > "$QUAR_STAMP"; QUARANTINE=""
    fi
  fi

  local UNIT_DRIFT=0
  if [ -f "$UNIT_SRC" ] && ! cmp -s "$UNIT_SRC" "$UNIT_DST" 2>/dev/null; then
    UNIT_DRIFT=1
  fi

  if [ "$DEPLOYED" = "$TARGET" ] && [ "$UNIT_DRIFT" = 0 ] && systemctl is-active --quiet "$SERVICE"; then
    [ -n "$QUARANTINE" ] && log "holding last-good ${TARGET:0:7}; ${REMOTE:0:7} quarantined (main を直して push すると解除)"
    exit 0
  fi

  if [ -n "$QUARANTINE" ]; then
    log "restoring last-good ${TARGET:0:7} (${REMOTE:0:7} quarantined)"
  elif [ "$DEPLOYED" = "$TARGET" ] && [ "$UNIT_DRIFT" = 1 ]; then
    log "systemd unit が repo と乖離 — 再適用 + restart (e-5359)"
  elif [ "$DEPLOYED" = "$TARGET" ]; then
    log "serving ${TARGET:0:7} だが ${SERVICE} が停止中 — restart (self-heal)"
  else
    local LAST="${DEPLOYED:0:7}"; [ -z "$LAST" ] && LAST="none"
    log "deploying ${TARGET:0:7} (last served: ${LAST})"
  fi

  if restart_and_health "$TARGET"; then
    : > "$FAIL_STAMP"
    exit 0
  fi

  if [ "$TARGET" != "$REMOTE" ]; then
    log "ERROR last-good ${TARGET:0:7} も health 失敗 — 次 tick で再試行"
    exit 1
  fi

  local FAILREV="" FAILCOUNT=0
  if [ -f "$FAIL_STAMP" ]; then
    read -r FAILREV FAILCOUNT < "$FAIL_STAMP" 2>/dev/null || true
  fi
  [ "$FAILREV" != "$REMOTE" ] && FAILCOUNT=0
  FAILCOUNT=$((FAILCOUNT + 1))
  echo "$REMOTE $FAILCOUNT" > "$FAIL_STAMP"
  log "health failed for ${REMOTE:0:7} (${FAILCOUNT}/${ROLLBACK_AFTER} before rollback)"

  if [ -z "$DEPLOYED" ] || [ "$DEPLOYED" = "$REMOTE" ]; then
    exit 1
  fi
  if [ "$FAILCOUNT" -lt "$ROLLBACK_AFTER" ]; then
    exit 1
  fi

  log "ROLLBACK ${REMOTE:0:7} が ${FAILCOUNT} 回 health 失敗 — last-good ${DEPLOYED:0:7} へ戻す"
  if restart_and_health "$DEPLOYED"; then
    echo "$REMOTE" > "$QUAR_STAMP"
    : > "$FAIL_STAMP"
    log "ROLLED BACK to ${DEPLOYED:0:7}; quarantined ${REMOTE:0:7} (main を直して push すると解除)"
    exit 1
  fi
  log "CRITICAL rollback to ${DEPLOYED:0:7} も health 失敗 — 本番が落ちている"
  exit 1
}

main "$@"
