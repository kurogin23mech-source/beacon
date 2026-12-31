from __future__ import annotations

import json
import shutil
import subprocess
import textwrap
from pathlib import Path

import pytest


REPO_ROOT = Path(__file__).resolve().parents[1]
HEARTBEAT_MJS = REPO_ROOT / "channel" / "bus-heartbeat.mjs"


def _have_node() -> bool:
    return shutil.which("node") is not None


pytestmark = pytest.mark.skipif(
    not _have_node(),
    reason="node not available — MCP bridge heartbeat is Node-only",
)


def _run_scenario(script: str) -> dict:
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


STATE_MARKER_MJS = REPO_ROOT / "channel" / "bus-state-marker.mjs"


def test_read_state_marker_passes_through_state_detail(tmp_path):
    marker = tmp_path / "session-state.json"
    marker.write_text(json.dumps({
        "declared_state": "awaiting_human",
        "declared_at": "2026-09-15T01:00:00.000Z",
        "state_since": "2026-09-15T01:00:00.000Z",
        "state_detail": "Claude needs your permission to use Bash",
    }))
    script = textwrap.dedent(f"""
        import {{ readStateMarker }} from '{STATE_MARKER_MJS.as_posix()}'
        process.stdout.write(JSON.stringify(readStateMarker({json.dumps(str(marker))})))
    """)
    out = _run_scenario(script)
    assert out["stateDetail"] == "Claude needs your permission to use Bash", out


def test_read_state_marker_state_detail_undefined_when_absent(tmp_path):
    marker = tmp_path / "session-state.json"
    marker.write_text(json.dumps({
        "declared_state": "running",
        "declared_at": "2026-09-15T01:00:00.000Z",
    }))
    script = textwrap.dedent(f"""
        import {{ readStateMarker }} from '{STATE_MARKER_MJS.as_posix()}'
        const m = readStateMarker({json.dumps(str(marker))})
        process.stdout.write(JSON.stringify('stateDetail' in m ? m.stateDetail ?? null : 'MISSING'))
    """)
    out = _run_scenario(script)
    assert out in (None, "MISSING"), out


def test_heartbeat_body_has_all_three_timestamp_fields():
    script = textwrap.dedent(f"""
        import {{ buildHeartbeatBody }} from '{HEARTBEAT_MJS.as_posix()}'
        const body = buildHeartbeatBody({{
          nowIso: '2026-06-09T01:00:00.000Z',
          pollIntervalMs: 2000,
        }})
        process.stdout.write(JSON.stringify(body))
    """)
    body = _run_scenario(script)
    assert body == {
        "last_active": "2026-06-09T01:00:00.000Z",
        "last_poll_at": "2026-06-09T01:00:00.000Z",
        "poll_interval_ms": 2000,
        "shutdown": False,
    }


def test_heartbeat_body_sets_shutdown_false_explicitly():
    script = textwrap.dedent(f"""
        import {{ buildHeartbeatBody }} from '{HEARTBEAT_MJS.as_posix()}'
        const body = buildHeartbeatBody({{
          nowIso: '2026-06-09T01:00:00.000Z',
          pollIntervalMs: 2000,
          shutdown: false,
        }})
        process.stdout.write(JSON.stringify(body))
    """)
    body = _run_scenario(script)
    assert body.get("shutdown") is False, body
    assert "shutdown" in body, body


def test_heartbeat_body_omits_transport_by_default():
    script = textwrap.dedent(f"""
        import {{ buildHeartbeatBody }} from '{HEARTBEAT_MJS.as_posix()}'
        process.stdout.write(JSON.stringify(buildHeartbeatBody({{
          nowIso: '2026-06-09T01:00:00.000Z', pollIntervalMs: 5000,
        }})))
    """)
    body = _run_scenario(script)
    assert "transport" not in body, body


