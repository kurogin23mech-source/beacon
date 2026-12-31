import pathlib

REPO_ROOT = pathlib.Path(__file__).resolve().parent.parent
WORKFLOW = REPO_ROOT / ".github" / "workflows" / "deploy-cloud-run.yml"


def _read_workflow() -> str:
    return WORKFLOW.read_text(encoding="utf-8")


def test_deploy_workflow_includes_timeout_flag():
    src = _read_workflow()
    assert "--timeout=3600" in src, (
        "deploy-cloud-run.yml must pass --timeout=3600 to gcloud run deploy "
        "(ms-84 / e-2322 — extend Cloud Run request timeout to 60 min so the "
        "WebSocket reconnect loop doesn't tick every 5 min). Default 300s "
        "kills WS connections, dropping live broadcasts in the dead window."
    )


def test_timeout_flag_sits_inside_deploy_step():
    src = _read_workflow()
    deploy_marker = "gcloud run deploy beacon-api-prod"
    assert deploy_marker in src
    deploy_start = src.index(deploy_marker)
    deploy_window = src[deploy_start:deploy_start + 1500]
    assert "--timeout=3600" in deploy_window, (
        "--timeout=3600 must live inside the gcloud run deploy command, not "
        "elsewhere in the workflow file."
    )


def test_e2303_single_instance_flags_still_present():
    src = _read_workflow()
    assert "--min-instances=1" in src, (
        "e-2303 single-instance pin lost — broadcast fanout regression. "
        "Re-add --min-instances=1 to the deploy step."
    )
    assert "--max-instances=1" in src, (
        "e-2303 single-instance pin lost — broadcast fanout regression. "
        "Re-add --max-instances=1 to the deploy step."
    )
