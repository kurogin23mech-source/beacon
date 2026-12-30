#!/usr/bin/env python3
from __future__ import annotations

import pathlib
import subprocess
import sys
from types import SimpleNamespace

sys.path.insert(0, str(pathlib.Path(__file__).resolve().parent))
import invert_harness as ih

USAGE = "Inversion harness for check-skill-reference-drift.py."

REPO = pathlib.Path(__file__).resolve().parent.parent
GUARD = REPO / "scripts" / "check-skill-reference-drift.py"


def run_guard() -> tuple[int, str]:
    r = subprocess.run(
        [sys.executable, "-B", str(GUARD), "--strict"],
        cwd=REPO, capture_output=True, text=True, env=ih.isolated_env(),
    )
    return r.returncode, (r.stdout + r.stderr)


_S = "/" + "beacon" + "-"
MISSING_A = _S + "this-skill-does-not-exist"
MISSING_B = _S + "some-other-missing-skill"
REAL_ALIAS = _S + "start"


class _Edits:
    def __init__(self, edits):
        self.edits = list(edits)

    def apply(self):
        originals = {}
        for path, old, new in self.edits:
            text = path.read_text(encoding="utf-8")
            if old not in text:
                self.restore(originals)
                return None, f"anchor not found in {path.name}: {old[:60]!r}"
            originals[path] = text
            path.write_text(text.replace(old, new, 1), encoding="utf-8")
            ih.invalidate_bytecode_cache(path, REPO)
        return originals, ""

    @staticmethod
    def restore(originals):
        if originals:
            ih.restore(originals, REPO)


class ExemptionHolds(_Edits):
    def __init__(self, label: str, edits):
        super().__init__(edits)
        self.label = label

    def check(self) -> tuple[bool, str]:
        originals, err = self.apply()
        if originals is None:
            return False, err
        try:
            rc, out = run_guard()
        finally:
            self.restore(originals)
        if rc != 0:
            return False, ("guard went RED on a shape it is supposed to exempt "
                           "(false positive):\n         " + out.strip()[:300])
        return True, "GREEN, the legitimate shape is not reported"


class Mutation(_Edits):
    def __init__(self, label: str, path, old: str = "", new: str = "",
                 expect_in_output: str = "", edits=None):
        super().__init__(edits if edits is not None else [(path, old, new)])
        self.label = label
        self.expect_in_output = expect_in_output

    def check(self) -> tuple[bool, str]:
        originals, err = self.apply()
        if originals is None:
            return False, err
        try:
            rc, out = run_guard()
        finally:
            self.restore(originals)

        tail = out.strip().split("\n")[-1] if out.strip() else ""
        caught, shown = ih.classify_pytest_result(
            SimpleNamespace(returncode=rc), tail)
        if not caught:
            if rc == 0:
                return False, "guard stayed GREEN with the defect injected"
            return False, shown

        if self.expect_in_output not in out:
            return False, (f"went red, but the message never mentions "
                           f"{self.expect_in_output!r} — the reader would not "
                           f"know what to fix (壊し方が下手なだけの赤かもしれない)")
        return True, "RED, and the message names the defect"


