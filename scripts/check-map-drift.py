#!/usr/bin/env python3
from __future__ import annotations

import argparse
import glob as globmod
import json
import os
import re
import subprocess
import sys
import unicodedata

REPO = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))

_SOURCE_SIGNATURE = (
    ("lib", "commands.py"),
    ("lib", "cli_surface.py"),
    ("server", "app.py"),
    ("skills",),
)

SKIP_PREFIX = "SKIP:"
SKIP_STATUS = "not-beacon-source-project"
SKIP_EXIT = 3


def _has_source_signature(root: str) -> bool:
    for parts in _SOURCE_SIGNATURE:
        target = os.path.join(root, *parts)
        if len(parts) == 1:
            if not os.path.isdir(target):
                return False
        elif not os.path.isfile(target):
            return False
    return True


def is_beacon_source_project(start: str | None = None) -> bool:
    cur = os.path.abspath(start if start is not None else os.getcwd())
    while True:
        if _has_source_signature(cur):
            return True
        parent = os.path.dirname(cur)
        if parent == cur:
            return False
        cur = parent


sys.path.insert(0, os.path.join(REPO, "lib"))
from cli_surface import enumerate_cli_verbs

CLI_SPELLING_ALIAS = {
    "cloud upload-initial": "cloud_push",
    "setup": "common_setup",
}


def enumerate_cli() -> set[str]:
    return enumerate_cli_verbs(os.path.join(REPO, "lib", "commands.py"))


def cli_noun(key: str) -> str:
    return key.split("_", 1)[0]


def normalize_cli_wedge_to_key(spelling: str) -> str:
    spelling = spelling.strip()
    if spelling.startswith("beacon "):
        spelling = spelling[len("beacon "):]
    if spelling in CLI_SPELLING_ALIAS:
        return CLI_SPELLING_ALIAS[spelling]
    return spelling.replace("-", "_").replace(" ", "_")


def _norm_path(p: str) -> str:
    n = re.sub(r"\{[^}]+\}", "{}", p.rstrip("/"))
    return n or "/"


def enumerate_api() -> set[str]:
    routes: set[str] = set()
    app = open(os.path.join(REPO, "server", "app.py"), encoding="utf-8").read()
    for meth, path in re.findall(r'@app\.(get|post|put|patch|delete|websocket)\(\s*["\']([^"\']+)["\']', app):
        routes.add(f"{meth.upper()} {_norm_path(path)}")
    scan: list[tuple[str, str]] = [
        (os.path.join(REPO, "server", "trailnode.py"), "/api/trailnode"),
        (os.path.join(REPO, "server", "trailnode_orgs.py"), "/api/trailnode/orgs"),
    ]
    scan += [(fp, "") for fp in sorted(globmod.glob(os.path.join(REPO, "server", "routers_*.py")))]
    for fp, prefix in scan:
        if not os.path.exists(fp):
            continue
        txt = open(fp, encoding="utf-8").read()
        for meth, path in re.findall(r'@router\.(get|post|put|patch|delete|websocket)\(\s*["\']([^"\']*)["\']', txt):
            routes.add(f"{meth.upper()} {_norm_path(prefix + path)}")
    return routes


def enumerate_skills() -> set[str]:
    out: set[str] = set()
    for fp in globmod.glob(os.path.join(REPO, "skills", "*.md")):
        base = os.path.basename(fp)[:-3]
        out.add("/" + base)
    return out


WEDGE_RE = re.compile(r"`(cli|api|skill|file):([^`]+)`")


def parse_wedges(text: str) -> list[tuple[str, str]]:
    return [(t, v.strip()) for t, v in WEDGE_RE.findall(text)]


HEADING_RE = re.compile(r"^(#{2,3})\s+(.+?)\s*$", re.MULTILINE)


def _norm_heading(title: str) -> str:
    folded = unicodedata.normalize("NFKC", title)
    return "".join(folded.split()).lower()


