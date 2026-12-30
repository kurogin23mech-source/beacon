from __future__ import annotations

import json
import tempfile
import time
from pathlib import Path
from typing import Callable, Optional

import cloud_write_guard
import scenario_runner

ScenarioError = scenario_runner.ScenarioError

TEST_RESIDUE_PREFIX = "scenario-ephemeral-test-"


def _default_client_factory():
    from auth import load_credentials
    from api_client import ApiClient
    from commands_shared import _resolve_active_api_url, _extract_token
    creds = load_credentials()
    if creds is None:
        raise ScenarioError("not logged in — run: beacon auth login "
                            "(cloud-ephemeral needs cloud credentials)")
    api_url = _resolve_active_api_url()
    return ApiClient(api_url, _extract_token(creds)), api_url


def _run_cloud_steps(scenario: dict, workdir: Path, ephemeral_id: str,
                     beacon_bin: Optional[str], env: Optional[dict]) -> dict:
    bin_ = beacon_bin or scenario_runner.DEFAULT_BEACON_BIN
    import os as _os
    base_env = dict(env if env is not None else _os.environ)
    step_reports: list = []
    last_cli: Optional[dict] = None
    failure: Optional[dict] = None
    for i, step in enumerate(scenario["steps"]):
        kind = step["kind"]
        if kind == scenario_runner.STEP_PERSONA_CLI:
            r = scenario_runner._run_persona_cli(step, workdir, bin_, base_env)
            last_cli = r
        else:
            r = scenario_runner._run_assert(step, last_cli, workdir)
        entry = {"index": i, "kind": kind, "label": step.get("label", ""), **r}
        step_reports.append(entry)
        if not r.get("ok", False) and failure is None:
            failure = {"index": i, "kind": kind,
                       "reason": r.get("reason", "step failed")}
            for k in ("spec_source", "observation_basis"):
                if r.get(k):
                    failure[k] = r[k]
    return {"steps": step_reports, "failure": failure, "passed": failure is None}


def run_cloud_scenario(scenario: dict, *,
                       client_factory: Optional[Callable] = None,
                       beacon_bin: Optional[str] = None,
                       env: Optional[dict] = None,
                       now: Optional[Callable[[], float]] = None,
                       _step_runner: Optional[Callable] = None) -> dict:
    scenario_runner.validate_scenario(scenario)
    for i, step in enumerate(scenario["steps"]):
        if step.get("kind") == scenario_runner.STEP_INBOUND_STIMULUS:
            raise ScenarioError(
                f"step {i}: inbound_stimulus is not supported in cloud-ephemeral "
                "tier yet (use local tier; a cloud inject seam is added when a "
                "journey genuinely needs it — YAGNI, SPEC 方針6 最小開始)")

    client, api_url = (client_factory or _default_client_factory)()
    if cloud_write_guard.is_prod_api_url(api_url):
        raise ScenarioError(
            f"refusing cloud-ephemeral run against production ({api_url}) — "
            "point at a non-prod endpoint (the throwaway project must not land "
            "in the production directory)")

    stamp = int((now or time.time)())
    ephemeral_id = f"{TEST_RESIDUE_PREFIX}{stamp}"
    seed = scenario.get("seed", {}) or {}
    name = seed.get("name", "scenario ephemeral")
    objective = seed.get("objective", "cloud-ephemeral scenario")

    runner = _step_runner or _run_cloud_steps
    with cloud_write_guard.disposable_project(client, ephemeral_id, name, objective):
        workdir = Path(tempfile.mkdtemp(prefix="beacon-cloud-scenario-"))
        (workdir / ".beacon").mkdir(parents=True, exist_ok=True)
        (workdir / ".beacon" / "cloud.json").write_text(
            json.dumps({"project_id": ephemeral_id, "api_url": api_url}),
            encoding="utf-8")
        inner = runner(scenario, workdir, ephemeral_id, beacon_bin, env)

    return {
        "name": scenario.get("name", ""),
        "spec_ref": scenario.get("spec_ref", ""),
        "workdir": str(workdir),
        "mode": "cloud",
        "ephemeral_project_id": ephemeral_id,
        "passed": inner["passed"],
        "steps": inner["steps"],
        "failure": inner["failure"],
    }
