#!/bin/bash
SCRIPT_DIR=$(cd -- "$(dirname -- "$0")" && pwd -P)
exec python3 "$SCRIPT_DIR/context-usage-monitor.py"
