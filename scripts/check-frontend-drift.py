#!/usr/bin/env python3
from __future__ import annotations

import argparse
import re
import sys
from pathlib import Path

ROOT = Path(__file__).resolve().parent.parent
WEB = ROOT / "server" / "static" / "index.html"
TAURI = ROOT / "desktop" / "dist" / "index.html"
TAURI_LAYER = ROOT / "desktop" / "layer.js"

TAURI_ONLY_ACTIONS = {
    "select-cloud-project",
    "menu-select-cloud-project",
    "cloud-diagnose",
    "archive-cloud-project",
}
WEB_ONLY_ACTIONS = {
    "archive-project",
    "unarchive-project",
    "remove-member",
    "invite-member",
    "change-member-role",
    "logout",
    "copy-setup-prompt",
}
EVENT_LISTENER_ROUTED_ACTIONS = {
    "settings-change-role",
    "settings-remove-member",
    "copy-setup-prompt",
}
INTENTIONAL_NOOP_ACTIONS: set[str] = set()
WEB_ONLY_TABS: set[str] = set()
TAURI_ONLY_TABS: set[str] = set()


def check_exemptions_are_live(web_actions: set[str], tauri_actions: set[str]) -> list[str]:
    emitted = web_actions | tauri_actions
    out = []
    for label, entries in (
        ("EVENT_LISTENER_ROUTED_ACTIONS", EVENT_LISTENER_ROUTED_ACTIONS),
        ("INTENTIONAL_NOOP_ACTIONS", INTENTIONAL_NOOP_ACTIONS),
    ):
        dead = sorted(a for a in entries if a not in emitted)
        if dead:
            out.append(
                f"  [exemptions/{label}] entries no front-end emits any more: {dead}\n"
                f"                → The action is gone; drop the entry (and any comment "
                f"describing it as current) instead of leaving a name the gate subtracts "
                f"from nothing."
            )
    return out


def extract(pattern: str, content: str) -> set[str]:
    return set(re.findall(pattern, content))


