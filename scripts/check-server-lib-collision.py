#!/usr/bin/env python3
from __future__ import annotations

import argparse
import os
import sys

USAGE = """server/ vs lib/ module name collision detector.

python3 scripts/check-server-lib-collision.py            # warn mode (= pre-commit)
python3 scripts/check-server-lib-collision.py --strict   # exit 1 if collision (= CI gate)"""


REPO_ROOT = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
SERVER_DIR = os.path.join(REPO_ROOT, "server")
LIB_DIR = os.path.join(REPO_ROOT, "lib")


def _list_module_files(directory: str) -> set[str]:
    if not os.path.isdir(directory):
        return set()
    result = set()
    for entry in os.listdir(directory):
        if not entry.endswith(".py"):
            continue
        full = os.path.join(directory, entry)
        if not os.path.isfile(full):
            continue
        if entry.startswith("_") and entry.endswith("_.py"):
            continue
        result.add(entry)
    return result


def main() -> int:
    parser = argparse.ArgumentParser(description=USAGE)
    parser.add_argument(
        "--strict",
        action="store_true",
        help="衝突を検知したら exit 1 (= CI gate 用)。default は warn のみ。",
    )
    args = parser.parse_args()

    server_modules = _list_module_files(SERVER_DIR)
    lib_modules = _list_module_files(LIB_DIR)
    collisions = sorted(server_modules & lib_modules)

    if not collisions:
        print("[server-lib-collision] OK: no collisions between server/*.py and lib/*.py")
        return 0

    print(
        "[server-lib-collision] FAIL: server/*.py と lib/*.py で名前が衝突しています。",
        file=sys.stderr,
    )
    print(
        "  server/_libpath.py が lib/ を import path の先頭に載せるため、",
        file=sys.stderr,
    )
    print(
        "  server/ 側の同名ファイルは shadow されて壊れます (2026-06-13 本番障害参照)。",
        file=sys.stderr,
    )
    print("", file=sys.stderr)
    for name in collisions:
        print(f"  - {name}  (server/{name} と lib/{name} が衝突)", file=sys.stderr)
    print("", file=sys.stderr)
    print(
        "  解決策: server/ 側のファイル名を別の名前に rename してください",
        file=sys.stderr,
    )
    print("    例: server/store.py → server/store_router.py", file=sys.stderr)

    return 1 if args.strict else 0


if __name__ == "__main__":
    sys.exit(main())
