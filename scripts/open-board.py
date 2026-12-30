#!/usr/bin/env python3
from __future__ import annotations

import hashlib
import os
import re
import subprocess
import sys
import tempfile
import time

_SERVING_PREFIX = "盤を開きました: "
_URL_RE = re.compile(r"盤を開きました:\s*(https?://\S+)")

_WAIT_SECONDS = 2.5
_POLL_INTERVAL = 0.15


def _beacon_bin() -> str:
    sibling = os.path.join(
        os.path.dirname(os.path.dirname(os.path.abspath(__file__))),
        "bin",
        "beacon",
    )
    if os.path.isfile(sibling):
        return sibling
    return "beacon"


def _log_path() -> str:
    key = hashlib.sha1(os.path.abspath(".").encode("utf-8")).hexdigest()[:12]
    return os.path.join(tempfile.gettempdir(), f"beacon-view-{key}.log")


def _spawn(beacon_bin: str, log_fd) -> subprocess.Popen:
    return subprocess.Popen(
        [beacon_bin, "view"],
        stdin=subprocess.DEVNULL,
        stdout=log_fd,
        stderr=subprocess.STDOUT,
        start_new_session=True,
    )


def _scan_url(log_path: str) -> str:
    try:
        with open(log_path, encoding="utf-8", errors="replace") as f:
            m = _URL_RE.search(f.read())
        return m.group(1) if m else ""
    except OSError:
        return ""


def _spawn_why(exc: BaseException) -> str:
    return f"{type(exc).__name__}: {exc}".replace("\n", " ").strip()


def launch_and_observe(
    beacon_bin: str,
    log_path: str,
    *,
    wait_seconds: float = _WAIT_SECONDS,
    poll_interval: float = _POLL_INTERVAL,
    sleep=time.sleep,
    monotonic=time.monotonic,
) -> str:
    try:
        log_fd = open(log_path, "w", encoding="utf-8")
    except OSError:
        try:
            _spawn(beacon_bin, subprocess.DEVNULL)
        except Exception as e:
            return f"VIEWER_LAUNCH_FAILED=spawn ({_spawn_why(e)})"
        return "VIEWER_LAUNCH_UNCONFIRMED=alive (log: unavailable)"

    with log_fd:
        try:
            proc = _spawn(beacon_bin, log_fd)
        except Exception as e:
            return f"VIEWER_LAUNCH_FAILED=spawn ({_spawn_why(e)})"

    deadline = monotonic() + wait_seconds
    while monotonic() < deadline:
        rc = proc.poll()
        if rc is not None:
            url = _scan_url(log_path)
            if rc == 0 and url:
                return f"VIEWER_URL={url}"
            return f"VIEWER_LAUNCH_FAILED=exited-{rc} (log: {log_path})"
        url = _scan_url(log_path)
        if url:
            return f"VIEWER_URL={url}"
        sleep(poll_interval)
    return f"VIEWER_LAUNCH_UNCONFIRMED=alive (log: {log_path})"


def _in_cloud_container() -> bool:
    return os.environ.get("CLAUDE_CODE_REMOTE") == "true"


def main() -> int:
    if _in_cloud_container():
        print("VIEWER_SKIPPED=cloud")
        return 0
    marker = launch_and_observe(_beacon_bin(), _log_path())
    if marker:
        print(marker)
    return 0


if __name__ == "__main__":
    sys.exit(main())
