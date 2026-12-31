from __future__ import annotations

import pathlib
import re

REPO_ROOT = pathlib.Path(__file__).resolve().parent.parent
WEB_INDEX = REPO_ROOT / "server" / "static" / "index.html"
DESKTOP_LAYER = REPO_ROOT / "desktop" / "layer.js"


def _read(path: pathlib.Path) -> str:
    return path.read_text(encoding="utf-8")


def _strip_line_comments(src: str) -> str:
    out = []
    for line in src.splitlines(keepends=True):
        idx = line.find("//")
        while idx != -1:
            prefix = line[:idx]
            if prefix.count('"') % 2 == 0 and prefix.count("'") % 2 == 0:
                line = prefix + "\n" if line.endswith("\n") else prefix
                break
            idx = line.find("//", idx + 2)
        out.append(line)
    return "".join(out)


def _extract_render_menu(src: str) -> str:
    m = re.search(r"async function renderMenu\s*\(\s*\)\s*\{", src)
    assert m, "renderMenu() function not found in source"
    start = m.end()
    depth = 1
    i = start
    in_string = None
    escape = False
    while i < len(src) and depth > 0:
        ch = src[i]
        if escape:
            escape = False
        elif ch == "\\" and in_string in ("'", '"', "`"):
            escape = True
        elif in_string:
            if ch == in_string:
                in_string = None
        elif ch in ("'", '"', "`"):
            in_string = ch
        elif ch == "{":
            depth += 1
        elif ch == "}":
            depth -= 1
        i += 1
    body = src[start : i - 1]
    return _strip_line_comments(body)


class TestWebUI_RenderMenuLazyFill:
    def setup_method(self, _method):
        self.src = _read(WEB_INDEX)
        self.body = _extract_render_menu(self.src)

    def test_no_await_loadprojects_before_paint(self):
        assert "await loadProjects()" not in self.body, (
            "renderMenu() must NOT await loadProjects() — that blocks the "
            "first paint and reintroduces the e-2215 freeze. Use a "
            "background .then() refill instead."
        )

    def test_no_await_loadonlinesessions_before_paint(self):
        assert "await dataSource.loadOnlineSessions()" not in self.body, (
            "renderMenu() must NOT await loadOnlineSessions() — fire it "
            "in the background and refill in place."
        )
        assert "await Promise.all([sessionLoad])" not in self.body, (
            "renderMenu() must NOT await Promise.all([sessionLoad]) — "
            "that was the e-2215 regression vector."
        )

    def test_first_paint_writes_menu_root_innerhtml(self):
        innerhtml_pos = self.body.find("root.innerHTML = `")
        assert innerhtml_pos != -1, (
            "renderMenu() must assign to `root.innerHTML` to render the "
            "shell — got something else."
        )
        loadp_pos = self.body.find("loadProjects()")
        if loadp_pos != -1:
            assert loadp_pos > innerhtml_pos, (
                "loadProjects() must be invoked AFTER the first paint "
                "(= after `root.innerHTML = ...`), not before."
            )
        loado_pos = self.body.find("dataSource.loadOnlineSessions()")
        if loado_pos != -1:
            assert loado_pos > innerhtml_pos, (
                "loadOnlineSessions() must be invoked AFTER the first "
                "paint, not before."
            )

    def test_has_placeholder_section_targets(self):
        assert 'id="menu-projects-list"' in self.body, (
            "renderMenu() must expose `id=\"menu-projects-list\"` so the "
            "background fetch can refill the Projects section in place."
        )
        assert 'id="menu-sessions-list"' in self.body, (
            "renderMenu() must expose `id=\"menu-sessions-list\"` so the "
            "background fetch can refill the Online Agents section in place."
        )

    def test_background_fill_uses_then_not_await(self):
        has_then = (
            "loadProjects().then(" in self.body
            or "dataSource.loadOnlineSessions().then(" in self.body
        )
        assert has_then, (
            "renderMenu() must invoke at least one loader via .then() so "
            "the menu paints immediately and refills in place."
        )


class TestDesktopLayer_RenderMenuLazyFill:
    def setup_method(self, _method):
        self.src = _read(DESKTOP_LAYER)
        self.body = _extract_render_menu(self.src)

    def test_no_await_invoke_list_projects_before_paint(self):
        innerhtml_pos = self.body.find("root.innerHTML = `")
        assert innerhtml_pos != -1, (
            "Tauri renderMenu() must assign root.innerHTML for the shell."
        )
        before = self.body[:innerhtml_pos]
        assert "await invoke('list_projects')" not in before, (
            "Tauri renderMenu() must NOT await invoke('list_projects') "
            "before the first paint — fire it in the background instead."
        )
        assert "await invoke('cloud_list_projects')" not in before, (
            "Tauri renderMenu() must NOT await invoke('cloud_list_projects') "
            "before the first paint."
        )

    def test_has_placeholder_section_target(self):
        assert 'id="menu-projects-body"' in self.body, (
            "Tauri renderMenu() must expose `id=\"menu-projects-body\"` "
            "for the background refill."
        )

    def test_background_fill_uses_promise_all_then(self):
        assert "Promise.all(" in self.body and ".then(" in self.body, (
            "Tauri renderMenu() must compose its two invokes via "
            "Promise.all([...]).then(...) so neither blocks the first paint."
        )
