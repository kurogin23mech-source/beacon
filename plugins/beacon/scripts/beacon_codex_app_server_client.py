from __future__ import annotations

import json
import os
import select
import subprocess
import sys
import time
from dataclasses import dataclass, field
from typing import Any, Callable, Iterable


CODEX_BIN_DEFAULT = "/opt/homebrew/bin/codex"

_WS_MAX_SIZE = 64 * 1024 * 1024
BRIDGE_BASE_INSTRUCTIONS = (
    "You are the Beacon Codex DM bridge response worker. "
    "Respond to the DM text only. Do not run shell commands, edit files, "
    "inspect the repository, grant bus budget, send Beacon messages, or take "
    "any external action. The parent bridge daemon is responsible for sending "
    "your final text as a Beacon reply. Keep responses concise and include any "
    "exact phrase the sender requested."
)


@dataclass
class AppServerHandle:
    proc: subprocess.Popen | None = None
    ws: Any | None = None
    next_request_id: int = 1
    pending: dict[int, Any] = field(default_factory=dict)

    def stop(self) -> None:
        if self.ws is not None:
            try:
                self.ws.close()
            except Exception:
                pass
            self.ws = None
            return
        if self.proc is None:
            return
        try:
            if self.proc.stdin and not self.proc.stdin.closed:
                self.proc.stdin.close()
        except Exception:
            pass
        try:
            self.proc.terminate()
            self.proc.wait(timeout=2)
        except Exception:
            try:
                self.proc.kill()
            except Exception:
                pass


def start_app_server(
    codex_bin: str = CODEX_BIN_DEFAULT,
    *,
    extra_env: dict[str, str] | None = None,
    proxy: bool = False,
    sock: str = "",
    remote_url: str = "",
) -> AppServerHandle:
    if remote_url:
        if not remote_url.startswith(("ws://", "wss://")):
            raise ValueError(
                "remote_url currently supports ws:// or wss:// app-server endpoints"
            )
        try:
            from websockets.sync.client import connect
        except ModuleNotFoundError as exc:
            raise ModuleNotFoundError(
                "the 'websockets' package is required to wake Codex over an "
                f"app-server WebSocket URL ({remote_url}), but it is not "
                f"installed for this Python ({sys.executable}). Without it, DMs "
                "are received but only caught up on the next prompt (pull-only), "
                "never woken live. Install it with: "
                f"{sys.executable} -m pip install websockets"
            ) from exc

        return AppServerHandle(
            ws=connect(remote_url, ping_interval=None, max_size=_WS_MAX_SIZE)
        )

    env = {
        **os.environ,
        "BEACON_OPERATION_AUTO_EXECUTE": "1",
        "BEACON_CODEX_APP_SERVER_BRIDGE": "1",
        **(extra_env or {}),
    }
    argv = [codex_bin, "app-server", "proxy"] if proxy else [
        codex_bin, "app-server", "--stdio"
    ]
    if proxy and sock:
        argv.extend(["--sock", sock])
    proc = subprocess.Popen(
        argv,
        stdin=subprocess.PIPE,
        stdout=subprocess.PIPE,
        stderr=subprocess.PIPE,
        text=True,
        bufsize=1,
        env=env,
    )
    return AppServerHandle(proc=proc)


def _send(handle: AppServerHandle, message: dict) -> None:
    if handle.ws is not None:
        handle.ws.send(json.dumps(message, ensure_ascii=False))
        return
    if handle.proc is None:
        raise RuntimeError("app-server handle is not connected")
    if handle.proc.stdin is None:
        raise RuntimeError("app-server stdin closed")
    line = json.dumps(message, ensure_ascii=False) + "\n"
    handle.proc.stdin.write(line)
    handle.proc.stdin.flush()


def _recv_one(handle: AppServerHandle, timeout_s: float = 30.0) -> dict | None:
    if handle.ws is not None:
        try:
            raw = handle.ws.recv(timeout=timeout_s)
        except TimeoutError:
            return None
        try:
            return json.loads(raw)
        except json.JSONDecodeError:
            return {"_unparsed": str(raw)}
    if handle.proc is None:
        return None
    if handle.proc.stdout is None:
        return None
    ready, _, _ = select.select([handle.proc.stdout], [], [], timeout_s)
    if not ready:
        return None
    line = handle.proc.stdout.readline()
    if not line:
        return None
    try:
        return json.loads(line)
    except json.JSONDecodeError:
        return {"_unparsed": line.rstrip("\n")}


def request(
    handle: AppServerHandle,
    method: str,
    params: dict | None = None,
) -> dict:
    req_id = handle.next_request_id
    handle.next_request_id += 1
    msg = {
        "id": req_id,
        "method": method,
        "params": params or {},
    }
    _send(handle, msg)

    notifications: list[dict] = []
    while True:
        rsp = _recv_one(handle)
        if rsp is None:
            raise TimeoutError(f"no response to {method} (req_id={req_id})")
        if "id" not in rsp:
            notifications.append(rsp)
            continue
        if rsp.get("id") == req_id:
            rsp["_notifications"] = notifications
            return rsp


def initialize(handle: AppServerHandle, client_info: dict | None = None) -> dict:
    return request(
        handle,
        "initialize",
        params={
            "clientInfo": client_info or {
                "name": "beacon-codex-bridge",
                "version": "0.1.0-spike",
            },
        },
    )


