from __future__ import annotations

import os
import subprocess
import tempfile
from pathlib import Path


DEFAULT_EXEC_SANDBOX = "read-only"


def resolve_exec_sandbox() -> str:
    return (os.environ.get("BEACON_CODEX_EXEC_SANDBOX") or DEFAULT_EXEC_SANDBOX).strip()


def build_exec_prompt(event: dict) -> str:
    payload = (event or {}).get("payload") or {}
    text = str(payload.get("text") or "").strip()
    sender = str((event or {}).get("sender_session_id") or "a teammate")
    return (
        "You are the Codex agent for this Beacon project, answering a direct "
        "message from another session while the human is away. Reply concisely "
        "and only with the message body (it is sent back verbatim as your DM "
        f"reply). Do not ask for confirmation.\n\n"
        f"From: {sender}\n"
        f"Message: {text}"
    )


def build_exec_argv(
    prompt: str,
    *,
    codex_bin: str,
    output_path: str,
    sandbox: str,
) -> list[str]:
    return [
        codex_bin,
        "exec",
        "--json",
        "--output-last-message",
        output_path,
        "-s",
        sandbox,
        "--skip-git-repo-check",
        prompt,
    ]


def notifications_from_text(text: str) -> list[dict]:
    return [
        {
            "method": "item/completed",
            "params": {"item": {"type": "agentMessage", "text": text or ""}},
        }
    ]


class ExecWorkerClient:
    thread_id = "exec-worker"

    def __init__(
        self,
        *,
        codex_bin: str = "",
        sandbox: str = "",
        timeout_s: float = 120.0,
        run_exec=None,
    ):
        self.codex_bin = codex_bin or os.environ.get("CODEX_BIN") or "codex"
        self.sandbox = sandbox or resolve_exec_sandbox()
        self.timeout_s = timeout_s
        self._run_exec = run_exec or self._default_run_exec
        self.cwd = ""

    def ensure_started(self, cwd: str) -> None:
        self.cwd = cwd or ""

    @staticmethod
    def _default_run_exec(argv, *, cwd, timeout_s):
        return subprocess.run(
            argv,
            cwd=cwd or None,
            capture_output=True,
            text=True,
            timeout=timeout_s,
        )

    def dispatch_dm_and_wait(
        self, event: dict, *, timeout_s: float = None, on_dispatched=None
    ) -> dict:
        prompt = build_exec_prompt(event)
        if on_dispatched is not None:
            on_dispatched()
        with tempfile.TemporaryDirectory(prefix="beacon-codex-exec-") as tmp:
            out_path = str(Path(tmp) / "last-message.txt")
            argv = build_exec_argv(
                prompt,
                codex_bin=self.codex_bin,
                output_path=out_path,
                sandbox=self.sandbox,
            )
            proc = self._run_exec(
                argv,
                cwd=self.cwd,
                timeout_s=timeout_s if timeout_s is not None else self.timeout_s,
            )
            rc = getattr(proc, "returncode", 1)
            if rc != 0:
                stderr = (getattr(proc, "stderr", "") or "").strip()[:240]
                raise RuntimeError(
                    f"codex exec worker failed rc={rc} stderr={stderr!r}"
                )
            try:
                text = Path(out_path).read_text(encoding="utf-8").strip()
            except OSError:
                text = (getattr(proc, "stdout", "") or "").strip()
        return {"_notifications": notifications_from_text(text)}

    def stop(self) -> None:
        return None


__all__ = [
    "DEFAULT_EXEC_SANDBOX",
    "ExecWorkerClient",
    "build_exec_argv",
    "build_exec_prompt",
    "notifications_from_text",
    "resolve_exec_sandbox",
]
