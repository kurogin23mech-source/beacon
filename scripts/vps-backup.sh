#!/usr/bin/env bash
set -euo pipefail

main() {
  local DB_HOST="${BEACON_MYSQL_HOST:-${MYSQL_HOST:-127.0.0.1}}"
  local DB_PORT="${BEACON_MYSQL_PORT:-${MYSQL_PORT:-3306}}"
  local DB_USER="${BEACON_MYSQL_USER:-${MYSQL_USER:-}}"
  local DB_PASS="${BEACON_MYSQL_PASSWORD:-${MYSQL_PASSWORD:-}}"
  local DB_NAME="${BEACON_MYSQL_DB:-${MYSQL_DB:-beacon}}"

  local S3_BUCKET="${BEACON_BACKUP_S3_BUCKET:-}"
  local S3_PREFIX="${BEACON_BACKUP_S3_PREFIX:-mysql}"
  local ENV_NAME="${BEACON_ENV:-prod}"

  log() { logger -t beacon-backup -- "$*" 2>/dev/null || true; echo "[beacon-backup] $*"; }

  if [ -z "$DB_USER" ]; then
    log "ERROR: MySQL user 未設定 (BEACON_MYSQL_USER / MYSQL_USER)。/etc/beacon/db.env を確認"
    exit 2
  fi
  if [ -z "$S3_BUCKET" ]; then
    log "ERROR: S3 退避先バケット未設定 (BEACON_BACKUP_S3_BUCKET)。/etc/beacon/backup.env を確認"
    exit 2
  fi

  local TS="${BEACON_BACKUP_TIMESTAMP:-$(date -u +%Y%m%dT%H%M%SZ)}"
  local KEY="${S3_PREFIX}/${ENV_NAME}/beacon-${ENV_NAME}-${TS}.sql.gz"
  local DEST="s3://${S3_BUCKET}/${KEY}"

  log "退避開始: ${DB_NAME}@${DB_HOST}:${DB_PORT} → ${DEST}"

  set +e
  MYSQL_PWD="$DB_PASS" mysqldump \
      --host="$DB_HOST" --port="$DB_PORT" --user="$DB_USER" \
      --single-transaction --routines --triggers --events --no-tablespaces \
      "$DB_NAME" \
    | gzip -c \
    | aws s3 cp - "$DEST" --only-show-errors
  local st=("${PIPESTATUS[@]}")
  set -e

  if [ "${st[0]}" -ne 0 ] || [ "${st[1]}" -ne 0 ] || [ "${st[2]}" -ne 0 ]; then
    log "ERROR: 退避失敗 (mysqldump=${st[0]} gzip=${st[1]} aws=${st[2]}) — ${DEST} は無効"
    exit 1
  fi

  log "退避成功: ${DEST}"
}

main "$@"
