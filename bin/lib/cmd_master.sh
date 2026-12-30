# shellcheck shell=bash
# requires-fn: ensure_project
# requires-var: COMMANDS_PY

cmd_master_sync() {
    ensure_project
    case "${1:-}" in
        drain) python3 "$COMMANDS_PY" master_sync_drain ;;
        *)     echo "Usage: beacon master-sync drain" ;;
    esac
}
