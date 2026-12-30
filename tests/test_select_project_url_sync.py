from __future__ import annotations

import re
from pathlib import Path

REPO_ROOT = Path(__file__).resolve().parent.parent
INDEX_HTML = REPO_ROOT / "server" / "static" / "index.html"


def _read_index_html() -> str:
    return INDEX_HTML.read_text(encoding="utf-8")


def _extract_function_body(src: str, fn_name: str) -> str:
    needle = f"function {fn_name}("
    start = src.find(needle)
    assert start != -1, f"{fn_name} not found in index.html"
    brace = src.find("{", start)
    assert brace != -1
    depth = 0
    for i in range(brace, len(src)):
        c = src[i]
        if c == "{":
            depth += 1
        elif c == "}":
            depth -= 1
            if depth == 0:
                return src[brace : i + 1]
    raise AssertionError(f"unbalanced braces in {fn_name}")


def test_select_project_syncs_url_via_history_replaceState():
    body = _extract_function_body(_read_index_html(), "selectProject")
    assert "history.replaceState" in body, (
        "selectProject must call history.replaceState to keep the URL in "
        "sync with state.projectId — otherwise Copy link shares a URL for "
        "the previous project (e-1275 regression)."
    )


def test_select_project_uses_replaceState_not_pushState_for_project_switch():
    body = _extract_function_body(_read_index_html(), "selectProject")
    assert not re.search(
        r"history\.pushState\s*\([^)]*['\"][^'\"]*\?project=", body
    ), (
        "selectProject must use history.replaceState, not pushState, for "
        "the project-id URL sync. pushState would let Back silently rebind "
        "to the previous project."
    )


def test_select_project_writes_new_project_id_into_search_param():
    body = _extract_function_body(_read_index_html(), "selectProject")
    assert "URLSearchParams" in body, (
        "selectProject must build the new URL via URLSearchParams so that "
        "other query params and the hash are preserved across switches."
    )
    assert "params.set('project'" in body or 'params.set("project"' in body, (
        "selectProject must call params.set('project', projectId) on the "
        "URLSearchParams instance."
    )


def test_select_project_preserves_hash_when_rewriting_url():
    body = _extract_function_body(_read_index_html(), "selectProject")
    assert "window.location.hash" in body, (
        "selectProject's URL sync must preserve window.location.hash so "
        "active deep links (#doc/..., #ms/..., #entry/...) survive a "
        "project switch."
    )


def test_select_project_url_sync_is_idempotent():
    body = _extract_function_body(_read_index_html(), "selectProject")
    assert re.search(
        r"params\.get\(\s*['\"]project['\"]\s*\)\s*!==\s*projectId", body
    ), (
        "selectProject must guard the replaceState write with a "
        "`params.get('project') !== projectId` check so it's a no-op when "
        "the URL already matches the new project id."
    )
