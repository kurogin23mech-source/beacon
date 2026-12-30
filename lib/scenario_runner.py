from __future__ import annotations

import json
import os
import subprocess
import tempfile
from pathlib import Path
from typing import Optional

import inward_inject
import store_local

REPO_ROOT = Path(__file__).resolve().parents[1]
DEFAULT_BEACON_BIN = str(REPO_ROOT / "bin" / "beacon")

STEP_PERSONA_CLI = "persona_cli"
STEP_INBOUND_STIMULUS = "inbound_stimulus"
STEP_ASSERT = "assert"
VALID_STEP_KINDS = {STEP_PERSONA_CLI, STEP_INBOUND_STIMULUS, STEP_ASSERT}

TIER_LOCAL = "local"
TIER_CLOUD_EPHEMERAL = "cloud-ephemeral"
VALID_TIERS = {TIER_LOCAL, TIER_CLOUD_EPHEMERAL}

QS_NEEDS_REWRITE = "needs-observable-rewrite"
QS_OUT_OF_SCOPE = "out-of-scope-boundary"
VALID_QS_REASONS = {QS_NEEDS_REWRITE, QS_OUT_OF_SCOPE}

def _inv_no_cloud_json(workdir: Path) -> bool:
    return not (workdir / ".beacon" / "cloud.json").exists()


STRUCTURAL_INVARIANTS = {
    "no_cloud_json": _inv_no_cloud_json,
}


class ScenarioError(Exception):
    pass


def validate_scenario(scenario: dict) -> None:
    if not isinstance(scenario, dict) or not isinstance(scenario.get("steps"), list):
        raise ScenarioError("scenario must be a dict with a 'steps' list")
    tier = scenario.get("tier", TIER_LOCAL)
    if tier not in VALID_TIERS:
        raise ScenarioError(
            f"unknown tier {tier!r} (valid: {sorted(VALID_TIERS)}) — 方針6: local "
            "を広く / cloud-ephemeral は cloud 固有パスのみ")
    for i, step in enumerate(scenario["steps"]):
        if not isinstance(step, dict):
            raise ScenarioError(f"step {i}: must be an object")
        kind = step.get("kind")
        if kind not in VALID_STEP_KINDS:
            raise ScenarioError(
                f"step {i}: unknown kind {kind!r} (valid: {sorted(VALID_STEP_KINDS)})")
        if kind == STEP_PERSONA_CLI:
            if not isinstance(step.get("argv"), list) or not step["argv"]:
                raise ScenarioError(f"step {i}: persona_cli needs a non-empty argv list")
        elif kind == STEP_INBOUND_STIMULUS:
            if not step.get("target") or not step.get("summary"):
                raise ScenarioError(
                    f"step {i}: inbound_stimulus needs 'target' and 'summary'")
        else:
            if not (step.get("spec_source") or "").strip():
                raise ScenarioError(
                    f"step {i}: assert needs 'spec_source' (期待値の SPEC 出典一文)")
            if not (step.get("observation_basis") or "").strip():
                raise ScenarioError(
                    f"step {i}: assert needs 'observation_basis' (観測 field + "
                    "なぜ SPEC 概念に対応するか)")
            if step.get("assert") == "structural_invariant":
                inv = step.get("invariant")
                if inv not in STRUCTURAL_INVARIANTS:
                    raise ScenarioError(
                        f"step {i}: unknown structural invariant {inv!r} "
                        f"(known: {sorted(STRUCTURAL_INVARIANTS)})")
    for j, qs in enumerate(scenario.get("quality_signals", []) or []):
        if not isinstance(qs, dict):
            raise ScenarioError(f"quality_signals[{j}]: must be an object")
        if qs.get("reason_type") not in VALID_QS_REASONS:
            raise ScenarioError(
                f"quality_signals[{j}]: reason_type must be one of "
                f"{sorted(VALID_QS_REASONS)} (欠陥=needs-observable-rewrite か "
                f"正しくスコープ外=out-of-scope-boundary か を区別する)")


