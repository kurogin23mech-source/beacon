from __future__ import annotations

import pathlib
import sys

import pytest

REPO = pathlib.Path(__file__).resolve().parent.parent
sys.path.insert(0, str(REPO / "lib"))

import session_handoff as sh


SUMMARY = """前置きの散文。ここは節ではない。

## 次セッション最優先

1. 最初にやること。
2. 次にやること。

### 補足の小見出し

小見出しは節の中身として残る (ここで切ると本文が尻切れになる)。

## 次にやること

- 細かい作業
- もう一つ

## 別の節

ここは引き継ぎではない。
"""


def test_required_section_comes_back_verbatim():
    got = sh.extract_handoff(SUMMARY)
    body = got["required"]["body"]
    assert got["required"]["heading"] == sh.REQUIRED_HEADING
    assert "1. 最初にやること。" in body
    assert "2. 次にやること。" in body
    assert "### 補足の小見出し" in body
    assert "小見出しは節の中身として残る" in body


def test_the_next_section_is_not_dragged_in():
    body = sh.extract_handoff(SUMMARY)["required"]["body"]
    assert "細かい作業" not in body
    assert "ここは引き継ぎではない" not in body
    assert "前置きの散文" not in body


def test_optional_section_is_returned_separately():
    got = sh.extract_handoff(SUMMARY)
    assert [o["heading"] for o in got["optional"]] == list(sh.OPTIONAL_HEADINGS)
    assert "細かい作業" in got["optional"][0]["body"]


def test_a_missing_required_section_is_named_not_silently_empty():
    got = sh.extract_handoff("## 別の節\n\n中身\n")
    assert got["required"] is None
    assert got["missing"] == [sh.REQUIRED_HEADING]
    assert got["optional"] == []


@pytest.mark.parametrize("heading_line", [
    f"## {sh.REQUIRED_HEADING}",
    f"# {sh.REQUIRED_HEADING}",
    f"###  {sh.REQUIRED_HEADING}  ",
])
def test_heading_level_and_padding_do_not_break_the_read(heading_line):
    got = sh.extract_handoff(f"{heading_line}\n\n本文\n")
    assert got["required"] is not None, heading_line
    assert got["required"]["body"] == "本文"


def test_empty_summary_is_a_missing_section_not_a_crash():
    for empty in ("", None):
        got = sh.extract_handoff(empty)
        assert got["required"] is None
        assert got["missing"] == [sh.REQUIRED_HEADING]


def test_format_shows_the_body_and_names_a_missing_section():
    entry = {"session_id": "sv-x", "last_aggregated_at": "2026-11-04T00:00:00Z"}
    out = sh.format_handoff(entry, sh.extract_handoff(SUMMARY))
    assert "sv-x" in out and "1. 最初にやること。" in out
    missing = sh.format_handoff(entry, sh.extract_handoff("## 別の節\n本文\n"))
    assert sh.REQUIRED_HEADING in missing and "ありません" in missing


def test_a_heading_with_a_parenthetical_is_still_the_section():
    for variant in (
        f"{sh.REQUIRED_HEADING} (top of queue)",
        f"{sh.REQUIRED_HEADING} / top of queue",
        f"{sh.REQUIRED_HEADING} (= top of queue)",
        f"{sh.REQUIRED_HEADING} / 次にやること",
        f"{sh.REQUIRED_HEADING} (top of queue) — CLEAN セッションで updated main から",
    ):
        got = sh.extract_handoff(f"## {variant}\n\n本文\n")
        assert got["required"] is not None, f"拾えていない: {variant!r}"
        assert got["required"]["body"] == "本文"


def test_a_different_word_that_merely_starts_the_same_is_not_the_section():
    got = sh.extract_handoff(f"## {sh.REQUIRED_HEADING}事項\n\n本文\n")
    assert got["required"] is None


def test_a_comment_inside_a_code_fence_does_not_cut_the_body():
    s = (f"## {sh.REQUIRED_HEADING}\n\n1. 盤を建て直す:\n\n"
         "```bash\n# 動いている盤を閉じてから\nbash viewer/build.sh darwin\n```\n\n"
         "2. そのあと PR を出す。\n\n## 次にやること\n- 別の作業\n")
    got = sh.extract_handoff(s)
    body = got["required"]["body"]
    assert "2. そのあと PR を出す。" in body, f"フェンスで本文が切れている: {body!r}"
    assert "# 動いている盤を閉じてから" in body, "本文のコメント行が落ちている"
    assert "別の作業" not in body, "隣の節を巻き込んでいる"


def test_a_heading_appearing_twice_keeps_both_bodies():
    got = sh.extract_handoff(
        f"## {sh.REQUIRED_HEADING}\n\n1 回目\n\n"
        f"## {sh.REQUIRED_HEADING}\n\n2 回目\n")
    body = got["required"]["body"]
    assert "1 回目" in body and "2 回目" in body, body
    assert got["required"]["occurrences"] == 2


def test_an_unreadable_heading_is_not_called_absent():
    got = sh.extract_handoff(f"## {sh.REQUIRED_HEADING}事項 (別の語)\n\n本文\n")
    assert got["required"] is None
    assert got["near_miss"], "near_miss を立てていない"
    out = sh.format_handoff({"session_id": "sv-x"}, got)
    assert "読めませんでした" in out
    assert "書き残していない" not in out


_END_SKILLS = (
    "skills/beacon-session-end.md",
    "shared/skills/beacon-session-end/SKILL.md",
    "plugins/beacon/skills/beacon-session-end/SKILL.md",
)


