from __future__ import annotations

import json
import os
import re
import shutil
import time
from dataclasses import dataclass, field
from pathlib import Path
from typing import Optional


def _beacon_home() -> Path:
    return Path(os.environ.get("BEACON_HOME") or (Path.home() / ".beacon"))


DEFAULT_PROFILE = "default"
DEFAULT_API_URL = "https://beacon-ai.dev"
LEGACY_BACKUP_SUFFIX = ".pre-profile-backup"
MIGRATION_MARKER_NAME = ".migrated_from_legacy"

_PROFILE_NAME_RE = re.compile(r"^[a-z0-9][a-z0-9-]{0,62}$")


class ProfileError(Exception):
    pass


@dataclass
class Profile:
    name: str
    api_url: str
    credentials_path: Path
    firebase_config_path: Optional[Path] = None
    backend_type: str = "gcp"
    extra: dict = field(default_factory=dict)

    @property
    def directory(self) -> Path:
        return self.credentials_path.parent

    def credentials_exist(self) -> bool:
        return self.credentials_path.exists()


def validate_profile_name(name: str) -> None:
    if not isinstance(name, str) or not _PROFILE_NAME_RE.match(name):
        raise ProfileError(
            f"Invalid profile name {name!r}: must be 1-63 chars, lowercase "
            f"alphanumeric with hyphens, starting with alphanumeric"
        )


def _read_cwd_cloud_json(cwd: Path) -> dict:
    cloud_json = cwd / ".beacon" / "cloud.json"
    if not cloud_json.exists():
        return {}
    try:
        with open(cloud_json, "r", encoding="utf-8") as f:
            data = json.load(f)
        return data if isinstance(data, dict) else {}
    except (OSError, json.JSONDecodeError):
        return {}


def resolve_profile_name(
    cli_arg: Optional[str] = None,
    cwd: Optional[Path] = None,
) -> str:
    if cli_arg:
        validate_profile_name(cli_arg)
        return cli_arg

    env_val = os.environ.get("BEACON_PROFILE")
    if env_val:
        validate_profile_name(env_val)
        return env_val

    cwd = cwd if cwd is not None else Path.cwd()
    cloud = _read_cwd_cloud_json(cwd)
    profile = cloud.get("profile")
    if profile:
        validate_profile_name(profile)
        return profile

    return DEFAULT_PROFILE


def _profile_dir(name: str) -> Path:
    return _beacon_home() / "profiles" / name


def _legacy_credentials_path() -> Path:
    return _beacon_home() / "credentials.json"


def _maybe_silent_migrate_default() -> None:
    legacy = _legacy_credentials_path()
    if not legacy.exists():
        return

    target_dir = _profile_dir(DEFAULT_PROFILE)
    if target_dir.exists():
        return

    try:
        target_dir.mkdir(parents=True, exist_ok=True)
        target = target_dir / "credentials.json"
        shutil.copy2(legacy, target)

        backup = legacy.with_suffix(legacy.suffix + LEGACY_BACKUP_SUFFIX)
        if not backup.exists():
            shutil.move(str(legacy), str(backup))

        marker = target_dir / MIGRATION_MARKER_NAME
        marker.write_text(
            f"migrated_at={int(time.time())}\nfrom={legacy}\n",
            encoding="utf-8",
        )
    except OSError:
        pass


def _resolve_api_url(profile_config: dict, cwd: Path) -> str:
    env_url = os.environ.get("BEACON_API_URL")
    if env_url:
        return env_url.rstrip("/")

    cloud = _read_cwd_cloud_json(cwd)
    cloud_profile = cloud.get("profile")

    profile_is_explicit_non_default = (
        isinstance(cloud_profile, str)
        and cloud_profile
        and cloud_profile != DEFAULT_PROFILE
    )

    if not profile_is_explicit_non_default and cloud.get("api_url"):
        return str(cloud["api_url"]).rstrip("/")

    if profile_config.get("api_url"):
        return str(profile_config["api_url"]).rstrip("/")

    return DEFAULT_API_URL


def load_profile(name: str, cwd: Optional[Path] = None) -> Profile:
    validate_profile_name(name)
    cwd = cwd if cwd is not None else Path.cwd()

    if name == DEFAULT_PROFILE:
        _maybe_silent_migrate_default()

    pdir = _profile_dir(name)

    profile_config: dict = {}
    profile_json = pdir / "profile.json"
    if profile_json.exists():
        try:
            with open(profile_json, "r", encoding="utf-8") as f:
                loaded = json.load(f)
            if isinstance(loaded, dict):
                profile_config = loaded
        except (OSError, json.JSONDecodeError):
            profile_config = {}

    api_url = _resolve_api_url(profile_config, cwd)
    credentials_path = pdir / "credentials.json"
    firebase_config_path = pdir / "firebase_config.json"

    backend_type = str(profile_config.get("backend_type", "gcp"))
    extra = {
        k: v
        for k, v in profile_config.items()
        if k not in ("api_url", "backend_type")
    }

    return Profile(
        name=name,
        api_url=api_url,
        credentials_path=credentials_path,
        firebase_config_path=(
            firebase_config_path if firebase_config_path.exists() else None
        ),
        backend_type=backend_type,
        extra=extra,
    )


def resolve_active_profile(
    cli_arg: Optional[str] = None,
    cwd: Optional[Path] = None,
) -> Profile:
    cwd = cwd if cwd is not None else Path.cwd()
    name = resolve_profile_name(cli_arg=cli_arg, cwd=cwd)
    return load_profile(name, cwd=cwd)


def list_profiles() -> list[str]:
    profiles_root = _beacon_home() / "profiles"
    if not profiles_root.exists():
        return []
    return sorted([p.name for p in profiles_root.iterdir() if p.is_dir()])


def list_logged_in_profiles() -> list[str]:
    out: list[str] = []
    profiles_root = _beacon_home() / "profiles"
    if profiles_root.exists():
        for p in sorted(profiles_root.iterdir()):
            if p.is_dir() and (p / "credentials.json").exists():
                out.append(p.name)
    if DEFAULT_PROFILE not in out and _legacy_credentials_path().exists():
        out.append(DEFAULT_PROFILE)
    return sorted(out)


def prompt_choose_profile(
    candidates: list[str],
    *,
    input_fn=None,
    output_fn=print,
    default: Optional[str] = None,
) -> str:
    if not candidates:
        return DEFAULT_PROFILE
    if len(candidates) == 1:
        return candidates[0]

    default = default if default in candidates else candidates[0]

    if input_fn is None:
        input_fn = input

    output_fn("Multiple Beacon profiles are logged in:")
    for i, name in enumerate(candidates, 1):
        marker = " (default)" if name == default else ""
        output_fn(f"  {i}. {name}{marker}")
    try:
        raw = input_fn(f"Which profile should this project use? [{default}]: ")
    except EOFError:
        raw = ""
    raw = (raw or "").strip()
    if not raw:
        return default
    if raw.isdigit():
        idx = int(raw) - 1
        if 0 <= idx < len(candidates):
            return candidates[idx]
    if raw in candidates:
        return raw
    output_fn(f"Invalid choice {raw!r}, using {default}")
    return default
