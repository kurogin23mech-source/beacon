# shellcheck shell=bash
# requires-fn: ensure_project _guard_flag
# requires-var: COMMANDS_PY BEACON_INVOCATION_CWD

_BEACON_CHURN_PATH_RE='^\.beacon/'

_non_beacon_paths() {
    grep -v '^$' | grep -vE "$_BEACON_CHURN_PATH_RE" || true
}

_git_paths() {
    git -C "$_git_cwd" -c core.quotepath=false "$@" 2>/dev/null
}

cmd_log() {
    ensure_project
    local _git_cwd="${BEACON_INVOCATION_CWD:-$PWD}"
    if ! git -C "$_git_cwd" rev-parse --is-inside-work-tree &>/dev/null; then
        echo "Error: Not a git repository"
        exit 1
    fi

    local ms_id=""
    local custom_summary=""
    local progress=""
    local json_flag=""
    local mode="normal"
    local explicit_hash=""
    local behavior=""
    local resolves=""
    local resolves_set=""

    while [[ $# -gt 0 ]]; do
        case "$1" in
            -m|--ms)       ms_id="${2:-}";          shift 2 ;;
            -p|--progress) progress="${2:-}";        shift 2 ;;
            --json)        json_flag="1";            shift   ;;
            --prepare)     mode="prepare";           shift   ;;
            --finalize)    mode="finalize";          shift   ;;
            --summary)     custom_summary="${2:-}";  shift 2 ;;
            --hash)        explicit_hash="${2:-}";   shift 2 ;;
            --behavior)    behavior="${2:-}";        shift 2 ;;
            --resolves)    resolves="${2:-}"; resolves_set="1"; shift 2 ;;
            -?*)           _guard_flag "$1" ;;
            *)             custom_summary="$1";      shift   ;;
        esac
    done

    if [ "$mode" != "prepare" ]; then
        local changed_all rc user_dirty
        changed_all=$(_git_paths diff --name-only HEAD)
        rc=$?
        if [ "$rc" -ne 0 ]; then
            echo "Error: could not inspect the working tree (git diff failed)."
            echo "Run beacon log from inside a git repository."
            exit 1
        fi
        user_dirty=$(printf '%s\n' "$changed_all" | _non_beacon_paths)
        if [ -n "$user_dirty" ]; then
            echo "Error: uncommitted changes detected."
            echo "Commit your changes first, then run beacon log."
            echo "  (To record a note without a commit, use: beacon task add \"description\")"
            echo "  Uncommitted:"
            echo "$user_dirty" | sed 's/^/    /'
            exit 1
        fi
    fi

    local hash message date_str target_ref
    if [ -n "$explicit_hash" ]; then
        target_ref="$explicit_hash"
    else
        target_ref="HEAD"
    fi
    hash=$(git -C "$_git_cwd" rev-parse --short "$target_ref")
    message=$(git -C "$_git_cwd" log -1 --pretty=%s "$target_ref")
    date_str=$(git -C "$_git_cwd" log -1 --pretty=%ci "$target_ref" | cut -d' ' -f1)

    if [ "$mode" != "finalize" ]; then
        local changed_files
        changed_files=$(_git_paths diff-tree --no-commit-id --name-only -r "$target_ref")
        local non_beacon
        non_beacon=$(printf '%s\n' "$changed_files" | _non_beacon_paths)
        if [ -n "$changed_files" ] && [ -z "$non_beacon" ]; then
            echo "Skipped: commit $hash only changes .beacon/ (avoiding infinite loop)"
            exit 0
        fi
    fi

    case "$mode" in
        prepare)
            BEACON_HASH="$hash" BEACON_MESSAGE="$message" BEACON_DATE="$date_str" \
                BEACON_SUMMARY="$custom_summary" BEACON_MS_ID="$ms_id" \
                python3 "$COMMANDS_PY" log_prepare
            ;;
        finalize)
            BEACON_HASH="$hash" BEACON_MESSAGE="$message" BEACON_DATE="$date_str" \
                BEACON_SUMMARY="$custom_summary" BEACON_MS_ID="$ms_id" \
                BEACON_PROGRESS="$progress" \
                BEACON_NEW_SUMMARY="${BEACON_NEW_SUMMARY:-$custom_summary}" \
                BEACON_JSON="$json_flag" \
                BEACON_BEHAVIOR="$behavior" BEACON_RESOLVES="$resolves" \
                BEACON_RESOLVES_SET="$resolves_set" \
                python3 "$COMMANDS_PY" log_finalize
            ;;
        normal)
            BEACON_HASH="$hash" BEACON_MESSAGE="$message" BEACON_DATE="$date_str" \
                BEACON_SUMMARY="$custom_summary" BEACON_MS_ID="$ms_id" \
                BEACON_PROGRESS="$progress" BEACON_JSON="$json_flag" \
                BEACON_BEHAVIOR="$behavior" BEACON_RESOLVES="$resolves" \
                BEACON_RESOLVES_SET="$resolves_set" \
                python3 "$COMMANDS_PY" log
            ;;
    esac
}
