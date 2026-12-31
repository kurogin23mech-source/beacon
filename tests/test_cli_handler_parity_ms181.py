import json
import os
import shutil
import subprocess
import sys
import tempfile

import pytest

REPO = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
CHECKER = os.path.join("scripts", "check-cli-handler-parity.py")

PROBE_VERB = "recap targets"

MUTATION = ('_run_commands_py(root, "recap_targets", env)',
            '_run_commands_py(root, "recap_projects", env)')


@pytest.fixture(scope="module")
def tree():
    tmp = tempfile.mkdtemp(prefix="handler-parity-test-")
    try:
        for sub in ("lib", "scripts", "bin", "beacon_cli"):
            shutil.copytree(os.path.join(REPO, sub), os.path.join(tmp, sub),
                            ignore=shutil.ignore_patterns("__pycache__", "*.pyc"))
        yield tmp
    finally:
        shutil.rmtree(tmp, ignore_errors=True)


def _run(tree, *extra):
    proc = subprocess.run(
        [sys.executable, "-B", CHECKER, "--json", "--verb", PROBE_VERB, *extra],
        cwd=tree, capture_output=True, text=True, timeout=300,
        env={**os.environ, "PYTHONDONTWRITEBYTECODE": "1",
             "PYTHONPYCACHEPREFIX": tempfile.mkdtemp(prefix="hp-pyc-")})
    payload = None
    for line in proc.stdout.splitlines():
        if line.startswith("{"):
            payload = json.loads(line)
    return proc.returncode, payload, proc.stdout + proc.stderr


def test_the_guard_is_green_on_an_unmutated_tree(tree):
    rc, payload, out = _run(tree)
    assert rc == 0, out
    assert payload["ok"] is True, payload
    assert payload["compared"] == [PROBE_VERB], payload
    assert payload["mismatches"] == []


def test_the_guard_goes_red_when_a_front_calls_the_wrong_handler(tree):
    path = os.path.join(tree, "beacon_cli", "dispatch.py")
    with open(path, encoding="utf-8") as f:
        original = f.read()
    assert original.count(MUTATION[0]) == 1, (
        "the anchor moved — update MUTATION rather than deleting this test, "
        "or the guard stops being measured")

    try:
        with open(path, "w", encoding="utf-8") as f:
            f.write(original.replace(MUTATION[0], MUTATION[1], 1))
        rc, payload, out = _run(tree)
        assert rc == 1, f"the guard did NOT fire on a mis-wired front:\n{out}"
        assert len(payload["mismatches"]) == 1, payload
        row = payload["mismatches"][0]
        assert row["verb"] == PROBE_VERB
        assert row["bash"] == ["recap_targets"]
        assert row["python"] == ["recap_projects"], (
            "the guard fired but reported the wrong handlers — it must name "
            "what each front actually passed, or the message cannot be acted on")
    finally:
        with open(path, "w", encoding="utf-8") as f:
            f.write(original)

    rc, payload, out = _run(tree)
    assert rc == 0, f"the tree did not come back green after restore:\n{out}"


def test_the_probe_observes_the_python_front_not_bash_twice(tree):
    with open(os.path.join(tree, CHECKER), encoding="utf-8") as f:
        src = f.read()
    start = src.index("def python_handlers_for_path(")
    end = src.index("def collect(")
    assert '"BEACON_NO_BASH": "1"' in src[start:end], (
        "the Python probe must set BEACON_NO_BASH=1, else it re-measures bash")


def test_the_checker_refuses_a_verb_the_registry_does_not_declare(tree):
    rc, _payload, out = _run(tree, "--verb", "recap nonexistent-subverb")
    assert rc != 0, out
    assert "does not declare" in out, out
