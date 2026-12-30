from __future__ import annotations

import importlib.util
from pathlib import Path

ROOT = Path(__file__).resolve().parent.parent


def _load_checker():
    spec = importlib.util.spec_from_file_location(
        "_cli_help_drift_e4867", ROOT / "scripts" / "check-cli-help-drift.py"
    )
    mod = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(mod)
    return mod


def test_real_family_files_declarations_are_satisfied():
    mod = _load_checker()
    r = mod.collect_requires_drift()
    assert r["ok"], (
        f"unsatisfied requires seam: fn={r['missing_requires_fn']} "
        f"var={r['missing_requires_var']}"
    )


def test_broken_requires_fn_is_caught(tmp_path):
    mod = _load_checker()
    bin_dir = tmp_path / "bin"
    (bin_dir / "lib").mkdir(parents=True)
    (bin_dir / "beacon").write_text(
        "#!/usr/bin/env bash\n"
        "COMMANDS_PY=x\n"
        "ensure_project() { :; }\n",
        encoding="utf-8",
    )
    (bin_dir / "lib" / "cmd_fake.sh").write_text(
        "# requires-fn: ensure_project no_such_helper\n"
        "# requires-var: COMMANDS_PY MISSING_VAR\n"
        "cmd_fake() { ensure_project; }\n",
        encoding="utf-8",
    )
    r = mod.collect_requires_drift(bin_dir / "beacon")
    assert not r["ok"]
    assert "cmd_fake.sh: no_such_helper" in r["missing_requires_fn"]
    assert "cmd_fake.sh: MISSING_VAR" in r["missing_requires_var"]


def test_empty_requires_fn_does_not_bleed_into_next_line(tmp_path):
    mod = _load_checker()
    bin_dir = tmp_path / "bin"
    (bin_dir / "lib").mkdir(parents=True)
    (bin_dir / "beacon").write_text(
        "#!/usr/bin/env bash\nCOMMANDS_PY=x\n", encoding="utf-8"
    )
    (bin_dir / "lib" / "cmd_init.sh").write_text(
        "# requires-fn:\n"
        "# requires-var: COMMANDS_PY\n"
        "#   explanatory line\n"
        "cmd_init() { echo hi; }\n",
        encoding="utf-8",
    )
    r = mod.collect_requires_drift(bin_dir / "beacon")
    assert r["ok"], r
    assert r["missing_requires_fn"] == []


def test_undeclared_cross_lib_cmd_call_is_caught(tmp_path):
    mod = _load_checker()
    bin_dir = tmp_path / "bin"
    (bin_dir / "lib").mkdir(parents=True)
    (bin_dir / "beacon").write_text("#!/usr/bin/env bash\n", encoding="utf-8")
    (bin_dir / "lib" / "cmd_status.sh").write_text(
        "# requires-fn:\ncmd_status() {\n    echo s\n}\n", encoding="utf-8"
    )
    (bin_dir / "lib" / "cmd_launch.sh").write_text(
        "# requires-fn:\ncmd_launch() {\n    cmd_status\n}\n", encoding="utf-8"
    )
    r = mod.collect_requires_drift(bin_dir / "beacon")
    assert not r["ok"]
    assert any("cmd_launch.sh: cmd_status" in x for x in r["undeclared_cross_lib_cmd"])
    (bin_dir / "lib" / "cmd_launch.sh").write_text(
        "# requires-fn:\n# requires-cmd: cmd_status\ncmd_launch() {\n    cmd_status\n}\n",
        encoding="utf-8",
    )
    r2 = mod.collect_requires_drift(bin_dir / "beacon")
    assert r2["ok"], r2


def test_bogus_requires_cmd_is_caught(tmp_path):
    mod = _load_checker()
    bin_dir = tmp_path / "bin"
    (bin_dir / "lib").mkdir(parents=True)
    (bin_dir / "beacon").write_text("#!/usr/bin/env bash\n", encoding="utf-8")
    (bin_dir / "lib" / "cmd_x.sh").write_text(
        "# requires-fn:\n# requires-cmd: cmd_nonexistent\ncmd_x() { echo x; }\n",
        encoding="utf-8",
    )
    r = mod.collect_requires_drift(bin_dir / "beacon")
    assert not r["ok"]
    assert any("cmd_nonexistent" in x for x in r["missing_requires_cmd"])


def test_satisfied_requires_passes_on_fixture(tmp_path):
    mod = _load_checker()
    bin_dir = tmp_path / "bin"
    (bin_dir / "lib").mkdir(parents=True)
    (bin_dir / "beacon").write_text(
        "#!/usr/bin/env bash\n"
        "export BEACON_INVOCATION_CWD=y\n"
        "COMMANDS_PY=x\n"
        "ensure_project() { :; }\n"
        "_guard_flag() { :; }\n",
        encoding="utf-8",
    )
    (bin_dir / "lib" / "cmd_ok.sh").write_text(
        "# requires-fn: ensure_project _guard_flag\n"
        "# requires-var: COMMANDS_PY BEACON_INVOCATION_CWD\n"
        "cmd_ok() { ensure_project; }\n",
        encoding="utf-8",
    )
    r = mod.collect_requires_drift(bin_dir / "beacon")
    assert r["ok"], r
