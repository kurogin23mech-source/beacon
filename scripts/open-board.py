#!/usr/bin/env python3
"""Open the Beacon board for the current project (ms-170 e-6347).

One way to see the board, regardless of how the project is backed.

History:
  * ms-85 e-3178 extracted this from the session-start Skill (Step 2.7) as a
    script (then named ``open-webui.py``), preserving the then-current
    behavior: cloud projects opened the hosted Web UI (``beacon-ai.dev``) in a
    browser, local projects launched the Tauri desktop app.
  * ms-170 e-6347 folded that branch away and renamed the script to
    ``open-board.py`` (the name ``open-webui.py`` had become the negation of
    the behavior — AX / maintainability review, 2026-09-15). ``beacon view`` is
    now the single unified viewer; its conversion layer absorbs the data source
    (local ``.beacon`` vs cloud API) behind a fixed view schema, so the same
    board renders for both. The Tauri desktop launch and the cloud/local switch
    are retired; ms-149 (repointing the desktop app's local read to SQLite) is
    thereby moot (recorded as absorbed into ms-170).

Contract of THIS launcher (only):
  * Resolve the beacon CLI of *this* install (the ``bin/beacon`` sibling;
    PATH fallback) so a shadowing ``beacon`` can't launch a different viewer.
  * Launch ``beacon view`` detached — it serves in the foreground (until
    Ctrl+C) and would hang session-start otherwise — capturing its startup
    output to a log file.
  * **Observe before announcing** (AX review, 2026-09-15): poll the log briefly
    for the board URL and emit ``VIEWER_URL=<url>`` only once we see it *and*
    the child is still alive. Never print a success marker we didn't observe,
    and keep stderr in the log so a non-opening board can be diagnosed. All
    markers share one ``KEY=VALUE`` grammar so a reader can split them uniformly:

      * ``VIEWER_URL=<url>``                          — board observed serving
      * ``VIEWER_LAUNCH_FAILED=spawn (<why>)``        — could not spawn (inline
        reason; no log because the child never started)
      * ``VIEWER_LAUNCH_FAILED=exited-<rc> (log: <path>)`` — child died at start
      * ``VIEWER_LAUNCH_UNCONFIRMED=alive (log: <path>)``  — alive but no URL
        seen within the wait
      * ``VIEWER_SKIPPED=cloud``                      — not attempted: this is a
        Claude Code cloud container, where nobody can open a localhost board
        (e-7599). This is about where we RUN, not how the project is backed — a
        cloud project on the user's own machine still opens the board.

    The launcher always prints exactly one marker (it does not fall silent).
    True silence therefore means the *script itself* never ran (install-root
    unresolved / python missing / a version-skewed install without this file) —
    a distinct condition the caller can rely on.

``beacon view`` delegates to the bundled Go viewer and opens the browser — see
``beacon view --help``. (The Python fallback board was removed in the Go
consolidation, ms-170 e-6518; the Go viewer is now the sole board producer.)
This launcher does not re-describe that (single source of truth).

Reuse (ms-170 e-7147): re-running session-start no longer piles up boards. The
viewer itself keeps a per-project note of the port it serves on, probes it for
liveness, and when a board for the same project is already up it prints that
board's serving line and exits 0 instead of starting a second one. This
launcher therefore treats "child exited 0 **and** printed a serving line" as
success — see the comment in ``launch_and_observe``. Reuse lives viewer-side
because only the viewer knows which board belongs to which project.

Always exits 0 — never blocks session-start beyond a short bounded wait.

Call sites:
  * /beacon-session-start Skill (Step 2.7)
  * /beacon-init Skill (post-creation board open)
"""
from __future__ import annotations

import hashlib
import os
import re
import subprocess
import sys
import tempfile
import time

# The board URL appears on `beacon view`'s fixed serving line, printed by the
# Go viewer (viewer/main.go) — its sole producer after the Go consolidation
# (ms-170 e-6518 removed the Python serve fallback):
#     盤を開きました: <url>
# Anchor to that exact prefix so an error URL or any other http string elsewhere
# in the merged stdout+stderr log can't be mistaken for the board URL
# (AX/maintainability review, PR #748 — the launcher↔beacon view stdout contract
# is pinned by tests against both language sources).
_SERVING_PREFIX = "盤を開きました: "
_URL_RE = re.compile(r"盤を開きました:\s*(https?://\S+)")

