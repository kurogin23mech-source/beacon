# requires-fn: ensure_project _guard_flag
# requires-var: COMMANDS_PY

cmd_retro() {
    ensure_project
    local since="" until="" catch_up="" until_explicit=""

    while [[ $# -gt 0 ]]; do
        case "$1" in
            --since) since="${2:-}"; shift 2 ;;
            --until) until="${2:-}"; until_explicit=1; shift 2 ;;
            --prepare) shift ;;
            --catch-up) catch_up="1"; shift ;;
            -?*) _guard_flag "$1" ;;
            *) shift ;;
        esac
    done

    if [ -z "$since" ]; then
        since=$(BEACON_DEFAULT_SINCE_QUERY=1 python3 "$COMMANDS_PY" retro_default_since 2>/dev/null)
    fi
    if [ -z "$until" ]; then
        local dow
        dow=$(date +%u)
        if [[ "$dow" -eq 1 ]]; then
            until=$(date -v-1d +%Y-%m-%d 2>/dev/null || date -d "yesterday" +%Y-%m-%d 2>/dev/null || date +%Y-%m-%d)
        else
            until=$(date +%Y-%m-%d)
        fi
    fi

    if [ -z "$since" ]; then
        local dow
        dow=$(date +%u)
        if [[ "$(uname)" == "Darwin" ]]; then
            if [[ "$dow" -eq 1 ]]; then
                since=$(date -v-7d +%Y-%m-%d)
            else
                since=$(date -v-"$((dow - 1))"d +%Y-%m-%d)
            fi
        else
            if [[ "$dow" -eq 1 ]]; then
                since=$(date -d "7 days ago" +%Y-%m-%d 2>/dev/null || date +%Y-%m-%d)
            else
                since=$(date -d "last monday" +%Y-%m-%d 2>/dev/null || date +%Y-%m-%d)
            fi
        fi
    fi

    BEACON_SINCE="$since" BEACON_UNTIL="$until" BEACON_RETRO_CATCH_UP="$catch_up" \
    BEACON_UNTIL_EXPLICIT="$until_explicit" \
        python3 "$COMMANDS_PY" retro_prepare
}
