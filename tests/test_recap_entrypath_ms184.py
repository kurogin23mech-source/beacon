from __future__ import annotations

import os
import re

import pytest

ROOT = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))

SKILL_COPIES = (
    "shared/skills/beacon-recap/SKILL.md",
    "skills/beacon-recap.md",
    "plugins/beacon/skills/beacon-recap/SKILL.md",
)

_INVOCATION = re.compile(r"beacon recap (projects|targets)([^\n`]*)")
_FLAG = re.compile(r"(--[a-z][a-z0-9-]*)")

EXPECTED_SUBVERBS = {"projects", "targets"}


def _read(rel: str) -> str:
    path = os.path.join(ROOT, rel)
    assert os.path.isfile(path), f"missing Skill copy: {rel}"
    return open(path, encoding="utf-8").read()


def _invocations(text: str):
    for sub, rest in _INVOCATION.findall(text):
        yield sub, sorted(set(_FLAG.findall(rest)))


def test_every_skill_copy_exists_and_mentions_both_verbs():
    for rel in SKILL_COPIES:
        text = _read(rel)
        subs = {sub for sub, _ in _invocations(text)}
        assert subs == EXPECTED_SUBVERBS, \
            f"{rel} invokes {subs or 'nothing'}; expected {EXPECTED_SUBVERBS}"


def _bash_flags(subverb: str) -> set:
    src = _read("bin/beacon")
    start = src.index("\n    recap)\n")
    end = src.index("\n    doctor)\n", start)
    return set(_FLAG.findall(src[start:end]))


def _python_flags(subverb: str) -> set:
    src = _read("beacon_cli/dispatch.py")
    var = f"p_recap_{subverb}"
    assert f'{var} = recap_sub.add_parser("{subverb}"' in src, \
        f"no Python subparser for `recap {subverb}`"
    lines = [ln for ln in src.splitlines()
             if ln.strip().startswith(f"{var}.add_argument(")]
    assert lines, f"`recap {subverb}` subparser declares no arguments"
    return set(_FLAG.findall("\n".join(lines)))


@pytest.mark.parametrize("subverb", sorted(EXPECTED_SUBVERBS))
def test_skill_flags_exist_on_both_frontends(subverb):
    used = set()
    for rel in SKILL_COPIES:
        for sub, flags in _invocations(_read(rel)):
            if sub == subverb:
                used.update(flags)
    assert used, f"the Skill passes no flags to `recap {subverb}`"

    bash = _bash_flags(subverb)
    python = _python_flags(subverb)
    missing_bash = sorted(used - bash)
    missing_python = sorted(used - python)
    assert not missing_bash, (
        f"Skill uses `beacon recap {subverb} {missing_bash}` but bin/beacon "
        "does not accept it")
    assert not missing_python, (
        f"Skill uses `beacon recap {subverb} {missing_python}` but "
        "beacon_cli/dispatch.py does not accept it (= Windows / pipx users "
        "would hit 'unrecognized arguments')")


def _recap_arm_code() -> str:
    src = _read("bin/beacon")
    start = src.index("\n    recap)\n")
    arm = src[start:src.index("\n    doctor)\n", start)]
    return "\n".join(ln for ln in arm.splitlines()
                      if not ln.strip().startswith("#"))


def test_both_frontends_refuse_the_misplaced_project_flag(subverb="projects"):
    bash = _read("bin/beacon")
    start = bash.index("\n    recap)\n")
    arm = bash[start:bash.index("\n    doctor)\n", start)]
    assert "recap projects: --project is not accepted" in arm, \
        "bash must refuse a --project passed to `recap projects`, not ignore it"

    dispatch = _read("beacon_cli/dispatch.py")
    assert "--project" in _python_flags("projects"), (
        "the Python parser must DECLARE --project on `projects` so the handler "
        "can refuse it with an explanation; omitting it yields a generic "
        "argparse error with no redirect")
    assert "recap projects: --project is not accepted" in dispatch, \
        "the Python front must refuse it with the same message bash gives"


