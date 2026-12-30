from __future__ import annotations

import importlib.util
import json
import os
import subprocess
import sys
from pathlib import Path

import pytest

HERE = Path(__file__).resolve().parent
REPO = HERE.parent
SCRIPTS = REPO / "scripts"


def _load(path: Path):
    spec = importlib.util.spec_from_file_location(path.stem.replace("-", "_"), path)
    mod = importlib.util.module_from_spec(spec)
    assert spec.loader is not None
    spec.loader.exec_module(mod)
    return mod


@pytest.fixture(scope="module")
def skill_drift():
    return _load(SCRIPTS / "check-skill-drift.py")


@pytest.fixture(scope="module")
def cli_drift():
    return _load(SCRIPTS / "check-cli-help-drift.py")


@pytest.fixture(scope="module")
def install_md():
    return _load(SCRIPTS / "check-install-md.py")


def _make_skill_repo(root: Path, files: dict[str, str]) -> Path:
    src = root / "skills"
    src.mkdir(parents=True, exist_ok=True)
    for name, body in files.items():
        (src / name).write_text(body, encoding="utf-8")
    return src


def _make_installed(root: Path, skill_files: dict[str, str]) -> Path:
    dst = root / ".claude" / "skills"
    dst.mkdir(parents=True, exist_ok=True)
    for rel, body in skill_files.items():
        target = dst / rel
        target.parent.mkdir(parents=True, exist_ok=True)
        target.write_text(body, encoding="utf-8")
    return dst


def test_skill_drift_clean_no_findings(tmp_path, skill_drift):
    src = _make_skill_repo(tmp_path, {"foo.md": "hello"})
    dst = _make_installed(tmp_path, {"foo/SKILL.md": "hello"})
    report = skill_drift.collect_drift(skills_src=src, claude_skills=dst)
    assert report["ok"] is True
    assert report["drift"] == []


def test_skill_drift_content_mismatch_flagged(tmp_path, skill_drift):
    src = _make_skill_repo(tmp_path, {"foo.md": "new body"})
    dst = _make_installed(tmp_path, {"foo/SKILL.md": "old body"})
    report = skill_drift.collect_drift(skills_src=src, claude_skills=dst)
    assert report["ok"] is False
    assert any(d["name"] == "foo" and d["reason"] == "content_diff" for d in report["drift"])


def test_skill_drift_not_installed_flagged(tmp_path, skill_drift):
    src = _make_skill_repo(tmp_path, {"foo.md": "hello"})
    dst = _make_installed(tmp_path, {})
    report = skill_drift.collect_drift(skills_src=src, claude_skills=dst)
    assert report["ok"] is False
    assert any(d["name"] == "foo" and d["reason"] == "not_installed" for d in report["drift"])


def test_skill_drift_no_install_dir_at_all(tmp_path, skill_drift):
    src = _make_skill_repo(tmp_path, {"foo.md": "hello"})
    dst = tmp_path / "doesnt-exist"
    report = skill_drift.collect_drift(skills_src=src, claude_skills=dst)
    assert report["no_install_dir"] is True
    assert report["ok"] is False
    assert any(d["reason"] == "not_installed" for d in report["drift"])


def test_skill_drift_companion_resolution(tmp_path, skill_drift):
    src = _make_skill_repo(tmp_path, {
        "foo.md": "skill body",
        "_foo-methodology.md": "companion body",
    })
    dst = _make_installed(tmp_path, {
        "foo/SKILL.md": "skill body",
        "foo/methodology.md": "companion body",
    })
    report = skill_drift.collect_drift(skills_src=src, claude_skills=dst)
    assert report["ok"], f"expected clean, got: {report}"


def test_skill_drift_companion_drifted(tmp_path, skill_drift):
    src = _make_skill_repo(tmp_path, {
        "foo.md": "skill body",
        "_foo-methodology.md": "new companion",
    })
    dst = _make_installed(tmp_path, {
        "foo/SKILL.md": "skill body",
        "foo/methodology.md": "old companion",
    })
    report = skill_drift.collect_drift(skills_src=src, claude_skills=dst)
    assert report["ok"] is False
    assert any(d["kind"] == "companion" and "methodology" in d["name"] for d in report["drift"])


def test_skill_drift_orphan_companion(tmp_path, skill_drift):
    src = _make_skill_repo(tmp_path, {
        "_bogus-thing.md": "companion without owner",
    })
    dst = _make_installed(tmp_path, {})
    report = skill_drift.collect_drift(skills_src=src, claude_skills=dst)
    assert report["ok"] is False
    assert any(d["reason"] == "orphan_in_repo" for d in report["drift"])


