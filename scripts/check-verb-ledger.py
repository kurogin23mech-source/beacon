#!/usr/bin/env python3
from __future__ import annotations

import os
import sys


def main() -> int:
    repo_root = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
    lib_dir = os.path.join(repo_root, "lib")
    sys.path.insert(0, lib_dir)

    try:
        import verb_ledger as vl
        rec = vl.reconcile()
    except Exception as exc:
        print(f"[skip] verb ledger gate unavailable ({exc}); "
              f"CI test_verb_ledger.py still enforces coverage.")
        return 0

    if not isinstance(rec, dict) or ("unclassified" not in rec and "stale" not in rec):
        print("[skip] verb ledger reconcile() returned an unexpected shape; "
              "CI test_verb_ledger.py still enforces coverage.")
        return 0

    unclassified = rec.get("unclassified") or []
    stale = rec.get("stale") or []
    if not unclassified and not stale:
        return 0

    if unclassified:
        print("未分類の CLI verb があります (lib/verb_ledger_data.py の VERB_LEDGER に "
              "Q/R/B/C で追記してください):")
        for v in unclassified:
            print(f"  + {v}")
    if stale:
        print("存在しない verb が ledger に残っています (削除するか alias にしてください):")
        for v in stale:
            print(f"  - {v}")
    print("→ CI (tests/test_verb_ledger.py::test_ledger_covers_live_surface) を "
          "待たず、ここで解消できます。")
    return 1


if __name__ == "__main__":
    sys.exit(main())