def test_both_frontends_agree_on_the_no_project_help_path():
    arm = _recap_arm_code()
    usage_at = arm.index('echo "usage:"')
    ensure_at = arm.index("ensure_project")
    assert ensure_at > usage_at, (
        "bin/beacon runs ensure_project before handling help for `recap`, so "
        "`beacon recap` outside a project errors on bash while the Python "
        "front prints usage")
    assert "targets|projects) ensure_project" in arm, \
        "the real verbs must still require a project"


def test_recap_projects_refuses_the_flag_that_belongs_to_targets():
    src = _read("bin/beacon")
    start = src.index("\n    recap)\n")
    end = src.index("\n    doctor)\n", start)
    arm = src[start:end]
    assert "recap projects: --project is not accepted" in arm, \
        "a --project passed to `recap projects` must be refused, not ignored"


def test_skill_does_not_tell_the_ai_to_compute_dates():
    text = _read("shared/skills/beacon-recap/SKILL.md")
    assert "日付を自分で計算してはならない" in text
    import date_window as dw

    for spelling in ("yesterday", "today", "this-week", "last-week",
                     "this-month"):
        assert spelling in text, \
            f"the Skill's period table omits `{spelling}`, which the parser accepts"
        dw.parse_since(spelling)


def _caveat_keys() -> list:
    import progress_window as pw

    probe = {"project_id": "p", "name": "P", "milestones": []}
    one = pw.derive(probe, from_date="2026-10-14", to_date="2026-10-14")
    folded = pw.aggregate([{"project_id": "p", "name": "P", "result": one}])

    keys = []
    for result in (one, folded):
        for key, value in result.items():
            if key == "sources_unavailable" or (
                    isinstance(value, dict) and "count" in value):
                if key not in keys:
                    keys.append(key)
    if "unavailable" in folded and "unavailable" not in keys:
        keys.append("unavailable")
    assert keys, "could not derive the caveat key set from the derivation"
    return keys


def test_skill_mentions_every_caveat_the_derivation_returns():
    text = _read("shared/skills/beacon-recap/SKILL.md")
    for key in _caveat_keys():
        assert key in text, (
            f"the Skill never mentions `{key}` — a caveat the derivation "
            "returns but the手順書 does not oblige the AI to report. The "
            "distinction between 'nothing happened' and 'could not tell' dies "
            "at the last step, which is the only step the user sees.")
    assert "読めなかった分を 0 件側に混ぜない" in text
    assert "横断したふりをしない" in text


def test_project_flag_matches_the_write_sides_spelling():
    dispatch = _read("beacon_cli/dispatch.py")
    assert 'p_recap_targets.add_argument("--project", dest="recap_project"' in dispatch
    assert "--as-project" not in _python_flags("targets"), \
        "--as-project means a disclosure view, not 'read that project'"

    assert '.add_argument("--project", dest="dm_project_id"' in dispatch, \
        ("the write side's --project spelling moved; re-check that the read "
         "side still matches it rather than silently diverging")


def test_the_derivation_lives_in_exactly_one_module():
    import ast

    recap = _read("lib/cmd_recap.py")
    tree = ast.parse(recap)
    called = {
        node.func.attr
        for node in ast.walk(tree)
        if isinstance(node, ast.Call) and isinstance(node.func, ast.Attribute)
    }
    assert "derive" in called, "cmd_recap does not call progress_window.derive"
    assert "aggregate" in called, "cmd_recap does not call progress_window.aggregate"

    for module in ("lib/cmd_recap.py", "server/routers_me.py"):
        src = _read(module)
        for banned in ("created_at <", "created_at >", "< from_date", "> to_date"):
            assert banned not in src, (
                f"{module} compares timestamps itself ({banned!r}) — the period "
                "rule belongs to lib/date_window.py alone")


def test_server_and_cli_share_the_same_derivation_import():
    assert "import progress_window" in _read("server/routers_me.py")
    assert "import progress_window" in _read("lib/cmd_recap.py")