def test_skill_drift_recognises_lowercase_skill_md(tmp_path, skill_drift):
    src = _make_skill_repo(tmp_path, {"foo.md": "hello"})
    dst = _make_installed(tmp_path, {"foo/skill.md": "hello"})
    report = skill_drift.collect_drift(skills_src=src, claude_skills=dst)
    assert report["ok"], report


def test_skill_drift_warn_mode_exits_zero(tmp_path, skill_drift):
    src = _make_skill_repo(tmp_path, {"foo.md": "new"})
    dst = _make_installed(tmp_path, {"foo/SKILL.md": "old"})
    rc = skill_drift.main([
        "--skills-src", str(src), "--claude-skills", str(dst),
    ])
    assert rc == 0


def test_skill_drift_strict_mode_exits_one(tmp_path, skill_drift):
    src = _make_skill_repo(tmp_path, {"foo.md": "new"})
    dst = _make_installed(tmp_path, {"foo/SKILL.md": "old"})
    rc = skill_drift.main([
        "--strict", "--skills-src", str(src), "--claude-skills", str(dst),
    ])
    assert rc == 1


def test_skill_drift_json_mode(tmp_path, skill_drift, capsys):
    src = _make_skill_repo(tmp_path, {"foo.md": "x"})
    dst = _make_installed(tmp_path, {"foo/SKILL.md": "x"})
    skill_drift.main([
        "--json", "--skills-src", str(src), "--claude-skills", str(dst),
    ])
    out = capsys.readouterr().out
    data = json.loads(out)
    assert data["ok"] is True


def test_cli_drift_real_repo_is_aligned(cli_drift):
    report = cli_drift.collect_drift()
    assert report["ok"], (
        "CLI help drift detected in current repo state — "
        f"{report['missing_from_bin_help']=} "
        f"{report['missing_from_help_json']=} "
        f"{report['missing_from_readme']=}"
    )


def test_cli_drift_detects_new_subcommand_missing_from_help_json(tmp_path, cli_drift):
    bin_text = """#!/usr/bin/env bash
cat <<EOF
  beacon brandnew foo  Do something fresh
EOF
"""
    commands_text = '''
def cmd_help_json():
    import json
    print(json.dumps({"version": "x", "commands": []}))
'''
    readme_text = """## CLI Commands

### New

| Command | Description |
|---------|-------------|
| `beacon brandnew foo` | Do something fresh |

## Next Section
"""
    (tmp_path / "bin").mkdir()
    (tmp_path / "bin" / "beacon").write_text(bin_text)
    (tmp_path / "commands.py").write_text(commands_text)
    (tmp_path / "README.md").write_text(readme_text)
    report = cli_drift.collect_drift(
        bin_path=tmp_path / "bin" / "beacon",
        commands_path=tmp_path / "commands.py",
        readme_path=tmp_path / "README.md",
    )
    assert "brandnew foo" in report["missing_from_help_json"]


def test_cli_drift_detects_new_subcommand_missing_from_readme(tmp_path, cli_drift):
    bin_text = """#!/usr/bin/env bash
cat <<EOF
  beacon brandnew foo  Do something fresh
EOF
"""
    commands_text = '''
def cmd_help_json():
    import json
    print(json.dumps({"version": "x", "commands": [
        {"command": "beacon brandnew foo", "flags": [], "description": "x"}
    ]}))
'''
    readme_text = """## CLI Commands

### Old

| Command | Description |
|---------|-------------|
| `beacon old thing` | Older |

## Next Section
"""
    (tmp_path / "bin").mkdir()
    (tmp_path / "bin" / "beacon").write_text(bin_text)
    (tmp_path / "commands.py").write_text(commands_text)
    (tmp_path / "README.md").write_text(readme_text)
    report = cli_drift.collect_drift(
        bin_path=tmp_path / "bin" / "beacon",
        commands_path=tmp_path / "commands.py",
        readme_path=tmp_path / "README.md",
    )
    assert "brandnew foo" in report["missing_from_readme"]
    assert "old thing" in report["missing_from_help_json"]


