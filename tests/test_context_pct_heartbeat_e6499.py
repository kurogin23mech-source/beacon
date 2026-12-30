from __future__ import annotations

import json
import os
import shutil
import subprocess
import sys
import textwrap
from pathlib import Path

import pytest

REPO = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(REPO / "beacon_cli" / "hooks"))
import context_monitor as cm


class TestMonitorPersist:
    def test_save_state_writes_context_fields(self, tmp_path):
        state = tmp_path / "context-usage-state.json"
        cm._save_state(state, "sess-1", [20, 40],
                       context_pct=57, context_used=114000, context_limit=200000)
        data = json.loads(state.read_text())
        assert data["session_id"] == "sess-1"
        assert data["notified_thresholds"] == [20, 40]
        assert data["context_pct"] == 57
        assert data["context_used"] == 114000
        assert data["context_limit"] == 200000

    def test_save_state_omits_context_when_absent(self, tmp_path):
        state = tmp_path / "context-usage-state.json"
        cm._save_state(state, "sess-1", [])
        data = json.loads(state.read_text())
        assert "context_pct" not in data

    def test_save_state_zero_pct_is_written(self, tmp_path):
        state = tmp_path / "context-usage-state.json"
        cm._save_state(state, "s", [], context_pct=0)
        assert json.loads(state.read_text())["context_pct"] == 0


def _have_node() -> bool:
    return shutil.which("node") is not None


jsmark = pytest.mark.skipif(not _have_node(), reason="node not available")


def _py_body(**kw):
    sys.path.insert(0, str(REPO / "lib"))
    import bus_protocol
    return bus_protocol.heartbeat_body("2026-09-15T00:00:00Z", poll_interval_ms=2000, **kw)


def _js_body_kwargs_json(js_kwargs_json: str):
    hb = (REPO / "channel" / "bus-heartbeat.mjs").as_posix()
    script = textwrap.dedent(f"""
        import {{ buildHeartbeatBody }} from '{hb}'
        const body = buildHeartbeatBody(Object.assign(
          {{ nowIso: '2026-09-15T00:00:00Z', pollIntervalMs: 2000 }},
          {js_kwargs_json}))
        process.stdout.write(JSON.stringify(body))
    """)
    proc = subprocess.run(["node", "--input-type=module", "-e", script],
                          capture_output=True, text=True, timeout=30)
    assert proc.returncode == 0, proc.stderr
    return json.loads(proc.stdout)


class TestTwinParity:
    def test_python_body_builder_has_context_pct_param(self):
        import inspect
        sys.path.insert(0, str(REPO / "lib"))
        import bus_protocol
        sig = inspect.signature(bus_protocol.heartbeat_body)
        assert "context_pct" in sig.parameters, (
            "lib/bus_protocol.heartbeat_body lost context_pct — edit both twins")

    @jsmark
    def test_twins_emit_same_context_pct_value(self):
        py = _py_body(context_pct=73)
        js = _js_body_kwargs_json('{ contextPct: 73 }')
        assert py["context_pct"] == 73
        assert js["context_pct"] == 73
        assert py["context_pct"] == js["context_pct"]

    @jsmark
    def test_twins_both_omit_when_absent(self):
        py = _py_body()
        js = _js_body_kwargs_json('{}')
        assert "context_pct" not in py
        assert "context_pct" not in js

    @jsmark
    def test_twins_both_keep_zero(self):
        py = _py_body(context_pct=0)
        js = _js_body_kwargs_json('{ contextPct: 0 }')
        assert py["context_pct"] == 0
        assert js["context_pct"] == 0

    def test_server_model_round_trips_context_pct(self):
        sys.path.insert(0, str(REPO / "server"))
        os.environ.setdefault("BEACON_OPERATIONS_BACKEND", "mock")
        import routers_projects
        body = routers_projects.SessionUpsert(last_active="x", context_pct=73)
        payload = {k: v for k, v in body.model_dump().items() if v is not None}
        assert payload["context_pct"] == 73
        empty = routers_projects.SessionUpsert(last_active="x")
        assert "context_pct" not in {
            k: v for k, v in empty.model_dump().items() if v is not None}
