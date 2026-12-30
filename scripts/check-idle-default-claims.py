#!/usr/bin/env python3
from __future__ import annotations

import argparse
import re
import sys
from pathlib import Path

USAGE = "盤の「自分で畳むか」の既定を、文面が実装と逆に言っていないか。"

REPO = Path(__file__).resolve().parent.parent

GO_CONST = REPO / "viewer" / "idle.go"
CLAIM_SITES = (
    ("beacon help (beacon view の説明)", REPO / "lib" / "commands.py",
     re.compile(r'"command":\s*"beacon view".*?"description":\s*"([^"]*)"', re.S)),
    ("viewer/README.md", REPO / "viewer" / "README.md", None),
    ("lib/cmd_view.py (beacon view の docstring)", REPO / "lib" / "cmd_view.py", None),
)

CLOSE_VERBS = (
    re.compile(r"自ら畳みます|自動的に畳みます|畳みます|停止します|終了します"),
    re.compile(r"closes?\b|shuts? down|self-close", re.I),
)
DEFAULT_OR_TIME = (
    re.compile(r"既定|デフォルト|\d+\s*分|\d+\s*時間|\d+\s*[mhs]\b|しばらく"),
    re.compile(r"by default|after \d+|\d+\s*minutes?", re.I),
)
CLAIM_PATTERNS = ()
HISTORY_MARKERS = ("かつて", "以前", "畳んでいました", "畳んでいた", "used to ", "previously")


def default_idle() -> "tuple[bool | None, str]":
    text = GO_CONST.read_text(encoding="utf-8")
    m = re.search(r"^const defaultIdleTimeout = (.+)$", text, re.M)
    if not m:
        raise SystemExit(
            f"[idle-default-claims] {GO_CONST.name} に defaultIdleTimeout の宣言が "
            "見つかりません。真実源が動いたなら、この検査の読み方も直してください。")
    expr = m.group(1).split("//")[0].strip()
    if expr == "0":
        return True, expr
    mm = re.fullmatch(r"(\d+)\s*\*\s*time\.(Minute|Hour|Second)", expr)
    if mm:
        return int(mm.group(1)) == 0, expr
    return None, expr


def expected_tokens(expr: str):
    mm = re.fullmatch(r"(\d+)\s*\*\s*time\.(Minute|Hour|Second)", expr)
    if not mm:
        return []
    n, unit = mm.group(1), mm.group(2)
    suffix = {"Minute": ("m", "分"), "Hour": ("h", "時間"), "Second": ("s", "秒")}[unit]
    return [f"{n}{suffix[0]}", f"{n} {suffix[1]}", f"{n}{suffix[1]}"]


FLAG_EXAMPLE_RE = re.compile(r"--idle-timeout\s*[<(\[]|例\s*[`'\"]?\d+[mhs]")


NEG_BEFORE = re.compile(
    r"(?:does\s+not|doesn'?t|do\s+not|don'?t|never|no\s+longer|without)"
    r"\s+(?:\w+\s+){0,3}$", re.I)


def _claims_it_closes(sentence: str) -> bool:
    closes = any(
        not NEG_BEFORE.search(sentence[:m.start()])
        for pattern in CLOSE_VERBS
        for m in pattern.finditer(sentence)
    )
    if not closes:
        return False
    cleaned = FLAG_EXAMPLE_RE.sub(" ", sentence)
    return any(p.search(cleaned) for p in DEFAULT_OR_TIME)


def _sentences(text: str):
    for raw in re.split(r"[。\n]", text):
        s = raw.strip()
        if s:
            yield s


def find_claims():
    hits = []
    for label, path, scope in CLAIM_SITES:
        if not path.exists():
            continue
        text = path.read_text(encoding="utf-8")
        if scope is not None:
            text = "\n".join(
                (m.group(1) if m.groups() else m.group(0))
                for m in scope.finditer(text))
        for sentence in _sentences(text):
            if any(h in sentence for h in HISTORY_MARKERS):
                continue
            if _claims_it_closes(sentence):
                hits.append((label, sentence[:160]))
    return hits


def main() -> int:
    ap = argparse.ArgumentParser(description=USAGE)
    ap.add_argument("--strict", action="store_true", help="見つかったら exit 1")
    args = ap.parse_args()

    never, expr = default_idle()
    claims = find_claims()
    scanned = ", ".join(label for label, _, _ in CLAIM_SITES)

    if never is None:
        print(f"[idle-default-claims] 判定不能: defaultIdleTimeout = {expr!r} を"
              "値として読めませんでした。")
        print("  この検査は `0` と `N * time.Minute|Hour|Second` の形だけを読みます。")
        print("  形を変えたなら、この検査の読み方も合わせて直してください "
              "(読めないことを「食い違いなし」に畳まないため、ここでは失敗させません)。")
        return 0

    if never and claims:
        print("[idle-default-claims] 既定は「畳まない」なのに、文面が「畳む」と言っています:")
        print()
        for label, sentence in claims:
            print(f"  {label}")
            print(f"    {sentence}")
        print()
        print("  利用者と AI が最初に読む場所なので、ここが嘘をつくと「放っておけば")
        print("  終わる」と誤認して後片付けを省きます。既定を述べている文を直すか、")
        print("  経緯として書く (「以前は…畳んでいました」は対象外です)。")
        return 1 if args.strict else 0

    if not never:
        want = expected_tokens(expr)
        if not claims:
            print(f"[idle-default-claims] 既定は「畳む」({expr}) なのに、文面がそれを"
                  "述べていません。既定を変えたなら文面も直してください。")
            return 1 if args.strict else 0
        if want and not any(any(w in sentence for w in want) for _, sentence in claims):
            print(f"[idle-default-claims] 既定は {expr} ですが、文面にその値 "
                  f"({' / '.join(want)}) が見当たりません:")
            print()
            for label, sentence in claims:
                print(f"  {label}")
                print(f"    {sentence}")
            print()
            print("  数字が食い違ったまま放置されるのを防ぐための検査です。")
            return 1 if args.strict else 0

    state = "畳まない" if never else f"畳む ({expr})"
    print(f"[idle-default-claims] OK: 既定 ({state}) と文面が一致しています。")
    print(f"  見た範囲: {scanned}")
    print("  **この緑は repo 全体の無矛盾を主張しません** — 上の場所の、"
          "畳む動作の語と既定/時間の語が同じ文に在る形だけを見ています "
          "(詳細と限界は docstring の「検査しないこと」)。")
    return 0


if __name__ == "__main__":
    sys.exit(main())
