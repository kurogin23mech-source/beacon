#!/usr/bin/env python3
from __future__ import annotations

import argparse
import json
import os
import signal
import subprocess
import sys
import time
from pathlib import Path


def _resolve_lib_dir(install_root: Path) -> Path:
    from _install_paths import resolve_lib_dir
    return resolve_lib_dir(install_root)


def _beacon_version(install_root: Path) -> str:
    import re
    try:
        commands_py = _resolve_lib_dir(install_root) / "commands.py"
        src = commands_py.read_text(encoding="utf-8")
        m = re.search(r'__version__\s*=\s*"([^"]+)"', src)
        return m.group(1) if m else ""
    except Exception:
        return ""


def _import_modules(install_root: Path):
    lib_dir = str(_resolve_lib_dir(install_root))
    if lib_dir not in sys.path:
        sys.path.insert(0, lib_dir)
    import codex_session as cs
    import codex_receive_loop as crl
    import api_client as ac
    import bus_protocol as bp
    return cs, crl, ac, bp


def _import_app_server_client(install_root: Path):
    plugin_scripts = str(install_root / "plugins" / "beacon" / "scripts")
    if plugin_scripts not in sys.path:
        sys.path.insert(0, plugin_scripts)
    import beacon_codex_app_server_client as ac_mod
    return ac_mod


def _import_exec_worker(install_root: Path):
    plugin_scripts = str(install_root / "plugins" / "beacon" / "scripts")
    if plugin_scripts not in sys.path:
        sys.path.insert(0, plugin_scripts)
    import beacon_codex_exec_worker as ew_mod
    return ew_mod


def _import_desktop_notify(install_root: Path):
    lib_dir = str(_resolve_lib_dir(install_root))
    if lib_dir not in sys.path:
        sys.path.insert(0, lib_dir)
    import desktop_notify as dn
    return dn


def _load_cloud_config(cwd: Path) -> dict:
    path = cwd / ".beacon" / "cloud.json"
    if not path.is_file():
        raise RuntimeError(
            f"{path} not found — receive loop needs a cloud-mode project. "
            "Run `beacon cloud setup` in this cwd first."
        )
    with path.open("r", encoding="utf-8") as f:
        data = json.load(f)
    for key in ("project_id", "api_url"):
        if not data.get(key):
            raise RuntimeError(f"{path} is missing '{key}'.")

    if not data.get("id_token"):
        env_token = os.environ.get("BEACON_AUTH_TOKEN", "").strip()
        if env_token:
            data["id_token"] = env_token
    if not data.get("id_token"):
        candidates = [
            Path(os.path.expanduser("~/.beacon/credentials.json")),
        ]
        try:
            machine_path = Path(os.path.expanduser("~/.beacon/machine.json"))
            if machine_path.is_file():
                with machine_path.open("r", encoding="utf-8") as f:
                    m = json.load(f)
                active = m.get("active_profile") or m.get("profile") or ""
                if active:
                    candidates.append(
                        Path(os.path.expanduser(
                            f"~/.beacon/profiles/{active}/credentials.json"
                        ))
                    )
        except Exception:
            pass
        for cand in candidates:
            if not cand.is_file():
                continue
            try:
                with cand.open("r", encoding="utf-8") as f:
                    creds = json.load(f)
            except (OSError, json.JSONDecodeError):
                continue
            token = creds.get("token") or creds.get("id_token") or ""
            if token:
                data["id_token"] = token
                break

    if not data.get("id_token"):
        raise RuntimeError(
            "No auth token found. Run `beacon auth login` first "
            "(checked BEACON_AUTH_TOKEN, cloud.json, ~/.beacon/credentials.json)."
        )
    return data


def _pid_file(cwd: Path) -> Path:
    return cwd / ".beacon" / "codex" / "receive-loop.pid"


def _session_pointer_file(cwd: Path) -> Path:
    return cwd / ".beacon" / "codex" / "receive-loop.session.json"


