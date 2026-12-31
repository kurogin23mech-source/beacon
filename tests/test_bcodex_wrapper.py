from __future__ import annotations

import json
import os
import subprocess
import textwrap
import time
from pathlib import Path


REPO_ROOT = Path(__file__).resolve().parent.parent
BCODEX = REPO_ROOT / "bin" / "bcodex"


def _read_calls(path) -> list:
    from pathlib import Path as _Path
    path = _Path(path)
    if not path.exists():
        return []
    return [json.loads(line) for line in path.read_text(encoding="utf-8").splitlines()
            if line.strip()]


def _make_fake_codex(bin_dir: Path, calls_path: Path) -> None:
    fake = bin_dir / "codex"
    fake.write_text(textwrap.dedent(f"""
        #!/usr/bin/env bash
        set -euo pipefail
        python3 - "$@" <<'PY'
import json, os, sys
path = os.environ["FAKE_CODEX_CALLS"]
with open(path, "a", encoding="utf-8") as f:
    f.write(json.dumps(sys.argv[1:]) + "\\n")
PY
        if [ "${{1:-}}" = "app-server" ]; then
            while true; do sleep 1; done
        fi
        exit 0
    """).strip(), encoding="utf-8")
    fake.chmod(0o755)


def _run(tmp_path: Path, args: list[str] | None = None, extra_env: dict | None = None):
    project = tmp_path / "project"
    (project / ".beacon").mkdir(parents=True)
    (project / ".beacon" / "cloud.json").write_text("{}", encoding="utf-8")
    (project / "AGENTS.md").write_text("test", encoding="utf-8")

    install_root = tmp_path / "install"
    bridge_dir = install_root / "plugins" / "beacon" / "scripts"
    bridge_dir.mkdir(parents=True)
    bridge = bridge_dir / "beacon-codex-bridge"
    bridge.write_text("#!/usr/bin/env python3\nimport sys\nsys.exit(0)\n", encoding="utf-8")
    bridge.chmod(0o755)
    beacon_bin = install_root / "bin" / "beacon"
    beacon_bin.parent.mkdir(parents=True)
    beacon_bin.write_text(textwrap.dedent("""
        #!/usr/bin/env bash
        if [ -n "${BEACON_FAKE_CALLS:-}" ]; then
            python3 - "$@" <<'PY'
import json, os, sys
with open(os.environ["BEACON_FAKE_CALLS"], "a", encoding="utf-8") as f:
    f.write(json.dumps(sys.argv[1:]) + "\\n")
PY
        fi
        exit 0
    """).strip(), encoding="utf-8")
    beacon_bin.chmod(0o755)

    bin_dir = tmp_path / "fakebin"
    bin_dir.mkdir()
    calls_path = tmp_path / "codex_calls.json"
    calls_path.write_text("", encoding="utf-8")
    _make_fake_codex(bin_dir, calls_path)

    env = os.environ.copy()
    env["PATH"] = f"{bin_dir}:{env.get('PATH', '')}"
    env["FAKE_CODEX_CALLS"] = str(calls_path)
    env["BEACON_INSTALL_ROOT"] = str(install_root)
    env["BEACON_BIN"] = str(beacon_bin)
    env["BEACON_FAKE_CALLS"] = str(tmp_path / "beacon_calls.json")
    env["HOME"] = str(tmp_path / "home")
    env["BEACON_BCODEX_READYZ_TIMEOUT"] = "0"
    if extra_env:
        env.update(extra_env)

    proc = subprocess.run(
        ["bash", str(BCODEX)] + (args or []),
        cwd=str(project),
        env=env,
        capture_output=True,
        text=True,
        timeout=10,
    )
    calls = _read_calls(calls_path)
    return proc, calls, project


def test_bcodex_starts_app_server_and_remote_codex(tmp_path):
    proc, calls, project = _run(tmp_path, args=["--port", "39991", "--model", "x"])
    assert proc.returncode == 0, proc.stderr
    assert ["app-server", "--listen", "ws://127.0.0.1:39991"] in calls
    remote_calls = [
        c for c in calls
        if c[:4] == ["--remote", "ws://127.0.0.1:39991", "-C", str(project)]
    ]
    assert len(remote_calls) == 1
    assert remote_calls[0][4:] == ["--model", "x"]
    state = json.loads((project / ".beacon" / "codex" / "bcodex.json").read_text())
    assert state["url"] == "ws://127.0.0.1:39991"
    assert state["armed"] is False


def test_bcodex_armed_records_armed_state(tmp_path):
    proc, _calls, project = _run(tmp_path, args=["--armed", "--port", "39992"])
    assert proc.returncode == 0, proc.stderr
    state = json.loads((project / ".beacon" / "codex" / "bcodex.json").read_text())
    assert state["armed"] is True


def test_bcodex_opt_out_launches_plain_codex(tmp_path):
    proc, calls, _project = _run(
        tmp_path,
        args=["--port", "39993", "--model", "x"],
        extra_env={"BEACON_NO_BUS": "1"},
    )
    assert proc.returncode == 0
    assert calls == [["--model", "x"]]
    assert "DM opt-out" in proc.stderr


