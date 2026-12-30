# shellcheck shell=bash
# requires-fn: ensure_project
# requires-var: COMMANDS_PY

cmd_summary() {
    ensure_project
    local text=""
    local json_flag=""

    while [[ $# -gt 0 ]]; do
        case "$1" in
            --json)
                json_flag="1"
                shift
                ;;
            *)
                if [ -z "$text" ]; then
                    text="$1"
                else
                    text="$text $1"
                fi
                shift
                ;;
        esac
    done

    BEACON_SUMMARY_TEXT="$text" BEACON_JSON="$json_flag" python3 "$COMMANDS_PY" summary
}