def test_heartbeat_body_includes_transport_when_provided():
    script = textwrap.dedent(f"""
        import {{ buildHeartbeatBody }} from '{HEARTBEAT_MJS.as_posix()}'
        process.stdout.write(JSON.stringify(buildHeartbeatBody({{
          nowIso: '2026-06-09T01:00:00.000Z', pollIntervalMs: 5000,
          transport: {{ ws_state: 'open', effective_poll_ms: 120000, ws_opens: 1,
                        ws_closes: 0, ws_last_close_code: null }},
        }})))
    """)
    body = _run_scenario(script)
    assert body["transport"]["ws_state"] == "open", body
    assert body["transport"]["effective_poll_ms"] == 120000, body


def test_heartbeat_body_omits_context_pct_by_default():
    script = textwrap.dedent(f"""
        import {{ buildHeartbeatBody }} from '{HEARTBEAT_MJS.as_posix()}'
        process.stdout.write(JSON.stringify(buildHeartbeatBody({{
          nowIso: '2026-06-09T01:00:00.000Z', pollIntervalMs: 5000,
        }})))
    """)
    body = _run_scenario(script)
    assert "context_pct" not in body, body


def test_heartbeat_body_includes_context_pct_when_provided():
    script = textwrap.dedent(f"""
        import {{ buildHeartbeatBody }} from '{HEARTBEAT_MJS.as_posix()}'
        process.stdout.write(JSON.stringify(buildHeartbeatBody({{
          nowIso: '2026-06-09T01:00:00.000Z', pollIntervalMs: 5000, contextPct: 73,
        }})))
    """)
    body = _run_scenario(script)
    assert body["context_pct"] == 73, body


def test_heartbeat_body_sends_context_pct_zero():
    script = textwrap.dedent(f"""
        import {{ buildHeartbeatBody }} from '{HEARTBEAT_MJS.as_posix()}'
        process.stdout.write(JSON.stringify(buildHeartbeatBody({{
          nowIso: '2026-06-09T01:00:00.000Z', pollIntervalMs: 5000, contextPct: 0,
        }})))
    """)
    body = _run_scenario(script)
    assert body["context_pct"] == 0, body


def test_heartbeat_body_includes_state_detail_with_declaration():
    script = textwrap.dedent(f"""
        import {{ buildHeartbeatBody }} from '{HEARTBEAT_MJS.as_posix()}'
        process.stdout.write(JSON.stringify(buildHeartbeatBody({{
          nowIso: '2026-09-15T01:00:00.000Z', pollIntervalMs: 2000,
          declaredState: 'awaiting_human', declaredAt: '2026-09-15T01:00:00.000Z',
          stateDetail: 'Claude needs your permission to use Bash',
        }})))
    """)
    body = _run_scenario(script)
    assert body["state_detail"] == "Claude needs your permission to use Bash", body


def test_heartbeat_body_omits_state_detail_without_declaration():
    script = textwrap.dedent(f"""
        import {{ buildHeartbeatBody }} from '{HEARTBEAT_MJS.as_posix()}'
        process.stdout.write(JSON.stringify(buildHeartbeatBody({{
          nowIso: '2026-09-15T01:00:00.000Z', pollIntervalMs: 2000,
          stateDetail: 'orphan detail with no state',
        }})))
    """)
    body = _run_scenario(script)
    assert "state_detail" not in body, body


def test_heartbeat_body_clears_stale_shutdown_on_default_call():
    script = textwrap.dedent(f"""
        import {{ buildHeartbeatBody }} from '{HEARTBEAT_MJS.as_posix()}'
        const body = buildHeartbeatBody({{
          nowIso: '2026-06-09T01:00:00.000Z',
          pollIntervalMs: 2000,
        }})
        process.stdout.write(JSON.stringify(body))
    """)
    body = _run_scenario(script)
    assert body.get("shutdown") is False, body


def test_heartbeat_body_sets_shutdown_when_true():
    script = textwrap.dedent(f"""
        import {{ buildHeartbeatBody }} from '{HEARTBEAT_MJS.as_posix()}'
        const body = buildHeartbeatBody({{
          nowIso: '2026-06-09T01:00:00.000Z',
          pollIntervalMs: 2000,
          shutdown: true,
        }})
        process.stdout.write(JSON.stringify(body))
    """)
    body = _run_scenario(script)
    assert body.get("shutdown") is True


