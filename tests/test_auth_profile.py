from __future__ import annotations

import json
import os
import sys
from pathlib import Path

import pytest

sys.path.insert(0, os.path.join(os.path.dirname(__file__), "..", "lib"))

import auth
import profile as _profile


@pytest.fixture
def fake_profile_factory(tmp_path: Path):
    def make(name: str = "default", *, api_url: str = "https://example.com",
             with_firebase: bool = False) -> _profile.Profile:
        pdir = tmp_path / "profiles" / name
        pdir.mkdir(parents=True, exist_ok=True)
        fc_path = pdir / "firebase_config.json"
        if with_firebase:
            fc_path.write_text(json.dumps({"apiKey": "fake-key-from-profile"}),
                               encoding="utf-8")
        return _profile.Profile(
            name=name,
            api_url=api_url,
            credentials_path=pdir / "credentials.json",
            firebase_config_path=fc_path if with_firebase else None,
            backend_type="gcp",
            extra={},
        )

    return make


@pytest.fixture
def patch_resolve_active(monkeypatch):
    def install(p: _profile.Profile):
        monkeypatch.setattr(
            _profile, "resolve_active_profile",
            lambda cli_arg=None, cwd=None: p,
        )
        return p

    return install


def test_credentials_path_returns_active_profile_credentials(
    fake_profile_factory, patch_resolve_active
):
    p = patch_resolve_active(fake_profile_factory(name="default"))
    assert auth._credentials_path() == p.credentials_path


def test_credentials_path_changes_when_profile_changes(
    fake_profile_factory, patch_resolve_active
):
    a = patch_resolve_active(fake_profile_factory(name="default"))
    first = auth._credentials_path()
    assert first == a.credentials_path

    b = patch_resolve_active(fake_profile_factory(name="other"))
    second = auth._credentials_path()
    assert second == b.credentials_path
    assert first != second


def test_firebase_config_prefers_profile_local(
    fake_profile_factory, patch_resolve_active
):
    p = patch_resolve_active(
        fake_profile_factory(name="default", with_firebase=True)
    )
    resolved = auth._firebase_config_path()
    assert resolved == p.firebase_config_path
    parsed = json.loads(Path(resolved).read_text(encoding="utf-8"))
    assert parsed.get("apiKey") == "fake-key-from-profile"


def test_firebase_config_falls_back_to_bundled_when_profile_has_none(
    fake_profile_factory, patch_resolve_active
):
    patch_resolve_active(
        fake_profile_factory(name="default", with_firebase=False)
    )
    resolved = auth._firebase_config_path()
    if auth._BUNDLED_FIREBASE_CONFIG_PATH.exists():
        assert resolved == auth._BUNDLED_FIREBASE_CONFIG_PATH
    else:
        assert resolved is None


def test_firebase_config_returns_none_when_neither_exists(
    monkeypatch, fake_profile_factory, patch_resolve_active
):
    patch_resolve_active(
        fake_profile_factory(name="default", with_firebase=False)
    )
    monkeypatch.setattr(
        auth, "_BUNDLED_FIREBASE_CONFIG_PATH",
        Path("/nonexistent/path/to/firebase_config.json"),
    )
    assert auth._firebase_config_path() is None


def test_legacy_module_constants_removed():
    assert not hasattr(auth, "BEACON_HOME"), \
        "auth.BEACON_HOME must be removed — use _credentials_path().parent"
    assert not hasattr(auth, "CREDENTIALS_PATH"), \
        "auth.CREDENTIALS_PATH must be removed — use _credentials_path()"
    assert not hasattr(auth, "FIREBASE_CONFIG_PATH"), \
        "auth.FIREBASE_CONFIG_PATH must be removed — use _firebase_config_path()"


def test_beacon_profile_env_switches_credentials_location(tmp_path, monkeypatch):
    monkeypatch.setenv("BEACON_HOME", str(tmp_path))

    monkeypatch.setenv("BEACON_PROFILE", "default")
    default_path = auth._credentials_path()
    assert default_path == tmp_path / "profiles" / "default" / "credentials.json"

    monkeypatch.setenv("BEACON_PROFILE", "alt")
    alt_path = auth._credentials_path()
    assert alt_path == tmp_path / "profiles" / "alt" / "credentials.json"
    assert alt_path != default_path
