# shellcheck shell=bash
# requires-fn: ensure_project _guard_positional
# requires-var: COMMANDS_PY

cmd_disclose() {
    ensure_project
    local resource_id="" project=""
    while [[ $# -gt 0 ]]; do
        case "$1" in
            --to-project|--project) project="${2:-}"; shift 2 ;;
            -?*) _guard_positional "$1" "Usage: beacon disclose <resource-id> --to-project <project-id>" ;;
            *)   if [ -z "$resource_id" ]; then resource_id="$1"; fi; shift ;;
        esac
    done
    if [ -z "$resource_id" ] || [ -z "$project" ]; then
        echo "Usage: beacon disclose <resource-id> --to-project <project-id>"
        echo "  その project のメンバーが、この Target (顧客/商談/MS 等) を参照できるようにする (cross-project 開示)。"
        exit 1
    fi
    BEACON_DISCLOSE_ID="$resource_id" BEACON_DISCLOSE_PROJECT="$project" \
        python3 "$COMMANDS_PY" disclose
}

cmd_undisclose() {
    ensure_project
    local resource_id="" project=""
    while [[ $# -gt 0 ]]; do
        case "$1" in
            --from-project|--project) project="${2:-}"; shift 2 ;;
            -?*) _guard_positional "$1" "Usage: beacon undisclose <resource-id> --from-project <project-id>" ;;
            *)   if [ -z "$resource_id" ]; then resource_id="$1"; fi; shift ;;
        esac
    done
    if [ -z "$resource_id" ] || [ -z "$project" ]; then
        echo "Usage: beacon undisclose <resource-id> --from-project <project-id>"
        exit 1
    fi
    BEACON_DISCLOSE_ID="$resource_id" BEACON_DISCLOSE_PROJECT="$project" \
        python3 "$COMMANDS_PY" undisclose
}
