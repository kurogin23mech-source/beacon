# shellcheck shell=bash
# requires-fn: ensure_project _guard_flag _guard_positional
# requires-var: COMMANDS_PY

cmd_review_context() {
    ensure_project
    local review_type="" diff_ref="" pr="" origin_doc="" mode="diff" target="" judge_model="" batch="" pr_repo="" full=""
    while [[ $# -gt 0 ]]; do
        case "$1" in
            --batch)       batch="1";            shift ;;
            --full)        full="1";             shift ;;
            --type)        review_type="${2:-}"; shift 2 ;;
            --diff-ref)    diff_ref="${2:-}";    shift 2 ;;
            --pr)          pr="${2:-}";          shift 2 ;;
            --repo)        pr_repo="${2:-}";     shift 2 ;;
            --origin-doc)  origin_doc="${2:-}";  shift 2 ;;
            --target)      target="${2:-}";      shift 2 ;;
            --judge-model) judge_model="${2:-}"; shift 2 ;;
            --mode)        mode="${2:-}";        shift 2 ;;
            -?*)           _guard_flag "$1" ;;
            *)             _guard_positional "$1" "Usage: beacon review context [--batch] --type <ax|philosophy|attainment> [--pr <n> [--repo <owner/name>] | --diff-ref <base...head>] [--origin-doc <doc-id>] [--target <ms-XX|op-X>] [--judge-model <m>] [--mode diff] [--full]  (このコマンドは flag のみを取ります。--type <値> の形で渡してください)" ;;
        esac
    done
    if [[ -n "$batch" ]]; then
        if [[ -n "$review_type" || -n "$diff_ref" || -n "$origin_doc" || -n "$target" || -n "$judge_model" || "$mode" != "diff" ]]; then
            echo "Error: --batch は --pr (と --repo / --full) のみを取ります。--type / --mode / --origin-doc / --target / --judge-model は無視されるため拒否します (batch は節目の全 review 種別を自動で出します)。" >&2
            exit 1
        fi
        BEACON_PR="$pr" BEACON_PR_REPO="$pr_repo" BEACON_REVIEW_FULL="$full" \
            BEACON_IMPLEMENTER_MODEL="${BEACON_IMPLEMENTER_MODEL:-}" \
            python3 "$COMMANDS_PY" review_batch_context
        return
    fi
    BEACON_REVIEW_TYPE="$review_type" BEACON_DIFF_REF="$diff_ref" BEACON_PR="$pr" \
        BEACON_PR_REPO="$pr_repo" \
        BEACON_ORIGIN_DOC="$origin_doc" BEACON_TARGET_ID="$target" BEACON_MODE="$mode" \
        BEACON_JUDGE_MODEL="$judge_model" BEACON_REVIEW_FULL="$full" \
        python3 "$COMMANDS_PY" review_context
}
