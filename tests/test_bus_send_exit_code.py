from __future__ import annotations

import os
import subprocess
import sys
from pathlib import Path

import pytest


REPO_ROOT = Path(__file__).resolve().parent.parent
BEACON_BIN = REPO_ROOT / "bin" / "beacon"


def _run_bash_snippet(snippet: str) -> int:
    proc = subprocess.run(
        ["bash", "-c", "set -euo pipefail\n" + snippet],
        capture_output=True,
        text=True,
    )
    return proc.returncode


def test_legacy_broken_idiom_returns_1_on_success_path():
    rc = _run_bash_snippet(
        "case outer in\n"
        "  outer)\n"
        "    case send in\n"
        "      send)\n"
        "        _rc=0\n"
        "        [[ \"$_rc\" -ne 0 ]] && exit \"$_rc\"\n"
        "        ;;\n"
        "    esac\n"
        "    ;;\n"
        "esac\n"
    )
    assert rc == 1, (
        "The legacy idiom should fail this regression demo. "
        "If it stops failing, bash semantics changed and this whole "
        "test file's premise needs revisiting."
    )


def test_fixed_idiom_returns_0_on_success_path():
    rc = _run_bash_snippet(
        "case outer in\n"
        "  outer)\n"
        "    case send in\n"
        "      send)\n"
        "        _rc=0\n"
        "        exit \"$_rc\"\n"
        "        ;;\n"
        "    esac\n"
        "    ;;\n"
        "esac\n"
    )
    assert rc == 0


def test_fixed_idiom_preserves_failure_exit_code():
    rc = _run_bash_snippet(
        "case outer in\n"
        "  outer)\n"
        "    case send in\n"
        "      send)\n"
        "        _rc=2\n"
        "        exit \"$_rc\"\n"
        "        ;;\n"
        "    esac\n"
        "    ;;\n"
        "esac\n"
    )
    assert rc == 2


def test_bin_beacon_bus_send_uses_explicit_exit_rc():
    src = BEACON_BIN.read_text(encoding="utf-8")
    marker = 'done <<< "$_bus_to_list"'
    assert marker in src, (
        f"Could not find the fan-out marker `{marker}` in bin/beacon — "
        "the file layout changed; update this test."
    )
    after = src.split(marker, 1)[1]
    head = "\n".join(after.splitlines()[:20])
    assert '[[ "$_rc" -ne 0 ]] && exit "$_rc"' not in head, (
        "Regression: the broken `[[ -ne 0 ]] && exit` idiom is back on the "
        "bus send fan-out line. Use `exit \"$_rc\"` unconditionally "
        "(see ms-93 / e-2274)."
    )
    assert 'exit "$_rc"' in head, (
        "The fan-out path must exit with `$_rc` explicitly so success path "
        "= 0 / failure path = the failing recipient's status."
    )


def test_beacon_bus_send_missing_channel_exits_nonzero():
    env = os.environ.copy()
    env["BEACON_BUS_SKIP_TO_CHECK"] = "1"
    env["BEACON_BUS_NO_LIVE_CHECK"] = "1"
    proc = subprocess.run(
        [str(BEACON_BIN), "bus", "send"],
        cwd=str(REPO_ROOT),
        env=env,
        capture_output=True,
        text=True,
    )
    assert proc.returncode != 0, (
        f"Expected non-zero exit on missing --channel, got 0.\n"
        f"stdout: {proc.stdout!r}\nstderr: {proc.stderr!r}"
    )


@pytest.fixture
def bus_project(tmp_path):
    (tmp_path / ".beacon").mkdir()
    (tmp_path / ".beacon" / "project.json").write_text(
        '{"name": "test", "milestones": []}', encoding="utf-8"
    )
    return tmp_path


def _run_bus(cwd, *args: str) -> subprocess.CompletedProcess:
    env = os.environ.copy()
    env["BEACON_BUS_SKIP_TO_CHECK"] = "1"
    env["BEACON_BUS_NO_LIVE_CHECK"] = "1"
    return subprocess.run(
        [str(BEACON_BIN), "bus", *args],
        cwd=str(cwd),
        env=env,
        capture_output=True,
        text=True,
    )


def test_bus_send_unknown_flag_errors_not_silently_dropped(bus_project):
    proc = _run_bus(bus_project, "send", "--channel", "dm", "--to", "sv-fake",
                    "--body", "hello")
    assert proc.returncode == 2, (
        f"Unknown flag must exit 2, got {proc.returncode}.\n"
        f"stdout: {proc.stdout!r}\nstderr: {proc.stderr!r}"
    )
    assert "--body" in proc.stderr and "unknown flag" in proc.stderr.lower(), (
        f"Error must name the offending flag. stderr: {proc.stderr!r}"
    )
    assert "event" not in proc.stdout.lower()


def test_bus_send_arbitrary_typo_flag_rejected(bus_project):
    proc = _run_bus(bus_project, "send", "--channel", "dm", "--txt", "hi")
    assert proc.returncode == 2
    assert "--txt" in proc.stderr


def test_bus_send_stray_positional_rejected(bus_project):
    proc = _run_bus(bus_project, "send", "--channel", "dm", "bare-positional")
    assert proc.returncode == 2
    assert "bare-positional" in proc.stderr


def test_bus_help_still_exits_zero(bus_project):
    proc = _run_bus(bus_project, "--help")
    assert proc.returncode == 0, (
        f"help must exit 0, got {proc.returncode}. stderr: {proc.stderr!r}"
    )
    assert "Usage: beacon bus send" in proc.stdout


def test_bus_known_flags_not_rejected_by_loop(bus_project):
    proc = _run_bus(bus_project, "budget", "show")
    assert "unknown flag" not in proc.stderr.lower()
    assert "unexpected argument" not in proc.stderr.lower()


def test_bin_beacon_bus_loop_rejects_unknown_flags():
    src = BEACON_BIN.read_text(encoding="utf-8")
    marker = "--no-envelope)    _bus_no_envelope="
    assert marker in src, (
        f"Could not find the bus flag loop marker `{marker}` in bin/beacon — "
        "the file layout changed; update this test."
    )
    after = src.split(marker, 1)[1]
    head = "\n".join(after.splitlines()[:30])
    assert "unknown flag" in head, (
        "Regression: the bus flag loop no longer rejects unknown flags. "
        "Restore the `-*)` arm that errors on typos (see ms-89 / e-3163)."
    )
    assert "*)                shift ;;" not in head, (
        "Regression: the silent `*) shift ;;` catch-all is back on the bus "
        "flag loop — unknown flags will be dropped again."
    )


if __name__ == "__main__":
    sys.exit(pytest.main([__file__, "-v"]))
