from __future__ import annotations

from typing import Iterable


def distinct_versions(binaries: Iterable[dict]) -> list[str]:
    seen: set[str] = set()
    for row in binaries or []:
        try:
            ver = _extract_version(row)
        except Exception:
            continue
        if ver:
            seen.add(ver)
    return sorted(seen)


def _normalize_version(raw: str) -> str:
    s = (raw or "").strip()
    return s.split()[-1].strip() if s else ""


def _extract_version(row: dict) -> str:
    if not isinstance(row, dict):
        return ""
    return _normalize_version(row.get("version") or row.get("version_raw") or "")


def _binary_path(row: dict) -> str:
    return str((row or {}).get("bin_path") or (row or {}).get("path") or "?")


def format_skew_report(
    current_version: str,
    binaries: Iterable[dict] | None = None,
    daemon_version: str = "",
    hook_version: str = "",
) -> list[str]:
    lines: list[str] = []
    binaries = list(binaries or [])

    try:
        versions = distinct_versions(binaries)
    except Exception:
        versions = []
    if len(versions) > 1:
        lines.append(
            "⚠ version skew: PATH 上に複数バージョンの beacon があります "
            f"({', '.join(versions)})。想定と別の beacon を叩いている恐れ:"
        )
        for row in binaries:
            v = _extract_version(row)
            if v:
                lines.append(f"    {v}  {_binary_path(row)}")
        lines.append(
            "  対処: 意図した install を PATH の先頭に置く / 不要な beacon を外す。"
        )

    cur = _normalize_version(current_version)
    dv = _normalize_version(daemon_version)
    if cur and dv and dv != cur:
        lines.append(
            "⚠ version skew: 起動中の受信 daemon は別バージョンです "
            f"(daemon={dv} / CLI={cur})。『動いているようで別 daemon を見ている』"
            "状態の恐れ。"
        )
        lines.append(
            "  対処: daemon を再起動して CLI と揃える "
            "(bcodex 再起動 / beacon channel install の再実行)。"
        )

    hv = _normalize_version(hook_version)
    if cur and hv and hv != cur:
        lines.append(
            "⚠ version skew: install 済の Codex hook は別バージョンです "
            f"(hook={hv} / CLI={cur})。DM 受信の hook が古い install の "
            "コードで動いている恐れ。"
        )
        lines.append(
            "  対処: `beacon-codex-bridge install-hook` を再実行して hook を "
            "現行 install に貼り直す。"
        )

    return lines


def has_skew(
    current_version: str,
    binaries: Iterable[dict] | None = None,
    daemon_version: str = "",
    hook_version: str = "",
) -> bool:
    return bool(
        format_skew_report(current_version, binaries, daemon_version, hook_version)
    )


def _probe_path_binaries(binary_name: str = "beacon") -> list[dict]:
    import os
    import shutil
    import subprocess

    seen_paths: list[str] = []
    path_env = os.environ.get("PATH", "")
    for d in path_env.split(os.pathsep):
        if not d:
            continue
        cand = os.path.join(d, binary_name)
        if os.path.isfile(cand) and os.access(cand, os.X_OK) and cand not in seen_paths:
            seen_paths.append(cand)
    if not seen_paths:
        one = shutil.which(binary_name)
        if one:
            seen_paths = [one]

    rows: list[dict] = []
    for p in seen_paths:
        ver = ""
        try:
            out = subprocess.run(
                [p, "--version"], capture_output=True, text=True, timeout=5
            )
            ver = (out.stdout or out.stderr or "").strip().splitlines()[0] if (out.stdout or out.stderr) else ""
        except Exception:
            ver = ""
        rows.append({"path": p, "version_raw": ver})
    return rows


def _probe_daemon_version(cwd: str) -> str:
    import json
    from pathlib import Path

    try:
        base = Path(cwd) / ".beacon" / "codex"
        pid_file = base / "receive-loop.pid"
        pointer = base / "receive-loop.session.json"
        if not pid_file.is_file() or not pointer.is_file():
            return ""
        pid = int(pid_file.read_text().strip())
        if pid <= 0:
            return ""
        from pid_liveness import pid_alive
        if not pid_alive(pid):
            return ""
        data = json.loads(pointer.read_text(encoding="utf-8"))
        return str(data.get("beacon_version") or "").strip()
    except Exception:
        return ""


def _read_beacon_version_from_root(root) -> str:
    import re
    from pathlib import Path

    root = Path(root)
    for sub in ("lib", "_bundled_lib"):
        try:
            src = (root / sub / "commands.py").read_text(encoding="utf-8")
        except Exception:
            continue
        m = re.search(r'__version__\s*=\s*"([^"]+)"', src)
        if m:
            return m.group(1)
    return ""


def _probe_hook_version() -> str:
    import json
    import os
    from pathlib import Path

    try:
        codex_home = os.environ.get("CODEX_HOME", "").strip()
        base = Path(codex_home).expanduser() if codex_home else Path.home() / ".codex"
        hooks_path = base / "hooks.json"
        if not hooks_path.is_file():
            return ""
        data = json.loads(hooks_path.read_text(encoding="utf-8"))
        buckets = (data.get("hooks") or {}).get("UserPromptSubmit") or []
        for bucket in buckets:
            for hook in (bucket.get("hooks") or []):
                cmd = str(hook.get("command") or "")
                if "codex-inbox-hook.py" not in cmd:
                    continue
                for tok in cmd.split():
                    if tok.endswith("codex-inbox-hook.py"):
                        root = Path(tok).resolve().parent.parent
                        return _read_beacon_version_from_root(root)
        return ""
    except Exception:
        return ""


def main(argv: list[str] | None = None) -> int:
    import argparse

    parser = argparse.ArgumentParser(add_help=False)
    parser.add_argument("--current-version", default="")
    parser.add_argument("--daemon-version", default="")
    parser.add_argument("--hook-version", default="")
    parser.add_argument("--cwd", default="")
    parser.add_argument("--no-hook-probe", action="store_true")
    try:
        args, _ = parser.parse_known_args(argv)
    except SystemExit:
        return 0

    try:
        binaries = _probe_path_binaries()
    except Exception:
        binaries = []

    current = (args.current_version or "").strip()
    if not current and binaries:
        current = _extract_version(binaries[0])

    daemon_version = (args.daemon_version or "").strip()
    if not daemon_version and args.cwd:
        daemon_version = _probe_daemon_version(args.cwd)

    hook_version = (args.hook_version or "").strip()
    if not hook_version and not args.no_hook_probe:
        hook_version = _probe_hook_version()

    try:
        for line in format_skew_report(current, binaries, daemon_version, hook_version):
            print(line)
    except Exception:
        pass
    return 0


if __name__ == "__main__":
    import sys

    raise SystemExit(main(sys.argv[1:]))
