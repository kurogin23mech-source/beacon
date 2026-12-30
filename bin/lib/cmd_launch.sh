# shellcheck shell=bash
# requires-fn: ensure_project
# requires-cmd: cmd_status

cmd_launch() {
    ensure_project

    cmd_status

    echo ""
    echo "UI:"
    echo "  - Tauri Desktop App: launch the bundled desktop app if installed"
    echo "    (see README → Desktop App)"

    if [ -f .beacon/cloud.json ]; then
        local cloud_project_id
        cloud_project_id=$(python3 -c "import json; print(json.load(open('.beacon/cloud.json')).get('project_id',''))" 2>/dev/null || true)
        if [ -n "$cloud_project_id" ]; then
            echo "  - Web UI: https://beacon-ai.dev/?project=$cloud_project_id"
        else
            echo "  - Web UI: https://beacon-ai.dev"
        fi
    else
        echo "  - Web UI: https://beacon-ai.dev  (run 'beacon cloud upload-initial' to sync this project)"
    fi
    echo ""
    echo "Run 'beacon help' for the full command list."
}
