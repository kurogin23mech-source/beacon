import sys
from pathlib import Path

import pytest

pytest.importorskip("fastapi")
sys.path.insert(0, str(Path(__file__).resolve().parents[1] / "server"))


def test_the_api_description_pages_are_not_served():
    import app as app_module
    paths = {getattr(route, "path", "") for route in app_module.app.routes}
    assert not paths & {"/docs", "/redoc", "/openapi.json"}
    assert "/health" in paths
