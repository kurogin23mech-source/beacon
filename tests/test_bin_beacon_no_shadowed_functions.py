from __future__ import annotations

import re
from collections import Counter
from pathlib import Path

BIN = Path(__file__).resolve().parent.parent / "bin" / "beacon"

_DEF = re.compile(r"^([A-Za-z_][A-Za-z0-9_]*)\s*\(\)\s*\{", re.MULTILINE)


def test_no_function_is_defined_twice():
    names = _DEF.findall(BIN.read_text(encoding="utf-8"))
    dupes = {n: c for n, c in Counter(names).items() if c > 1}
    assert dupes == {}, (
        "bin/beacon defines these shell functions more than once; the later "
        "definition silently wins and rewires every earlier call site: "
        + ", ".join(f"{n} ({c}x)" for n, c in sorted(dupes.items()))
    )


def test_the_detector_actually_catches_a_duplicate(tmp_path):
    fake = tmp_path / "beacon"
    fake.write_text(
        "#!/usr/bin/env bash\n"
        "_guard_positional() {\n  echo a\n}\n"
        "other() {\n  echo b\n}\n"
        "_guard_positional() {\n  echo c\n}\n",
        encoding="utf-8",
    )
    names = _DEF.findall(fake.read_text(encoding="utf-8"))
    dupes = {n: c for n, c in Counter(names).items() if c > 1}
    assert dupes == {"_guard_positional": 2}, dupes


def test_both_argument_guards_exist_and_are_distinct():
    src = BIN.read_text(encoding="utf-8")
    assert "_guard_positional() {" in src
    assert "_guard_no_positional() {" in src
    assert "_guard_flag() {" in src
