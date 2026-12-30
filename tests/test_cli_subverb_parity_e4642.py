from __future__ import annotations

import importlib.util
from pathlib import Path

import pytest

ROOT = Path(__file__).resolve().parent.parent


def _load_checker():
    spec = importlib.util.spec_from_file_location(
        "_cli_help_drift_e4642", ROOT / "scripts" / "check-cli-help-drift.py"
    )
    mod = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(mod)
    return mod


def test_bash_parser_extracts_inner_case_sub_verbs():
    mod = _load_checker()
    parser = mod._load_dispatch_parser()
    amap = mod._noun_alias_map(parser)
    bash = mod.parse_bin_sub_verbs(alias_map=amap)
    assert {"list", "add", "rename", "move", "remove"} <= bash.get("phase", set())
    assert {"add", "done", "list"} <= bash.get("task", set())
    assert {"join", "status"} <= bash.get("cloud", set())


def test_python_reader_sees_subparser_choices_only():
    mod = _load_checker()
    py = mod.python_sub_verbs()
    assert "list" in py.get("phase", set())
    assert {"add", "start", "done"} <= py.get("milestone", set())
    assert "note" not in py
    assert "sessions" not in py


def test_noun_aliases_collapse_to_canonical():
    mod = _load_checker()
    amap = mod._noun_alias_map(mod._load_dispatch_parser())
    assert amap.get("ms") == "milestone"
    assert amap.get("opp") == "opportunity"
    assert amap.get("acc") == "account"
    assert amap.get("milestone") == "milestone"


def test_current_tree_is_green_against_snapshot():
    mod = _load_checker()
    drift = mod.collect_subverb_drift()
    assert drift["ok"], (
        "unexpected sub-verb drift: "
        f"py={drift['missing_from_python_subverbs']} "
        f"bash={drift['missing_from_bash_subverbs']}"
    )


def test_removing_a_snapshot_entry_turns_it_red():
    mod = _load_checker()
    victim = "milestone cancel"
    assert victim in mod.ALLOW_SUBVERB_MISSING_FROM_PYTHON
    original = set(mod.ALLOW_SUBVERB_MISSING_FROM_PYTHON)
    try:
        mod.ALLOW_SUBVERB_MISSING_FROM_PYTHON.discard(victim)
        drift = mod.collect_subverb_drift()
        assert not drift["ok"]
        assert victim in drift["missing_from_python_subverbs"]
    finally:
        mod.ALLOW_SUBVERB_MISSING_FROM_PYTHON.clear()
        mod.ALLOW_SUBVERB_MISSING_FROM_PYTHON.update(original)


def test_new_bash_only_sub_verb_is_detected():
    mod = _load_checker()
    parser = mod._load_dispatch_parser()
    amap = mod._noun_alias_map(parser)
    py = mod.python_sub_verbs(parser=parser)
    bash = mod.parse_bin_sub_verbs(alias_map=amap)
    bash.setdefault("phase", set()).add("frobnicate")
    missing = set()
    for noun in set(py) & set(bash):
        for sub in bash[noun] - py[noun]:
            missing.add(f"{noun} {sub}")
    missing -= mod.ALLOW_SUBVERB_MISSING_FROM_PYTHON
    assert "phase frobnicate" in missing


def test_stale_sales_and_org_top_level_allowlist_removed():
    mod = _load_checker()
    assert "sales" not in mod.ALLOW_BASH_ONLY_DISPATCH
    assert "org" not in mod.ALLOW_BASH_ONLY_DISPATCH


def test_overall_checker_stays_green_strict():
    mod = _load_checker()
    report = mod.collect_drift()
    assert report["ok"], report