def split_sections(map_text: str) -> list:
    seen: dict = {}
    for level, title in HEADING_RE.findall(map_text):
        key = _norm_heading(title)
        if not key:
            continue
        seen.setdefault(key, [])
        if title not in seen[key]:
            seen[key].append(title)
    return [{"normalized": k, "spellings": v}
            for k, v in seen.items() if len(v) > 1]


def reconcile(map_text: str) -> dict:
    wedges = parse_wedges(map_text)
    real_cli = enumerate_cli()
    real_api = enumerate_api()
    real_skill = enumerate_skills()

    cli_exact, cli_family = set(), set()
    api_exact, api_family = set(), set()
    skill_wedges, file_wedges = set(), set()
    for t, v in wedges:
        if t == "cli":
            if v.rstrip().endswith("*"):
                cli_family.add(v.rstrip()[:-1].strip().removeprefix("beacon ").strip())
            else:
                cli_exact.add(normalize_cli_wedge_to_key(v))
        elif t == "api":
            meth, _, path = v.partition(" ")
            if meth.strip() == "*":
                path = path.strip()
                if path.endswith("*"):
                    path = path[:-1]
                api_family.add(_norm_path(path).rstrip("/"))
            else:
                api_exact.add(f"{meth.strip().upper()} {_norm_path(path.strip())}")
        elif t == "skill":
            skill_wedges.add(v.strip())
        elif t == "file":
            file_wedges.add(v.strip())

    covered_nouns = set(cli_family)
    cli_missing = sorted(
        k for k in real_cli
        if cli_noun(k) not in covered_nouns and k not in cli_exact
    )
    cli_phantom_family = sorted(
        f"beacon {n} *" for n in cli_family
        if not any(cli_noun(k) == n for k in real_cli)
    )
    cli_phantom_exact = sorted(
        f"beacon {s.replace('_', ' ')}" for s in cli_exact if s not in real_cli
    )

    def api_covered(route: str) -> bool:
        if route in api_exact:
            return True
        path = route.split(" ", 1)[1] if " " in route else route
        return any(path.startswith(pref) for pref in api_family)

    api_missing = sorted(r for r in real_api if not api_covered(r))
    api_phantom_family = sorted(
        f"* {p}/*" for p in api_family
        if not any(r.split(" ", 1)[1].startswith(p) for r in real_api)
    )
    api_phantom_exact = sorted(r for r in api_exact if r not in real_api)

    skill_missing = sorted(real_skill - skill_wedges)
    skill_phantom = sorted(skill_wedges - real_skill)

    file_phantom = []
    for f in sorted(file_wedges):
        matches = globmod.glob(os.path.join(REPO, f))
        if not matches:
            file_phantom.append(f)

    missing_total = len(cli_missing) + len(api_missing) + len(skill_missing)
    phantom_total = (len(cli_phantom_family) + len(cli_phantom_exact)
                     + len(api_phantom_family) + len(api_phantom_exact)
                     + len(skill_phantom) + len(file_phantom))
    splits = split_sections(map_text)

    return {
        "counts": {
            "real": {"cli": len(real_cli), "api": len(real_api), "skill": len(real_skill)},
            "wedges": {"cli_exact": len(cli_exact), "cli_family": len(cli_family),
                       "api_exact": len(api_exact), "api_family": len(api_family),
                       "skill": len(skill_wedges), "file": len(file_wedges)},
            "missing": missing_total, "phantom": phantom_total,
            "split_sections": len(splits),
        },
        "split_sections": splits,
        "missing": {"cli": cli_missing, "api": api_missing, "skill": skill_missing},
        "phantom": {
            "cli_family": cli_phantom_family, "cli_exact": cli_phantom_exact,
            "api_family": api_phantom_family, "api_exact": api_phantom_exact,
            "skill": skill_phantom, "file": file_phantom,
        },
    }


def _clean(res: dict) -> bool:
    c = res["counts"]
    return (c["missing"] == 0 and c["phantom"] == 0
            and c.get("split_sections", 0) == 0)