def _seed_project(workdir: Path, seed: dict, beacon_bin: str, base_env: dict) -> Path:
    seed = seed or {}
    profession = str(seed.get("profession", "dev") or "dev")
    env = dict(base_env)
    env["BEACON_SESSION_KIND"] = "machine"

    argv = [
        beacon_bin, "init",
        "--name", seed.get("name", "Scenario Project"),
        "--objective", seed.get("objective", "auto-debug scenario"),
        "--profession", profession,
        "--storage", "local",
        "--retro-day", seed.get("retro_day", "monday"),
    ]
    proc = subprocess.run(
        argv,
        cwd=str(workdir),
        env=env,
        stdin=subprocess.DEVNULL,
        capture_output=True,
        text=True,
    )
    pf = workdir / ".beacon" / "project.json"
    if proc.returncode != 0 or not pf.exists():
        raise ScenarioError(
            f"seed failed (beacon init, profession={profession}): "
            f"exit={proc.returncode} stderr={proc.stderr.strip()[:400]}")
    return pf


def _run_persona_cli(step: dict, workdir: Path, beacon_bin: str, env: dict) -> dict:
    argv = step.get("argv")
    if not isinstance(argv, list) or not argv:
        raise ScenarioError("persona_cli step needs a non-empty argv list")
    proc = subprocess.run(
        [beacon_bin, *[str(a) for a in argv]],
        cwd=str(workdir),
        env=env,
        stdin=subprocess.DEVNULL,
        capture_output=True,
        text=True,
    )
    expect_exit = step.get("expect_exit", 0)
    ok = proc.returncode == expect_exit
    out = {
        "returncode": proc.returncode,
        "stdout": proc.stdout,
        "stderr": proc.stderr,
        "ok": ok,
    }
    if not ok:
        out["reason"] = (
            f"exit {proc.returncode} != expected {expect_exit}: "
            f"{(proc.stderr or proc.stdout).strip()[:300]}")
    return out


def _run_inbound_stimulus(step: dict, project_file: Path) -> dict:
    target = step.get("target")
    summary = step.get("summary")
    if not target or not summary:
        raise ScenarioError(
            "inbound_stimulus step needs 'target' and 'summary'")
    from store import get_store
    store = get_store(project_file=str(project_file))
    data = store.load_project()
    try:
        res = inward_inject.inject_inbound_communication(
            data, target, summary,
            channel=step.get("channel", "email"),
            body=step.get("body", ""),
            source_ref=step.get("source_ref", ""),
            source_url=step.get("source_url", ""),
            occurred_at=step.get("occurred_at", ""),
            at=step.get("at", ""))
    except ValueError as e:
        return {"ok": False, "reason": f"inject failed: {e}"}
    store.save_project(data)
    ok = True
    reason = None
    if step.get("expect_ingested") is True and not res["ingested"]:
        ok = False
        reason = (f"expected ingest (ball→self) but ball_after="
                  f"{res['ball_after']!r}")
    out = {"inject": res, "ok": ok}
    if reason:
        out["reason"] = reason
    return out


def _walk_json_path(obj, path: str):
    cur = obj
    for part in str(path).split("."):
        if part == "":
            continue
        if isinstance(cur, list):
            try:
                cur = cur[int(part)]
            except (ValueError, IndexError):
                return None, False
        elif isinstance(cur, dict):
            if part not in cur:
                return None, False
            cur = cur[part]
        else:
            return None, False
    return cur, True


