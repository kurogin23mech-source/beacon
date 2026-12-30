# shellcheck shell=bash

cmd_deadline_due() {
    ensure_project
    local json_flag=""
    while [[ $# -gt 0 ]]; do
        case "$1" in
            --json) json_flag="1"; shift ;;
            -?*) _guard_flag "$1" ;;
            *)      echo "beacon deadline due は引数を取りません (不明: '$1')" >&2; return 2 ;;
        esac
    done
    BEACON_JSON="$json_flag" python3 "$COMMANDS_PY" deadline_due
}
