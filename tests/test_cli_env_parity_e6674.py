from __future__ import annotations

import importlib.util
import pathlib
import shutil
import sys

import pytest

ROOT = pathlib.Path(__file__).resolve().parent.parent


def _checker():
    spec = importlib.util.spec_from_file_location(
        "cli_env_parity", ROOT / "scripts" / "check-cli-env-parity.py")
    mod = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(mod)
    return mod


def test_no_new_env_parity_drift_today():
    mod = _checker()
    rows = mod.collect()
    assert rows == [], (
        "新しい 旗→env の drift です。該当フロントに写像を足すか、"
        "フロントが渡すべき値でないなら AMBIENT_ENV に入れてください: " + repr(rows))


def test_the_backlog_is_recorded_not_hidden():
    mod = _checker()
    assert len(mod.KNOWN_GAPS) > 0
    for row, why in mod.KNOWN_GAPS.items():
        assert len(row) == 3 and row[2] in ("bash", "python"), row
        assert isinstance(why, str) and len(why) > 10, (row, why)


def _shadow(tmp_path):
    dst = tmp_path / "repo"
    (dst).mkdir()
    for part in ("lib", "bin", "beacon_cli"):
        shutil.copytree(ROOT / part, dst / part)
    return dst


def test_a_new_unpassed_env_is_reported(tmp_path):
    mod = _checker()
    repo = _shadow(tmp_path)
    (repo / "lib" / "cmd_probe_e6674.py").write_text(
        "import os\n"
        "def cmd_probe_e6674_demo():\n"
        "    return os.environ.get('BEACON_NEWLY_UNWIRED', '')\n",
        encoding="utf-8")
    binf = repo / "bin" / "beacon"
    binf.write_text(binf.read_text(encoding="utf-8")
                    + '\n# shadow: python3 "$COMMANDS_PY" probe_e6674_demo\n',
                    encoding="utf-8")
    disp = repo / "beacon_cli" / "dispatch.py"
    disp.write_text(disp.read_text(encoding="utf-8")
                    + '\ndef _handle_probe_e6674(root, args):\n'
                      '    return _run_commands_py(root, "probe_e6674_demo", {})\n',
                    encoding="utf-8")
    rows = mod.collect(repo)
    names = {(v, e) for v, e, _ in rows}
    assert ("probe_e6674_demo", "BEACON_NEWLY_UNWIRED") in names, rows


def test_an_env_the_frontend_does_pass_is_not_reported(tmp_path):
    mod = _checker()
    repo = _shadow(tmp_path)
    (repo / "lib" / "cmd_probe_e6674.py").write_text(
        "import os\n"
        "def cmd_probe_e6674_demo():\n"
        "    return os.environ.get('BEACON_WIRED_OK', '')\n",
        encoding="utf-8")
    binf = repo / "bin" / "beacon"
    binf.write_text(binf.read_text(encoding="utf-8")
                    + '\n# shadow\nBEACON_WIRED_OK="$x" python3 "$COMMANDS_PY" probe_e6674_demo\n',
                    encoding="utf-8")
    disp = repo / "beacon_cli" / "dispatch.py"
    disp.write_text(disp.read_text(encoding="utf-8")
                    + '\ndef _handle_probe_e6674(root, args):\n'
                      '    env = {"BEACON_WIRED_OK": args.x}\n'
                      '    return _run_commands_py(root, "probe_e6674_demo", env)\n',
                    encoding="utf-8")
    names = {(v, e) for v, e, _ in mod.collect(repo)}
    assert ("probe_e6674_demo", "BEACON_WIRED_OK") not in names, mod.collect(repo)


def test_ambient_env_is_not_reported(tmp_path):
    mod = _checker()
    repo = _shadow(tmp_path)
    (repo / "lib" / "cmd_probe_e6674.py").write_text(
        "import os\n"
        "def cmd_probe_e6674_demo():\n"
        "    return os.environ.get('BEACON_DEBUG', '')\n",
        encoding="utf-8")
    binf = repo / "bin" / "beacon"
    binf.write_text(binf.read_text(encoding="utf-8")
                    + '\n# shadow: python3 "$COMMANDS_PY" probe_e6674_demo\n',
                    encoding="utf-8")
    names = {(v, e) for v, e, _ in mod.collect(repo)}
    assert ("probe_e6674_demo", "BEACON_DEBUG") not in names


def test_stale_known_gap_is_reported(monkeypatch):
    mod = _checker()
    mod.KNOWN_GAPS[("verb_that_does_not_exist", "BEACON_NOPE", "bash")] = "deliberately stale"
    assert mod.main() == 1

def test_a_todo_string_is_not_wiring(tmp_path):
    mod = _checker()
    repo = _shadow(tmp_path)
    (repo / "lib" / "cmd_probe_a.py").write_text(
        "import os\n"
        "def cmd_probe_a_demo():\n"
        "    return os.environ.get('BEACON_PROBE_A', '')\n", encoding="utf-8")
    d = repo / "beacon_cli" / "dispatch.py"
    d.write_text(d.read_text(encoding="utf-8")
                 + '\ndef _handle_probe_a(root, args):\n'
                   '    _todo = ["BEACON_PROBE_A"]   # named, not wired\n'
                   '    env = {}\n'
                   '    return _run_commands_py(root, "probe_a_demo", env)\n',
                 encoding="utf-8")
    names = {(v, e) for v, e, f in mod.collect(repo) if f == "python"}
    assert ("probe_a_demo", "BEACON_PROBE_A") in names, mod.collect(repo)


