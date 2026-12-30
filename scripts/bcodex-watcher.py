#!/usr/bin/env python3
from __future__ import annotations

import argparse
import os
import sqlite3
import subprocess
import sys
import time
from pathlib import Path


def _now() -> str:
    return time.strftime("%Y-%m-%dT%H:%M:%SZ", time.gmtime())


class Watcher:
    def __init__(self, args: argparse.Namespace) -> None:
        self.cwd = str(Path(args.cwd).resolve())
        self.url = args.url
        self.bridge = args.bridge
        self.beacon_bin = args.beacon_bin
        self.install_root = args.install_root
        self.armed = bool(args.armed)
        self.wrapper_pid = int(args.wrapper_pid) if args.wrapper_pid else 0
        self.deadline_seconds = float(args.deadline_seconds)
        self.poll_interval = float(args.poll_interval)
        self.retries = int(args.retries)
        override = os.environ.get("BCODEX_WATCHER_BACKOFF", "").strip()
        self.backoff_override = float(override) if override else None

        self.codex_home = Path(
            os.environ.get("CODEX_HOME") or Path.home() / ".codex"
        )

        self.log_path = Path(self.cwd) / ".beacon" / "codex" / "bcodex-watcher.log"
        try:
            self.log_path.parent.mkdir(parents=True, exist_ok=True)
        except OSError:
            pass

        self.started = int(time.time())
        self.seen: set[str] = set()

    def log(self, msg: str) -> None:
        line = f"{_now()} {msg}"
        try:
            with self.log_path.open("a", encoding="utf-8") as f:
                f.write(line + "\n")
        except OSError:
            pass

    def warn_user(self, msg: str) -> None:
        print(f"[bcodex] {msg}", file=sys.stderr)
        self.log(f"USER-WARNING: {msg}")

    def _env(self) -> dict:
        return {
            **os.environ,
            "BEACON_BIN": self.beacon_bin,
            "BEACON_INSTALL_ROOT": self.install_root,
        }

    def run_bridge(self, action: str, *extra: str) -> bool:
        argv = [sys.executable, self.bridge, action, "--cwd", self.cwd, *extra]
        for attempt in range(1, self.retries + 1):
            try:
                proc = subprocess.run(
                    argv,
                    env=self._env(),
                    stdout=subprocess.PIPE,
                    stderr=subprocess.STDOUT,
                    text=True,
                )
            except Exception as exc:
                self.log(f"{action} attempt {attempt}/{self.retries} raised: {exc}")
            else:
                out = (proc.stdout or "").strip()
                if proc.returncode == 0:
                    self.log(f"{action} ok (attempt {attempt}/{self.retries}): {out}")
                    return True
                self.log(
                    f"{action} attempt {attempt}/{self.retries} "
                    f"rc={proc.returncode}: {out}"
                )
            if attempt < self.retries:
                delay = (
                    self.backoff_override
                    if self.backoff_override is not None
                    else min(2 ** attempt, 8)
                )
                time.sleep(delay)
        self.log(f"{action} FAILED after {self.retries} attempts")
        return False

    def daemon_alive(self) -> bool:
        argv = [sys.executable, self.bridge, "status", "--cwd", self.cwd]
        try:
            proc = subprocess.run(
                argv,
                env=self._env(),
                stdout=subprocess.PIPE,
                stderr=subprocess.STDOUT,
                text=True,
            )
        except Exception as exc:
            self.log(f"status raised: {exc}")
            return False
        return "daemon:  running" in (proc.stdout or "")

    def _resolve_state_db(self) -> Path | None:
        candidates: list[tuple[int, Path]] = []
        try:
            for p in self.codex_home.glob("state_*.sqlite"):
                stem = p.name[len("state_"):-len(".sqlite")]
                try:
                    candidates.append((int(stem), p))
                except ValueError:
                    continue
        except OSError:
            candidates = []
        if candidates:
            candidates.sort(key=lambda t: t[0], reverse=True)
            return candidates[0][1]
        for name in ("state_5.sqlite", "state.sqlite"):
            p = self.codex_home / name
            if p.is_file():
                return p
        return None

    def latest_thread(self) -> str:
        db = self._resolve_state_db()
        if db is None:
            return ""
        try:
            con = sqlite3.connect(str(db))
        except sqlite3.Error as exc:
            self.log(f"sqlite connect failed: {exc}")
            return ""
        try:
            rows = con.execute(
                "select id, updated_at from threads where cwd=? "
                "and source in ('vscode','cli') order by updated_at desc limit 8",
                (self.cwd,),
            ).fetchall()
        except sqlite3.Error as exc:
            self.log(f"sqlite query failed: {exc}")
            return ""
        finally:
            con.close()
        for tid, updated in rows:
            if tid in self.seen:
                continue
            if int(updated or 0) >= self.started - 5:
                return str(tid)
        return ""

    def start_pull_only(self) -> None:
        if self.run_bridge("start"):
            if not self.daemon_alive():
                self.warn_user(
                    "DM receive daemon reported start but is not running; "
                    f"DMs may not arrive. See {self.log_path}"
                )
            else:
                self.log("pull-only daemon up (DMs delivered from t0)")
        else:
            self.warn_user(
                "could not start DM receive daemon (pull-only). "
                f"See {self.log_path}"
            )

    def upgrade(self, tid: str) -> bool:
        extra = [
            "--app-server",
            "--app-server-url",
            self.url,
            "--codex-thread-id",
            tid,
        ]
        if self.armed:
            extra.append("--armed")
        if not self.run_bridge("restart", *extra):
            self.warn_user(
                "failed to upgrade DM bridge to wake mode; DMs still received "
                f"(pull-only). See {self.log_path}"
            )
            return False
        if not self.daemon_alive():
            self.warn_user(
                "bridge upgrade returned ok but daemon is not running; retrying. "
                f"See {self.log_path}"
            )
            return False
        self.log(f"upgraded to app-server dispatch (thread={tid})")
        return True

    def wrapper_gone(self) -> bool:
        if not self.wrapper_pid:
            return False
        return not self._pid_alive(self.wrapper_pid)

    def _pid_alive(self, pid: int) -> bool:
        try:
            from pid_liveness import pid_alive
        except Exception:
            if not self._put_lib_on_path():
                return True
            try:
                from pid_liveness import pid_alive
            except Exception:
                return True
        return pid_alive(pid)

    def _put_lib_on_path(self) -> bool:
        if not self.install_root:
            return False
        try:
            from _install_paths import resolve_lib_dir
        except Exception:
            return False
        lib_dir = resolve_lib_dir(self.install_root)
        if not lib_dir.is_dir():
            return False
        if str(lib_dir) not in sys.path:
            sys.path.insert(0, str(lib_dir))
        return True

    def run(self) -> int:
        self.start_pull_only()

        deadline = time.time() + self.deadline_seconds
        while time.time() < deadline:
            if self.wrapper_gone():
                self.log("wrapper process gone; watcher exiting")
                return 0
            tid = self.latest_thread()
            if tid and self.upgrade(tid):
                return 0
            time.sleep(self.poll_interval)
        self.log("deadline reached; watcher exiting")
        return 0


def main(argv: list[str] | None = None) -> int:
    parser = argparse.ArgumentParser(description="bcodex DM-wake watcher.")
    parser.add_argument("--cwd", required=True, help="Project cwd.")
    parser.add_argument("--url", required=True, help="app-server ws:// URL.")
    parser.add_argument("--bridge", required=True, help="Path to beacon-codex-bridge.")
    parser.add_argument("--beacon-bin", default="", help="Resolved beacon binary.")
    parser.add_argument("--install-root", default="", help="Beacon checkout root.")
    parser.add_argument("--armed", action="store_true", help="Pass --armed on upgrade.")
    parser.add_argument("--wrapper-pid", default="", help="Exit when this pid is gone.")
    parser.add_argument("--deadline-seconds", default="3600", help="Max watch time.")
    parser.add_argument("--poll-interval", default="1", help="Thread poll interval (s).")
    parser.add_argument("--retries", default="3", help="Bridge call retry count.")
    args = parser.parse_args(argv)
    return Watcher(args).run()


if __name__ == "__main__":
    sys.exit(main())
