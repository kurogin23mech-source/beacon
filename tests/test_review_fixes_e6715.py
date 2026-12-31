from __future__ import annotations

import importlib.util
import json
import os
import pathlib
import subprocess
import sys
import tempfile

import pytest

ROOT = pathlib.Path(__file__).resolve().parent.parent
sys.path.insert(0, str(ROOT))
sys.path.insert(0, str(ROOT / "lib"))

import readonly_gate

SENTINEL_NOTE = json.dumps({"ts": "2026-10-01T10:00:00+0900",
                            "text": "__ax_surface_probe__"}) + "\n"
REAL_NOTE = json.dumps({"ts": "2026-10-01T10:01:00+0900", "text": "real"}) + "\n"


def _drift_module():
    spec = importlib.util.spec_from_file_location(
        "drift_check", ROOT / "scripts" / "check-cli-help-drift.py")
    mod = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(mod)
    return mod


@pytest.fixture
def project(tmp_path, monkeypatch):
    beacon = tmp_path / ".beacon"
    beacon.mkdir()
    (beacon / "project.json").write_text('{"name":"t","milestones":[]}', encoding="utf-8")
    notes = beacon / "session_notes.jsonl"
    notes.write_text(SENTINEL_NOTE + REAL_NOTE, encoding="utf-8")
    monkeypatch.chdir(tmp_path)
    return tmp_path, notes


def test_python_frontend_runs_purge_probes_instead_of_saving_a_note(project):
    cwd, notes = project
    from beacon_cli import dispatch
    rc = dispatch.dispatch(ROOT, ["note", "purge-probes", "--confirm"])
    assert rc == 0
    texts = [json.loads(l)["text"]
             for l in notes.read_text(encoding="utf-8").splitlines() if l.strip()]
    assert "purge-probes" not in texts, (
        "the sub-verb was saved as a note instead of being executed: " + repr(texts))
    assert texts == ["real"], texts


def test_python_frontend_purge_probes_is_dry_run_without_confirm(project):
    cwd, notes = project
    before = notes.read_text(encoding="utf-8")
    from beacon_cli import dispatch
    assert dispatch.dispatch(ROOT, ["note", "purge-probes"]) == 0
    assert notes.read_text(encoding="utf-8") == before


def test_hand_dispatch_parity_is_clean_today():
    report = _drift_module().collect_hand_dispatch_subverb_drift()
    assert report["ok"], report["missing_from_python_hand_dispatch"]


def test_hand_dispatch_guard_goes_red_when_a_branch_is_removed(tmp_path):
    mod = _drift_module()
    src = mod.PYTHON_DISPATCH.read_text(encoding="utf-8")
    broken = src.replace('    if sub == "purge-probes":', '    if sub == "__never__":', 1)
    assert broken != src, "the branch this test breaks has been renamed"
    copy = tmp_path / "dispatch.py"
    copy.write_text(broken, encoding="utf-8")
    seen = mod.python_hand_dispatched_sub_verbs(copy, nouns={"note"})["note"]
    assert "purge-probes" not in seen
    intact = mod.python_hand_dispatched_sub_verbs(mod.PYTHON_DISPATCH, nouns={"note"})["note"]
    assert "purge-probes" in intact


def test_hand_dispatch_scan_is_structural_not_substring(tmp_path):
    mod = _drift_module()
    fake = tmp_path / "dispatch.py"
    fake.write_text(
        'def _handle_note(root, args):\n'
        '    """Usage: beacon note ghostverb — documented but not routed."""\n'
        '    print("try: beacon note ghostverb")\n'
        '    if sub == "real":\n'
        '        return 0\n',
        encoding="utf-8")
    seen = mod.python_hand_dispatched_sub_verbs(fake, nouns={"note"})["note"]
    assert seen == {"real"}, seen


def _bash_purge_aliases() -> set:
    text = (ROOT / "bin" / "beacon").read_text(encoding="utf-8")
    line = next(l for l in text.splitlines()
                if 'note_purge_confirm="1"' in l and ")" in l)
    label = line.strip().split(")")[0]
    return {t.strip() for t in label.split("|")}


def test_help_registry_names_every_accepted_confirm_alias():
    sys.path.insert(0, str(ROOT / "lib"))
    import commands
    entry = next(e for e in commands._help_registry()
                 if e["command"] == "beacon note purge-probes")
    advertised = set(entry["flags"])
    accepted = _bash_purge_aliases()
    assert accepted <= advertised, (
        "bin/beacon accepts confirmation aliases the help registry hides: "
        + repr(sorted(accepted - advertised)))


def test_python_frontend_accepts_the_same_confirm_aliases(project):
    cwd, notes = project
    from beacon_cli import dispatch
    for alias in sorted(_bash_purge_aliases() - {"--confirm"}):
        notes.write_text(SENTINEL_NOTE + REAL_NOTE, encoding="utf-8")
        assert dispatch.dispatch(ROOT, ["note", "purge-probes", alias]) == 0
        texts = [json.loads(l)["text"]
                 for l in notes.read_text(encoding="utf-8").splitlines() if l.strip()]
        assert texts == ["real"], (alias, texts)


def test_probe_is_not_misreported_when_help_only_is_ambient(project, monkeypatch):
    cwd, notes = project
    monkeypatch.setenv("BEACON_HELP_ONLY", "1")
    import commands
    probe = commands._collect_surface_snapshot(commands_list=["note"])[0]
    assert probe["blocked_by_readonly_gate"] is True, probe
    assert probe["silent_no_op"] is False, probe
    assert probe["exit_code"] == readonly_gate.PROBE_REFUSAL_EXIT, probe
    texts = [json.loads(l)["text"]
             for l in notes.read_text(encoding="utf-8").splitlines() if l.strip()]
    assert "__ax_surface_probe__" in texts and len(texts) == 2, texts


def test_all_reason_env_vars_is_derived_not_hand_listed():
    assert readonly_gate.ALL_REASON_ENV_VARS == frozenset(readonly_gate.REASON_ENV.values())
    assert len(readonly_gate.ALL_REASON_ENV_VARS) == len(readonly_gate.REASON_ENV)


def test_readonly_gate_holds_through_the_python_frontend_too(project):
    cwd, notes = project
    before = notes.read_text(encoding="utf-8")
    os.environ["BEACON_SURFACE_PROBE"] = "1"
    try:
        from beacon_cli import dispatch
        rc = dispatch.dispatch(ROOT, ["note", "__ax_surface_probe__"])
    finally:
        os.environ.pop("BEACON_SURFACE_PROBE", None)
    assert rc == readonly_gate.PROBE_REFUSAL_EXIT, rc
    assert notes.read_text(encoding="utf-8") == before, "the probe wrote via the python frontend"