def test_poll_loop_produces_one_heartbeat_per_iteration():
    script = textwrap.dedent(f"""
        import {{ runPollLoopForTest }} from '{HEARTBEAT_MJS.as_posix()}'
        let counter = 0
        const nowFn = () => `2026-06-09T01:00:0${{counter++}}.000Z`
        const result = await runPollLoopForTest({{
          pollOnceFn: async () => {{ /* no-op success */ }},
          putFn: async () => {{ /* no-op success */ }},
          nowFn,
          pollIntervalMs: 2000,
          iterations: 5,
        }})
        process.stdout.write(JSON.stringify({{
          writes: result.writes.length,
          pollErrors: result.pollErrors.length,
          putErrors: result.putErrors.length,
          shutdownStamped: result.writes[result.writes.length - 1].shutdown === true,
        }}))
    """)
    result = _run_scenario(script)
    assert result["writes"] == 6
    assert result["pollErrors"] == 0
    assert result["putErrors"] == 0
    assert result["shutdownStamped"] is True


def test_poll_loop_still_heartbeats_when_poll_throws():
    script = textwrap.dedent(f"""
        import {{ runPollLoopForTest }} from '{HEARTBEAT_MJS.as_posix()}'
        let i = 0
        const nowFn = () => `2026-06-09T01:00:0${{i++}}.000Z`
        const result = await runPollLoopForTest({{
          pollOnceFn: async () => {{ throw new Error('simulated poll failure') }},
          putFn: async () => {{ /* heartbeat sink is healthy */ }},
          nowFn,
          pollIntervalMs: 2000,
          iterations: 3,
        }})
        process.stdout.write(JSON.stringify({{
          writes: result.writes.length,
          pollErrors: result.pollErrors.length,
          // Heartbeat advanced even though every poll failed.
          allWritesHaveLastPollAt: result.writes.every(w => w.last_poll_at),
        }}))
    """)
    result = _run_scenario(script)
    assert result["writes"] == 4
    assert result["pollErrors"] == 3
    assert result["allWritesHaveLastPollAt"] is True


def test_poll_loop_survives_putfn_rejection():
    script = textwrap.dedent(f"""
        import {{ runPollLoopForTest }} from '{HEARTBEAT_MJS.as_posix()}'
        let i = 0
        const nowFn = () => `2026-06-09T01:00:0${{i++}}.000Z`
        const result = await runPollLoopForTest({{
          pollOnceFn: async () => {{ /* succeeded */ }},
          putFn: async () => {{ throw new Error('cloud unreachable') }},
          nowFn,
          pollIntervalMs: 2000,
          iterations: 4,
        }})
        process.stdout.write(JSON.stringify({{
          writes: result.writes.length,
          putErrors: result.putErrors.length,
        }}))
    """)
    result = _run_scenario(script)
    assert result["writes"] == 5
    assert result["putErrors"] == 5


def test_poll_loop_shutdown_write_carries_shutdown_true():
    script = textwrap.dedent(f"""
        import {{ runPollLoopForTest }} from '{HEARTBEAT_MJS.as_posix()}'
        const result = await runPollLoopForTest({{
          pollOnceFn: async () => {{}},
          putFn: async () => {{}},
          nowFn: () => '2026-06-09T01:00:00.000Z',
          pollIntervalMs: 2000,
          iterations: 2,
        }})
        const writes = result.writes
        const lastWrite = writes[writes.length - 1]
        process.stdout.write(JSON.stringify({{
          totalWrites: writes.length,
          // Iteration writes must NOT have shutdown=true.
          iterationsHaveShutdown: writes.slice(0, -1).some(w => w.shutdown === true),
          finalIsShutdown: lastWrite.shutdown === true,
          finalHasInterval: lastWrite.poll_interval_ms === 2000,
        }}))
    """)
    result = _run_scenario(script)
    assert result["totalWrites"] == 3
    assert result["iterationsHaveShutdown"] is False
    assert result["finalIsShutdown"] is True
    assert result["finalHasInterval"] is True
