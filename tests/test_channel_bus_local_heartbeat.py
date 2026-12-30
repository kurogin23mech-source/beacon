from __future__ import annotations

import json
import shutil
import subprocess
import textwrap
from pathlib import Path

import pytest


REPO_ROOT = Path(__file__).resolve().parents[1]
HELPER_MJS = REPO_ROOT / "channel" / "bus-local-heartbeat.mjs"


def _have_node() -> bool:
    return shutil.which("node") is not None


pytestmark = pytest.mark.skipif(
    not _have_node(),
    reason="node not available — MCP bridge heartbeat is Node-only",
)


def _run(script: str) -> dict:
    proc = subprocess.run(
        ["node", "--input-type=module", "-e", script],
        capture_output=True, text=True, timeout=30,
    )
    if proc.returncode != 0:
        raise RuntimeError(
            f"node probe failed (rc={proc.returncode}): "
            f"stdout={proc.stdout!r} stderr={proc.stderr!r}"
        )
    return json.loads(proc.stdout)


def _write_session_json(path: Path, last_active: str = "2026-06-10T00:00:00Z") -> None:
    path.parent.mkdir(parents=True, exist_ok=True)
    path.write_text(
        json.dumps({
            "session_id": "test-session-id-123",
            "actor": {"machine": "test", "agent": "test"},
            "created_at": "2026-06-10T00:00:00Z",
            "last_active": last_active,
            "harness": "test",
            "source": "minted",
        }, indent=2, sort_keys=True) + "\n",
        encoding="utf-8",
    )


def test_first_call_writes_last_active(tmp_path):
    session_json = tmp_path / ".beacon" / "session.json"
    _write_session_json(session_json, last_active="2026-06-10T00:00:00Z")

    script = textwrap.dedent(f"""
        import {{ createLocalSessionHeartbeat }} from '{HELPER_MJS.as_posix()}'
        const write = createLocalSessionHeartbeat({{
          sessionJsonPath: '{session_json.as_posix()}',
        }})
        const result = write('2026-06-10T05:00:00.000Z')
        process.stdout.write(JSON.stringify(result))
    """)
    result = _run(script)
    assert result == {
        "written": True,
        "last_active": "2026-06-10T05:00:00.000Z",
    }

    data = json.loads(session_json.read_text(encoding="utf-8"))
    assert data["last_active"] == "2026-06-10T05:00:00.000Z"
    assert data["session_id"] == "test-session-id-123"
    assert data["source"] == "minted"


def test_debounced_second_call_is_skipped(tmp_path):
    session_json = tmp_path / ".beacon" / "session.json"
    _write_session_json(session_json, last_active="2026-06-10T00:00:00Z")

    script = textwrap.dedent(f"""
        import {{ createLocalSessionHeartbeat }} from '{HELPER_MJS.as_posix()}'
        const write = createLocalSessionHeartbeat({{
          sessionJsonPath: '{session_json.as_posix()}',
          debounceMs: 60000,
        }})
        const first  = write('2026-06-10T05:00:00.000Z')
        const second = write('2026-06-10T05:00:02.000Z')   // 2s later, inside window
        process.stdout.write(JSON.stringify({{ first, second }}))
    """)
    result = _run(script)
    assert result["first"]["written"] is True
    assert result["second"] == {"skipped": "debounce"}

    data = json.loads(session_json.read_text(encoding="utf-8"))
    assert data["last_active"] == "2026-06-10T05:00:00.000Z"


def test_force_flag_bypasses_debounce(tmp_path):
    session_json = tmp_path / ".beacon" / "session.json"
    _write_session_json(session_json, last_active="2026-06-10T00:00:00Z")

    script = textwrap.dedent(f"""
        import {{ createLocalSessionHeartbeat }} from '{HELPER_MJS.as_posix()}'
        const write = createLocalSessionHeartbeat({{
          sessionJsonPath: '{session_json.as_posix()}',
          debounceMs: 60000,
        }})
        const first  = write('2026-06-10T05:00:00.000Z')
        const second = write('2026-06-10T05:00:01.000Z', {{ force: true }})
        process.stdout.write(JSON.stringify({{ first, second }}))
    """)
    result = _run(script)
    assert result["first"]["written"] is True
    assert result["second"]["written"] is True

    data = json.loads(session_json.read_text(encoding="utf-8"))
    assert data["last_active"] == "2026-06-10T05:00:01.000Z"


def test_unchanged_value_is_noop_after_debounce(tmp_path):
    session_json = tmp_path / ".beacon" / "session.json"
    _write_session_json(session_json, last_active="2026-06-10T00:00:00Z")

    script = textwrap.dedent(f"""
        import {{ createLocalSessionHeartbeat }} from '{HELPER_MJS.as_posix()}'
        const write = createLocalSessionHeartbeat({{
          sessionJsonPath: '{session_json.as_posix()}',
          debounceMs: 0,
        }})
        const first  = write('2026-06-10T05:00:00.000Z')
        const second = write('2026-06-10T05:00:00.000Z')   // identical
        process.stdout.write(JSON.stringify({{ first, second }}))
    """)
    result = _run(script)
    assert result["first"]["written"] is True
    assert result["second"] == {"skipped": "unchanged"}


def test_missing_session_json_logs_and_swallows(tmp_path):
    session_json = tmp_path / ".beacon" / "session.json"

    script = textwrap.dedent(f"""
        import {{ createLocalSessionHeartbeat }} from '{HELPER_MJS.as_posix()}'
        const logs = []
        const write = createLocalSessionHeartbeat({{
          sessionJsonPath: '{session_json.as_posix()}',
          log: (msg) => logs.push(msg),
        }})
        const result = write('2026-06-10T05:00:00.000Z')
        process.stdout.write(JSON.stringify({{ result, logs }}))
    """)
    out = _run(script)
    assert "error" in out["result"]
    assert len(out["logs"]) == 1
    assert "local session.json heartbeat write failed" in out["logs"][0]


def test_atomic_write_via_tmp_rename(tmp_path):
    session_json = tmp_path / ".beacon" / "session.json"
    _write_session_json(session_json, last_active="2026-06-10T00:00:00Z")

    script = textwrap.dedent(f"""
        import {{ createLocalSessionHeartbeat }} from '{HELPER_MJS.as_posix()}'
        const write = createLocalSessionHeartbeat({{
          sessionJsonPath: '{session_json.as_posix()}',
        }})
        write('2026-06-10T05:00:00.000Z')
        process.stdout.write(JSON.stringify({{ done: true }}))
    """)
    _run(script)

    assert session_json.exists()
    assert not (tmp_path / ".beacon" / "session.json.tmp").exists()


def test_default_debounce_is_60_seconds():
    script = textwrap.dedent(f"""
        import {{ LOCAL_SESSION_DEBOUNCE_MS }} from '{HELPER_MJS.as_posix()}'
        process.stdout.write(JSON.stringify({{ ms: LOCAL_SESSION_DEBOUNCE_MS }}))
    """)
    result = _run(script)
    assert result["ms"] == 60_000
