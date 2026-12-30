from __future__ import annotations

import pathlib

REPO_ROOT = pathlib.Path(__file__).resolve().parent.parent
WEB_INDEX = REPO_ROOT / "server" / "static" / "index.html"
DESKTOP_INDEX = REPO_ROOT / "desktop" / "dist" / "index.html"


def _read(path):
    return path.read_text(encoding="utf-8")


class TestOrgOverviewUiPresent:
    def setup_method(self, _method):
        self.web = _read(WEB_INDEX)
        self.desktop = _read(DESKTOP_INDEX)

    def test_datasource_loaders_present(self):
        for src, label in [(self.web, "web"), (self.desktop, "desktop")]:
            assert "loadOrgs:" in src, f"loadOrgs missing in {label}"
            assert "loadOrgOverviews:" in src, f"loadOrgOverviews missing in {label}"

    def test_web_consumes_overview_endpoint(self):
        assert "/api/orgs/${encodeURIComponent(oid)}/overview" in self.web, \
            "web must consume the overview endpoint"
        assert "'/api/orgs'" in self.web, "web must consume the org list endpoint"

    def test_render_helper_present(self):
        for src, label in [(self.web, "web"), (self.desktop, "desktop")]:
            assert "_renderSettingsOrgsSection" in src, \
                f"org overview render helper missing in {label}"
            assert "${_renderSettingsOrgsSection()}" in src, \
                f"org overview section not wired into members tab in {label}"

    def test_overview_section_is_read_only(self):
        marker = "function _renderSettingsOrgsSection()"
        start = self.web.index(marker)
        nxt = self.web.find("\nfunction ", start + len(marker))
        body = self.web[start:nxt if nxt != -1 else len(self.web)]
        assert "data-action" not in body, (
            "org overview は read-only。data-action を持たせない "
            "(SPEC 方針5: 書き込みは CLI / AI 代行)"
        )

    def test_team_org_only_filter(self):
        assert "org-t-" in self.web
