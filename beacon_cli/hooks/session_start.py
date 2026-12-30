from __future__ import annotations

import json
import os
import shutil
import subprocess
import sys
import time
import urllib.request
from pathlib import Path
from typing import Optional

PACKAGE = "beacon-ai"
CHECK_INTERVAL_SEC = 24 * 3600
PYPI_TIMEOUT_SEC = 4
MATURITY_SEC = 24 * 3600


def _state_dir() -> Path:
    d = Path(os.path.expanduser("~")) / ".beacon"
    try:
        d.mkdir(parents=True, exist_ok=True)
    except Exception:
        pass
    return d


def _cache_path() -> Path:
    return _state_dir() / "auto-update.json"


def _log_path() -> Path:
    return _state_dir() / "auto-update.log"


def _read_cache() -> dict:
    try:
        return json.loads(_cache_path().read_text(encoding="utf-8"))
    except Exception:
        return {}


def _write_cache(data: dict) -> None:
    try:
        _cache_path().write_text(json.dumps(data), encoding="utf-8")
    except Exception:
        pass


def _current_version() -> Optional[str]:
    try:
        from beacon_cli._version import __version__
        return __version__
    except Exception:
        try:
            r = subprocess.run(
                ["beacon", "--version"], capture_output=True, text=True,
            encoding="utf-8", errors="replace", timeout=8
            )
            if r.returncode == 0:
                return r.stdout.strip().split()[-1]
        except Exception:
            pass
    return None


def _pypi_latest_info():
    try:
        req = urllib.request.Request(
            f"https://pypi.org/pypi/{PACKAGE}/json",
            headers={"User-Agent": "beacon-auto-update"},
        )
        with urllib.request.urlopen(req, timeout=PYPI_TIMEOUT_SEC) as resp:
            data = json.loads(resp.read().decode("utf-8"))
        version = data.get("info", {}).get("version")
        upload_epoch = None
        files = data.get("releases", {}).get(version, []) if version else []
        stamps = []
        for f in files:
            iso = f.get("upload_time_iso_8601") or f.get("upload_time")
            if not iso:
                continue
            try:
                import datetime
                s = iso.replace("Z", "+00:00")
                stamps.append(datetime.datetime.fromisoformat(s).timestamp())
            except Exception:
                pass
        if stamps:
            upload_epoch = min(stamps)
        return version, upload_epoch
    except Exception:
        return None, None


def _parse_ver(v: str):
    parts = []
    for chunk in str(v).split("."):
        num = "".join(ch for ch in chunk if ch.isdigit())
        parts.append(int(num) if num else 0)
    return tuple(parts)


def _is_newer(latest: str, current: str) -> bool:
    try:
        return _parse_ver(latest) > _parse_ver(current)
    except Exception:
        return False


def _beacon_root() -> Optional[Path]:
    try:
        return Path(__file__).resolve().parents[2]
    except Exception:
        return None


def _detect_method() -> str:
    root = _beacon_root()
    if root and (root / ".git").exists():
        return "git"
    try:
        if root and "pipx" in str(root).lower():
            return "pipx"
    except Exception:
        pass
    if shutil.which("pipx"):
        try:
            r = subprocess.run(
                ["pipx", "list", "--json"], capture_output=True, text=True,
            encoding="utf-8", errors="replace", timeout=10
            )
            if r.returncode == 0 and PACKAGE in r.stdout:
                return "pipx"
        except Exception:
            pass
    if shutil.which("brew"):
        try:
            r = subprocess.run(
                ["brew", "--prefix", "beacon"], capture_output=True, text=True,
            encoding="utf-8", errors="replace", timeout=8
            )
            if r.returncode == 0 and r.stdout.strip():
                return "brew"
        except Exception:
            pass
    return "pip"


def _run(cmd, log) -> int:
    log.write(f"$ {' '.join(cmd)}\n")
    log.flush()
    try:
        r = subprocess.run(cmd, stdout=log, stderr=log, timeout=600)
        return r.returncode
    except Exception as e:
        log.write(f"  (failed: {e})\n")
        return 1


_CRASH_MARKERS = ("Traceback (most recent call last)", "ModuleNotFoundError",
                  "ImportError", "SyntaxError", "AttributeError:")


def _cmd_crashed(args, timeout, env=None) -> Optional[bool]:
    try:
        r = subprocess.run(
            args, capture_output=True, text=True,
            encoding="utf-8", errors="replace", timeout=timeout,
            env=env, stdin=subprocess.DEVNULL,
        )
    except subprocess.TimeoutExpired:
        return None
    except Exception:
        return None
    out = (r.stdout or "") + (r.stderr or "")
    return any(m in out for m in _CRASH_MARKERS)


def _smoke_check() -> bool:
    try:
        r = subprocess.run(
            ["beacon", "--version"], capture_output=True, text=True,
            encoding="utf-8", errors="replace",
            timeout=20, stdin=subprocess.DEVNULL,
        )
        if r.returncode != 0 or not r.stdout.strip():
            return False
    except Exception:
        return False

    dry_env = dict(os.environ)
    dry_env["BEACON_UPDATE_CHECK"] = "1"
    checks = [
        (["beacon", "update"], 25, dry_env),
        (["beacon", "doctor"], 30, None),
        (["beacon", "bus", "budget", "show"], 20, None),
    ]
    for args, timeout, env in checks:
        if _cmd_crashed(args, timeout, env) is True:
            return False
    return True