def main() -> int:
    parser = argparse.ArgumentParser()
    parser.add_argument("--strict", action="store_true",
                        help="Exit 1 on drift (CI mode). Default: exit 0 with warnings.")
    args = parser.parse_args()

    web = WEB.read_text(encoding="utf-8")
    tauri = TAURI.read_text(encoding="utf-8")

    issues: list[str] = []

    web_tabs = extract(r'data-tab="([a-z-]+)"', web)
    tauri_tabs = extract(r'data-tab="([a-z-]+)"', tauri)

    only_web = (web_tabs - tauri_tabs) - WEB_ONLY_TABS
    only_tauri = (tauri_tabs - web_tabs) - TAURI_ONLY_TABS

    if only_web:
        issues.append(
            f"  [tabs] Web has tabs that Tauri dist lacks: {sorted(only_web)}\n"
            f"         → Probably stale dist. Run: python3 desktop/build.py\n"
            f"         → If intentionally Web-only, add to WEB_ONLY_TABS allowlist."
        )
    if only_tauri:
        issues.append(
            f"  [tabs] Tauri dist has tabs that Web lacks: {sorted(only_tauri)}\n"
            f"         → Add to renderShell in server/static/index.html, or\n"
            f"         → add to TAURI_ONLY_TABS allowlist (Tauri-only feature)."
        )

    web_actions = extract(r'data-action="([a-z-]+)"', web)
    tauri_actions = extract(r'data-action="([a-z-]+)"', tauri)

    common_match = re.search(
        r'function\s+handleCommonAction.*?\n\}\n',
        web, re.DOTALL,
    )
    common_actions: set[str] = set()
    if common_match:
        common_actions = extract(r"case\s+'([a-z-]+)'", common_match.group(0))

    web_handle_match = re.search(
        r'(?:async\s+)?function\s+handleAction.*?\n\}\n',
        web[common_match.end():] if common_match else web,
        re.DOTALL,
    )
    tauri_handle_match = re.search(
        r'(?:async\s+)?function\s+handleAction.*?\n\}\n',
        tauri, re.DOTALL,
    )
    web_handled = (
        extract(r"case\s+'([a-z-]+)'", web_handle_match.group(0))
        if web_handle_match else set()
    ) | common_actions
    tauri_handled = (
        extract(r"case\s+'([a-z-]+)'", tauri_handle_match.group(0))
        if tauri_handle_match else set()
    ) | common_actions

    issues.extend(check_exemptions_are_live(web_actions, tauri_actions))

    web_unhandled = (web_actions - web_handled - EVENT_LISTENER_ROUTED_ACTIONS
                     - INTENTIONAL_NOOP_ACTIONS)
    tauri_unhandled = (tauri_actions - tauri_handled - EVENT_LISTENER_ROUTED_ACTIONS
                       - INTENTIONAL_NOOP_ACTIONS)
    if web_unhandled:
        issues.append(
            f"  [actions/web] HTML emits actions that no handler covers: {sorted(web_unhandled)}\n"
            f"                → Add to handleAction or handleCommonAction in server/static."
        )
    if tauri_unhandled:
        issues.append(
            f"  [actions/tauri] Tauri dist emits actions that no handler covers: {sorted(tauri_unhandled)}\n"
            f"                  → Add to handleAction in desktop/layer.js, or move to handleCommonAction in SHARED."
        )

    cross_drift_web_only = (
        web_actions - tauri_handled - common_actions
        - WEB_ONLY_ACTIONS - TAURI_ONLY_ACTIONS
        - EVENT_LISTENER_ROUTED_ACTIONS - INTENTIONAL_NOOP_ACTIONS
    )
    cross_drift_tauri_only = (
        tauri_actions - web_handled - common_actions
        - WEB_ONLY_ACTIONS - TAURI_ONLY_ACTIONS
        - EVENT_LISTENER_ROUTED_ACTIONS - INTENTIONAL_NOOP_ACTIONS
    )
    if cross_drift_web_only:
        issues.append(
            f"  [cross] Web emits actions that Tauri handleAction doesn't cover: {sorted(cross_drift_web_only)}\n"
            f"          → If intentionally Web-only, add to WEB_ONLY_ACTIONS allowlist."
        )
    if cross_drift_tauri_only:
        issues.append(
            f"  [cross] Tauri emits actions that Web handleAction doesn't cover: {sorted(cross_drift_tauri_only)}\n"
            f"          → If intentionally Tauri-only, add to TAURI_ONLY_ACTIONS allowlist."
        )

    shared_match = re.search(
        r'// @BUILD:SHARED-START\n(.*?)// @BUILD:SHARED-END',
        web, re.DOTALL,
    )
    if shared_match:
        shared = shared_match.group(1)
        shared_pure = re.sub(
            r'// @BUILD:SKIP-START\n.*?// @BUILD:SKIP-END\n?',
            '', shared, flags=re.DOTALL,
        )
        api_calls = re.findall(r'(?<![\w.])api\(', shared_pure)
        invoke_calls = re.findall(r'(?<![\w.])invoke\(', shared_pure)
        if api_calls:
            issues.append(
                f"  [shared/purity] SHARED region contains {len(api_calls)} `api(...)` call(s).\n"
                f"                  → SHARED must not call platform-specific fetch primitives.\n"
                f"                  → Route through `dataSource.loadX()` instead (ms-46 e-728)."
            )
        if invoke_calls:
            issues.append(
                f"  [shared/purity] SHARED region contains {len(invoke_calls)} `invoke(...)` call(s).\n"
                f"                  → SHARED must not call Tauri invoke directly.\n"
                f"                  → Route through `dataSource.loadX()` instead (ms-46 e-728)."
            )

    if not issues:
        print("[drift] OK: server/static and desktop/dist are in sync.")
        return 0

    print("[drift] Frontend drift detected between server/static and desktop/dist:")
    for i in issues:
        print(i)
    print()
    print("See scripts/check-frontend-drift.py for allowlists.")
    print("CORE doc: 'Tauri/Web UI 二層アーキテクチャ' (K8AhPgjpDG3mEa4eVm37).")
    return 1 if args.strict else 0


if __name__ == "__main__":
    sys.exit(main())