def _write_pid_file(cwd: Path) -> None:
    path = _pid_file(cwd)
    path.parent.mkdir(parents=True, exist_ok=True)
    path.write_text(str(os.getpid()))


def _write_session_pointer(cwd: Path, *, session_id: str, project_id: str,
                            beacon_bin: str, codex_thread_id: str = "",
                            app_server_proxy: bool = False,
                            app_server_url: str = "",
                            beacon_version: str = "") -> None:
    path = _session_pointer_file(cwd)
    path.parent.mkdir(parents=True, exist_ok=True)
    payload = {
        "session_id": session_id,
        "project_id": project_id,
        "beacon_bin": beacon_bin,
        "beacon_version": beacon_version,
        "codex_thread_id": codex_thread_id,
        "app_server_proxy": app_server_proxy,
        "app_server_url": app_server_url,
        "written_at": _now_iso_for_pointer(),
    }
    with path.open("w", encoding="utf-8") as f:
        json.dump(payload, f, ensure_ascii=False, indent=2)


def _now_iso_for_pointer() -> str:
    from datetime import datetime, timezone
    return datetime.now(timezone.utc).strftime("%Y-%m-%dT%H:%M:%SZ")


def _pid_alive(pid: int) -> bool:
    try:
        from pid_liveness import pid_alive
    except Exception:
        return True
    return pid_alive(pid)


def _check_existing_daemon(cwd: Path) -> int:
    path = _pid_file(cwd)
    if not path.is_file():
        return 0
    try:
        pid = int(path.read_text().strip())
    except (OSError, ValueError):
        return 0
    if pid <= 0:
        return 0
    return pid if _pid_alive(pid) else 0