def test_an_env_built_in_a_local_dict_is_recognised(tmp_path):
    mod = _checker()
    repo = _shadow(tmp_path)
    (repo / "lib" / "cmd_probe_a.py").write_text(
        "import os\n"
        "def cmd_probe_a_demo():\n"
        "    return (os.environ.get('BEACON_BASE',''), os.environ.get('BEACON_LATE',''))\n",
        encoding="utf-8")
    d = repo / "beacon_cli" / "dispatch.py"
    d.write_text(d.read_text(encoding="utf-8")
                 + '\ndef _handle_probe_a(root, args):\n'
                   '    base: dict = {"BEACON_BASE": args.a}\n'
                   '    env = dict(base)\n'
                   '    env["BEACON_LATE"] = args.b\n'
                   '    return _run_commands_py(root, "probe_a_demo", env)\n',
                 encoding="utf-8")
    names = {(v, e) for v, e, f in mod.collect(repo) if f == "python"}
    assert ("probe_a_demo", "BEACON_BASE") not in names, mod.collect(repo)
    assert ("probe_a_demo", "BEACON_LATE") not in names, mod.collect(repo)


@pytest.mark.parametrize("decoy,label", [
    ('# example: BEACON_PROBE_B=1 is how you would set it', "コメント内の代入"),
    ('echo "usage: BEACON_PROBE_B=1 ..."', "echo される usage 文字列"),
])
def test_bash_text_that_is_not_an_assignment(tmp_path, decoy, label):
    mod = _checker()
    repo = _shadow(tmp_path)
    (repo / "lib" / "cmd_probe_b.py").write_text(
        "import os\n"
        "def cmd_probe_b_demo():\n"
        "    return os.environ.get('BEACON_PROBE_B', '')\n", encoding="utf-8")
    b = repo / "bin" / "beacon"
    b.write_text(b.read_text(encoding="utf-8")
                 + "\n%s\npython3 \"$COMMANDS_PY\" probe_b_demo\n" % decoy,
                 encoding="utf-8")
    names = {(v, e) for v, e, f in mod.collect(repo) if f == "bash"}
    assert ("probe_b_demo", "BEACON_PROBE_B") in names, label


def test_the_bash_side_still_sees_the_real_surface():
    mod = _checker()
    sets, verbs = mod._bash_sets(mod.ROOT / "bin" / "beacon", mod.ROOT / "bin" / "lib")
    assert len(verbs) > 100, len(verbs)
    assert "BEACON_NOTE_TEXT" in sets.get("note_add", set()), sorted(sets.get("note_add", ()))


def test_lookback_does_not_cross_file_boundaries(tmp_path):
    mod = _checker()
    repo = _shadow(tmp_path)
    (repo / "lib" / "cmd_probe_c.py").write_text(
        "import os\n"
        "def cmd_probe_c_demo():\n"
        "    return os.environ.get('BEACON_PROBE_C', '')\n", encoding="utf-8")
    libsh = repo / "bin" / "lib"
    (libsh / "cmd_zz_donor.sh").write_text(
        "#!/bin/bash\n" + "\n".join('BEACON_PROBE_C="x"' for _ in range(3)) + "\n",
        encoding="utf-8")
    (libsh / "cmd_zz_user.sh").write_text(
        '#!/bin/bash\npython3 "$COMMANDS_PY" probe_c_demo\n', encoding="utf-8")
    names = {(v, e) for v, e, f in mod.collect(repo) if f == "bash"}
    assert ("probe_c_demo", "BEACON_PROBE_C") in names, (
        "別ファイルの代入を自分の覆域に数えています")


def test_an_exemption_is_scoped_to_its_verb(tmp_path):
    mod = _checker()
    assert mod._is_ambient("doctor", "BEACON_DOCTOR_SKIP_MS81")
    assert not mod._is_ambient("task_add", "BEACON_DOCTOR_SKIP_MS81")
    assert mod._is_ambient("anything", "BEACON_DEBUG")


def test_the_green_message_states_its_method_not_a_guarantee(capsys):
    mod = _checker()
    assert mod.main() == 0
    out = capsys.readouterr().out
    assert "no NEW" in out and "not 'every mapping is proven'" in out, out


def test_the_declined_fingerprint_argument_records_its_expiry():
    src = (ROOT / "scripts" / "check-cli-env-parity.py").read_text(encoding="utf-8")
    assert "AX-3" in src, "却下した指摘の出所が残っていません"
    assert "expiry" in src, "根拠の期限が書かれていません"
    for clue in ("KEY PRESENCE", "wrong flag", "ONE branch", "fingerprint"):
        assert clue in src, clue
