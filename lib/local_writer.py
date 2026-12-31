from __future__ import annotations

import hashlib
import json
import os
import tempfile
from typing import Any, Callable, Optional, Tuple

from _file_lock import lock_exclusive, unlock


def state_bytes(data: dict) -> bytes:
    return (json.dumps(data, indent=2, ensure_ascii=False) + "\n").encode("utf-8")


def hash_bytes(b: bytes) -> str:
    return hashlib.md5(b).hexdigest()


def _atomic_replace_bytes(project_file: str, out: bytes) -> None:
    target_dir = os.path.dirname(project_file) or "."
    fd, tmp_path = tempfile.mkstemp(
        dir=target_dir,
        prefix=os.path.basename(project_file) + ".",
        suffix=".tmp",
    )
    try:
        with os.fdopen(fd, "wb") as tf:
            tf.write(out)
            tf.flush()
            os.fsync(tf.fileno())
        os.replace(tmp_path, project_file)
        tmp_path = None
    finally:
        if tmp_path is not None and os.path.exists(tmp_path):
            os.unlink(tmp_path)


MIRROR_UNCHANGED = "unchanged"
MIRROR_CREATED = "created"
MIRROR_REFRESHED = "refreshed"
MIRROR_FAILED = "failed"


def write_mirror_if_changed(project_file: str, data: dict) -> str:
    payload = state_bytes(data)
    existed = os.path.exists(project_file)
    try:
        with open(project_file, "rb") as f:
            if f.read() == payload:
                return MIRROR_UNCHANGED
    except OSError:
        pass
    try:
        target_dir = os.path.dirname(project_file)
        if target_dir:
            os.makedirs(target_dir, exist_ok=True)
        _atomic_replace_bytes(project_file, payload)
    except OSError:
        return MIRROR_FAILED
    return MIRROR_REFRESHED if existed else MIRROR_CREATED


def atomic_apply(
    project_file: str,
    mutate: Callable[[dict], Tuple[dict, Any]],
    *,
    baseline: Optional[str] = None,
    validate: bool = False,
) -> Tuple[Any, str]:
    from store_api import ConflictError

    lock_path = project_file + ".lock"
    lock_f = open(lock_path, "a+", encoding="utf-8")
    try:
        lock_exclusive(lock_f)

        with open(project_file, "rb") as rf:
            raw = rf.read()

        current_hash = hash_bytes(raw) if raw.strip() else None
        if baseline is not None and current_hash != baseline:
            raise ConflictError(
                "Local project.json changed since it was read — aborting to "
                "avoid overwriting another session's changes. Re-run the "
                "command. (Stop-gap detection; the full concurrency fix is the "
                "SQLite store, ms-148 e-5411.)"
            )

        data = json.loads(raw) if raw.strip() else {}
        new_data, result = mutate(data)

        if validate:
            import core
            core.validate_project(new_data)

        out = state_bytes(new_data)
        _atomic_replace_bytes(project_file, out)
        return result, hash_bytes(out)
    finally:
        unlock(lock_f)
        lock_f.close()
