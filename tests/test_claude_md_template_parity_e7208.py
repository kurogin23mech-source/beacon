from __future__ import annotations

import inspect
import re
import sys
from pathlib import Path

REPO = Path(__file__).resolve().parents[1]
LIB = REPO / "lib"
if str(LIB) not in sys.path:
    sys.path.insert(0, str(LIB))

import commands
from cmd_note import DEFAULT_LIST_SINCE_DAYS, DEFAULT_LIST_LIMIT

CLAUDE_MD = REPO / "CLAUDE.md"
PLACEHOLDER_RE = re.compile(r"@@[A-Z0-9_]+@@")


def _claude_md_after_install(tmp_path, monkeypatch, content):
    target = tmp_path / "CLAUDE.md"
    target.write_text(content, encoding="utf-8")
    monkeypatch.chdir(tmp_path)
    commands._append_claude_md()
    return target.read_text(encoding="utf-8")


def test_install_path_does_not_rewrite_this_repos_claude_md(tmp_path, monkeypatch):
    content = CLAUDE_MD.read_text(encoding="utf-8")
    written = _claude_md_after_install(tmp_path, monkeypatch, content)
    if written == content:
        return
    cur = content.splitlines()
    new = written.splitlines()
    lost = [ln for ln in cur if ln not in new and ln.strip()]
    gained = [ln for ln in new if ln not in cur and ln.strip()]
    raise AssertionError(
        "beacon skill install が CLAUDE.md を書き換えます (= 案内が巻き戻る)。\n"
        "  CLAUDE.md から消える行:\n    "
        + "\n    ".join(lost[:10] or ["(なし)"])
        + "\n  雛形から入る行:\n    "
        + "\n    ".join(gained[:10] or ["(なし)"])
        + "\n  雛形は lib/commands.py の CLAUDE_MD_BEACON_SECTION。"
        "片方だけ直すとここが赤くなります。")


def test_install_path_goes_through_the_pure_function(tmp_path, monkeypatch):
    stale = CLAUDE_MD.read_text(encoding="utf-8").replace(
        "| `beacon note reap --yes` | Clear notes of ENDED sessions only "
        "(live sessions untouched) / 終了したセッションのメモだけ片付ける |\n", "")
    assert stale != CLAUDE_MD.read_text(encoding="utf-8"), (
        "入力を修正前の形にできませんでした (reap の行の文面が変わった?)")
    written = _claude_md_after_install(tmp_path, monkeypatch, stale)
    assert written == commands.render_claude_md_section(stale), (
        "書き込み経路の結果が純関数 render_claude_md_section の戻り値と違います。"
        "書き込み側が純関数を通らなくなっていないか確認してください "
        "(通らなくなると、この試験が守っている症状が守られなくなります)。")
    assert written != stale, "修正前の形に当てたのに何も変わっていません (当て方が死んでいる)"


def test_both_install_entry_points_write_claude_md():
    for fn in (commands.cmd_skill_install, commands.cmd_common_setup):
        src = inspect.getsource(fn)
        assert "_append_claude_md()" in src, (
            f"{fn.__name__} が _append_claude_md() を呼んでいません "
            "(install しても CLAUDE.md が更新されない)")


def _quick_reference_rows(section: str) -> dict:
    head = re.search(r"### CLI Quick Reference\n", section)
    if head is None:
        raise AssertionError(
            "雛形から CLI Quick Reference 表の見出しが見つかりません。改名したなら"
            "この試験も直してください (黙って無効になるのを防ぐため例外にしています)。")
    rows = {}
    for line in section[head.end():].splitlines():
        if not line.startswith("|"):
            if rows:
                break
            continue
        cells = [c.strip() for c in line.strip("|").split("|")]
        if len(cells) != 2 or set(cells[0]) <= set("-: "):
            continue
        cmd = cells[0].strip("`").strip()
        if cmd.lower() == "command":
            continue
        rows[cmd] = cells[1]
    if not rows:
        raise AssertionError("CLI Quick Reference 表から 1 行も読めませんでした")
    return rows


def _row(rows: dict, command: str) -> str:
    if command not in rows:
        raise AssertionError(
            f"案内表から {command!r} の行が読めません。表が分割された / 列数が変わった"
            f"可能性があります。読めた行: {sorted(rows)[:8]}")
    return rows[command]


def _note_verb(command: str) -> str:
    parts = command.split()
    if len(parts) < 3 or parts[:2] != ["beacon", "note"]:
        return ""
    return parts[2].strip('<>"\'`[]')


NOTE_COMMANDS_INTENTIONALLY_OMITTED = {
    "purge-probes",
}


def _note_verbs_from_help_registry() -> set:
    verbs = {_note_verb(row["command"]) for row in commands._help_registry()}
    verbs.discard("")
    if not verbs:
        raise AssertionError(
            "help 一覧から beacon note 系の操作を 1 つも読めませんでした "
            "(_help_registry の形が変わった?)")
    return verbs


def test_template_lists_every_standing_note_command():
    rows = _quick_reference_rows(commands.CLAUDE_MD_BEACON_SECTION)
    listed = {_note_verb(cmd) for cmd in rows} - {""}
    expected = _note_verbs_from_help_registry() - NOTE_COMMANDS_INTENTIONALLY_OMITTED
    missing = sorted(expected - listed)
    assert not missing, (
        f"雛形の案内表に載っていないメモ操作があります: {missing}。"
        "CLAUDE.md は AI が毎セッション読む唯一の常時参照なので、載っていない操作は"
        "存在しないのと同じになります。あえて載せない判断なら "
        "NOTE_COMMANDS_INTENTIONALLY_OMITTED に理由付きで足してください。")


def test_omission_list_only_names_commands_that_exist():
    stale = NOTE_COMMANDS_INTENTIONALLY_OMITTED - _note_verbs_from_help_registry()
    assert not stale, (
        f"あえて外した一覧に、help 一覧に無い操作が残っています: {sorted(stale)}")


def test_note_list_window_numbers_come_from_the_constants():
    rows = _quick_reference_rows(commands.CLAUDE_MD_BEACON_SECTION)
    desc = _row(rows, "beacon note list")
    assert f"{DEFAULT_LIST_SINCE_DAYS} 日" in desc, (
        f"一覧の窓の日数が定数 ({DEFAULT_LIST_SINCE_DAYS}) と一致しません: {desc!r}")
    assert f"{DEFAULT_LIST_LIMIT} 件" in desc, (
        f"一覧の窓の件数が定数 ({DEFAULT_LIST_LIMIT}) と一致しません: {desc!r}")


def test_no_unreplaced_placeholder_tokens():
    left = PLACEHOLDER_RE.findall(commands.CLAUDE_MD_BEACON_SECTION)
    assert not left, (
        f"雛形に埋め残しのトークンがあります: {sorted(set(left))}。"
        "lib/commands.py の置換 (.replace) と綴りが合っているか確認してください。")


def test_rendering_is_idempotent():
    content = CLAUDE_MD.read_text(encoding="utf-8")
    once = commands.render_claude_md_section(content)
    assert commands.render_claude_md_section(once) == once


def test_section_is_added_when_absent():
    out = commands.render_claude_md_section("# My project\n\nnotes here\n")
    assert out.startswith("# My project")
    assert "## Beacon Project Management" in out