def main() -> int:
    parser = argparse.ArgumentParser(
        description="Codex receive-loop daemon (= ms-93 / e-2497).",
    )
    parser.add_argument("--cwd", default="", help="Override working directory.")
    parser.add_argument(
        "--install-root", default="",
        help="Beacon source checkout (defaults to script-relative).",
    )
    parser.add_argument("--once", action="store_true",
                        help="Run a single iteration and exit (= for tests).")
    parser.add_argument(
        "--app-server", action="store_true",
        help=(
            "Opt-in: also dispatch each kept DM to a long-lived "
            "`codex app-server --stdio` child (= ms-93 / e-2519 push receive). "
            "Default off keeps the pull-on-prompt path identical to before."
        ),
    )
    parser.add_argument(
        "--armed", action="store_true",
        help=(
            "Opt-in: when `--app-server` is also on, send the Codex agent "
            "reply back to the original DM sender via `beacon bus send "
            "--in-reply-to` (= ms-93 / e-2519 AC 2 + AC 6 autonomous "
            "response loop). Requires the user to have granted bus budget "
            "first (= `beacon bus budget grant N`) — armed mode does not "
            "auto-grant from inside the daemon (= preserves user intent). "
            "Has no effect without --app-server."
        ),
    )
    parser.add_argument(
        "--codex-thread-id",
        default="",
        help=(
            "Opt-in remote UX: with --app-server, resume this existing Codex "
            "app-server thread and deliver DMs as new turns on it instead of "
            "creating a response-worker thread. Env equivalent: "
            "BEACON_CODEX_THREAD_ID."
        ),
    )
    parser.add_argument(
        "--app-server-proxy",
        action="store_true",
        help=(
            "Use `codex app-server proxy` to connect to a running app-server "
            "daemon instead of spawning an ephemeral `--stdio` server. This "
            "is required when targeting a remote Codex TUI thread."
        ),
    )
    parser.add_argument(
        "--app-server-sock",
        default="",
        help=(
            "Optional Unix socket path for `codex app-server proxy --sock`. "
            "Env equivalent: BEACON_CODEX_APP_SERVER_SOCK."
        ),
    )
    parser.add_argument(
        "--app-server-url",
        default="",
        help=(
            "Connect to an already-running Codex app-server endpoint, for "
            "example ws://127.0.0.1:39988. Env equivalent: "
            "BEACON_CODEX_APP_SERVER_URL."
        ),
    )
    args = parser.parse_args()
    if not args.app_server:
        args.app_server = os.environ.get("BEACON_CODEX_APP_SERVER", "").strip() in (
            "1", "true", "yes", "on",
        )
    if not args.armed:
        args.armed = os.environ.get("BEACON_CODEX_ARMED", "").strip() in (
            "1", "true", "yes", "on",
        )
    if args.armed and not args.app_server:
        sys.stderr.write(
            "codex-receive-loop: --armed without --app-server will use the "
            "exec-worker fallback (= a separate headless `codex exec` per DM "
            "in a conservative sandbox, not your TUI).\n"
        )
    if not args.codex_thread_id:
        args.codex_thread_id = os.environ.get("BEACON_CODEX_THREAD_ID", "").strip()
    if not args.app_server_proxy:
        args.app_server_proxy = os.environ.get(
            "BEACON_CODEX_APP_SERVER_PROXY", ""
        ).strip() in ("1", "true", "yes", "on")
    if not args.app_server_sock:
        args.app_server_sock = os.environ.get(
            "BEACON_CODEX_APP_SERVER_SOCK", ""
        ).strip()
    if not args.app_server_url:
        args.app_server_url = os.environ.get(
            "BEACON_CODEX_APP_SERVER_URL", ""
        ).strip()
    if args.codex_thread_id and not args.app_server:
        sys.stderr.write(
            "codex-receive-loop: --codex-thread-id has no effect without "
            "--app-server; ignoring.\n"
        )
        args.codex_thread_id = ""
    if args.codex_thread_id and not (args.app_server_proxy or args.app_server_url):
        sys.stderr.write(
            "codex-receive-loop: --codex-thread-id should be used with "
            "--app-server-url or --app-server-proxy so the bridge reaches "
            "the same app-server as the remote TUI; falling back to a local "
            "app-server process will not wake the visible TUI.\n"
        )

    install_root = Path(args.install_root or Path(__file__).resolve().parent.parent)
    cwd = Path(args.cwd or os.getcwd())
    cs, crl, ac, bp = _import_modules(install_root)

    config = _load_cloud_config(cwd)
    project_id = config["project_id"]
    api_url = config["api_url"]
    id_token = config.get("id_token", "")

    api = ac.ApiClient(api_url, token=id_token)

    existing_pid = _check_existing_daemon(cwd)
    if existing_pid and existing_pid != os.getpid():
        sys.stderr.write(
            f"codex-receive-loop: another instance running (pid={existing_pid}).\n"
            "If you believe it is stale, remove .beacon/codex/receive-loop.pid.\n"
        )
        return 2

    session = cs.acquire_codex_session(
        project_id=project_id,
        cwd=str(cwd),
        parent_pid=os.getppid(),
        pid=os.getpid(),
        beacon_bin=os.environ.get("BEACON_BIN", ""),
    )
    session_file = cs.codex_session_path(
        project_id,
        cs.derive_stable_instance_key(str(cwd), os.getppid()),
    )

    os.environ["BEACON_BUS_SENDER"] = session.session_id

    _write_pid_file(cwd)
    _write_session_pointer(
        cwd,
        session_id=session.session_id,
        project_id=project_id,
        beacon_bin=os.environ.get("BEACON_BIN", ""),
        codex_thread_id=args.codex_thread_id,
        app_server_proxy=args.app_server_proxy,
        app_server_url=args.app_server_url,
        beacon_version=_beacon_version(install_root),
    )

    allowed_channels = crl.merge_allowed_channels(str(cwd))

    print(
        f"codex-receive-loop: started "
        f"sid={session.session_id} project={project_id} cwd={cwd}",
        flush=True,
    )
    print(
        f"codex-receive-loop: allow=[{','.join(allowed_channels)}]",
        flush=True,
    )

    app_server_client = None
    ac_mod = None
    if args.app_server or args.armed:
        try:
            ac_mod = _import_app_server_client(install_root)
        except Exception as exc:
            print(
                f"codex-receive-loop: could not import app-server client ({exc}); "
                "autonomous paths disabled, continuing with pull-on-prompt only.",
                file=sys.stderr,
                flush=True,
            )
            ac_mod = None

    if args.app_server and ac_mod is not None:
        try:
            app_server_client = ac_mod.BridgeAppServerClient(
                target_thread_id=args.codex_thread_id,
                use_proxy=args.app_server_proxy,
                proxy_sock=args.app_server_sock,
                remote_url=args.app_server_url,
            )
            app_server_client.ensure_started(cwd=str(cwd))
            mode = "remote-thread" if args.codex_thread_id else "worker-thread"
            transport = (
                "url" if args.app_server_url
                else "proxy" if args.app_server_proxy
                else "stdio"
            )
            print(
                "codex-receive-loop: app-server child started "
                f"(thread={app_server_client.thread_id} mode={mode} "
                f"transport={transport})",
                flush=True,
            )
        except Exception as exc:
            print(
                f"codex-receive-loop: app-server start failed ({exc}); "
                "trying exec-worker fallback." if args.armed else
                f"codex-receive-loop: app-server start failed ({exc}); "
                "continuing with pull-on-prompt only.",
                file=sys.stderr,
                flush=True,
            )
            app_server_client = None

    if app_server_client is None and args.armed and ac_mod is not None:
        try:
            ew_mod = _import_exec_worker(install_root)
            app_server_client = ew_mod.ExecWorkerClient()
            app_server_client.ensure_started(cwd=str(cwd))
            print(
                "codex-receive-loop: using exec-worker fallback "
                f"(sandbox={app_server_client.sandbox}, spawns a separate "
                "headless `codex exec` per DM, not your TUI).",
                flush=True,
            )
        except Exception as exc:
            print(
                f"codex-receive-loop: exec-worker fallback start failed ({exc}); "
                "continuing with pull-on-prompt only.",
                file=sys.stderr,
                flush=True,
            )
            app_server_client = None

    notify_enabled = os.environ.get(
        "BEACON_CODEX_DESKTOP_NOTIFY", ""
    ).strip() in ("1", "true", "yes", "on")
    dn = None
    if notify_enabled and app_server_client is None:
        try:
            dn = _import_desktop_notify(install_root)
            print(
                "codex-receive-loop: desktop-notification fallback on "
                "(no autonomous transport; incoming DMs pop a desktop alert).",
                flush=True,
            )
        except Exception as exc:
            print(
                f"codex-receive-loop: desktop-notify import failed ({exc}); "
                "continuing with pull-on-prompt only.",
                file=sys.stderr,
                flush=True,
            )
            dn = None
    notify_state = {"last_at": 0.0}
    NOTIFY_MIN_INTERVAL_S = 30.0

    def _on_kept_event(evt):
        if app_server_client is None:
            if dn is None:
                return
            now = time.time()
            if now - notify_state["last_at"] < NOTIFY_MIN_INTERVAL_S:
                return
            notify_state["last_at"] = now
            payload = (evt or {}).get("payload") or {}
            sender = str((evt or {}).get("sender_session_id") or "someone")[:16]
            body = str(payload.get("text") or "").replace("\n", " ")[:80]
            dn.notify("Beacon: new DM", f"from {sender}: {body}")
            return
        event_id = str((evt or {}).get("event_id") or "")

        def _ack_opened(eid):
            crl.ack_event(
                api,
                project_id=project_id,
                event_id=eid,
                stage="opened",
                recipient_session_id=session.session_id,
            )

        def _log(msg, *, err=False):
            print(msg, file=sys.stderr if err else sys.stdout, flush=True)

        try:
            res = crl.dispatch_kept_event(
                evt,
                app_server_client=app_server_client,
                agent_text_fn=ac_mod.agent_message_text_from_notifications,
                ack_fn=_ack_opened,
                armed=bool(args.armed),
                sender_session_id=session.session_id,
                beacon_bin=os.environ.get("BEACON_BIN") or "beacon",
                log=_log,
            )
            preview = (res.get("agent_text") or "").strip().replace("\n", " ")[:160]
            print(
                f"codex-receive-loop: app-server dispatched event={event_id} "
                f"agent_text_preview={preview!r}",
                flush=True,
            )
        except Exception as exc:
            print(
                f"codex-receive-loop: app-server dispatch failed: {exc}",
                file=sys.stderr,
                flush=True,
            )
            try:
                app_server_client.stop()
                app_server_client.ensure_started(cwd=str(cwd))
                print(
                    "codex-receive-loop: app-server reconnected after "
                    "dispatch failure",
                    flush=True,
                )
            except Exception as reconnect_exc:
                print(
                    "codex-receive-loop: app-server reconnect failed: "
                    f"{reconnect_exc}",
                    file=sys.stderr,
                    flush=True,
                )
            raise

    state = {
        "stop": False,
        "last_heartbeat_at": 0.0,
        "since": bp.initial_watermark_now(),
    }

    def _on_signal(_signum, _frame):
        state["stop"] = True

    signal.signal(signal.SIGINT, _on_signal)
    signal.signal(signal.SIGTERM, _on_signal)

    heartbeat_secs = int(os.environ.get("BEACON_HEARTBEAT_SECS", "5") or "5")
    poll_secs = int(os.environ.get("BEACON_POLL_SECS", "2") or "2")

    actor = {
        "machine": os.uname().nodename if hasattr(os, "uname") else "",
        "agent": "codex",
        "agent_kind": "codex",
    }

    try:
        while not state["stop"]:
            now = time.time()
            if now - state["last_heartbeat_at"] >= heartbeat_secs:
                ok = crl.heartbeat_to_server(
                    api, project_id=project_id,
                    session_id=session.session_id, actor=actor,
                    poll_interval_ms=poll_secs * 1000,
                    cwd=str(cwd),
                )
                if ok:
                    cs.heartbeat_codex_session(session_file)
                    print(
                        f"codex-receive-loop: heartbeat ok",
                        flush=True,
                    )
                else:
                    print(
                        f"codex-receive-loop: heartbeat failed (transport)",
                        file=sys.stderr,
                        flush=True,
                    )
                state["last_heartbeat_at"] = now
            latest, persisted = crl.poll_inbox_once(
                api, project_id=project_id,
                session_id=session.session_id,
                since=state["since"], cwd=str(cwd),
                allowed_channels=allowed_channels,
                on_kept_event=(
                    _on_kept_event
                    if (app_server_client is not None or dn is not None)
                    else None
                ),
                persist_kept=crl.should_persist_kept(
                    has_app_server=app_server_client is not None,
                    armed=bool(args.armed),
                ),
            )
            state["since"] = latest
            if persisted:
                print(
                    f"codex-receive-loop: persisted {persisted} new event(s)",
                    flush=True,
                )
            if args.once:
                break
            time.sleep(poll_secs)
    finally:
        crl.heartbeat_to_server(
            api, project_id=project_id,
            session_id=session.session_id, actor=actor,
            poll_interval_ms=poll_secs * 1000, shutdown=True,
            cwd=str(cwd),
        )
        if app_server_client is not None:
            try:
                app_server_client.stop()
            except Exception:
                pass
        cs.close_codex_session(session_file, reason="signal")
        try:
            _pid_file(cwd).unlink()
        except OSError:
            pass
        try:
            _session_pointer_file(cwd).unlink()
        except OSError:
            pass
        print(
            f"codex-receive-loop: stopped sid={session.session_id}",
            flush=True,
        )

    return 0


if __name__ == "__main__":
    sys.exit(main())
