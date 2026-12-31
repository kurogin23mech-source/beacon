from __future__ import annotations

import scenario_runner

DISP_SCENARIO = "scenario"
DISP_VERIFIED_BY_TEST = "verified-by-test"
DISP_QS_NEEDS_REWRITE = scenario_runner.QS_NEEDS_REWRITE
DISP_QS_OUT_OF_SCOPE = scenario_runner.QS_OUT_OF_SCOPE

VALID_DISPOSITIONS = {
    DISP_SCENARIO,
    DISP_VERIFIED_BY_TEST,
    DISP_QS_NEEDS_REWRITE,
    DISP_QS_OUT_OF_SCOPE,
}


class CoverageError(Exception):
    pass


def validate_coverage(coverage: dict) -> None:
    if not isinstance(coverage, dict):
        raise CoverageError("coverage must be an object")
    if not (coverage.get("milestone") or "").strip():
        raise CoverageError("coverage needs a 'milestone'")
    if not (coverage.get("spec_ref") or "").strip():
        raise CoverageError("coverage needs a 'spec_ref' (the SPEC being dogfooded)")
    acs = coverage.get("acs")
    if not isinstance(acs, list) or not acs:
        raise CoverageError("coverage needs a non-empty 'acs' list")
    seen = set()
    for i, ac in enumerate(acs):
        if not isinstance(ac, dict):
            raise CoverageError(f"acs[{i}] must be an object")
        ac_id = (ac.get("ac") or "").strip()
        if not ac_id:
            raise CoverageError(f"acs[{i}] needs an 'ac' id (e.g. 'AC4')")
        if ac_id in seen:
            raise CoverageError(f"acs[{i}]: duplicate AC id {ac_id!r}")
        seen.add(ac_id)
        if ac.get("disposition") not in VALID_DISPOSITIONS:
            raise CoverageError(
                f"acs[{i}] ({ac_id}): disposition must be one of "
                f"{sorted(VALID_DISPOSITIONS)} — 3-way taxonomy (scenario / "
                f"verified-by-test / quality-signal); got {ac.get('disposition')!r}")
        if not (ac.get("evidence") or "").strip():
            raise CoverageError(
                f"acs[{i}] ({ac_id}): needs 'evidence' (scenario path / test path "
                "/ reason) — an AC cannot be dispositioned without saying HOW")


def summarize(coverage: dict) -> dict:
    by = {d: 0 for d in VALID_DISPOSITIONS}
    for ac in coverage.get("acs", []):
        by[ac["disposition"]] = by.get(ac["disposition"], 0) + 1
    covered = by[DISP_SCENARIO] + by[DISP_VERIFIED_BY_TEST]
    gaps = by[DISP_QS_NEEDS_REWRITE] + by[DISP_QS_OUT_OF_SCOPE]
    return {"by_disposition": by, "covered": covered, "quality_signals": gaps,
            "total": len(coverage.get("acs", []))}
