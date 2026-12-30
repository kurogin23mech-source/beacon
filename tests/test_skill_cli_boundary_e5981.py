from __future__ import annotations

import importlib.util
import textwrap
from pathlib import Path

ROOT = Path(__file__).resolve().parent.parent


def _load():
    spec = importlib.util.spec_from_file_location(
        "_skill_cli_boundary_e5981", ROOT / "scripts" / "check-skill-cli-boundary.py"
    )
    mod = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(mod)
    return mod


def test_current_tree_has_no_boundary_jump():
    assert _load().find_violations() == []


def test_allowlist_is_empty():
    assert _load().ALLOWED == {}


def _skill_tree(tmp_path: Path, body: str, rel: str = "skills/probe.md") -> Path:
    target = tmp_path / rel
    target.parent.mkdir(parents=True, exist_ok=True)
    target.write_text(body, encoding="utf-8")
    return tmp_path


def test_guard_goes_red_on_an_injected_violation(tmp_path):
    mod = _load()
    root = _skill_tree(
        tmp_path,
        'まず台帳を引く:\n\n```bash\n'
        'BEACON_SEND_LABEL="会社" python3 "$(beacon _lib-path)/commands.py" sales_account_add\n'
        '```\n',
    )
    found = mod.find_violations(root)
    assert [v for _, _, v in found] == ["sales_account_add"]
    assert found[0][0] == "skills/probe.md"


def test_guard_catches_every_skill_copy(tmp_path):
    mod = _load()
    snippet = 'python3 "$(beacon _lib-path)/commands.py" watch_set\n'
    root = tmp_path
    for rel in ("skills/a.md",
                "shared/skills/a/SKILL.md",
                "plugins/beacon/skills/a/SKILL.md"):
        p = root / rel
        p.parent.mkdir(parents=True, exist_ok=True)
        p.write_text(snippet, encoding="utf-8")
    assert len(mod.find_violations(root)) == 3


def test_prose_naming_the_antipattern_does_not_trip_the_guard(tmp_path):
    mod = _load()
    root = _skill_tree(
        tmp_path,
        'Beacon への記録・参照はすべて `beacon <名詞> <動詞>` の CLI を通す。\n'
        '`python3 "$(beacon _lib-path)/commands.py" <cmd>` の直叩きは使わない。\n'
        '実装の在り処は `lib/commands.py` の `cmd_<verb>` ハンドラ。\n',
    )
    assert mod.find_violations(root) == []


def test_runtime_guidance_is_in_scope(tmp_path):
    mod = _load()
    lib = tmp_path / "lib"
    lib.mkdir()
    (lib / "guide.py").write_text(
        textwrap.dedent("""\
            def f():
                return (
                    '登録は BEACON_SEND_LABEL="x" '
                    'python3 "$(beacon _lib-path)/commands.py" sales_account_add です'
                )
            """),
        encoding="utf-8")
    found = mod.find_violations(tmp_path)
    assert [v for _, _, v in found] == ["sales_account_add"]


def test_a_comment_naming_the_antipattern_is_not_a_violation(tmp_path):
    mod = _load()
    lib = tmp_path / "lib"
    lib.mkdir()
    (lib / "mod.py").write_text(
        '# 以前は python3 "$(beacon _lib-path)/commands.py" watch_set を直叩きしていた。\n'
        'X = 1\n', encoding="utf-8")
    binlib = tmp_path / "bin" / "lib"
    binlib.mkdir(parents=True)
    (binlib / "cmd_x.sh").write_text(
        '# `python3 commands.py sales_account_add` 等を直叩きしていた。\n'
        'cmd_x() { :; }\n', encoding="utf-8")
    assert mod.find_violations(tmp_path) == []


def test_the_two_verbs_that_had_gone_unreachable_are_on_the_cli():
    bash = (ROOT / "bin" / "beacon").read_text()
    bash += (ROOT / "bin" / "lib" / "cmd_sales.sh").read_text()
    assert "sales_account_remove" in bash
    assert "sales_identity_show" in bash
    assert "identity)     shift 2; cmd_sales_identity" in bash

    dispatch = (ROOT / "beacon_cli" / "dispatch.py").read_text()
    assert "sales_account_remove" in dispatch
    assert "sales_identity_show" in dispatch

    registry = (ROOT / "lib" / "commands.py").read_text()
    assert '"beacon sales identity remove <label>"' in registry
    assert '"beacon sales identity show"' in registry