# Bounded wait so session-start is never held for long. beacon view flushes its
# URL line at startup, so this is normally satisfied in well under a second.
_WAIT_SECONDS = 2.5
_POLL_INTERVAL = 0.15


def _beacon_bin() -> str:
    """Resolve the beacon CLI that backs this install.

    This script is invoked as ``<install-root>/scripts/open-board.py``, so the
    sibling ``<install-root>/bin/beacon`` is the CLI belonging to the very
    install being run — preferring it avoids a shadowing ``beacon`` earlier on
    PATH launching a different viewer than the one that started this session.
    Falls back to a bare ``beacon`` (PATH) when the sibling is absent.
    """
    sibling = os.path.join(
        os.path.dirname(os.path.dirname(os.path.abspath(__file__))),
        "bin",
        "beacon",
    )
    if os.path.isfile(sibling):
        return sibling
    return "beacon"


def _log_path() -> str:
    """A stable-per-project temp log so diagnostics are findable across runs."""
    key = hashlib.sha1(os.path.abspath(".").encode("utf-8")).hexdigest()[:12]
    return os.path.join(tempfile.gettempdir(), f"beacon-view-{key}.log")


def _spawn(beacon_bin: str, log_fd) -> subprocess.Popen:
    """Detached ``beacon view``; stdout+stderr → log_fd (boundary, patchable).

    ``start_new_session`` puts the viewer in its own session so it outlives this
    launcher and the shell that ran it. Streams go to a file (not a pipe) so the
    child never blocks on a full pipe buffer once we stop reading.
    """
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
    """One-line reason for an inline spawn-failure marker (no newlines)."""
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
    """Spawn the viewer, observe its startup, return the marker line to print.

    Always returns a non-empty marker (see module docstring for the KEY=VALUE
    grammar).

    **Two facts decide success when the child is gone** (ms-170 e-7147): the exit
    code AND whether a serving line was printed. ``rc == 0`` together with a URL
    is success — that is the reuse path, where the viewer announces the board
    already serving this project and exits on purpose. ``rc != 0`` is a failure
    whatever it printed, and ``rc == 0`` with no URL is also a failure (nothing
    was announced, so the caller has nothing to open).

    This docstring said the opposite until e-7147 ("a dead child never yields
    VIEWER_URL"). That was true while every board was a long-lived server, and
    reuse made it false. It is spelled out here because a stale contract in a
    docstring reads as authoritative and would justify "fixing" the code back
    toward the bug it replaced.
    """
    try:
        log_fd = open(log_path, "w", encoding="utf-8")
    except OSError:
        # No place to log — best-effort detached spawn; we cannot observe, so we
        # report unconfirmed (never a success we didn't see).
        try:
            _spawn(beacon_bin, subprocess.DEVNULL)
        except Exception as e:
            return f"VIEWER_LAUNCH_FAILED=spawn ({_spawn_why(e)})"
        return "VIEWER_LAUNCH_UNCONFIRMED=alive (log: unavailable)"

    with log_fd:
        try:
            proc = _spawn(beacon_bin, log_fd)
        except Exception as e:
            # Don't fall silent: name the reason inline (there is no log to
            # point at because the child never started).
            return f"VIEWER_LAUNCH_FAILED=spawn ({_spawn_why(e)})"

    deadline = monotonic() + wait_seconds
    while monotonic() < deadline:
        rc = proc.poll()
        if rc is not None:
            # The child is gone. Whether that is success depends on *why*.
            #
            # Until the viewer learned to reuse an already-running board
            # (ms-170 e-7147) every board was a long-lived server, so "child
            # exited" could only mean it failed to start. Reuse broke that
            # premise: on reuse the viewer prints the serving line for the
            # board that is already up and exits 0 immediately. Reading that
            # as a failure reports a red marker for the path that works —
            # measured 2026-11-02, four of five opens came back as
            # ``exited-0`` while the board was serving fine.
            #
            # So judge on the two facts we have: the exit code, and whether a
            # serving line was actually printed. Scan once more here because
            # the URL may have landed in the same instant the child exited.
            url = _scan_url(log_path)
            if rc == 0 and url:
                return f"VIEWER_URL={url}"
            return f"VIEWER_LAUNCH_FAILED=exited-{rc} (log: {log_path})"
        url = _scan_url(log_path)
        if url:
            return f"VIEWER_URL={url}"
        sleep(poll_interval)
    # Alive but hasn't announced a URL yet — don't assert success we didn't see.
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
