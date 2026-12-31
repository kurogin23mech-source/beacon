from __future__ import annotations

import json
import re
from pathlib import Path
from typing import Optional

import scenario_runner

REPO_ROOT = Path(__file__).resolve().parents[1]
SCENARIOS_DIRNAME = "scenarios"

ScenarioError = scenario_runner.ScenarioError
QS_NEEDS_REWRITE = scenario_runner.QS_NEEDS_REWRITE
QS_OUT_OF_SCOPE = scenario_runner.QS_OUT_OF_SCOPE
VALID_QS_REASONS = scenario_runner.VALID_QS_REASONS


def _slugify(name: str) -> str:
    s = (name or "").strip().lower()
    s = re.sub(r"[\s/\\]+", "-", s)
    s = re.sub(r"[^0-9a-z぀-ヿ一-鿿\-_]", "", s)
    s = re.sub(r"-{2,}", "-", s).strip("-_")
    return s or "scenario"


def validate_saveable(scenario: dict) -> None:
    scenario_runner.validate_scenario(scenario)
    if not (scenario.get("milestone") or "").strip():
        raise ScenarioError(
            "saveable scenario needs a 'milestone' (どの MS の journey か — "
            "保存先 scenarios/<ms>/ と link に使う)")
    if not (scenario.get("spec_ref") or "").strip():
        raise ScenarioError(
            "saveable scenario needs a 'spec_ref' (オラクルの出所 SPEC doc id, 方針3)")


def scenario_path(scenario: dict, *, repo_root: Optional[Path] = None) -> Path:
    root = Path(repo_root or REPO_ROOT)
    ms = str(scenario["milestone"]).strip()
    slug = _slugify(scenario.get("name", ""))
    return root / SCENARIOS_DIRNAME / ms / f"{slug}.json"


def save_scenario(scenario: dict, *, repo_root: Optional[Path] = None) -> Path:
    validate_saveable(scenario)
    path = scenario_path(scenario, repo_root=repo_root)
    path.parent.mkdir(parents=True, exist_ok=True)
    path.write_text(
        json.dumps(scenario, ensure_ascii=False, indent=2, sort_keys=False) + "\n",
        encoding="utf-8")
    return path


def load_scenario(path) -> dict:
    data = json.loads(Path(path).read_text(encoding="utf-8"))
    validate_saveable(data)
    return data


def list_scenarios(*, repo_root: Optional[Path] = None,
                   milestone: Optional[str] = None) -> list:
    root = Path(repo_root or REPO_ROOT) / SCENARIOS_DIRNAME
    if not root.exists():
        return []
    globber = (root / milestone).glob("*.json") if milestone else root.glob("*/*.json")
    out = []
    for p in sorted(globber):
        try:
            data = json.loads(p.read_text(encoding="utf-8"))
        except (json.JSONDecodeError, OSError):
            continue
        out.append({
            "path": str(p),
            "milestone": data.get("milestone", p.parent.name),
            "name": data.get("name", p.stem),
            "spec_ref": data.get("spec_ref", ""),
            "step_count": len(data.get("steps", []) or []),
            "quality_signal_count": len(data.get("quality_signals", []) or []),
        })
    return out
