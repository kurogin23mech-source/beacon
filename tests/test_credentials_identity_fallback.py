from __future__ import annotations

import base64
import json
import os
import sys
import tempfile
from pathlib import Path

import pytest


sys.path.insert(0, os.path.join(os.path.dirname(__file__), "..", "lib"))


def _encode_payload(payload: dict) -> str:
    data = json.dumps(payload, separators=(",", ":")).encode("utf-8")
    return base64.urlsafe_b64encode(data).rstrip(b"=").decode("ascii")


def _bcli_token(sub: str, email: str) -> str:
    payload_b64 = _encode_payload({"sub": sub, "email": email, "exp": 9999999999})
    return f"bcli.{payload_b64}.dummy_sig_hex"


def _jwt_token(sub: str, email: str) -> str:
    header_b64 = _encode_payload({"alg": "RS256", "typ": "JWT"})
    payload_b64 = _encode_payload({"sub": sub, "email": email, "exp": 9999999999})
    return f"{header_b64}.{payload_b64}.dummy_sig"


@pytest.fixture
def isolated_home(tmp_path, monkeypatch):
    fake_beacon = tmp_path / "beacon-home"
    fake_beacon.mkdir()
    monkeypatch.setenv("BEACON_HOME", str(fake_beacon))
    for k in ("BEACON_USER_ID", "BEACON_USER_EMAIL", "BEACON_SESSION_ID",
              "BEACON_PROFILE"):
        monkeypatch.delenv(k, raising=False)
    return fake_beacon


def _write_credentials(beacon_home: Path, profile: str, token: str, email: str) -> None:
    profile_dir = beacon_home / "profiles" / profile
    profile_dir.mkdir(parents=True, exist_ok=True)
    (profile_dir / "credentials.json").write_text(json.dumps({
        "token": token,
        "email": email,
        "web_auth": True,
    }))


def _write_legacy_credentials(beacon_home: Path, token: str, email: str) -> None:
    beacon_home.mkdir(parents=True, exist_ok=True)
    (beacon_home / "credentials.json").write_text(json.dumps({
        "token": token,
        "email": email,
        "web_auth": True,
    }))


def test_credentials_fallback_reads_email_and_user_id_from_bcli_token(isolated_home):
    _write_credentials(
        isolated_home, "default",
        token=_bcli_token("uid-fork-1", "fork@example.com"),
        email="fork@example.com",
    )
    import importlib
    for modname in ("commands",):
        if modname in sys.modules:
            importlib.reload(sys.modules[modname])
    import commands
    uid, email = commands._read_credentials_for_identity()
    assert uid == "uid-fork-1"
    assert email == "fork@example.com"


def test_credentials_fallback_reads_standard_jwt(isolated_home):
    _write_credentials(
        isolated_home, "default",
        token=_jwt_token("google-sub-12345", "google@example.com"),
        email="google@example.com",
    )
    import importlib
    for modname in ("commands",):
        if modname in sys.modules:
            importlib.reload(sys.modules[modname])
    import commands
    uid, email = commands._read_credentials_for_identity()
    assert uid == "google-sub-12345"
    assert email == "google@example.com"


def test_credentials_fallback_falls_back_to_legacy_path(isolated_home):
    _write_legacy_credentials(
        isolated_home,
        token=_bcli_token("legacy-uid", "legacy@example.com"),
        email="legacy@example.com",
    )
    import importlib
    for modname in ("commands",):
        if modname in sys.modules:
            importlib.reload(sys.modules[modname])
    import commands
    uid, email = commands._read_credentials_for_identity()
    assert uid == "legacy-uid"
    assert email == "legacy@example.com"


def test_credentials_fallback_returns_empty_when_nothing_exists(isolated_home):
    import importlib
    for modname in ("commands",):
        if modname in sys.modules:
            importlib.reload(sys.modules[modname])
    import commands
    uid, email = commands._read_credentials_for_identity()
    assert uid == ""
    assert email == ""


def test_credentials_fallback_handles_malformed_json(isolated_home):
    profile_dir = isolated_home / "profiles" / "default"
    profile_dir.mkdir(parents=True, exist_ok=True)
    (profile_dir / "credentials.json").write_text("not valid json")
    import importlib
    for modname in ("commands",):
        if modname in sys.modules:
            importlib.reload(sys.modules[modname])
    import commands
    uid, email = commands._read_credentials_for_identity()
    assert uid == ""
    assert email == ""


def test_credentials_fallback_handles_empty_token(isolated_home):
    profile_dir = isolated_home / "profiles" / "default"
    profile_dir.mkdir(parents=True, exist_ok=True)
    (profile_dir / "credentials.json").write_text(json.dumps({
        "email": "noauth@example.com",
        "token": "",
    }))
    import importlib
    for modname in ("commands",):
        if modname in sys.modules:
            importlib.reload(sys.modules[modname])
    import commands
    uid, email = commands._read_credentials_for_identity()
    assert email == "noauth@example.com"
    assert uid == ""


def test_resolve_uses_env_when_both_set(isolated_home, monkeypatch):
    _write_credentials(
        isolated_home, "default",
        token=_bcli_token("creds-uid", "creds@example.com"),
        email="creds@example.com",
    )
    monkeypatch.setenv("BEACON_USER_ID", "env-uid")
    monkeypatch.setenv("BEACON_USER_EMAIL", "env@example.com")
    monkeypatch.setenv("BEACON_SESSION_ID", "sv-env-1")
    import importlib
    for modname in ("commands",):
        if modname in sys.modules:
            importlib.reload(sys.modules[modname])
    import commands
    uid, email, sid = commands._resolve_creator_identity()
    assert uid == "env-uid"
    assert email == "env@example.com"
    assert sid == "sv-env-1"


def test_resolve_partial_env_combines_with_credentials(isolated_home, monkeypatch):
    _write_credentials(
        isolated_home, "default",
        token=_bcli_token("creds-uid", "creds@example.com"),
        email="creds@example.com",
    )
    monkeypatch.setenv("BEACON_USER_EMAIL", "override@example.com")
    import importlib
    for modname in ("commands",):
        if modname in sys.modules:
            importlib.reload(sys.modules[modname])
    import commands
    uid, email, _sid = commands._resolve_creator_identity()
    assert uid == "creds-uid"
    assert email == "override@example.com"


def test_resolve_falls_back_to_whoami_when_no_env_and_no_credentials(isolated_home):
    import importlib
    for modname in ("commands",):
        if modname in sys.modules:
            importlib.reload(sys.modules[modname])
    import commands
    uid, email, sid = commands._resolve_creator_identity()
    assert uid != ""
    assert email == ""
    assert sid == ""