def main() -> int:
    ap = argparse.ArgumentParser()
    ap.add_argument("map", nargs="?", help="全貌マップの markdown ファイル")
    ap.add_argument("--doc-id", help="ファイルの代わりに live CORE doc を `beacon doc show` で照合")
    ap.add_argument("--enumerate", action="store_true", help="source の実在 surface を列挙のみ")
    ap.add_argument("--json", action="store_true")
    args = ap.parse_args()

    if not is_beacon_source_project():
        _sig = " + ".join("/".join(p) for p in _SOURCE_SIGNATURE)
        if args.json:
            print(json.dumps({
                "skipped": True,
                "skip_reason": SKIP_STATUS,
                "detail": f"機械照合は beacon 本体の source ({_sig}) に固定されており、他プロジェクトでは無効",
            }, ensure_ascii=False, indent=2))
        else:
            print(f"{SKIP_PREFIX} このプロジェクトは beacon 本体の source repo ではないため機械照合をスキップします。")
            print("  application-map の機械照合 (書き漏れ / 幽霊検出) は beacon の CLI/API/Skill 構造に固定されています。")
            print("  他プロジェクトで走らせると beacon 自身の surface を列挙してこのプロジェクトの地図に化けるため、実行しません。")
            print("  → この map は AI 維持のみ (機械の安全網なし) です。")
        return SKIP_EXIT

    if args.enumerate:
        data = {
            "cli": sorted(enumerate_cli()),
            "api": sorted(enumerate_api()),
            "skill": sorted(enumerate_skills()),
        }
        if args.json:
            print(json.dumps(data, ensure_ascii=False, indent=2))
        else:
            for kind, items in data.items():
                print(f"=== {kind} ({len(items)}) ===")
                for it in items:
                    print(f"  {it}")
        return 0

    if args.doc_id:
        try:
            text = subprocess.run(
                ["beacon", "doc", "show", args.doc_id],
                capture_output=True, text=True, timeout=30, check=True,
            ).stdout
        except Exception as e:
            print(f"FATAL: beacon doc show {args.doc_id} に失敗: {e}", file=sys.stderr)
            return 2
    elif args.map:
        text = open(args.map, encoding="utf-8").read()
    else:
        ap.error("map ファイル / --doc-id / --enumerate のいずれかを指定してください")
    res = reconcile(text)

    if args.json:
        print(json.dumps(res, ensure_ascii=False, indent=2))
        return 0 if _clean(res) else 1

    c = res["counts"]
    print(f"real: cli={c['real']['cli']} api={c['real']['api']} skill={c['real']['skill']}")
    print(f"書き漏れ (missing): {c['missing']}  /  幽霊 (phantom): {c['phantom']}"
          f"  /  節の二重化 (split): {c.get('split_sections', 0)}")
    if res["missing"]["cli"]:
        print("\n[書き漏れ CLI] 実在するが地図に無い noun/leaf:")
        for k in res["missing"]["cli"]:
            print(f"  - beacon {k.replace('_', ' ')}")
    if res["missing"]["api"]:
        print("\n[書き漏れ API]:")
        for r in res["missing"]["api"]:
            print(f"  - {r}")
    if res["missing"]["skill"]:
        print("\n[書き漏れ Skill]:")
        for s in res["missing"]["skill"]:
            print(f"  - {s}")
    ph = res["phantom"]
    for label, items in (("CLI family", ph["cli_family"]), ("CLI exact", ph["cli_exact"]),
                         ("API family", ph["api_family"]), ("API exact", ph["api_exact"]),
                         ("Skill", ph["skill"]), ("File", ph["file"])):
        if items:
            print(f"\n[幽霊 {label}] 地図にあるが実在しない:")
            for it in items:
                print(f"  - {it}")
    if res.get("split_sections"):
        print("\n[節の二重化] 同じ節が綴り違いで二重に生えている "
              "(成果ログの --area / --category の綴りを既存見出しに揃える):")
        for sp in res["split_sections"]:
            print(f"  - {' / '.join(repr(x) for x in sp['spellings'])}")
    return 0 if _clean(res) else 1


if __name__ == "__main__":
    sys.exit(main())
