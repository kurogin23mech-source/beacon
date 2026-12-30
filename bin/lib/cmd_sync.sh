# shellcheck shell=bash
# requires-fn: ensure_project
# requires-var: COMMANDS_PY

cmd_sync() {
    ensure_project
    if ! git rev-parse --is-inside-work-tree &>/dev/null; then
        echo "Error: Not a git repository"
        exit 1
    fi
    python3 "$COMMANDS_PY" sync
}
