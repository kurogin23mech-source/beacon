from __future__ import annotations

import re
from pathlib import Path

import pytest

REPO = Path(__file__).resolve().parents[1]

SKILL_TREES = [
    REPO / "skills",
    REPO / "shared" / "skills",
    REPO / "plugins" / "beacon" / "skills",
]

FENCED_BLOCK_RE = re.compile(r"```[A-Za-z0-9_+.-]*\n(.*?)```", re.DOTALL)
INLINE_CODE_RE = re.compile(r"`([^`\n]+)`")

FORBIDDEN_IN_BASH = [
    (re.compile(r"doc\s+update\b[^\n]*\bapplication-map\b"),
     "beacon doc update application-map (導出物を直接上書き)"),
    (re.compile(r"doc\s+add\b[^\n]*\bapplication-map\b"),
     "beacon doc add --id application-map (導出物を直接作成)"),
]


def _skill_files() -> list:
    out = []
    for tree in SKILL_TREES:
        if not tree.is_dir():
            continue
        out.extend(sorted(p for p in tree.rglob("*.md") if p.is_file()))
    if not out:
        raise AssertionError(
            "Skill 本文が 1 つも見つかりません (配置が変わったならこの試験も直してください)")
    return out


def _normalize_command_text(s: str) -> str:
    s = s.replace("\\\n", " ")
    s = re.sub(r"[\"'`,\[\]()]", " ", s)
    return re.sub(r"[^\S\n]+", " ", s)


def _bash_blocks(text: str) -> list:
    out = [_normalize_command_text(b) for b in FENCED_BLOCK_RE.findall(text)]
    masked = FENCED_BLOCK_RE.sub("\n", text)
    prose = "\n".join(ln for ln in masked.splitlines()
                      if not ln.lstrip().startswith(">"))
    out += [_normalize_command_text(c) for c in INLINE_CODE_RE.findall(prose)]
    return out


def test_no_skill_instructs_writing_the_derived_map():
    offenders = []
    for path in _skill_files():
        text = path.read_text(encoding="utf-8")
        for block in _bash_blocks(text):
            for pattern, label in FORBIDDEN_IN_BASH:
                if pattern.search(block):
                    offenders.append(f"{path.relative_to(REPO)}: {label}")
    assert not offenders, (
        "全貌マップを直接書き換える指示が Skill の実行ブロックに在ります:\n  "
        + "\n  ".join(sorted(set(offenders)))
        + "\n地図は成果ログからの導出物なので、書き込みは "
        "beacon deliverable add / retire / supersede 経由にしてください "
        "(直接の書き換えは次の記帳で消えます)。")


MAP_SKILLS = [
    REPO / "skills" / "beacon-map.md",
    REPO / "shared" / "skills" / "beacon-map" / "SKILL.md",
    REPO / "plugins" / "beacon" / "skills" / "beacon-map" / "SKILL.md",
]


def _mode_sections(text: str) -> dict:
    r_head = text.find("## Step R:")
    g_head = text.find("## Step G:")
    if r_head < 0 or g_head < 0:
        raise AssertionError(
            "Step R / Step G の見出しが見つかりません。改名したならこの試験も直して"
            "ください (ガードが黙って無効になるのを防ぐため例外にしています)。")
    if not (r_head < g_head):
        raise AssertionError("Step R が Step G より後ろに在ります (節の割り方を確認)")
    sections = {"R": text[r_head:g_head], "G": text[g_head:]}
    for name, body in sections.items():
        if not _bash_blocks(body):
            raise AssertionError(f"Step {name} に実行ブロックが 1 つもありません")
    return sections


@pytest.mark.parametrize("path", MAP_SKILLS, ids=lambda p: str(p.relative_to(REPO)))
def test_map_skill_instructs_the_deliverable_route(path):
    assert path.exists(), f"{path} が無い (3 コピーの綴りを確認)"
    sections = _mode_sections(path.read_text(encoding="utf-8"))
    for mode, body in sections.items():
        blocks = "\n".join(_bash_blocks(body))
        assert "beacon deliverable add" in blocks, (
            f"{path.relative_to(REPO)}: Step {mode} に、書き漏れを足す道 "
            "(beacon deliverable add) が実行ブロックとして無い")
    r_blocks = "\n".join(_bash_blocks(sections["R"]))
    assert "beacon deliverable retire" in r_blocks, (
        f"{path.relative_to(REPO)}: Step R に、幽霊を消す道 "
        "(beacon deliverable retire) が実行ブロックとして無い")


def _blockquotes(text: str) -> list:
    out, cur = [], []
    for line in text.splitlines():
        if line.lstrip().startswith(">"):
            cur.append(line.lstrip().lstrip(">").strip())
        elif cur:
            out.append(" ".join(cur))
            cur = []
    if cur:
        out.append(" ".join(cur))
    return out


@pytest.mark.parametrize("path", MAP_SKILLS, ids=lambda p: str(p.relative_to(REPO)))
def test_map_skill_states_the_derived_contract(path):
    sections = _mode_sections(path.read_text(encoding="utf-8"))
    for mode, body in sections.items():
        warned = [q for q in _blockquotes(body)
                  if "導出物" in q and "上書き" in q
                  and ("直接" in q or "手編集" in q)]
        assert warned, (
            f"{path.relative_to(REPO)}: Step {mode} に『地図を直接書くな / 導出物なので"
            "上書きされる』という警告が "
            "引用ブロックとして在りません。禁止と理由は同じ場所に並べてください "
            "(理由が無いと、次に触る AI が手近な直接書き込みに戻します)。")


def _drift_module():
    import importlib.util
    path = REPO / "scripts" / "check-map-drift.py"
    spec = importlib.util.spec_from_file_location("check_map_drift", path)
    mod = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(mod)
    return mod


def test_same_spelling_heading_reemission_is_not_a_split():
    mod = _drift_module()
    text = "## B. 透明にする\n### B1. x\n## B. 透明にする\n### B3. y\n"
    assert mod.split_sections(text) == []


@pytest.mark.parametrize("twin", [
    "### A1. 状態を一望する\n- a\n### A1.状態を一望する\n- b\n",
    "### A1. 状態を一望する\n### Ａ1. 状態を一望する\n",
    "## A. 見失わない\n## A.  見失わない\n",
])
def test_spelling_twin_headings_are_reported(twin):
    mod = _drift_module()
    found = mod.split_sections(twin)
    assert len(found) == 1, f"双子を検出していない: {found}"
    assert len(found[0]["spellings"]) == 2


def test_clean_requires_no_split_sections():
    mod = _drift_module()
    base = {"counts": {"missing": 0, "phantom": 0, "split_sections": 0}}
    assert mod._clean(base) is True
    split = {"counts": {"missing": 0, "phantom": 0, "split_sections": 1}}
    assert mod._clean(split) is False
