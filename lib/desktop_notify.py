from __future__ import annotations

import subprocess
import sys


def _osascript_argv(title: str, message: str) -> list[str]:
    def esc(s: str) -> str:
        return s.replace("\\", "\\\\").replace('"', '\\"')

    script = (
        f'display notification "{esc(message)}" with title "{esc(title)}"'
    )
    return ["osascript", "-e", script]


def _notify_send_argv(title: str, message: str) -> list[str]:
    return ["notify-send", title, message]


def _powershell_toast_argv(title: str, message: str) -> list[str]:
    def esc(s: str) -> str:
        return s.replace("'", "''")

    ps = (
        "Add-Type -AssemblyName System.Windows.Forms;"
        "$n = New-Object System.Windows.Forms.NotifyIcon;"
        "$n.Icon = [System.Drawing.SystemIcons]::Information;"
        "$n.Visible = $true;"
        f"$n.ShowBalloonTip(5000, '{esc(title)}', '{esc(message)}', "
        "[System.Windows.Forms.ToolTipIcon]::Info);"
        "Start-Sleep -Seconds 5; $n.Dispose()"
    )
    return ["powershell", "-NoProfile", "-Command", ps]


def build_notify_command(
    title: str, message: str, *, platform: str = ""
) -> list[str] | None:
    plat = platform or sys.platform
    if plat == "darwin":
        return _osascript_argv(title, message)
    if plat.startswith("linux"):
        return _notify_send_argv(title, message)
    if plat.startswith("win") or plat == "cygwin":
        return _powershell_toast_argv(title, message)
    return None


def _default_run(argv: list[str]):
    return subprocess.run(
        argv, capture_output=True, text=True, timeout=10
    )


def notify(title: str, message: str, *, platform: str = "", run=None) -> bool:
    argv = build_notify_command(title, message, platform=platform)
    if argv is None:
        return False
    runner = run or _default_run
    try:
        proc = runner(argv)
    except Exception:
        return False
    return getattr(proc, "returncode", 1) == 0


__all__ = ["build_notify_command", "notify"]
