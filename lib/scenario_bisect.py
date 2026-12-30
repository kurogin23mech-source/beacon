from __future__ import annotations

import json
from pathlib import Path
from typing import Optional

import occupation

LAYER_CLI = "L_cli"
LAYER_ENGINE = "L_engine"
LAYER_STORE = "L_store"
LAYER_API = "L_api"

_CLI_SURFACE_SIGNS = ("usage:", "unknown ", "unknown flag", "invalid choice",
                      "is required", "unrecognized", "no such")
_ENGINE_SIGNS = ("traceback", "error:")


def _load_raw_store(workdir: str) -> Optional[dict]:
    if not workdir:
        return None
    pf = Path(workdir) / ".beacon" / "project.json"
    try:
        return json.loads(pf.read_text(encoding="utf-8"))
    except (OSError, json.JSONDecodeError):
        return None


def _all_evidence(store: dict) -> list:
    return [ev for ev, _target, _arm in occupation.iter_evidence(store)]


def _has_injected_communication(store: dict) -> bool:
    return any((c.get("source") or {}).get("injected")
               for c in _all_evidence(store))


def _diagnose_persona_cli(fstep: dict) -> dict:
    stderr = (fstep.get("stderr") or "").lower()
    stdout = (fstep.get("stdout") or "").lower()
    blob = stderr + "\n" + stdout
    if any(s in blob for s in _CLI_SURFACE_SIGNS):
        layer = LAYER_CLI
        why = ("the persona's operation is not valid against the CLI surface "
               "(arg/dispatch/interface gap) — the operation a real user would "
               "do is unsupported or changed")
    elif any(s in blob for s in _ENGINE_SIGNS):
        layer = LAYER_ENGINE
        why = "the CLI dispatched but the engine (commands.py) errored while computing"
    else:
        layer = LAYER_ENGINE
        why = "the command failed after dispatch (no CLI-surface signature); engine-side"
    return {
        "responsible_layer": layer,
        "boundary": "persona_cli exit",
        "observed": f"exit {fstep.get('returncode')}: "
                    f"{(fstep.get('stderr') or fstep.get('stdout') or '').strip()[:200]}",
        "expected": "exit 0 (a persona operation in the journey should succeed)",
        "expected_provenance": "journey-contract",
        "why": why,
    }


def _diagnose_inbound(fstep: dict, store: Optional[dict]) -> dict:
    inj = fstep.get("inject") or {}
    reason = fstep.get("reason", "")
    if store is not None and _has_injected_communication(store):
        return {
            "responsible_layer": LAYER_ENGINE,
            "boundary": "ingest processing (derive after inbound)",
            "observed": f"ball_after={inj.get('ball_after')!r} (ingested={inj.get('ingested')})",
            "expected": "the injected inbound arrival returns the ball to us",
            "expected_provenance": "spec",
            "why": ("the擬似着信 IS in the store (injection persisted) but the "
                    "derived outcome is wrong — the ingest/derivation processing "
                    "is at fault (who_has_the_ball-class hole)"),
        }
    return {
        "responsible_layer": LAYER_STORE if store is not None else LAYER_ENGINE,
        "boundary": "inbound injection persistence",
        "observed": f"no injected communication in store; reason={reason!r}",
        "expected": "the injected inbound communication is persisted to the store",
        "expected_provenance": "spec",
        "why": ("the擬似着信 did not reach the store — injection/persistence "
                "failed (harness or store layer), not ingest processing"),
    }


def _diagnose_assert(fstep: dict, steps: list, failure: dict, store: Optional[dict],
                     baseline_report: Optional[dict]) -> dict:
    observed_reason = fstep.get("reason", "")
    out = {
        "responsible_layer": None,
        "boundary": "observation (assert)",
        "observed": observed_reason,
        "expected": f"per SPEC: {fstep.get('spec_source', '')}",
        "expected_provenance": "spec",
        "why": "",
    }

    had_inbound = any(s.get("kind") == "inbound_stimulus"
                      for s in steps[:failure["index"]])
    if had_inbound and store is not None and _has_injected_communication(store):
        out["responsible_layer"] = LAYER_ENGINE
        out["boundary"] = "read/derive (observation command)"
        out["why"] = ("the擬似着信 IS in the store, so the underlying data is "
                      "present — the observation command's read/derivation "
                      "produced the wrong value (e.g. reading a stale field "
                      "instead of the SPEC concept's realization)")
        return _with_differential(out, fstep, baseline_report)

    if store is None:
        out["responsible_layer"] = LAYER_STORE
        out["why"] = "the raw store (project.json) is unreadable — store-layer fault"
        return out
    out["responsible_layer"] = LAYER_ENGINE
    out["why"] = ("observed value diverged from the SPEC expectation; the raw "
                  "store is readable, so localize between engine (wrote wrong) "
                  "and read (derived wrong) via the differential below")
    return _with_differential(out, fstep, baseline_report)


def _with_differential(out: dict, fstep: dict, baseline_report: Optional[dict]) -> dict:
    if not baseline_report:
        return out
    idx = None
    for s in baseline_report.get("steps", []):
        if s.get("kind") == "assert" and s.get("spec_source") == fstep.get("spec_source"):
            idx = s
            break
    if idx is not None:
        out["differential"] = {
            "expected_provenance": "differential",
            "baseline_behaved": f"passing baseline's same assert: ok={idx.get('ok')}",
            "note": ("localization accelerator only — 'baseline behaved thus', "
                     "NOT 'SPEC requires thus'"),
        }
    return out


def diagnose_failure(scenario: dict, report: dict, *,
                     baseline_report: Optional[dict] = None) -> dict:
    if report.get("passed"):
        return {"diagnosable": False,
                "reason": "scenario passed — nothing to localize"}
    failure = report.get("failure") or {}
    steps = report.get("steps", [])
    idx = failure.get("index")
    fstep = steps[idx] if isinstance(idx, int) and 0 <= idx < len(steps) else {}
    store = _load_raw_store(report.get("workdir", ""))

    kind = failure.get("kind")
    if kind == "persona_cli":
        core = _diagnose_persona_cli(fstep)
    elif kind == "inbound_stimulus":
        core = _diagnose_inbound(fstep, store)
    elif kind == "assert":
        core = _diagnose_assert(fstep, steps, failure, store, baseline_report)
    else:
        core = {"responsible_layer": None, "boundary": "unknown",
                "observed": failure.get("reason", ""), "expected": "",
                "expected_provenance": "", "why": "unrecognized failure kind"}

    if report.get("mode") == "cloud" and core.get("responsible_layer") == LAYER_STORE:
        core["responsible_layer"] = LAYER_API
        core["boundary"] = core.get("boundary", "") + " (cloud: server API/DB)"

    layer = core.get("responsible_layer") or "?"
    summary = (f"層 {layer} が原因: {core['boundary']} で "
               f"observed={core['observed']} / expected={core['expected']} "
               f"(期待の出所: {core.get('expected_provenance') or '?'})")
    return {
        "diagnosable": True,
        "failing_step": {"index": idx, "kind": kind,
                         "label": fstep.get("label", "")},
        **core,
        "summary": summary,
    }
