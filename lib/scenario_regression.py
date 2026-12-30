from __future__ import annotations

from typing import Optional

import scenario_bisect
import scenario_runner
import scenario_store

ORIGIN_INFRA = "infra"
ORIGIN_PRODUCT = "product"


def _run_one(row: dict) -> dict:
    base = {"path": row["path"], "name": row["name"],
            "spec_ref": row["spec_ref"], "milestone": row["milestone"]}
    try:
        scenario = scenario_store.load_scenario(row["path"])
        report = scenario_runner.run_scenario(scenario)
    except scenario_store.ScenarioError as e:
        return {**base, "passed": False, "origin": ORIGIN_INFRA,
                "reason": str(e), "diagnosis": None}
    if report["passed"]:
        return {**base, "passed": True, "origin": None, "diagnosis": None}
    diag = scenario_bisect.diagnose_failure(scenario, report)
    return {**base, "passed": False, "origin": ORIGIN_PRODUCT,
            "reason": (report.get("failure") or {}).get("reason", ""),
            "responsible_layer": diag.get("responsible_layer"),
            "diagnosis": diag}


def run_saved_scenarios(*, repo_root=None, milestone: Optional[str] = None) -> dict:
    rows = scenario_store.list_scenarios(repo_root=repo_root, milestone=milestone)
    results = [_run_one(r) for r in rows]
    return {
        "results": results,
        "all_passed": all(r["passed"] for r in results),
        "product_regressions": [r for r in results
                                if not r["passed"] and r["origin"] == ORIGIN_PRODUCT],
        "infra_failures": [r for r in results
                           if not r["passed"] and r["origin"] == ORIGIN_INFRA],
    }


ATTAINMENT_EVIDENCE_LABEL = (
    "これは『SPEC 由来 journey が実際に動く』構造的証拠 (journey-pass evidence) "
    "であって、『この MS が目的を達成した』という verdict ではない。あるべき意図の "
    "網羅性 (未実装の highest/high) や spirit の遵守 (letter-met/spirit-violated) は "
    "この証拠では答えられない — 最終的な達成判定は人間/leader のレビューが持つ "
    "(auto-close しない)。"
)


def attainment_evidence(milestone: str, *, repo_root=None) -> dict:
    run = run_saved_scenarios(repo_root=repo_root, milestone=milestone)
    return {
        "milestone": milestone,
        "kind": "journey-pass-evidence",
        "is_verdict": False,
        "label": ATTAINMENT_EVIDENCE_LABEL,
        "all_journeys_green": run["all_passed"],
        "journey_count": len(run["results"]),
        "journeys": [{"name": r["name"], "spec_ref": r["spec_ref"],
                      "passed": r["passed"], "origin": r["origin"],
                      "responsible_layer": r.get("responsible_layer")}
                     for r in run["results"]],
    }
