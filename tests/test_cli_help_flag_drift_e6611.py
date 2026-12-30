from __future__ import annotations

import importlib.util
import subprocess
import sys
from pathlib import Path

ROOT = Path(__file__).resolve().parent.parent
CHECKER = ROOT / "scripts" / "check-cli-help-drift.py"


def _load_checker():
    spec = importlib.util.spec_from_file_location(
        "_cli_help_flag_drift_e6611", CHECKER
    )
    mod = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(mod)
    return mod


def _strict_exit(cwd: Path = ROOT) -> int:
    return subprocess.run(
        [sys.executable, str(CHECKER), "--strict"],
        cwd=str(cwd), capture_output=True, text=True,
    ).returncode


def _with_registry(mod, mutate):
    rows = [dict(e) for e in mod._registry_entries()]
    injected = mutate(rows)
    original = mod._registry_entries
    mod._registry_entries = lambda *a, **k: injected
    try:
        return mod.collect_help_flag_drift()
    finally:
        mod._registry_entries = original


def test_no_registry_flag_is_unaccepted_by_every_front():
    mod = _load_checker()
    report = mod.collect_help_flag_drift()
    assert report["ghost_flags"] == [], (
        "help advertises flags no front accepts: " + ", ".join(report["ghost_flags"])
    )


def test_allowlist_has_no_stale_entries():
    mod = _load_checker()
    assert _load_checker().collect_help_flag_drift()["stale_allowlist"] == []
    for key, flags in mod.ALLOW_ADVERTISED_FLAG.items():
        assert isinstance(key, tuple) and key and all(isinstance(k, str) for k in key), key
        assert not key[0].startswith("beacon"), (
            f"{key!r} looks like a display string; key by verb path, e.g. ('doc', 'add')"
        )
        assert flags and all(f.startswith("--") for f in flags), (key, flags)


def test_every_registry_command_path_resolves_to_some_front():
    mod = _load_checker()
    assert mod.collect_help_flag_drift()["unresolved"] == []


def test_short_alias_first_case_label_is_read():
    mod = _load_checker()
    flags = mod.bash_flags_for_path(["milestone", "wait"])
    assert flags is not None and "--reason" in flags


def test_inline_single_line_case_is_read():
    mod = _load_checker()
    flags = mod.bash_flags_for_path(["sales", "target", "list"])
    assert flags is not None and "--json" in flags


def test_exec_delegation_is_followed():
    mod = _load_checker()
    flags = mod.bash_flags_for_path(["dm", "send"])
    assert flags is not None
    assert {"--to-user", "--recipient-confirmed"} <= flags


def test_flag_read_by_a_test_compare_is_read():
    mod = _load_checker()
    flags = mod.bash_flags_for_path(["help"])
    assert flags is not None and "--json" in flags


def test_assignment_is_not_mistaken_for_a_parsed_flag():
    mod = _load_checker()
    assert mod._test_compare_flags('default="--not-a-flag"\n') == set()
    assert mod._test_compare_flags('if [[ "$1" == "--real" ]]; then\n') == {"--real"}


def test_sibling_arm_flags_do_not_leak_into_a_path():
    mod = _load_checker()
    add = mod.bash_flags_for_path(["doc", "add"])
    update = mod.bash_flags_for_path(["doc", "update"])
    assert add is not None and update is not None
    assert "--title" in update
    assert "--title" not in add


def test_main_dispatch_switch_is_the_last_column0_case():
    mod = _load_checker()
    for noun in ("claim", "stop", "resume"):
        flags = mod.bash_flags_for_path([noun])
        assert flags is not None, f"inline noun {noun!r} did not resolve in bash"


def test_comment_text_is_not_read_as_a_flag():
    mod = _load_checker()
    assert mod._case_flags("# usage note: pass values in --notaflag) form\n") == set()


def test_echo_string_is_not_read_as_a_flag():
    mod = _load_checker()
    assert mod._case_flags('echo "  ;; --anotherfake) was removed"\n') == set()
    assert mod._case_flags('echo "see: case $1 in --ghostflag) ..."\n') == set()


def test_real_label_survives_a_trailing_comment():
    mod = _load_checker()
    flags = mod._case_flags("    --real) x=1; shift ;;  # or in --fake) form\n")
    assert flags == {"--real"}


def test_prose_blanking_preserves_offsets():
    mod = _load_checker()
    src = 'a="xx"  # comment in --f)\n  --real) y=1 ;;\n'
    for keep in (False, True):
        out = mod._strip_comments_and_strings(src, keep_strings=keep)
        assert len(out) == len(src)
        assert out.count("\n") == src.count("\n")


def test_tree_is_green_through_the_real_ci_path():
    assert _strict_exit() == 0


def test_ghost_flag_injection_is_detected():
    mod = _load_checker()

    def mutate(rows):
        for row in rows:
            if row.get("command") == "beacon doc list":
                row["flags"] = list(row.get("flags", [])) + ["--sort-by <field>"]
        return rows

    report = _with_registry(mod, mutate)
    assert "beacon doc list --sort-by" in report["ghost_flags"]
    assert report["ok"] is False


def test_resurrecting_a_fixed_drift_is_detected():
    mod = _load_checker()

    def mutate(rows):
        for row in rows:
            if row.get("command", "").startswith("beacon stop scoped"):
                row["flags"] = ["--kind ms|task|session", "--reason <text>", "--json"]
        return rows

    report = _with_registry(mod, mutate)
    assert "beacon stop scoped --kind" in report["ghost_flags"]
    assert report["ok"] is False


def test_stale_allowlist_row_is_detected():
    mod = _load_checker()
    original = dict(mod.ALLOW_ADVERTISED_FLAG)
    try:
        mod.ALLOW_ADVERTISED_FLAG[("pr", "add")] = {"--author"}
        report = mod.collect_help_flag_drift()
        assert "beacon pr add --author" in report["stale_allowlist"]
        assert report["ok"] is False
    finally:
        mod.ALLOW_ADVERTISED_FLAG.clear()
        mod.ALLOW_ADVERTISED_FLAG.update(original)


def test_not_ok_report_makes_strict_exit_nonzero():
    mod = _load_checker()
    original = mod.collect_drift
    mod.collect_drift = lambda *a, **k: {
        "ok": False, "missing_from_bin_help": [], "missing_from_help_json": [],
        "missing_from_readme": [], "ghost_flags": ["beacon x y --z"],
        "stale_advertised_flag_allowlist": [],
    }
    try:
        assert mod.main(["--strict"]) == 1
        assert mod.main([]) == 0, "without --strict the checker stays advisory"
    finally:
        mod.collect_drift = original


def test_allowlist_key_survives_a_display_rename():
    mod = _load_checker()

    def mutate(rows):
        for row in rows:
            if row.get("command") == "beacon doc add":
                row["command"] = "beacon doc add <title>"
        return rows

    report = _with_registry(mod, mutate)
    assert report["ghost_flags"] == []
    assert report["stale_allowlist"] == []


def test_tree_still_green_after_injections():
    assert _strict_exit() == 0
    assert _load_checker().collect_help_flag_drift()["ok"] is True
