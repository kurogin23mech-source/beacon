# shellcheck shell=bash
# requires-fn: ensure_project _guard_positional _guard_extra_positional
# requires-var: COMMANDS_PY

cmd_sales_target() {
    ensure_project
    if [ "${1:-}" = "list" ]; then
        shift
        local json_flag=""
        while [[ $# -gt 0 ]]; do
            case "$1" in --json) json_flag="1"; shift ;; *) shift ;; esac
        done
        BEACON_JSON="$json_flag" python3 "$COMMANDS_PY" sales_target_list
        return
    fi
    local member="" amount=""
    while [[ $# -gt 0 ]]; do
        case "$1" in
            -?*) _guard_positional "$1" "Usage: beacon sales target <user> <amount> | list" ;;
            *)   if [ -z "$member" ]; then member="$1"; else amount="$1"; fi; shift ;;
        esac
    done
    if [ -z "$member" ]; then
        echo "Usage: beacon sales target <user> <amount> | list"
        exit 1
    fi
    BEACON_TARGET_MEMBER="$member" BEACON_TARGET_AMOUNT="$amount" \
        python3 "$COMMANDS_PY" sales_target
}

cmd_sales_identity() {
    ensure_project
    local sub="${1:-}"; shift 2>/dev/null || true
    case "$sub" in
        add)
            local label="" email=""
            while [[ $# -gt 0 ]]; do
                case "$1" in
                    --email) email="${2:-}"; shift 2 ;;
                    -?*) _guard_positional "$1" "Usage: beacon sales identity add <label> --email <address>" ;;
                    *)   _guard_extra_positional "$label" "$1" "Usage: beacon sales identity add <label> --email <address>"
                         label="$1"; shift ;;
                esac
            done
            if [ -z "$label" ] || [ -z "$email" ]; then
                echo "Usage: beacon sales identity add <label> --email <address>"
                exit 1
            fi
            BEACON_SEND_LABEL="$label" BEACON_SEND_EMAIL="$email" \
                python3 "$COMMANDS_PY" sales_account_add
            ;;
        list|ls)
            local json_flag=""
            while [[ $# -gt 0 ]]; do
                case "$1" in
                    --json) json_flag="1"; shift ;;
                    -?*)    _guard_flag "$1" ;;
                    *)      shift ;;
                esac
            done
            BEACON_JSON="$json_flag" python3 "$COMMANDS_PY" sales_account_list
            ;;
        remove|rm)
            local label=""
            while [[ $# -gt 0 ]]; do
                case "$1" in
                    -?*) _guard_positional "$1" "Usage: beacon sales identity remove <label>" ;;
                    *)   _guard_extra_positional "$label" "$1" "Usage: beacon sales identity remove <label>"
                         label="$1"; shift ;;
                esac
            done
            if [ -z "$label" ]; then
                echo "Usage: beacon sales identity remove <label>"
                exit 1
            fi
            BEACON_SEND_LABEL="$label" python3 "$COMMANDS_PY" sales_account_remove
            ;;
        route)
            local label="" service="" namespace="" alias_val=""
            while [[ $# -gt 0 ]]; do
                case "$1" in
                    --service)   service="${2:-}"; shift 2 ;;
                    --namespace) namespace="${2:-}"; shift 2 ;;
                    --alias)     alias_val="${2:-}"; shift 2 ;;
                    -?*) _guard_positional "$1" "Usage: beacon sales identity route <label> --service <gmail|calendar|drive> --namespace <ns> [--alias <account>]" ;;
                    *)   _guard_extra_positional "$label" "$1" "Usage: beacon sales identity route <label> --service <gmail|calendar|drive> --namespace <ns> [--alias <account>]"
                         label="$1"; shift ;;
                esac
            done
            if [ -z "$label" ] || [ -z "$service" ] || [ -z "$namespace" ]; then
                echo "Usage: beacon sales identity route <label> --service <gmail|calendar|drive> --namespace <ns> [--alias <account>]"
                exit 1
            fi
            BEACON_SEND_LABEL="$label" BEACON_SEND_SERVICE="$service" \
                BEACON_SEND_NAMESPACE="$namespace" BEACON_SEND_ALIAS="$alias_val" \
                python3 "$COMMANDS_PY" sales_account_route
            ;;
        resolve)
            local label="" service=""
            while [[ $# -gt 0 ]]; do
                case "$1" in
                    --service) service="${2:-}"; shift 2 ;;
                    -?*) _guard_positional "$1" "Usage: beacon sales identity resolve [<label>] --service <gmail|calendar|drive>" ;;
                    *)   _guard_extra_positional "$label" "$1" "Usage: beacon sales identity resolve [<label>] --service <gmail|calendar|drive>"
                         label="$1"; shift ;;
                esac
            done
            if [ -z "$service" ]; then
                echo "Usage: beacon sales identity resolve [<label>] --service <gmail|calendar|drive>"
                echo "  <label> 省略時は既定の送信 identity を使う。"
                exit 1
            fi
            BEACON_SEND_LABEL="$label" BEACON_SEND_SERVICE="$service" \
                python3 "$COMMANDS_PY" sales_account_resolve
            ;;
        signature)
            local label="" signature="" clear=""
            while [[ $# -gt 0 ]]; do
                case "$1" in
                    --signature) signature="${2:-}"; shift 2 ;;
                    --clear)     clear="1"; shift ;;
                    -?*) _guard_positional "$1" "Usage: beacon sales identity signature <label> (--signature <text> | --clear)" ;;
                    *)   _guard_extra_positional "$label" "$1" "Usage: beacon sales identity signature <label> (--signature <text> | --clear)"
                         label="$1"; shift ;;
                esac
            done
            if [ -z "$label" ]; then
                echo "Usage: beacon sales identity signature <label> (--signature <text> | --clear)"
                exit 1
            fi
            BEACON_SEND_LABEL="$label" BEACON_SEND_SIGNATURE="$signature" \
                BEACON_SEND_SIGNATURE_CLEAR="$clear" \
                python3 "$COMMANDS_PY" sales_account_signature
            ;;
        show)
            local json_flag=""
            while [[ $# -gt 0 ]]; do
                case "$1" in
                    --json) json_flag="1"; shift ;;
                    -?*)    _guard_flag "$1" ;;
                    *)      shift ;;
                esac
            done
            BEACON_JSON="$json_flag" python3 "$COMMANDS_PY" sales_identity_show
            ;;
        set)
            local identity=""
            while [[ $# -gt 0 ]]; do
                case "$1" in
                    -?*) _guard_positional "$1" "Usage: beacon sales identity set <label|email>" ;;
                    *)   _guard_extra_positional "$identity" "$1" "Usage: beacon sales identity set <label|email>"
                         identity="$1"; shift ;;
                esac
            done
            if [ -z "$identity" ]; then
                echo "Usage: beacon sales identity set <label|email>"
                exit 1
            fi
            BEACON_SEND_IDENTITY="$identity" python3 "$COMMANDS_PY" sales_identity_set
            ;;
        check)
            local from_val="" label=""
            while [[ $# -gt 0 ]]; do
                case "$1" in
                    --from)  from_val="${2:-}"; shift 2 ;;
                    --label) label="${2:-}"; shift 2 ;;
                    -?*) _guard_flag "$1" ;;
                    *)   shift ;;
                esac
            done
            if [ -z "$from_val" ]; then
                echo "Usage: beacon sales identity check --from <address> [--label <label>]"
                echo "  一致なら exit 0 + 'OK: ...'、不一致なら exit 1 + 'BLOCK: ...'。"
                exit 1
            fi
            BEACON_SEND_FROM="$from_val" BEACON_SEND_LABEL="$label" \
                python3 "$COMMANDS_PY" sales_identity_check
            ;;
        *)
            echo "Usage: beacon sales identity add <label> --email <address>"
            echo "       beacon sales identity list [--json]"
            echo "       beacon sales identity remove <label>"
            echo "       beacon sales identity route <label> --service <gmail|calendar|drive> --namespace <ns> [--alias <account>]"
            echo "       beacon sales identity resolve [<label>] --service <gmail|calendar|drive>"
            echo "       beacon sales identity signature <label> (--signature <text> | --clear)"
            echo "       beacon sales identity show [--json]              (既定の送信元を表示)"
            echo "       beacon sales identity set <label|email>          (既定の送信元を決める)"
            echo "       beacon sales identity check --from <address> [--label <label>]  (送信前の照合)"
            echo "  注: 顧客ごとの議事録取得元は beacon account transcript-source (= 顧客の設定)。"
            ;;
    esac
}

cmd_sales_gmail_permalink() {
    ensure_project
    local from_val="" msgid=""
    while [[ $# -gt 0 ]]; do
        case "$1" in
            --from)  from_val="${2:-}"; shift 2 ;;
            --msgid|--rfc822-msgid) msgid="${2:-}"; shift 2 ;;
            -?*) _guard_flag "$1" ;;
            *)   shift ;;
        esac
    done
    if [ -z "$from_val" ]; then
        echo "Usage: beacon sales gmail-permalink --from <address> --msgid <rfc822 Message-ID>"
        exit 1
    fi
    BEACON_SEND_FROM="$from_val" BEACON_RFC822_MSGID="$msgid" \
        python3 "$COMMANDS_PY" sales_gmail_permalink
}

cmd_sales_reply_watch() {
    ensure_project
    local sub="${1:-}"
    case "$sub" in
        ensure) python3 "$COMMANDS_PY" sales_reply_watch_op_ensure ;;
        *)      echo "Usage: beacon sales reply-watch ensure   (返信ウォッチャーを回す Operation を用意する; 冪等)" ;;
    esac
}