MUTATIONS = [
    Mutation(
        "a production file names a non-existent Skill",
        REPO / "lib" / "tick_health.py",
        'import datetime\n',
        'import datetime\n_HINT = "Run ' + MISSING_A + ' to continue."\n',
        MISSING_A.lstrip("/"),
    ),
    Mutation(
        "an allowlisted file names a DIFFERENT non-existent Skill",
        REPO / "skills" / "beacon-dm-send.md",
        "## 制約",
        "## 制約\n\nSee " + MISSING_B + " for details.\n",
        MISSING_B.lstrip("/"),
    ),
    Mutation(
        "an allowlist row no longer matches anything (stale exemption)",
        GUARD,
        '("skills/beacon-dm-send.md", "beacon-bus-budget"):',
        '("skills/beacon-dm-send.md", "beacon-bus-budget-renamed-away"):',
        "no longer match anything",
    ),
    Mutation(
        "a Skill names a non-existent Skill (Skill dirs are in scope)",
        REPO / "skills" / "beacon-task.md",
        "## 制約",
        "## 制約\n\n完了後は " + MISSING_A + " を起動する。\n",
        MISSING_A.lstrip("/"),
    ),
    Mutation(
        "an undeclared alias-shaped name in a Skill body still fails",
        REPO / "skills" / "beacon-note.md",
        "## 制約",
        "## 制約\n\nサブコマンド hint (" + MISSING_B + ") で起動された場合。\n",
        MISSING_B.lstrip("/"),
    ),
    Mutation(
        "a bare name on an imperative line (slash deleted)",
        REPO / "lib" / "tick_health.py",
        'import datetime\n',
        'import datetime\n_HINT = "launch: ' + MISSING_A.lstrip("/") + ' now."\n',
        MISSING_A.lstrip("/"),
    ),
    Mutation(
        "a tool-call shaped reference (skill=\"...\")",
        REPO / "lib" / "tick_health.py",
        'import datetime\n',
        'import datetime\n_HINT = \'Run Skill(skill="' + MISSING_B.lstrip("/") + '") here.\'\n',
        MISSING_B.lstrip("/"),
    ),
    Mutation(
        "another Skill's alias used outside its own files",
        REPO / "lib" / "tick_health.py",
        'import datetime\n',
        'import datetime\n_HINT = "See ' + REAL_ALIAS + ' for details."\n',
        "outside the Skill that declared it",
    ),
    Mutation(
        "the markdown-link exclusion is deleted while a link is present",
        None,
        expect_in_output=MISSING_A.lstrip("/"),
        edits=[
            (REPO / "skills" / "beacon-task.md", "## 制約",
             "## 制約\n\n詳細は [FAQ](" + MISSING_A + ") を参照。\n"),
            (GUARD,
             'if (m.start(1), m.group(1)) in link_targets:',
             'if False:'),
        ],
    ),
    Mutation(
        "the token-boundary rule is removed from the detector",
        GUARD,
        r'''    r"(?:(?<=^)|(?<=[\s`'\"(\[*=,:]))"''',
        r'''    r""''',
        "Drift detected",
    ),
]


EXEMPTIONS = [
    ExemptionHolds(
        "a markdown link to a non-existent Skill is NOT reported",
        [(REPO / "skills" / "beacon-task.md", "## 制約",
          "## 制約\n\n詳細は [FAQ](" + MISSING_A + ") を参照。\n")],
    ),
    ExemptionHolds(
        "a quoted absolute path starting with the prefix is NOT reported",
        [(REPO / "skills" / "beacon-task.md", "## 制約",
          "## 制約\n\n設定は `" + MISSING_A + "/settings.json` に置く。\n")],
    ),
    ExemptionHolds(
        "a Skill's own alias used inside its own file is NOT reported",
        [(REPO / "skills" / "beacon-session-start.md", "## 制約",
          "## 制約\n\n" + REAL_ALIAS + " で起動された場合も同じ。\n")],
    ),
]


def main() -> int:
    rc, out = run_guard()
    if rc != 0:
        print("PRECONDITION FAILED: the guard is already red on an untouched "
              "tree, so nothing below can be concluded.\n")
        print(out)
        return 1
    total = len(MUTATIONS) + len(EXEMPTIONS)
    print(f"baseline: GREEN ({len(MUTATIONS)} defects to inject, "
          f"{len(EXEMPTIONS)} exemptions to confirm)\n")

    failures = 0
    print("  defects must go RED:")
    for m in MUTATIONS:
        ok, detail = m.check()
        mark = "PASS" if ok else "HOLE"
        if not ok:
            failures += 1
        print(f"  [{mark}] {m.label}\n         {detail}")
    print()
    print("  exemptions must stay GREEN:")
    for e in EXEMPTIONS:
        ok, detail = e.check()
        mark = "PASS" if ok else "WOLF"
        if not ok:
            failures += 1
        print(f"  [{mark}] {e.label}\n         {detail}")

    rc_after, _ = run_guard()
    print()
    if rc_after != 0:
        print("RESTORE FAILED: the tree is red after the run — a mutation was "
              "not rolled back. Check `git diff`.")
        return 1
    print("tree restored: GREEN")

    if failures:
        print(f"\n{failures} of {total} cases failed. Either a defect slipped "
              "past the guard, or the guard reported a shape it must exempt — "
              "both make it a worse instrument than its green suggests.")
        return 1
    print(f"\nall {total} cases held ({len(MUTATIONS)} defects caught, "
          f"{len(EXEMPTIONS)} exemptions confirmed); the guard is load-bearing.")
    return 0


if __name__ == "__main__":
    sys.exit(ih.guarded_main(main, sys.argv, USAGE, REPO))
