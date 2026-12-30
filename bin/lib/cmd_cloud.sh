# shellcheck shell=bash
# requires-fn: 
# requires-var: COMMANDS_PY
# requires-cmd: cmd_launch

cmd_cloud_launch() {
    local project_id="${1:-}"

    if [ -z "$project_id" ]; then
        echo "Cloud projects:"
        echo ""
        python3 "$COMMANDS_PY" cloud_list
        echo ""
        read -rp "Project ID to open: " project_id
        if [ -z "$project_id" ]; then
            echo "Cancelled."
            return 1
        fi
    fi

    if ! python3 "$COMMANDS_PY" cloud_check_project "$project_id" 2>/dev/null; then
        echo "Error: project '$project_id' not found in cloud."
        echo "Run 'beacon cloud list' to see available projects."
        return 1
    fi

    if [ -f .beacon/cloud.json ]; then
        local existing_id
        existing_id=$(python3 -c "import json; print(json.load(open('.beacon/cloud.json')).get('project_id',''))" 2>/dev/null)
        if [ -n "$existing_id" ] && [ "$existing_id" != "$project_id" ]; then
            echo "Warning: .beacon/cloud.json already points to '$existing_id'."
            read -rp "Switch to '$project_id'? [y/N]: " confirm
            if [[ ! "$confirm" =~ ^[Yy]$ ]]; then
                echo "Cancelled."
                return 1
            fi
        fi
    fi

    mkdir -p .beacon
    cat > .beacon/cloud.json <<EOJSON
{
  "project_id": "$project_id",
  "api_url": "https://beacon-ai.dev"
}
EOJSON

    if [ ! -f "$BEACON_PROJECT_FILE" ]; then
        echo '{"name":"cloud","milestones":[]}' > "$BEACON_PROJECT_FILE"
    fi

    export BEACON_CLOUD=1
    cmd_launch
}
