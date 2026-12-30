# shellcheck shell=bash
# requires-fn: ensure_project _guard_flag
# requires-var: COMMANDS_PY

cmd_deliverable_list() {
    ensure_project
    local resolve="" json=""

    while [[ $# -gt 0 ]]; do
        case "$1" in
            --resolve) resolve="1"; shift ;;
            --json)    json="1"; shift ;;
            *) _guard_flag "$1" ;;
        esac
    done

    BEACON_RESOLVE="$resolve" BEACON_JSON="$json" \
        python3 "$COMMANDS_PY" deliverable_list
}

cmd_deliverable_add() {
    ensure_project
    python3 "$COMMANDS_PY" deliverable_add "$@"
}

cmd_deliverable_retire() {
    ensure_project
    python3 "$COMMANDS_PY" deliverable_retire "$@"
}

cmd_deliverable_supersede() {
    ensure_project
    python3 "$COMMANDS_PY" deliverable_supersede "$@"
}

cmd_deliverable_map() {
    ensure_project
    python3 "$COMMANDS_PY" deliverable_map "$@"
}