def _make_ws_probe(tmp_path: Path, *, present: bool) -> Path:
    probe = tmp_path / ("ws_probe_present" if present else "ws_probe_missing")
    probe.write_text(
        f"#!/usr/bin/env bash\nexit {0 if present else 1}\n", encoding="utf-8"
    )
    probe.chmod(0o755)
    return probe


def test_bcodex_warns_when_websockets_missing(tmp_path):
    probe = _make_ws_probe(tmp_path, present=False)
    proc, _calls, _project = _run(
        tmp_path,
        args=["--port", "39994"],
        extra_env={"BEACON_CODEX_WS_PROBE_PY": str(probe)},
    )
    assert proc.returncode == 0, proc.stderr
    assert "websockets" in proc.stderr
    assert "pull-only" in proc.stderr
    assert "pip install" in proc.stderr


def test_bcodex_no_websockets_warning_when_present(tmp_path):
    probe = _make_ws_probe(tmp_path, present=True)
    proc, _calls, _project = _run(
        tmp_path,
        args=["--port", "39995"],
        extra_env={"BEACON_CODEX_WS_PROBE_PY": str(probe)},
    )
    assert proc.returncode == 0, proc.stderr
    assert "websockets が見つかりません" not in proc.stderr


def _beacon_calls(tmp_path: Path) -> list[list[str]]:
    return _read_calls(tmp_path / "beacon_calls.json")


def test_bcodex_armed_auto_grants_budget(tmp_path):
    proc, _calls, _project = _run(tmp_path, args=["--armed", "--port", "39994"])
    assert proc.returncode == 0, proc.stderr
    assert ["bus", "budget", "grant", "--turns", "20"] in _beacon_calls(tmp_path)


def test_bcodex_armed_turns_overrides_default(tmp_path):
    proc, _calls, _project = _run(
        tmp_path, args=["--armed", "--armed-turns", "5", "--port", "39995"])
    assert proc.returncode == 0, proc.stderr
    assert ["bus", "budget", "grant", "--turns", "5"] in _beacon_calls(tmp_path)


def test_bcodex_non_armed_does_not_grant_budget(tmp_path):
    proc, _calls, _project = _run(tmp_path, args=["--port", "39996"])
    assert proc.returncode == 0, proc.stderr
    grants = [c for c in _beacon_calls(tmp_path)
              if c[:3] == ["bus", "budget", "grant"]]
    assert grants == []


def test_bcodex_armed_turns_rejects_non_integer(tmp_path):
    proc, _calls, _project = _run(
        tmp_path, args=["--armed", "--armed-turns", "abc"])
    assert proc.returncode == 2
    assert "positive integer" in proc.stderr


def _make_fake_codex_with_readyz(bin_dir, calls_path):
    fake = bin_dir / "codex"
    fake.write_text(textwrap.dedent(f"""
        #!/usr/bin/env bash
        set -euo pipefail
        python3 - "$@" <<'PY'
import json, os, sys
with open(os.environ["FAKE_CODEX_CALLS"], "a", encoding="utf-8") as f:
    f.write(json.dumps(sys.argv[1:]) + "\\n")
PY
        if [ "${{1:-}}" = "app-server" ]; then
            # args: app-server --listen ws://127.0.0.1:PORT
            url="${{3:-}}"
            port="${{url##*:}}"
            # exec: bash をサーバーに置き換える。exec しないとサーバーは bash の
            # 孫になり、bcodex の cleanup (kill "$APP_PID" = 直接の子だけ) では
            # 死なず、launchd に引き取られて港を掴んだまま残る。実測: 2026-08-29
            # の実行が残した個体が 37 日間 39987 を LISTEN し続けていた (e-6816)。
            exec python3 - "$port" "$BOUND_MARKER" <<'PY'
import sys
from http.server import BaseHTTPRequestHandler, HTTPServer
port = int(sys.argv[1])
class H(BaseHTTPRequestHandler):
    def do_GET(self):
        code = 200 if self.path == "/readyz" else 404
        self.send_response(code); self.end_headers()
    def log_message(self, *a):
        pass
srv = HTTPServer(("127.0.0.1", port), H)
# bind できて初めて印を置く。居残りが港を握っていると HTTPServer() が例外に
# なるのでこの行に到達せず、印が無いことでテストが赤くなる。印を見ないと、
# 居残りが /readyz に 200 を返すせいで「自分のサーバーは立っていないのに緑」
# という偽の緑が成立する (= この MS が掃討している silent 非機能そのもの)。
open(sys.argv[2], "w").write(str(port))
srv.serve_forever()
PY
        fi
        exit 0
    """).strip(), encoding="utf-8")
    fake.chmod(0o755)


def _await_call(calls_path, predicate, *, timeout=10.0):
    deadline = time.monotonic() + timeout
    while True:
        calls = _read_calls(calls_path)
        if any(predicate(c) for c in calls):
            return calls
        if time.monotonic() >= deadline:
            return calls
        time.sleep(0.05)


