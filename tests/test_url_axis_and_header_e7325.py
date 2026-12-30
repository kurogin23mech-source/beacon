from __future__ import annotations

import pathlib

REPO = pathlib.Path(__file__).resolve().parent.parent
WEB_INDEX = REPO / "server" / "static" / "index.html"


def _read(p: pathlib.Path) -> str:
    return p.read_text(encoding="utf-8")


def test_header_shows_project_name_and_tag():
    src = _read(WEB_INDEX)
    assert 'class="project-name"' in src
    assert "esc(p.name)" in src
    assert "PLATFORM.headerTag" in src


def test_set_url_for_project_view_restores_project():
    src = _read(WEB_INDEX)
    assert "function _setUrlForProjectView(projectId)" in src
    body_start = src.index("function _setUrlForProjectView")
    body = src[body_start:body_start + 800]
    assert "history.replaceState" in body
    assert "params.set('project'" in body