def _rollback(method: str, root, prev, log) -> None:
    log.write(f"  ROLLBACK (method={method}, prev={prev}) ...\n")
    try:
        if method == "git" and root and prev:
            _run(["git", "-C", str(root), "reset", "--hard", prev], log)
        elif method == "pipx" and prev:
            _run(["pipx", "install", "--force", f"{PACKAGE}=={prev}"], log)
        elif method == "pip" and prev:
            _run([sys.executable, "-m", "pip", "install", f"{PACKAGE}=={prev}"], log)
        elif method == "brew":
            log.write("  (brew は自動ロールバック不可。`brew install beacon` で再導入 or "
                      "手動対応してください)\n")
    except Exception as e:
        log.write(f"  rollback failed: {e}\n")


def _apply_update(latest: str, prev: str = "") -> None:
    method = _detect_method()
    root = _beacon_root()
    try:
        log = open(_log_path(), "a", encoding="utf-8")
    except Exception:
        return
    with log:
        log.write(f"\n=== auto-update {time.strftime('%Y-%m-%d %H:%M:%S')} "
                  f"→ {latest} (method={method}, prev={prev}) ===\n")

        rollback_ref = prev
        if method == "git":
            if root is None:
                log.write("  git root not resolved — skip\n")
                return
            try:
                dirty = subprocess.run(
                    ["git", "-C", str(root), "status", "--porcelain"],
                    capture_output=True, text=True,
            encoding="utf-8", errors="replace", timeout=15,
                )
                if dirty.returncode == 0 and dirty.stdout.strip():
                    log.write("  working tree dirty — skip auto pull "
                              "(手動で git pull してください)\n")
                    return
                head = subprocess.run(
                    ["git", "-C", str(root), "rev-parse", "HEAD"],
                    capture_output=True, text=True,
            encoding="utf-8", errors="replace", timeout=15,
                )
                if head.returncode == 0:
                    rollback_ref = head.stdout.strip()
            except Exception as e:
                log.write(f"  git prep failed ({e}) — skip\n")
                return
            _run(["git", "-C", str(root), "pull", "--ff-only"], log)
        elif method == "brew":
            _run(["brew", "upgrade", "beacon"], log)
        elif method == "pipx":
            _run(["pipx", "upgrade", PACKAGE], log)
        else:
            _run([sys.executable, "-m", "pip", "install", "-U", PACKAGE], log)

        if not _smoke_check():
            log.write("  SMOKE CHECK FAILED after update (CLI が起動しない)\n")
            _rollback(method, root, rollback_ref, log)
            if _smoke_check():
                log.write("  rollback で復旧しました\n")
            else:
                log.write("  ⚠ rollback 後も起動不可。手動対応が必要です\n")
            log.write("=== auto-update aborted (rolled back) ===\n")
            return

        if shutil.which("beacon"):
            _run(["beacon", "skill", "install"], log)
        log.write("=== auto-update done ===\n")


def _spawn_apply(latest: str, prev: str = "") -> None:
    try:
        kwargs = {}
        if os.name == "nt":
            kwargs["creationflags"] = 0x00000008 | 0x08000000
        else:
            kwargs["start_new_session"] = True
        subprocess.Popen(
            [sys.executable, "-m", "beacon_cli.hooks.session_start",
             "--apply", latest, prev or ""],
            stdin=subprocess.DEVNULL,
            stdout=subprocess.DEVNULL,
            stderr=subprocess.DEVNULL,
            **kwargs,
        )
    except Exception:
        pass


def main(argv: Optional[list] = None) -> int:
    argv = list(sys.argv[1:] if argv is None else argv)

    if argv and argv[0] == "--apply":
        latest = argv[1] if len(argv) > 1 else ""
        prev = argv[2] if len(argv) > 2 else ""
        if latest:
            _apply_update(latest, prev)
        return 0

    try:
        if not sys.stdin.isatty():
            sys.stdin.read()
    except Exception:
        pass

    if os.environ.get("BEACON_AUTO_UPDATE", "1") == "0":
        return 0

    cache = _read_cache()
    now = time.time()
    try:
        last = float(cache.get("last_check", 0))
    except Exception:
        last = 0
    if now - last < CHECK_INTERVAL_SEC:
        return 0
    cache["last_check"] = now

    current = _current_version()
    latest, upload_epoch = _pypi_latest_info()
    if latest:
        cache["latest_seen"] = latest
    _write_cache(cache)

    if not current or not latest or not _is_newer(latest, current):
        return 0

    if upload_epoch is not None and (now - upload_epoch) < MATURITY_SEC:
        return 0

    _spawn_apply(latest, current)
    method = _detect_method()
    if method == "git":
        sys.stdout.write(
            f"📦 beacon {latest} が利用可能です（現在 {current}）。"
            f"自動で git pull を試みます（working tree がクリーンな場合）。\n"
        )
    else:
        sys.stdout.write(
            f"📦 beacon {latest} が利用可能です（現在 {current}）。"
            f"バックグラウンドで更新中です。次回起動から反映されます。\n"
        )
    return 0


if __name__ == "__main__":
    sys.exit(main())