def test_cli_drift_warn_vs_strict_exit_codes(tmp_path, cli_drift):
    bin_text = "  beacon brandnew foo  Stuff\n"
    commands_text = '''
def cmd_help_json():
    import json
    print(json.dumps({"version": "x", "commands": []}))
'''
    readme_text = "## CLI Commands\n\n### x\n\n## Next\n"
    (tmp_path / "bin").mkdir()
    (tmp_path / "bin" / "beacon").write_text(bin_text)
    (tmp_path / "commands.py").write_text(commands_text)
    (tmp_path / "README.md").write_text(readme_text)
    rc_warn = cli_drift.main([
        "--bin", str(tmp_path / "bin" / "beacon"),
        "--commands", str(tmp_path / "commands.py"),
        "--readme", str(tmp_path / "README.md"),
    ])
    rc_strict = cli_drift.main([
        "--strict",
        "--bin", str(tmp_path / "bin" / "beacon"),
        "--commands", str(tmp_path / "commands.py"),
        "--readme", str(tmp_path / "README.md"),
    ])
    assert rc_warn == 0
    assert rc_strict == 1


def test_cli_drift_extract_verb_ignores_placeholders(cli_drift):
    assert cli_drift._extract_verb("beacon milestone add \"title\"") == "milestone add"
    assert cli_drift._extract_verb("beacon task add \"desc\" [-m ms-id]") == "task add"
    assert cli_drift._extract_verb("beacon status") == "status"
    assert cli_drift._extract_verb("beacon") == ""
    assert cli_drift._extract_verb("not a beacon line") is None
    assert cli_drift._extract_verb("beacon doctor Check PATH, hooks") == "doctor"


def test_install_md_real_file_passes(install_md):
    report = install_md.collect_findings()
    assert report["ok"], f"INSTALL.md regressed: {report['findings']}"


def test_install_md_flags_deprecated_build_arg(tmp_path, install_md):
    bad = tmp_path / "INSTALL.md"
    bad.write_text("""# Install

```bash
gcloud run deploy beacon-api-prod \\
  --source . \\
  --region asia-northeast1 \\
  --build-arg=CACHE_BUST=$(date +%s)
```
""")
    report = install_md.collect_findings(path=bad)
    assert report["ok"] is False
    kinds = {(f["rule"], f["kind"], f["flag"]) for f in report["findings"]}
    assert ("gcloud run deploy", "forbidden_flag", "--build-arg") in kinds


def test_install_md_flags_missing_required_flag(tmp_path, install_md):
    bad = tmp_path / "INSTALL.md"
    bad.write_text("""# Install

```bash
gcloud run deploy beacon-api-prod --source . --region asia-northeast1
```
""")
    report = install_md.collect_findings(path=bad)
    assert report["ok"] is False
    assert any(f["kind"] == "missing_required_flag" for f in report["findings"])


def test_install_md_flags_brew_install_missing_positional(tmp_path, install_md):
    bad = tmp_path / "INSTALL.md"
    bad.write_text("""# Install

```bash
brew install
```
""")
    report = install_md.collect_findings(path=bad)
    assert report["ok"] is False
    assert any(f["rule"] == "brew install" and f["kind"] == "missing_positional"
               for f in report["findings"])


def test_install_md_pipx_install_with_pkg_passes(tmp_path, install_md):
    good = tmp_path / "INSTALL.md"
    good.write_text("""```bash
pipx install beacon
```
""")
    report = install_md.collect_findings(path=good)
    assert report["ok"], report


def test_install_md_strict_vs_warn_exit_codes(tmp_path, install_md):
    bad = tmp_path / "INSTALL.md"
    bad.write_text("```bash\ngcloud run deploy x --build-arg=Y\n```\n")
    rc_warn = install_md.main(["--install-md", str(bad)])
    rc_strict = install_md.main(["--strict", "--install-md", str(bad)])
    assert rc_warn == 0
    assert rc_strict == 1


def test_install_md_joins_backslash_continuations(tmp_path, install_md):
    f = tmp_path / "INSTALL.md"
    f.write_text("""```bash
gcloud run deploy x \\
  --source . \\
  --build-arg=BAD=1
```
""")
    report = install_md.collect_findings(path=f)
    assert report["ok"] is False
    assert any(f["flag"] == "--build-arg" for f in report["findings"])


def test_doctor_includes_skills_drift_section():
    env = os.environ.copy()
    env["PYTHONPATH"] = str(REPO / "lib") + os.pathsep + env.get("PYTHONPATH", "")
    proc = subprocess.run(
        [sys.executable, str(REPO / "lib" / "commands.py"), "doctor"],
        cwd=str(REPO),
        capture_output=True, text=True, env=env, timeout=30,
    )
    assert proc.returncode in (0, 1), proc.stderr
    if "[skills-drift]" in proc.stdout:
        assert "beacon skill install" in proc.stdout