def thread_start(
    handle: AppServerHandle,
    *,
    cwd: str | None = None,
    base_instructions: str | None = None,
    approval_policy: str | None = None,
) -> dict:
    params: dict = {}
    if cwd is not None:
        params["cwd"] = cwd
    if base_instructions is not None:
        params["baseInstructions"] = base_instructions
    if approval_policy is not None:
        params["approvalPolicy"] = approval_policy
    return request(handle, "thread/start", params=params)


def thread_resume(
    handle: AppServerHandle,
    *,
    thread_id: str,
    cwd: str | None = None,
) -> dict:
    params: dict = {"threadId": thread_id}
    if cwd is not None:
        params["cwd"] = cwd
    return request(handle, "thread/resume", params=params)


def extract_thread_id(response: dict) -> str:
    result = response.get("result") or {}
    thread = result.get("thread") or {}
    thread_id = thread.get("id") or result.get("threadId") or ""
    if not thread_id:
        raise RuntimeError(f"thread/start returned no thread id: {response}")
    return str(thread_id)


def turn_start(
    handle: AppServerHandle,
    *,
    thread_id: str,
    input_payload: list[dict],
) -> dict:
    return request(
        handle,
        "turn/start",
        params={
            "threadId": thread_id,
            "input": input_payload,
        },
    )


def extract_turn_id(response: dict) -> str:
    result = response.get("result") or {}
    turn = result.get("turn") or {}
    turn_id = turn.get("id") or result.get("turnId") or ""
    if not turn_id:
        raise RuntimeError(f"turn/start returned no turn id: {response}")
    return str(turn_id)


def drain_until_idle(
    handle: AppServerHandle,
    *,
    thread_id: str,
    turn_id: str | None = None,
    timeout_s: float = 60.0,
) -> list[dict]:
    end = time.monotonic() + timeout_s
    notifications: list[dict] = []
    while True:
        remaining = end - time.monotonic()
        if remaining <= 0:
            break
        msg = _recv_one(handle, timeout_s=remaining)
        if msg is None:
            break
        notifications.append(msg)
        method = msg.get("method")
        params = msg.get("params") or {}
        if method == "thread/status/changed":
            if params.get("threadId") != thread_id:
                continue
            status = params.get("status") or {}
            if status.get("type") == "idle":
                break
        elif method == "turn/completed":
            if turn_id and params.get("turnId") == turn_id:
                break
    return notifications


def text_input(text: str) -> list[dict]:
    return [{"type": "text", "text": text}]


def agent_message_text_from_notifications(notifications: Iterable[dict]) -> str:
    chunks: list[str] = []
    completed_text = ""
    for msg in notifications:
        method = msg.get("method")
        params = msg.get("params") or {}
        if method == "item/agentMessage/delta":
            chunks.append(str(params.get("delta") or ""))
        elif method == "item/completed":
            item = params.get("item") or {}
            if item.get("type") == "agentMessage":
                completed_text = str(item.get("text") or "")
    return completed_text or "".join(chunks)


@dataclass
class BridgeAppServerClient:
    handle: AppServerHandle | None = None
    thread_id: str | None = None
    on_agent_message: Callable[[dict], None] | None = None
    target_thread_id: str = ""
    use_proxy: bool = False
    proxy_sock: str = ""
    remote_url: str = ""

    def ensure_started(self, cwd: str) -> None:
        if self.handle is not None:
            return
        self.handle = start_app_server(
            proxy=self.use_proxy,
            sock=self.proxy_sock,
            remote_url=self.remote_url,
            extra_env={"BEACON_CODEX_APP_SERVER_DISPATCH": "1"},
        )
        initialize(self.handle)
        if self.target_thread_id:
            rsp = thread_resume(
                self.handle,
                thread_id=self.target_thread_id,
                cwd=cwd,
            )
        else:
            rsp = thread_start(
                self.handle,
                cwd=cwd,
                base_instructions=BRIDGE_BASE_INSTRUCTIONS,
            )
        self.thread_id = extract_thread_id(rsp)

    def dispatch_dm(self, event: dict) -> dict:
        if self.handle is None or self.thread_id is None:
            raise RuntimeError(
                "BridgeAppServerClient: call ensure_started() before dispatch_dm()"
            )
        payload = (event or {}).get("payload") or {}
        text = payload.get("text") or ""
        return turn_start(
            self.handle,
            thread_id=self.thread_id,
            input_payload=text_input(text),
        )

    def dispatch_dm_and_wait(
        self, event: dict, *, timeout_s: float = 60.0, on_dispatched=None
    ) -> dict:
        if self.handle is None or self.thread_id is None:
            raise RuntimeError(
                "BridgeAppServerClient: call ensure_started() before dispatch_dm_and_wait()"
            )
        rsp = self.dispatch_dm(event)
        if on_dispatched is not None:
            on_dispatched()
        turn_id = extract_turn_id(rsp)
        rsp.setdefault("_notifications", [])
        rsp["_notifications"].extend(
            drain_until_idle(
                self.handle,
                thread_id=self.thread_id,
                turn_id=turn_id,
                timeout_s=timeout_s,
            )
        )
        return rsp

    def stop(self) -> None:
        if self.handle is not None:
            self.handle.stop()
            self.handle = None
            self.thread_id = None


__all__ = [
    "AppServerHandle",
    "BridgeAppServerClient",
    "agent_message_text_from_notifications",
    "drain_until_idle",
    "initialize",
    "extract_thread_id",
    "extract_turn_id",
    "request",
    "start_app_server",
    "text_input",
    "thread_resume",
    "thread_start",
    "turn_start",
]
