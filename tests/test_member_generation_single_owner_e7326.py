from __future__ import annotations

import pathlib
import re

REPO = pathlib.Path(__file__).resolve().parent.parent

PROD_DIRS = ("lib", "server", "bin", "scripts", "beacon_cli", "channel")

DECLARATIONS = (
    re.compile(r'^\s*_?(?:DEFAULT_MIGRATION_PHASE|VALID_MIGRATION_PHASES|'
               r'MIGRATION_PHASE_META_KEY)\s*[:=]'),
    re.compile(r'^\s*(?:async\s+)?def\s+_?(?:get_migration_phase|'
               r'is_session_id_keyed)\s*\('),
)

OWNER = pathlib.Path("server/routers_treks.py")


def _declaring_files() -> dict:
    found: dict = {}
    for d in PROD_DIRS:
        root = REPO / d
        if not root.is_dir():
            continue
        for p in sorted(root.rglob("*")):
            if p.suffix not in (".py", ".mjs", ".js"):
                continue
            if ".trash" in p.parts or ".archive" in p.parts:
                continue
            try:
                lines = p.read_text(encoding="utf-8", errors="replace").splitlines()
            except OSError:
                continue
            hits = [i for i, l in enumerate(lines, 1)
                    if any(pat.match(l) for pat in DECLARATIONS)]
            if hits:
                found[p.relative_to(REPO)] = hits
    return found


def test_the_generation_vocabulary_has_exactly_one_owner():
    found = _declaring_files()
    assert set(found) == {OWNER}, (
        f"members の世代判定を宣言している場所: {sorted(map(str, found))}。"
        f"期待は {OWNER} の 1 つだけ。2 つ目が現れた場合、phase を増やすときに"
        f"片方だけ直しても CI は緑のままになり、読み取り経路と他の読み手が"
        f"黙って食い違う (e-7069 が突き合わせを足した理由そのもの)。"
        f"共有する必要があるなら、写すのではなく一方が他方を import すること。"
    )


def test_the_owner_actually_declares_all_three_pieces():
    src = (REPO / OWNER).read_text(encoding="utf-8")
    for marker in ('_DEFAULT_MIGRATION_PHASE = "pre-A"',
                   '_VALID_MIGRATION_PHASES = ("pre-A", "A", "B", "C")',
                   '_MIGRATION_PHASE_META_KEY = "migration_phase"',
                   "def _get_migration_phase(",
                   "def _is_session_id_keyed("):
        assert marker in src, f"{OWNER} が {marker!r} を持っていません"
