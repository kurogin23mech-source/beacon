from __future__ import annotations

import importlib.util
from pathlib import Path

import pytest

ROOT = Path(__file__).resolve().parent.parent
WEB = ROOT / "server" / "static" / "index.html"
LAYER = ROOT / "desktop" / "layer.js"
DIST = ROOT / "desktop" / "dist" / "index.html"
BUILD = ROOT / "desktop" / "build.py"


def _load_build():
    spec = importlib.util.spec_from_file_location("_desktop_build", BUILD)
    mod = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(mod)
    return mod


@pytest.mark.skipif(not (WEB.exists() and LAYER.exists() and BUILD.exists()),
                    reason="desktop build sources not present")
def test_dist_matches_current_build_output():
    build = _load_build()
    regenerated = build.build(
        WEB.read_text(encoding="utf-8"),
        LAYER.read_text(encoding="utf-8"),
    )
    committed = DIST.read_text(encoding="utf-8")
    assert regenerated == committed, (
        "desktop/dist/index.html is stale vs its build sources "
        "(server/static/index.html SHARED block + desktop/layer.js). "
        "Rebuild it: `python3 desktop/build.py`"
    )


@pytest.mark.skipif(not (WEB.exists() and DIST.exists()),
                    reason="frontends not present")
def test_sales_projection_present_in_both_frontends():
    web = WEB.read_text(encoding="utf-8")
    dist = DIST.read_text(encoding="utf-8")
    assert "isSales" in web
    assert "isSales" in dist
