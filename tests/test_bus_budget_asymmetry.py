from __future__ import annotations

import json
import os
import shutil
import subprocess
import sys
import textwrap
from pathlib import Path

import pytest

REPO_ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(REPO_ROOT / "lib"))
os.environ.setdefault("BEACON_OPERATIONS_BACKEND", "mock")

import commands
import cmd_bus

BUS_BUDGET_MJS = REPO_ROOT / "channel" / "bus-budget.mjs"


def _have_node() -> bool:
    return shutil.which("node") is not None


pytestmark = pytest.mark.skipif(
    not _have_node(), reason="node not available — MCP gate is Node-only"
)


def _mcp_consume(project_root: Path) -> dict:
    script = textwrap.dedent(f"""
        import {{ consumeBusBudgetOne }} from '{BUS_BUDGET_MJS.as_posix()}'
        const out = consumeBusBudgetOne(process.argv[1])
        process.stdout.write(JSON.stringify(out))
    """)
    proc = subprocess.run(
        ["node", "--input-type=module", "-e", script, "--", str(project_root)],
        capture_output=True, text=True, timeout=30,
    )
    if proc.returncode != 0:
        raise RuntimeError(f"node probe failed: {proc.stderr!r}")
    return json.loads(proc.stdout)


def _cli_consume(project_root: Path, monkeypatch) -> tuple[bool, dict]:
    beacon_dir = project_root / ".beacon"
    monkeypatch.setenv("BEACON_PROJECT_FILE", str(beacon_dir / "project.json"))
    monkeypatch.chdir(project_root)
    return cmd_bus._bus_budget_consume_one()


@pytest.fixture
def project_root(tmp_path):
    beacon_dir = tmp_path / ".beacon"
    beacon_dir.mkdir()
    (beacon_dir / "project.json").write_text(
        json.dumps({"name": "t", "milestones": []})
    )
    return tmp_path


def _write_budget(root: Path, *, total: int, used: int = 0) -> None:
    (root / ".beacon" / "bus-budget.json").write_text(
        json.dumps({"total": total, "used": used,
                    "granted_at": "2026-07-12T00:00:00Z", "channels": []}),
        encoding="utf-8",
    )


def test_missing_file_cli_allows_but_mcp_refuses(project_root, monkeypatch):
    cli_allowed, _ = _cli_consume(project_root, monkeypatch)
    mcp = _mcp_consume(project_root)

    assert cli_allowed is True, (
        "CLI (human) must ALLOW a manual send when no budget is granted — "
        "requiring `grant` for a hand-typed DM would break normal use."
    )
    assert mcp["allowed"] is False and mcp["reason"] == "not_granted", (
        "MCP (AI) must REFUSE when no budget is granted — autonomous replies "
        "are default-OFF. Aligning it to the CLI would remove armed mode's "
        "core safety."
    )
    assert cli_allowed != mcp["allowed"], (
        "the missing-file asymmetry (CLI allow / MCP refuse) is INTENTIONAL "
        "(ms-100 e-3310 / SPEC PVaNf6HYFjucgBS3lkQF) — do not unify"
    )


def test_exhausted_both_refuse(project_root, monkeypatch):
    _write_budget(project_root, total=1, used=1)
    cli_allowed, _ = _cli_consume(project_root, monkeypatch)
    mcp = _mcp_consume(project_root)
    assert cli_allowed is False
    assert mcp["allowed"] is False and mcp["reason"] == "exhausted"


def test_zero_total_both_allow_without_decrement(project_root, monkeypatch):
    _write_budget(project_root, total=0, used=0)
    cli_allowed, cli_state = _cli_consume(project_root, monkeypatch)
    mcp = _mcp_consume(project_root)
    assert cli_allowed is True and cli_state["armed"] is False
    assert mcp["allowed"] is True and mcp["budget"]["armed"] is False


def test_armed_with_room_both_allow_and_decrement(project_root, monkeypatch):
    _write_budget(project_root, total=3, used=0)
    cli_allowed, _ = _cli_consume(project_root, monkeypatch)
    assert cli_allowed is True
    after_cli = json.loads(
        (project_root / ".beacon" / "bus-budget.json").read_text())
    assert after_cli["used"] == 1

    mcp = _mcp_consume(project_root)
    assert mcp["allowed"] is True
    after_mcp = json.loads(
        (project_root / ".beacon" / "bus-budget.json").read_text())
    assert after_mcp["used"] == 2, "both gates persist the same file/counter"
