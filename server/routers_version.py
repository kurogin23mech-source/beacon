from __future__ import annotations

import os

from fastapi import APIRouter

def make_router() -> APIRouter:
    router = APIRouter()

    @router.get("/api/version")
    def get_server_version():
        import subprocess
        try:
            from commands import __version__ as cli_version
        except Exception:
            cli_version = "unknown"

        git_rev = ""
        try:
            result = subprocess.run(
                ["git", "rev-parse", "--short", "HEAD"],
                capture_output=True, text=True, timeout=2,
                cwd=os.path.dirname(os.path.dirname(__file__)),
            )
            if result.returncode == 0:
                git_rev = result.stdout.strip()
        except (FileNotFoundError, subprocess.TimeoutExpired, OSError):
            pass

        return {"cli": cli_version, "git_rev": git_rev}

    return router
