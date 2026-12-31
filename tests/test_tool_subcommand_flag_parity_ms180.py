from __future__ import annotations

import importlib.util
import re
import subprocess
import sys
from pathlib import Path

import pytest

REPO = Path(__file__).resolve().parents[1]
SCRIPT = REPO / "scripts" / "check-tool-subcommand-flag-parity.py"
BIN_BEACON = REPO / "bin" / "beacon"
DISPATCH = REPO / "beacon_cli" / "dispatch.py"


def _load():
    spec = importlib.util.spec_from_file_location("_tool_parity", SCRIPT)
    mod = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(mod)
    return mod


parity = _load()


def _run(*extra: str) -> int:
    return subprocess.run([sys.executable, str(SCRIPT), *extra],
                          capture_output=True, text=True, timeout=60).returncode


def _broken_pair(tmp_path, *, bin_text: str = "", dispatch_text: str = ""):
    bin_copy = tmp_path / "beacon"
    dispatch_copy = tmp_path / "dispatch.py"
    bin_copy.write_text(bin_text or BIN_BEACON.read_text(encoding="utf-8"),
                        encoding="utf-8")
    dispatch_copy.write_text(
        dispatch_text or DISPATCH.read_text(encoding="utf-8"), encoding="utf-8")
    argv = ("--bin", str(bin_copy), "--dispatch", str(dispatch_copy))
    return argv, bin_copy, dispatch_copy


def test_the_two_frontends_agree_today():
    assert _run() == 0


def test_the_guard_actually_parsed_subcommands_from_both_sides():
    result = parity.audit()
    assert len(result["bash"]) >= 7, result["bash"]
    assert set(result["bash"]) == set(result["python"])
    assert result["problems"] == []


def test_it_compares_every_subcommand_not_a_sample():
    result = parity.audit()
    for sub in ("add", "list", "show", "remove", "lookup", "used",
                "unregistered"):
        assert sub in result["bash"], sub
        assert sub in result["python"], sub


def test_universal_flags_are_excluded_from_both_sides():
    result = parity.audit()
    for flags in list(result["bash"].values()) + list(result["python"].values()):
        assert "--json" not in flags
        assert "--help" not in flags


def test_inversion_widening_only_the_python_side_goes_red(tmp_path):
    text = DISPATCH.read_text(encoding="utf-8")
    assert '    "show": set(),' in text, "anchor moved; this inversion is stale"
    argv, _bin_copy, dispatch_copy = _broken_pair(
        tmp_path,
        dispatch_text=text.replace('    "show": set(),',
                                   '    "show": {"target"},', 1))
    assert parity.python_tool_subcommand_flags(
        str(dispatch_copy))["show"] == {"--target"}, (
        "the mutation did not land, so this inversion proves nothing")
    assert _run(*argv) == 1


def test_inversion_widening_only_the_bash_side_goes_red(tmp_path):
    text = BIN_BEACON.read_text(encoding="utf-8")
    tm = re.search(r"^    tool\|tools\)\n", text, re.MULTILINE)
    assert tm, "the tool|tools) block moved; this inversion is stale"
    nxt = re.search(r"^    [a-z][a-z0-9|_\-]*\)\n", text[tm.end():],
                    re.MULTILINE)
    blk_start = tm.end()
    blk_end = tm.end() + nxt.start() if nxt else len(text)
    block = text[blk_start:blk_end]
    m = re.search(r"^            show\)\n", block, re.MULTILINE)
    assert m, "tool's own show) arm not found inside the tool block"
    end = block.find("                ;;", m.end())
    arm = block[m.end():end]
    needle = '--json) _tool_json="1"; shift ;;'
    assert needle in arm, arm
    arm2 = arm.replace(
        needle,
        '--target) _tool_target="${2:-}"; shift 2 ;;\n'
        '                        ' + needle, 1)
    argv, bin_copy, _dispatch_copy = _broken_pair(
        tmp_path,
        bin_text=(text[:blk_start] + block[:m.end()] + arm2 + block[end:]
                  + text[blk_end:]))

    drift = parity._load_drift_helpers()
    assert "--target" in parity.bash_tool_subcommand_flags(
        drift, str(bin_copy))["show"], (
        "the mutation did not land, so this inversion proves nothing")
    assert _run(*argv) == 1


def test_renaming_the_python_table_fails_loudly_instead_of_passing(tmp_path):
    text = DISPATCH.read_text(encoding="utf-8")
    argv, _bin_copy, dispatch_copy = _broken_pair(
        tmp_path,
        dispatch_text=text.replace("_TOOL_SUBCOMMAND_FLAGS = {",
                                   "_TOOL_SUBCOMMAND_FLAGS_RENAMED = {", 1))
    with pytest.raises(RuntimeError):
        parity.python_tool_subcommand_flags(str(dispatch_copy))
    assert _run(*argv) == 1


def test_a_missing_bash_block_fails_loudly(tmp_path):
    stub = tmp_path / "beacon"
    stub.write_text("#!/usr/bin/env bash\ncase \"$1\" in\n    other)\n        :\n        ;;\nesac\n",
                    encoding="utf-8")
    drift = parity._load_drift_helpers()
    with pytest.raises(RuntimeError):
        parity.bash_tool_subcommand_flags(drift, str(stub))


def test_the_guard_is_wired_into_the_strict_ci_gate():
    gate = (REPO / "scripts" / "ci-strict-drift-guards.sh").read_text(
        encoding="utf-8")
    assert "check-tool-subcommand-flag-parity.py" in gate


def test_the_guard_needs_no_pytest_to_run():
    source = SCRIPT.read_text(encoding="utf-8")
    assert "import pytest" not in source
    assert "pytest" not in source.replace("tests/test_tool_recorder", "")
