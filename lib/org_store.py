from __future__ import annotations

import json
import os


def get_org_dir() -> str:
    custom = os.environ.get("BEACON_ORGS_DIR")
    if custom:
        return os.path.expanduser(custom)
    return os.path.expanduser("~/.beacon/orgs")


def _path_for(org_id: str) -> str:
    return os.path.join(get_org_dir(), f"{org_id}.json")


def load_org(org_id: str) -> dict | None:
    if not org_id:
        return None
    path = _path_for(org_id)
    if not os.path.exists(path):
        return None
    with open(path, "r", encoding="utf-8") as f:
        return json.load(f)


def save_org(org: dict) -> None:
    org_id = org.get("org_id")
    if not org_id:
        raise ValueError("org doc missing org_id")
    os.makedirs(get_org_dir(), exist_ok=True)
    with open(_path_for(org_id), "w", encoding="utf-8") as f:
        json.dump(org, f, indent=2, ensure_ascii=False)
        f.write("\n")


def delete_org(org_id: str) -> bool:
    if not org_id:
        return False
    path = _path_for(org_id)
    if not os.path.exists(path):
        return False
    os.remove(path)
    return True


def list_orgs(*, user_id: str | None = None) -> list[dict]:
    import org as org_mod
    d = get_org_dir()
    if not os.path.isdir(d):
        return []
    out: list[dict] = []
    for fname in os.listdir(d):
        if not fname.endswith(".json"):
            continue
        try:
            with open(os.path.join(d, fname), "r", encoding="utf-8") as f:
                org = json.load(f)
        except (OSError, json.JSONDecodeError):
            continue
        if user_id and not org_mod.is_org_member(org, user_id):
            continue
        out.append(org)
    out.sort(key=lambda x: (x.get("created_at", ""), x.get("org_id", "")),
             reverse=True)
    return out