def _run_readyz(tmp_path, args, *, await_call=None):
    project = tmp_path / "project"
    (project / ".beacon").mkdir(parents=True)
    (project / ".beacon" / "cloud.json").write_text("{}", encoding="utf-8")
    (project / "AGENTS.md").write_text("test", encoding="utf-8")
    install_root = tmp_path / "install"
    bridge_dir = install_root / "plugins" / "beacon" / "scripts"
    bridge_dir.mkdir(parents=True)
    bridge = bridge_dir / "beacon-codex-bridge"
    bridge.write_text("#!/usr/bin/env python3\nimport sys\nsys.exit(0)\n", encoding="utf-8")
    bridge.chmod(0o755)
    beacon_bin = install_root / "bin" / "beacon"
    beacon_bin.parent.mkdir(parents=True)
    beacon_bin.write_text("#!/usr/bin/env bash\nexit 0\n", encoding="utf-8")
    beacon_bin.chmod(0o755)
    bin_dir = tmp_path / "fakebin"
    bin_dir.mkdir()
    calls_path = tmp_path / "codex_calls.json"
    calls_path.write_text("", encoding="utf-8")
    _make_fake_codex_with_readyz(bin_dir, calls_path)
    env = os.environ.copy()
    env["PATH"] = f"{bin_dir}:{env.get('PATH', '')}"
    env["FAKE_CODEX_CALLS"] = str(calls_path)
    env["BEACON_INSTALL_ROOT"] = str(install_root)
    env["BEACON_BIN"] = str(beacon_bin)
    env["HOME"] = str(tmp_path / "home")
    env["BEACON_BCODEX_READYZ_TIMEOUT"] = "10"
    bound_marker = tmp_path / "server-bound"
    env["BOUND_MARKER"] = str(bound_marker)
    proc = subprocess.run(["bash", str(BCODEX)] + args, cwd=str(project),
                          env=env, capture_output=True, text=True, timeout=20)
    if await_call is not None:
        calls = _await_call(calls_path, await_call)
    else:
        calls = _read_calls(calls_path)
    return proc, calls, project, bound_marker


def test_bcodex_waits_for_readyz_then_launches(tmp_path):
    proc, calls, project, bound = _run_readyz(
        tmp_path, ["--port", "39987"],
        await_call=lambda c: c[:2] == ["app-server", "--listen"])
    assert proc.returncode == 0, proc.stderr
    assert ["app-server", "--listen", "ws://127.0.0.1:39987"] in calls
    assert any(c[:2] == ["--remote", "ws://127.0.0.1:39987"] for c in calls), calls
    assert "readyz not green" not in proc.stderr, proc.stderr
    assert bound.exists(), (
        "このテスト自身の readyz サーバーが 39987 に bind できていない。"
        "港を別のプロセスが握っている (過去の実行が残した居残り等) 可能性が高い。"
        "居残りも /readyz に 200 を返すので、この印を見ないと緑になってしまう。"
        "確認: lsof -nP -iTCP:39987")


def test_bcodex_readyz_gate_fails_open_when_never_ready(tmp_path):
    project = tmp_path / "project"
    (project / ".beacon").mkdir(parents=True)
    (project / ".beacon" / "cloud.json").write_text("{}", encoding="utf-8")
    (project / "AGENTS.md").write_text("test", encoding="utf-8")
    install_root = tmp_path / "install"
    bd = install_root / "plugins" / "beacon" / "scripts"
    bd.mkdir(parents=True)
    (bd / "beacon-codex-bridge").write_text(
        "#!/usr/bin/env python3\nimport sys\nsys.exit(0)\n", encoding="utf-8")
    (bd / "beacon-codex-bridge").chmod(0o755)
    bb = install_root / "bin" / "beacon"
    bb.parent.mkdir(parents=True)
    bb.write_text("#!/usr/bin/env bash\nexit 0\n", encoding="utf-8")
    bb.chmod(0o755)
    bin_dir = tmp_path / "fakebin"
    bin_dir.mkdir()
    calls_path = tmp_path / "codex_calls.json"
    calls_path.write_text("", encoding="utf-8")
    _make_fake_codex(bin_dir, calls_path)
    env = os.environ.copy()
    env["PATH"] = f"{bin_dir}:{env.get('PATH', '')}"
    env["FAKE_CODEX_CALLS"] = str(calls_path)
    env["BEACON_INSTALL_ROOT"] = str(install_root)
    env["BEACON_BIN"] = str(bb)
    env["HOME"] = str(tmp_path / "home")
    env["BEACON_BCODEX_READYZ_TIMEOUT"] = "1"
    proc = subprocess.run(["bash", str(BCODEX), "--port", "39986"], cwd=str(project),
                          env=env, capture_output=True, text=True, timeout=20)
    calls = _read_calls(calls_path)
    assert proc.returncode == 0, proc.stderr
    assert any(c[:2] == ["--remote", "ws://127.0.0.1:39986"] for c in calls), calls
    assert "readyz not green" in proc.stderr, proc.stderr
