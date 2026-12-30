from __future__ import annotations

import os
import re

import yaml


WORKFLOW_PATH = os.path.join(
    os.path.dirname(__file__),
    "..",
    ".github",
    "workflows",
    "deploy-cloud-run.yml",
)


def _load_workflow() -> dict:
    with open(WORKFLOW_PATH, "r", encoding="utf-8") as f:
        return yaml.safe_load(f)


def _find_deploy_step_run() -> str:
    workflow = _load_workflow()
    jobs = workflow.get("jobs", {})
    deploy_job = jobs.get("deploy")
    assert deploy_job is not None, "deploy job missing in workflow"
    steps = deploy_job.get("steps", [])
    for step in steps:
        if step.get("name") == "Deploy to Cloud Run":
            run = step.get("run") or ""
            assert isinstance(run, str), "deploy step run body is not a string"
            return run
    raise AssertionError("'Deploy to Cloud Run' step not found in workflow")


def test_deploy_step_pins_min_instances_to_one():
    run = _find_deploy_step_run()
    assert re.search(r"--min-instances[=\s]+1\b", run), (
        "Cloud Run deploy step must pin --min-instances=1 to keep the WS "
        "subscriber-holding process alive across writes (ms-84 / e-2303). "
        f"Got run body:\n{run}"
    )


def test_deploy_step_caps_max_instances_to_three():
    run = _find_deploy_step_run()
    assert re.search(r"--max-instances[=\s]+3\b", run), (
        "Cloud Run deploy step must cap --max-instances=3 — the single-"
        "instance pin was relaxed in ms-95 / e-2448 after the user-scope "
        "429 saturation incident. Pub/Sub now fans WS broadcasts across "
        "instances so cross-instance subscriber loss is no longer an issue. "
        f"Got run body:\n{run}"
    )


def test_deploy_step_keeps_cache_bust():
    run = _find_deploy_step_run()
    assert "CACHE_BUST=" in run, (
        "Cloud Run deploy step must still pass CACHE_BUST (e-712 stale layer "
        "guard). e-2303 修復は CACHE_BUST を温存したまま行うべき。 "
        f"Got run body:\n{run}"
    )