def _run_assert(step: dict, last_cli: Optional[dict], workdir: Path) -> dict:
    spec_source = (step.get("spec_source") or "").strip()
    if not spec_source:
        raise ScenarioError(
            "assert step must carry 'spec_source' (方針3: オラクルは SPEC 由来 "
            "+ 出典一文) — assertion without expected-value provenance is refused")
    observation_basis = (step.get("observation_basis") or "").strip()
    if not observation_basis:
        raise ScenarioError(
            "assert step must carry 'observation_basis' (leader 論点2: どの CLI "
            "field で観測するか + なぜ SPEC 概念に対応するか) — assertion without "
            "observation provenance is refused")
    kind = step.get("assert")
    if last_cli is None and kind in ("exit_code", "stdout_contains",
                                     "stdout_not_contains", "json_path"):
        raise ScenarioError(
            f"assert '{kind}' has no preceding persona_cli output to check")

    def result(ok, reason=None):
        out = {"ok": ok, "assert": kind, "spec_source": spec_source,
               "observation_basis": observation_basis}
        if reason:
            out["reason"] = reason
        return out

    if kind == "structural_invariant":
        inv = step["invariant"]
        holds = STRUCTURAL_INVARIANTS[inv](workdir)
        return result(holds, None if holds
                      else f"structural invariant {inv!r} does not hold")

    if kind == "exit_code":
        want = step.get("value", 0)
        got = last_cli["returncode"]
        return result(got == want, None if got == want
                      else f"exit {got} != {want}")
    if kind == "stdout_contains":
        want = str(step.get("value", ""))
        return result(want in last_cli["stdout"], None
                      if want in last_cli["stdout"]
                      else f"stdout does not contain {want!r}")
    if kind == "stdout_not_contains":
        want = str(step.get("value", ""))
        absent = want not in last_cli["stdout"]
        return result(absent, None if absent
                      else f"stdout unexpectedly contains {want!r}")
    if kind == "json_path":
        try:
            parsed = json.loads(last_cli["stdout"])
        except (json.JSONDecodeError, TypeError) as e:
            return result(False, f"stdout is not JSON: {e}")
        got, found = _walk_json_path(parsed, step.get("path", ""))
        if not found:
            return result(False, f"path {step.get('path')!r} not found")
        want = step.get("value")
        return result(got == want,
                      None if got == want else f"{got!r} != {want!r}")
    raise ScenarioError(f"unknown assert type: {kind!r}")


def run_scenario(scenario: dict, *, workdir: Optional[str] = None,
                 beacon_bin: Optional[str] = None,
                 env: Optional[dict] = None) -> dict:
    validate_scenario(scenario)

    if scenario.get("tier") == TIER_CLOUD_EPHEMERAL:
        import scenario_cloud
        return scenario_cloud.run_cloud_scenario(
            scenario, beacon_bin=beacon_bin, env=env)

    beacon_bin = beacon_bin or DEFAULT_BEACON_BIN
    base_env = dict(env if env is not None else os.environ)

    owns_dir = workdir is None
    workdir = Path(workdir) if workdir else Path(tempfile.mkdtemp(prefix="beacon-scenario-"))
    workdir.mkdir(parents=True, exist_ok=True)

    project_file = _seed_project(workdir, scenario.get("seed", {}),
                                 beacon_bin, base_env)

    step_reports: list = []
    last_cli: Optional[dict] = None
    failure: Optional[dict] = None

    for i, step in enumerate(scenario["steps"]):
        kind = step["kind"]
        label = step.get("label", "")
        if kind == STEP_PERSONA_CLI:
            r = _run_persona_cli(step, workdir, beacon_bin, base_env)
            last_cli = r
        elif kind == STEP_INBOUND_STIMULUS:
            r = _run_inbound_stimulus(step, project_file)
        else:
            r = _run_assert(step, last_cli, workdir)

        entry = {"index": i, "kind": kind, "label": label, **r}
        step_reports.append(entry)
        if not r.get("ok", False) and failure is None:
            failure = {"index": i, "kind": kind,
                       "reason": r.get("reason", "step failed")}
            if r.get("spec_source"):
                failure["spec_source"] = r["spec_source"]
            if r.get("observation_basis"):
                failure["observation_basis"] = r["observation_basis"]

    return {
        "name": scenario.get("name", ""),
        "spec_ref": scenario.get("spec_ref", ""),
        "workdir": str(workdir),
        "owns_workdir": owns_dir,
        "passed": failure is None,
        "steps": step_reports,
        "failure": failure,
    }