@pytest.mark.parametrize("rel", _END_SKILLS)
def test_the_write_side_instructs_the_exact_heading(rel):
    text = (REPO / rel).read_text(encoding="utf-8")
    assert f"## {sh.REQUIRED_HEADING}" in text, (
        f"{rel}: 読み口が探す見出し `## {sh.REQUIRED_HEADING}` を指示していない")
    assert "lib/session_handoff.py" in text, (
        f"{rel}: 見出しの真実源 (lib/session_handoff.py) を指していない — "
        "どこを直せば揺れが閉じるのか読み手に分からない")


_START_SKILLS = (
    "skills/beacon-session-start.md",
    "shared/skills/beacon-session-start/SKILL.md",
    "plugins/beacon/skills/beacon-session-start/SKILL.md",
)


@pytest.mark.parametrize("rel", _START_SKILLS)
def test_the_read_side_uses_the_narrow_command(rel):
    text = (REPO / rel).read_text(encoding="utf-8")
    assert "beacon session log handoff" in text, (
        f"{rel}: Step 1j が狭い口 (`beacon session log handoff`) を指していない")


@pytest.mark.parametrize("rel", _START_SKILLS)
def test_the_read_side_does_not_ask_the_ai_to_extract_again(rel):
    text = (REPO / rel).read_text(encoding="utf-8")
    step = text[text.index("## Step 1j:"):]
    step = step[:step.index("\n## ", 10)] if "\n## " in step[10:] else step
    instructions = "\n".join(
        ln for ln in step.splitlines() if not ln.lstrip().startswith(">"))
    assert "AI が文脈で抽出" not in instructions, (
        f"{rel}: Step 1j が再び「AI が文脈で抽出」を指示している")
    assert "beacon session log list --json\n```" not in instructions, (
        f"{rel}: Step 1j が再び `session log list --json` を叩く手順になっている")
    assert "要約" in instructions and "してはならない" in instructions, (
        f"{rel}: Step 1j が「そのまま貼る / 要約してはならない」と言っていない")


import subprocess

_KNOWN_SHAPES = ("前セッションの引き継ぎ (", "引き継ぎがまだありません")


def _probe_project(tmp_path):
    proj = tmp_path / "probe"
    (proj / ".beacon").mkdir(parents=True)
    (proj / ".beacon" / "project.json").write_text(
        '{"name": "probe", "milestones": []}', encoding="utf-8")
    return proj


def _run_frontend(argv, cwd):
    env = dict(**{k: v for k, v in __import__("os").environ.items()})
    env["BEACON_SKIP_AUTO_UPDATE"] = "1"
    return subprocess.run(argv, cwd=cwd, capture_output=True, text=True,
                          env=env, timeout=180)


def test_both_frontends_actually_serve_the_verb(tmp_path):
    proj = _probe_project(tmp_path)
    bash = _run_frontend(["bash", str(REPO / "bin" / "beacon"),
                          "session", "log", "handoff"], proj)
    py = _run_frontend([sys.executable, "-c",
                        f"import sys, pathlib; sys.path.insert(0, {str(REPO)!r}); "
                        "from beacon_cli.dispatch import dispatch; "
                        "sys.exit(dispatch(pathlib.Path(REPO_STR), "
                        "['session', 'log', 'handoff']))"
                        .replace("REPO_STR", repr(str(REPO)))], proj)
    for label, r in (("bin/beacon", bash), ("beacon_cli", py)):
        out = r.stdout + r.stderr
        assert r.returncode == 0, f"{label}: 非ゼロで終了\n{out}"
        assert any(k in out for k in _KNOWN_SHAPES), (
            f"{label}: 既知の形を返していない (配線が落ちている疑い)\n{out}")
    bash_shape = next(k for k in _KNOWN_SHAPES if k in bash.stdout + bash.stderr)
    py_shape = next(k for k in _KNOWN_SHAPES if k in py.stdout + py.stderr)
    assert bash_shape == py_shape, (
        "両フロントで形が食い違っている (片方だけ配線が落ちている)\n"
        f"bash={bash_shape!r} python={py_shape!r}")


def test_both_frontends_refuse_a_stray_argument_the_same_way(tmp_path):
    proj = _probe_project(tmp_path)
    bash = _run_frontend(["bash", str(REPO / "bin" / "beacon"),
                          "session", "log", "handoff", "garbage123"], proj)
    py = _run_frontend([sys.executable, "-c",
                        f"import sys, pathlib; sys.path.insert(0, {str(REPO)!r}); "
                        "from beacon_cli.dispatch import dispatch; "
                        "sys.exit(dispatch(pathlib.Path(REPO_STR), "
                        "['session', 'log', 'handoff', 'garbage123']))"
                        .replace("REPO_STR", repr(str(REPO)))], proj)
    assert bash.returncode != 0, f"bash が余分な引数を黙って受けた\n{bash.stdout}"
    assert py.returncode != 0, f"python が余分な引数を黙って受けた\n{py.stdout}"
    assert bash.returncode == py.returncode, (
        f"終了コードが割れている: bash={bash.returncode} python={py.returncode}")


def test_the_verb_is_registered_in_the_ledger():
    sys.path.insert(0, str(REPO / "lib"))
    import verb_ledger_data
    assert "session_log_handoff" in verb_ledger_data.VERB_LEDGER, (
        "verb 台帳に session_log_handoff が無い")
